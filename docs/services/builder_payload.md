# builder_payload.py · Tạo JSON để Builder nhận

[Code nguồn](../../app/services/builder_payload.py)

`build_builder_payload(profile, requirements, feedback, settings)` trả `None` khi `can_build=false`. Khi được phép xuất, hàm kiểm tra lại profile và cặp provider/model, tạo instructions và trả [BuilderAgentPayload](../schemas/builder.md). Chế độ `native` dùng `NativeSkillsBuilderPayload` và thêm danh sách tên skill. Dữ liệu không đúng hợp đồng gây `BuilderPayloadError`.

Ví dụ chuyển đổi trong luồng CRM:

| Trong profile và yêu cầu | Trong payload |
|---|---|
| `{"name": "export_excel", "source": "tool_market", ...}` | Phần tử chuỗi `"export_excel"` trong `tools`. |
| `Đơn vị tiền là {currency}` | `Đơn vị tiền là VND` trong `instructions`. |
| `agent_input`, `agent_output`, `runtime_inputs` và `constraints` | Các mục hướng dẫn về kỳ báo cáo, file cần trả và ràng buộc. |
| `model_selection_reason` và `creation_feedback` | Giữ trong profile hoặc response để giao diện đọc, nằm ngoài body Builder. |

Hàm này chạy Python để chuyển dữ liệu, từ đó module trả JSON sẵn sàng cho bước tích hợp.

Hàm con `substitute()` tìm giá trị biến theo tên trong placeholder. Ví dụ nó đổi `{currency}` thành `VND` và báo lỗi nếu biến chưa có giá trị.

[Theo ví dụ CRM → Excel](luong-crm-excel.md) · [Danh mục service](README.md)
