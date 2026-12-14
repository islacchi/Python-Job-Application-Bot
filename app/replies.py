"""Detect employer replies in Gmail via IMAP and advance application stages."""

from __future__ import annotations

import imaplib
from collections.abc import Iterable
from datetime import datetime, timedelta
from email import message_from_bytes
from email.utils import getaddresses

from src.db import init_db, update_application_tracking

IMAP_HOST = "imap.gmail.com"


def extract_senders(raw_headers: Iterable[bytes]) -> set[str]:
    """Return lower-cased sender addresses from raw From headers."""
    senders: set[str] = set()
    for raw in raw_headers:
        try:
            message = message_from_bytes(raw)
        except Exception:  # noqa: BLE001 - ignore malformed headers
            continue
        for _, address in getaddresses([str(message.get("From", ""))]):
            address = (address or "").strip().lower()
            if "@" in address:
                senders.add(address)
    return senders


def mark_replied(conn, senders: Iterable[str]) -> list[str]:
    """Move matching applications from 'applied' to 'replied'.

    Returns the recipients that were updated. Closed stages are untouched.
    """
    normalized = sorted({str(sender).strip().lower() for sender in senders if str(sender).strip()})
    if not normalized:
        return []
    placeholders = ", ".join("?" for _ in normalized)
    rows = conn.execute(
        f"SELECT id, recipient_email FROM applications "
        f"WHERE lower(recipient_email) IN ({placeholders}) AND stage = 'applied'",
        normalized,
    ).fetchall()
    updated = []
    for row in rows:
        update_application_tracking(conn, int(row["id"]), stage="replied")
        updated.append(row["recipient_email"])
    return updated


def fetch_senders(
    address: str,
    password: str,
    since_days: int = 7,
    host: str = IMAP_HOST,
) -> set[str]:
    """Read recent Inbox senders over IMAP (headers only)."""
    since = (datetime.now().astimezone() - timedelta(days=max(1, since_days))).strftime(
        "%d-%b-%Y"
    )
    try:
        conn = imaplib.IMAP4_SSL(host, timeout=30)
    except OSError as exc:
        raise RuntimeError(f"Could not reach Gmail IMAP: {exc}") from exc
    try:
        try:
            conn.login(address, password)
        except imaplib.IMAP4.error as exc:
            raise RuntimeError(
                "Gmail IMAP login failed. Use a Gmail App Password (not your normal "
                "password) with 2-Step Verification enabled."
            ) from exc
        status, data = conn.select("INBOX", readonly=True)
        if status != "OK":
            raise RuntimeError(f"Could not open the Inbox: {data}")
        status, data = conn.search(None, f"(SINCE {since})")
        headers: list[bytes] = []
        raw_ids = data[0] if data and data[0] is not None else b""
        for message_id in raw_ids.split():
            status, parts = conn.fetch(
                message_id.decode(), "(BODY.PEEK[HEADER.FIELDS (FROM)])"
            )
            for part in parts:
                if isinstance(part, tuple) and part[1]:
                    headers.append(part[1])
        return extract_senders(headers)
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


def scan_replies(
    db_path: str,
    address: str,
    password: str,
    since_days: int = 7,
) -> dict:
    """Scan the Inbox and advance matching applications to 'replied'."""
    senders = fetch_senders(address, password, since_days)
    conn = init_db(db_path)
    try:
        updated = mark_replied(conn, senders)
    finally:
        conn.close()
    return {"senders": len(senders), "matched": len(updated), "recipients": updated}
