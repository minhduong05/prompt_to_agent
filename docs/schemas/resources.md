# resources.py · Thông tin về tool và skill

[Code nguồn](../../app/schemas/resources.py)

File này mô tả **metadata để module chọn tài nguyên**. Ví dụ module thấy `export_excel` công bố năng lực `report.export.xlsx` nên có căn cứ chọn tool đó. Khi chuyển sang [payload Builder](builder.md), danh sách tool chỉ còn tên.

## ToolResource

```json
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
```

| Trường | Ý nghĩa |
|---|---|
| `source`, `name` | Cặp định danh. Nguồn của tool là `tool_market`. |
| `description`, `version`, `binding_ref` | Mô tả, phiên bản và tham chiếu gắn tool nếu catalog có cung cấp. |
| `capabilities` | Các năng lực được catalog công bố. |
| `input_schema`, `output_schema` | Mô tả cấu trúc tham số và kết quả. Có thể là object JSON Schema, boolean hoặc `null`. |
| `dependencies` | Các tài nguyên liên quan mà bộ chọn hiện xem xét, mỗi mục là `ResourceDependency`. |
| `required_permissions` | Danh sách quyền catalog khai báo. Metadata này không cấp quyền. |
| `availability` | `available`, `unavailable` hoặc `unknown`. Mặc định `unknown`. |

## SkillResource và ResourceDependency

Ví dụ minh họa cấu trúc khi có một skill dùng thêm tool đọc doanh thu:

```json
{
  "source": "skillhub",
  "name": "monthly_revenue_analysis",
  "description": "Quy trình phân tích doanh thu theo tháng",
  "version": null,
  "content_ref": null,
  "capabilities": ["revenue.monthly.aggregate"],
  "dependencies": [
    {"source": "tool_market", "name": "read_crm_revenue", "version": null, "required": true}
  ],
  "required_permissions": [],
  "availability": "available"
}
```

`SkillResource` chia sẻ các trường năng lực, phụ thuộc, quyền và trạng thái với tool. Tham chiếu của skill là `content_ref`. `ResourceDependency.source` và `name` chỉ đích phụ thuộc, `version` có thể bỏ, `required` mặc định `true`.

**Danh sách rỗng và chưa biết có ý nghĩa khác nhau.** `dependencies: []` nghĩa là catalog báo không có tài nguyên nào cần chọn kèm. `dependencies: null` hoặc bỏ trường nghĩa là catalog chưa cung cấp thông tin này. Selector hiện có thể chuyển mức đáp ứng sang `unknown` khi thiếu metadata này. Cùng quy ước đó áp dụng cho `capabilities` và `required_permissions`.

Hiện module dùng catalog mẫu và tắt skill mặc định. Nếu Builder xác nhận tự lo các phụ thuộc khi nhận tên tool, hợp đồng catalog có thể đơn giản hơn. Code chọn tài nguyên hiện vẫn kiểm tra metadata như mô tả ở trên.

[Xem service xử lý schema này](../services/resource_retriever.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
