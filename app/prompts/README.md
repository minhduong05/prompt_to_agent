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

## Prompt cho giai đoạn tiếp theo

`selection.md` đã được ResourceSelector dùng cùng system.md và JSON Schema
của ResourceSelection. LLM nhận toàn bộ catalog và yêu cầu, trả các tên được
chọn cùng task coverage. Code kiểm tra lại lựa chọn; unknown được giữ riêng.
Chính sách lựa chọn là chọn đủ tài nguyên cần thiết, tránh chọn thừa.
Mặc định không có trần số lượng; vẫn kiểm tra phụ thuộc và mức đáp ứng.

`profile_generation.md` chuẩn bị hướng dẫn sinh AgentProfile theo Listing 9,
nhưng chưa có generator và chưa được gọi. Chỉ dùng sau khi có tài nguyên cùng
task coverage đã xác minh. Generator cần chèn schema, gửi ngữ cảnh, gắn lại
metadata bằng code và kiểm tra kết quả.

API trong main.py hiện vẫn trả dữ liệu mẫu. Thay đổi prompt không tự nối parser
hoặc generator vào endpoint, không chọn model và không gọi LLM thật.
