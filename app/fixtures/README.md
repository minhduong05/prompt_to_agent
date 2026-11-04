# Catalog giả lập cho lựa chọn bằng LLM

tools.json và skills.json mô phỏng hai nguồn MCP độc lập. Các tên/mô tả đều
là dữ liệu thử; không có tool nào thực thi hoặc skill nào được nạp thật.
Tài nguyên được định danh bằng source + name; không có ID. tool_market là
nhãn nguồn logic của tool server, không yêu cầu một dịch vụ Tool Market riêng.

Catalog hiện có **30 tool và 20 skill** để thử LLM chọn giữa nhiều tài nguyên:

- CRM: doanh thu, hồ sơ khách hàng, cơ hội bán hàng và hoạt động chăm sóc.
- Ngân hàng: giao dịch, số dư, hợp đồng vay, lịch trả nợ và khoản quá hạn.
- Dữ liệu/tài liệu: SQL chỉ đọc, CSV, Excel, PDF có lớp text, DOCX, kho tri thức.
- Báo cáo: xuất Excel/PDF/CSV, biểu đồ và thống kê mô tả.
- Tác vụ hỗ trợ: email, web, tỷ giá, lịch hẹn và phiếu hỗ trợ.

Có phụ thuộc giữa skill và tool, cũng như skill phụ thuộc skill khác:
`repayment_reminder` cần `email_report_delivery`, rồi skill này cần `send_email`;
`monthly_management_report` cần `monthly_revenue_analysis` và các tool báo cáo.
Mặc định không giới hạn số tool/skill được chọn. LLM chọn đủ tài nguyên cần
thiết, tránh chọn thừa. Mỗi tài nguyên phải phục vụ nhiệm vụ hoặc là phụ thuộc
bắt buộc. Các metadata này chỉ mô phỏng, không mô tả
quyền hay khả năng thực thi của hệ thống thật.

Nguồn thật sau này implement ToolCatalogClient và SkillhubClient trong
app/clients/catalog.py. list_tools/list_skills phải trả toàn bộ danh sách
(xử lý hết phân trang nếu có); lỗi kết nối phải raise CatalogError, không trả [].

ResourceRetriever lấy hai danh sách; ResourceSelector gửi nguyên snapshot
cùng ParsedRequirements và giới hạn server cho LLM. Không có bước lọc từ khóa.
Lựa chọn có thể được sửa tối đa PTA_SELECTOR_MAX_REPAIRS lần (mặc định 2).
Code kiểm tra tên, task coverage, phụ thuộc bắt buộc, vòng phụ thuộc
và mức đáp ứng theo capability metadata. Nếu metadata/quyền chưa đủ, coverage
được giữ/chuyển thành unknown. Đây chưa phải kiểm thử thực thi hoặc chứng nhận
toàn bộ tính tương thích schema vào/ra; sẽ cần validator/pipeline ở bước sau.

Metadata dạng danh sách None là chưa biết, [] là biết danh sách rỗng. Nếu nguồn
thật chỉ có tên, không tự điền capabilities, quyền, availability hoặc phụ thuộc
để khiến kết quả có vẻ hợp lệ. Phiên bản phụ thuộc hiện so khớp chính xác nếu
có; chưa hỗ trợ khoảng phiên bản.

Chạy luồng mẫu offline từ thư mục gốc:

    .\venv\Scripts\python.exe -m examples.selection_demo

Chạy kiểm thử:

    .\venv\Scripts\python.exe -m unittest discover -s tests -v

DemoLLM trả kết quả cố định để thử luồng; không phải LLM thật. Khi có model,
khởi tạo ResourceSelector bằng client thật hoặc cấu hình LLM qua môi trường.
API main.py hiện chưa gọi retriever/selector này.

PTA_SELECTOR_TIMEOUT_SECONDS giới hạn thời gian chọn (mặc định 120 giây).
PTA_SELECTOR_MAX_INPUT_CHARS giới hạn kích thước prompt và lịch sử sửa
(mặc định 120000 ký tự). Đây là giới hạn ký tự, không phải token/context window
của model. Nếu vượt, báo lỗi; không âm thầm cắt bớt catalog.

Không giới hạn số tài nguyên không có nghĩa model có context vô hạn. Catalog
và kết quả lớn vẫn tăng token, thời gian xử lý và công việc nạp tài nguyên
của Builder. Timeout và giới hạn kích thước dữ liệu tiếp tục được áp dụng.
PTA_MAX_TOOLS/PTA_MAX_SKILLS bỏ trống, none hoặc unlimited sẽ dùng None.
Nếu chủ động đặt số nguyên, server áp trần đó gồm cả phụ thuộc. Không tự cắt
bớt tài nguyên liên quan để vừa giới hạn; khi vượt phải báo lỗi để xử lý.
