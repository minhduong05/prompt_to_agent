# Tổng hợp Dự án `prompt_to_agent` — GitHub, Local & Toàn cảnh Pipeline

> **Cập nhật đối chiếu:** 08/12/2026 (đã cập nhật theo 15 ảnh giao diện MyGenie Agent Builder từ Google Drive)  
> **Repository GitHub:** `https://github.com/minhduong05/prompt_to_agent` (chỉ có 1 branch `main`, không có tag)  
> **Trạng thái kiểm thử hiện tại:** **78 / 78 unit tests PASS** (`unittest discover -s tests`, chạy ~2 giây, không cần API key)

Tài liệu này giúp bạn nắm lại nhanh toàn bộ những gì đã làm trên **GitHub**, những nâng cấp lớn **đang nằm ở máy local (chưa commit/push)**, và **pipeline xử lý mới nhất** kèm sơ đồ trực quan.

---

## 1. Tóm tắt nhanh (TL;DR)

| Hạng mục | Tình trạng hiện tại |
|---|---|
| **GitHub (`origin/main`)** | Dừng ở commit `ff059c6` (**05/11/2026**, tổng 6 commits). Mới chỉ hỗ trợ luồng gửi 1 lần (`CreateProfileRequest`: `prompt` + `clarifications`). |
| **Máy Local (chưa commit)** | Có bản nâng cấp rất lớn ngày **19/11/2026** (**21 file chỉnh sửa + 5 nhóm file mới**, +599 / -266 dòng chưa tính file mới): chuyển hẳn sang **hội thoại đa lượt lưu SQLite**, thêm **Web UI Chat Lab**, **Request Tracing**, và **22 file tài liệu `docs/`**. |
| **Pipeline lõi** | **Đã hoàn chỉnh end-to-end** từ tin nhắn người dùng → phân tích yêu cầu → hỏi thêm (nếu thiếu) → chọn tài nguyên → kiểm tra bằng code → đánh giá feedback → sinh profile + chọn provider/model → biên dịch JSON `builder_payload` 8 trường sạch. Đã kiểm thử thực tế với LLM live (`artifacts/chat-lab/live.log`). |
| **Phần còn giả lập / chưa nối** | Catalog tool/skill vẫn là dữ liệu mẫu (`30 tools`, `20 skills`); chưa gọi API MCP thật; chưa gọi API tạo/cập nhật agent trên Agent Builder thật. |

![Tiến độ dự án Prompt-to-Agent: GitHub vs Local](docs/images/01_tien_do_github_vs_local.png)
*(Bản vector gốc có thể mở phóng to không vỡ nét: [01_tien_do_github_vs_local.svg](docs/images/01_tien_do_github_vs_local.svg))*

---

## 2. So sánh chi tiết: Đã có trên GitHub vs Đang có ở Local

### 2.1. Lịch sử 6 commit đã push lên GitHub (`origin/main`)

| Commit | Thời gian | Nội dung chính |
|---|---|---|
| `efb8e8b` | 29/10/2026 15:48 | `khoi tao` — Tạo `.gitignore` và lưu paper tham khảo `2502.05957v3.pdf`. |
| `954d03e` | 29/10/2026 17:55 | `update 1` — Khung FastAPI `main.py`, `Settings`, `LLMClient`, prompt `system.md`/`requirements.md`/`profile_generation.md`, `RequirementParser`, ảnh thiết kế kiến trúc ban đầu (`kien_truc_prompt_to_agent.png`). |
| `65b4aa2` | 04/11/2026 14:29 | `Add initial implementation of LLM client and testing framework` — Thêm Mock Catalog (`30 tools`, `20 skills`), `ResourceRetriever`, `ResourceSelector` (hậu kiểm phụ thuộc, vòng lặp, quyền, capability), `structured_output.py`, bộ test đầu tiên, sơ đồ `pipeline_prompt_to_agent.png/.svg`. |
| `f0a8621` | 04/11/2026 17:16 | `feat: Enhance profile creation pipeline...` — Thêm `creation_feedback.py`, `ProfileGenerator`, `ProfileCreationService`; nối toàn bộ pipeline thật vào endpoint `POST /v1/agent-profiles`. |
| `ff37897` | 05/11/2026 11:00 | `feat: Enhance requirement parsing and profile creation with clarification support` — Thêm `builder_models.json` + `BuilderModelCatalog` (5 providers của VietinBank), `build_builder_payload()` xuất JSON đúng hợp đồng Builder, hỗ trợ `clarifications`, thêm script demo `examples/builder_payload_demo.py`. |
| `ff059c6` | 05/11/2026 16:02 | `refactor: Simplify catalog retrieval logic based on builder skills mode` — Chuẩn hóa `PTA_BUILDER_SKILLS_MODE` (`none` mặc định không gọi Skillhub; `native` dự phòng cho tương lai). **Đây là mốc mới nhất trên GitHub.** |

