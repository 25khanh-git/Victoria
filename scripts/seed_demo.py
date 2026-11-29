"""Add fake past tickets so the demo has history and the dashboard has data.

    python -m scripts.seed_demo            # 2 earlier AC tickets for room 302 + ~20 closed tickets
    python -m scripts.seed_demo --only-302

The two room-302 tickets make the demo case work: a new "AC in 302 is loud" feedback is
the third in 30 days, so the agent escalates it to the manager.
All seeded tickets have feedback_id starting with "SEED" so they are easy to filter out.
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import timedelta

from app import sheets
from app.models import Ticket
from app.utils import fmt_time, next_ticket_id, now

POOL = [
    ("housekeeping", "normal", "Phòng chưa được dọn, thùng rác đầy"),
    ("housekeeping", "normal", "Khách xin thêm khăn và nước uống"),
    ("maintenance", "high", "Mất nước nóng trong phòng tắm"),
    ("maintenance", "normal", "Cống thoát nước phòng tắm chậm"),
    ("maintenance", "high", "Điều hòa không mát, khách không ngủ được"),
    ("cleanliness_pests", "normal", "Có kiến trong bếp"),
    ("cleanliness_pests", "normal", "Mạng nhện ở góc trần"),
    ("noise", "normal", "Ồn từ đường Trích Sài buổi sáng"),
    ("kitchen_amenities", "normal", "Bếp thiếu dao dĩa"),
    ("information_request", "normal", "Khách hỏi giờ check-out"),
]
ROOMS = ["101", "102", "104", "106", "201", "203", "205", "207", "301", "303", "305", "401", "403", "405"]


def make(existing: list[str], category, urgency, room, summary, days_ago, hours_to_close) -> Ticket:
    reported = now() - timedelta(days=days_ago, hours=random.randint(0, 10))
    tid = next_ticket_id(existing, reported)
    existing.append(tid)
    closed = reported + timedelta(hours=hours_to_close)
    return Ticket(
        ticket_id=tid, feedback_id=f"SEED-{len(existing):03d}", category=category, urgency=urgency,
        room=room, summary=summary, assignee="(dữ liệu mẫu)", status="done", confidence=0.9,
        language="vi", draft_reply="(dữ liệu mẫu)", reply_status="sent",
        reply_edited=random.choice(["FALSE", "FALSE", "FALSE", "TRUE"]),
        reported_at=fmt_time(reported), created_at=fmt_time(reported),
        assigned_at=fmt_time(reported + timedelta(seconds=random.randint(20, 70))),
        accepted_at=fmt_time(reported + timedelta(minutes=random.randint(5, 40))),
        closed_at=fmt_time(closed),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only-302", action="store_true")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    random.seed(7)
    sheets.ensure_tabs()
    existing = [t.ticket_id for t in sheets.get_all_tickets()]

    tickets = [
        make(existing, "maintenance", "high", "302", "Điều hòa phòng 302 kêu to ban đêm", 12, 3),
        make(existing, "maintenance", "normal", "302", "Điều hòa phòng 302 không mát", 4, 20),
    ]
    if not args.only_302:
        for _ in range(20):
            cat, urg, summary = random.choice(POOL)
            hours = random.uniform(0.3, 1.5) if urg == "high" else random.uniform(2, 30)
            tickets.append(make(existing, cat, urg, random.choice(ROOMS), summary,
                                random.randint(1, 20), round(hours, 1)))
    tickets.sort(key=lambda t: t.ticket_id)
    ws = sheets.worksheet(sheets.TICKETS_TAB)
    header = ws.row_values(1)
    ws.append_rows([[str(t.model_dump().get(h, "")) for h in header] for t in tickets],
                   value_input_option="RAW")
    print(f"Đã thêm {len(tickets)} ticket mẫu (feedback_id bắt đầu bằng SEED).")


if __name__ == "__main__":
    main()
