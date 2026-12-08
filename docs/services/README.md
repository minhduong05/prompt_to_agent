# Đọc code trong app/services

Bắt đầu từ [luồng CRM → Excel qua hai lượt](luong-crm-excel.md). Trang đó lấy dữ liệu từ demo giả lập, đi từ request đầu tiên đến JSON Builder. Nếu đang đọc một file cụ thể, dùng bảng dưới để tìm hàm và kiểu dữ liệu liên quan.

| File | Khi nào cần đọc |
|---|---|
| [profile_creation.py](profile_creation.md) | Muốn theo dõi thứ tự gọi hàm và chỗ rẽ nhánh hỏi thêm. |
| [conversation_store.py](conversation_store.md) | Muốn biết lịch sử và bản yêu cầu được lưu, đọc và chuyển lượt ra sao. |
| [requirement_parser.py](requirement_parser.md) | Muốn hiểu LLM biến hội thoại thành nhiệm vụ và câu hỏi bổ sung. |
| [resource_retriever.py](resource_retriever.md) | Muốn biết catalog tool và skill đến từ đâu. |
| [resource_selector.py](resource_selector.md) | Muốn xem LLM chọn tên tài nguyên và Python kiểm tra lựa chọn. |
| [creation_feedback.py](creation_feedback.md) | Muốn biết vì sao yêu cầu được phép xuất payload hay bị chặn. |
| [profile_generator.py](profile_generator.md) | Muốn xem LLM tạo profile và code kiểm tra profile. |
| [builder_model_catalog.py](builder_model_catalog.md) | Muốn biết cặp provider/model được chọn và kiểm tra thế nào. |
| [builder_payload.py](builder_payload.md) | Muốn biết cách biến profile nội bộ thành JSON Builder. |
| [structured_output.py](structured_output.md) | Muốn biết cách kiểm tra chuỗi JSON của LLM. |

`app/services/__init__.py` đánh dấu thư mục package Python. Xem các trang [schema](../schemas/README.md) để tra từng trường và kiểu dữ liệu.
