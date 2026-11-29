"""Full flow with Sheets, Zalo and the AI replaced by in-memory fakes:
feedback -> ticket -> staff "nhan"/"xong" -> manager "duyet"."""

from datetime import timedelta

import pytest

from app import agent, bot, config, jobs, sheets
from app.models import Analysis, Feedback, StaffMember, Ticket
from app.utils import fmt_time, now

MANAGER = StaffMember(category="manager", name="Quản lý", zalo_chat_id="mgr", is_manager=True)
MINH = StaffMember(category="maintenance", name="Minh", zalo_chat_id="minh")
LAN = StaffMember(category="housekeeping", name="Lan", zalo_chat_id="")


class FakeSheets:
    def __init__(self):
        self.tickets: dict[str, Ticket] = {}
        self.processed: dict[str, str] = {}
        self.staff = [MANAGER, MINH, LAN]

    def install(self, mp):
        mp.setattr(sheets, "get_all_tickets", lambda: list(self.tickets.values()))
        mp.setattr(sheets, "get_ticket", lambda tid: self.tickets.get(tid))
        mp.setattr(sheets, "get_tickets_by_room", lambda r: [t for t in self.tickets.values() if t.room == r])
        mp.setattr(sheets, "create_ticket", lambda t: self.tickets.__setitem__(t.ticket_id, t.model_copy()))
        mp.setattr(sheets, "update_ticket", self.update_ticket)
        mp.setattr(sheets, "mark_processed", lambda fid, value="TRUE": self.processed.__setitem__(fid, value))
        mp.setattr(sheets, "get_staff", lambda: self.staff)
        mp.setattr(sheets, "get_managers", lambda: [s for s in self.staff if s.is_manager])
        mp.setattr(sheets, "get_staff_for", lambda c: next(
            (s for s in self.staff if s.category == c and s.zalo_chat_id), MANAGER))
        mp.setattr(sheets, "find_staff_by_chat_id", lambda c: next(
            (s for s in self.staff if s.zalo_chat_id == c), None))
        mp.setattr(sheets, "find_staff_by_name", lambda n: next(
            (s for s in self.staff if s.name.lower() == n.lower()), None))
        mp.setattr(sheets, "set_staff_chat_id", self.set_chat_id)

    def update_ticket(self, tid, **fields):
        t = self.tickets[tid]
        self.tickets[tid] = t.model_copy(update={k: (int(v) if k == "reminders_sent" else v)
                                                 for k, v in fields.items()})

    def set_chat_id(self, name, chat_id):
        for i, s in enumerate(self.staff):
            if s.name == name:
                self.staff[i] = s.model_copy(update={"zalo_chat_id": chat_id})
        return True


@pytest.fixture
def env(monkeypatch):
    fake = FakeSheets()
    fake.install(monkeypatch)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(jobs, "_send", lambda chat_id, text: sent.append((chat_id, text)) or True)
    monkeypatch.setattr(config, "REGISTER_CODE", "1234")
    return fake, sent


def fake_agent(category="maintenance", urgency="high", confidence=0.95, escalate=False):
    def run(message, room_hint="", history_fn=None, when=None):
        return agent.AgentResult(
            analysis=Analysis(category=category, urgency=urgency, room=room_hint or "302",
                              summary="Điều hòa phòng 302 kêu to", language="en",
                              confidence=confidence, draft_reply="We are sorry."),
            escalated=escalate, escalation_reason="test" if escalate else "",
            tool_log=[{"tool": "get_room_history", "args": {}}])
    return run


def msg(chat_id, text):
    return bot.IncomingMessage(chat_id=chat_id, sender_name="", text=text)


def feedback(fid="F-0001"):
    return Feedback(id=fid, created_at=fmt_time(now()), room="302", message="The AC in room 302 is loud")


