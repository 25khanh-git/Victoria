"""Zalo message templates (Vietnamese, plain text: short enough to read on a phone)."""

from __future__ import annotations

from app import config
from app.models import CATEGORY_LABELS_VI, Ticket


def _urgency(t: Ticket) -> str:
    return "🔴 KHẨN" if t.urgency == "high" else "Thường"


def _room(t: Ticket) -> str:
    return f"Phòng {t.room}" if t.room else "Chưa rõ phòng"


def short_id(ticket_id: str) -> str:
    """T-20261129-012 -> T-012 (what staff type)."""
    return "T-" + ticket_id.rsplit("-", 1)[-1]


def assignment(t: Ticket) -> str:
    hours = config.SLA_HOURS[t.urgency]
    deadline = f"{hours:g} giờ"
    return (
        f"VIỆC MỚI {t.ticket_id}\n"
        f"{_urgency(t)} | {_room(t)} | {CATEGORY_LABELS_VI[t.category]}\n"
        f"{t.summary}\n"
        f"Hạn xử lý: {deadline}\n\n"
        f"Nhắn \"nhan {short_id(t.ticket_id)}\" khi bắt đầu, \"xong {short_id(t.ticket_id)}\" khi làm xong."
    )


def manager_new_ticket(t: Ticket, assignee_name: str, needs_review: bool, tool_note: str = "") -> str:
    head = f"PHẢN HỒI MỚI {t.ticket_id}\n{_urgency(t)} | {_room(t)} | {CATEGORY_LABELS_VI[t.category]}"
    lines = [head, f"Tóm tắt: {t.summary}"]
    if t.escalated == "TRUE":
        lines.append(f"⚠️ CẦN QUẢN LÝ XEM: {t.escalation_reason}")
    if needs_review:
        lines.append(
            f"❓ AI chưa chắc (độ tin cậy {t.confidence:.2f}), chưa giao cho ai.\n"
            f"Giao bằng: giao {short_id(t.ticket_id)} <tên nhân viên>"
        )
    elif assignee_name:
        lines.append(f"Đã giao cho: {assignee_name}")
    else:
        lines.append("Chưa có nhân viên phụ trách loại việc này trong tab Staff.")
    if tool_note:
        lines.append(tool_note)
    lines.append(f"\nNHÁP TRẢ LỜI KHÁCH ({t.language}):\n{t.draft_reply}")
    lines.append(
        f"\nNhắn \"duyet {short_id(t.ticket_id)}\" để gửi, "
        f"hoặc \"sua {short_id(t.ticket_id)} <nội dung mới>\" để sửa rồi gửi."
    )
    return "\n".join(lines)


def reminder(t: Ticket, count: int) -> str:
    return (
        f"NHẮC VIỆC (lần {count}) {t.ticket_id}\n"
        f"{_urgency(t)} | {_room(t)}: {t.summary}\n"
        f"Đã quá hạn. Nhắn \"xong {short_id(t.ticket_id)}\" nếu đã làm xong."
    )


def manager_overdue(t: Ticket) -> str:
    return (
        f"⚠️ QUÁ HẠN {t.ticket_id} sau {config.MAX_REMINDERS} lần nhắc\n"
        f"{_urgency(t)} | {_room(t)}: {t.summary}\n"
        f"Người nhận: {t.assignee or 'chưa giao'} | Trạng thái: {t.status}\n"
        f"Có thể giao lại: giao {short_id(t.ticket_id)} <tên nhân viên>"
    )


def manager_done(t: Ticket, who: str, hours: float | None) -> str:
    took = f" sau {hours:.1f} giờ" if hours is not None else ""
    text = f"✅ {t.ticket_id} ({_room(t)}) đã xong{took}, bởi {who}."
    if t.reply_status == "draft":
        text += f"\nNháp trả lời khách chưa duyệt: nhắn \"duyet {short_id(t.ticket_id)}\"."
    return text


HELP_STAFF = (
    "Lệnh dành cho nhân viên:\n"
    "- nhan T-012: nhận việc\n"
    "- xong T-012: báo đã làm xong\n"
    "- viec: xem việc đang mở của bạn\n"
    "Có thể gõ có dấu hoặc không dấu. Nếu bạn chỉ có 1 việc, có thể bỏ mã ticket."
)

HELP_MANAGER = HELP_STAFF + (
    "\n\nLệnh dành cho quản lý:\n"
    "- duyet T-012: duyệt và gửi nháp trả lời cho khách\n"
    "- sua T-012 <nội dung>: sửa câu trả lời rồi gửi\n"
    "- giao T-012 <tên>: giao (lại) việc cho nhân viên\n"
    "- viec: xem mọi việc đang mở và nháp chờ duyệt\n"
    "- baocao: xem báo cáo 7 ngày gần nhất"
)

NOT_REGISTERED = (
    "Xin chào! Tài khoản Zalo này chưa được liên kết với nhân viên nào.\n"
    "Nhắn: dangky <mã đăng ký> <tên của bạn trong danh sách nhân viên>"
)
