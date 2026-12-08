# profile.py · Cấu hình agent nội bộ

[Code nguồn](../../app/schemas/profile.py)

`AgentProfile` là bản thiết kế được sinh sau khi module đã hiểu yêu cầu và chọn tài nguyên. Nó giữ đủ thông tin để kiểm tra, hiển thị hoặc chuyển thành [payload Builder](builder.md).

## AgentProfile

Ví dụ dùng `instructions` rút gọn để dễ đọc.

```json
{
  "name": "Trợ lý xuất doanh thu CRM",
  "description": "Đọc doanh thu CRM theo kỳ và xuất dữ liệu thành file Excel.",
  "category": "Reporting & Presentation",
  "instructions": "Hỏi kỳ báo cáo, đọc CRM và xuất file. Hiển thị tiền theo {currency}.",
  "provider": "MyOpenAI",
  "model": "gpt-4.1-mini",
  "model_parameters": {},
  "model_selection_reason": "Lựa chọn cố định trong demo giả lập; chưa đánh giá model thực tế.",
  "tools": [
    {
      "source": "tool_market",
      "name": "read_crm_revenue",
      "description": "TOOL MẪU: đọc doanh thu CRM theo khoảng thời gian; chỉ đọc, không sửa dữ liệu.",
      "version": null,
      "binding_ref": null
    },
    {
      "source": "tool_market",
      "name": "export_excel",
      "description": "TOOL MẪU: xuất dữ liệu dạng bảng thành file Excel.",
      "version": null,
      "binding_ref": null
    }
  ],
  "skills": null,
  "conversation_starters": [
    "Tôi muốn xuất doanh thu CRM ra Excel."
  ],
  "agent_input": {
    "key": "report_request",
    "description": "Khoảng thời gian cần lấy doanh thu."
  },
  "agent_output": {
    "key": "excel_file",
    "description": "File Excel và đường dẫn tải file nếu xuất thành công."
  },
  "variables": {
    "currency": {
      "description": "Đơn vị tiền báo cáo",
      "value": "VND"
    }
  }
}
```

| Trường | Ý nghĩa |
|---|---|
| `name`, `description` | Tên hiển thị và mô tả ngắn. |
| `category` | Danh mục gợi ý theo 16 danh mục của MyGenie Agent Builder (mặc định `"General"`); metadata nội bộ, không xuất vào payload 8 trường. |
| `instructions` | Chỉ dẫn cho agent khi chạy. Placeholder như `{currency}` phải có biến và giá trị tương ứng để xuất sang Builder. |
| `provider`, `model` | Cặp model của agent được thiết kế. Module kiểm tra cặp theo catalog. |
| `model_parameters` | Tham số model, hiện yêu cầu `{}` để dùng mặc định. |
| `model_selection_reason` | Lý do lựa chọn được giữ trong profile nội bộ. |
| `tools`, `skills` | Tham chiếu tài nguyên. `tools` mặc định `[]`. `skills` mặc định `null` và được giữ `null` khi chế độ skill tắt. |
| `conversation_starters` | Câu người dùng có thể chọn để bắt đầu chat, tối đa 4 câu. Profile có thể để rỗng. |
| `agent_input`, `agent_output` | Mỗi trường là một `KeyDescription` với mã `key` và mô tả `description`. |
| `variables` | Bảng biến theo tên. Mỗi giá trị là một `AgentVariable` gồm `description` và `value`. |

## ToolReference, SkillReference và AgentVariable

- `ToolReference` giữ `source` mặc định `tool_market`, `name` bắt buộc, cùng `description`, `version` và `binding_ref` có thể để `null`.
- `SkillReference` dùng `source` mặc định `skillhub` và có `content_ref` thay cho `binding_ref`. Các trường mô tả, phiên bản và tham chiếu nội dung có thể để `null`.
- `AgentVariable.value` có thể là chuỗi, số, boolean hoặc `null`. Một biến chưa có giá trị có thể được diễn đạt thành câu hỏi lúc chạy. Nếu dùng biến đó làm placeholder trong instructions, exporter yêu cầu giá trị cụ thể.

[Xem service xử lý schema này](../services/profile_generator.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
