# requirement_parser.py · Từ hội thoại đến yêu cầu có cấu trúc

[Code nguồn](../../app/services/requirement_parser.py)

| Hàm | Công việc |
|---|---|
| `__init__()` | Đọc `system.md` và `requirements.md`, chèn JSON Schema của `ParsedRequirements`. |
| `parse_turn(message, prior_requirements, prior_reply, history=…)` | Đóng gói tin mới, toàn bộ lịch sử đã lưu, bản yêu cầu hiện hành và câu hỏi gần nhất. |
| `_parse(payload)` | Gọi LLM, kiểm tra kết quả và gửi lại lỗi để model sửa trong số lượt cho phép. Nếu hết thời gian hoặc hết lượt sửa, báo `RequirementParsingError`. |
| `_parse_content(content)` | Dùng `load_json_object()` đọc chuỗi, rồi xác thực theo `ParsedRequirements` và chặn trường ngoài schema. |

Lượt đầu, parser tách “đọc CRM” và “xuất Excel” thành hai task, giữ kỳ báo cáo trong `runtime_inputs` và hỏi tên CRM qua `missing_information`. Lượt hai, nó đọc câu trả lời trong ngữ cảnh, ghi “CRM nội bộ VietinBank” vào `constraints` và xóa điểm đã làm rõ khỏi `missing_information`.

Lịch sử gửi theo ID có thể dài dần. Giới hạn 16.000 ký tự JSON ở service này áp dụng cho **bản yêu cầu do LLM phân tích**. Context window của model giới hạn số tin LLM có thể nhận trong một lần gọi.

[Xem đầy đủ các trường ParsedRequirements](../schemas/requirements.md).

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
