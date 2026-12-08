# builder.py · Body JSON dành cho Builder

[Code nguồn](../../app/schemas/builder.py)

Khi đủ điều kiện, module trả object `BuilderAgentPayload` bên trong `builder_payload`. Tích hợp với Builder lấy chính object này làm body.

## BuilderAgentPayload

Ví dụ dùng `instructions` rút gọn để dễ đọc.

```json
{
  "name": "Trợ lý xuất doanh thu CRM",
  "description": "Đọc doanh thu CRM theo kỳ và xuất dữ liệu thành file Excel.",
  "instructions": "Hỏi kỳ báo cáo, đọc CRM nội bộ VietinBank, trả số tiền theo VND và xuất Excel. Chỉ đọc dữ liệu CRM.",
  "provider": "MyOpenAI",
  "model": "gpt-4.1-mini",
  "model_parameters": {},
  "tools": [
    "read_crm_revenue",
    "export_excel"
  ],
  "conversation_starters": [
    "Tôi muốn xuất doanh thu CRM ra Excel."
  ]
}
```

| Trường | Ý nghĩa |
|---|---|
| `name`, `description` | Tên và mô tả agent. |
| `instructions` | Hướng dẫn đã ghép với đầu vào, đầu ra, biến và ràng buộc liên quan. |
| `provider`, `model` | Cặp provider/model đã chọn cho agent. |
| `model_parameters` | Luôn là object rỗng `{}`. |
| `tools` | Danh sách tên tool. Có thể là `[]`, ví dụ khi agent không cần tool. |
| `conversation_starters` | Từ 1 đến 4 câu gợi ý. Module dùng một câu mặc định nếu profile chưa có câu nào. |

Schema chặn trường ngoài khai báo. Danh sách tool và gợi ý không chấp nhận chuỗi trắng hoặc mục trùng. Các trường như `profile`, `creation_feedback` và `model_selection_reason` thuộc dữ liệu nội bộ. Chúng nằm ngoài body ví dụ này.

## NativeSkillsBuilderPayload

Khi bật chế độ `native`, schema giữ các trường trên và yêu cầu thêm `skills` là danh sách tên. Ví dụ `skills: ["monthly_revenue_analysis"]`. Chế độ mặc định `none` xuất payload ở trên và bỏ hẳn trường `skills`. Nhánh `native` cần được đối chiếu với hợp đồng Builder thực tế.

[Xem service xử lý schema này](../services/builder_payload.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
