"""Entry point: `python -m app.main`.

Starts the scheduler (intake every minute, reminders every 30 min, weekly report Monday 8:00)
in background threads, then long-polls Zalo for staff commands in the main thread.

Run exactly ONE instance: two copies would each process the same feedback.
"""

from __future__ import annotations

import logging
import signal
import sys
import time

from apscheduler.schedulers.background import BackgroundScheduler

from app import bot, config, jobs, sheets

log = logging.getLogger("app")
_running = True


def setup_logging() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Vietnamese logs on a Windows console
    logging.basicConfig(
        level=config.LOG_LEVEL,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    for noisy in ("httpx", "httpcore", "google_genai", "apscheduler.executors.default", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _stop(*_):
    global _running
    log.info("Nhận tín hiệu dừng, đang tắt...")
    _running = False


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=config.TZ, job_defaults={"coalesce": True, "max_instances": 1})
    scheduler.add_job(jobs.intake_job, "interval", seconds=config.INTAKE_INTERVAL_SEC,
                      id="intake", next_run_time=None)
    scheduler.add_job(jobs.reminder_job, "interval", minutes=config.REMINDER_INTERVAL_MIN, id="reminders")
    scheduler.add_job(jobs.weekly_report_job, "cron", day_of_week=config.WEEKLY_REPORT_DAY,
                      hour=config.WEEKLY_REPORT_HOUR, minute=0, id="weekly_report")
    scheduler.start()
    # run intake once right away instead of waiting a full interval
    scheduler.get_job("intake").modify(next_run_time=jobs.now())
    return scheduler


def poll_zalo_forever() -> None:
    """Main thread: wait for staff messages and answer them."""
    try:
        bot.delete_webhook()  # getUpdates does not work while a webhook is set
    except Exception as exc:
        log.warning("deleteWebhook lỗi (bỏ qua): %s", exc)
    me = bot.get_me()
    log.info("Zalo bot sẵn sàng: %s", me.get("account_name", me))

    backoff = 2.0
    while _running:
        try:
            msg = bot.get_update(wait_seconds=30)
            backoff = 2.0
        except Exception as exc:
            log.warning("getUpdates lỗi: %s (thử lại sau %.0fs)", exc, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue
        if msg is None:
            continue
        log.info("Tin từ %s (%s): %s", msg.chat_id, msg.sender_name, msg.text[:100])
        try:
            reply = jobs.handle_message(msg)
        except Exception:
            log.exception("Xử lý lệnh lỗi")
            reply = "Có lỗi khi xử lý lệnh, vui lòng thử lại sau ít phút."
        if reply:
            jobs._send(msg.chat_id, reply)


def main() -> None:
    setup_logging()
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    config.require("GEMINI_API_KEY", "GOOGLE_SHEET_ID")
    log.info("Khởi động. Model: %s, múi giờ: %s", config.GEMINI_MODEL, config.TIMEZONE_NAME)
    changes = sheets.ensure_tabs()
    if changes:
        log.info("Đã chuẩn bị Google Sheet: %s", "; ".join(changes))

    scheduler = start_scheduler()
    try:
        if config.ENABLE_BOT:
            config.require("ZALO_BOT_TOKEN")
            poll_zalo_forever()
        else:
            log.info("ENABLE_BOT=false: chỉ chạy job, không đọc lệnh Zalo")
            while _running:
                time.sleep(1)
    finally:
        scheduler.shutdown(wait=False)
        log.info("Đã dừng.")


if __name__ == "__main__":
    main()