### 2.2. Những nâng cấp lớn ở máy Local ngày 19/11/2026 (**CHƯA COMMIT / CHƯA PUSH**)

Nếu bạn chỉ xem trên GitHub sẽ **không thấy** 5 mảnh ghép quan trọng sau đây đang nằm sẵn ở máy bạn:

1. **Chuyển sang kiến trúc Hội thoại Đa lượt (Multi-turn Conversation)**
   - Thay `CreateProfileRequest(prompt, clarifications)` bằng `ConversationTurnRequest(conversation_id, message)` trong `app/schemas/requests.py`.
   - Response mở rộng thành `ConversationProfileResponse` có thêm `conversation_id`, `revision`, và `assistant_message`.
   - **Rẽ nhánh sớm (Short-circuit):** Nếu `RequirementParser` phát hiện `missing_information`, hệ thống trả ngay câu hỏi đầu tiên (`profile: null`, `builder_payload: null`) mà **không gọi `ResourceSelector` và `ProfileGenerator`**, tiết kiệm 2 lượt gọi LLM.
2. **Lưu trữ lịch sử hội thoại bằng SQLite (`app/services/conversation_store.py` — file mới)**
   - Mặc định lưu tại `.conversation-data/conversations.sqlite3` (đổi được qua `PTA_CONVERSATION_DB_PATH`).
   - Có 2 bảng: `conversations` (lưu `revision`, `requirements` gần nhất, `assistant_message`) và `conversation_turns` (lưu nguyên văn từng cặp `user_message` / `assistant_reply`).
   - Có **Optimistic Locking** theo `revision`: nếu 2 request trên cùng `conversation_id` chạy đè nhau từ cùng phiên bản, lượt lưu sau nhận **HTTP 409**.
3. **Giao diện Web kiểm thử cục bộ — Chat Lab (`app/chat_lab/` + `examples/run_chat_lab.py` — file mới)**
   - Mount tại `GET /chat-lab` (assets tại `/chat-lab/assets`).
   - Mô phỏng nền tảng chatbot thật: có nút chọn yêu cầu mẫu, nút **Chat mới**, giữ `conversation_id` xuyên suốt các lượt trả lời, và bảng **Theo dõi API** xem trực tiếp `Request`, `Response`, `Builder JSON`, `Trace ID`, thời gian xử lý và số lượt gọi LLM.
   - Chạy được cả chế độ **live** (dùng LLM trong `.env`, ghi log vào `artifacts/chat-lab/live.log`) lẫn **`--mock`** (0 request thật).
4. **Hệ thống Request Tracing & Chuẩn hóa Parser (`app/trace.py` — file mới)**
   - Middleware trong `main.py` gắn `X-Trace-ID` và `X-LLM-Attempts` vào mọi response `POST /v1/agent-profiles`, đo `ms` cho từng chặng pipeline mà không làm lộ API key hay nội dung tin nhắn vào log.
   - `RequirementParser` bổ sung chuẩn hóa alias capability Excel (`file.excel.export`, `file.export.excel` → `report.export.xlsx`) và trần `16.000` ký tự JSON cho `ParsedRequirements`.
5. **Bộ tài liệu kỹ thuật chi tiết `docs/` (22 file mới)**
   - Gồm `docs/so-do-hoat-dong.md`, `docs/schemas/*.md` (8 file), `docs/services/*.md` (12 file), đặc biệt có ví dụ phân tích từng chặng `docs/services/luong-crm-excel.md`.

---

## 3. Toàn cảnh Pipeline xử lý hiện tại

