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

### Chọn provider/model của agent

`app/catalogs/builder_models.json` lưu nguyên 48 cặp thuộc 5 provider do người
dùng cung cấp. Cùng một tên model trong nhiều provider vẫn là các lựa chọn riêng;
không chuẩn hóa hoặc gộp alias có/không có tiền tố azure/.
Trong cùng lần sinh profile, LLM nhận danh sách ứng viên và chọn provider/model
cùng lý do ngắn gọn (`model_selection_reason`, chỉ là metadata nội bộ). Server
kiểm tra cặp đó nằm trong catalog; lựa chọn sai phải sửa theo giới hạn hiện có.
`model_parameters` luôn `{}`, không cho LLM tự đặt tham số.

Danh sách loại trừ trong file catalog tạm ngăn model có tên thuộc nhóm embedding
và tạo ảnh làm model điều khiển agent; không xóa chúng khỏi danh sách gốc. Đây là
chính sách dựa trên tên, chưa xác minh deployment của Builder. Catalog chưa có
benchmark, giá, tốc độ, quyền truy cập hay metadata gọi tool. LLM chỉ đề xuất
phù hợp theo thông tin hiện có, không thể chứng minh cặp nào tốt nhất. Không coi
nhãn CRM/HR là bằng chứng fine-tune, quyền hoặc kết nối tới hệ thống nghiệp vụ.

Không có lượt gọi riêng để chọn hoặc thử model ứng viên. Việc chọn model đích
không thay đổi `PTA_LLM_*` đang dùng để phân tích và sinh JSON. Unit test chỉ
dùng fake client; không chạy `test_llm.py --profile` nếu chưa chủ động muốn gọi
LLM thật. Tích hợp gửi payload sang backend Builder chưa được triển khai;
`model_selection_reason` và các trường nội bộ không phải hợp đồng API Builder.

`ProfileCreationService` nối parser -> catalog -> selector -> feedback -> generator
-> chuyển đổi payload Builder. Khi can_build=false, builder_payload=null. Khi
ready, builder_payload chứa đúng 8 trường đã được phía Builder xác nhận:
name, description, instructions, provider, model, model_parameters, tools,
conversation_starters. tools là danh sách tên, model_parameters luôn {}.
model_selection_reason và creation_feedback chỉ nằm ở phản hồi nội bộ.
Đầu vào/đầu ra, runtime input, ràng buộc và biến nghiệp vụ được chuyển thành
hướng dẫn; placeholder có giá trị được thay bằng giá trị thật, biến null được
mô tả để hỏi lúc chạy, không đoán giá trị. Chưa có lệnh gọi API Builder.

Mặc định `PTA_BUILDER_SKILLS_MODE=none`: không gọi Skillhub, không đưa skill
vào catalog lựa chọn, profile.skills=null, không nhúng nội dung skill vào
instructions. Payload Builder hiện tại không có trường skills vì họ chưa hỗ
trợ. Task chỉ có skill đáp ứng sẽ không còn được đánh dấu covered trong mode
này. Để thử tích hợp tương lai, mode=native cho phép chọn/gắn skill riêng và
xuất skills dưới dạng danh sách tên; không nhúng nội dung skill. Nhánh native
là adapter dự kiến, cần đối chiếu hợp đồng thật của Builder trước khi bật.
Khi nguồn thật có sẵn, thay MockSkillhub/MockToolCatalog bằng client tương ứng.

Feedback được tạo bằng code, không để model quyết định can_build. Phần thiếu
năng lực tùy chọn không chặn cấu hình; thông tin cấu hình thiếu hoặc xác minh
chưa hoàn tất cho nhiệm vụ bắt buộc sẽ chặn. Runtime input chưa có giá trị
không bị coi là thiếu cấu hình. `verification_issues` phân biệt phần chưa xác
minh với năng lực đã xác nhận thiếu. Status ưu tiên needs_clarification khi
thiếu thông tin, rồi unsupported khi thiếu năng lực bắt buộc, rồi
needs_clarification khi còn xác minh bắt buộc; còn lại ready.

API `POST /v1/agent-profiles` nhận `{"prompt": "...", "clarifications": []}` và chạy pipeline thật
với LLM trong .env; đã bỏ demo_case. Catalog vẫn là fixture mẫu (30 tool,
20 skill có sẵn nhưng tắt mặc định), không kết nối hoặc thực thi MCP. `ready`/`can_build` chỉ xác nhận
đủ điều kiện cấu hình theo catalog, chưa kiểm tra chạy tool hoặc quyền truy
cập hệ thống thực tế. binding_ref/content_ref chưa có vẫn được giữ null.
Lỗi kỹ thuật LLM trả HTTP 502; thiếu cấu hình hoặc lỗi catalog trả 503,
không đổi thành unsupported. Profile bị chặn vẫn được sinh dưới dạng dự thảo.

Khi phản hồi cần bổ sung, gửi lại prompt gốc cùng toàn bộ các câu trả lời còn
hiệu lực trong clarifications: mỗi phần tử có field, answer và task_id tùy chọn.
Không có session hoặc lưu lịch sử phía server; UI/client giữ các câu trả lời.
Khi sửa cùng field/task, thay giá trị cũ thay vì thêm bản trùng. Parser đánh giá
lại yêu cầu với các câu trả lời, không tự xóa điểm chặn chỉ vì field đã xuất hiện.
Thông tin đã giải quyết không hỏi lại; thông tin chưa đủ vẫn giữ trong feedback.
Các tình huống này được test với LLM giả lập, chưa đánh giá chất lượng LLM thật.

Test an toàn không dùng API key, sinh file JSON có thể xem ngay:

```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.builder_payload_demo
```

File `artifacts/builder_demo/builder_agent.json` chỉ chứa payload Builder.
Các file đánh số bên cạnh minh họa vòng hỏi bổ sung và phản hồi đầy đủ.
Đây là demo LLM cố định, không phải kết quả đánh giá model thật.

Chạy với LLM thật (chỉ tự chạy khi muốn sử dụng API đã cấu hình):

```powershell
.\venv\Scripts\python.exe -X utf8 test_llm.py --profile
.\venv\Scripts\python.exe -m uvicorn main:app --reload
```

Mở `/docs` để thử API. `--select` vẫn chạy đến bước chọn tài nguyên;
`--profile --prompt "..."` cho phép thử yêu cầu khác. Cả hai gọi LLM đã cấu hình;
unit test dùng fake client và không gọi mạng.

Cấu hình thêm (tùy chọn): `PTA_PROFILE_TIMEOUT_SECONDS=120`,
`PTA_PROFILE_MAX_REPAIRS=2`, `PTA_PROFILE_MAX_INPUT_CHARS=120000`.
