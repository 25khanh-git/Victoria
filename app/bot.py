"""The only module that talks to Zalo (Zalo Bot Platform, https://bot.zaloplatforms.com/docs/).

API facts this code relies on (from the official docs):
  - URL: https://bot-api.zaloplatforms.com/bot<TOKEN>/<method>, POST with a JSON body.
  - Response: {"ok": true, "result": ...} or {"ok": false, "error_code": ..., "description": ...}
  - getUpdates returns ONE event per call in `result` (not a list); error 408 = no new event.
  - getUpdates and a webhook are mutually exclusive: we call deleteWebhook before polling.
  - sendMessage text is 1-2000 characters. No buttons/keyboards are documented, so staff
    use short typed commands instead.

Command parsing (`parse_command`) is pure and tested; it accepts upper/lower case,
with or without Vietnamese accents, and with full or short ticket codes.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional

import httpx

from app import config
from app.utils import normalize

log = logging.getLogger(__name__)

MAX_TEXT = 2000


class ZaloError(RuntimeError):
    def __init__(self, code: int, description: str):
        super().__init__(f"Zalo API {code}: {description}")
        self.code = code


_http: Optional[httpx.Client] = None


def _client() -> httpx.Client:
    global _http
    if _http is None:
        config.require("ZALO_BOT_TOKEN")
        _http = httpx.Client(timeout=httpx.Timeout(40.0, connect=10.0))
    return _http


def _call(method: str, payload: Optional[dict] = None, timeout: Optional[float] = None):
    url = f"{config.ZALO_API_BASE}/bot{config.ZALO_BOT_TOKEN}/{method}"
    kwargs = {"json": payload or {}}
    if timeout:
        kwargs["timeout"] = timeout
    resp = _client().post(url, **kwargs)
    try:
        data = resp.json()
    except ValueError:
        raise ZaloError(resp.status_code, resp.text[:200])
    if not data.get("ok"):
        raise ZaloError(int(data.get("error_code") or resp.status_code), str(data.get("description", "")))
    return data.get("result")


def get_me() -> dict:
    return _call("getMe")


def delete_webhook() -> None:
    _call("deleteWebhook")


def split_text(text: str, limit: int = MAX_TEXT) -> list[str]:
    """Split long text on line breaks so each piece fits Zalo's 2000-character limit."""
    text = text.strip() or "."
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = ""
        current += line
    if current.strip():
        chunks.append(current)
    return [c.strip() for c in chunks if c.strip()]


def send_message(chat_id: str, text: str) -> None:
    if not chat_id:
        log.warning("Bỏ qua tin nhắn: thiếu chat_id")
        return
    for part in split_text(text):
        _call("sendMessage", {"chat_id": chat_id, "text": part})


@dataclass
class IncomingMessage:
    chat_id: str
    sender_name: str
    text: str


def get_update(wait_seconds: int = 30) -> Optional[IncomingMessage]:
    """Long-poll for one event. Returns None when nothing arrived or it is not text."""
    try:
        result = _call("getUpdates", {"timeout": str(wait_seconds)}, timeout=wait_seconds + 10)
    except ZaloError as exc:
        if exc.code == 408:  # no new event within the wait time
            return None
        raise
    except httpx.ReadTimeout:
        return None
    if not result:
        return None
    events = result if isinstance(result, list) else [result]
    for event in events:  # the docs say one object; accept a list too, just in case
        message = (event or {}).get("message") or {}
        if event.get("event_name") != "message.text.received":
            chat_id = (message.get("chat") or {}).get("id")
            if chat_id:
                return IncomingMessage(chat_id=str(chat_id), sender_name="", text="")
            continue
        return IncomingMessage(
            chat_id=str((message.get("chat") or {}).get("id", "")),
            sender_name=str((message.get("from") or {}).get("display_name", "")),
            text=str(message.get("text", "")),
        )
    return None


# --- Command parsing ----------------------------------------------------------------------

COMMANDS = {
    "nhan": "accept", "nhanviec": "accept", "accept": "accept",
    "xong": "done", "done": "done", "hoanthanh": "done",
    "duyet": "approve", "approve": "approve", "ok": "approve",
    "sua": "edit", "edit": "edit",
    "giao": "assign", "assign": "assign",
    "viec": "list", "list": "list", "ds": "list", "danhsach": "list",
    "baocao": "report", "report": "report",
    "dangky": "register", "register": "register",
    "huongdan": "help", "help": "help", "hd": "help", "menu": "help", "?": "help",
}

# T-20261129-012, T-012, t012, 012, #12
TICKET_TOKEN_RE = re.compile(r"^#?(?:t-?)?(\d{8}-)?(\d{1,3})$", re.IGNORECASE)


@dataclass
class Command:
    action: str               # accept, done, approve, edit, assign, list, report, register, help, unknown
    ticket_ref: str = ""      # "T-20261129-012" (full) or "012" (short) or "" (missing)
    rest: str = ""            # remaining text, original case and accents kept


def _ticket_ref(token: str) -> str:
    m = TICKET_TOKEN_RE.match(token.strip())
    if not m:
        return ""
    if m.group(1):
        return f"T-{m.group(1)}{int(m.group(2)):03d}"
    return f"{int(m.group(2)):03d}"


def parse_command(text: str) -> Command:
    raw = (text or "").strip()
    if not raw:
        return Command("unknown")
    tokens = raw.split()
    first = normalize(tokens[0]).rstrip(":.,!")
    used = 1  # how many tokens the command word takes
    # two-word commands: "đăng ký", "hướng dẫn", "báo cáo", "nhận việc", "danh sách"
    if len(tokens) > 1:
        joined = first + normalize(tokens[1]).rstrip(":.,!")
        if joined in COMMANDS and (first not in COMMANDS or joined == "nhanviec"):
            first, used = joined, 2
    action = COMMANDS.get(first, "unknown")
    if action == "unknown":
        return Command("unknown", rest=raw)

    ref = ""
    if action in ("accept", "done", "approve", "edit", "assign") and len(tokens) > used:
        ref = _ticket_ref(tokens[used])
        if ref:
            used += 1
    # the remainder keeps the original text (accents, case, spacing): needed for `sua` replies
    pieces = re.split(r"\s+", raw, maxsplit=used)
    rest = pieces[used] if len(pieces) > used else ""
    return Command(action=action, ticket_ref=ref, rest=rest.strip())


def resolve_ticket_ref(ref: str, candidate_ids: list[str]) -> tuple[Optional[str], str]:
    """Turn a full/short/missing ref into one ticket id from `candidate_ids`.

    Returns (ticket_id, error_message). Short refs match the last 3 digits; when several
    match, the most recent wins (ids sort by date). A missing ref works only when there is
    exactly one candidate.
    """
    ids = sorted(set(candidate_ids), reverse=True)
    if not ref:
        if len(ids) == 1:
            return ids[0], ""
        if not ids:
            return None, "Không có ticket nào phù hợp."
        return None, "Bạn có nhiều ticket, hãy ghi rõ mã, ví dụ: " + ", ".join(ids[:5])
    if ref.startswith("T-"):
        return (ref, "") if ref in ids else (None, f"Không tìm thấy {ref} trong các ticket của bạn.")
    matches = [i for i in ids if i.endswith("-" + ref)]
    if matches:
        return matches[0], ""
    return None, f"Không tìm thấy ticket có mã kết thúc bằng {ref}."
