# creation_feedback.py · Tính điểm còn thiếu

[Code nguồn](../../app/services/creation_feedback.py)

`build_creation_feedback(requirements, result, catalog)` kiểm tra mỗi task có một kết quả tương ứng. Hàm tổng hợp điểm chưa rõ từ yêu cầu, năng lực thiếu từ catalog và các mục chưa xác minh. Output là [CreationFeedback](../schemas/responses.md#creationfeedback-và-các-mục-còn-thiếu).

| Trường | Ví dụ |
|---|---|
| `missing_information` | Người dùng chưa nói hệ thống CRM nào. Ở luồng chat, service trả câu hỏi ngay từ parser và chưa gọi hàm này. |
| `missing_capabilities` | Catalog xác nhận thiếu năng lực xuất Excel cho task bắt buộc. |
| `verification_issues` | Có ứng viên đọc CRM nhưng metadata hoặc quyền chưa đủ để xác minh. |
| `can_build` | `true` trong demo sau khi tên CRM đã rõ và catalog mẫu đáp ứng cả hai task. |
| `user_message` | Thông báo ngắn để giao diện hiển thị. |

Python tính `can_build` từ điểm chặn. Thiếu năng lực hoặc còn xác minh ở một nhiệm vụ tùy chọn có thể được ghi trong feedback mà vẫn đủ điều kiện.

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
