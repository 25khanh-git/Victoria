"""Run one job by hand (useful for testing without waiting for the scheduler).

    python -m scripts.run_once add "Điều hòa phòng 302 kêu to, không ngủ được" --room 302
    python -m scripts.run_once intake        # process new feedback now
    python -m scripts.run_once reminders     # run the reminder check now
    python -m scripts.run_once report        # print the weekly report (add --send to send to managers)
"""

from __future__ import annotations

import argparse
import sys

from app import jobs, main as app_main, sheets


def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("job", choices=["add", "intake", "reminders", "report"])
    parser.add_argument("message", nargs="?")
    parser.add_argument("--room", default="")
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    app_main.setup_logging()

    if args.job == "add":
        if not args.message:
            parser.error("cần nội dung phản hồi")
        fid = sheets.add_feedback(args.message, room=args.room, source="manual")
        print(f"Đã thêm {fid}. Chạy 'intake' (hoặc chờ app đang chạy) để xử lý.")
    elif args.job == "intake":
        jobs.intake_job()
    elif args.job == "reminders":
        jobs.reminder_job()
    elif args.job == "report":
        if args.send:
            jobs.weekly_report_job()
            print("Đã gửi báo cáo cho quản lý.")
        else:
            print(jobs.weekly_report_text())


if __name__ == "__main__":
    run()
