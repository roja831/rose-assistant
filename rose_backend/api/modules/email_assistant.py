"""
Email Assistant API - Real IMAP Inbox Sync, AI Email Analysis & User Action Approvals
"""
import os
import re
import uuid
import json
import imaplib
import email
from email.header import decode_header
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, delete
from loguru import logger
import httpx
import base64
import io

from models.database import (
    get_db,
    User,
    EmailAssistantSettings,
    EmailActionLog,
    Task,
    CalendarEvent,
    Bill,
    Notification,
)
from api.auth import get_current_user
from core.llm.provider_router import route_generate
from api.websocket import manager

router = APIRouter()


class UpdateEmailSettingsRequest(BaseModel):
    enabled: Optional[bool] = None
    requires_approval: Optional[bool] = None
    connected_email: Optional[str] = None
    app_password: Optional[str] = None
    imap_host: Optional[str] = None
    imap_port: Optional[int] = None
    sync_interval_minutes: Optional[int] = None


def _decode_mime_header(header_val: Optional[str]) -> str:
    """Decode MIME encoded headers (UTF-8, Base64, QP, etc.)."""
    if not header_val:
        return ""
    try:
        decoded_parts = decode_header(header_val)
        res = []
        for part, enc in decoded_parts:
            if isinstance(part, bytes):
                res.append(part.decode(enc or "utf-8", errors="ignore"))
            else:
                res.append(str(part))
        return "".join(res).strip()
    except Exception:
        return str(header_val)