Pipeline gồm **8 chặng rõ ràng** (trong đó chỉ **3 chặng gọi LLM**, còn lại **5 chặng thuần code deterministic** để kiểm tra chéo, khóa cứng tài nguyên/model và lưu trạng thái).

![Pipeline Prompt-to-Agent bản mới nhất](docs/images/02_pipeline_hien_tai.png)
*(Bản vector gốc: [02_pipeline_hien_tai.svg](docs/images/02_pipeline_hien_tai.svg))*

### Chi tiết từng chặng trong `ProfileCreationService` (`app/services/profile_creation.py`)

| Chặng | Trace Stage | Loại | Nhiệm vụ chính & Quy tắc kiểm soát |
|---|---|---|---|
| **0** | `http.in` | FastAPI + Trace | Validate `ConversationTurnRequest` (`conversation_id` ≤ 200 ký tự, `message` ≤ 12.000 ký tự, cấm trường thừa → sai trả **HTTP 422**). Khởi tạo `RequestTrace`. |
| **1** | `conversation.load` | SQLite | Đọc `ConversationState` cũ (nếu có): `revision`, `ParsedRequirements` trước đó, câu hỏi gần nhất và toàn bộ `history` từ `conversation_turns`. |
| **2** | `requirements.parse` | **LLM #1** | `RequirementParser.parse_turn()` gửi `message` + `history` + `previous_requirements` + `previous_assistant_message`. Hậu kiểm strict JSON bằng Pydantic, tối đa 16.000 ký tự JSON, sửa tối đa `parser_max_repairs=2` lần, chuẩn hóa alias Excel. |
| **2b** | `turn.ask_clarification` | Nhánh rẽ tắt | Nếu `requirements.missing_information` **không rỗng**: bỏ qua bước 3–7, trả ngay `status="needs_clarification"`, `assistant_message` là câu hỏi đầu tiên, `profile=null`, `builder_payload=null` → nhảy thẳng sang Bước 8. |
| **3** | `catalog.retrieve` | Mock Catalog | `ResourceRetriever.retrieve()` nạp toàn bộ catalog: mặc định `skills_mode=none` chỉ lấy **30 tools** (`tools.json`); nếu `native` mới lấy thêm **20 skills** (`skills.json`). Lỗi catalog → **HTTP 503**. |
| **4** | `resources.select` | **LLM #2** + Code | Gửi toàn bộ `CatalogSnapshot` + `ParsedRequirements` (không lọc từ khóa, trần 120.000 ký tự) cho LLM chọn. Code `_check_selection()` kiểm tra: tên tồn tại, trần `max_tools`/`max_skills`, đủ `task_coverage`, đủ phụ thuộc bắt buộc & **không có vòng lặp**, khớp capabilities, và **hạ xuống `unknown`** nếu thiếu metadata hoặc có `required_permissions`. Tự sửa tối đa 2 lần. |
| **5** | `feedback.build` | Thuần code | `build_creation_feedback()` tổng hợp `missing_information`, `missing_capabilities` (từ task `uncovered`), và `verification_issues` (từ task `unknown`) để chốt `can_build` và `status`. |
| **6** | `profile.generate` | **LLM #3** + Code | `ProfileGenerator.generate()` viết `name`, `description`, `instructions`, `variables`, `conversation_starters` và đề xuất `provider`/`model`. Code `_verify()` kiểm tra cặp `provider`/`model` thuộc `builder_models.json` (loại 7 model embedding/tạo ảnh), **server tự ghi đè lại `tools`/`skills`** từ catalog để LLM không bịa metadata, kiểm tra mọi `{placeholder}` đều có giá trị. Nếu `can_build=false`, tự gắn nhãn `"BẢN DỰ THẢO"`. |
| **7** | `payload.build` | Thuần code | `build_builder_payload()`: nếu `can_build=false` trả `null`; nếu `can_build=true` thì thay thế `{placeholder}`, gộp `ĐẦU VÀO KHI CHẠY`, `CẤU HÌNH NGHIỆP VỤ`, `RÀNG BUỘC`, `KẾT QUẢ CẦN TRẢ` vào `instructions`, đổi `tools` thành danh sách tên, xuất đúng **8 trường** `BuilderAgentPayload`. |
| **8** | `conversation.save` | SQLite | Tăng `revision = prev + 1`, lưu trạng thái mới + cặp `(user_message, assistant_reply)` trong 1 transaction. Nếu đụng phiên bản → **HTTP 409**. |

