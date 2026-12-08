# profile_creation.py · Điều phối một lượt chat

[Code nguồn](../../app/services/profile_creation.py)

| Hàm | Công việc |
|---|---|
| `__init__()` | Nhận retriever, client LLM và cấu hình. Tạo parser, selector, generator và kho hội thoại. |
| `create_from_turn(request)` | Đọc SQLite theo ID, gọi parser, chọn nhánh hỏi thêm hoặc dựng profile, lưu lượt và trả `ConversationProfileResponse`. |
| `_build(requirements, message)` | Lấy catalog, chọn tài nguyên, tính feedback, sinh profile rồi chuyển sang payload Builder. Trả `CreateProfileResponse` để ghép vào response của lượt chat. |

Lượt đầu của ví dụ CRM đi qua `create_from_turn()` rồi dừng ở câu hỏi “Bạn muốn lấy dữ liệu từ hệ thống CRM nào?”. Khi người dùng trả lời bằng cùng ID, parser làm rõ nguồn CRM và service gọi `_build()`. Khi đủ thông tin về yêu cầu nhưng catalog có điểm chặn, `_build()` có thể trả profile dự thảo cùng `builder_payload: null`.

Dữ liệu vào và ra nằm ở [requests.py](../schemas/requests.md) và [responses.py](../schemas/responses.md).

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
