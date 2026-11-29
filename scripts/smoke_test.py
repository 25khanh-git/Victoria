"""Stage 0 checkpoint: can we reach Google Sheets, Gemini and Zalo?

    python -m scripts.smoke_test                 # checks all three; waits for you to message the bot
    python -m scripts.smoke_test --chat-id XXX   # sends "hello" to a chat_id you already know
    python -m scripts.smoke_test --skip-zalo     # only Sheets + Gemini

Message the bot from your Zalo while it waits: it prints your chat_id and replies "hello".
"""

from __future__ import annotations

import argparse
import sys
import time

from app import config


def check_sheets() -> None:
    from app import sheets
    from app.utils import fmt_time, now

    book = sheets.spreadsheet()
    try:
        ws = book.worksheet("Smoke")
    except Exception:
        ws = book.add_worksheet(title="Smoke", rows=100, cols=3)
    ws.append_row(["smoke test", fmt_time(now())], value_input_option="RAW")
    print(f"  OK  Google Sheets: đã ghi 1 dòng vào tab 'Smoke' của '{book.title}' (có thể xóa tab này)")


def check_gemini() -> None:
    from app import llm

    reply = llm.generate_text("Trả lời đúng một từ.", "Nói 'OK'.", label="smoke")
    print(f"  OK  Gemini ({config.GEMINI_MODEL}): {reply[:50]!r}")


def check_zalo(chat_id: str | None, wait: int) -> None:
    from app import bot

    me = bot.get_me()
    print(f"  OK  Zalo bot: {me.get('account_name')} (id {me.get('id')})")
    bot.delete_webhook()
    if not chat_id:
        print(f"  ... Hãy nhắn bất kỳ tin gì cho bot từ Zalo của bạn (chờ tối đa {wait} giây)")
        deadline = time.time() + wait
        while time.time() < deadline and not chat_id:
            msg = bot.get_update(wait_seconds=30)
            if msg:
                chat_id = msg.chat_id
                print(f"  OK  Nhận tin từ {msg.sender_name!r}: {msg.text!r}")
                print(f"      chat_id của bạn: {chat_id}   <- dán vào cột zalo_chat_id ở tab Staff")
        if not chat_id:
            raise RuntimeError("không nhận được tin nào")
    bot.send_message(chat_id, "hello 👋 từ Victoria feedback bot")
    print(f"  OK  Đã gửi 'hello' tới {chat_id}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chat-id")
    parser.add_argument("--skip-zalo", action="store_true")
    parser.add_argument("--wait", type=int, default=120)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    checks = [("Google Sheets", check_sheets), ("Gemini", check_gemini)]
    if not args.skip_zalo:
        checks.append(("Zalo", lambda: check_zalo(args.chat_id, args.wait)))
    failed = 0
    for name, fn in checks:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"  LỖI {name}: {exc}")
    print("\nTất cả đều chạy được." if not failed else f"\n{failed} phần bị lỗi, xem hướng dẫn trong README.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
