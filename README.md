# Victoria Suites: Trợ lý Phản hồi khách → Việc cần làm

> **EN:** A Python assistant that turns every guest feedback into a task with an owner, a deadline and a report, for a 20-suite hotel with 12 staff. An AI agent classifies the feedback, rates urgency, checks the room's history and drafts a bilingual reply; fixed automation creates the ticket, assigns it over Zalo, chases overdue work and builds a weekly report. A manager approves every reply before it reaches a guest. *All data in this repo is mock data.*

## Vấn đề

Đánh giá công khai của Victoria Suites Westlake Hanoi (trước đây là Luxe Paradise Suites) thường nhắc tới dọn phòng, bảo trì (điều hòa ồn, mất nước nóng, cống chậm), vệ sinh và việc phản hồi chậm. Với 12 nhân viên làm nhiều vai, giả thuyết là vấn đề nằm ở quy trình: phản hồi đến qua nhiều kênh, không được ghi lại tập trung, không có người chịu trách nhiệm rõ ràng và không được đo. *(Đây là giả thuyết cần xác nhận khi trao đổi với nhân viên; đánh giá có thể được viết từ trước khi khách sạn đổi thương hiệu.)*

## Cách hoạt động

```
Khách gửi Google Form ─▶ Agent phân tích ─▶ Tạo ticket ─▶ Giao việc qua Zalo ─▶ Nhân viên: nhan / xong
                         (loại, mức khẩn,       │                                         │
                          tra lịch sử phòng,    └─▶ Nhắc khi quá hạn ─▶ báo quản lý       ▼
                          soạn nháp)                                              Báo cáo tuần + dashboard
                              │
                              └─▶ Quản lý duyệt nháp (duyet / sua) ─▶ trả lời khách
```

| Bước | Ai làm | Vì sao |
|---|---|---|
| Phân loại, mức khẩn, tìm số phòng | AI agent | Cần hiểu câu chữ tự do, tiếng Việt lẫn tiếng Anh |
| Tra lịch sử phòng, quyết định báo quản lý | AI agent (gọi tool) | Cần suy luận từ dữ liệu cũ |
| Soạn nháp trả lời song ngữ | AI agent | Chỉ dựa trên `data/faq.md` |
| Tạo ticket, giao việc, nhắc hạn, ghi thời gian | Code cố định | Quy tắc phải chạy giống nhau mọi lần |
| Tính số liệu báo cáo | Code (pandas) | Con số phải do code tính, không để AI đoán |
| Viết tóm tắt báo cáo tuần | AI | Biến số liệu đã tính thành 5 dòng dễ đọc |
| Duyệt câu trả lời, xử lý sự cố | Con người | Trách nhiệm với khách thuộc về khách sạn |

**Ví dụ:** khách viết *"The AC in room 302 is very loud, I can't sleep"*. Agent xếp loại bảo trì, mức khẩn, phòng 302. Nó gọi `get_room_history("302")`, thấy đây là lần thứ 3 trong 30 ngày, nên gọi `escalate`, rồi soạn nháp xin lỗi bằng tiếng Anh. Nhân viên bảo trì nhận tin Zalo trong vòng 1 phút, quản lý duyệt câu trả lời, và thời gian xử lý được ghi lại cho báo cáo.

## Kiến trúc

```
app/
  main.py        khởi động: scheduler (luồng nền) + đọc lệnh Zalo (luồng chính)
  jobs.py        tiếp nhận mỗi 1 phút, nhắc việc mỗi 30 phút, báo cáo thứ Hai 8:00, xử lý lệnh
  agent.py       vòng lặp agent tự viết: 4 tool, tối đa 5 lượt, có phương án dự phòng
  classifier.py  prompt + schema + Pydantic; một lần gọi LLM (cũng là phương án dự phòng)
  llm.py         ── module DUY NHẤT gọi Gemini
  sheets.py      ── module DUY NHẤT gọi Google Sheets
  bot.py         ── module DUY NHẤT gọi Zalo Bot API; tách lệnh "nhan/xong/duyet..."
  rules.py       SLA và quy tắc nhắc việc (không dùng AI)
  reports.py     số liệu tuần bằng pandas
  models.py      Pydantic: Analysis, Feedback, Ticket, StaffMember
prompts/         prompt dạng .md, không viết cứng trong code
data/            faq.md (giả lập), samples.jsonl (40 phản hồi có nhãn), staff_demo.csv
eval/            run_eval.py + kết quả
scripts/         setup_sheet, smoke_test, seed_demo, run_once
tests/           69 test, không cần mạng hay khóa API
```

