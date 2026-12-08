# profile_generator.py · Sinh cấu hình agent nội bộ

[Code nguồn](../../app/services/profile_generator.py)

| Hàm | Công việc |
|---|---|
| `__init__()` | Nạp catalog provider/model và prompt `profile_generation.md` với schema `AgentProfile`. |
| `generate(message, requirements, result, feedback)` | Gửi tin mới, yêu cầu hiện hành, danh sách tài nguyên, mức đáp ứng và feedback. Đọc JSON từ LLM, kiểm tra cặp provider/model rồi gọi `_verify()`. Thử sửa khi kết quả sai trong giới hạn được cấu hình. |
| `_verify(…)` | Kiểm tra tập tài nguyên khớp với kết quả chọn, kiểm tra biến trong placeholder, gắn mô tả và metadata từ snapshot. Nếu có điểm chặn, đánh dấu profile là dự thảo. |

Ví dụ output giữ tài nguyên dưới dạng object như `{"source": "tool_market", "name": "export_excel"}` và khai báo biến `currency` có giá trị `VND`. Lịch sử đầy đủ đã được xử lý ở parser. Generator dùng `ParsedRequirements` để giữ các lựa chọn cũ vẫn còn hiệu lực và hiểu ý nghĩa của tin mới.

Xem [AgentProfile](../schemas/profile.md) và [catalog provider/model](builder_model_catalog.md).

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
