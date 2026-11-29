# Hướng dẫn cài đặt từ đầu đến khi chạy trên Railway

Làm lần lượt. Mỗi bước có một mốc kiểm tra; chưa đạt thì chưa sang bước sau.

## 1. Chạy trên máy

```powershell
cd victoria-feedback-agent
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
pytest -q          # mốc: tất cả test pass, chưa cần khóa nào
```

## 2. Gemini API key

1. Vào https://aistudio.google.com/apikey, đăng nhập Google, bấm **Create API key**.
2. Dán vào `.env`: `GEMINI_API_KEY=...`
3. Xem giới hạn gói miễn phí của model trong AI Studio (mục Rate limits). Nếu hay gặp lỗi 429, tăng `LLM_MIN_INTERVAL_SEC` hoặc đổi `GEMINI_MODEL=gemini-3.5-flash-lite`.

> Lưu ý: với gói miễn phí, Google có thể dùng nội dung gửi lên để cải thiện sản phẩm. Demo chỉ dùng dữ liệu giả lập nên chấp nhận được; khi dùng dữ liệu khách thật phải chuyển sang gói trả phí.

## 3. Google Sheets + service account

1. Vào https://console.cloud.google.com, tạo project mới (ví dụ `victoria-feedback`).
2. **APIs & Services → Library**: bật **Google Sheets API**.
3. **IAM & Admin → Service Accounts → Create service account**, đặt tên `feedback-bot`, bỏ qua phần phân quyền.
4. Mở service account vừa tạo → **Keys → Add key → Create new key → JSON**. File tải về: lưu thành `secrets/service_account.json` trong thư mục dự án (thư mục `secrets/` đã nằm trong `.gitignore`).
5. Tạo một Google Sheet mới tên "Victoria Feedback". Bấm **Share**, dán email của service account (dạng `feedback-bot@<project>.iam.gserviceaccount.com`), quyền **Editor**.
6. Vào **File → Settings**, đặt **Time zone = (GMT+07:00) Bangkok/Hanoi**.
7. Copy ID trong URL của Sheet (`https://docs.google.com/spreadsheets/d/<ID>/edit`) vào `.env`: `GOOGLE_SHEET_ID=<ID>`.
8. Chạy:
   ```powershell
   python -m scripts.setup_sheet    # tạo 3 tab Feedback / Tickets / Staff + nhân viên mẫu
   ```

## 4. Google Form (khách gửi phản hồi)

1. Trong Google Sheet: **Tools → Create a new form** (form sẽ tự liên kết với Sheet).
2. Tạo câu hỏi **đúng thứ tự** (app đọc theo vị trí cột):
   1. `Số phòng / Room number` (Short answer, không bắt buộc)
   2. `Phản hồi của bạn / Your feedback` (Paragraph, bắt buộc)
   3. `Liên hệ (không bắt buộc) / Contact (optional)` (Short answer)
3. Gửi thử một câu trả lời. Sheet sẽ có tab mới `Form Responses 1` (hoặc `Câu trả lời biểu mẫu 1` nếu Google của bạn để tiếng Việt). Ghi đúng tên tab đó vào `FORM_TAB_NAME` trong `.env`.
4. Bấm **Send → link** để lấy link form (dùng để quay video demo, hoặc in QR đặt trong phòng).

## 5. Zalo bot

1. Mở https://bot.zaloplatforms.com, đăng nhập bằng Zalo, tạo bot mới, copy **Bot Token** vào `.env`: `ZALO_BOT_TOKEN=...`
2. Đặt một mã đăng ký bất kỳ, ví dụ `REGISTER_CODE=vs2026`.
3. Kiểm tra kết nối (mốc của giai đoạn 0):
   ```powershell
   python -m scripts.smoke_test
   ```
   Khi script chờ, mở Zalo, tìm bot và nhắn "hi". Script in ra `chat_id` của bạn và bot trả lời "hello".

## 6. Chạy toàn bộ trên máy

```powershell
python -m scripts.seed_demo     # (tuỳ chọn) dữ liệu cũ: 2 ticket điều hòa phòng 302 + ~20 ticket đã xong
python -m app.main              # chạy bot + lịch; Ctrl+C để dừng
```

Trong Zalo:
- Nhắn bot: `dangky vs2026 Quản lý` → bạn là quản lý.
- Nếu có tài khoản Zalo thứ hai: `dangky vs2026 Minh` → tài khoản đó là nhân viên bảo trì.
  (Loại việc chưa có nhân viên đăng ký sẽ được giao cho quản lý.)
