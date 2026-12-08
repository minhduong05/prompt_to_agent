# selection.py · Kết quả chọn tài nguyên

[Code nguồn](../../app/schemas/selection.py)

LLM nhận danh sách ứng viên trong `CatalogSnapshot` và đề xuất `ResourceSelection`. Code kiểm tra đề xuất rồi tạo `SelectionResult` từ chính các mục trong catalog.

## CatalogSnapshot

Ví dụ dưới chỉ trích hai mục catalog dùng trong demo. Selector thực tế nhận toàn bộ danh sách.

```json
{
  "tools": [
    {
      "source": "tool_market",
      "name": "read_crm_revenue",
      "description": "TOOL MẪU: đọc doanh thu CRM theo khoảng thời gian; chỉ đọc, không sửa dữ liệu.",
      "version": null,
      "binding_ref": null,
      "capabilities": [
        "crm.revenue.read"
      ],
      "input_schema": {
        "type": "object",
        "properties": {
          "period": {
            "type": "string"
          }
        },
        "required": [
          "period"
        ]
      },
      "output_schema": {
        "type": "array",
        "items": {
          "type": "object"
        }
      },
      "dependencies": [],
      "required_permissions": [],
      "availability": "available"
    },
    {
      "source": "tool_market",
      "name": "export_excel",
      "description": "TOOL MẪU: xuất dữ liệu dạng bảng thành file Excel.",
      "version": null,
      "binding_ref": null,
      "capabilities": [
        "report.export.xlsx"
      ],
      "input_schema": {
        "type": "object",
        "properties": {
          "rows": {
            "type": "array"
          }
        },
        "required": [
          "rows"
        ]
      },
      "output_schema": {
        "type": "object",
        "properties": {
          "file_ref": {
            "type": "string"
          }
        },
        "required": [
          "file_ref"
        ]
      },
      "dependencies": [],
      "required_permissions": [],
      "availability": "available"
    }
  ],
  "skills": []
}
```

`tools` là danh sách `ToolResource`, `skills` là danh sách `SkillResource`. Cả hai mặc định `[]`. Tên phải có nội dung và duy nhất trong từng danh sách. Xem [cấu trúc của một tài nguyên](resources.md).

## ResourceSelection và TaskCoverage

```json
{
  "selected_tools": [
    "read_crm_revenue",
    "export_excel"
  ],
  "selected_skills": [],
  "task_coverage": [
    {
      "task_id": "read",
      "status": "covered",
      "tool_names": [
        "read_crm_revenue"
      ],
      "skill_names": [],
      "reason": "Tool mẫu công bố crm.revenue.read."
    },
    {
      "task_id": "export",
      "status": "covered",
      "tool_names": [
        "export_excel"
      ],
      "skill_names": [],
      "reason": "Tool mẫu công bố report.export.xlsx."
    }
  ],
  "uncovered_task_ids": []
}
```

| Trường | Ý nghĩa |
|---|---|
| `selected_tools`, `selected_skills` | Tên các tài nguyên được chọn. LLM đề xuất tên thay vì tự tạo metadata. |
| `task_coverage` | Một dòng `TaskCoverage` cho mỗi nhiệm vụ. |
| `uncovered_task_ids` | Chỉ gồm mã nhiệm vụ có trạng thái `uncovered`. |
| `task_id` | Nối dòng đánh giá với `TaskRequirement.id`. |
| `status` | `covered` là đã có căn cứ từ catalog, `uncovered` là đã xác định có phần thiếu, `unknown` là chưa xác minh được. |
| `tool_names`, `skill_names` | Tên tài nguyên trong hai danh sách đã chọn được dùng làm căn cứ cho nhiệm vụ này. |
| `reason` | Giải thích ngắn về kết luận. |

## SelectionResult và SelectionIssue

Kết quả sau kiểm tra có `selection` chứa đánh giá cuối, `tools` và `skills` chứa object catalog của các tên được chọn, và `verification_issues` mặc định là `[]`. Nó khác payload Builder, nơi `tools` chỉ là tên.

Ví dụ một `SelectionIssue` có thể đi kèm kết quả đánh giá chưa xác minh:

```json
{
  "task_id": "read",
  "code": "COVERAGE_UNVERIFIED",
  "message": "Chưa có đủ metadata để xác minh công cụ đọc CRM."
}
```

`task_id` chỉ nhiệm vụ bị ảnh hưởng. `code` nhận `METADATA_UNKNOWN` hoặc `COVERAGE_UNVERIFIED` theo schema. `message` mô tả điểm chưa rõ. Việc còn thiếu được chuyển tiếp vào [creation_feedback](responses.md).

[Xem service xử lý schema này](../services/resource_selector.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
