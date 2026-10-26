"""
Auth router — login, register, forgot password, profile.
"""
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from models.database import get_db, User

router = APIRouter()

# ─── Config ──────────────────────────────────────────────────────────────────
# The signing secret MUST be set via ROSE_SECRET_KEY environment variable.

SECRET_KEY = os.environ.get("ROSE_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("ROSE_SECRET_KEY environment variable is not set. Please set it before running.")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7   # 7 days
REFRESH_TOKEN_EXPIRE_DAYS = 30

# ─── Login rate limiting (in-memory, per identifier) ─────────────────────────
# Simple sliding window: max 10 attempts per identifier per 5 minutes.
# Good enough for a single-process deployment; use Redis for multi-worker.
import time as _time

_LOGIN_RATE_LIMIT_MAX_ATTEMPTS = 10
_LOGIN_RATE_LIMIT_WINDOW_SECONDS = 300
_login_attempts: dict[str, list[float]] = {}


def _check_login_rate_limit(identifier: str) -> None:
    key = identifier.strip().lower()
    now = _time.monotonic()
    window_start = now - _LOGIN_RATE_LIMIT_WINDOW_SECONDS
    attempts = [t for t in _login_attempts.get(key, []) if t > window_start]
    if len(attempts) >= _LOGIN_RATE_LIMIT_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please try again in a few minutes.",
        )
    attempts.append(now)
    _login_attempts[key] = attempts

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


# ─── Schemas ─────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    identifier: str  # email or username
    password: str

class RegisterRequest(BaseModel):
    full_name: str
    username: str
    email: str
    password: str
    otp: str

class CheckAvailabilityRequest(BaseModel):
    username: str
    email: str

class SendOtpRequest(BaseModel):
    email: str

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    user: dict

class PreferencesUpdate(BaseModel):
    ai_name: str | None = None
    user_nickname: str | None = None
    voice_id: str | None = None
    voice_speed: float | None = None
    gender: str | None = None
    clothing_size: str | None = None
    daily_checkin_enabled: bool | None = None
    daily_checkin_time: str | None = None
    daily_briefing_call_enabled: bool | None = None
    daily_briefing_call_time: str | None = None
    is_onboarded: bool | None = None
    wake_word: str | None = None
    wake_word_enabled: bool | None = None
    read_aloud_reply: bool | None = None
    default_reminder_channel: str | None = None
    location: str | None = None

class ForgotPasswordRequest(BaseModel):
    email: str

class RefreshRequest(BaseModel):
    refresh_token: str


# ─── Helpers ──────────────────────────────────────────────────────────────────

# ─── Password hashing ─────────────────────────────────────────────────────────
# PBKDF2-HMAC-SHA256 using only the standard library.
# We intentionally do NOT use passlib here: passlib 1.7.4 is incompatible with
# bcrypt >= 4.1 (`module 'bcrypt' has no attribute '__about__'`), which caused
# HTTP 500 on every register/login.

import re as _re
import random as _random
import smtplib
import string as _string
from email.mime.text import MIMEText

# ─── Email / username validation ─────────────────────────────────────────────

_EMAIL_RE = _re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_USERNAME_RE = _re.compile(r"^[A-Za-z0-9._\-]{3,30}$")


def is_valid_email(email: str) -> bool:
    return bool(email and _EMAIL_RE.match(email.strip()))


def is_valid_username(username: str) -> bool:
    return bool(username and 3 <= len(username) <= 30 and _USERNAME_RE.match(username))


# ─── Password-reset OTP (in-process, transient) ──────────────────────────────
# A 6-digit code per email, TTL 10 minutes. Stored hashed to avoid leaking the
# code in logs/memory dumps. Single-process assumption matches the rest of the
# in-memory rate limiter in this module.

_OTP_TTL_SECONDS = 600
_password_reset_otps: dict[str, dict] = {}


def _generate_otp() -> str:
    return "".join(_random.choices(_string.digits, k=6))


def _store_otp(email: str) -> str:
    code = _generate_otp()
    _password_reset_otps[email.strip().lower()] = {
        "code_hash": hashlib.sha256(code.encode()).hexdigest(),
        "expires_at": _time.time() + _OTP_TTL_SECONDS,
    }
    return code