def _strip_html_tags(html_text: str) -> str:
    """Convert raw HTML email to clean readable plain text."""
    # Remove script and style elements
    text = re.sub(r"<(script|style).*?</\1>", " ", html_text, flags=re.DOTALL | re.IGNORECASE)
    # Replace breaks and paragraphs with newlines
    text = re.sub(r"<(br|p|div|tr|li)[^>]*>", "\n", text, flags=re.IGNORECASE)
    # Remove remaining HTML tags
    text = re.sub(r"<[^>]+>", " ", text)
    # Replace non-breaking spaces and clean whitespace
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Extract plain text from PDF bytes using PyMuPDF (fitz), pypdf, or PyPDF2."""
    text_chunks: List[str] = []
    # 1. Try PyMuPDF (fitz) first - fastest and preserves tabular/column layout
    try:
        import fitz
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for page in doc:
            t = page.get_text()
            if t and t.strip():
                text_chunks.append(t.strip())
        doc.close()
        if text_chunks:
            return "\n\n".join(text_chunks)
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"[EMAIL_ASSISTANT] PyMuPDF extract failed: {e}")

    # 2. Fallback to pypdf
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages:
            t = page.extract_text()
            if t and t.strip():
                text_chunks.append(t.strip())
        if text_chunks:
            return "\n\n".join(text_chunks)
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"[EMAIL_ASSISTANT] pypdf extract failed: {e}")

    # 3. Fallback to PyPDF2
    try:
        import PyPDF2
        reader = PyPDF2.PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages:
            t = page.extract_text()
            if t and t.strip():
                text_chunks.append(t.strip())
        if text_chunks:
            return "\n\n".join(text_chunks)
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"[EMAIL_ASSISTANT] PyPDF2 extract failed: {e}")

    return ""


def _extract_email_content_and_attachments(msg: email.message.Message) -> Dict[str, Any]:
    """Extract plain/HTML body along with text from PDFs and base64 encoded images."""
    plain_text = ""
    html_text = ""
    pdf_texts: List[str] = []
    images_b64: List[str] = []
    attachment_names: List[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition", "")).lower()
            raw_filename = part.get_filename()
            filename = _decode_mime_header(raw_filename) if raw_filename else None

            is_attachment = ("attachment" in cdispo) or (filename is not None)

            # Normal inline body parts
            if not is_attachment:
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                charset = part.get_content_charset() or "utf-8"
                decoded = payload.decode(charset, errors="ignore")
                if ctype == "text/plain" and not plain_text:
                    plain_text = decoded
                elif ctype == "text/html" and not html_text:
                    html_text = decoded
                continue

            # Process attachments
            payload = part.get_payload(decode=True)
            if not payload:
                continue

            fn_name = filename or f"attachment_{len(attachment_names)+1}"
            fn_lower = fn_name.lower()
            attachment_names.append(fn_name)

            # A. PDF document attachment
            if ctype == "application/pdf" or fn_lower.endswith(".pdf"):
                extracted_pdf = _extract_text_from_pdf_bytes(payload)
                if extracted_pdf:
                    pdf_texts.append(f"[PDF Attachment: {fn_name}]\n{extracted_pdf[:6000]}")
                    logger.info(f"[EMAIL_ASSISTANT] Extracted {len(extracted_pdf)} chars from PDF: {fn_name}")

            # B. Word document attachment (.docx)
            elif fn_lower.endswith(".docx"):
                try:
                    import docx
                    doc = docx.Document(io.BytesIO(payload))
                    text_d = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
                    if text_d:
                        pdf_texts.append(f"[Word Attachment: {fn_name}]\n{text_d[:6000]}")
                        logger.info(f"[EMAIL_ASSISTANT] Extracted {len(text_d)} chars from DOCX: {fn_name}")
                except Exception as e:
                    logger.debug(f"[EMAIL_ASSISTANT] docx extract failed: {e}")

            # C. Plain text or Markdown attachment (.txt, .md, .csv)
            elif fn_lower.endswith((".txt", ".md", ".csv")):
                try:
                    text_plain = payload.decode("utf-8", errors="ignore").strip()
                    if text_plain:
                        pdf_texts.append(f"[Document Attachment: {fn_name}]\n{text_plain[:6000]}")
                        logger.info(f"[EMAIL_ASSISTANT] Extracted {len(text_plain)} chars from text document: {fn_name}")
                except Exception:
                    pass

            # D. Image attachment (PNG, JPEG, WEBP)
            elif ctype.startswith("image/") or any(fn_lower.endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".webp"]):
                # Max 6MB per raw image
                if len(payload) <= 6 * 1024 * 1024:
                    try:
                        from core.stt.file_parser import _optimize_image_for_vision
                        optimized = _optimize_image_for_vision(payload, max_dim=800)
                    except Exception:
                        optimized = payload
                    b64 = base64.b64encode(optimized).decode("utf-8")
                    images_b64.append(b64)
                    logger.info(f"[EMAIL_ASSISTANT] Extracted & optimized image attachment: {fn_name} ({len(optimized)} bytes)")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="ignore")
            if msg.get_content_type() == "text/html":
                html_text = decoded
            else:
                plain_text = decoded

    body = plain_text.strip() if plain_text.strip() else _strip_html_tags(html_text)

    return {
        "body": body,
        "attachment_text": "\n\n".join(pdf_texts),
        "images_b64": images_b64,
        "attachment_names": attachment_names,
    }


def _extract_email_body(msg: email.message.Message) -> str:
    """Backward compatibility wrapper for extracting email body."""
    return _extract_email_content_and_attachments(msg)["body"]


def _fetch_real_emails_sync(
    email_user: str,
    email_pass: str,
    host: str = "imap.gmail.com",
    port: int = 993,
    limit: int = 15,
) -> List[Dict[str, Any]]:
    """Connect via IMAP SSL and fetch real emails with PDF and image attachments."""
    logger.info(f"[EMAIL_ASSISTANT] Connecting to {host}:{port} for {email_user}...")
    mail = imaplib.IMAP4_SSL(host, port)
    mail.login(email_user, email_pass)
    mail.select("INBOX", readonly=True)

    status, search_data = mail.search(None, "ALL")
    if status != "OK" or not search_data or not search_data[0]:
        mail.logout()
        return []

    mail_ids = search_data[0].split()
    # Fetch the latest N emails
    target_ids = mail_ids[-limit:]
    target_ids.reverse()  # Newest first

    results = []
    for mid in target_ids:
        try:
            res, msg_data = mail.fetch(mid, "(BODY.PEEK[])")
            if res != "OK" or not msg_data:
                continue
            raw_email = msg_data[0][1]
            if not isinstance(raw_email, bytes):
                continue
            msg = email.message_from_bytes(raw_email)

            subject = _decode_mime_header(msg.get("Subject")) or "(No Subject)"
            sender = _decode_mime_header(msg.get("From")) or "Unknown Sender"
            date_str = msg.get("Date") or ""
            message_id = msg.get("Message-ID") or f"{email_user}_{mid.decode()}"
            extracted = _extract_email_content_and_attachments(msg)

            results.append({
                "message_id": message_id,
                "mid": mid.decode(),
                "sender": sender,
                "subject": subject,
                "date_str": date_str,
                "body": extracted["body"],
                "attachment_text": extracted["attachment_text"],
                "images_b64": extracted["images_b64"],
                "attachment_names": extracted["attachment_names"],
            })
        except Exception as e:
            logger.warning(f"[EMAIL_ASSISTANT] Failed to parse message #{mid}: {e}")
            continue

    mail.logout()
    logger.info(f"[EMAIL_ASSISTANT] Successfully fetched {len(results)} real emails from {host}")
    return results


async def _get_or_create_settings(db: AsyncSession, user_id: str) -> EmailAssistantSettings:
    stmt = select(EmailAssistantSettings).where(EmailAssistantSettings.user_id == user_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    default_email = os.environ.get("ROSE_SMTP_USER", "roja.seb.2004@gmail.com")
    if not settings:
        settings = EmailAssistantSettings(
            id=str(uuid.uuid4()),
            user_id=user_id,
            enabled=True,
            requires_approval=True,  # Default to True so user approves execution
            connected_email=default_email,
            imap_host="imap.gmail.com",
            imap_port=993,
            sync_interval_minutes=15,
        )
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return settings


@router.get("/status")
async def get_email_status(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = await _get_or_create_settings(db, user.id)
    default_email = os.environ.get("ROSE_SMTP_USER", "roja.seb.2004@gmail.com")
    connected = settings.connected_email if settings.connected_email else default_email
    has_app_pass = bool(settings.app_password or os.environ.get("ROSE_SMTP_PASSWORD"))

    return {
        "enabled": settings.enabled,
        "requires_approval": settings.requires_approval,
        "connected_email": connected,
        "imap_host": settings.imap_host or "imap.gmail.com",
        "imap_port": settings.imap_port or 993,
        "has_credentials": has_app_pass,
        "sync_interval_minutes": settings.sync_interval_minutes,
        "last_synced_at": settings.last_synced_at.isoformat() if settings.last_synced_at else None,
    }


@router.patch("/status")
async def update_email_status(
    req: UpdateEmailSettingsRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = await _get_or_create_settings(db, user.id)
    if req.enabled is not None:
        settings.enabled = req.enabled
    if req.requires_approval is not None:
        settings.requires_approval = req.requires_approval
    if req.connected_email is not None and req.connected_email.strip():
        settings.connected_email = req.connected_email.strip()
    if req.app_password is not None and req.app_password.strip():
        settings.app_password = req.app_password.strip()
    if req.imap_host is not None and req.imap_host.strip():
        settings.imap_host = req.imap_host.strip()
    if req.imap_port is not None:
        settings.imap_port = req.imap_port
    if req.sync_interval_minutes is not None:
        settings.sync_interval_minutes = max(5, req.sync_interval_minutes)

    settings.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(settings)

    return {
        "status": "success",
        "message": "Email Assistant settings updated",
        "settings": {
            "enabled": settings.enabled,
            "requires_approval": settings.requires_approval,
            "connected_email": settings.connected_email,
            "imap_host": settings.imap_host,
            "imap_port": settings.imap_port,
            "sync_interval_minutes": settings.sync_interval_minutes,
            "last_synced_at": settings.last_synced_at.isoformat() if settings.last_synced_at else None,
        },
    }


@router.get("/logs")
async def get_email_action_logs(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(EmailActionLog)
        .where(EmailActionLog.user_id == user.id)
        .order_by(desc(EmailActionLog.created_at))
        .limit(60)
    )
    logs = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": l.id,
            "sender": l.sender,
            "subject": l.subject,
            "snippet": l.snippet,
            "category": l.category,
            "action_summary": l.action_summary,
            "status": l.status,
            "draft_reply": l.draft_reply,
            "extracted_data": l.extracted_data,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]


def _clean_latex_math(text: str) -> str:
    """Convert raw LaTeX math expressions and environments into clean, human-readable text and markdown tables."""
    if not text:
        return ""

    # 1. First strip font and text styling wrappers like \text{}, \mathrm{}, \mathbf{}, \mathit{}
    for _ in range(5):
        text = re.sub(r'\\(?:text|mathrm|mathbf|mathit|textbf|textit)\{([^{}]+)\}', r'\1', text)

    # 2. Convert LaTeX array / matrix / tabular blocks into markdown tables
    def clean_array(match):
        content = match.group(1)
        raw_lines = [l.strip() for l in re.split(r'\\\\|\n', content) if l.strip()]
        rows = []
        for line in raw_lines:
            line = line.strip().strip('\\')
            if not line or line.startswith('\\hline'):
                continue
            cols = [c.strip() for c in line.split('&')]
            if any(cols):
                rows.append('| ' + ' | '.join(cols) + ' |')
        if rows:
            num_cols = max(len(r.split('|')) - 2 for r in rows)
            header_sep = '| ' + ' | '.join(['---'] * num_cols) + ' |'
            return '\n\n' + rows[0] + '\n' + header_sep + '\n' + '\n'.join(rows[1:]) + '\n\n'
        return ''

    text = re.sub(
        r'\\begin\{(?:array|matrix|tabular|bmatrix|pmatrix)\}(?:\{[^}]*\})?(.*?)\\end\{(?:array|matrix|tabular|bmatrix|pmatrix)\}',
        clean_array,
        text,
        flags=re.DOTALL,
    )

    # 3. Iteratively replace fractions: \frac{a}{b} -> (a) / (b)
    for _ in range(5):
        text = re.sub(r'\\frac\{([^{}]+)\}\{([^{}]+)\}', r'(\1) / (\2)', text)

    # 4. Standard math symbols & operations
    syms = {
        r'\\times': ' * ',
        r'\\cdot': ' * ',
        r'\\approx': ' ~= ',
        r'\\leq': ' <= ',
        r'\\le': ' <= ',
        r'\\geq': ' >= ',
        r'\\ge': ' >= ',
        r'\\neq': ' != ',
        r'\\equiv': ' == ',
        r'\\sqrt\{([^{}]+)\}': r'sqrt(\1)',
        r'\\mu': 'mean',
        r'\\sigma': 'std',
        r'\\sum': 'sum',
        r'\\prod': 'prod',
        r'\\int': 'integral',
        r'\\%': '%',
        r'\\_': '_',
        r'\\&': '&',
        r'\\\\': '',
    }
    for k, v in syms.items():
        text = re.sub(k, v, text)

    # 5. Remove math environment delimiters: \[, \], \(, \)
    text = re.sub(r'\\\[\s*', '', text)
    text = re.sub(r'\s*\\\]', '', text)
    text = re.sub(r'\\\(\s*', '', text)
    text = re.sub(r'\s*\\\)', '', text)

    # 6. Clean subscripts and superscripts: _{1} -> _1, ^{2} -> ^2
    text = re.sub(r'_\{([^{}]+)\}', r'_\1', text)
    text = re.sub(r'\^\{([^{}]+)\}', r'^\1', text)

    # 7. Strip leftover command prefixes like \text, \quad, \qquad, \left, \right
    text = re.sub(r'\\(?:quad|qquad|left|right|,|;|!)', ' ', text)
    text = re.sub(r'\\([a-zA-Z]+)', r'\1', text)

    # 8. Clean up double/triple blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text


def _clean_unicode_for_pdf(text: str) -> str:
    """Normalize and replace Unicode characters that standard ReportLab Helvetica cannot render."""
    if not text:
        return ""
    text = _clean_latex_math(text)
    import unicodedata
    replacements = {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u00ad": "",
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2026": "...",
        "\u00a0": " ",
        "\u2002": " ",
        "\u2003": " ",
        "\u2009": " ",
        "\u200b": "",
        "\u2022": "&bull;",
        "\u25cf": "&bull;",
        "\u25aa": "&bull;",
        "\u2713": "[v]",
        "\u2714": "[v]",
        "\u2716": "[x]",
        "\u2717": "[x]",
    }
    for orig, rep in replacements.items():
        text = text.replace(orig, rep)

    cleaned = []
    for ch in text:
        code = ord(ch)
        if code < 128:
            cleaned.append(ch)
        elif ch in ("\u00a9", "\u00ae", "\u00b0", "\u00b1", "\u00b2", "\u00b3", "\u00b5", "\u00b7"):
            cleaned.append(ch)
        else:
            norm = unicodedata.normalize('NFKD', ch).encode('ascii', 'ignore').decode('ascii')
            cleaned.append(norm if norm else " ")
    return "".join(cleaned)


def _md_inline_to_reportlab(text: str) -> str:
    """Convert inline markdown like bold and italics to ReportLab XML formatting."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<i>\1</i>', text)
    text = re.sub(r'`(.+?)`', r'<font name="Courier">\1</font>', text)
    return text


