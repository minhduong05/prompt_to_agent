# requirements.py · Yêu cầu đã được phân tích

[Code nguồn](../../app/schemas/requirements.py)

`RequirementParser` sinh `ParsedRequirements` từ hội thoại hoặc prompt. Dữ liệu này nói **agent cần làm gì**. Bước [chọn tài nguyên](selection.md) dùng nó để tìm tool phù hợp.

## ParsedRequirements

Ví dụ parser đã hiểu công việc và còn thiếu nguồn CRM:

```json
{
  "goal": "Đọc doanh thu CRM và xuất dữ liệu ra Excel",
  "tasks": [
    {
      "id": "read",
      "description": "Đọc doanh thu CRM",
      "required": true,
      "required_capabilities": [
        "crm.revenue.read"
      ]
    },
    {
      "id": "export",
      "description": "Xuất Excel",
      "required": true,
      "required_capabilities": [
        "report.export.xlsx"
      ]
    }
  ],
  "runtime_inputs": [
    {
      "key": "report_period",
      "description": "Khoảng thời gian lấy doanh thu",
      "required": true
    }
  ],
  "expected_output": "File Excel chứa doanh thu CRM theo kỳ yêu cầu",
  "constraints": [
    "Không sửa dữ liệu CRM",
    "Đơn vị tiền VND"
  ],
  "missing_information": [
    {
      "task_id": "read",
      "field": "crm_system",
      "reason": "Chưa rõ hệ thống CRM cần đọc",
      "question": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
    }
  ]
}
```

| Trường | Dùng để làm gì |
|---|---|
| `goal` | Mục tiêu tổng quát. |
| `tasks` | Danh sách nhiệm vụ cụ thể. Mỗi mục là một `TaskRequirement`. |
| `runtime_inputs` | Dữ liệu người dùng cung cấp lúc agent chạy. Mỗi mục là một `RuntimeInput`. |
| `expected_output` | Kết quả người dùng muốn nhận. |
| `constraints` | Ràng buộc cần giữ trong cấu hình, ví dụ chỉ đọc CRM. |
| `missing_information` | Điểm cần hỏi trước khi cấu hình. Mỗi mục là một [MissingInformation](responses.md#creationfeedback-và-các-mục-còn-thiếu). |

## TaskRequirement và RuntimeInput

- `TaskRequirement.id` là mã để nối nhiệm vụ với kết quả chọn tool. `description` giải thích công việc. `required` mặc định `true`. `required_capabilities` chứa ít nhất một nhãn năng lực như `report.export.xlsx`.
- `RuntimeInput.key` định danh đầu vào, `description` giải thích phải nhập gì, `required` mặc định `true`. Kỳ báo cáo có thể được hỏi lúc agent chạy. Hệ thống CRM có thể cần biết sớm để chọn đúng kết nối khi cấu hình.

Mã task và `runtime_inputs.key` phải duy nhất. Nếu câu hỏi có `task_id`, mã đó phải tồn tại trong `tasks`. Một yêu cầu rất mơ hồ có thể có `tasks: []` nếu vẫn có câu hỏi cần làm rõ.

[Xem service xử lý schema này](../services/requirement_parser.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
