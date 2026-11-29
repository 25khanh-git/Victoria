"""Stage 5: the AI agent. A hand-written tool-use loop, no framework.

How it works, in one paragraph:
  We send the guest message plus a list of tools. The model answers either with tool calls
  ("run get_room_history('302')") or nothing useful. We run each requested tool ourselves,
  send the results back, and repeat, at most AGENT_MAX_TURNS times. The loop ends when the
  model calls `submit_analysis` with a result that passes Pydantic validation.
  If it never does, we fall back to the single-call classifier.

The agent can only READ (room history, policy) and FLAG (escalate). It has no tool to
message guests, assign work or close tickets: prompt injection in a guest message cannot
make it do those things, because the code to do them is not reachable from here.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

from pydantic import ValidationError

from app import classifier, config, llm
from app.models import Analysis, Ticket
from app.utils import normalize, normalize_room, now as now_fn, parse_time

log = logging.getLogger(__name__)

HistoryFn = Callable[[str], list[Ticket]]

TOOLS = [
    llm.ToolSpec(
        name="get_room_history",
        description="Các ticket trước đây của một phòng, mới nhất trước, kèm số lần mỗi loại vấn đề "
                    "trong những ngày gần đây. Dùng để nhận ra lỗi lặp lại.",
        parameters={
            "type": "object",
            "properties": {"room": {"type": "string", "description": "Số phòng, ví dụ 302"}},
            "required": ["room"],
        },
    ),
    llm.ToolSpec(
        name="get_policy",
        description="Đọc chính sách / FAQ của khách sạn về một chủ đề (check-in, check-out, đưa đón "
                    "sân bay, giặt là, xe đạp, dọn phòng, wifi, tiếng ồn, lễ tân...).",
        parameters={
            "type": "object",
            "properties": {"topic": {"type": "string", "description": "Chủ đề cần tra, vài từ khóa"}},
            "required": ["topic"],
        },
    ),
    llm.ToolSpec(
        name="escalate",
        description="Đánh dấu ticket này cần quản lý xem ngay, kèm lý do.",
        parameters={
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Một câu tiếng Việt nêu lý do"}},
            "required": ["reason"],
        },
    ),
    llm.ToolSpec(
        name="submit_analysis",
        description="Gửi kết quả phân tích cuối cùng. Gọi đúng một lần, sau khi tra cứu xong.",
        parameters=classifier.ANALYSIS_SCHEMA,
    ),
]


@dataclass
class AgentResult:
    analysis: Analysis
    escalated: bool = False
    escalation_reason: str = ""
    tool_log: list[dict] = field(default_factory=list)
    used_fallback: bool = False


# --- Tool implementations (plain Python, no LLM) ------------------------------------------


def count_recent_by_category(history: list[Ticket], when: datetime,
                             days: Optional[int] = None) -> dict[str, int]:
    days = days or config.REPEAT_WINDOW_DAYS
    since = when - timedelta(days=days)
    counts: dict[str, int] = {}
    for t in history:
        created = parse_time(t.created_at)
        if created and created >= since:
            counts[t.category] = counts.get(t.category, 0) + 1
    return counts


def room_history_payload(room: str, history: list[Ticket], when: datetime) -> dict:
    recent = sorted(history, key=lambda t: t.created_at, reverse=True)[:10]
    return {
        "room": room,
        "total_tickets": len(history),
        f"counts_last_{config.REPEAT_WINDOW_DAYS}_days": count_recent_by_category(history, when),
        "tickets": [
            {"ticket_id": t.ticket_id, "created_at": t.created_at, "category": t.category,
             "urgency": t.urgency, "status": t.status, "summary": t.summary}
            for t in recent
        ],
    }


def _faq_sections() -> list[tuple[str, str]]:
    text = classifier.load_faq()
    sections = []
    for block in re.split(r"\n(?=## )", text):
        title = block.splitlines()[0].lstrip("# ").strip() if block.strip() else ""
        sections.append((title, block.strip()))
    return sections


def policy_lookup(topic: str) -> dict:
    """Keyword match over FAQ sections. Returns the best sections, or the whole FAQ."""
    words = {w for w in re.findall(r"\w+", normalize(topic)) if len(w) > 2}
    scored = []
    for title, body in _faq_sections():
        haystack = normalize(body)
        score = sum(1 for w in words if w in haystack) + 2 * sum(1 for w in words if w in normalize(title))
        if score:
            scored.append((score, body))
    if not scored:
        return {"topic": topic, "found": False, "policy": classifier.load_faq()}
    scored.sort(key=lambda x: -x[0])
    return {"topic": topic, "found": True, "policy": "\n\n".join(b for _, b in scored[:2])}


# --- The loop -----------------------------------------------------------------------------


def run_agent(message: str, room_hint: str = "", history_fn: Optional[HistoryFn] = None,
              when: Optional[datetime] = None) -> AgentResult:
    if history_fn is None:
        from app import sheets  # imported lazily so eval/tests can run without Sheets
        history_fn = sheets.get_tickets_by_room
    when = when or now_fn()

    escalated, reason = False, ""
    tool_log: list[dict] = []
    final: Optional[Analysis] = None

    chat = llm.ToolChat(classifier.system_prompt(with_tools=True), TOOLS)
    turn = chat.send(user_text=classifier.user_message(message, room_hint))
    nudged = False

    for _ in range(config.AGENT_MAX_TURNS):
        if not turn.calls:
            if nudged:
                break
            nudged = True
            turn = chat.send(user_text="Hãy kết thúc bằng cách gọi công cụ submit_analysis.")
            continue

        results = []
        for call in turn.calls:
            entry = {"tool": call.name, "args": call.args}
            if call.name == "get_room_history":
                room = normalize_room(call.args.get("room", ""))
                result = room_history_payload(room, history_fn(room) if room else [], when)
                entry["result"] = f"{result['total_tickets']} tickets"
            elif call.name == "get_policy":
                result = policy_lookup(str(call.args.get("topic", "")))
                entry["result"] = "found" if result["found"] else "full FAQ"
            elif call.name == "escalate":
                escalated, reason = True, str(call.args.get("reason", "")).strip()[:300]
                result = {"ok": True}
            elif call.name == "submit_analysis":
                try:
                    final = classifier.validate(call.args, room_hint)
                    result = {"ok": True}
                except ValidationError as exc:
                    result = {"ok": False, "error": str(exc)[:500], "hint": "Sửa các trường lỗi và gọi lại."}
                entry["result"] = "ok" if final else "invalid"
            else:
                result = {"ok": False, "error": f"Không có công cụ {call.name}"}
            log.info("agent tool %s(%s) -> %s", call.name,
                     json.dumps(call.args, ensure_ascii=False)[:150], entry.get("result", result))
            tool_log.append(entry)
            results.append((call, result))

        if final is not None:
            break
        turn = chat.send(tool_results=results)

    if final is None:
        log.warning("Agent không trả kết quả hợp lệ, dùng classifier một lần gọi")
        return AgentResult(analysis=classifier.classify(message, room_hint), escalated=escalated,
                           escalation_reason=reason, tool_log=tool_log, used_fallback=True)

    return AgentResult(analysis=final, escalated=escalated, escalation_reason=reason, tool_log=tool_log)