def _generate_deliverable_pdf(title: str, text_content: str, sender: str = "") -> str:
    """Generate a publication-grade PDF deliverable using ReportLab with clean typography and styled tables."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable, Table, TableStyle
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.lib import colors

        os.makedirs("static/exports", exist_ok=True)
        filename = f"deliverable_{uuid.uuid4().hex[:8]}.pdf"
        file_path = os.path.join("static", "exports", filename)

        doc = SimpleDocTemplate(
            file_path,
            pagesize=A4,
            leftMargin=2*cm,
            rightMargin=2*cm,
            topMargin=2*cm,
            bottomMargin=2*cm,
        )
        usable_width = A4[0] - 4*cm
        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            "DocTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=17,
            leading=21,
            textColor=colors.HexColor("#0F172A"),
            spaceAfter=6,
        )
        meta_style = ParagraphStyle(
            "DocMeta",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9.5,
            leading=13.5,
            textColor=colors.HexColor("#64748B"),
            spaceAfter=10,
        )
        h2_style = ParagraphStyle(
            "DocH2",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=16,
            textColor=colors.HexColor("#0284C7"),
            spaceBefore=10,
            spaceAfter=4,
        )
        body_style = ParagraphStyle(
            "DocBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9.5,
            leading=14,
            textColor=colors.HexColor("#334155"),
            spaceAfter=5,
        )
        quote_style = ParagraphStyle(
            "DocQuote",
            parent=styles["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=9,
            leading=13,
            textColor=colors.HexColor("#475569"),
            leftIndent=12,
            spaceAfter=5,
        )
        table_header_style = ParagraphStyle(
            "TableHeader",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=colors.white,
        )
        table_cell_style = ParagraphStyle(
            "TableCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#1E293B"),
        )

        cleaned_text = _clean_unicode_for_pdf(text_content or "")
        cleaned_text = cleaned_text.replace("\t", "    ")

        # Strip any leading LLM conversational greetings before the title
        if "# " in cleaned_text:
            first_hash = cleaned_text.find("# ")
            preamble = cleaned_text[:first_hash].strip()
            if any(preamble.lower().startswith(g) for g in ["dear ", "here is", "sure", "certainly", "i have", "hello", "hi"]):
                cleaned_text = cleaned_text[first_hash:]

        story = []

        clean_title = _clean_unicode_for_pdf(title or "Work Deliverable")
        story.append(Paragraph(_md_inline_to_reportlab(clean_title), title_style))

        date_str = datetime.now().strftime("%B %d, %Y")
        meta_text = f"Generated by ROSE AI &bull; {date_str}"
        if sender:
            meta_text += f" &bull; Requested by: {_clean_unicode_for_pdf(sender)}"
        story.append(Paragraph(_md_inline_to_reportlab(meta_text), meta_style))
        story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#0284C7"), spaceAfter=10))

        lines = cleaned_text.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if not line:
                story.append(Spacer(1, 0.15*cm))
                i += 1
                continue

            # Markdown table block detector
            if line.startswith("|") and line.endswith("|") and "|" in line[1:-1]:
                table_lines = []
                while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                    tline = lines[i].strip()
                    stripped_sep = tline.replace("|", "").replace("-", "").replace(":", "").strip()
                    if stripped_sep:  # Non-separator row
                        raw_cols = [c.strip() for c in tline.split("|")[1:-1]]
                        table_lines.append(raw_cols)
                    i += 1

                if table_lines:
                    num_cols = max(len(row) for row in table_lines)
                    col_w = usable_width / num_cols
                    formatted_table_data = []
                    for row_idx, row in enumerate(table_lines):
                        formatted_row = []
                        while len(row) < num_cols:
                            row.append("")
                        for c in row:
                            cell_fmt = _md_inline_to_reportlab(c)
                            st = table_header_style if row_idx == 0 else table_cell_style
                            formatted_row.append(Paragraph(cell_fmt, st))
                        formatted_table_data.append(formatted_row)

                    t = Table(formatted_table_data, colWidths=[col_w] * num_cols)
                    t.setStyle(TableStyle([
                        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0284C7')),
                        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                        ('TOPPADDING', (0, 0), (-1, -1), 4),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                        ('LEFTPADDING', (0, 0), (-1, -1), 5),
                        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
                        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
                    ]))
                    story.append(t)
                    story.append(Spacer(1, 0.2*cm))
                continue

            # Heading 1, 2, 3 or numbered section
            if line.startswith("# ") or line.startswith("## ") or line.startswith("### "):
                h_text = line.lstrip("#").strip()
                story.append(Paragraph(_md_inline_to_reportlab(h_text), h2_style))
            elif re.match(r'^\d+(\.\d+)*\s+[A-Z]', line):
                story.append(Paragraph(_md_inline_to_reportlab(line), h2_style))
            elif line.startswith(">"):
                q_text = line.lstrip(">").strip()
                story.append(Paragraph(_md_inline_to_reportlab(q_text), quote_style))
            elif line.startswith("- ") or line.startswith("* ") or line.startswith("+ "):
                b_text = line[2:].strip()
                story.append(Paragraph(f"&bull; {_md_inline_to_reportlab(b_text)}", body_style))
            else:
                story.append(Paragraph(_md_inline_to_reportlab(line), body_style))

            i += 1

        doc.build(story)
        logger.info(f"[EMAIL_ASSISTANT] Generated deliverable PDF at {file_path}")
        return f"/static/exports/{filename}"
    except Exception as e:
        logger.warning(f"[EMAIL_ASSISTANT] PDF generation failed: {e}")
        return ""


def _generate_deliverable_pptx(title: str, text_content: str, sender: str = "") -> str:
    """Generate a 16:9 widescreen presentation deliverable using python-pptx."""
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor

        os.makedirs("static/exports", exist_ok=True)
        filename = f"deliverable_{uuid.uuid4().hex[:8]}.pptx"
        file_path = os.path.join("static", "exports", filename)

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        blank_layout = prs.slide_layouts[6]

        # Slide 1: Dark Executive Title Slide
        s1 = prs.slides.add_slide(blank_layout)
        bg1 = s1.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
        bg1.fill.solid()
        bg1.fill.fore_color.rgb = RGBColor(15, 23, 42)  # Slate 900
        bg1.line.color.rgb = RGBColor(15, 23, 42)

        # Accent Bar
        bar = s1.shapes.add_shape(1, Inches(1.2), Inches(1.8), Inches(0.15), Inches(3.8))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor(2, 132, 199)  # Sky 600
        bar.line.color.rgb = RGBColor(2, 132, 199)

        tb = s1.shapes.add_textbox(Inches(1.6), Inches(1.8), Inches(10.5), Inches(3.8))
        tf = tb.text_frame
        tf.word_wrap = True

        p0 = tf.paragraphs[0]
        p0.text = "ROSE AI EXECUTIVE DELIVERABLE"
        p0.font.size = Pt(13)
        p0.font.bold = True
        p0.font.color.rgb = RGBColor(56, 189, 248)

        p1 = tf.add_paragraph()
        p1.text = title or "Project Presentation"
        p1.font.size = Pt(36)
        p1.font.bold = True
        p1.font.color.rgb = RGBColor(255, 255, 255)
        p1.space_before = Pt(16)
        p1.space_after = Pt(20)

        p2 = tf.add_paragraph()
        date_str = datetime.now().strftime("%B %d, %Y")
        meta_line = f"Generated by ROSE AI • {date_str}"
        if sender:
            meta_line += f" • Requested by: {sender}"
        p2.text = meta_line
        p2.font.size = Pt(14)
        p2.font.color.rgb = RGBColor(148, 163, 184)

        # Parse content into slides
        lines = text_content.splitlines()
        slides_data = []
        curr_title = ""
        curr_points = []

        for line in lines:
            l = line.strip()
            if not l:
                continue
            if re.match(r"^(?:#+\s*|Slide\s*\d+\s*[:\-]\s*|\*\*[^*]+\*\*\s*$)", l, re.IGNORECASE) or (l.isupper() and len(l) < 50):
                if curr_title or curr_points:
                    slides_data.append((curr_title or "Overview", curr_points))
                    curr_points = []
                clean_h = re.sub(r"^(?:#+\s*|Slide\s*\d+\s*[:\-]\s*|\*\*|\*\*)", "", l).strip()
                curr_title = clean_h.rstrip("*:")
            else:
                clean_pt = l.lstrip("-*•>0123456789.) ").strip()
                if clean_pt:
                    curr_points.append(clean_pt)

        if curr_title or curr_points:
            slides_data.append((curr_title or "Key Highlights", curr_points))

        if not slides_data:
            slides_data = [("Summary & Takeaways", [text_content[:400]])]

        # Add content slides
        for s_title, s_points in slides_data[:15]:
            cs = prs.slides.add_slide(blank_layout)
            bg = cs.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
            bg.fill.solid()
            bg.fill.fore_color.rgb = RGBColor(248, 250, 252)
            bg.line.color.rgb = RGBColor(248, 250, 252)

            # Slide Header Card
            hc = cs.shapes.add_shape(1, Inches(0.8), Inches(0.6), Inches(11.733), Inches(1.1))
            hc.fill.solid()
            hc.fill.fore_color.rgb = RGBColor(255, 255, 255)
            hc.line.color.rgb = RGBColor(226, 232, 240)
            htf = hc.text_frame
            htf.word_wrap = True
            hp = htf.paragraphs[0]
            hp.text = s_title
            hp.font.size = Pt(22)
            hp.font.bold = True
            hp.font.color.rgb = RGBColor(15, 23, 42)

            # Slide Content Card
            cc = cs.shapes.add_shape(1, Inches(0.8), Inches(2.0), Inches(11.733), Inches(4.8))
            cc.fill.solid()
            cc.fill.fore_color.rgb = RGBColor(255, 255, 255)
            cc.line.color.rgb = RGBColor(226, 232, 240)
            ctf = cc.text_frame
            ctf.word_wrap = True

            pts_to_show = s_points[:7] if s_points else ["No additional notes specified."]
            for idx, pt in enumerate(pts_to_show):
                bp = ctf.paragraphs[0] if idx == 0 else ctf.add_paragraph()
                bp.text = f"•  {pt}"
                bp.font.size = Pt(15)
                bp.font.color.rgb = RGBColor(51, 65, 85)
                bp.space_before = Pt(8)
                bp.space_after = Pt(8)

        prs.save(file_path)
        logger.info(f"[EMAIL_ASSISTANT] Generated deliverable PPTX at {file_path}")
        return f"/static/exports/{filename}"
    except Exception as e:
        logger.warning(f"[EMAIL_ASSISTANT] PPTX generation failed: {e}")
        return ""


def _generate_deliverable_docx(title: str, text_content: str, sender: str = "") -> str:
    """Generate a structured DOCX document deliverable using python-docx."""
    try:
        import docx
        from docx.shared import Inches, Pt, RGBColor

        os.makedirs("static/exports", exist_ok=True)
        filename = f"deliverable_{uuid.uuid4().hex[:8]}.docx"
        file_path = os.path.join("static", "exports", filename)

        doc = docx.Document()
        for sec in doc.sections:
            sec.top_margin = Inches(1)
            sec.bottom_margin = Inches(1)
            sec.left_margin = Inches(1)
            sec.right_margin = Inches(1)

        # Title
        t_para = doc.add_paragraph()
        t_run = t_para.add_run(title or "Work Deliverable")
        t_run.font.name = "Arial"
        t_run.font.size = Pt(24)
        t_run.font.bold = True
        t_run.font.color.rgb = RGBColor(15, 23, 42)
        t_para.paragraph_format.space_after = Pt(4)

        # Subtitle / metadata
        date_str = datetime.now().strftime("%B %d, %Y")
        meta_line = f"Generated by ROSE AI • {date_str}"
        if sender:
            meta_line += f" • Requested by: {sender}"
        m_para = doc.add_paragraph()
        m_run = m_para.add_run(meta_line)
        m_run.font.name = "Arial"
        m_run.font.size = Pt(10)
        m_run.font.color.rgb = RGBColor(100, 116, 139)
        m_para.paragraph_format.space_after = Pt(18)

        for line in text_content.splitlines():
            l = line.strip()
            if not l:
                continue
            if l.startswith("# ") or (l.isupper() and len(l) < 45 and not l.endswith(".")):
                h = doc.add_heading(l.lstrip("#").strip(), level=1)
                h.paragraph_format.space_before = Pt(14)
                h.paragraph_format.space_after = Pt(6)
            elif l.startswith("## ") or l.startswith("### "):
                h = doc.add_heading(l.lstrip("#").strip(), level=2)
                h.paragraph_format.space_before = Pt(10)
                h.paragraph_format.space_after = Pt(4)
            elif l.startswith("- ") or l.startswith("* "):
                p = doc.add_paragraph(style="List Bullet")
                p.add_run(l.lstrip("-*").strip())
            else:
                p = doc.add_paragraph()
                p.add_run(l)
                p.paragraph_format.space_after = Pt(6)

        doc.save(file_path)
        logger.info(f"[EMAIL_ASSISTANT] Generated deliverable DOCX at {file_path}")
        return f"/static/exports/{filename}"
    except Exception as e:
        logger.warning(f"[EMAIL_ASSISTANT] DOCX generation failed: {e}")
        return ""


def _generate_work_deliverable(title: str, text_content: str, deliverable_type: str = "pdf", sender: str = "") -> tuple[str, str]:
    """Dispatch deliverable creation to PDF, PPTX, or DOCX based on requested type."""
    dtype = (deliverable_type or "pdf").lower().strip()
    if "ppt" in dtype or "slide" in dtype or "presentation" in dtype:
        url = _generate_deliverable_pptx(title, text_content, sender=sender)
        return url, "pptx"
    elif "doc" in dtype or "word" in dtype:
        url = _generate_deliverable_docx(title, text_content, sender=sender)
        return url, "docx"
    else:
        url = _generate_deliverable_pdf(title, text_content, sender=sender)
        return url, "pdf"


async def _call_ollama_for_email_analysis(
    prompt: str,
    images_b64: Optional[List[str]] = None,
    timeout: float = 35.0,
) -> Optional[str]:
    """Analyze incoming emails directly using local Ollama model with text and vision/multimodal support."""
    ollama_host = (
        os.environ.get("ROSE_OLLAMA_HOST")
        or os.environ.get("OLLAMA_BASE_URL")
        or "http://127.0.0.1:11434"
    ).rstrip("/")

    # Priority of Ollama models to use for email assistant:
    candidate_models: List[str] = []
    if env_email_model := os.environ.get("EMAIL_ASSISTANT_OLLAMA_MODEL", "").strip():
        candidate_models.append(env_email_model)
    # Prefer gemma3:4b (high reasoning, full deliverables, and vision support)
    for preferred in ["gemma3:4b", "qwen2.5:0.5b", "qwen2.5:3b"]:
        if preferred not in candidate_models:
            candidate_models.append(preferred)
    if env_ollama_model := os.environ.get("OLLAMA_MODEL", "").strip():
        if env_ollama_model not in candidate_models:
            candidate_models.append(env_ollama_model)

    async with httpx.AsyncClient(timeout=timeout, headers={"Bypass-Tunnel-Reminder": "true"}) as client:
        # Check installed models on local Ollama to try available ones first
        installed_names: List[str] = []
        try:
            tags_resp = await client.get(f"{ollama_host}/api/tags", timeout=3.0)
            if tags_resp.status_code == 200:
                installed_names = [m.get("name", "") for m in tags_resp.json().get("models", [])]
        except Exception as e:
            logger.debug(f"[EMAIL_ASSISTANT] Could not query Ollama /api/tags: {e}")

        # Prioritize candidates that are actually installed locally
        ordered_candidates: List[str] = []
        for cand in candidate_models:
            is_installed = any(
                cand == name or name.startswith(f"{cand}:") or cand.startswith(f"{name.split(':')[0]}:")
                for name in installed_names
            )
            if is_installed and cand not in ordered_candidates:
                ordered_candidates.append(cand)
        # Append remaining candidates as fallbacks
        for cand in candidate_models:
            if cand not in ordered_candidates:
                ordered_candidates.append(cand)

        for model in ordered_candidates:
            user_msg: Dict[str, Any] = {"role": "user", "content": prompt}
            if images_b64 and len(images_b64) > 0:
                user_msg["images"] = images_b64[:3]

            payload = {
                "model": model,
                "messages": [user_msg],
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": 0.2,
                    "num_predict": 2048,
                },
            }
            try:
                resp = await client.post(f"{ollama_host}/api/chat", json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data.get("message", {}).get("content", "")
                    if content and content.strip():
                        img_info = f" with {len(images_b64)} image(s)" if images_b64 else ""
                        logger.info(f"[EMAIL_ASSISTANT] Successfully analyzed email{img_info} with local Ollama ({model})")
                        return content
                elif resp.status_code == 400 and "multimodal" in resp.text.lower():
                    logger.debug(f"[EMAIL_ASSISTANT] Model '{model}' does not support images, retrying text-only")
                    payload["messages"] = [{"role": "user", "content": prompt}]
                    resp_retry = await client.post(f"{ollama_host}/api/chat", json=payload)
                    if resp_retry.status_code == 200:
                        content = resp_retry.json().get("message", {}).get("content", "")
                        if content and content.strip():
                            return content
                elif resp.status_code == 404:
                    logger.debug(f"[EMAIL_ASSISTANT] Ollama model '{model}' not found (404), checking next candidate")
                    continue
                else:
                    logger.warning(f"[EMAIL_ASSISTANT] Ollama returned status {resp.status_code} for model {model}")
            except httpx.TimeoutException:
                logger.warning(f"[EMAIL_ASSISTANT] Ollama timeout ({timeout}s) on model {model}")
                continue
            except Exception as e:
                logger.warning(f"[EMAIL_ASSISTANT] Ollama request failed on model {model}: {e}")
                continue

    return None


async def _call_ollama_for_deliverable_generation(
    prompt: str,
    timeout: float = 95.0,
) -> Optional[str]:
    """Generate complete, exhaustive deliverable solutions and academic answers using local Ollama model."""
    ollama_host = (
        os.environ.get("ROSE_OLLAMA_HOST")
        or os.environ.get("OLLAMA_BASE_URL")
        or "http://127.0.0.1:11434"
    ).rstrip("/")

    candidate_models: List[str] = []
    if env_model := os.environ.get("EMAIL_ASSISTANT_OLLAMA_MODEL", "").strip():
        candidate_models.append(env_model)
    for preferred in ["qwen2.5:0.5b", "gemma3:4b", "qwen2.5:3b"]:
        if preferred not in candidate_models:
            candidate_models.append(preferred)

    client_timeout = httpx.Timeout(timeout, connect=5.0)
    async with httpx.AsyncClient(timeout=client_timeout, headers={"Bypass-Tunnel-Reminder": "true"}) as client:
        installed_names: List[str] = []
        try:
            tags_resp = await client.get(f"{ollama_host}/api/tags", timeout=3.0)
            if tags_resp.status_code == 200:
                installed_names = [m.get("name", "") for m in tags_resp.json().get("models", [])]
        except Exception:
            pass

        ordered_candidates: List[str] = [
            cand for cand in candidate_models
            if any(cand == name or name.startswith(f"{cand}:") for name in installed_names)
        ]
        if not ordered_candidates:
            ordered_candidates = candidate_models

        for model in ordered_candidates:
            payload = {
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.2,
                    "num_predict": 2500,
                },
            }
            try:
                resp = await client.post(f"{ollama_host}/api/generate", json=payload)
                if resp.status_code == 200:
                    text_out = resp.json().get("response", "").strip()
                    if text_out and len(text_out) > 120:
                        logger.info(f"[EMAIL_ASSISTANT] Generated deliverable content with Ollama ({model}, {len(text_out)} chars)")
                        return text_out
            except Exception as e:
                logger.warning(f"[EMAIL_ASSISTANT] Ollama deliverable generation failed on {model}: {e}")
                continue
    return None


async def _analyze_email_with_ai(
    sender: str,
    subject: str,
    body: str,
    attachment_text: str = "",
    images_b64: Optional[List[str]] = None,
    attachment_names: Optional[List[str]] = None,
    account_holder_name: str = "Roja Sebastian",
) -> Dict[str, Any]:
    """Feed the real incoming email and PDF/image attachments to the AI for structured analysis."""
    body_snippet = body[:1500] if body else "(Empty body)"

    extra_parts = []
    if attachment_names:
        extra_parts.append(f"Attachments detected: {', '.join(attachment_names)}")
    if attachment_text:
        extra_parts.append(f"--- Content Extracted from PDF/Document Attachments ---\n{attachment_text[:3500]}")
    if images_b64:
        extra_parts.append(f"(There are {len(images_b64)} image attachment(s). Please inspect the attached image(s) for bills, invoices, receipts, dates, or requests.)")
    attachment_section = ("\n\n" + "\n\n".join(extra_parts)) if extra_parts else ""

    prompt = f"""You are the intelligent proactive Email Assistant for ROSE AI.
