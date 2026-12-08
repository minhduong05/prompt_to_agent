# Hướng dẫn đọc các schema

Các file trong `app/schemas/` định nghĩa hình dạng dữ liệu đi qua pipeline. Các ví dụ dùng cùng tình huống **tạo agent đọc doanh thu CRM theo kỳ rồi xuất Excel**, với tên tool và kết nối minh họa.

[Theo cùng ví dụ qua từng pha xử lý](../services/luong-crm-excel.md) · [Tra các hàm service theo file](../services/README.md)

| File | Mở khi bạn muốn biết |
|---|---|
| [requests.py](requests.md) | Nền tảng gửi ID hội thoại và tin nhắn mới như thế nào. |
| [requirements.py](requirements.md) | LLM chuyển câu chat thành nhiệm vụ, năng lực và câu hỏi như thế nào. |
| [resources.py](resources.md) | Một tool hoặc skill trong catalog có những thông tin gì. |
| [selection.py](selection.md) | Module chọn tài nguyên nào và mỗi nhiệm vụ được đáp ứng ra sao. |
| [profile.py](profile.md) | Một bản cấu hình agent nội bộ gồm những phần nào. |
| [builder.py](builder.md) | Phía Builder cần nhận đúng JSON nào. |
| [responses.py](responses.md) | Giao diện nhận câu hỏi, thông báo thiếu tài nguyên hay cấu hình hoàn chỉnh ở đâu. |

File [__init__.py](../../app/schemas/__init__.py) đánh dấu thư mục schema là một package Python. File này hiện trống, không có lớp hay trường dữ liệu.

Một số cách đọc khi nhìn vào code:

- `list[TaskRequirement]` là danh sách các object theo schema `TaskRequirement`.
- `str | None` cho phép nhận chuỗi hoặc `null` trong JSON. Muốn được phép bỏ hẳn trường, khai báo thường cần có giá trị mặc định, chẳng hạn `= None`.
- `Field(default_factory=list)` tự tạo danh sách `[]` khi bạn bỏ trường đó.
- `Field(min_length=1)` yêu cầu chuỗi hoặc danh sách có ít nhất một phần tử. Kiểm tra riêng có thể chặn chuỗi chỉ chứa khoảng trắng.

[Sơ đồ hoạt động và quan hệ giữa các lớp](../so-do-hoat-dong.md).
