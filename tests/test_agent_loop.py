"""The agent loop, tested with a scripted fake LLM (no network, no API key)."""

from datetime import timedelta

from app import agent, llm
from app.models import Analysis, Ticket
from app.utils import fmt_time, now

FINAL = {
    "category": "maintenance", "urgency": "high", "room": "302", "summary": "Điều hòa phòng 302 ồn",
    "language": "en", "confidence": 0.93, "draft_reply": "We are sorry...",
}


class ScriptedChat:
    """Replays a list of Turns; records what the agent sent back."""

    script: list[llm.Turn] = []
    sent: list = []

    def __init__(self, system, tools):
        self.turns = list(ScriptedChat.script)
        ScriptedChat.sent = []

    def send(self, user_text=None, tool_results=None):
        ScriptedChat.sent.append({"text": user_text, "results": tool_results})
        return self.turns.pop(0) if self.turns else llm.Turn()


def history(room):
    return [
        Ticket(ticket_id=f"T-20261120-00{i}", feedback_id="x", category="maintenance", urgency="normal",
               room=room, summary="AC", status="done", created_at=fmt_time(now() - timedelta(days=d)))
        for i, d in ((1, 10), (2, 3))
    ]


def call(name, **args):
    return llm.ToolCall(name=name, args=args)


def test_agent_looks_up_history_escalates_and_submits(monkeypatch):
    ScriptedChat.script = [
        llm.Turn(calls=[call("get_room_history", room="302")]),
        llm.Turn(calls=[call("escalate", reason="Lần thứ 3 phòng 302 báo điều hòa")]),
        llm.Turn(calls=[call("submit_analysis", **FINAL)]),
    ]
    monkeypatch.setattr(llm, "ToolChat", ScriptedChat)
    res = agent.run_agent("The AC in room 302 is very loud", history_fn=history)

    assert res.analysis.category == "maintenance"
    assert res.escalated and "302" in res.escalation_reason
    assert [e["tool"] for e in res.tool_log] == ["get_room_history", "escalate", "submit_analysis"]
    # the history tool result was sent back to the model with the per-category count
    first_result = ScriptedChat.sent[1]["results"][0][1]
    assert first_result["total_tickets"] == 2
    assert first_result["counts_last_30_days"] == {"maintenance": 2}


def test_invalid_submit_gets_error_then_retry(monkeypatch):
    ScriptedChat.script = [
        llm.Turn(calls=[call("submit_analysis", **{**FINAL, "category": "closed"})]),
        llm.Turn(calls=[call("submit_analysis", **FINAL)]),
    ]
    monkeypatch.setattr(llm, "ToolChat", ScriptedChat)
    res = agent.run_agent("x", history_fn=lambda r: [])
    assert res.analysis.category == "maintenance"
    assert ScriptedChat.sent[1]["results"][0][1]["ok"] is False
    assert not res.used_fallback


def test_falls_back_to_classifier_when_model_never_submits(monkeypatch):
    ScriptedChat.script = [llm.Turn(text="I think it's maintenance")]
    monkeypatch.setattr(llm, "ToolChat", ScriptedChat)
    monkeypatch.setattr(agent.classifier, "classify", lambda m, r="": Analysis(**FINAL))
    res = agent.run_agent("x", history_fn=lambda r: [])
    assert res.used_fallback and res.analysis.category == "maintenance"
    # it nudged the model once before giving up
    assert any(s["text"] and "submit_analysis" in s["text"] for s in ScriptedChat.sent)


def test_unknown_tool_is_reported_not_run(monkeypatch):
    ScriptedChat.script = [
        llm.Turn(calls=[call("send_message_to_guest", text="hi")]),
        llm.Turn(calls=[call("submit_analysis", **FINAL)]),
    ]
    monkeypatch.setattr(llm, "ToolChat", ScriptedChat)
    agent.run_agent("x", history_fn=lambda r: [])
    assert ScriptedChat.sent[1]["results"][0][1]["ok"] is False


def test_turn_limit(monkeypatch):
    ScriptedChat.script = [llm.Turn(calls=[call("get_policy", topic="wifi")]) for _ in range(20)]
    monkeypatch.setattr(llm, "ToolChat", ScriptedChat)
    monkeypatch.setattr(agent.classifier, "classify", lambda m, r="": Analysis(**FINAL))
    res = agent.run_agent("x", history_fn=lambda r: [])
    assert res.used_fallback
    assert len(ScriptedChat.sent) <= agent.config.AGENT_MAX_TURNS + 1


def test_policy_lookup_finds_checkout():
    res = agent.policy_lookup("giờ check-out")
    assert res["found"] and "12:00" in res["policy"]


def test_policy_lookup_unknown_returns_whole_faq():
    res = agent.policy_lookup("xyzzy")
    assert not res["found"] and "Wifi" in res["policy"]
