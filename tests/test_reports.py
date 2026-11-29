from datetime import datetime, timedelta

from app import config
from app.models import Ticket
from app.reports import compute_stats, format_stats
from app.utils import fmt_time

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=config.TZ)


def t(i, category, urgency, room, hours_ago, close_after=None, status=None, reply="draft", edited=""):
    reported = NOW - timedelta(hours=hours_ago)
    return Ticket(
        ticket_id=f"T-20261129-{i:03d}", feedback_id=f"F-{i}", category=category, urgency=urgency,
        room=room, summary="s", status=status or ("done" if close_after is not None else "assigned"),
        reported_at=fmt_time(reported), created_at=fmt_time(reported),
        assigned_at=fmt_time(reported + timedelta(minutes=1)),
        closed_at=fmt_time(reported + timedelta(hours=close_after)) if close_after is not None else "",
        reply_status=reply, reply_edited=edited,
    )


def test_compute_stats():
    tickets = [
        t(1, "maintenance", "high", "302", 30, close_after=0.5, reply="sent", edited="FALSE"),
        t(2, "maintenance", "high", "302", 20, close_after=2.0, reply="sent", edited="TRUE"),   # late
        t(3, "housekeeping", "normal", "205", 10),                                              # open
        t(4, "noise", "normal", "", 24 * 10, close_after=1),                                     # outside week
    ]
    s = compute_stats(tickets, NOW)
    assert s["total_feedback"] == 3
    assert s["closed"] == 2
    assert s["by_category"] == {"Bảo trì": 2, "Dọn phòng": 1}
    assert s["top_category"] == "Bảo trì"
    assert s["avg_resolution_hours"] == 1.2  # (0.5 + 2.0) / 2 = 1.25 -> 1.2 (banker's rounding)
    assert s["avg_minutes_to_assign"] == 1.0
    assert s["closed_after_sla"] == 1
    assert s["repeat_rooms"] == {"302": 2}
    assert s["replies_sent"] == 2 and s["replies_approved_without_edit"] == 1
    assert s["approval_without_edit_rate"] == 50
    assert s["open_now_all_time"] == 1
    assert "BÁO CÁO TUẦN" in format_stats(s)


def test_empty_week():
    s = compute_stats([], NOW)
    assert s["total_feedback"] == 0 and s["avg_resolution_hours"] is None
    assert "chưa có" in format_stats(s)