- Gửi form: "Điều hòa phòng 302 kêu to, không ngủ được", ghi phòng 302.
- Trong vòng 1 phút: Minh nhận "VIỆC MỚI", quản lý nhận bản nháp + cảnh báo lần thứ 3.
- Minh: `nhan` rồi `xong`. Quản lý: `duyet T-001` (số cuối của mã ticket).

Mốc: đi hết một vòng từ form đến ticket đóng và câu trả lời được duyệt.

## 7. Đo độ chính xác (eval)

```powershell
python -m eval.run_eval --limit 5            # thử nhanh
python -m eval.run_eval --note "prompt v1"   # đủ 40 mẫu, ~3-5 phút do giới hạn gói miễn phí
python -m eval.run_eval --mode agent --note "agent v1"
```
Kết quả: `eval/results/history.md` (bảng trước/sau) và file JSON chi tiết từng ca.

## 8. Đưa lên GitHub (repo công khai)

```powershell
git status          # KIỂM TRA: không được thấy .env hay secrets/ trong danh sách
git remote add origin https://github.com/<tài-khoản>/victoria-feedback-agent.git
git push -u origin main
```

## 9. Deploy lên Railway

1. https://railway.com → đăng nhập bằng GitHub → **New Project → Deploy from GitHub repo** → chọn repo.
   Railway thấy `Dockerfile` và `railway.json` nên tự build.
2. Vào service → **Variables** → **Raw Editor**, dán nội dung `.env` của bạn, rồi:
   - XÓA dòng `GOOGLE_SERVICE_ACCOUNT_FILE`.
   - Thêm `GOOGLE_SERVICE_ACCOUNT_JSON=` và dán TOÀN BỘ nội dung file `secrets/service_account.json` (dán nguyên JSON được; hoặc dạng base64:
     `[Convert]::ToBase64String([IO.File]::ReadAllBytes("secrets\service_account.json"))` trong PowerShell).
3. **Settings → Deploy**: đảm bảo chỉ có **1 replica**. Không cần domain công khai (đây là worker, không phải website).
4. **Quan trọng:** tắt app trên máy trước (`Ctrl+C`). Hai bản chạy cùng lúc sẽ xử lý trùng phản hồi và tranh nhau tin Zalo.
5. Xem **Deployments → Logs**, phải thấy:
   ```
   Khởi động. Model: gemini-3.8-flash, múi giờ: Asia/Ho_Chi_Minh
   Zalo bot sẵn sàng: ...
   ```
6. Gửi thử form một lần nữa → nhận tin Zalo → xong.

Chi phí: Railway gói Hobby khoảng 5 USD/tháng (đã gồm mức dùng nhỏ như app này). Gemini và Zalo Bot: miễn phí ở quy mô demo.

## 10. Dashboard (Looker Studio)

1. https://lookerstudio.google.com → **Create → Data source → Google Sheets** → chọn Sheet, tab **Tickets**.
2. Đổi kiểu trường `reported_at`, `closed_at` thành **Date & Time** (định dạng `YYYY-MM-DD HH:mm:ss`).
3. Thêm trường tính toán `Giờ xử lý` = `DATETIME_DIFF(closed_at, reported_at, MINUTE) / 60`.
4. Gợi ý biểu đồ: số ticket theo `category` (cột), theo tuần (đường), bảng phòng có nhiều ticket nhất, thẻ số "Giờ xử lý trung bình".

## Khi có lỗi

| Hiện tượng | Cách xử lý |
|---|---|
| `Thiếu biến môi trường` | Kiểm tra `.env` (máy) hoặc Variables (Railway) |
| `SpreadsheetNotFound` / 403 | Chưa share Sheet cho email service account, hoặc sai `GOOGLE_SHEET_ID` |
| Gemini `429` | Hết hạn mức phút/ngày của gói miễn phí: tăng `LLM_MIN_INTERVAL_SEC`, đổi sang flash-lite, hoặc chờ |
| Gemini `404` model | Model đã bị Google tắt: đổi `GEMINI_MODEL` theo danh sách trong AI Studio |
| Zalo `401` | Sai hoặc hết hạn `ZALO_BOT_TOKEN` |
| Bot không trả lời | Có bản thứ hai đang chạy (máy + Railway), hoặc chat_id chưa đăng ký |
| Form không được nhập | Sai `FORM_TAB_NAME`, hoặc câu hỏi form sai thứ tự |