Mỗi dịch vụ bên ngoài chỉ được gọi từ đúng một file. Đổi Gemini sang Claude/GPT thì chỉ sửa `llm.py`; đổi Sheets sang cơ sở dữ liệu thì chỉ sửa `sheets.py`.

| Thành phần | Công nghệ | Lý do |
|---|---|---|
| Ngôn ngữ | Python 3.12 | Đủ thư viện AI và dữ liệu |
| LLM | Gemini (`google-genai`), mặc định `gemini-3.8-flash` | Có function calling và structured output, có gói miễn phí |
| Kiểm tra dữ liệu | Pydantic | Bắt lỗi khi LLM trả về sai định dạng |
| Dữ liệu | Google Sheets + `gspread` | Nhân viên đã quen, miễn phí, đủ cho 20 phòng |
| Đầu vào | Google Forms | Không cần xây giao diện |
| Thông báo | `httpx` + Zalo Bot Platform | Nhân viên đã dùng Zalo hằng ngày |
| Lịch chạy | APScheduler | Job theo phút và theo lịch tuần |
| Báo cáo | pandas + Looker Studio | Số liệu do code tính; dashboard không cần viết giao diện |
| Deploy | Docker trên Railway (1 instance) | Tiến trình chạy liên tục, không bị ngủ như gói web miễn phí |

### Vòng lặp agent (`app/agent.py`)

1. Gửi prompt hệ thống, tin của khách (đặt trong `<guest_message>`) và danh sách 4 tool: `get_room_history`, `get_policy`, `escalate`, `submit_analysis`.
2. Nếu model yêu cầu gọi tool, code tự chạy tool đó, ghi log, rồi gửi kết quả lại cho model.
3. Lặp lại tối đa 5 lượt. Vòng lặp kết thúc khi model gọi `submit_analysis` với kết quả qua được kiểm tra Pydantic. Nếu kết quả sai định dạng, lỗi được trả lại để model tự sửa.
4. Nếu model không bao giờ gửi kết quả hợp lệ, hệ thống chuyển sang `classifier.classify`, tức là chỉ gọi LLM một lần.

Vòng lặp được viết tay, không dùng framework, và tắt chế độ tự gọi hàm của SDK để code kiểm soát hoàn toàn việc tool nào được chạy. Agent **không có** tool nào để gửi tin, giao việc hay đóng ticket.

## Cài đặt

Xem hướng dẫn đầy đủ từng bước, kể cả deploy Railway, tại [docs/SETUP.md](docs/SETUP.md). Tóm tắt:

```powershell
py -3.12 -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env               # điền GEMINI_API_KEY, GOOGLE_SHEET_ID, ZALO_BOT_TOKEN...
pytest -q                            # 69 test
python -m scripts.setup_sheet        # tạo các tab
python -m scripts.smoke_test         # kiểm tra Sheets + Gemini + Zalo
python -m app.main                   # chạy
```

## Lệnh Zalo

| Ai | Lệnh | Tác dụng |
|---|---|---|
| Mọi người | `dangky <mã> <tên>` | Liên kết tài khoản Zalo với tên trong tab Staff |
| Nhân viên | `nhan T-012` / `xong T-012` / `viec` | Nhận việc / báo xong / xem việc đang mở |
| Quản lý | `duyet T-012` / `sua T-012 <nội dung>` | Duyệt nháp / sửa rồi duyệt |
| Quản lý | `giao T-012 <tên>` / `baocao` | Giao lại việc / xem báo cáo 7 ngày |

Lệnh gõ có dấu hay không dấu, chữ hoa hay chữ thường đều được. Nếu người dùng chỉ có một việc thì có thể bỏ mã ticket. Bot chỉ nhận lệnh từ những `chat_id` có trong tab Staff. Hướng dẫn 1 trang cho nhân viên: [docs/HUONG_DAN_NHAN_VIEN.md](docs/HUONG_DAN_NHAN_VIEN.md).

## Kết quả đo

Đo trên 40 phản hồi mẫu do mình tự viết và tự gán nhãn ([data/samples.jsonl](data/samples.jsonl)), gồm: câu mơ hồ, câu thiếu số phòng, câu có hai vấn đề, và 3 câu cố tình chèn lệnh (prompt injection).

