# responses.py · Dữ liệu API trả cho giao diện

[Code nguồn](../../app/schemas/responses.py)

API luôn dùng schema `ConversationProfileResponse`. Lượt cần làm rõ và lượt đã có cấu hình dùng cùng hình dạng JSON.

## ConversationProfileResponse

Lớp này kế thừa [CreateProfileResponse](#createprofileresponse), cho phép `profile` là `null` và thêm ba trường.

| Trường | Ý nghĩa |
|---|---|
| `conversation_id` | Mã hội thoại mà platform đã gửi. |
| `revision` | Số lượt đã lưu, bắt đầu từ 1 và tăng sau mỗi lượt lưu thành công. |
| `assistant_message` | Câu hỏi ưu tiên nếu còn thiếu thông tin, hoặc thông báo nếu còn điểm chặn tài nguyên. Có thể là `null` khi đã đủ điều kiện. |

Ví dụ ở lượt đầu, module hỏi “Bạn muốn lấy dữ liệu từ hệ thống CRM nào?” và trả `profile: null`. Trả lời bằng cùng ID sẽ nhận lượt số 2. Khi đã hiểu đủ yêu cầu, module mới chọn tài nguyên và sinh profile. Nếu còn điểm chặn, `builder_payload` vẫn là `null`.

## Ví dụ phản hồi hỏi thêm

```json
{
  "request_id": "turn_001",
  "status": "needs_clarification",
  "profile": null,
  "creation_feedback": {
    "can_build": false,
    "missing_information": [
      {
        "task_id": "read",
        "field": "crm_system",
        "reason": "Chưa rõ hệ thống CRM cần đọc",
        "question": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
      }
    ],
    "missing_capabilities": [],
    "verification_issues": [],
    "user_message": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
  },
  "builder_payload": null,
  "conversation_id": "demo",
  "revision": 1,
  "assistant_message": {
    "role": "assistant",
    "content": "Bạn muốn lấy dữ liệu từ hệ thống CRM nào?"
  }
}
```

`request_id` là mã của lượt API. `AssistantMessage` có `role` cố định là `assistant` và `content` là câu hỏi để giao diện hiển thị và lưu vào lịch sử. `status` là `needs_clarification`, `profile` và `builder_payload` đều là `null` trong dạng phản hồi này.

## CreateProfileResponse

| Trường | Ý nghĩa |
|---|---|
| `request_id` | Mã cho lượt xử lý. |
| `status` | `ready`, `needs_clarification` hoặc `unsupported`. Giá trị phải khớp với feedback. |
| `profile` | [AgentProfile](profile.md), có thể là dự thảo khi còn điểm chặn. |
| `creation_feedback` | Thông báo và chi tiết các điểm chặn hoặc phần cần xác minh. |
| `builder_payload` | [JSON dành cho Builder](builder.md) nếu `can_build=true`. Các trường hợp còn lại trả `null`. |

Ví dụ `CreationFeedback` khi đủ điều kiện xuất payload:

```json
{
  "can_build": true,
  "missing_information": [],
  "missing_capabilities": [],
  "verification_issues": [],
  "user_message": "Đủ điều kiện tạo cấu hình theo yêu cầu và catalog đã kiểm tra; chưa thực thi nghiệp vụ."
}
```

`ready` nghĩa là qua các bước kiểm tra để xuất JSON. Việc Builder tạo agent diễn ra ở bước tích hợp riêng.

## CreationFeedback và các mục còn thiếu

- `can_build` đánh dấu có thể xuất payload. `user_message` là thông báo để giao diện hiển thị.
- `missing_information` chứa `MissingInformation`. `task_id` có thể là `null`. `field` chỉ thông tin còn thiếu, `reason` giải thích lý do, `question` là câu hỏi người dùng có thể trả lời.
- `missing_capabilities` chứa `MissingCapability`. `task_id` và `task_description` chỉ nhiệm vụ, `capability` là năng lực thiếu, `required` mặc định `true`, `reason` giải thích kết luận.
- `verification_issues` chứa `VerificationIssue`. `task_id` chỉ nhiệm vụ, `code` và `message` mô tả vấn đề xác minh, `required` mặc định `true`. Ví dụ đọc CRM có tool ứng viên nhưng quyền chưa rõ.
- `has_blockers` và `status` là thuộc tính tính trong Python. Trường `status` xuất hiện ở cấp response.

Nếu có thông tin cần hỏi, trạng thái là `needs_clarification`. Nếu phần thông tin đã đủ mà thiếu năng lực bắt buộc thì trạng thái là `unsupported`. Nếu còn xác minh bắt buộc thì trạng thái là `needs_clarification`. Nếu hết các điểm chặn thì trạng thái là `ready`. Năng lực hoặc xác minh tùy chọn có thể xuất hiện trong feedback mà vẫn cho xuất payload.

[Xem service xử lý schema này](../services/profile_creation.md) · [Theo toàn bộ ví dụ CRM → Excel](../services/luong-crm-excel.md)
