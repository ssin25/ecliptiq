"""
Zero-Cost Email OTP Authentication & 90-Day JWT Session Service.
Supports:
  - Standard SMTP STARTTLS (Gmail App Password, Brevo Free 300/day, Resend Free 3,000/mo, etc.)
  - Instant Local/Dev OTP preview when `SMTP_HOST` is not set yet so testing works out-of-the-box!
"""

from __future__ import annotations

import collections
import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

import jwt

from db import MultiUserDB, utc_now

logger = logging.getLogger("pandit_app.auth")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_production_env() -> bool:
    return (os.getenv("ECLIPTIQ_ENV") or "development").strip().lower() in ("prod", "production")


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter for OTP & LLM stream protection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, collections.deque[float]] = {}

    def check_and_record(self, key: str, max_hits: int, window_seconds: float) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._hits.get(key)
            if dq is None:
                dq = collections.deque()
                self._hits[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_hits:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                return False, retry_after
            dq.append(now)
            if len(self._hits) > 4096:
                stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


RATE_LIMITER = SlidingWindowRateLimiter()


def _jwt_secret() -> str:
    sec = (os.getenv("PANDIT_JWT_SECRET") or "").strip()
    if not sec or sec.startswith("change-this") or len(sec) < 24:
        if is_production_env():
            raise RuntimeError("PANDIT_JWT_SECRET must be set to a strong >=24-char secret when ECLIPTIQ_ENV=production.")
        # Deterministic local fallback derived from constant so local restarts preserve tokens
        sec = hashlib.sha256(b"vedic-pandit-local-dev-jwt-key-2026").hexdigest()
    return sec


def _hash_otp(email: str, otp: str) -> str:
    return hmac.new(_jwt_secret().encode("utf-8"), f"{email.lower().strip()}:{otp}".encode("utf-8"), hashlib.sha256).hexdigest()


def send_otp_email(email: str, otp: str) -> bool:
    """Send OTP via SMTP if configured; returns True if sent via real email, False if dev-mode."""
    smtp_host = (os.getenv("SMTP_HOST") or "").strip()
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASS") or "").strip()
    smtp_port = int(os.getenv("SMTP_PORT") or "587")
    smtp_from = (os.getenv("SMTP_FROM") or smtp_user or "ECLIPTIQ <noreply@ecliptiq.app>").strip()

    if not smtp_host or not smtp_user or not smtp_pass:
        if is_production_env():
            raise RuntimeError("SMTP email delivery must be configured when ECLIPTIQ_ENV=production.")
        logger.info("[DEV EMAIL OTP] To=%s | Code=%s (Configure SMTP_HOST in .env for live email delivery)", email, otp)
        return False

    msg = EmailMessage()
    msg["Subject"] = f"{otp} is your ECLIPTIQ verification code"
    msg["From"] = smtp_from
    msg["To"] = email
    msg.set_content(
        f"Hello,\n\nYour 6-digit verification code for ECLIPTIQ is: {otp}\n\n"
        "This code expires in 10 minutes. If you did not request it, you can ignore this email.\n"
    )
    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=12) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        logger.error("Sign-in email could not be sent: %s", type(exc).__name__)
        raise RuntimeError("We could not send your code. Please try again in a few minutes.") from exc
    return True


def request_email_otp(db: MultiUserDB, email: str, client_ip: str = "") -> dict[str, Any]:
    clean = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean):
        raise ValueError("Please enter a valid email address.")

    max_email = max(1, int(os.getenv("OTP_MAX_PER_EMAIL_10M") or "5"))
    ok_em, wait_em = RATE_LIMITER.check_and_record(f"otp_email:{clean}", max_email, 600.0)
    if not ok_em:
        raise PermissionError(f"Too many code requests for this email. Try again in {wait_em}s.")
    if client_ip:
        max_ip = max(3, int(os.getenv("OTP_MAX_PER_IP_10M") or "15"))
        ok_ip, wait_ip = RATE_LIMITER.check_and_record(f"otp_ip:{client_ip}", max_ip, 600.0)
        if not ok_ip:
            raise PermissionError(f"Too many verification requests from this network. Try again in {wait_ip}s.")

    otp = f"{secrets.randbelow(900000) + 100000:06d}"
    expires = (utc_now() + timedelta(minutes=10)).isoformat()
    db.upsert_otp(clean, _hash_otp(clean, otp), expires)
    sent_live = send_otp_email(clean, otp)
    resp: dict[str, Any] = {
        "email": clean,
        "delivery": "smtp_email" if sent_live else "dev_console_preview",
        "expires_in_seconds": 600,
    }
    if not sent_live and not is_production_env():
        resp["dev_otp_preview"] = otp
    return resp


def verify_email_otp_and_issue_jwt(db: MultiUserDB, email: str, otp: str) -> dict[str, Any]:
    clean = (email or "").strip().lower()
    code = (otp or "").strip()
    row = db.get_otp_row(clean)
    if not row:
        raise ValueError("No active verification code found for this email. Please request a new code.")
    if int(row["attempts"]) >= 5:
        db.delete_otp(clean)
        raise ValueError("Too many incorrect attempts. Please request a fresh verification code.")

    exp_dt = datetime.fromisoformat(row["expires_at"])
    if exp_dt.tzinfo is None:
        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    if utc_now() > exp_dt:
        db.delete_otp(clean)
        raise ValueError("Verification code expired. Please request a new code.")

    expected = _hash_otp(clean, code)
    if not hmac.compare_digest(expected, row["otp_hash"]):
        db.increment_otp_attempts(clean)
        raise ValueError("Incorrect 6-digit verification code.")

    db.delete_otp(clean)
    user = db.get_or_create_user_by_email(clean)
    now = utc_now()
    token = jwt.encode(
        {
            "sub": user["id"],
            "email": user["email"],
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(days=90)).timestamp()),
        },
        _jwt_secret(),
        algorithm="HS256",
    )
    profile = db.get_birth_profile(user["id"])
    return {
        "token": token,
        "user": user,
        "has_onboarded": profile is not None,
    }


def decode_auth_token(token: str) -> dict[str, Any]:
    raw = (token or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if not raw:
        raise ValueError("Missing authentication token.")
    return jwt.decode(raw, _jwt_secret(), algorithms=["HS256"])
