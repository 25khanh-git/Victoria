"""Small pure helpers (no network), all covered by tests."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta
from typing import Iterable, Optional

from app import config

TIME_FMT = "%Y-%m-%d %H:%M:%S"


def now() -> datetime:
    """Current time in the hotel's timezone (servers run in UTC)."""
    return datetime.now(config.TZ)


def fmt_time(dt: datetime) -> str:
    return dt.astimezone(config.TZ).strftime(TIME_FMT)


def parse_time(value: str) -> Optional[datetime]:
    """Parse a time written by this app (local time, no offset). Empty -> None."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, TIME_FMT).replace(tzinfo=config.TZ)
    except ValueError:
        return None


def sheet_serial_to_datetime(serial: float) -> datetime:
    """Google Sheets stores dates as days since 1899-12-30 in the spreadsheet's timezone."""
    return datetime(1899, 12, 30, tzinfo=config.TZ) + timedelta(days=float(serial))


def strip_accents(text: str) -> str:
    """'Nhận XONG đ' -> 'Nhan XONG d' so commands work with or without Vietnamese accents."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(text).lower()).strip()


TICKET_ID_RE = re.compile(r"^T-(\d{8})-(\d{3,})$")


def next_ticket_id(existing_ids: Iterable[str], when: datetime) -> str:
    """T-YYYYMMDD-xxx, counting up within the day.

    Uniqueness: only one process creates tickets (single Railway instance) and ticket
    creation runs under a lock, so reading the max and adding one cannot race.
    """
    day = when.strftime("%Y%m%d")
    highest = 0
    for tid in existing_ids:
        m = TICKET_ID_RE.match(str(tid).strip())
        if m and m.group(1) == day:
            highest = max(highest, int(m.group(2)))
    return f"T-{day}-{highest + 1:03d}"


def sanitize_guest_text(text: str, limit: int = 2000) -> str:
    """Guest text goes inside <guest_message> tags: stop it from closing the tag itself."""
    text = re.sub(r"</?\s*guest_message\s*>", "", text or "", flags=re.IGNORECASE)
    return text.strip()[:limit]


def strip_contact_info(text: str) -> str:
    """Remove phone numbers and emails before text is sent to the LLM."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", text)
    text = re.sub(r"(?<!\d)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\d)", "[phone]", text)
    return text


def normalize_room(room: Optional[str]) -> str:
    """'Phòng 302', 'room #302 ', '302' -> '302'. Anything without digits is kept as typed."""
    if room is None:
        return ""
    room = str(room).strip()
    m = re.search(r"\d{2,4}[A-Za-z]?", room)
    return m.group(0).upper() if m else room


def next_seq_id(prefix: str, existing_ids: Iterable[str], width: int = 4) -> str:
    """F-0001, F-0002, ... (the highest existing number + 1)."""
    highest = 0
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    for value in existing_ids:
        m = pattern.match(str(value).strip())
        if m:
            highest = max(highest, int(m.group(1)))
    return f"{prefix}-{highest + 1:0{width}d}"


def hours_between(start: Optional[datetime], end: Optional[datetime]) -> Optional[float]:
    if not start or not end:
        return None
    return (end - start).total_seconds() / 3600