Analyze this real incoming email received in the user's inbox:
Sender: {sender}
Subject: {subject}
Body content:
{body_snippet}
{attachment_section}

CRITICAL RULES FOR WORK & DELIVERABLES:
If the sender is asking for work to be done, creation of a report, document, presentation/PPT, guidelines, script, proposal, analysis, or summary based on the email or attachments:
- Set "is_work_deliverable": true.
- Set "deliverable_title": Concise professional title of the work created.
- Set "deliverable_type": "pptx" if the request mentions PPT, PowerPoint, slides, or presentation; "docx" if it mentions Word, document, docx; "pdf" for reports, analysis, guidelines, or default.
- Provide the FULL, IN-DEPTH, EXHAUSTIVE DELIVERABLE CONTENT in `deliverable_content`. (For PPT: provide full slide-by-slide titles and bullet points. For report/document: provide full structured analysis, sections, findings, and recommendations).
- IMPORTANT: `draft_reply` MUST NOT BE A COPY OF THE DELIVERABLE! In `draft_reply`, write only a professional, courteous email reply acknowledging the request, summarizing key takeaways in 1-2 short paragraphs, stating that the requested deliverable has been prepared and attached, and ending with the mandatory sign-off.

ATTACHMENT & BILLING RULES:
- If a bill, invoice, or receipt is in the email text, attached PDF, or attached image, extract the exact total "amount" and "due_date" (YYYY-MM-DD), set category to "Billing/Invoice" and "is_action_required" to true.

