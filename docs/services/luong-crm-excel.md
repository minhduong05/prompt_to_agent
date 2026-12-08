# Theo một yêu cầu từ chat đến JSON Builder

Người dùng muốn một agent **đọc doanh thu CRM theo kỳ và xuất Excel với đơn vị VND**. Lượt đầu họ chưa nói CRM nào. Lượt hai họ trả lời “CRM nội bộ VietinBank”. Ví dụ dưới dùng dữ liệu từ [demo giả lập](../../examples/builder_payload_demo.py). Tên tài nguyên đến từ catalog mẫu.

```mermaid
flowchart TD
    A["POST /v1/agent-profiles"] --> B["ConversationStore.load<br/>Lấy ngữ cảnh theo ID"]
    B --> C["RequirementParser.parse_turn<br/>LLM phân tích toàn bộ ngữ cảnh"]
    C --> D{"Còn thiếu thông tin cấu hình?"}
    D -->|Có| E["Lưu lượt và trả câu hỏi"]
    E -->|Cùng ID và tin trả lời| A
    D -->|Không| F["ResourceRetriever.retrieve<br/>Lấy catalog"]
    F --> G["ResourceSelector.select<br/>LLM chọn, code kiểm tra"]
    G --> H["build_creation_feedback<br/>Tính can_build"]
    H --> I["ProfileGenerator.generate<br/>LLM sinh profile, code kiểm tra"]
    I --> J["build_builder_payload<br/>Xuất JSON nếu đủ điều kiện"]
    J --> K["Lưu lượt và trả kết quả"]
```

## Pha 1. Giao diện gửi tin đầu

Nền tảng đặt ID là `demo` và gửi đúng một tin nhắn.

```json
{
  "conversation_id": "demo",
  "message": "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND."
}
```

`main.py` kiểm tra body theo [ConversationTurnRequest](../schemas/requests.md) rồi chuyển cho [ProfileCreationService.create_from_turn()](profile_creation.md). [ConversationStore.load()](conversation_store.md) tìm ID trong SQLite. Vì đây là chat mới, lịch sử rỗng.

## Pha 2. Parser hiểu yêu cầu và hỏi bổ sung

[RequirementParser.parse_turn()](requirement_parser.md) gửi dữ liệu dưới đây cho LLM, cùng hướng dẫn hệ thống và JSON Schema.

```json
{
  "message": "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND.",
  "history": [],
  "previous_requirements": null,
  "previous_assistant_message": null
}
```

Kết quả [ParsedRequirements](../schemas/requirements.md) nhận ra hai nhiệm vụ `read` và `export`. Kỳ báo cáo là `runtime_inputs`, được hỏi lúc agent chạy. Tên hệ thống CRM là `missing_information` vì có thể ảnh hưởng cấu hình. Đây là trích đoạn kết quả phân tích lượt đầu.

```json
{
  "goal": "Đọc doanh thu CRM và xuất dữ liệu ra Excel",
  "missing_information": [
    {
      "task_id": "read",
      "field": "crm_system",
      "reason": "Chưa rõ hệ thống CRM cần đọc",
      "question": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
    }
  ]
}
```

Service lấy câu hỏi đầu tiên, lưu yêu cầu và tin nhắn vào SQLite rồi trả API. Đây là các trường chính của [ConversationProfileResponse](../schemas/responses.md).

```json
{
  "conversation_id": "demo",
  "revision": 1,
  "status": "needs_clarification",
  "assistant_message": {
    "role": "assistant",
    "content": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
  },
  "profile": null,
  "builder_payload": null
}
```

Lượt này dừng sau khi phân tích. Catalog, selector và generator bắt đầu ở lượt có đủ thông tin.

## Pha 3. Giao diện gửi câu trả lời với cùng ID

```json
{
  "conversation_id": "demo",
  "message": "CRM nội bộ VietinBank"
}
```

Service lấy lại cả tin đầu tiên và câu hỏi của trợ lý. Phần ngữ cảnh sau đây là trích đoạn đầu vào của parser. Parser còn nhận `previous_requirements` và `previous_assistant_message`.

```json
{
  "message": "CRM nội bộ VietinBank",
  "history": [
    {
      "role": "user",
      "content": "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND."
    },
    {
      "role": "assistant",
      "content": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
    }
  ]
}
```

LLM hiểu “CRM nội bộ VietinBank” là câu trả lời về nguồn dữ liệu. Kết quả `ParsedRequirements` ở lượt hai có đủ hai nhiệm vụ và giữ yêu cầu VND.

```json
{
  "goal": "Đọc doanh thu CRM và xuất dữ liệu ra Excel",
  "tasks": [
    {
      "id": "read",
      "description": "Đọc doanh thu CRM",
      "required": true,
      "required_capabilities": [
        "crm.revenue.read"
      ]
    },
    {
      "id": "export",
      "description": "Xuất Excel",
      "required": true,
      "required_capabilities": [
        "report.export.xlsx"
      ]
    }
  ],
  "runtime_inputs": [
    {
      "key": "report_period",
      "description": "Khoảng thời gian lấy doanh thu",
      "required": true
    }
  ],
  "expected_output": "File Excel chứa doanh thu CRM theo kỳ yêu cầu",
  "constraints": [
    "Không sửa dữ liệu CRM",
    "Đơn vị tiền VND",
    "Hệ thống CRM đã xác nhận: CRM nội bộ VietinBank"
  ],
  "missing_information": []
}
```

## Pha 4. Lấy và chọn tài nguyên

