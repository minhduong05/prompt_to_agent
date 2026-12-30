# Prompt-to-Agent

API FastAPI chuyển yêu cầu bằng ngôn ngữ tự nhiên thành cấu hình cho một agent. Nếu người dùng chưa chọn nguồn dữ liệu hoặc thiếu thông tin thiết kế, API hỏi lại trong cùng hội thoại. Khi đủ điều kiện, ứng dụng gọi nhận `builder_payload` để chuyển sang Agent Builder.

**Phạm vi tích hợp** · API dùng LLM tương thích Chat Completions và catalog mẫu trong repo. MCP, Skillhub và Builder thật chưa được kết nối. Việc cấp quyền và thực thi nghiệp vụ thuộc hệ thống chạy agent.

## Chạy thử không cần API key

Dùng Python 3.11. Tại thư mục gốc, tạo môi trường ảo và kích hoạt theo hệ điều hành.

```sh
python -m venv .venv
```

- PowerShell dùng `.\.venv\Scripts\Activate.ps1`.
- Linux và macOS dùng `source .venv/bin/activate`.

```sh
python -m pip install -r requirements.txt
python -m examples.builder_payload_demo
```

Demo chạy hai lượt CRM → Excel với LLM giả. Lượt đầu trả `needs_clarification`, lượt sau trả `ready`. Mở `artifacts/builder_demo/builder_agent.json` để xem đúng phần dữ liệu dành cho Builder.

Để thử trên trình duyệt, chạy lệnh sau rồi mở [Studio giả lập](http://127.0.0.1:8766/chat-lab). Chọn mẫu **CRM → Excel**, gửi yêu cầu, chọn CRM nội bộ và gửi tiếp. Có thể tạo agent mẫu, chạy thử và mô phỏng lỗi xuất file.

```sh
python -m examples.run_chat_lab --mock --native --port 8766
```

## Chạy API với LLM thật

Sao chép [.env.example](.env.example) thành `.env` nếu chưa có. Điền URL đầy đủ vào `PTA_LLM_ENDPOINT`, tên model vào `PTA_LLM_MODEL` và khóa vào `PTA_LLM_API_KEY` nếu dịch vụ yêu cầu. Mỗi lượt có thể phát sinh nhiều lần gọi LLM.

```sh
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
```

Mở [Swagger UI](http://127.0.0.1:8000/docs) hoặc [Chat Lab](http://127.0.0.1:8000/chat-lab). API độc lập chỉ sinh cấu hình. Router Builder giả lập được đăng ký riêng trong `examples.run_chat_lab`.

## Kiểm tra trước khi bàn giao

```sh
python -m pip check
python -X utf8 -m unittest discover -s tests -v
python -X utf8 ci/smoke.py
```

Các lệnh kiểm thử dùng dữ liệu mẫu, không yêu cầu khóa LLM. [GitHub Actions](.github/workflows/test.yml) còn build image và kiểm tra container khi chưa cấp secret.

## Đọc mã nguồn

| Mục đích | Điểm bắt đầu |
|---|---|
| Tích hợp chatbot và Builder | [Hợp đồng HTTP](docs/api.md) · [main.py](main.py) · [Schema](app/schemas/) |
| Kiểm tra xử lý hội thoại và chọn tài nguyên | [Kiến trúc](docs/architecture.md) · [ProfileCreationService](app/services/profile_creation.py) |
| Cấu hình máy chủ và chạy CI | [Triển khai](docs/deployment.md) · [Dockerfile](Dockerfile) |
| Chạy ví dụ và kiểm tra hồi quy | [Ví dụ](examples/) · [Test](tests/) |
