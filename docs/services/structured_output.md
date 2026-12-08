# structured_output.py · Đọc JSON do LLM trả về

[Code nguồn](../../app/services/structured_output.py)

| Hàm | Công việc |
|---|---|
| `load_json_object(content)` | Nhận chuỗi tối đa 80.000 ký tự, bỏ cặp hàng rào Markdown JSON nếu có, phân tích và yêu cầu kết quả là một object. |
| `_unique_object(pairs)` | Chặn key lặp, ví dụ hai trường `goal` trong cùng object. |
| `_reject_constant(value)` | Chặn các hằng ngoài JSON chuẩn như `NaN` và `Infinity`. |
| `_validate_strings(value)` | Duyệt object và danh sách để chặn key hoặc chuỗi rỗng hay toàn khoảng trắng. |

Ví dụ `{"goal": "Xuất Excel"}` là JSON object có thể đọc được ở bước này. Sau đó parser còn dùng [ParsedRequirements](../schemas/requirements.md) để kiểm tra các trường bắt buộc như `expected_output`. Parser, selector và generator thực hiện bước kiểm tra schema của riêng mình sau khi đọc JSON.

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