---

## 4. Kiến trúc mã nguồn & Luồng 2 lượt mẫu

![Kiến trúc Module, Luồng 2 lượt và Ma trận Trạng thái](docs/images/03_kien_truc_va_trang_thai.png)
*(Bản vector gốc: [03_kien_truc_va_trang_thai.svg](docs/images/03_kien_truc_va_trang_thai.svg))*

### Luồng hội thoại đa lượt (Sequence Diagram)

```mermaid
sequenceDiagram
    autonumber
    actor User as Người dùng / Chat Lab
    participant API as FastAPI (main.py)
    participant DB as SQLite (ConversationStore)
    participant P as LLM #1 Parser
    participant S as LLM #2 Selector + Code
    participant G as LLM #3 Generator + BuilderPayload

    User->>API: Lượt 1: {conversation_id: "demo", message: "Đọc doanh thu CRM theo kỳ và xuất Excel"}
    API->>DB: load("demo") → chưa có lịch sử (revision=0)
    API->>P: parse_turn(message, history=[])
    P-->>API: tasks=[read, export], missing_information=[crm_system]
    Note over API: Rẽ tắt! Không gọi Selector & Generator
    API->>DB: save(revision=1, question="Bạn muốn lấy từ hệ thống CRM nào?")
    API-->>User: HTTP 200 · status="needs_clarification", profile=null, builder_payload=null

    User->>API: Lượt 2: {conversation_id: "demo", message: "Dùng CRM nội bộ VietinBank, đơn vị VND"}
    API->>DB: load("demo") → revision=1 + history Lượt 1
    API->>P: parse_turn(message, history, previous_requirements)
    P-->>API: missing_information=[] (đủ thông tin cấu hình)
    API->>S: select(requirements, 30 mock tools) → kiểm tra dependency & capability
    S-->>API: tools=["read_crm_revenue", "export_excel"], all covered
    API->>G: generate profile + validate provider/model + build_builder_payload()
    G-->>API: status="ready", builder_payload (8 trường sạch)
    API->>DB: save(revision=2)
    API-->>User: HTTP 200 · status="ready", builder_payload={...}
```

### Bản đồ thư mục quan trọng

| Đường dẫn | Vai trò |
|---|---|
| `main.py` | Điểm vào FastAPI: endpoint `POST /v1/agent-profiles`, mount Web UI `GET /chat-lab`, middleware `RequestTrace`, xử lý lỗi 409/502/503, nơi thay Mock catalog bằng client thật (`get_profile_service`). |
| `app/config.py` | Đọc `.env` và kiểm tra toàn bộ biến cấu hình `PTA_*`. |
| `app/trace.py` | ContextVar theo dõi `trace_id`, `llm_attempts`, log theo từng stage. |
| `app/clients/llm.py` | Adapter `ChatCompletionsClient` (HTTP chuẩn `chat_completions`, retry lỗi mạng/429/5xx, chặn redirect, giới hạn 2MB). |
| `app/clients/catalog.py` & `mock_catalog.py` | Giao diện `ToolCatalogClient` / `SkillhubClient` (Protocol) và bản giả lập đọc JSON mẫu. |
| `app/fixtures/tools.json` & `skills.json` | Dữ liệu thử nghiệm gồm **30 tools** (CRM, ngân hàng, SQL/Excel/PDF, báo cáo, email...) và **20 skills** có chuỗi phụ thuộc nhiều tầng. |
| `app/catalogs/builder_models.json` | Danh sách provider/model đối chiếu MyGenie (`VietinBank AI`: `azure/gpt-4.1-mini`, `azure/gpt-5.4`, loại trừ 2 model embedding) + cặp mặc định `default_model` (`MyOpenAI` / `gpt-4.1-mini`). |
| `app/fixtures/mygenie_tools.json` & `mygenie_skills.json` | Bộ fixture đối chiếu trực tiếp giao diện MyGenie (12 nhóm MCP Server Tools & 8 Public Skills), bật qua `PTA_CATALOG_PROFILE=mygenie`. |
| `app/prompts/*.md` | 4 prompt hệ thống: `system.md` (dùng chung) + `requirements.md`, `selection.md`, `profile_generation.md` (mỗi prompt chèn tự động JSON Schema qua `{{schema}}`). |
| `app/schemas/*.py` | 7 file Pydantic schema: `requests`, `requirements`, `resources`, `selection`, `profile`, `builder`, `responses`. |
| `app/services/*.py` | 10 service xử lý nghiệp vụ cốt lõi (Parser, Retriever, Selector, Feedback, Generator, BuilderModelCatalog, BuilderPayload, ConversationStore, ProfileCreation, StructuredOutput). |
| `app/chat_lab/*` & `examples/run_chat_lab.py` | Giao diện web kiểm thử hội thoại + API inspector tại local. |
| `examples/builder_payload_demo.py` | Demo offline 2 lượt CRM → Excel, xuất kết quả vào `artifacts/builder_demo/`. |
| `tests/` | 7 file kiểm thử với **74 test cases** (dùng LLM giả lập, không tốn phí/mạng). |
| `docs/` | Tài liệu chi tiết schema, service và sơ đồ kỹ thuật (tạo ngày 19/11/2026). |

