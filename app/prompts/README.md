# System prompt và nguồn tham khảo

Nguồn: `2502.05957v3.pdf`, mục 3.4.1; phụ lục 6.6.1, Algorithm 1
(trang 20-21), Listing 9 (bắt đầu trang 21, ví dụ tiếp ở trang 22-24).

Đây là bản điều chỉnh cho module này, không sao chép nguyên prompt paper.

| Paper | Service hiện tại |
|---|---|
| Profiling dựa trên yêu cầu và tài nguyên có sẵn | Phân tích trước; sinh profile sau khi xác minh catalog |
| XML, một hoặc nhiều agent | JSON, một AgentProfile duy nhất |
| Existing/new tools | Chỉ tools[] từ Tool Market và skills[] từ Skillhub |
| Global variables và system input/output | variables và agent_input/agent_output của một agent |
| Parse rồi gửi lỗi để sinh lại | Pydantic validation + số vòng sửa được cấu hình |
| Tạo tool, tạo và chạy agent | Ghi phần thiếu trong feedback; chuyển JSON cho Builder |

Tool/skill và phụ thuộc được tham chiếu bằng `source + name`; tên cần duy nhất
trong từng nguồn catalog. Không có trường ID tài nguyên. Description, version,
binding_ref/content_ref là metadata tùy chọn khi nguồn cung cấp. ID nhiệm vụ
trong ParsedRequirements vẫn giữ để theo dõi các bước nghiệp vụ.

## Prompt đang được dùng

`RequirementParser` đọc `system.md` và `requirements.md`, chèn JSON Schema
của ParsedRequirements rồi gửi dưới role `system`. Prompt người dùng được
gửi riêng dưới role `user`. Khi sửa lỗi, system prompt và yêu cầu gốc vẫn giữ.

`requirements.md` có hai ví dụ JSON: nghiệp vụ CRM có thông tin cần làm rõ,
và tóm tắt văn bản nhận khi chạy. Ví dụ không chứng minh model phân tích đúng;
cần đánh giá với LLM được chọn sau này.

## Lựa chọn tài nguyên và sinh profile

`selection.md` đã được ResourceSelector dùng cùng system.md và JSON Schema
của ResourceSelection. LLM nhận toàn bộ catalog và yêu cầu, trả các tên được
chọn cùng task coverage. Code kiểm tra lại lựa chọn; unknown được giữ riêng.
Chính sách lựa chọn là chọn đủ tài nguyên cần thiết, tránh chọn thừa.
Mặc định không có trần số lượng; vẫn kiểm tra phụ thuộc và mức đáp ứng.

`ProfileGenerator` dùng `system.md`, `profile_generation.md` và JSON Schema
của AgentProfile. Ngữ cảnh gồm prompt gốc, ParsedRequirements, tài nguyên đã
chọn, metadata, task coverage và creation_feedback do server tạo. Có timeout,
giới hạn ngữ cảnh và số lượt sửa. Server kiểm tra tập tham chiếu tài nguyên,
placeholder và gắn lại metadata từ snapshot; thêm cảnh báo cho bản dự thảo.
Các kiểm tra này không chứng minh toàn bộ nội dung instructions đúng nghiệp vụ.

`ProfileCreationService` nối parser -> catalog -> selector -> feedback -> generator.
Feedback được tạo bằng code, không để model quyết định can_build. Phần thiếu
năng lực tùy chọn không chặn cấu hình; thông tin cấu hình thiếu hoặc xác minh
chưa hoàn tất cho nhiệm vụ bắt buộc sẽ chặn. Runtime input chưa có giá trị
không bị coi là thiếu cấu hình. `verification_issues` phân biệt phần chưa xác
minh với năng lực đã xác nhận thiếu. Status ưu tiên needs_clarification khi
thiếu thông tin, rồi unsupported khi thiếu năng lực bắt buộc, rồi
needs_clarification khi còn xác minh bắt buộc; còn lại ready.

API `POST /v1/agent-profiles` nhận `{"prompt": "..."}` và chạy pipeline thật
với LLM trong .env; đã bỏ demo_case. Catalog vẫn là fixture mẫu (30 tool,
20 skill), không kết nối hoặc thực thi MCP. `ready`/`can_build` chỉ xác nhận
đủ điều kiện cấu hình theo catalog, chưa kiểm tra chạy tool hoặc quyền truy
cập hệ thống thực tế. binding_ref/content_ref chưa có vẫn được giữ null.
Lỗi kỹ thuật LLM trả HTTP 502; thiếu cấu hình hoặc lỗi catalog trả 503,
không đổi thành unsupported. Profile bị chặn vẫn được sinh dưới dạng dự thảo.

Chạy thử toàn bộ pipeline trong PowerShell:

```powershell
.\venv\Scripts\python.exe -X utf8 test_llm.py --profile
.\venv\Scripts\python.exe -m uvicorn main:app --reload
```

Mở `/docs` để thử API. `--select` vẫn chạy đến bước chọn tài nguyên;
`--profile --prompt "..."` cho phép thử yêu cầu khác. Cả hai gọi LLM đã cấu hình;
unit test dùng fake client và không gọi mạng.

Cấu hình thêm (tùy chọn): `PTA_PROFILE_TIMEOUT_SECONDS=120`,
`PTA_PROFILE_MAX_REPAIRS=2`, `PTA_PROFILE_MAX_INPUT_CHARS=120000`.
