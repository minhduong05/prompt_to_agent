# builder_model_catalog.py · Danh sách provider và model

[Code nguồn](../../app/services/builder_model_catalog.py) · [File catalog](../../app/catalogs/builder_models.json)

| Hàm | Công việc |
|---|---|
| `load()` | Đọc file JSON, kiểm tra cấu trúc và trả `BuilderModelCatalog`. Lỗi dữ liệu hoặc file trở thành `LLMConfigurationError`. |
| `validate_catalog()` | Đảm bảo danh sách có ứng viên hợp lệ, tên model không trùng trong cùng provider và mục loại trừ có trong catalog. |
| `resolve_default(settings)` | Trả cặp mặc định `MyOpenAI` / `gpt-4.1-mini` (hoặc cặp ghi đè qua `PTA_BUILDER_DEFAULT_PROVIDER` / `PTA_BUILDER_DEFAULT_MODEL`). |
| `selection_context(mode, settings)` | Trả ứng viên theo `PTA_BUILDER_MODEL_MODE` (`default`: chỉ cặp mặc định; `catalog`: các model chat hợp lệ của `VietinBank AI`). |
| `validate_choice(provider, model, mode, settings)` | Kiểm tra cặp model theo chế độ hiện hành và chặn model thuộc danh sách loại trừ (embedding). |

Ở chế độ mặc định (`PTA_BUILDER_MODEL_MODE=default`), demo dùng cặp `MyOpenAI` và `gpt-4.1-mini` để khớp trực tiếp API `POST http://localhost:3080/api/agents`. Khi chuyển sang `PTA_BUILDER_MODEL_MODE=catalog`, LLM chọn từ 1 provider `VietinBank AI` (`azure/gpt-4.1-mini`, `azure/gpt-5.4`). Model thực hiện các bước phân tích, chọn tool và sinh profile lấy cấu hình từ `PTA_LLM_*`.

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
