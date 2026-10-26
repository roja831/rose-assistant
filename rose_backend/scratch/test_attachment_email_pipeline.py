import asyncio
import os
import sys
import io
import email
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage

# Set stdout encoding to UTF-8
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# Ensure backend root is on sys.path
sys.path.insert(0, r"b:\Rose Final 2026\rose_backend")

from dotenv import load_dotenv
load_dotenv(r"b:\Rose Final 2026\rose_backend\.env")

from api.modules.email_assistant import (
    _extract_email_content_and_attachments,
    _analyze_email_with_ai,
)

def create_sample_pdf_bytes() -> bytes:
    """Generate in-memory PDF with invoice information."""
    import reportlab.pdfgen.canvas as canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(100, 750, "CLOUD HOSTING INVOICE #9982")
    c.drawString(100, 720, "Client: Roja Sebastian")
    c.drawString(100, 690, "Description: Dedicated GPU Cluster Subscription (October 2026)")
    c.drawString(100, 660, "Total Amount Due: $350.00")
    c.drawString(100, 630, "Due Date: 2026-11-05")
    c.drawString(100, 600, "Please pay before the due date to avoid service interruption.")
    c.save()
    buf.seek(0)
    return buf.read()

def create_sample_png_bytes() -> bytes:
    """Return a 1x1 valid PNG image bytes."""
    import base64
    b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    return base64.b64decode(b64)

async def test_pdf_attachment_flow():
    print("\n--- TEST 1: PDF Attachment Ingestion & Ollama Extraction ---")
    msg = MIMEMultipart()
    msg["Subject"] = "Your Monthly Hosting Bill"
    msg["From"] = "billing@cloudservers.io"
    msg["To"] = "roja.seb.2004@gmail.com"
    msg.attach(MIMEText("Please find your attached October invoice for cloud services.", "plain"))

    pdf_bytes = create_sample_pdf_bytes()
    pdf_part = MIMEApplication(pdf_bytes, _subtype="pdf")
    pdf_part.add_header("Content-Disposition", "attachment", filename="Cloud_Invoice_9982.pdf")
    msg.attach(pdf_part)

    extracted = _extract_email_content_and_attachments(msg)
    print(f"Extracted Body: {extracted['body']}")
    print(f"Detected Attachments: {extracted['attachment_names']}")
    print(f"Extracted PDF Text Snippet:\n{extracted['attachment_text'][:200]}...")

    assert "Cloud_Invoice_9982.pdf" in extracted["attachment_names"]
    assert "350.00" in extracted["attachment_text"]

    ai_data = await _analyze_email_with_ai(
        sender="billing@cloudservers.io",
        subject="Your Monthly Hosting Bill",
        body=extracted["body"],
        attachment_text=extracted["attachment_text"],
        images_b64=extracted["images_b64"],
        attachment_names=extracted["attachment_names"],
        account_holder_name="Roja Sebastian",
    )

    print(f"\nOllama Category: {ai_data.get('category')}")
    print(f"Ollama Amount: {ai_data.get('amount')}")
    print(f"Ollama Due Date: {ai_data.get('due_date')}")
    print(f"Ollama Summary: {ai_data.get('action_summary')}")
    print(f"Is Action Required: {ai_data.get('is_action_required')}")

    assert ai_data.get("category") == "Billing/Invoice" or "bill" in (ai_data.get("action_summary") or "").lower(), "Category was not billing"
    assert ai_data.get("amount") == 350.0 or "350" in str(ai_data), "Amount $350 was not extracted"
    print("[SUCCESS] PDF Attachment flow passed!")

async def test_image_attachment_flow():
    print("\n--- TEST 2: Image Attachment Ingestion & Vision Flow ---")
    msg = MIMEMultipart()
    msg["Subject"] = "Receipt for equipment purchase"
    msg["From"] = "store@electronics.com"
    msg["To"] = "roja.seb.2004@gmail.com"
    msg.attach(MIMEText("Here is the receipt image for your recent purchase.", "plain"))

    png_bytes = create_sample_png_bytes()
    img_part = MIMEImage(png_bytes, name="receipt_01.png")
    img_part.add_header("Content-Disposition", "attachment", filename="receipt_01.png")
    msg.attach(img_part)

    extracted = _extract_email_content_and_attachments(msg)
    print(f"Extracted Body: {extracted['body']}")
    print(f"Detected Attachments: {extracted['attachment_names']}")
    print(f"Number of base64 images extracted: {len(extracted['images_b64'])}")

    assert "receipt_01.png" in extracted["attachment_names"]
    assert len(extracted["images_b64"]) == 1

    ai_data = await _analyze_email_with_ai(
        sender="store@electronics.com",
        subject="Receipt for equipment purchase",
        body=extracted["body"],
        attachment_text=extracted["attachment_text"],
        images_b64=extracted["images_b64"],
        attachment_names=extracted["attachment_names"],
        account_holder_name="Roja Sebastian",
    )

    print(f"\nOllama Category: {ai_data.get('category')}")
    print(f"Ollama Summary: {ai_data.get('action_summary')}")
    print(f"Draft Reply Preview: {ai_data.get('draft_reply')[:150]}...")
    assert ai_data.get("category") is not None
    print("[SUCCESS] Image Attachment flow passed!")

async def main():
    print("==================================================")
    print("STARTING EMAIL ATTACHMENT PIPELINE VERIFICATION")
    print("==================================================")
    await test_pdf_attachment_flow()
    await test_image_attachment_flow()
    print("\n==================================================")
    print("ALL ATTACHMENT TESTS COMPLETED SUCCESSFULLY!")
    print("==================================================")

if __name__ == "__main__":
    asyncio.run(main())
