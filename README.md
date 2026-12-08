# Prompt-to-Agent

Module nhận yêu cầu tạo agent, phân tích, chọn tài nguyên và provider/model,
sinh profile rồi chuyển thành JSON đúng payload Builder đã cung cấp. Chưa gọi
API tạo agent và chưa kết nối catalog thật.

[Sơ đồ hoạt động và danh mục lớp, trường theo file](docs/so-do-hoat-dong.md).
[Giải thích từng schema kèm ví dụ JSON](docs/schemas/README.md).
[Theo luồng CRM → Excel qua từng pha](docs/services/luong-crm-excel.md) · [Tra các hàm service theo file](docs/services/README.md).

## Kiểm thử qua giao diện Chat Lab

Chạy máy chủ tại máy cục bộ bằng PowerShell.

```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.run_chat_lab
```

Mở [Chat Lab](http://127.0.0.1:8765/chat-lab), chọn yêu cầu mẫu hoặc nhập tin nhắn rồi bấm **Gửi**. Web gọi `POST /v1/agent-profiles` của repo. Trả lời trong cùng cuộc chat để dùng lại ID. Nút **Chat mới** tạo ID mới. Bảng **Theo dõi API** cho phép chọn lượt và xem request, response, Builder JSON, thời gian và số lần gửi HTTP đến LLM.

Máy chủ dùng cấu hình LLM trong `.env`. Dùng `--mock --port 8766` để chạy cùng giao diện với LLM giả lập ở cổng khác. Catalog tool/skill vẫn là dữ liệu mẫu ở cả hai chế độ.

Terminal ghi từng chặng tải lịch sử, phân tích, chọn tài nguyên, kiểm tra feedback, sinh profile, xuất payload và lưu lượt. Nhật ký cũng ghi số lần gửi LLM, trạng thái lỗi, lần thử lại và kết quả bị từ chối khi kiểm tra schema. Dùng **Trace ID** trên web để tìm dòng của lượt tương ứng. Nhật ký ghi metadata và số lượng, tránh ghi API key hoặc nội dung tin nhắn. Nhật ký live được lưu trong `artifacts/chat-lab/live.log`.

```powershell
Get-Content .\artifacts\chat-lab\live.log -Tail 30 -Wait
```

## Thử đầu ra không dùng API key

Chạy từ thư mục gốc bằng PowerShell:

```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.builder_payload_demo
```

Demo dùng LLM giả lập và catalog mẫu, không đọc `.env` hay gọi mạng. Nó chạy
hai lượt: thiếu hệ thống CRM -> bổ sung CRM -> đủ điều kiện xuất payload.

Kết quả nằm trong `artifacts/builder_demo/`:

- `builder_agent.json`: JSON chỉ chứa các trường cần gửi Builder.
- `01_needs_clarification.json`: phản hồi hỏi thêm, `profile` và `builder_payload` là `null`.
- `02_clarification_request.json`: request có cùng ID và tin nhắn trả lời của người dùng.
- `03_ready_response.json`: profile nội bộ, feedback và payload đã sẵn sàng.

Payload có `name`, `description`, `instructions`, `provider`, `model`,
`model_parameters: {}`, `tools` là danh sách tên (`[]` với agent hỏi đáp thuần LLM)
và `conversation_starters`, khớp trực tiếp body của `POST /api/agents`.
Biến, đầu vào/đầu ra và ràng buộc được chuyển vào instructions. Chỉ lấy trường
`builder_payload` từ response để gửi backend; không gửi cả response.

## Model & Catalog theo giao diện MyGenie Builder

- `PTA_BUILDER_MODEL_MODE=default` (mặc định): luôn xuất cặp mặc định
  `"provider": "MyOpenAI"`, `"model": "gpt-4.1-mini"` (có thể đổi bằng
  `PTA_BUILDER_DEFAULT_PROVIDER` và `PTA_BUILDER_DEFAULT_MODEL`).
- `PTA_BUILDER_MODEL_MODE=catalog`: LLM chọn từ `app/catalogs/builder_models.json`
  theo giao diện MyGenie (1 provider `VietinBank AI` với 2 model chat hợp lệ
  `azure/gpt-4.1-mini`, `azure/gpt-5.4`; loại trừ 2 model embedding).
- `PTA_CATALOG_PROFILE=all` (mặc định: gộp đủ 42 tools & 28 skills), `mock`
  (30 tools, 20 skills) hoặc `mygenie` (12 nhóm MCP Server Tools & 8 Public
  Skills đối chiếu từ ảnh giao diện MyGenie).

## Skill

Mặc định `PTA_BUILDER_SKILLS_MODE=none`: `profile.skills` là `null`, không gọi
Skillhub, không dùng skill để chứng minh đủ năng lực và không nhúng nội dung
skill vào instructions. Payload gửi Builder hiện tại bỏ hẳn trường skills.
Nếu thiếu tool để đáp ứng một nhiệm vụ bắt buộc thì phản hồi sẽ chặn xuất payload.

Có sẵn nhánh `PTA_BUILDER_SKILLS_MODE=native` để tích hợp tương lai: giữ skill
riêng, xuất danh sách tên skill thay vì nhúng hướng dẫn. Nhánh này mới được
kiểm thử nội bộ; trước khi bật cần nối Skillhub thật và xác nhận định dạng
trường skill với phía Builder.

## API của module và hội thoại

Endpoint: `POST /v1/agent-profiles`.

Nền tảng chatbot gửi mã cuộc hội thoại và đúng một tin nhắn mới mỗi lượt.

```json
{
  "conversation_id": "chat_123",
  "message": "Tạo agent đọc doanh thu CRM và xuất Excel."
}
```

Lượt sau dùng cùng ID với nội dung như `"Dùng CRM nội bộ VietinBank"`.
Khi người dùng bấm Chat mới, platform cấp ID mới. Platform cần truyền ID
duy nhất trong phạm vi kho dữ liệu và chỉ cho phép người dùng truy cập hội
thoại của họ.

LLM phân tích tin mới cùng toàn bộ lịch sử đã lưu của ID đó. Nếu thiếu thông tin cấu hình,
module lưu câu hỏi và trả ngay `assistant_message.content` để hiển thị.
Lượt đó có `profile: null` và `builder_payload: null`. Khi yêu cầu đủ rõ,
module mới chọn tài nguyên và sinh profile. Qua các bước kiểm tra,
`builder_payload` chứa JSON để tích hợp với Builder. Nếu còn điểm chặn từ
catalog, đọc `creation_feedback`. `revision` tăng sau mỗi lượt lưu thành công,
kể cả lượt hỏi thêm.

SQLite lưu từng tin nhắn người dùng và câu hỏi hoặc thông báo mà module
trả trong `assistant_message`, theo thứ tự. Bước phân tích gửi tất cả các
tin đã lưu cùng tin mới nhất. Bản yêu cầu đã phân tích vẫn được giữ riêng,
giới hạn ở 16.000 ký tự JSON. Giới hạn này áp dụng cho bản yêu cầu, còn
lịch sử gửi LLM tăng theo số lượt và chịu giới hạn ngữ cảnh của model.
Chat đã tồn tại trước khi bổ sung lưu lịch sử vẫn giữ được bản yêu cầu
trước đó. Tin nhắn nguyên văn bắt đầu được lưu từ phiên bản này.
Mặc định dữ liệu nằm ở `.conversation-data/conversations.sqlite3`. Có thể
đổi qua `PTA_CONVERSATION_DB_PATH`. Nếu hai lượt trên cùng ID xử lý đồng
thời từ cùng phiên bản, lượt lưu sau nhận HTTP 409. Gửi tuần tự theo mỗi ID
để giữ thứ tự người dùng nhập.

API thật và `test_llm.py --profile` sử dụng LLM trong cấu hình cá nhân, có thể
tiêu tốn request. Không cần chạy chúng để xem demo đầu ra ở trên.
`ready` chỉ có nghĩa đủ cấu hình theo catalog mẫu, chưa xác minh chạy được
tool hoặc tạo được agent trong Builder thật.

## Kiểm thử

```powershell
.\venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
```

Unit test dùng giả lập, không gọi API thật. Chi tiết prompt và cấu hình xem
[app/prompts/README.md](app/prompts/README.md).
