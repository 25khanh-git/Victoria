from datetime import datetime, timedelta

from app import config
from app.models import Ticket
from app.rules import is_overdue, reminder_action, sla_deadline
from app.utils import fmt_time

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=config.TZ)


def ticket(urgency="high", status="assigned", reminders=0, last=None, reported=T0) -> Ticket:
    return Ticket(
        ticket_id="T-20261129-001", feedback_id="F-0001", category="maintenance", urgency=urgency,
        room="302", summary="x", status=status, reported_at=fmt_time(reported),
        created_at=fmt_time(reported), reminders_sent=reminders,
        last_reminder_at=fmt_time(last) if last else "",
    )


def test_sla_deadlines():
    assert sla_deadline(ticket("high")) == T0 + timedelta(hours=1)
    assert sla_deadline(ticket("normal")) == T0 + timedelta(hours=24)


def test_not_overdue_before_deadline():
    assert not is_overdue(ticket("high"), T0 + timedelta(minutes=59))
    assert reminder_action(ticket("high"), T0 + timedelta(minutes=59)) is None


def test_closed_ticket_never_overdue():
    assert not is_overdue(ticket(status="done"), T0 + timedelta(days=3))


def test_first_reminder():
    assert reminder_action(ticket("high"), T0 + timedelta(minutes=61)) == "remind"


def test_waits_between_reminders():
    t = ticket("high", reminders=1, last=T0 + timedelta(minutes=61))
    assert reminder_action(t, T0 + timedelta(minutes=75)) is None
    assert reminder_action(t, T0 + timedelta(minutes=91)) == "remind"


def test_manager_after_max_reminders():
    t = ticket("high", reminders=config.MAX_REMINDERS, last=T0 + timedelta(minutes=91))
    assert reminder_action(t, T0 + timedelta(minutes=125)) == "notify_manager"


def test_manager_told_only_once():
    t = ticket("high", reminders=config.MAX_REMINDERS + 1, last=T0 + timedelta(minutes=125))
    assert reminder_action(t, T0 + timedelta(hours=10)) is None


def test_normal_ticket_uses_24h():
    assert reminder_action(ticket("normal"), T0 + timedelta(hours=23)) is None
    assert reminder_action(ticket("normal"), T0 + timedelta(hours=25)) == "remind"
