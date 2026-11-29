"""Settings loaded from environment variables (.env locally, Railway variables in production).

Every value has a default except the secrets, so tests can import the app without any .env.
Secrets are checked only when a module actually needs them (see `require`).
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT_DIR / "prompts"
DATA_DIR = ROOT_DIR / "data"

load_dotenv(ROOT_DIR / ".env")


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _float(name: str, default: float) -> float:
    raw = _get(name)
    return float(raw) if raw else default


def _int(name: str, default: int) -> int:
    raw = _get(name)
    return int(raw) if raw else default


def _bool(name: str, default: bool) -> bool:
    raw = _get(name).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


# --- LLM (Gemini) -------------------------------------------------------------------------
GEMINI_API_KEY = _get("GEMINI_API_KEY")
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-3.8-flash")
# Free tier has low requests-per-minute limits: keep a minimum gap between LLM calls.
LLM_MIN_INTERVAL_SEC = _float("LLM_MIN_INTERVAL_SEC", 4.0)
LLM_TEMPERATURE = _float("LLM_TEMPERATURE", 0.1)
AGENT_MAX_TURNS = _int("AGENT_MAX_TURNS", 5)

# --- Google Sheets ------------------------------------------------------------------------
GOOGLE_SHEET_ID = _get("GOOGLE_SHEET_ID")
# Locally: path to the key file. On Railway: paste the whole JSON (or its base64) instead.
GOOGLE_SERVICE_ACCOUNT_FILE = _get("GOOGLE_SERVICE_ACCOUNT_FILE", "secrets/service_account.json")
GOOGLE_SERVICE_ACCOUNT_JSON = _get("GOOGLE_SERVICE_ACCOUNT_JSON")
# Tab that Google Forms writes to. Google names it "Form Responses 1" (English UI)
# or "Câu trả lời biểu mẫu 1" (Vietnamese UI). Leave empty to disable form import.
FORM_TAB_NAME = _get("FORM_TAB_NAME", "Form Responses 1")

# --- Zalo bot -----------------------------------------------------------------------------
ZALO_BOT_TOKEN = _get("ZALO_BOT_TOKEN")
ZALO_API_BASE = _get("ZALO_API_BASE", "https://bot-api.zaloplatforms.com")
# Staff link their Zalo account with: dangky <REGISTER_CODE> <name in Staff tab>
REGISTER_CODE = _get("REGISTER_CODE")
ENABLE_BOT = _bool("ENABLE_BOT", True)

# --- Business rules (assumptions: easy to change here) ------------------------------------
TIMEZONE_NAME = _get("TIMEZONE", "Asia/Ho_Chi_Minh")
TZ = ZoneInfo(TIMEZONE_NAME)
SLA_HOURS = {
    "high": _float("SLA_HIGH_HOURS", 1.0),
    "normal": _float("SLA_NORMAL_HOURS", 24.0),
}
CONFIDENCE_THRESHOLD = _float("CONFIDENCE_THRESHOLD", 0.7)
REMIND_INTERVAL_MIN = _int("REMIND_INTERVAL_MIN", 30)
MAX_REMINDERS = _int("MAX_REMINDERS", 2)
# A room with this many earlier tickets of the same category (within the window) is
# escalated even if the agent forgot to: a fixed rule as a safety net under the AI.
REPEAT_ESCALATION_COUNT = _int("REPEAT_ESCALATION_COUNT", 2)
REPEAT_WINDOW_DAYS = _int("REPEAT_WINDOW_DAYS", 30)
# After this many failed attempts a feedback row is marked FAILED and the manager is told.
MAX_PROCESS_ATTEMPTS = _int("MAX_PROCESS_ATTEMPTS", 3)

# --- Schedule -----------------------------------------------------------------------------
INTAKE_INTERVAL_SEC = _int("INTAKE_INTERVAL_SEC", 60)
REMINDER_INTERVAL_MIN = _int("REMINDER_JOB_INTERVAL_MIN", 30)
WEEKLY_REPORT_DAY = _get("WEEKLY_REPORT_DAY", "mon")
WEEKLY_REPORT_HOUR = _int("WEEKLY_REPORT_HOUR", 8)

LOG_LEVEL = _get("LOG_LEVEL", "INFO")


class ConfigError(RuntimeError):
    pass


def require(*names: str) -> None:
    """Fail fast with a readable message when a needed secret is missing."""
    missing = [n for n in names if not globals().get(n)]
    if missing:
        raise ConfigError(
            "Thiếu biến môi trường: " + ", ".join(missing) + ". Xem .env.example và README."
        )


def service_account_info() -> dict:
    """Return the service-account key as a dict, from env (Railway) or from a file (local)."""
    if GOOGLE_SERVICE_ACCOUNT_JSON:
        raw = GOOGLE_SERVICE_ACCOUNT_JSON
        if not raw.lstrip().startswith("{"):
            raw = base64.b64decode(raw).decode("utf-8")
        return json.loads(raw)
    path = Path(GOOGLE_SERVICE_ACCOUNT_FILE)
    if not path.is_absolute():
        path = ROOT_DIR / path
    if not path.exists():
        raise ConfigError(
            f"Không tìm thấy key service account: đặt GOOGLE_SERVICE_ACCOUNT_JSON hoặc tạo file {path}"
        )
    return json.loads(path.read_text(encoding="utf-8"))
