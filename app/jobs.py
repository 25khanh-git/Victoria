"""Stage 7: the scheduled jobs and the Zalo command handler.

Everything here runs under one lock (`LOCK`): the intake job, the reminder job and the
handler for incoming Zalo commands never interleave, so ticket ids cannot collide and two
updates to the same row cannot race. With 20 rooms the load is tiny, so this costs nothing.
"""

from __future__ import annotations

import logging
import threading
from typing import Optional

from app import agent, bot, classifier, config, messages, reports, rules, sheets
from app.models import OPEN_STATUSES, Analysis, Feedback, StaffMember, Ticket
from app.utils import fmt_time, hours_between, next_ticket_id, normalize_room, now, parse_time

log = logging.getLogger(__name__)

LOCK = threading.RLock()


# --- Helpers ------------------------------------------------------------------------------


def _send(chat_id: str, text: str) -> bool:
    """Send a Zalo message; never let a Zalo failure crash a job."""
    if not config.ENABLE_BOT or not chat_id:
        log.info("[Zalo tắt hoặc thiếu chat_id] -> %s: %s", chat_id or "?", text.replace("\n", " | ")[:200])
        return bool(not config.ENABLE_BOT)
    try:
        bot.send_message(chat_id, text)
        return True
    except Exception as exc:
        log.error("Gửi Zalo tới %s lỗi: %s", chat_id, exc)
        return False


def _notify_managers(text: str, skip_chat_id: str = "") -> None:
    managers = [m for m in sheets.get_managers() if m.zalo_chat_id and m.zalo_chat_id != skip_chat_id]
    if not managers:
        log.warning("Không có quản lý nào có zalo_chat_id: %s", text.replace("\n", " | ")[:200])
    for m in managers:
        _send(m.zalo_chat_id, text)


def repeat_rule(analysis: Analysis, history: list[Ticket]) -> Optional[str]:
    """Fixed safety net under the AI: many same-category tickets in one room -> escalate."""
    if not analysis.room or analysis.category in ("information_request", "other"):
        return None
    count = agent.count_recent_by_category(history, now()).get(analysis.category, 0)
    if count >= config.REPEAT_ESCALATION_COUNT:
        return (f"Quy tắc lặp lại: phòng {analysis.room} đã có {count} ticket cùng loại "
                f"trong {config.REPEAT_WINDOW_DAYS} ngày, đây là lần thứ {count + 1}.")
    return None


# --- Intake -------------------------------------------------------------------------------


def process_feedback(fb: Feedback) -> Ticket:
    """One feedback -> agent -> ticket -> Zalo messages. Raises on failure (caller retries)."""
    room_hint = normalize_room(fb.room)
    result = agent.run_agent(fb.message, room_hint)
    analysis = result.analysis
    analysis.room = normalize_room(analysis.room) or None

    history = sheets.get_tickets_by_room(analysis.room) if analysis.room else []
    escalated, reason = result.escalated, result.escalation_reason
    rule_reason = repeat_rule(analysis, history)
    if rule_reason and not escalated:
        escalated, reason = True, rule_reason

    low_confidence = classifier.needs_review(analysis)
    assignee: Optional[StaffMember] = None if low_confidence else sheets.get_staff_for(analysis.category)
    created = now()
    ticket = Ticket(
        ticket_id=next_ticket_id((t.ticket_id for t in sheets.get_all_tickets()), created),
        feedback_id=fb.id,
        category=analysis.category,
        urgency=analysis.urgency,
        room=analysis.room or "",
        summary=analysis.summary,
        assignee=assignee.name if assignee else "",
        assignee_chat_id=assignee.zalo_chat_id if assignee else "",
        status="needs_review" if low_confidence else "assigned",
        confidence=round(analysis.confidence, 2),
        language=analysis.language,
        draft_reply=analysis.draft_reply,
        reply_status="draft",
        escalated="TRUE" if escalated else "",
        escalation_reason=reason,
        reported_at=fb.created_at or fmt_time(created),
        created_at=fmt_time(created),
    )
    sheets.create_ticket(ticket)
    # Mark the feedback done right after the ticket exists, so a crash below can never
    # create a second ticket for the same feedback.
    sheets.mark_processed(fb.id)

    managers = {m.zalo_chat_id for m in sheets.get_managers() if m.zalo_chat_id}
    if assignee and assignee.zalo_chat_id and assignee.zalo_chat_id not in managers:
        if _send(assignee.zalo_chat_id, messages.assignment(ticket)):
            ticket.assigned_at = fmt_time(now())
            sheets.update_ticket(ticket.ticket_id, assigned_at=ticket.assigned_at)
    elif assignee:  # the assignee is a manager: the manager message below is enough
        ticket.assigned_at = fmt_time(now())
        sheets.update_ticket(ticket.ticket_id, assigned_at=ticket.assigned_at)

    tool_note = ""
    if result.tool_log:
        tool_note = "AI đã tra: " + ", ".join(e["tool"] for e in result.tool_log if e["tool"] != "submit_analysis")
        tool_note = "" if tool_note.endswith(": ") else tool_note
    _notify_managers(messages.manager_new_ticket(ticket, ticket.assignee, low_confidence, tool_note))
    log.info("Tạo %s từ %s (%s/%s, conf %.2f%s)", ticket.ticket_id, fb.id, ticket.category,
             ticket.urgency, ticket.confidence, ", escalated" if escalated else "")
    return ticket


