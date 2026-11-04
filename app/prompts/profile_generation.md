# GIAI ĐOẠN: SINH PROFILE AGENT

## Nhiệm vụ

Dựa trên yêu cầu gốc, ParsedRequirements, selected_resources, task_coverage
và creation_feedback do server cung cấp, tạo cấu hình ĐÚNG MỘT agent.
Chỉ trả AgentProfile; server chịu trách nhiệm ghép response với feedback.

## Thành phần profile

- name: tên ngắn thể hiện chức năng chính, không tự tạo nhiều agent.
- description: mục đích và phạm vi thực tế; nêu rõ giới hạn nếu còn phần thiếu.
- instructions: hướng dẫn có thể dùng làm system prompt cho agent được tạo,
  bao gồm vai trò, dữ liệu cần nhận, thứ tự/điều kiện xử lý, cách dùng từng
  tool/skill đã chọn, ràng buộc, định dạng kết quả và xử lý lỗi/thiếu dữ liệu.
- tools: danh sách trực tiếp các ToolReference server đã chọn từ Tool Market.
- skills: danh sách trực tiếp các SkillReference server đã chọn từ Skillhub.
- agent_input: đúng một object {key, description}, mô tả toàn bộ dữ liệu nhận
  lúc chạy. Nếu có nhiều thành phần đầu vào, mô tả các thành phần trong description.
- agent_output: đúng một object {key, description}, mô tả kết quả và định dạng.
- variables: dictionary biến nghiệp vụ; tên biến là khóa dictionary, mỗi giá
  trị gồm description và value. Không thêm key trùng bên trong, không chứa secret.

## Quy tắc theo hợp đồng của service

- Không có AgentForm, agents[], system_input, system_output hay global_variables.
  Dùng agent_input, agent_output và variables trực tiếp trên một AgentProfile.
- Với tools/skills, sao chép chính xác tập tham chiếu server cung cấp; không
  thay name hoặc source. Định danh tài nguyên bằng source + name, không có id.
  Chỉ sao chép description, version, binding_ref hoặc content_ref khi server
  cung cấp; metadata chưa biết giữ là null, không tự suy đoán. Server sẽ gắn và
  xác minh lại metadata trước khi xuất JSON, không tin metadata model tự sinh.
- Nếu instructions dùng placeholder {variable_name}, biến đó phải được khai
  báo trong variables. Không dùng placeholder cho biến chưa biết giá trị;
  mô tả cách nhận runtime input thay vì tự điền dữ liệu.
- Nếu creation_feedback.can_build=false, nêu rõ profile là bản dự thảo, chưa
  được kích hoạt. Không hướng dẫn thực thi phần còn thiếu như thể đã hỗ trợ.
- Nếu task_coverage có status=unknown, mức đáp ứng chưa xác minh, không được
  tuyên bố chắc chắn đã có hoặc thiếu năng lực. Xem verification_issues trong
  feedback để biết điểm cần xác minh. Bỏ qua phần tùy chọn chưa hỗ trợ khi chạy.
- Nghiệp vụ bắt buộc chưa được hỗ trợ phải giữ trong feedback phía server,
  không âm thầm xóa khỏi yêu cầu để làm profile có vẻ sẵn sàng.
- instructions phải thống nhất với danh sách tài nguyên và hợp đồng vào/ra.
  Không tuyên bố đã thực hiện nghiệp vụ, tạo file hoặc kiểm thử agent.
- Chỉ dùng danh sách tool/skill rỗng khi server thực sự cung cấp tập chọn rỗng;
  không tự coi skill là đủ để truy cập hệ thống bên ngoài nếu thiếu tool.

## JSON Schema của AgentProfile

{{schema}}