def _verify_otp(email: str, code: str) -> bool:
    entry = _password_reset_otps.get(email.strip().lower())
    if not entry:
        return False
    if _time.time() > entry["expires_at"]:
        _password_reset_otps.pop(email.strip().lower(), None)
        return False
    if not hmac.compare_digest(
        hashlib.sha256(code.strip().encode()).hexdigest(), entry["code_hash"]
    ):
        return False
    return True


def _clear_otp(email: str) -> None:
    _password_reset_otps.pop(email.strip().lower(), None)


# ─── Email sender (OTP) ──────────────────────────────────────────────────────
# Credentials come from the environment ONLY — never hard-coded.

def _smtp_config() -> dict:
    return {
        "host": os.environ.get("ROSE_SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.environ.get("ROSE_SMTP_PORT", "587")),
        "user": os.environ.get("ROSE_SMTP_USER"),
        "password": os.environ.get("ROSE_SMTP_PASSWORD"),
        "from_addr": os.environ.get("ROSE_MAIL_FROM", "noreply@rose-ai.app"),
    }


def send_otp_email(to_email: str, otp: str) -> bool:
    """Send the OTP via SMTP. Returns False (without raising) if mail is not
    configured — the API still behaves gracefully (OP privacy)."""
    cfg = _smtp_config()
    if not cfg["password"] or not cfg["user"]:
        # Dev fallback: log the OTP at INFO but never as a full key. In
        # production, set ROSE_SMTP_USER / ROSE_SMTP_PASSWORD.
        from loguru import logger
        logger.info(f"[AUTH] SMTP not configured — OTP for {to_email} would be sent in production.")
        return False
    subject = "ROSE Password Reset Code"
    body = (
        f"Hello,\n\n"
        f"Your ROSE password reset code is:\n\n"
        f"    {otp}\n\n"
        f"This code expires in 10 minutes. If you did not request a reset, "
        f"ignore this email.\n\n— ROSE"
    )
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = cfg["from_addr"]
    msg["To"] = to_email
    try:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
            server.ehlo()
            if cfg["port"] == 587:
                server.starttls()
                server.ehlo()
            server.login(cfg["user"], cfg["password"])
            server.sendmail(cfg["from_addr"], [to_email], msg.as_string())
        return True
    except Exception as e:
        from loguru import logger
        logger.warning(f"[AUTH] OTP email sending failed (non-fatal): {type(e).__name__}")
        return False


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not stored:
        return False
    parts = stored.split("$")
    if len(parts) == 3 and parts[0] == "pbkdf2":
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(parts[1]), 100_000
        )
        return hmac.compare_digest(dk.hex(), parts[2])
    # Legacy bcrypt rows written by an earlier passlib-based version.
    try:
        import bcrypt
        return bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))
    except (ValueError, ImportError):
        return False

