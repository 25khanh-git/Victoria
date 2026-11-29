"""Fixed business rules (no AI): SLA deadlines and when to remind. Pure functions, tested."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal, Optional

from app import config
from app.models import OPEN_STATUSES, Ticket
from app.utils import parse_time

ReminderAction = Literal["remind", "notify_manager"]


def start_time(ticket: Ticket) -> Optional[datetime]:
    return parse_time(ticket.reported_at) or parse_time(ticket.created_at)


def sla_deadline(ticket: Ticket) -> Optional[datetime]:
    start = start_time(ticket)
    if not start:
        return None
    return start + timedelta(hours=config.SLA_HOURS[ticket.urgency])


def is_overdue(ticket: Ticket, when: datetime) -> bool:
    if ticket.status not in OPEN_STATUSES:
        return False
    deadline = sla_deadline(ticket)
    return bool(deadline and when > deadline)


def reminder_action(ticket: Ticket, when: datetime) -> Optional[ReminderAction]:
    """What the reminder job should do for one ticket right now.

    - not overdue / closed            -> nothing
    - overdue, fewer than MAX reminders, last one long enough ago -> remind the assignee
    - overdue after MAX reminders     -> tell the manager once (reminders_sent becomes MAX+1)
    """
    if not is_overdue(ticket, when):
        return None
    if ticket.reminders_sent > config.MAX_REMINDERS:
        return None  # manager already told
    last = parse_time(ticket.last_reminder_at)
    if last and when - last < timedelta(minutes=config.REMIND_INTERVAL_MIN) - timedelta(seconds=30):
        return None
    if ticket.reminders_sent < config.MAX_REMINDERS:
        return "remind"
    return "notify_manager"
