"""Data shapes shared by every module. Pydantic rejects anything the LLM returns in the wrong shape."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

# One sentence each; the same definitions are given to the LLM in prompts/classify.md.
CATEGORIES: dict[str, str] = {
    "housekeeping": "Dọn phòng: phòng không được dọn, thiếu khăn/nước/ga giường, thùng rác đầy.",
    "maintenance": "Bảo trì: thiết bị hỏng hoặc chạy kém (điều hòa, nước nóng, điện, cống, khóa cửa, wifi).",
    "cleanliness_pests": "Vệ sinh và côn trùng: bẩn, bụi, mạng nhện, mùi, kiến, gián, muỗi.",
    "noise": "Tiếng ồn: ồn từ đường phố, phòng bên, công trình, hoạt động sáng sớm.",
    "kitchen_amenities": "Thiết bị bếp và đồ dùng: thiếu hoặc bẩn dao dĩa, nồi chảo, ấm, đồ dùng trong phòng.",
    "information_request": "Yêu cầu thông tin: hỏi giờ check-in/out, đưa đón, giặt là, xe đạp, dịch vụ.",
    "other": "Khác: khen ngợi, góp ý chung, hoặc không thuộc loại nào ở trên.",
}

CATEGORY_LABELS_VI: dict[str, str] = {
    "housekeeping": "Dọn phòng",
    "maintenance": "Bảo trì",
    "cleanliness_pests": "Vệ sinh & côn trùng",
    "noise": "Tiếng ồn",
    "kitchen_amenities": "Bếp & đồ dùng",
    "information_request": "Hỏi thông tin",
    "other": "Khác",
}

Category = Literal[
    "housekeeping",
    "maintenance",
    "cleanliness_pests",
    "noise",
    "kitchen_amenities",
    "information_request",
    "other",
]
Urgency = Literal["high", "normal"]
Language = Literal["vi", "en", "other"]

TicketStatus = Literal["needs_review", "assigned", "in_progress", "done"]
ReplyStatus = Literal["draft", "sent"]
OPEN_STATUSES = ("needs_review", "assigned", "in_progress")


class Analysis(BaseModel):
    """What the AI returns for one piece of feedback."""

    category: Category
    urgency: Urgency
    room: Optional[str] = Field(
        default=None, description="Room number if the guest mentions one, else null."
    )
    summary: str = Field(description="One short sentence in Vietnamese for staff.")
    language: Language = Field(description="Language the guest wrote in.")
    confidence: float = Field(ge=0.0, le=1.0, description="0..1, how sure the category is right.")
    draft_reply: str = Field(description="Polite reply to the guest, in the guest's language.")

    @field_validator("room", mode="before")
    @classmethod
    def _clean_room(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        if v.lower() in ("", "null", "none", "unknown", "n/a", "không rõ"):
            return None
        return v

    @field_validator("summary", "draft_reply")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("must not be empty")
        return v.strip()


class Feedback(BaseModel):
    id: str
    created_at: str
    source: str = "form"
    source_ref: str = ""
    room: str = ""
    message: str
    contact: str = ""  # never sent to the LLM
    processed: str = ""
    attempts: int = 0


class Ticket(BaseModel):
    ticket_id: str
    feedback_id: str
    category: Category
    urgency: Urgency
    room: str = ""
    summary: str
    assignee: str = ""
    assignee_chat_id: str = ""
    status: TicketStatus
    confidence: float = 0.0
    language: str = ""
    draft_reply: str = ""
    reply_status: ReplyStatus = "draft"
    reply_edited: str = ""
    escalated: str = ""
    escalation_reason: str = ""
    reported_at: str = ""  # when the guest sent the feedback (SLA counts from here)
    created_at: str
    assigned_at: str = ""
    accepted_at: str = ""
    closed_at: str = ""
    reminders_sent: int = 0
    last_reminder_at: str = ""


class StaffMember(BaseModel):
    category: str
    name: str
    zalo_chat_id: str = ""
    is_manager: bool = False
