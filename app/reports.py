"""Stage 8: weekly numbers are computed by pandas; the LLM only turns them into 5 readable lines."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd

from app import config
from app.models import CATEGORY_LABELS_VI, OPEN_STATUSES, Ticket
from app.rules import is_overdue, sla_deadline
from app.utils import parse_time

log = logging.getLogger(__name__)


def _round(value, digits: int = 1):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits)


def compute_stats(tickets: list[Ticket], when: datetime, days: int = 7) -> dict:
    start = when - timedelta(days=days)
    rows = []
    for t in tickets:
        reported = parse_time(t.reported_at) or parse_time(t.created_at)
        rows.append({
            "ticket_id": t.ticket_id,
            "category": t.category,
            "urgency": t.urgency,
            "room": t.room,
            "status": t.status,
            "reported": reported,
            "assigned": parse_time(t.assigned_at),
            "closed": parse_time(t.closed_at),
            "deadline": sla_deadline(t),
            "escalated": t.escalated.upper() == "TRUE",
            "reply_status": t.reply_status,
            "reply_edited": t.reply_edited.upper(),
            "overdue_now": is_overdue(t, when),
        })
    df = pd.DataFrame(rows, columns=[
        "ticket_id", "category", "urgency", "room", "status", "reported", "assigned", "closed",
        "deadline", "escalated", "reply_status", "reply_edited", "overdue_now",
    ])

    week = df[df["reported"].notna()]
    week = week[(week["reported"] >= start) & (week["reported"] <= when)] if not week.empty else week

    closed = week[week["closed"].notna()]
    resolution_h = ((closed["closed"] - closed["reported"]).dt.total_seconds() / 3600) if not closed.empty else pd.Series(dtype=float)
    assigned = week[week["assigned"].notna()]
    assign_min = ((assigned["assigned"] - assigned["reported"]).dt.total_seconds() / 60) if not assigned.empty else pd.Series(dtype=float)
    closed_late = int((closed["closed"] > closed["deadline"]).sum()) if not closed.empty else 0

    room_counts = week[week["room"].astype(str).str.len() > 0]["room"].value_counts()
    repeat_rooms = {str(r): int(n) for r, n in room_counts.items() if n >= 2}

    sent = week[week["reply_status"] == "sent"]
    unedited = int((sent["reply_edited"] == "FALSE").sum())

    by_category = {CATEGORY_LABELS_VI.get(k, k): int(v) for k, v in week["category"].value_counts().items()}
    open_all = df[df["status"].isin(OPEN_STATUSES)]

    return {
        "period": f"{start:%d/%m/%Y} - {when:%d/%m/%Y}",
        "total_feedback": int(len(week)),
        "closed": int(len(closed)),
        "still_open_from_period": int(len(week) - len(closed)),
        "open_now_all_time": int(len(open_all)),
        "overdue_open_now": int(df["overdue_now"].sum()) if not df.empty else 0,
        "closed_after_sla": closed_late,
        "by_category": by_category,
        "top_category": next(iter(by_category), None),
        "high_urgency": int((week["urgency"] == "high").sum()),
        "avg_resolution_hours": _round(resolution_h.mean()) if len(resolution_h) else None,
        "median_resolution_hours": _round(resolution_h.median()) if len(resolution_h) else None,
        "avg_minutes_to_assign": _round(assign_min.mean()) if len(assign_min) else None,
        "repeat_rooms": repeat_rooms,
        "escalated": int(week["escalated"].sum()),
        "needs_review": int((week["status"] == "needs_review").sum()),
        "replies_sent": int(len(sent)),
        "replies_approved_without_edit": unedited,
        "approval_without_edit_rate": _round(unedited / len(sent) * 100, 0) if len(sent) else None,
    }


def format_stats(stats: dict) -> str:
    def val(v, unit=""):
        return "chưa có" if v is None else f"{v}{unit}"

    lines = [
        f"BÁO CÁO TUẦN {stats['period']}",
        f"Phản hồi: {stats['total_feedback']} (khẩn: {stats['high_urgency']}) | Đã xong: {stats['closed']}",
        f"Đang mở (tất cả): {stats['open_now_all_time']} | Quá hạn hiện tại: {stats['overdue_open_now']}",
        f"Thời gian xử lý TB: {val(stats['avg_resolution_hours'], ' giờ')} | Giao việc TB sau: {val(stats['avg_minutes_to_assign'], ' phút')}",
        f"Xong sau hạn SLA: {stats['closed_after_sla']} | Báo quản lý: {stats['escalated']} | Cần xem lại: {stats['needs_review']}",
        f"Nháp duyệt không cần sửa: {stats['replies_approved_without_edit']}/{stats['replies_sent']}"
        + (f" ({stats['approval_without_edit_rate']:.0f}%)" if stats['approval_without_edit_rate'] is not None else ""),
    ]
    if stats["by_category"]:
        lines.append("Theo loại: " + ", ".join(f"{k} {v}" for k, v in stats["by_category"].items()))
    if stats["repeat_rooms"]:
        lines.append("Phòng báo nhiều lần: " + ", ".join(f"{r} ({n})" for r, n in stats["repeat_rooms"].items()))
    return "\n".join(lines)


def ai_summary(stats: dict) -> Optional[str]:
    """5-line summary written by the LLM from the numbers above. None if the call fails."""
    from app import classifier, llm

    if stats["total_feedback"] == 0:
        return None
    try:
        return llm.generate_text(
            classifier.load_prompt("weekly_summary.md"),
            "Số liệu tuần (JSON):\n" + json.dumps(stats, ensure_ascii=False, indent=2),
            label="weekly_summary",
        )
    except Exception as exc:
        log.warning("Không viết được tóm tắt AI: %s", exc)
        return None


def build_weekly_report(tickets: list[Ticket], when: datetime) -> str:
    stats = compute_stats(tickets, when)
    text = format_stats(stats)
    summary = ai_summary(stats)
    if summary:
        text += "\n\nTÓM TẮT (AI viết từ số liệu trên):\n" + summary
    return text
