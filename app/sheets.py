"""The only module that talks to Google Sheets.

Swapping Sheets for a real database later means rewriting this file only: the rest of the
app calls the small functions at the bottom and never touches gspread.

All values are written as plain text (RAW) so that reading them back never depends on the
spreadsheet's locale (for example "0,85" vs "0.85" or dd/mm vs mm/dd dates).
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional

import gspread
from gspread.utils import ValueRenderOption, rowcol_to_a1

from app import config
from app.models import OPEN_STATUSES, Feedback, StaffMember, Ticket
from app.utils import (
    fmt_time,
    next_seq_id,
    normalize,
    normalize_room,
    now,
    sheet_serial_to_datetime,
)

log = logging.getLogger(__name__)

FEEDBACK_TAB = "Feedback"
TICKETS_TAB = "Tickets"
STAFF_TAB = "Staff"

HEADERS: dict[str, list[str]] = {
    FEEDBACK_TAB: [
        "id", "created_at", "source", "source_ref", "room", "message", "contact",
        "processed", "attempts", "label_category", "label_urgency",
    ],
    TICKETS_TAB: list(Ticket.model_fields.keys()),
    STAFF_TAB: ["category", "name", "zalo_chat_id", "is_manager"],
}

_lock = threading.RLock()
_spreadsheet: Optional[gspread.Spreadsheet] = None
_worksheets: dict[str, gspread.Worksheet] = {}


def spreadsheet() -> gspread.Spreadsheet:
    global _spreadsheet
    with _lock:
        if _spreadsheet is None:
            config.require("GOOGLE_SHEET_ID")
            client = gspread.service_account_from_dict(config.service_account_info())
            _spreadsheet = client.open_by_key(config.GOOGLE_SHEET_ID)
        return _spreadsheet


def worksheet(name: str) -> gspread.Worksheet:
    with _lock:
        if name not in _worksheets:
            _worksheets[name] = spreadsheet().worksheet(name)
        return _worksheets[name]


# --- Generic table helpers ----------------------------------------------------------------


def _read(name: str) -> tuple[list[str], list[dict[str, str]]]:
    """Return (header, rows). Each row dict carries its sheet row number in '_row'."""
    values = worksheet(name).get_all_values()
    if not values:
        return [], []
    header = [h.strip() for h in values[0]]
    rows = []
    for i, raw in enumerate(values[1:], start=2):
        if not any(cell.strip() for cell in raw):
            continue
        row = {h: (raw[j] if j < len(raw) else "") for j, h in enumerate(header) if h}
        row["_row"] = i
        rows.append(row)
    return header, rows


def _append(name: str, record: dict[str, Any]) -> None:
    header = _read_header(name)
    values = ["" if record.get(h) is None else str(record.get(h, "")) for h in header]
    worksheet(name).append_row(values, value_input_option="RAW", insert_data_option="INSERT_ROWS")


def _read_header(name: str) -> list[str]:
    return [h.strip() for h in worksheet(name).row_values(1)]


def _update_row(name: str, header: list[str], row_number: int, fields: dict[str, Any]) -> None:
    data = []
    for key, value in fields.items():
        if key not in header:
            raise KeyError(f"Cột '{key}' không có trong tab {name}. Chạy scripts/setup_sheet.py.")
        col = header.index(key) + 1
        data.append({"range": rowcol_to_a1(row_number, col), "values": [["" if value is None else str(value)]]})
    if data:
        worksheet(name).batch_update(data, value_input_option="RAW")


def ensure_tabs() -> list[str]:
    """Create missing tabs and missing header columns. Safe to run many times."""
    changes = []
    with _lock:
        book = spreadsheet()
        existing = {ws.title: ws for ws in book.worksheets()}
        for name, wanted in HEADERS.items():
            if name not in existing:
                ws = book.add_worksheet(title=name, rows=1000, cols=max(len(wanted), 10))
                ws.update([wanted], "A1", value_input_option="RAW")
                ws.freeze(rows=1)
                changes.append(f"tạo tab {name}")
                continue
            ws = existing[name]
            header = [h.strip() for h in ws.row_values(1)]
            missing = [h for h in wanted if h not in header]
            if missing:
                start = len(header) + 1
                if ws.col_count < start + len(missing) - 1:
                    ws.add_cols(start + len(missing) - 1 - ws.col_count)
                ws.update([missing], rowcol_to_a1(1, start), value_input_option="RAW")
                changes.append(f"thêm cột {', '.join(missing)} vào {name}")
        _worksheets.clear()
    return changes


# --- Feedback -----------------------------------------------------------------------------


def _to_feedback(row: dict[str, str]) -> Feedback:
    return Feedback(
        id=row.get("id", ""),
        created_at=row.get("created_at", ""),
        source=row.get("source", "") or "form",
        source_ref=row.get("source_ref", ""),
        room=row.get("room", ""),
        message=row.get("message", ""),
        contact=row.get("contact", ""),
        processed=row.get("processed", ""),
        attempts=int(row.get("attempts") or 0),
    )


def add_feedback(message: str, room: str = "", source: str = "manual", source_ref: str = "",
                 contact: str = "", created_at: str = "") -> str:
    """Add one feedback row (used by the form importer, scripts and tests)."""
    with _lock:
        _, rows = _read(FEEDBACK_TAB)
        fid = next_seq_id("F", (r.get("id", "") for r in rows))
        _append(FEEDBACK_TAB, {
            "id": fid,
            "created_at": created_at or fmt_time(now()),
            "source": source,
            "source_ref": source_ref,
            "room": room,
            "message": message,
            "contact": contact,
            "processed": "",
            "attempts": "0",
        })
        return fid


def import_form_responses() -> int:
    """Copy new Google Form answers into the Feedback tab.

    The form must ask, in this order: room number, feedback, contact (optional).
    Google writes them to columns B, C, D after the timestamp in column A. We read by
    position, not by header text, so renaming a question never breaks the import.
    """
    if not config.FORM_TAB_NAME:
        return 0
    with _lock:
        try:
            ws = worksheet(config.FORM_TAB_NAME)
        except gspread.WorksheetNotFound:
            log.debug("Form tab '%s' not found, skipping import", config.FORM_TAB_NAME)
            return 0
        values = ws.get_all_values(value_render_option=ValueRenderOption.unformatted)
        _, feedback_rows = _read(FEEDBACK_TAB)
        imported = {
            r.get("source_ref", "") for r in feedback_rows if r.get("source_ref", "").startswith("form:")
        }
        count = 0
        for i, raw in enumerate(values[1:], start=2):
            ref = f"form:{i}"
            if ref in imported:
                continue
            cells = list(raw) + [""] * 4
            stamp, room, message, contact = cells[0], cells[1], cells[2], cells[3]
            message = str(message).strip()
            if not message:
                continue
            try:
                created = fmt_time(sheet_serial_to_datetime(float(stamp)))
            except (TypeError, ValueError):
                created = fmt_time(now())
            add_feedback(message, room=normalize_room(str(room)), source="form",
                         source_ref=ref, contact=str(contact).strip(), created_at=created)
            count += 1
        return count


def get_unprocessed_feedback() -> list[Feedback]:
    _, rows = _read(FEEDBACK_TAB)
    return [_to_feedback(r) for r in rows if not r.get("processed", "").strip() and r.get("message")]


def _feedback_row(feedback_id: str) -> tuple[list[str], dict[str, str]]:
    header, rows = _read(FEEDBACK_TAB)
    for r in rows:
        if r.get("id") == feedback_id:
            return header, r
    raise KeyError(f"Không tìm thấy feedback {feedback_id}")


def mark_processed(feedback_id: str, value: str = "TRUE") -> None:
    with _lock:
        header, row = _feedback_row(feedback_id)
        _update_row(FEEDBACK_TAB, header, row["_row"], {"processed": value})


def record_failure(feedback_id: str) -> int:
    """Count one failed attempt; returns the new count. The row stays unprocessed for a retry."""
    with _lock:
        header, row = _feedback_row(feedback_id)
        attempts = int(row.get("attempts") or 0) + 1
        _update_row(FEEDBACK_TAB, header, row["_row"], {"attempts": attempts})
        return attempts


# --- Tickets ------------------------------------------------------------------------------


def _to_ticket(row: dict[str, str]) -> Optional[Ticket]:
    data = {k: v for k, v in row.items() if k in Ticket.model_fields}
    data["reminders_sent"] = int(data.get("reminders_sent") or 0)
    data["confidence"] = float(data.get("confidence") or 0)
    try:
        return Ticket(**data)
    except Exception as exc:  # a row edited by hand into an invalid state
        log.warning("Bỏ qua dòng ticket %s không hợp lệ: %s", row.get("ticket_id"), exc)
        return None


def get_all_tickets() -> list[Ticket]:
    _, rows = _read(TICKETS_TAB)
    return [t for t in (_to_ticket(r) for r in rows) if t]


def get_ticket(ticket_id: str) -> Optional[Ticket]:
    for t in get_all_tickets():
        if t.ticket_id == ticket_id:
            return t
    return None


def get_open_tickets() -> list[Ticket]:
    return [t for t in get_all_tickets() if t.status in OPEN_STATUSES]


def get_tickets_by_room(room: str) -> list[Ticket]:
    room = normalize_room(room)
    if not room:
        return []
    return [t for t in get_all_tickets() if normalize_room(t.room) == room]


def create_ticket(ticket: Ticket) -> None:
    with _lock:
        _append(TICKETS_TAB, ticket.model_dump())


def update_ticket(ticket_id: str, **fields: Any) -> None:
    with _lock:
        header, rows = _read(TICKETS_TAB)
        for r in rows:
            if r.get("ticket_id") == ticket_id:
                _update_row(TICKETS_TAB, header, r["_row"], fields)
                return
        raise KeyError(f"Không tìm thấy ticket {ticket_id}")


# --- Staff --------------------------------------------------------------------------------


def get_staff() -> list[StaffMember]:
    _, rows = _read(STAFF_TAB)
    staff = []
    for r in rows:
        if not r.get("name"):
            continue
        staff.append(StaffMember(
            category=r.get("category", "").strip(),
            name=r.get("name", "").strip(),
            zalo_chat_id=r.get("zalo_chat_id", "").strip(),
            is_manager=r.get("is_manager", "").strip().upper() in ("TRUE", "1", "YES", "X"),
        ))
    return staff


def get_managers() -> list[StaffMember]:
    return [s for s in get_staff() if s.is_manager]


def get_staff_for(category: str) -> Optional[StaffMember]:
    """First registered staff member for a category; falls back to a manager."""
    staff = get_staff()
    for s in staff:
        if s.category == category and s.zalo_chat_id:
            return s
    for s in staff:
        if s.is_manager and s.zalo_chat_id:
            return s
    return None


def find_staff_by_chat_id(chat_id: str) -> Optional[StaffMember]:
    """The person behind a chat_id; manager if any of their rows says so."""
    rows = [s for s in get_staff() if s.zalo_chat_id and s.zalo_chat_id == chat_id]
    if not rows:
        return None
    return next((s for s in rows if s.is_manager), rows[0])


def find_staff_by_name(name: str) -> Optional[StaffMember]:
    wanted = normalize(name)
    for s in get_staff():
        if normalize(s.name) == wanted:
            return s
    return None


def set_staff_chat_id(name: str, chat_id: str) -> bool:
    """Write a chat_id next to a staff name. Returns False if the name is not in the tab."""
    with _lock:
        header, rows = _read(STAFF_TAB)
        wanted = normalize(name)
        found = False
        # one person may have several rows (one per category): link all of them
        for r in rows:
            if normalize(r.get("name", "")) == wanted:
                _update_row(STAFF_TAB, header, r["_row"], {"zalo_chat_id": chat_id})
                found = True
        return found