[ResourceRetriever.retrieve()](resource_retriever.md) đọc catalog. Khi chế độ skill là `none`, service chỉ lấy tool. Dưới đây là trích đoạn `CatalogSnapshot` gồm hai tool được dùng trong ví dụ. Trong demo, selector nhận toàn bộ catalog mẫu.

```json
{
  "tools": [
    {
      "name": "read_crm_revenue",
      "capabilities": [
        "crm.revenue.read"
      ],
      "dependencies": [],
      "required_permissions": [],
      "availability": "available"
    },
    {
      "name": "export_excel",
      "capabilities": [
        "report.export.xlsx"
      ],
      "dependencies": [],
      "required_permissions": [],
      "availability": "available"
    }
  ],
  "skills": []
}
```

[ResourceSelector.select()](resource_selector.md) gửi yêu cầu và catalog cho LLM. LLM chọn hai tên tool và giải thích tool nào đáp ứng từng nhiệm vụ.

```json
{
  "selected_tools": [
    "read_crm_revenue",
    "export_excel"
  ],
  "selected_skills": [],
  "task_coverage": [
    {
      "task_id": "read",
      "status": "covered",
      "tool_names": [
        "read_crm_revenue"
      ],
      "skill_names": [],
      "reason": "Tool mẫu công bố crm.revenue.read."
    },
    {
      "task_id": "export",
      "status": "covered",
      "tool_names": [
        "export_excel"
      ],
      "skill_names": [],
      "reason": "Tool mẫu công bố report.export.xlsx."
    }
  ],
  "uncovered_task_ids": []
}
```

Code kiểm tra đề xuất và gắn lại metadata từ snapshot, tạo `SelectionResult`. Ví dụ `read` khớp `crm.revenue.read`, còn `export` khớp `report.export.xlsx`. Chi tiết các trường nằm trong [resources.py](../schemas/resources.md) và [selection.py](../schemas/selection.md).

## Pha 5. Tính điều kiện tạo cấu hình

[build_creation_feedback()](creation_feedback.md) dùng kết quả đã kiểm tra để tính `can_build`. Trong demo, cả hai nhiệm vụ có bằng chứng đáp ứng từ catalog mẫu.

```json
{
  "can_build": true,
  "missing_information": [],
  "missing_capabilities": [],
  "verification_issues": [],
  "user_message": "Đủ điều kiện tạo cấu hình theo yêu cầu và catalog đã kiểm tra; chưa thực thi nghiệp vụ."
}
```

Nếu catalog xác nhận thiếu một năng lực bắt buộc, feedback ghi `missing_capabilities`. Nếu metadata hoặc quyền chưa đủ để xác minh, feedback ghi `verification_issues`. Các trường đó khác với `missing_information` ở lượt hỏi CRM. Xem [CreationFeedback](../schemas/responses.md#creationfeedback-và-các-mục-còn-thiếu).

## Pha 6. Sinh và kiểm tra profile

[ProfileGenerator.generate()](profile_generator.md) nhận tin mới, yêu cầu đã phân tích, tài nguyên và feedback. LLM sinh [AgentProfile](../schemas/profile.md). Code xác minh cặp model theo [BuilderModelCatalog](builder_model_catalog.md), kiểm tra tên tài nguyên và giữ metadata từ catalog. Dưới đây là phần profile liên quan đến model, tool, đầu vào và biến.

```json
{
  "provider": "MyOpenAI",
  "model": "gpt-4.1-mini",
  "tools": [
    {
      "source": "tool_market",
      "name": "read_crm_revenue"
    },
    {
      "source": "tool_market",
      "name": "export_excel"
    }
  ],
  "skills": null,
  "agent_input": {
    "key": "report_request",
    "description": "Khoảng thời gian cần lấy doanh thu."
  },
  "agent_output": {
    "key": "excel_file",
    "description": "File Excel và đường dẫn tải file nếu xuất thành công."
  },
  "variables": {
    "currency": {
      "description": "Đơn vị tiền báo cáo",
      "value": "VND"
    }
  }
}
```

Trong `instructions` của profile, demo dùng `{currency}`. Ở pha tiếp theo, Python điền giá trị `VND`.

## Pha 7. Chuyển sang JSON Builder và trả kết quả

[build_builder_payload()](builder_payload.md) nhận profile và feedback. Vì `can_build: true`, code rút gọn danh sách tool thành tên, ghép ràng buộc và đầu vào/đầu ra vào `instructions`. Phần dưới giữ đúng các trường của payload, với `instructions` rút gọn cho dễ đọc.

```json
{
  "name": "Trợ lý xuất doanh thu CRM",
  "description": "Đọc doanh thu CRM theo kỳ và xuất dữ liệu thành file Excel.",
  "instructions": "Hỏi kỳ báo cáo, đọc CRM nội bộ VietinBank, trả số tiền theo VND và xuất Excel. Chỉ đọc dữ liệu CRM.",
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

Service lưu lượt hai với `revision: 2` rồi trả `status: "ready"`, `profile`, `creation_feedback` và `builder_payload`. Trong demo, `assistant_message` ở lượt này là `null`. Khi tích hợp API Builder, object [BuilderAgentPayload](../schemas/builder.md) là phần cần chuyển tiếp.

Chạy demo để xem các JSON đầy đủ trong `artifacts/builder_demo/`.

```powershell
.\venv\Scripts\python.exe -X utf8 -m examples.builder_payload_demo
```

Demo dùng LLM giả lập và catalog mẫu. Kết quả `ready` cho thấy cấu hình vượt qua kiểm tra trong demo. Việc gắn kết nối CRM thật, chạy tool và tạo agent thuộc phần tích hợp Builder.
