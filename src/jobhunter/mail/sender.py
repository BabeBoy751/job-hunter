"""SMTP sender with dry-run (.eml files) fallback."""
from __future__ import annotations

import logging
import os
import re
import smtplib
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

log = logging.getLogger(__name__)
OUT_DIR = Path("out/mail")


def addresses() -> tuple[str, str]:
    user = os.environ.get("GMAIL_USER", "")
    return user, os.environ.get("MAIL_TO") or user


def _slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:50]
    return s or "mail"


def write_eml(msg: EmailMessage, out_dir: Path | None = None) -> Path:
    d = Path(out_dir) if out_dir else OUT_DIR
    d.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = d / f"{ts}_{_slug(str(msg['Subject']))}.eml"
    path.write_bytes(bytes(msg))
    return path


def send(msg: EmailMessage) -> str:
    """Send (or dry-run) a message; returns its Message-ID."""
    mid = msg["Message-ID"]
    user, pw = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD")
    if os.environ.get("JH_DRY_RUN") == "1" or not (user and pw):
        log.info("dry-run: wrote %s", write_eml(msg))
        return mid
    for attempt in (1, 2):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
                s.login(user, pw)
                s.send_message(msg)
            log.info("sent %s", mid)
            return mid
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, ConnectionError) as ex:
            if attempt == 2:
                raise
            log.warning("transient SMTP error (%s), retrying", ex)
            time.sleep(3)
        except smtplib.SMTPResponseException as ex:
            if attempt == 2 or not 400 <= ex.smtp_code < 500:
                raise
            log.warning("SMTP %s, retrying", ex.smtp_code)
            time.sleep(3)
    return mid
