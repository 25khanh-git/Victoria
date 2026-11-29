"""Create the Feedback / Tickets / Staff tabs (with headers) and fill Staff with demo rows.

    python -m scripts.setup_sheet

Safe to run again: existing tabs and data are kept; only missing tabs/columns are added.
"""

from __future__ import annotations

import csv
import sys

from app import config, sheets


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    changes = sheets.ensure_tabs()
    print("Tabs:", "; ".join(changes) if changes else "đã đủ, không đổi gì")

    if sheets.get_staff():
        print("Tab Staff đã có dữ liệu, không ghi đè.")
    else:
        with (config.DATA_DIR / "staff_demo.csv").open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        ws = sheets.worksheet(sheets.STAFF_TAB)
        header = ws.row_values(1)
        ws.append_rows([[r.get(h, "") for h in header] for r in rows], value_input_option="RAW")
        print(f"Đã thêm {len(rows)} dòng nhân viên mẫu vào tab Staff.")

    book = sheets.spreadsheet()
    print(f"\nXong. Mở Sheet: https://docs.google.com/spreadsheets/d/{book.id}")
    print("Tiếp theo: nhắn bot 'dangky <REGISTER_CODE> Quản lý' từ Zalo của bạn (khi app đang chạy).")


if __name__ == "__main__":
    main()
