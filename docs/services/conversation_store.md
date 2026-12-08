# conversation_store.py · Đọc và lưu hội thoại

[Code nguồn](../../app/services/conversation_store.py)

| Hàm | Công việc |
|---|---|
| `__init__(path)` | Xác định đường dẫn file SQLite. Đường dẫn tương đối tính từ thư mục gốc repo. |
| `_connect()` | Mở database, tạo hai bảng nếu chưa có, quản lý commit hoặc rollback và chuyển lỗi truy cập thành `ConversationStoreError`. |
| `load(conversation_id)` | Đọc bản yêu cầu hiện hành và toàn bộ tin đã lưu theo thứ tự. Trả `ConversationState` hoặc `None` nếu ID mới. |
| `save(conversation_id, state, user_message=…, assistant_reply=…)` | Lưu bản yêu cầu mới và lượt tương ứng trong cùng giao dịch. Kiểm tra số `revision` để tránh ghi đè khi hai lượt chạy đồng thời. |

`conversations` giữ bản yêu cầu mới nhất, số lượt và câu hỏi gần nhất. `conversation_turns` giữ các lượt nguyên văn. `ConversationState.history` trả các mục `role` và `content` để parser đọc theo thứ tự.

Trong ví dụ CRM, sau lượt một bảng lịch sử có tin “Tạo agent…” và câu hỏi về CRM. Khi lượt hai vào, `load()` trả hai mục đó để đi cùng tin “CRM nội bộ VietinBank”. Nếu API trả `assistant_message: null` ở lượt hai, SQLite chỉ thêm tin người dùng cho lượt đó.

ID mới trả về lịch sử trống. Database cũ vẫn giữ bản yêu cầu. Những lượt trước khi có bảng lịch sử chỉ còn thông tin đã lưu trong bản yêu cầu và câu hỏi gần nhất.

Xem [ConversationTurnRequest](../schemas/requests.md) và [revision trong response](../schemas/responses.md#conversationprofileresponse).

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
