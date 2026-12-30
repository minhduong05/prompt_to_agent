# Triển khai và vận hành

## Trước khi cấp lưu lượng

1. Chạy [bộ kiểm thử offline](../README.md#kiểm-tra-trước-khi-bàn-giao) với Python 3.11. [Smoke test](../ci/smoke.py) dựng endpoint LLM giả trên loopback, kiểm tra trường hợp thiếu cấu hình, lưu SQLite, khởi động lại, gửi trùng và đường dẫn dữ liệu lỗi.
2. [GitHub Actions](../.github/workflows/test.yml) chạy khi push, mở pull request hoặc kích hoạt thủ công. Workflow kiểm tra mã và image. Đội triển khai quản lý registry, secret và máy chủ đích.
3. Gắn tag image theo commit. Khi đưa lên staging, đối chiếu phiên bản và kiểm tra lại một lượt với dữ liệu mẫu trên endpoint được phép sử dụng.

## Cấu hình

Dùng [.env.example](../.env.example) làm danh sách biến. Biến của tiến trình được ưu tiên hơn `.env`. Trên server, cấp secret bằng hệ thống quản lý của đơn vị. Giữ khóa và dữ liệu hội thoại ngoài Git, image và log.

| Biến | Ý nghĩa |
|---|---|
| `PTA_LLM_API_STYLE`, `PTA_LLM_ENDPOINT`, `PTA_LLM_MODEL` | Chọn `chat_completions`, URL đầy đủ và model xử lý yêu cầu. URL không chứa thông tin đăng nhập, query hoặc fragment. |
| `PTA_LLM_API_KEY`, `PTA_LLM_JSON_MODE` | Khóa nếu endpoint yêu cầu. Chỉ bật JSON mode khi model hỗ trợ. |
| `PTA_CATALOG_PROFILE` | Chọn `all`, `mock` hoặc `mygenie`. Cả ba đều dùng fixture. |
| `PTA_BUILDER_MODEL_MODE`, `PTA_BUILDER_SKILLS_MODE` | Mặc định `default` và `none`. Kiểm tra hợp đồng phía nhận trước khi bật `catalog` hoặc `native`. |
| `PTA_CONVERSATION_DB_PATH` | Trong image dùng `/data/conversations.sqlite3`. Volume cần quyền ghi của UID/GID 10001. |
| `PTA_*_TIMEOUT_SECONDS` | Phân biệt thời gian chờ một lần gọi LLM với ngân sách từng giai đoạn. Cấu hình timeout của gateway theo tổng thời gian xử lý. |

## Chạy container

Lệnh mẫu dùng shell POSIX. Chuẩn bị tệp biến môi trường ngoài repo, mỗi dòng có dạng `KEY=value`. Nếu sao chép cấu hình local, giữ đường dẫn SQLite như lệnh dưới đây để dữ liệu đi vào volume.

```sh
docker build -t prompt-to-agent:local .
docker volume create pta-data
docker run -d --name pta --env-file /path/to/pta.env \
  -e PTA_CONVERSATION_DB_PATH=/data/conversations.sqlite3 \
  -v pta-data:/data -p 127.0.0.1:8000:8000 prompt-to-agent:local
curl -i http://127.0.0.1:8000/health
curl -i http://127.0.0.1:8000/ready
```

- `GET /health` trả 200 khi API hoạt động. Docker sử dụng endpoint này cho health check.
- `GET /ready` kiểm tra cấu hình, catalog và quyền ghi SQLite. Thiếu cấu hình LLM hoặc lỗi lưu trữ trả 503. Readiness không gọi LLM. Kiểm tra kết nối bằng [một lượt mẫu](api.md) và ghi nhận `X-Trace-ID`.
- Chạy một replica và một worker với volume SQLite bền vững. Không đặt volume dưới thư mục public. Khi rollback, dừng phiên bản mới, kiểm tra tương thích dữ liệu rồi chạy lại image đã xác minh với volume phù hợp. Sao lưu và thử khôi phục trước thay đổi schema.

## Phạm vi truy cập

Ứng dụng chưa tự xác thực người dùng, tách tenant, giới hạn tần suất hoặc dọn lịch sử. Cấu hình gateway để xác thực, giới hạn lưu lượng và ràng buộc `conversation_id` với chủ sở hữu. Giới hạn truy cập `/chat-lab`, `/docs`, `/redoc` và `/openapi.json` theo môi trường. Thống nhất thời hạn lưu dữ liệu và phạm vi gửi thông tin tới LLM.

Không chạy `examples.run_chat_lab` như tiến trình triển khai. Các thao tác đọc, ghi và gửi cần được hệ thống thực thi kiểm tra quyền độc lập với cấu hình sinh ra.
