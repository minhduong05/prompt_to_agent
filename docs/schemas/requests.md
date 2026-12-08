# requests.py · Dữ liệu giao diện gửi vào

[Code nguồn](../../app/schemas/requests.py)

`POST /v1/agent-profiles` nhận một body theo `ConversationTurnRequest`. Người dùng chỉ nhập nội dung tự nhiên. Nền tảng chatbot thêm mã hội thoại khi gọi API.

## ConversationTurnRequest

```json
{
  "conversation_id": "demo",
  "message": "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND."
}
```

Ở lượt hai, platform gửi lại cùng ID với tin nhắn mới.

```json
{
  "conversation_id": "demo",
  "message": "CRM nội bộ VietinBank"
}
```

- `conversation_id` là mã do nền tảng chatbot gửi, tối đa 200 ký tự. Dùng lại ID để sửa tiếp bản cấu hình đang có. Một ID chưa có trong kho sẽ bắt đầu ngữ cảnh mới.
- `message` là tin nhắn mới nhất, tối đa 12.000 ký tự. Module tự lấy toàn bộ lịch sử đã lưu theo ID, cùng bản yêu cầu hiện hành, để gửi cho LLM phân tích.

Nếu LLM còn thiếu thông tin cấu hình, API trả câu hỏi ngay và `profile` là `null`. Khi đã hiểu đủ yêu cầu, module chọn tài nguyên và sinh profile. Xem [phản hồi từng lượt](responses.md#conversationprofileresponse).

[Xem service xử lý schema này](../services/profile_creation.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