def create_token(data: dict, expire_minutes: int) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=expire_minutes)
    return jwt.encode({**data, "exp": exp}, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> str | None:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") == "refresh":
            # Refresh tokens must never be accepted as access tokens.
            return None
        return payload.get("sub")
    except Exception:
        return None


def user_to_dict(user: User) -> dict:
    return {
        "id": user.id, "full_name": user.full_name, "username": user.username,
        "email": user.email, "is_onboarded": user.is_onboarded,
        "ai_name": user.ai_name, "user_nickname": user.user_nickname,
        "voice_id": user.voice_id, "voice_speed": user.voice_speed,
        "gender": user.gender,
        "daily_checkin_enabled": user.daily_checkin_enabled,
        "daily_checkin_time": user.daily_checkin_time,
        "daily_briefing_call_enabled": getattr(user, "daily_briefing_call_enabled", False),
        "daily_briefing_call_time": getattr(user, "daily_briefing_call_time", None),
        "wake_word": user.wake_word,
        "wake_word_enabled": user.wake_word_enabled,
        "read_aloud_reply": user.read_aloud_reply,
        "default_reminder_channel": getattr(user, "default_reminder_channel", "call"),
        "location": getattr(user, "location", None),
        "quiet_hours_start": getattr(user, "quiet_hours_start", "22:00"),
        "quiet_hours_end": getattr(user, "quiet_hours_end", "07:00"),
    }

async def get_current_user(token: str = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)) -> User:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token")
        if payload.get("type") == "refresh":
            # Refresh tokens must never be accepted for API access.
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, db: AsyncSession = Depends(get_db)):
    _check_login_rate_limit(req.identifier)

    identifier = req.identifier.strip()
    if not identifier or not req.password:
        raise HTTPException(status_code=400, detail="Identifier and password are required")

    # Find by email or username
    result = await db.execute(
        select(User).where(
            (User.email == identifier) | (User.username == identifier)
        )
    )
    user = result.scalar_one_or_none()

    if not user or not verify_password(req.password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Invalid credentials")

    access_token = create_token({"sub": user.id}, ACCESS_TOKEN_EXPIRE_MINUTES)
    refresh_token = create_token({"sub": user.id, "type": "refresh"}, REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60)

    return {"access_token": access_token, "refresh_token": refresh_token, "user": user_to_dict(user)}

@router.post("/check-availability")
async def check_availability(req: CheckAvailabilityRequest, db: AsyncSession = Depends(get_db)):
    if req.email:
        email = req.email.strip().lower()
        res = await db.execute(select(User).where(User.email == email))
        if res.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Email already exists")
    
    if req.username:
        username = req.username.strip()
        res = await db.execute(select(User).where(User.username == username))
        if res.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Username already exists")
            
    return {"ok": True}

@router.post("/send-registration-otp")
async def send_registration_otp(req: SendOtpRequest, db: AsyncSession = Depends(get_db)):
    email = req.email.strip().lower()
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
        
    res = await db.execute(select(User).where(User.email == email))
    if res.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Email already exists")
        
    otp = _store_otp(email)
    send_otp_email(email, otp)
    return {"ok": True, "message": "Verification code sent"}

@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(req: RegisterRequest, db: AsyncSession = Depends(get_db)):
    # Server-side validation (defense in depth — the app also validates).
    full_name = req.full_name.strip()
    username = req.username.strip()
    email = req.email.strip().lower()

    # ── Cheap format validation FIRST ────────────────────────────────────────
    # Ordering matters: these checks are pure and side-effect free, so a typo in
    # the username reports the *username* problem instead of a confusing
    # "verification code" error. The OTP is only looked at once the request is
    # otherwise well-formed.
    if not full_name:
        raise HTTPException(status_code=400, detail="Full name is required")
    if len(full_name) > 200:
        raise HTTPException(status_code=400, detail="Full name is too long")
    if not is_valid_username(username):
        raise HTTPException(
            status_code=400,
            detail="Username must be 3-30 characters (letters, numbers, '.', '_' or '-')",
        )
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
    # Basic password policy
    if len(req.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    # ── Now verify the emailed code ──────────────────────────────────────────
    if not _verify_otp(email, req.otp):
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")

    # Check uniqueness
    result = await db.execute(
        select(User).where((User.email == email) | (User.username == username))
    )
    if result.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Username or email already exists")

    user = User(
        id=str(uuid.uuid4()),
        full_name=full_name,
        username=username,
        email=email,
        hashed_password=hash_password(req.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    
    # Clear OTP so it can't be reused
    _clear_otp(email)

    access_token = create_token({"sub": user.id}, ACCESS_TOKEN_EXPIRE_MINUTES)
    refresh_token = create_token({"sub": user.id, "type": "refresh"}, REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60)

    return {"access_token": access_token, "refresh_token": refresh_token, "user": user_to_dict(user)}


@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Generate a 6-digit OTP and email it to the user's address IF it is a
    registered account. Returns a generic response regardless."""
    email = req.email.strip().lower()
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    smtp_configured = bool(_smtp_config()["password"] and _smtp_config()["user"])
    otp = None
    sent = False
    if user is not None:
        otp = _store_otp(email)
        sent = send_otp_email(email, otp)

    if user is not None and not sent and not smtp_configured and otp:
        # Dev fallback (no SMTP): surface the code so the flow is usable
        # locally. Never returned when SMTP is configured.
        return {
            "message": "OTP generated (development mode — no SMTP configured).",
            "dev_otp": otp,
        }

    return {"message": "If this email exists, a reset code has been sent."}


class VerifyOtpRequest(BaseModel):
    email: str
    code: str


@router.post("/verify-otp")
async def verify_otp(req: VerifyOtpRequest):
    email = req.email.strip().lower()
    if not is_valid_email(email) or not req.code.strip():
        raise HTTPException(status_code=400, detail="Email and code are required")
    if not _verify_otp(email, req.code.strip()):
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    return {"ok": True}


class ResetPasswordRequest(BaseModel):
    email: str
    code: str
    new_password: str


@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Verify the OTP and set a new password."""
    email = req.email.strip().lower()
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
    if len(req.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if not _verify_otp(email, req.code.strip()):
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    user.hashed_password = hash_password(req.new_password)
    await db.commit()
    _clear_otp(email)
    return {"ok": True, "message": "Password updated. You can now log in."}


class ChangePasswordRequest(BaseModel):
    email: str
    code: str
    new_password: str


@router.post("/change-password")
async def change_password(
    req: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Change the password for the currently logged-in user using the OTP that
    was sent to their own email (used from Settings)."""
    email = user.email.strip().lower()
    if not req.email.strip().lower() == email:
        raise HTTPException(status_code=400, detail="Email does not match your account")
    if len(req.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if not _verify_otp(email, req.code.strip()):
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    user.hashed_password = hash_password(req.new_password)
    await db.commit()
    _clear_otp(email)
    return {"ok": True, "message": "Password updated."}


@router.post("/refresh")
async def refresh_token(req: RefreshRequest, db: AsyncSession = Depends(get_db)):
    try:
        payload = jwt.decode(req.refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        user_id = payload.get("sub")
        access_token = create_token({"sub": user_id}, ACCESS_TOKEN_EXPIRE_MINUTES)
        return {"access_token": access_token}
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")


@router.get("/profile")
async def get_profile(user: User = Depends(get_current_user)):
    return user_to_dict(user)


@router.patch("/profile")
async def update_profile(
    prefs: PreferencesUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    update_data = prefs.model_dump(exclude_none=True)
    for key, value in update_data.items():
        setattr(user, key, value)
    await db.commit()
    await db.refresh(user)

    # Re-schedule or cancel the briefing call cron job based on settings
    from core.scheduler.task_scheduler import scheduler
    job_id = f"briefing_call_{user.id}"
    if user.daily_briefing_call_enabled and user.daily_briefing_call_time:
        try:
            hour, minute = map(int, user.daily_briefing_call_time.split(":"))
            scheduler.schedule_cron(
                job_id=job_id,
                hour=hour,
                minute=minute,
                payload={
                    "type": "incoming_call",
                    "title": "ROSE Daily Briefing",
                    "briefing": True,
                    "channel": "call",
                    "call_type": "check_in",
                    "auto_open_voice": False,
                    "user_id": user.id,
                },
            )
        except Exception as e:
            from loguru import logger
            logger.warning(f"Failed to schedule briefing call for {user.id}: {e}")
    else:
        if scheduler.scheduler.get_job(job_id):
            scheduler.scheduler.remove_job(job_id)

    return user_to_dict(user)


@router.delete("/account")
async def delete_account(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete user account and all associated personal data."""
    from sqlalchemy import delete as sqldelete
    import models.database as md
    from loguru import logger

    user_id = user.id

    # List of models with direct user_id
    user_models = [
        "Expense", "BillPayment", "Bill", "MedicationLog", "Medication",
        "CalendarEvent", "InventoryItem", "ShoppingItem", "MonthlyBudget", "DailyBudget",
        "Memory", "SemanticMemoryIndex", "ReminderCall", "Reminder", "Habit", "TimelineEvent",
        "Task", "Notification", "ExtractedItem", "Preference", "Profile", "Routine",
        "ForgetfulnessPattern", "Contact", "Session"
    ]

    for model_name in user_models:
        model = getattr(md, model_name, None)
        if model is not None and hasattr(model, "user_id"):
            try:
                await db.execute(sqldelete(model).where(model.user_id == user_id))
            except Exception as e:
                logger.debug(f"[DELETE_ACCOUNT] Clean {model_name} failed: {e}")

    # Clean conversations and messages
    try:
        conv_ids = (await db.execute(select(md.Conversation.id).where(md.Conversation.user_id == user_id))).scalars().all()
        if conv_ids:
            await db.execute(sqldelete(md.Message).where(md.Message.conversation_id.in_(conv_ids)))
        await db.execute(sqldelete(md.Conversation).where(md.Conversation.user_id == user_id))
    except Exception as e:
        logger.debug(f"[DELETE_ACCOUNT] Clean conversations failed: {e}")

    # Remove scheduler cron/one-off jobs for user
    from core.scheduler.task_scheduler import scheduler
    for job_id in [f"briefing_call_{user_id}", f"checkin_{user_id}"]:
        if scheduler.scheduler.get_job(job_id):
            try:
                scheduler.scheduler.remove_job(job_id)
            except Exception:
                pass

    # Delete User record
    await db.delete(user)
    await db.commit()

    return {"ok": True, "message": "Account and all associated data permanently deleted."}
