# Hợp đồng HTTP

Xem schema đầy đủ ở `/openapi.json` của tiến trình đang chạy. Ví dụ dưới đây dùng API cục bộ với LLM đã cấu hình. Chỉ gửi dữ liệu mẫu khi thử.

## Gửi một lượt

```sh
curl -i http://127.0.0.1:8000/v1/agent-profiles \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-turn-001' \
  -d '{"conversation_id":"demo-001","message":"Tạo trợ lý tóm tắt văn bản dán trong chat bằng tiếng Việt."}'
```

Body chỉ có hai chuỗi. `conversation_id` dài 1–200 ký tự, `message` dài 1–12.000 ký tự. Cả hai phải có ký tự hiển thị sau khi bỏ khoảng trắng ở hai đầu. Ứng dụng gọi quản lý quyền sở hữu hội thoại và gửi tin mới nhất.

`Idempotency-Key` là header tùy chọn, dài 1–128 ký tự, gồm chữ Latin không dấu, số hoặc `._:-`. Dùng khóa mới cho mỗi lượt. Nếu mất phản hồi, gửi lại cùng hội thoại, cùng khóa và nội dung để lấy kết quả đã lưu. Lần phát lại giữ nguyên `request_id` và `revision`. Một yêu cầu HTTP mới có `X-Trace-ID` riêng. `X-LLM-Attempts` đếm số lần gọi LLM của yêu cầu đó.

## Xử lý HTTP 200

| `status` | Ứng dụng gọi cần làm gì |
|---|---|
| `ready` | Kiểm tra `creation_feedback.can_build=true` rồi lấy `builder_payload`. Hiển thị cảnh báo nếu thiếu tác vụ tùy chọn. |
| `needs_clarification` | Hiển thị `assistant_message.content`. Gửi câu trả lời với cùng `conversation_id` và khóa mới. Kiểm tra `missing_information` hoặc `verification_issues` trong feedback. |
| `unsupported` | Xem `creation_feedback.missing_capabilities`. Cho phép người dùng sửa mục tiêu hoặc bỏ thao tác thiếu hỗ trợ. |

Ở hai trạng thái bị chặn, `builder_payload` bằng `null` và `can_build` bằng `false`. `profile` có thể là bản dự thảo hoặc `null`. Không gửi cả response hoặc bản dự thảo sang Builder.

[Payload mặc định](../app/schemas/builder.py) gồm `name`, `description`, `instructions`, `provider`, `model`, `model_parameters`, `tools` và `conversation_starters`. Chế độ `native` thêm `skills`. Chỉ bật khi phía nhận đã hỗ trợ. Tool được biểu diễn bằng tên. Hệ thống thực thi cần kiểm tra lại quyền cho từng thao tác.

## Lỗi HTTP

| Mã | Cách xử lý |
|---|---|
| 409 | Hội thoại bận, phiên bản xung đột hoặc khóa đã dùng cho tin khác. Khi bận, chờ rồi thử lại cùng khóa. Với tin khác, cấp khóa mới. |
| 422 | Kiểm tra body, ký tự hiển thị và định dạng header. |
| 502 | Kiểm tra endpoint LLM, thời gian chờ và kết quả sinh theo trace. |
| 503 | Kiểm tra biến môi trường, catalog và quyền ghi SQLite qua `GET /ready`. |

Lỗi kỹ thuật không xác nhận một nghiệp vụ thiếu hỗ trợ. Xem [schema phản hồi](../app/schemas/responses.py) và [test API](../tests/test_api.py).
