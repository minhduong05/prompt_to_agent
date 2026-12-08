# resource_selector.py · Chọn tool và kiểm tra đề xuất

[Code nguồn](../../app/services/resource_selector.py)

| Hàm | Công việc |
|---|---|
| `__init__()` | Ghép prompt chung với `selection.md` và chèn schema `ResourceSelection`. |
| `select(requirements, catalog)` | Gửi yêu cầu, catalog và giới hạn số tài nguyên cho LLM. Đọc JSON và thử sửa theo lỗi nếu đề xuất không hợp lệ. |
| `_check_selection(selection, requirements, catalog)` | Đối chiếu tên, phạm vi nhiệm vụ, năng lực, trạng thái, quyền và phụ thuộc với catalog. Trả `SelectionResult` đã gắn object tài nguyên từ snapshot. |

Ví dụ LLM chọn `read_crm_revenue` cho task `read` và `export_excel` cho task `export`. Code kiểm tra tên và nhãn năng lực có thực sự tồn tại. Nếu LLM tự đặt tên `export_report_magic`, code báo lỗi để sửa. Nếu đã chọn được ứng viên nhưng metadata hoặc quyền chưa đủ để kết luận, task có thể chuyển thành `unknown` và thêm `verification_issues`.

Hàm con `closure()` trong `_check_selection()` lần theo các phụ thuộc bắt buộc. Nó phát hiện vòng lặp và gom các tài nguyên có thể dùng làm bằng chứng cho một task.

`CatalogTooLargeError` áp dụng khi ngữ cảnh selector vượt giới hạn cấu hình. `ResourceSelectionError` báo lỗi bước chọn hoặc hết lượt sửa. Cả hai khác với `uncovered`, vốn là dữ liệu đánh giá một nhiệm vụ.

Xem [TaskCoverage và SelectionResult](../schemas/selection.md).

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
