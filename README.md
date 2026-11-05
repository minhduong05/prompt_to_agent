# Prompt-to-Agent

Module nhận yêu cầu tạo agent, phân tích, chọn tài nguyên và provider/model,
sinh profile rồi chuyển thành JSON đúng payload Builder đã cung cấp. Chưa gọi
API tạo agent và chưa kết nối catalog thật.

## Thử đầu ra không dùng API key

Chạy từ thư mục gốc bằng PowerShell:

```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.builder_payload_demo
```

Demo dùng LLM giả lập và catalog mẫu, không đọc `.env` hay gọi mạng. Nó chạy
hai lượt: thiếu hệ thống CRM -> bổ sung CRM -> đủ điều kiện xuất payload.

Kết quả nằm trong `artifacts/builder_demo/`:

- `builder_agent.json`: JSON chỉ chứa các trường cần gửi Builder.
- `01_needs_clarification.json`: bản dự thảo, `builder_payload: null`.
- `02_clarification_request.json`: ví dụ gửi lại prompt gốc và câu trả lời.
- `03_ready_response.json`: profile nội bộ, feedback và payload đã sẵn sàng.

Payload có `name`, `description`, `instructions`, `provider`, `model`,
`model_parameters: {}`, `tools` là danh sách tên và `conversation_starters`.
Biến, đầu vào/đầu ra và ràng buộc được chuyển vào instructions. Chỉ lấy trường
`builder_payload` từ response để gửi backend; không gửi cả response.

## Skill

Mặc định `PTA_BUILDER_SKILLS_MODE=none`: `profile.skills` là `null`, không gọi
Skillhub, không dùng skill để chứng minh đủ năng lực và không nhúng nội dung
skill vào instructions. Payload gửi Builder hiện tại bỏ hẳn trường skills.
Nếu thiếu tool để đáp ứng một nhiệm vụ bắt buộc thì phản hồi sẽ chặn xuất payload.

Có sẵn nhánh `PTA_BUILDER_SKILLS_MODE=native` để tích hợp tương lai: giữ skill
riêng, xuất danh sách tên skill thay vì nhúng hướng dẫn. Nhánh này mới được
kiểm thử nội bộ; trước khi bật cần nối Skillhub thật và xác nhận định dạng
trường skill với phía Builder.

## API của module và vòng bổ sung

Endpoint: `POST /v1/agent-profiles`.

Lượt đầu:

```json
{"prompt": "Tạo agent đọc doanh thu CRM và xuất Excel"}
```

Nếu phản hồi hỏi `crm_system`, lượt sau gửi lại prompt gốc:

```json
{
  "prompt": "Tạo agent đọc doanh thu CRM và xuất Excel",
  "clarifications": [
    {"field": "crm_system", "answer": "CRM nội bộ VietinBank"}
  ]
}
```

Client giữ và gửi toàn bộ câu trả lời hiện hành; server không lưu phiên.
`task_id` trong mỗi câu trả lời là tùy chọn. Giữ nguyên prompt gốc qua các lượt.
Câu trả lời chưa rõ hoặc không đủ vẫn dẫn đến feedback cần bổ sung. Khi còn
điểm chặn, `builder_payload` luôn là `null`.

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