---

## 5. Hợp đồng JSON Đầu ra cho Agent Builder

Khi `status == "ready"` (`can_build == true`), nền tảng **chỉ trích trường `builder_payload`** từ response để gửi sang API Agent Builder (không gửi kèm `profile` nội bộ hay `creation_feedback`):

```json
{
  "name": "Trợ lý xuất doanh thu CRM",
  "description": "Đọc doanh thu CRM theo kỳ và xuất dữ liệu thành file Excel.",
  "instructions": "Bạn hỗ trợ xuất dữ liệu doanh thu...\n\nĐẦU VÀO KHI CHẠY\n...\n\nCẤU HÌNH NGHIỆP VỤ\n...\n\nRÀNG BUỘC\n...\n\nKẾT QUẢ CẦN TRẢ\n...",
  "provider": "MyOpenAI",
  "model": "gpt-4.1-mini",
  "model_parameters": {},
  "tools": [
    "read_crm_revenue",
    "export_excel"
  ],
  "conversation_starters": [
    "Tôi muốn xuất doanh thu CRM ra Excel."
  ]
}
```

> **Lưu ý về phân biệt `runtime_inputs` và `missing_information`:**
> - **Dữ liệu hỏi lúc agent chạy** (ví dụ: *kỳ báo cáo nào*, *mã khách hàng nào*) → đưa vào `runtime_inputs`, **không chặn** việc tạo agent.
> - **Thông tin cấu hình bắt buộc** (ví dụ: *đọc từ hệ thống CRM nào*, *kênh gửi báo cáo nào*) → đưa vào `missing_information`, **chặn** và hỏi lại người dùng ở lượt tiếp theo.

---

## 6. Cấu hình môi trường & Chế độ Skill

Các biến môi trường chính trong `.env` (đọc qua `Settings.from_env()`):

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `PTA_LLM_API_STYLE` | `""` | Đặt `chat_completions` khi nối LLM thật. |
| `PTA_LLM_ENDPOINT` | `""` | URL đầy đủ của endpoint chat (client không tự nối path). |
| `PTA_LLM_MODEL` | `""` | Tên model chạy pipeline (VD: `gemini-3.5-flash-lite` trong log live). |
| `PTA_LLM_API_KEY` | `""` | Bearer token (có thể bỏ trống với endpoint nội bộ). |
| `PTA_LLM_JSON_MODE` | `false` | Chỉ bật `true` nếu endpoint hỗ trợ `response_format: json_object`. |
| `PTA_BUILDER_MODEL_MODE` | `default` | `default`: dùng `MyOpenAI` / `gpt-4.1-mini` (đổi được qua `PTA_BUILDER_DEFAULT_PROVIDER` & `PTA_BUILDER_DEFAULT_MODEL`). `catalog`: chọn trong `VietinBank AI` (`azure/gpt-4.1-mini`, `azure/gpt-5.4`). |
| `PTA_CATALOG_PROFILE` | `mock` | `mock`: 30 tools / 20 skills thử nghiệm. `mygenie`: 12 nhóm MCP Server Tools & 8 Public Skills từ MyGenie UI. |
| `PTA_BUILDER_SKILLS_MODE` | `none` | `none`: bỏ qua Skillhub, payload không có trường `skills`. `native`: dùng Skillhub và xuất thêm mảng `skills[]` (chờ xác nhận với Builder). |
| `PTA_MAX_TOOLS` / `PTA_MAX_SKILLS` | `None` (không giới hạn) | Đặt số nguyên nếu muốn áp trần số tài nguyên (tính cả phụ thuộc). |
| `PTA_CONVERSATION_DB_PATH` | `.conversation-data/conversations.sqlite3` | Đường dẫn file SQLite lưu hội thoại. |
| `PTA_*_TIMEOUT_SECONDS` / `PTA_*_MAX_REPAIRS` | `120s` / `2` lượt | Timeout và số vòng tự sửa JSON cho từng chặng Parser / Selector / Profile. |