SIGN-OFF REQUIREMENT (MANDATORY):
The email is sent by the account holder: '{account_holder_name}'.
The reply MUST end with:
Best regards,
{account_holder_name}
DO NOT sign off with 'Rose', 'ROSE AI', or 'Rose AI Assistant'. Use '{account_holder_name}'.

Return a valid JSON object strictly matching this schema:
{{
  "category": "Action Item" | "Security Alert" | "Meeting Request" | "Billing/Invoice" | "Information",
  "action_summary": "1-2 sentence AI summary explaining clearly what this email is and what the user needs to know or do (mention attachments if relevant)",
  "is_action_required": true or false,
  "is_work_deliverable": true or false,
  "deliverable_type": "pdf" | "pptx" | "docx",
  "deliverable_title": "Title of deliverable or null",
  "deliverable_content": "The exhaustive, comprehensive work deliverable content (report, slides, or document). Never a copy of draft_reply.",
  "task_title": "Clear actionable task title if task is needed, else null",
  "event_title": "Meeting or appointment title if meeting is proposed, else null",
  "due_date": "YYYY-MM-DD or null",
  "amount": float value of bill/invoice or 0.0,
  "priority": "high" | "medium" | "low",
  "draft_reply": "A concise, professional email reply to sender noting the attached deliverable."
}}
Return ONLY valid JSON."""

    try:
        # 1. Primary: execute with local Ollama (multimodal support for images)
        raw_res = await _call_ollama_for_email_analysis(
            prompt, images_b64=images_b64, timeout=35.0
        )

        # 2. Resilient fallback if local Ollama daemon is offline/times out
        if not raw_res:
            logger.info("[EMAIL_ASSISTANT] Local Ollama unavailable or returned empty, falling back to router...")
            raw_res = await route_generate(prompt, task="chat", timeout=25.0)

        if raw_res:
            cleaned = raw_res.strip()
            # Extract JSON block if wrapped in ```json
            if "```" in cleaned:
                match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
                if match:
                    cleaned = match.group(1)
                else:
                    cleaned = cleaned.replace("```json", "").replace("```", "").strip()
            data = json.loads(cleaned)

            # Detect deliverable type from text if omitted
            combined_text = f"{subject} {body}".lower()
            if not data.get("deliverable_type"):
                if any(k in combined_text for k in ["ppt", "powerpoint", "slides", "presentation"]):
                    data["deliverable_type"] = "pptx"
                elif any(k in combined_text for k in ["docx", "word doc", "document", "doc"]):
                    data["deliverable_type"] = "docx"
                else:
                    data["deliverable_type"] = "pdf"

            # If deliverable content was placed in draft_reply, separate them cleanly
            deliv_content = data.get("deliverable_content")
            draft_reply = data.get("draft_reply") or ""

            if data.get("is_work_deliverable") or any(k in combined_text for k in ["create", "report", "ppt", "document", "analyze", "presentation"]):
                data["is_work_deliverable"] = True
                if not deliv_content and len(draft_reply) > 200:
                    data["deliverable_content"] = draft_reply
                    deliv_name = data.get("deliverable_title") or subject or "Work Deliverable"
                    deliv_type_name = (data.get("deliverable_type") or "pdf").upper()
                    data["draft_reply"] = (
                        f"Hi,\n\n"
                        f"Thank you for contacting me regarding '{subject}'.\n\n"
                        f"Please find attached the requested {deliv_type_name} deliverable: '{deliv_name}'. "
                        f"I have reviewed the information and compiled all the details accordingly.\n\n"
                        f"Best regards,\n{account_holder_name}"
                    )
            if not data.get("draft_reply"):
                summary = data.get("action_summary") or f"I received your email regarding '{subject}'"
                data["draft_reply"] = (
                    f"Hi,\n\n"
                    f"Thank you for contacting me regarding '{subject}'.\n\n"
                    f"{summary}.\n\n"
                    f"Best regards,\n{account_holder_name}"
                )
            else:
                reply = data["draft_reply"]
                for bad in ["ROSE AI Assistant", "Rose AI Assistant", "ROSE AI", "Rose AI", "Your AI Assistant"]:
                    reply = reply.replace(bad, account_holder_name)
                if account_holder_name not in reply:
                    reply = reply.rstrip() + f"\n\nBest regards,\n{account_holder_name}"
                data["draft_reply"] = reply
            return data
    except Exception as e:
        logger.warning(f"[EMAIL_ASSISTANT] AI parsing fallback for '{subject}': {e}")

    # Fallback heuristic if LLM call is unavailable
    category = "Information"
    is_action = False
    task_title = None
    sub_lower = subject.lower()
    body_lower = body.lower()

    if any(k in sub_lower or k in body_lower for k in ["security", "recovery email", "alert", "warning", "unauthorized"]):
        category = "Security Alert"
        is_action = True
        task_title = f"Review security notice: {subject[:60]}"
    elif any(k in sub_lower or k in body_lower for k in ["due", "deadline", "submit", "action required", "urgent", "task"]):
        category = "Action Item"
        is_action = True
        task_title = f"Follow up: {subject[:60]}"
    elif any(k in sub_lower or k in body_lower for k in ["meeting", "interview", "discussion", "invitation", "schedule"]):
        category = "Meeting Request"
        is_action = True
    elif any(k in sub_lower or k in body_lower for k in ["invoice", "bill", "payment", "receipt", "charge"]):
        category = "Billing/Invoice"
        is_action = True
        task_title = f"Pay / review bill: {subject[:60]}"

    return {
        "category": category,
        "action_summary": f"Email from {sender}: {subject}. AI scanned the content.",
        "is_action_required": is_action,
        "task_title": task_title,
        "event_title": subject if category == "Meeting Request" else None,
        "due_date": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d") if is_action else None,
        "amount": 0.0,
        "priority": "high" if category in ("Security Alert", "Action Item") else "medium",
        "draft_reply": f"Thank you for contacting me regarding '{subject}'. I have received your message.\n\nBest regards,\n{account_holder_name}",
    }


async def process_user_inbox_sync(user_id: str, db: AsyncSession, limit: int = 15) -> List[Dict[str, Any]]:
    """Fetch real emails from IMAP inbox, analyze them with AI, and stage actions for approval."""
    settings = await _get_or_create_settings(db, user_id)
    if not settings.enabled:
        return []

    # Credentials: prefer user settings, fallback to .env
    email_user = settings.connected_email or os.environ.get("ROSE_SMTP_USER", "")
    email_pass = settings.app_password or os.environ.get("ROSE_SMTP_PASSWORD", "")
    host = settings.imap_host or "imap.gmail.com"
    port = settings.imap_port or 993

    if not email_user or not email_pass:
        raise HTTPException(
            status_code=400,
            detail="No email credentials configured. Please set your email address and Google App Password.",
        )

    # Fetch real emails via IMAP
    try:
        import asyncio
        loop = asyncio.get_running_loop()
        real_emails = await loop.run_in_executor(
            None,
            _fetch_real_emails_sync,
            email_user,
            email_pass,
            host,
            port,
            limit,
        )
    except Exception as e:
        logger.error(f"[EMAIL_ASSISTANT] IMAP Fetch failed: {e}")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to connect to email inbox ({host}): {str(e)}. Please check your email credentials and App Password.",
        )

    processed_logs = []
    now = datetime.utcnow()

    user = await db.get(User, user_id)
    account_holder_name = "Roja Sebastian"
    if user:
        if user.full_name and "test" not in user.full_name.lower():
            account_holder_name = user.full_name
        elif user.user_nickname:
            account_holder_name = user.user_nickname
    if settings.connected_email and ("rojasebastian" in settings.connected_email.lower() or "roja.seb" in settings.connected_email.lower()):
        account_holder_name = "Roja Sebastian"

    for mail in real_emails:
        message_id = mail.get("message_id")
        subject = mail.get("subject", "")
        sender = mail.get("sender", "")
        body = mail.get("body", "")

        # Check if already processed using unique message_id
        if message_id:
            stmt = select(EmailActionLog).where(
                EmailActionLog.user_id == user_id,
                EmailActionLog.message_id == message_id,
            )
        else:
            clean_sub = (subject or "").strip().lower()
            if clean_sub and clean_sub not in ("(no subject)", "no subject", ""):
                stmt = select(EmailActionLog).where(
                    EmailActionLog.user_id == user_id,
                    EmailActionLog.subject == subject,
                    EmailActionLog.sender == sender,
                )
            else:
                stmt = None

        if stmt is not None:
            existing = (await db.execute(stmt)).scalar_one_or_none()
            if existing:
                continue

        att_text = mail.get("attachment_text", "")
        img_b64 = mail.get("images_b64", [])
        att_names = mail.get("attachment_names", [])

        # AI Analysis on real email with PDF text & image attachments
        ai_data = await _analyze_email_with_ai(
            sender,
            subject,
            body,
            attachment_text=att_text,
            images_b64=img_b64,
            attachment_names=att_names,
            account_holder_name=account_holder_name,
        )
        if att_names:
            ai_data["attachment_names"] = att_names
            ai_data["has_pdf"] = bool(att_text)
            ai_data["has_images"] = bool(img_b64)

        category = ai_data.get("category", "Information")
        action_summary = ai_data.get("action_summary") or f"Analyzed email: {subject}"
        is_action_required = ai_data.get("is_action_required", False)
        draft_reply = ai_data.get("draft_reply")

        # Store full email context so when user approves execution, AI has full access to assignment guidelines & attachments
        ai_data["full_body"] = body
        ai_data["attachment_text"] = att_text
        ai_data["attachment_names"] = att_names

        combined_text = f"{subject} {body} {att_text}".lower()
        has_questions = bool(re.search(r"(?:assignment|\bco\d|\bmarks\b|\bq\d\b|question\s*\d|\b\d+\.\s+[a-z]|\b\d+\)\s+[a-z])", combined_text, re.IGNORECASE))
        has_work_keywords = any(k in combined_text for k in [
            "assignment", "homework", "submit", "submission", "solve", "questions",
            "report", "ppt", "powerpoint", "slides", "document", "docx", "pdf",
            "analyze", "create", "draft", "guidelines", "presentation", "task", "due date"
        ])

        is_work = (
            ai_data.get("is_work_deliverable")
            or bool(ai_data.get("deliverable_content"))
            or has_work_keywords
            or has_questions
        )

        deliv_type = ai_data.get("deliverable_type") or (
            "pptx" if any(k in combined_text for k in ["ppt", "powerpoint", "slides", "presentation"])
            else ("docx" if any(k in combined_text for k in ["docx", "word doc", "document", "doc"]) else "pdf")
        )
        ai_data["deliverable_type"] = deliv_type

        if is_work:
            deliv_title = ai_data.get("deliverable_title") or ai_data.get("task_title") or subject or "Assignment Deliverable"
            ai_data["is_work_deliverable"] = True
            ai_data["deliverable_title"] = deliv_title
            # NOTE: The deliverable must be created ONLY when the user clicks 'Approve & Execute'!
            ai_data["deliverable_url"] = None
            ai_data["pdf_url"] = None
            is_action_required = True
            if category in ("Information", "Other", None):
                category = "Action Item"

        # Determine status:
        # User mandate: "Always manual approval is needed. Execute button should be clicked by the user."
        # If action is required, is an assignment/work, or belongs to an actionable category -> "Pending Approval"
        if is_action_required or is_work or category in ("Action Item", "Meeting Request", "Billing/Invoice", "Security Alert"):
            status = "Pending Approval"
        else:
            status = "Information"

        # Execute automated actions if user disabled approval requirement (legacy support)
        if not settings.requires_approval and is_action_required and not is_work:
            if category in ("Action Item", "Security Alert") and ai_data.get("task_title"):
                task = Task(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=ai_data["task_title"],
                    status="pending",
                    priority=ai_data.get("priority", "high"),
                    source="email_assistant",
                    deadline=now + timedelta(days=2),
                )
                db.add(task)
            elif category == "Meeting Request" and ai_data.get("event_title"):
                event = CalendarEvent(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=ai_data["event_title"],
                    type="appointment",
                    date=now + timedelta(days=2),
                    notes=f"Created from email by ROSE AI (Sender: {sender})",
                )
                db.add(event)
            elif category == "Billing/Invoice":
                bill = Bill(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    name=ai_data.get("task_title") or subject,
                    amount=ai_data.get("amount", 0.0),
                    due_date=now + timedelta(days=7),
                    is_paid=False,
                )
                db.add(bill)

        # Create audit & action log
        clean_snippet = " ".join(body.split())[:300] if body else "(No body text)"
        if att_names:
            clean_snippet += f" [📎 Attachments: {', '.join(att_names[:3])}]"
        log = EmailActionLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            message_id=message_id,
            sender=sender,
            subject=subject,
            snippet=clean_snippet,
            category=category,
            action_summary=action_summary,
            status=status,
            draft_reply=draft_reply,
            extracted_data=ai_data,
            created_at=now,
        )
        db.add(log)
        await db.commit()
        await db.refresh(log)
        processed_logs.append(log)

        # Immediate WebSocket notification per processed email
        try:
            await manager.broadcast(
                {
                    "type": "email_assistant_update",
                    "new_logs_count": len(processed_logs),
                    "last_synced": now.isoformat(),
                },
                target_user_id=user_id,
            )
        except Exception:
            pass

    settings.last_synced_at = now
    await db.commit()

    return [
        {
            "id": l.id,
            "sender": l.sender,
            "subject": l.subject,
            "snippet": l.snippet,
            "category": l.category,
            "action_summary": l.action_summary,
            "status": l.status,
            "draft_reply": l.draft_reply,
        }
        for l in processed_logs
    ]


@router.post("/sync")
async def trigger_email_sync(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Trigger a real-time sync with user's actual email inbox."""
    logs = await process_user_inbox_sync(user.id, db, limit=15)
    return {
        "status": "success",
        "message": f"Inbox synced. Analyzed {len(logs)} new email(s).",
        "processed_count": len(logs),
        "actions": logs,
    }


