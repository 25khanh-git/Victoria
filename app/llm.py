"""The only module that talks to the LLM provider (Google Gemini).

Everything else uses three provider-neutral functions:
  - generate_json(system, user, schema)  -> dict     (one call, structured output)
  - generate_text(system, user)          -> str      (one call, free text)
  - ToolChat(system, tools).send(...)    -> Turn     (one step of a tool-use conversation)
To switch to Claude or GPT, rewrite this file and keep these signatures.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from google import genai
from google.genai import errors, types

from app import config

log = logging.getLogger(__name__)

_client: Optional[genai.Client] = None
_rate_lock = threading.Lock()
_last_call = 0.0

# Running token totals, logged after each call, used to estimate the monthly cost.
usage_totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

RETRYABLE_CODES = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    pass


def client() -> genai.Client:
    global _client
    if _client is None:
        config.require("GEMINI_API_KEY")
        _client = genai.Client(api_key=config.GEMINI_API_KEY)
    return _client


def _wait_for_rate_limit() -> None:
    """Free tier allows only a few requests per minute: space calls out."""
    global _last_call
    with _rate_lock:
        gap = config.LLM_MIN_INTERVAL_SEC - (time.monotonic() - _last_call)
        if gap > 0:
            time.sleep(gap)
        _last_call = time.monotonic()


def _record_usage(response: types.GenerateContentResponse, label: str) -> None:
    meta = response.usage_metadata
    inp = (meta.prompt_token_count or 0) if meta else 0
    out = ((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)) if meta else 0
    usage_totals["calls"] += 1
    usage_totals["input_tokens"] += inp
    usage_totals["output_tokens"] += out
    log.info("LLM %s: %d in / %d out tokens (total %d calls, %d in, %d out)",
             label, inp, out, usage_totals["calls"], usage_totals["input_tokens"],
             usage_totals["output_tokens"])


def _call(contents: Any, cfg: types.GenerateContentConfig, label: str,
          max_attempts: int = 4) -> types.GenerateContentResponse:
    """One API call with retry + exponential backoff on rate limits and server errors."""
    delay = 5.0
    for attempt in range(1, max_attempts + 1):
        _wait_for_rate_limit()
        try:
            response = client().models.generate_content(
                model=config.GEMINI_MODEL, contents=contents, config=cfg
            )
            _record_usage(response, label)
            return response
        except errors.APIError as exc:
            if exc.code in RETRYABLE_CODES and attempt < max_attempts:
                log.warning("LLM %s lỗi %s, thử lại sau %.0fs (lần %d)", label, exc.code, delay, attempt)
                time.sleep(delay)
                delay *= 2
                continue
            raise LLMError(f"Gemini API lỗi {exc.code}: {exc.message}") from exc
        except Exception as exc:  # network errors etc.
            if attempt < max_attempts:
                log.warning("LLM %s lỗi mạng %s, thử lại sau %.0fs", label, exc, delay)
                time.sleep(delay)
                delay *= 2
                continue
            raise LLMError(f"Gọi Gemini thất bại: {exc}") from exc
    raise LLMError("unreachable")


def generate_json(system: str, user: str, schema: dict, label: str = "json") -> dict:
    """Ask for a JSON object matching `schema` (JSON Schema). Returns the parsed dict."""
    cfg = types.GenerateContentConfig(
        system_instruction=system,
        temperature=config.LLM_TEMPERATURE,
        response_mime_type="application/json",
        response_json_schema=schema,
    )
    response = _call(user, cfg, label)
    text = response.text or ""
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM trả về JSON hỏng: {text[:200]}") from exc


def generate_text(system: str, user: str, label: str = "text") -> str:
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=0.3)
    return (_call(user, cfg, label).text or "").strip()


# --- Tool use -----------------------------------------------------------------------------


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema of the arguments


@dataclass
class ToolCall:
    name: str
    args: dict
    id: Optional[str] = None


@dataclass
class Turn:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)


class ToolChat:
    """A conversation where the model may ask us to run tools.

    The SDK can run Python functions automatically, but we switch that off: our own loop in
    agent.py decides what runs, logs every call and enforces the turn limit.
    """

    def __init__(self, system: str, tools: list[ToolSpec]):
        self.history: list[types.Content] = []
        self.config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=config.LLM_TEMPERATURE,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(
                    name=t.name, description=t.description, parameters_json_schema=t.parameters
                )
                for t in tools
            ])],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

    def send(self, user_text: Optional[str] = None,
             tool_results: Optional[list[tuple[ToolCall, dict]]] = None) -> Turn:
        parts: list[types.Part] = []
        if user_text:
            parts.append(types.Part.from_text(text=user_text))
        for call, result in tool_results or []:
            part = types.Part.from_function_response(name=call.name, response=result)
            if call.id and part.function_response is not None:
                part.function_response.id = call.id
            parts.append(part)
        self.history.append(types.Content(role="user", parts=parts))

        response = _call(self.history, self.config, "agent")
        candidate = response.candidates[0] if response.candidates else None
        if candidate is None or candidate.content is None:
            raise LLMError("Gemini không trả về nội dung (có thể bị bộ lọc an toàn chặn)")
        # Keep the model's turn exactly as returned (it may carry thought signatures that
        # Gemini 3 needs to see again on the next request).
        self.history.append(candidate.content)

        calls = [ToolCall(name=fc.name, args=dict(fc.args or {}), id=fc.id)
                 for fc in (response.function_calls or [])]
        text = "".join(p.text for p in candidate.content.parts or [] if p.text and not p.thought)
        return Turn(text=text.strip(), calls=calls)