---

## 7. Lưu ý về các sơ đồ cũ đang có trong repo

Để khỏi rối khi mở lại các file ảnh cũ:

| File cũ trong repo | Thời điểm | Tình trạng so với code hiện tại |
|---|---|---|
| `kien_truc_prompt_to_agent.png` | 29/10/2026 | **Đã cũ** — Bản thiết kế ý tưởng ban đầu (khi chưa code pipeline). |
| `pipeline_prompt_to_agent.png` / `.svg` | 04/11/2026 | **Đã cũ** — Chụp lúc bước 8–11 chưa code và API còn trả dữ liệu giả lập. |
| `docs/luong-hoat-dong.svg` | Sáng 19/11/2026 | **Hơi cũ** — Phản ánh bản trung gian (`ProfileConversationRequest`/`messages`) trước khi chuyển hẳn sang `ConversationTurnRequest` + SQLite vào chiều 19/11. |
| **3 sơ đồ trong `docs/images/01..03*.png`** | **Mới nhất** | **Khớp 100% mã nguồn hiện tại** (hội thoại đa lượt, SQLite, Trace, Chat Lab). |

---

## 8. Lệnh chạy lại nhanh trên PowerShell

### 1) Mở giao diện Chat Lab (dùng LLM thật trong `.env`)
```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.run_chat_lab
# Mở trình duyệt: http://127.0.0.1:8765/chat-lab
```

### 2) Mở Chat Lab chế độ giả lập (0 tốn API, không cần mạng)
```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.run_chat_lab --mock --port 8766
# Mở trình duyệt: http://127.0.0.1:8766/chat-lab
```

### 3) Chạy demo offline xuất file JSON mẫu (`artifacts/builder_demo/`)
```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.builder_payload_demo
```

### 4) Chạy toàn bộ 74 unit tests
```powershell
.\venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

---

## 9. Những gì chưa làm & Đề xuất bước tiếp theo

1. **Commit & Push bản nâng cấp 19/11 lên GitHub (nên làm ngay):** Hiện máy local đã đi trước GitHub rất xa (21 file sửa + SQLite + Chat Lab + Trace + `docs/` + tài liệu tổng hợp này). Nên kiểm tra `git status` rồi commit gọn gàng (nhớ không commit `.env`, `.conversation-data/`, `artifacts/` — đã có trong `.gitignore`).
2. **Tích hợp Tool Market / Skillhub thật:** Viết client thật theo `ToolCatalogClient` / `SkillhubClient` trong `app/clients/catalog.py` và thay `MockToolCatalog` / `MockSkillhub` tại hàm `get_profile_service()` trong `main.py`.
3. **Tích hợp API Agent Builder thật:** Lấy `builder_payload` (khi `status == "ready"`) gọi sang backend Agent Builder để tạo/cập nhật agent thực sự và xác nhận định dạng trường `skills` nếu muốn bật `PTA_BUILDER_SKILLS_MODE=native`.
4. **Hoàn thiện cho production:** Giới hạn/tóm tắt `history` khi cuộc hội thoại kéo dài nhiều lượt, bổ sung xác thực/phân quyền `conversation_id` theo người dùng ở phía platform, và có thể dọn hoặc di chuyển các ảnh sơ đồ cũ (`kien_truc_prompt_to_agent.png`, `pipeline_prompt_to_agent.*`) vào thư mục lưu trữ để repo gọn hơn.