async def _ensure_deliverable_created(
    log: EmailActionLog,
    db: AsyncSession,
    account_holder_name: str = "Roja Sebastian",
) -> tuple[str, str, str]:
    """Generate the actual academic/professional deliverable file (PDF, PPTX, or DOCX) requested in the email."""
    data = dict(log.extracted_data or {})
    subject = log.subject or "Assignment Request"
    snippet = log.snippet or ""
    sender = log.sender or ""
    combined = f"{subject} {snippet}".lower()

    deliv_type = data.get("deliverable_type")
    if not deliv_type:
        if any(k in combined for k in ["ppt", "powerpoint", "slides", "presentation"]):
            deliv_type = "pptx"
        elif any(k in combined for k in ["docx", "word doc", "document", "doc"]):
            deliv_type = "docx"
        else:
            deliv_type = "pdf"

    deliv_title = data.get("deliverable_title") or data.get("task_title") or subject or "Assignment Deliverable"
    deliv_content = data.get("deliverable_content")

    # Check if deliverable content is missing, too short, or was merely an email reply copy
    is_invalid_content = (
        not deliv_content
        or len(str(deliv_content).strip()) < 120
        or (log.draft_reply and str(deliv_content).strip() == str(log.draft_reply).strip())
        or "Dear " in str(deliv_content)[:50]
        or "Best regards" in str(deliv_content)[-100:]
    )

    if is_invalid_content:
        logger.info(f"[EMAIL_ASSISTANT] Generating deep academic/professional deliverable for '{deliv_title}' ({deliv_type})...")
        full_body = data.get("full_body") or snippet or ""
        attachment_text = data.get("attachment_text") or ""
        attachment_names = data.get("attachment_names") or []

        context_sections = []
        if full_body:
            context_sections.append(f"=== EMAIL BODY & INSTRUCTIONS FROM SENDER ===\n{full_body}")
        if attachment_text:
            context_sections.append(f"=== CONTENT EXTRACTED FROM ATTACHED PDF / GUIDELINES ===\n{attachment_text[:6000]}")
        if attachment_names:
            context_sections.append(f"Attachment Filenames: {', '.join(attachment_names)}")
        guidelines_context = "\n\n".join(context_sections) if context_sections else snippet

        gen_prompt = f"""You are an elite academic professor, expert researcher, and problem solver for ROSE AI.
The user received an assignment or deliverable request from their teacher, professor, manager, or client via email.
Sender: {sender}
Subject: {subject}

=== EMAIL INSTRUCTIONS, QUESTIONS & ATTACHMENTS ===
{guidelines_context}

YOUR ASSIGNMENT:
Carefully study, analyze, and solve all questions, requirements, exercises, and prompts provided in the email and attached documents above.
Write the complete, publication-grade academic/professional {deliv_type.upper()} assignment solutions titled: '{deliv_title}'.

CRITICAL FORMATTING & CONTENT RULES:
1. DO NOT WRITE AN EMAIL REPLY. DO NOT write "Dear...", "Best regards", or email sign-offs.
2. Write the ACTUAL ACADEMIC/PROFESSIONAL DELIVERABLE DOCUMENT:
   - Provide the complete, exhaustive, step-by-step solutions, calculations, and answers for EVERY question, exercise, and prompt provided in the email and attachments above.
   - For algorithmic and mathematical questions (e.g., K-Means clustering, confusion matrices, accuracy, precision, recall, F1-score, ROC curves, cross validation):
     Show all step-by-step working, distance calculations, cluster tables, centroid updates, formulas, and final answers clearly.
   - For conceptual and comparative questions (e.g., Ensemble methods, Bagging vs Boosting vs Random Forests, reducing overfitting):
     Provide in-depth, rigorous explanations, clear comparisons, markdown tables, and practical examples.
3. Structure the document formally:
   # {deliv_title}
   ## Executive Summary & Objectives
   ## Question 1: [Topic/Question Title]
   ### Given Data & Problem Statement
   ### Step-by-Step Solution & Calculations
   ### Result & Interpretation
   (Repeat for all questions/sections)
   ## Conclusion & Summary of Findings
4. Be deep, rigorous, thorough, and exhaustive. Do NOT summarize or leave placeholders like 'Lorem ipsum' or 'Insert details here'. Provide real, substantive content that fulfills every question and guideline given in the email and attached documents.
5. NEVER USE RAW LATEX CODE (such as LaTeX brackets, frac, text commands, or array/matrix environments). Write all math, formulas, equations, metrics, and expressions in plain readable text (for example: 'TPR = TP / (TP + FP) = 50 / (50 + 10) = 0.833' and 'FPR = FP / (FP + TN) = 10 / (10 + 30) = 0.25'). For tables or matrices, use standard markdown table syntax (| Column 1 | Column 2 |).

Deliverable Document:"""
        try:
            # 1. Primary: execute with local Ollama (high capacity text generation)
            gen_res = await _call_ollama_for_deliverable_generation(gen_prompt, timeout=95.0)

            # 2. Resilient fallback if local Ollama times out
            if not gen_res or len(gen_res.strip()) < 100:
                logger.info("[EMAIL_ASSISTANT] Local Ollama deliverable generation empty, falling back to router...")
                gen_res = await route_generate(gen_prompt, task="chat", timeout=50.0)

            if gen_res and len(gen_res.strip()) > 100:
                deliv_content = gen_res.strip()
                data["deliverable_content"] = deliv_content
        except Exception as e:
            logger.warning(f"[EMAIL_ASSISTANT] Failed to generate AI deliverable content: {e}")

    if not deliv_content:
        deliv_content = f"# {deliv_title}\n\nComprehensive report and submission prepared according to requirements."

    file_url, actual_type = _generate_work_deliverable(deliv_title, deliv_content, deliverable_type=deliv_type, sender=sender)
    data["deliverable_url"] = file_url
    data["pdf_url"] = file_url
    data["deliverable_type"] = actual_type
    data["deliverable_title"] = deliv_title
    data["is_work_deliverable"] = True
    data["deliverable_content"] = deliv_content

    # Update draft reply to be a professional submission email attaching this deliverable
    clean_sender = sender.split("<")[0].strip().strip('"') if sender else "Professor"
    if "@" in clean_sender or not clean_sender:
        clean_sender = "Professor"
    log.draft_reply = (
        f"Dear {clean_sender},\n\n"
        f"Please find attached my completed {actual_type.upper()} submission for '{deliv_title}'. "
        f"I have reviewed all requirements and completed the work according to the provided instructions.\n\n"
        f"Please let me know if any further details or revisions are needed.\n\n"
        f"Best regards,\n{account_holder_name}"
    )

    log.extracted_data = data
    return file_url, actual_type, deliv_title