def intake_job() -> None:
    with LOCK:
        try:
            imported = sheets.import_form_responses()
            if imported:
                log.info("Nhập %d phản hồi mới từ Google Form", imported)
            pending = sheets.get_unprocessed_feedback()
        except Exception:
            log.exception("Không đọc được Google Sheets, sẽ thử lại ở lần chạy sau")
            return
        for fb in pending:
            try:
                process_feedback(fb)
            except Exception as exc:
                # One bad feedback must not stop the others: count the failure, move on.
                log.exception("Xử lý %s lỗi", fb.id)
                try:
                    attempts = sheets.record_failure(fb.id)
                    if attempts >= config.MAX_PROCESS_ATTEMPTS:
                        sheets.mark_processed(fb.id, "FAILED")
                        _notify_managers(
                            f"❗ Không xử lý tự động được phản hồi {fb.id} sau {attempts} lần "
                            f"({type(exc).__name__}). Vui lòng xem tab Feedback:\n{fb.message[:300]}"
                        )
                except Exception:
                    log.exception("Không ghi được lỗi cho %s", fb.id)


# --- Reminders ----------------------------------------------------------------------------


def reminder_job() -> None:
    with LOCK:
        try:
            tickets = sheets.get_open_tickets()
        except Exception:
            log.exception("Không đọc được tickets cho job nhắc việc")
            return
        current = now()
        for t in tickets:
            try:
                # A ticket whose assignment message failed earlier: try sending again.
                if t.status == "assigned" and not t.assigned_at and t.assignee_chat_id:
                    if _send(t.assignee_chat_id, messages.assignment(t)):
                        sheets.update_ticket(t.ticket_id, assigned_at=fmt_time(now()))
                action = rules.reminder_action(t, current)
                if action == "remind" and t.assignee_chat_id:
                    count = t.reminders_sent + 1
                    _send(t.assignee_chat_id, messages.reminder(t, count))
                    sheets.update_ticket(t.ticket_id, reminders_sent=count, last_reminder_at=fmt_time(current))
                elif action == "remind" or action == "notify_manager":
                    # no assignee to remind (needs_review) or reminders used up -> manager
                    _notify_managers(messages.manager_overdue(t))
                    sheets.update_ticket(t.ticket_id, reminders_sent=config.MAX_REMINDERS + 1,
                                         last_reminder_at=fmt_time(current))
            except Exception:
                log.exception("Nhắc việc cho %s lỗi", t.ticket_id)


# --- Weekly report ------------------------------------------------------------------------


def weekly_report_text() -> str:
    return reports.build_weekly_report(sheets.get_all_tickets(), now())


def weekly_report_job() -> None:
    with LOCK:
        try:
            _notify_managers(weekly_report_text())
        except Exception:
            log.exception("Báo cáo tuần lỗi")


# --- Zalo commands ------------------------------------------------------------------------


def _candidates(tickets: list[Ticket], sender: StaffMember, statuses: tuple[str, ...]) -> list[str]:
    return [t.ticket_id for t in tickets if t.status in statuses
            and (sender.is_manager or t.assignee_chat_id == sender.zalo_chat_id)]


