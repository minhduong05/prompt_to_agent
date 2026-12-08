# resource_retriever.py · Lấy danh sách tài nguyên ứng viên

[Code nguồn](../../app/services/resource_retriever.py)

| Hàm | Công việc |
|---|---|
| `__init__(tool_catalog, skillhub)` | Giữ hai client mà bên gọi truyền vào. `main.py` hiện gắn client đọc fixture mẫu. |
| `retrieve(include_skills=…)` | Gọi `list_tools()`, đồng thời gọi `list_skills()` khi bật skill. Trả `CatalogSnapshot` với danh sách tương ứng. |

Ở chế độ mặc định `none`, `ProfileCreationService` gọi `retrieve(include_skills=False)`. Catalog lúc này chứa các tool mẫu như `read_crm_revenue` và `export_excel`, với `skills: []`. Retriever trả toàn bộ danh sách cho selector.

Schema [resources.py](../schemas/resources.md) mô tả một mục trong catalog. Schema [selection.py](../schemas/selection.md) mô tả `CatalogSnapshot`.

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