@router.post("/approve/{log_id}")
async def approve_email_action(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """User approval action: Executes the AI recommended task/meeting/bill and creates requested deliverable."""
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action not found")

    data = dict(log.extracted_data or {})
    category = log.category
    now = datetime.utcnow()

    # 1. Check if email requested a deliverable (report, PPT, document, analysis, etc.)
    combined = f"{log.subject} {log.snippet or ''}".lower()
    is_work = (
        data.get("is_work_deliverable")
        or bool(data.get("deliverable_content"))
        or any(k in combined for k in ["report", "ppt", "powerpoint", "slides", "document", "docx", "analyze", "create", "draft", "guidelines", "presentation"])
    )

    account_holder_name = "Roja Sebastian"
    if user:
        if user.full_name and "test" not in user.full_name.lower():
            account_holder_name = user.full_name
        elif user.user_nickname:
            account_holder_name = user.user_nickname

    file_url, actual_type, deliv_title = None, None, None
    if is_work or not data.get("deliverable_url"):
        file_url, actual_type, deliv_title = await _ensure_deliverable_created(
            log, db, account_holder_name=account_holder_name
        )
        data = log.extracted_data
        executed_item = f"Generated {actual_type.upper()} Deliverable '{deliv_title}'"
    else:
        file_url = data.get("deliverable_url") or data.get("pdf_url")
        actual_type = data.get("deliverable_type") or "pdf"
        deliv_title = data.get("deliverable_title") or log.subject
        executed_item = f"Executed {actual_type.upper()} Deliverable '{deliv_title}'"

    # 2. Also schedule task or calendar event if applicable
    if category in ("Action Item", "Security Alert") or is_work:
        task_title = deliv_title or data.get("task_title") or f"Action on email: {log.subject}"
        # Set default deadline at 6:00 AM in user timezone
        zone = ZoneInfo("Asia/Kolkata")
        target_date = datetime.now(zone).date() + timedelta(days=2)
        local_deadline = datetime.combine(target_date, datetime.min.time().replace(hour=6, minute=0), tzinfo=zone)
        deadline_utc = local_deadline.astimezone(timezone.utc).replace(tzinfo=None)

        db.add(
            Task(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title=task_title,
                status="completed" if is_work else "pending",
                priority=data.get("priority", "high"),
                source="email_assistant",
                deadline=deadline_utc,
            )
        )

    elif category == "Meeting Request":
        event_title = data.get("event_title") or log.subject
        db.add(
            CalendarEvent(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title=event_title,
                type="appointment",
                date=now + timedelta(days=2),
                notes=f"Approved from email (Sender: {log.sender})",
            )
        )

    elif category == "Billing/Invoice":
        bill_title = data.get("task_title") or log.subject
        amount = float(data.get("amount") or 0.0)
        db.add(
            Bill(
                id=str(uuid.uuid4()),
                user_id=user.id,
                name=bill_title,
                amount=amount,
                due_date=now + timedelta(days=7),
                is_paid=False,
            )
        )

    # 3. Notification
    db.add(
        Notification(
            id=str(uuid.uuid4()),
            user_id=user.id,
            title=f"Approved: {log.category}",
            body=f"{executed_item} from {log.sender}",
            type="info",
        )
    )

    log.status = "Executed"
    await db.commit()

    return {
        "status": "success",
        "message": f"Approved & Executed: {executed_item}",
        "log_id": log_id,
        "deliverable_url": file_url,
        "deliverable_type": actual_type,
        "deliverable_title": deliv_title,
        "draft_reply": log.draft_reply,
        "sender": log.sender,
        "subject": log.subject,
    }


@router.post("/dismiss/{log_id}")
async def dismiss_email_action(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """User dismisses the action recommendation."""
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action not found")

    log.status = "Dismissed"
    await db.commit()

    return {
        "status": "success",
        "message": f"Action dismissed for '{log.subject}'",
        "log_id": log_id,
    }


@router.delete("/logs")
async def clear_email_logs(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Clear action logs so user can start fresh."""
    stmt = delete(EmailActionLog).where(EmailActionLog.user_id == user.id)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "message": "All email action logs cleared."}


@router.post("/generate-pdf/{log_id}")
@router.post("/deliverable/{log_id}")
async def generate_deliverable_for_log(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate or retrieve a deliverable (PDF, PPTX, or DOCX) for an email action log."""
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action log not found")

    file_url, actual_type, deliv_title = await _ensure_deliverable_created(log, db)
    await db.commit()

    return {
        "status": "success",
        "deliverable_url": file_url,
        "deliverable_type": actual_type,
        "pdf_url": file_url,
        "title": deliv_title,
    }