def handle_message(msg: bot.IncomingMessage) -> Optional[str]:
    """Returns the reply text (sent by the caller). Only Staff chat_ids may run commands."""
    with LOCK:
        if not msg.text.strip():
            return "Bot chỉ đọc tin nhắn chữ. Nhắn \"huongdan\" để xem các lệnh."
        cmd = bot.parse_command(msg.text)
        sender = sheets.find_staff_by_chat_id(msg.chat_id)

        if cmd.action == "register":
            return _register(msg, cmd, sender)
        if sender is None:
            log.info("Tin từ chat_id chưa đăng ký %s bị bỏ qua", msg.chat_id)
            return messages.NOT_REGISTERED
        if cmd.action in ("help", "unknown"):
            prefix = "" if cmd.action == "help" else "Không hiểu lệnh. "
            return prefix + (messages.HELP_MANAGER if sender.is_manager else messages.HELP_STAFF)
        if cmd.action == "list":
            return _list(sender)

        manager_only = ("approve", "edit", "assign", "report")
        if cmd.action in manager_only and not sender.is_manager:
            return "Lệnh này chỉ dành cho quản lý."
        if cmd.action == "report":
            return weekly_report_text()

        tickets = sheets.get_all_tickets()
        if cmd.action == "accept":
            pool = _candidates(tickets, sender, ("assigned", "needs_review"))
        elif cmd.action == "done":
            pool = _candidates(tickets, sender, ("assigned", "in_progress", "needs_review"))
        elif cmd.action in ("approve", "edit"):
            pool = [t.ticket_id for t in tickets if t.reply_status == "draft"]
        else:  # assign
            pool = [t.ticket_id for t in tickets if t.status in OPEN_STATUSES]
        ticket_id, error = bot.resolve_ticket_ref(cmd.ticket_ref, pool)
        if not ticket_id:
            return error
        ticket = next(t for t in tickets if t.ticket_id == ticket_id)
        stamp = fmt_time(now())

        if cmd.action == "accept":
            sheets.update_ticket(ticket_id, status="in_progress", accepted_at=stamp)
            return f"Đã nhận {ticket_id}. Nhắn \"xong {messages.short_id(ticket_id)}\" khi làm xong."

        if cmd.action == "done":
            sheets.update_ticket(ticket_id, status="done", closed_at=stamp)
            took = hours_between(rules.start_time(ticket), parse_time(stamp))
            if not sender.is_manager:
                _notify_managers(messages.manager_done(ticket, sender.name, took))
            return f"Đã đóng {ticket_id}. Cảm ơn bạn!"

        if cmd.action == "approve":
            sheets.update_ticket(ticket_id, reply_status="sent", reply_edited="FALSE")
            return (f"Đã duyệt {ticket_id}. (Demo: câu trả lời được ghi là đã gửi, chưa gửi thật cho khách.)\n\n"
                    f"{ticket.draft_reply}")

        if cmd.action == "edit":
            if not cmd.rest:
                return f"Thiếu nội dung. Ví dụ: sua {messages.short_id(ticket_id)} Dear guest, ..."
            sheets.update_ticket(ticket_id, draft_reply=cmd.rest, reply_status="sent", reply_edited="TRUE")
            return f"Đã sửa và duyệt {ticket_id}. (Demo: ghi nhận là đã gửi.)"

        # assign
        staff = sheets.find_staff_by_name(cmd.rest) if cmd.rest else None
        if not staff:
            names = ", ".join(s.name for s in sheets.get_staff())
            return f"Không tìm thấy nhân viên \"{cmd.rest}\". Danh sách: {names}"
        if not staff.zalo_chat_id:
            return f"{staff.name} chưa đăng ký Zalo với bot."
        sheets.update_ticket(ticket_id, assignee=staff.name, assignee_chat_id=staff.zalo_chat_id,
                             status="assigned", reminders_sent=0, last_reminder_at="", assigned_at="")
        ticket = sheets.get_ticket(ticket_id) or ticket
        if staff.zalo_chat_id != sender.zalo_chat_id and _send(staff.zalo_chat_id, messages.assignment(ticket)):
            sheets.update_ticket(ticket_id, assigned_at=fmt_time(now()))
        elif staff.zalo_chat_id == sender.zalo_chat_id:
            sheets.update_ticket(ticket_id, assigned_at=fmt_time(now()))
        return f"Đã giao {ticket_id} cho {staff.name}."


def _register(msg: bot.IncomingMessage, cmd: bot.Command, sender: Optional[StaffMember]) -> str:
    if sender:
        return f"Tài khoản này đã liên kết với {sender.name}."
    if not config.REGISTER_CODE:
        return "Đăng ký đang tắt. Nhờ quản lý điền zalo_chat_id vào tab Staff."
    parts = cmd.rest.split(maxsplit=1)
    if len(parts) < 2 or parts[0] != config.REGISTER_CODE:
        log.warning("Đăng ký sai mã từ chat_id %s", msg.chat_id)
        return "Mã đăng ký không đúng. Cú pháp: dangky <mã> <tên của bạn>"
    staff = sheets.find_staff_by_name(parts[1])
    if not staff:
        return f"Không có \"{parts[1]}\" trong danh sách nhân viên. Nhờ quản lý thêm tên vào tab Staff."
    if staff.zalo_chat_id:
        return f"{staff.name} đã được liên kết với một tài khoản Zalo khác. Nhờ quản lý xóa ô zalo_chat_id nếu cần đổi."
    sheets.set_staff_chat_id(staff.name, msg.chat_id)
    log.info("Đăng ký %s -> %s", staff.name, msg.chat_id)
    return f"Đã liên kết với {staff.name}. " + ("\n\n" + messages.HELP_MANAGER if staff.is_manager else "\n\n" + messages.HELP_STAFF)


def _list(sender: StaffMember) -> str:
    tickets = sheets.get_all_tickets()
    open_ = [t for t in tickets if t.status in OPEN_STATUSES
             and (sender.is_manager or t.assignee_chat_id == sender.zalo_chat_id)]
    lines = []
    for t in sorted(open_, key=lambda x: (x.urgency != "high", x.created_at)):
        flag = "🔴" if t.urgency == "high" else "-"
        who = f" ({t.assignee or 'chưa giao'})" if sender.is_manager else ""
        lines.append(f"{flag} {messages.short_id(t.ticket_id)} P.{t.room or '?'} {t.status}{who}: {t.summary[:80]}")
    text = "Việc đang mở:\n" + ("\n".join(lines) if lines else "Không có việc nào. 👍")
    if sender.is_manager:
        drafts = [messages.short_id(t.ticket_id) for t in tickets if t.reply_status == "draft"]
        text += f"\n\nNháp chờ duyệt: {', '.join(drafts) if drafts else 'không có'}"
    return text