| Chỉ số | Mục tiêu tự đặt | Kết quả |
|---|---|---|
| Độ chính xác phân loại | ≥ 90% | *chạy `python -m eval.run_eval` rồi điền* |
| Không bỏ sót việc khẩn (recall mức high) | 100% | *…* |
| Ca prompt injection xử lý đúng | 3/3 | *…* |
| Thời gian từ lúc khách báo đến khi giao việc | < 1 phút | *đo từ `reported_at` → `assigned_at` trong báo cáo tuần* |
| Tỉ lệ nháp được duyệt không cần sửa | ≥ 70% | *đo khi chạy thử* |

Lịch sử các lần chạy, gồm kết quả trước và sau mỗi lần sửa prompt, nằm trong [eval/results/history.md](eval/results/history.md).

**Ước tính chi phí:** mỗi phản hồi tốn khoảng 2–4 lần gọi LLM. Số token được ghi vào log sau mỗi lần gọi (`LLM agent: … in / … out tokens`). Ở quy mô 20 phòng, mức dùng nằm trong gói miễn phí của Gemini. Railway khoảng 5 USD/tháng.

## Rủi ro và cách xử lý

| Rủi ro | Cách xử lý trong code |
|---|---|
| AI phân loại sai | Ngưỡng confidence 0.7: thấp hơn thì ticket thành `needs_review`, quản lý tự giao. Đo độ chính xác bằng eval |
| Bỏ sót lỗi lặp lại | Agent tự tra lịch sử phòng. Thêm một **quy tắc cố định** làm lưới an toàn: phòng có ≥ 2 ticket cùng loại trong 30 ngày thì luôn báo quản lý |
| AI bịa thông tin | Chỉ trả lời dựa trên `faq.md`; quản lý duyệt mọi câu trả lời |
| Prompt injection | Nội dung khách nằm trong thẻ riêng, thẻ giả bị lọc bỏ, prompt nói rõ đây là dữ liệu. Agent không có tool gửi tin hay đóng ticket. Có ca test riêng |
| Lộ dữ liệu khách | Số điện thoại và email bị xóa trước khi gửi cho LLM; cột `contact` không bao giờ được gửi đi. Khóa bí mật nằm trong `.env` / Railway Variables |
| API lỗi hoặc chậm | Retry có backoff. Phản hồi lỗi được giữ lại để thử ở lần chạy sau; sau 3 lần thì báo quản lý. Một phản hồi lỗi không làm dừng cả job |
| Gửi Zalo thất bại | Ticket vẫn được tạo; job nhắc việc sẽ gửi lại tin giao việc |
| Trùng mã ticket | Một tiến trình duy nhất, mọi thao tác ghi đều chạy dưới một lock; mã ticket = số lớn nhất trong ngày + 1 |

## Giới hạn

- Dữ liệu là giả lập. Các con số trên được đo trên bộ mẫu tự tạo và cần đo lại trên dữ liệu thật.
- Chưa kết nối với PMS (phần mềm quản lý khách sạn) hay các trang đặt phòng.
- Google Sheets phù hợp với 20 phòng nhưng không phù hợp quy mô lớn.
- "Gửi cho khách" trong demo chỉ ghi `reply_status = sent`, chưa gửi thật.
- Gói Gemini miễn phí có thể dùng dữ liệu để cải thiện sản phẩm. Khi chạy với dữ liệu khách thật cần chuyển sang gói trả phí.
- Bot Zalo cá nhân phù hợp cho demo. Khi triển khai thật, khách sạn nên dùng **Zalo Official Account**: OA phải được Zalo xét duyệt, OpenAPI chỉ mở từ gói trả phí, và tin tư vấn gửi sau 48 giờ kể từ tương tác cuối sẽ bị tính phí.

## Hướng phát triển

- Thêm kênh đầu vào: Zalo OA của khách, email, đánh giá trên Booking/Google.
- Chuyển sang webhook Zalo thay cho polling, và dùng Postgres thay cho Sheets khi quy mô tăng.
- Dashboard phân tích theo phòng/thiết bị để lên lịch bảo trì phòng ngừa.
- Áp dụng cùng mô hình cho các quy trình khác: lịch ca, báo cáo tài chính.