def test_full_flow(env, monkeypatch):
    fake, sent = env
    monkeypatch.setattr(agent, "run_agent", fake_agent())
    t = jobs.process_feedback(feedback())

    assert fake.processed["F-0001"] == "TRUE"
    stored = fake.tickets[t.ticket_id]
    assert stored.status == "assigned" and stored.assignee == "Minh" and stored.assigned_at
    assert any(c == "minh" and "VIỆC MỚI" in x for c, x in sent)
    assert any(c == "mgr" and "NHÁP TRẢ LỜI" in x for c, x in sent)

    assert "Đã nhận" in jobs.handle_message(msg("minh", "Nhận"))
    assert fake.tickets[t.ticket_id].status == "in_progress"
    assert "Đã đóng" in jobs.handle_message(msg("minh", f"xong {t.ticket_id}"))
    assert fake.tickets[t.ticket_id].status == "done"
    assert any(c == "mgr" and "đã xong" in x for c, x in sent)

    assert "Lệnh này chỉ dành cho quản lý" in jobs.handle_message(msg("minh", "duyet"))
    assert "Đã duyệt" in jobs.handle_message(msg("mgr", "duyet " + t.ticket_id[-3:]))
    stored = fake.tickets[t.ticket_id]
    assert stored.reply_status == "sent" and stored.reply_edited == "FALSE"


def test_low_confidence_goes_to_manager(env, monkeypatch):
    fake, sent = env
    monkeypatch.setattr(agent, "run_agent", fake_agent(confidence=0.4))
    t = jobs.process_feedback(feedback())
    assert fake.tickets[t.ticket_id].status == "needs_review"
    assert not any(c == "minh" for c, _ in sent)
    assert "giao" in jobs.handle_message(msg("mgr", f"giao {t.ticket_id} Minh"))
    assert fake.tickets[t.ticket_id].assignee == "Minh"
    assert any(c == "minh" and "VIỆC MỚI" in x for c, x in sent)


def test_repeat_rule_escalates_when_agent_did_not(env, monkeypatch):
    fake, _ = env
    for i, days in ((1, 10), (2, 3)):
        old = Ticket(ticket_id=f"T-20261101-00{i}", feedback_id="x", category="maintenance",
                     urgency="normal", room="302", summary="AC", status="done",
                     created_at=fmt_time(now() - timedelta(days=days)))
        fake.tickets[old.ticket_id] = old
    monkeypatch.setattr(agent, "run_agent", fake_agent(escalate=False))
    t = jobs.process_feedback(feedback())
    assert fake.tickets[t.ticket_id].escalated == "TRUE"
    assert "lần thứ 3" in fake.tickets[t.ticket_id].escalation_reason


def test_unregistered_chat_is_ignored(env):
    assert "chưa được liên kết" in jobs.handle_message(msg("stranger", "xong T-001"))


def test_register_flow(env):
    fake, _ = env
    assert "không đúng" in jobs.handle_message(msg("lan-chat", "dangky 9999 Lan"))
    assert "Đã liên kết với Lan" in jobs.handle_message(msg("lan-chat", "đăng ký 1234 Lan"))
    assert next(s for s in fake.staff if s.name == "Lan").zalo_chat_id == "lan-chat"
    # cannot take over someone already linked
    assert "đã được liên kết" in jobs.handle_message(msg("other", "dangky 1234 Minh"))


def test_edit_reply(env, monkeypatch):
    fake, _ = env
    monkeypatch.setattr(agent, "run_agent", fake_agent())
    t = jobs.process_feedback(feedback())
    jobs.handle_message(msg("mgr", f"sua {t.ticket_id} Xin lỗi quý khách, kỹ thuật viên đang lên."))
    stored = fake.tickets[t.ticket_id]
    assert stored.draft_reply == "Xin lỗi quý khách, kỹ thuật viên đang lên."
    assert stored.reply_edited == "TRUE"


def test_staff_cannot_close_someone_elses_ticket(env, monkeypatch):
    fake, _ = env
    fake.staff.append(StaffMember(category="noise", name="Hoa", zalo_chat_id="hoa"))
    monkeypatch.setattr(agent, "run_agent", fake_agent())
    t = jobs.process_feedback(feedback())
    reply = jobs.handle_message(msg("hoa", f"xong {t.ticket_id}"))
    assert "Không" in reply
    assert fake.tickets[t.ticket_id].status == "assigned"
