# Luồng xử lý một lượt

[main.py](../main.py) xác thực request bằng Pydantic, tạo trace và gọi [ProfileCreationService](../app/services/profile_creation.py). Mỗi lượt chạy qua ba bước có thể gọi LLM. Các nhánh hỏi lại sớm hoặc phát lại từ cache có thể bỏ qua một phần hoặc toàn bộ các bước này.

1. **Đặt chỗ và đọc lịch sử.** [ConversationStore](../app/services/conversation_store.py) tra khóa gửi lại trước khi đặt chỗ có thời hạn cho hội thoại. Transaction ghi kết thúc trước khi chờ LLM. Khi lưu, server kiểm tra chủ lượt và phiên bản trước để tránh ghi đè kết quả mới hơn.
2. **Phân tích yêu cầu.** [RequirementParser](../app/services/requirement_parser.py) kết hợp tin mới, yêu cầu đã chốt và lịch sử gần nhất. Thiếu quyết định khi thiết kế thì hỏi lại. Dữ liệu chỉ cần khi chạy agent nằm trong `runtime_inputs`. [Kiểm tra ý định](../app/services/intent_checks.py) phân biệt soạn văn bản với thao tác hộp thư, tra cứu với chuyển tiền và đọc PDF với OCR.
3. **Lấy và chọn tài nguyên.** [ResourceRetriever](../app/services/resource_retriever.py) lấy một bản catalog cho cả lượt. [ResourceSelector](../app/services/resource_selector.py) kiểm tra đề xuất của LLM theo tên, trạng thái, [nhãn năng lực](../app/services/capabilities.py) và nhiệm vụ mà tài nguyên phục vụ. Thiếu metadata là chưa xác minh. Chỉ kết luận thiếu năng lực khi có đủ bằng chứng.
4. **Quyết định khả năng tạo.** [Creation feedback](../app/services/creation_feedback.py) tổng hợp tác vụ bắt buộc và tùy chọn. [ProfileGenerator](../app/services/profile_generator.py) sinh profile và đối chiếu lại tập tool, skill và model. [Builder payload](../app/services/builder_payload.py) thay biến đã chốt, ghép ràng buộc và đầu vào khi chạy. Chỉ xuất JSON cho Builder khi `can_build=true`.
5. **Lưu kết quả.** Bản yêu cầu, lịch sử và phản hồi theo khóa được ghi trong cùng transaction. Khi một bước lỗi, lượt đặt chỗ được giải phóng và phiên bản không tăng.

## Điểm thay thế khi tích hợp

- [Client catalog](../app/clients/catalog.py) định nghĩa hai giao diện độc lập. Thay `create_mock_catalogs` tại `get_profile_service` bằng client của đơn vị. Khi nguồn lỗi, trả `CatalogError` để tránh kết luận nhầm catalog rỗng. Các fixture [mẫu](../app/fixtures/) thuộc nhóm `mock` và `mygenie`. Giá trị `all` gộp cả hai.
- [LLMClient](../app/clients/llm.py) nhận danh sách tin và trả văn bản. [Prompt chung và từng giai đoạn](../app/prompts/) được ghép với JSON Schema. Tham khảo AutoAgent, arXiv 2502.05957v3, mục 6.6.1. Hợp đồng của module nằm ở [schemas](../app/schemas/).
- [Model đích của Builder](../app/catalogs/builder_models.json) độc lập với LLM phân tích. `default` dùng cặp mặc định của server, `catalog` xác minh lựa chọn theo danh sách cho phép.
- [Builder giả lập](../examples/fake_builder.py) chỉ phục vụ kiểm thử. Luồng gửi payload và phê duyệt thao tác thật thuộc ứng dụng tích hợp.

## Kiểm tra khi thay đổi

Chạy bộ test trong [README](../README.md). Khi sửa nhãn, kiểm tra cả [ma trận catalog](../tests/test_capability_matrix.py) và [các ca hồi quy ý định](../tests/test_intent_regressions.py). Khi sửa hội thoại, xem [test lưu và xử lý đồng thời](../tests/test_hard_cases.py). Dùng `python -m examples.evaluate_profiles` để xem kịch bản bổ sung. Cờ `--live` gửi dữ liệu mẫu ra endpoint cấu hình và sử dụng quota.

### Kiểm thử giao diện tùy chọn

Để chạy [test DOM](../tests/studio_dom.cjs), khởi động Studio giả lập với `--mock --native --port 8766` như trong README. Mở PowerShell ở thư mục gốc với Node.js 22 và npm. jsdom chỉ dùng trong bài kiểm tra này.

```powershell
npm install --prefix ./artifacts/dom-tests --no-audit --no-fund --ignore-scripts jsdom@26
$env:NODE_PATH = (Resolve-Path ./artifacts/dom-tests/node_modules).Path
node tests/studio_dom.cjs 8766
```
