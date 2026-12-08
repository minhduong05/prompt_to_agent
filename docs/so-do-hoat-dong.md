# Sơ đồ hoạt động Prompt-to-Agent

[Theo ví dụ CRM → Excel qua từng pha](services/luong-crm-excel.md) · [Danh mục các hàm service](services/README.md).

Đối chiếu code ngày 19/11/2026. Các sơ đồ hỗ trợ Mermaid. Danh mục cuối trang ghép từng lớp, trường dữ liệu và phương thức với file khai báo.

- [Luồng gửi từng tin nhắn](#luồng-gửi-từng-tin-nhắn)
- [Luồng hoạt động](#luồng-hoạt-động)
- [Quan hệ giữa các lớp](#quan-hệ-giữa-các-lớp)
- [Các file trong pipeline](#các-file-trong-pipeline)
- [Danh mục lớp và trường theo file](#danh-mục-lớp-và-trường-theo-file)

## Luồng gửi từng tin nhắn

```mermaid
flowchart TD
    A["Platform gửi conversation_id và message"] --> B["Đọc toàn bộ lịch sử và bản yêu cầu từ SQLite"]
    B --> C["LLM phân tích tin mới cùng toàn bộ lịch sử"]
    C --> T{"Còn thiếu thông tin cấu hình?"}
    T -->|Không| D["Chọn và kiểm tra tool hoặc skill"]
    T -->|Có| E["Soạn phản hồi hỏi thêm<br/>profile và builder_payload là null"]
    D --> F["Tổng hợp feedback và sinh profile"]
    F --> G["Tạo payload nếu can_build=true"]
    G --> H{"Lưu tin nhắn và revision thành công?"}
    E --> H
    H -->|Có| I["Trả cấu hình hoặc câu hỏi"]
    H -->|Trùng phiên bản| J["HTTP 409"]
    I -->|Cùng ID ở lượt sau| A
```

[Data gửi từng lượt](schemas/requests.md#conversationturnrequest) và [data trả từng lượt](schemas/responses.md#conversationprofileresponse) mô tả thêm các trường của luồng này.

## Luồng hoạt động

```mermaid
flowchart LR
    L["Parser · Selector · Generator"] --> V{"Đầu ra LLM hợp lệ?"}
    V -->|Có| N["Tiếp tục bước hiện tại"]
    V -->|Không và còn lượt sửa| L
    V -->|Hết lượt sửa hoặc lỗi LLM cuối cùng| E["HTTP 502"]
    S["Thiếu cấu hình hoặc lỗi catalog"] --> U["HTTP 503"]
```

Thứ tự ưu tiên trạng thái nghiệp vụ là thiếu thông tin → `needs_clarification`, thiếu năng lực bắt buộc → `unsupported`, còn xác minh bắt buộc → `needs_clarification`, còn lại → `ready`. Module hiện trả JSON cấu hình. Việc tạo hoặc cập nhật agent đã lưu còn cần API Builder.

## Quan hệ giữa các lớp

```mermaid
classDiagram
    direction LR
    ParsedRequirements *-- TaskRequirement : tasks
    ParsedRequirements *-- RuntimeInput : runtime_inputs
    ParsedRequirements *-- MissingInformation : missing_information
    ConversationProfileResponse *-- AssistantMessage : assistant_message
    CreateProfileResponse <|-- ConversationProfileResponse
    CreateProfileResponse *-- CreationFeedback : creation_feedback
    CreationFeedback *-- MissingInformation : missing_information
    CreationFeedback *-- MissingCapability : missing_capabilities
    CreationFeedback *-- VerificationIssue : verification_issues
```

```mermaid
classDiagram
    direction LR
    CatalogSnapshot *-- ToolResource : tools
    CatalogSnapshot *-- SkillResource : skills
    ToolReference <|-- ToolResource
    SkillReference <|-- SkillResource
    ToolResource *-- ResourceDependency : dependencies
    SkillResource *-- ResourceDependency : dependencies
    SelectionResult *-- ResourceSelection : selection
    SelectionResult *-- SelectionIssue : verification_issues
    SelectionResult *-- ToolResource : tools
    SelectionResult *-- SkillResource : skills
    ResourceSelection *-- TaskCoverage : task_coverage
```

```mermaid
classDiagram
    direction LR
    CreateProfileResponse *-- AgentProfile : profile
    CreateProfileResponse --> BuilderAgentPayload : builder_payload nếu đủ điều kiện
    BuilderAgentPayload <|-- NativeSkillsBuilderPayload
    AgentProfile *-- ToolReference : tools
    AgentProfile *-- SkillReference : skills
    AgentProfile *-- KeyDescription : agent_input và agent_output
    AgentProfile *-- AgentVariable : variables
```

## Các file trong pipeline

| File | Vai trò và dữ liệu |
|---|---|
| [main.py](../main.py) | Nhận request HTTP và trả response JSON. |
| [profile_creation.py](../app/services/profile_creation.py) | Điều phối hai dạng request và các bước từ parser đến payload. |
| [requirement_parser.py](../app/services/requirement_parser.py) | Hội thoại hoặc prompt → `ParsedRequirements`. Dùng [system.md](../app/prompts/system.md) và [requirements.md](../app/prompts/requirements.md). |
| [resource_retriever.py](../app/services/resource_retriever.py) | Client catalog → `CatalogSnapshot`. Nguồn mẫu đọc [tools.json](../app/fixtures/tools.json) và, ở chế độ native, [skills.json](../app/fixtures/skills.json). |
| [resource_selector.py](../app/services/resource_selector.py) | Yêu cầu và catalog → `ResourceSelection` do LLM đề xuất → `SelectionResult` đã được code kiểm tra. Dùng [selection.md](../app/prompts/selection.md). |
| [creation_feedback.py](../app/services/creation_feedback.py) | Yêu cầu, catalog và kết quả chọn → `CreationFeedback`. |
| [profile_generator.py](../app/services/profile_generator.py) | Yêu cầu, lịch sử, tài nguyên và feedback → `AgentProfile`. Dùng [profile_generation.md](../app/prompts/profile_generation.md). |
| [builder_model_catalog.py](../app/services/builder_model_catalog.py) | Đọc [builder_models.json](../app/catalogs/builder_models.json) và kiểm tra cặp provider/model. |
| [builder_payload.py](../app/services/builder_payload.py) | Profile và feedback → payload hoặc `null`. Chuyển tool thành danh sách tên, đưa biến và đầu vào/đầu ra vào instructions. |
| [llm.py](../app/clients/llm.py) | Các tin nhắn nội bộ `ChatMessage` → phản hồi văn bản từ LLM. |
| [structured_output.py](../app/services/structured_output.py) | Phản hồi văn bản → JSON object để kiểm tra. |
| [config.py](../app/config.py) | Biến môi trường → `Settings`. |

`ChatMessage` có thêm role `system` cho hướng dẫn nội bộ. Model chạy pipeline được cấu hình qua `PTA_LLM_*`. Cặp provider/model trong profile là cấu hình dành cho agent mà Builder sẽ tạo.

## Danh mục lớp và trường theo file

Các khối dưới đây liệt kê trường khai báo trực tiếp. Lớp con có thêm các trường từ lớp cha. Thuộc tính `self.*` thuộc đối tượng Python. Tên có dấu `()` là phương thức hoặc hàm. Trong `CreationFeedback`, `has_blockers` và `status` là thuộc tính tính toán.

### Code chạy chính

#### [`main.py`](../main.py)

```text
def get_profile_service()
def configuration_error()
def catalog_error()
def llm_error()
def conversation_conflict()
def conversation_store_error()
def create_agent_profile()
```

#### [`app/config.py`](../app/config.py)

```text
def _optional_limit()
class Settings
  max_tools: int | None = None
  max_skills: int | None = None
  llm_api_style: str = ''
  llm_endpoint: str = ''
  llm_model: str = ''
  llm_api_key: str = field(default='', repr=False)
  llm_timeout_seconds: float = 30.0
  parser_timeout_seconds: float = 120.0
  llm_max_retries: int = 1
  parser_max_repairs: int = 2
  selector_timeout_seconds: float = 120.0
  selector_max_repairs: int = 2
  selector_max_input_chars: int = 120000
  profile_timeout_seconds: float = 120.0
  profile_max_repairs: int = 2
  profile_max_input_chars: int = 120000
  llm_json_mode: bool = False
  builder_skills_mode: str = 'none'
  conversation_db_path: Path = Path('.conversation-data/conversations.sqlite3')
  __post_init__()
  from_env()
```

#### [`app/__init__.py`](../app/__init__.py)

File đánh dấu package Python.

#### [`app/clients/__init__.py`](../app/clients/__init__.py)

File đánh dấu package Python.

#### [`app/clients/catalog.py`](../app/clients/catalog.py)

```text
class CatalogError(Exception)

class ToolCatalogClient(Protocol)
  list_tools()
  get_tool()

class SkillhubClient(Protocol)
  list_skills()
  get_skill()
```

#### [`app/clients/llm.py`](../app/clients/llm.py)

Hàm cấp file gồm `create_llm_client()`.

```text
class LLMError(Exception)

class LLMConfigurationError(LLMError)

class LLMConnectionError(LLMError)
  self.retryable
  __init__()

class LLMResponseError(LLMError)

class ChatMessage
  role: Literal['system', 'user', 'assistant']
  content: str

class LLMClient(Protocol)
  generate()

class _NoRedirect(HTTPRedirectHandler)
  redirect_request()

class ChatCompletionsClient
  self.settings
  __init__()
  generate()
  _send()
```

#### [`app/clients/mock_catalog.py`](../app/clients/mock_catalog.py)

Hàm cấp file gồm `_load()`.

```text
class MockToolCatalog
  self.path
  __init__()
  list_tools()
  get_tool()

class MockSkillhub
  self.path
  __init__()
  list_skills()
  get_skill()
```

#### [`app/schemas/__init__.py`](../app/schemas/__init__.py)

File đánh dấu package Python.

#### [`app/schemas/builder.py`](../app/schemas/builder.py)

```text
class BuilderAgentPayload(BaseModel)
  name: NonEmptyText
  description: NonEmptyText
  instructions: NonEmptyText
  provider: NonEmptyText
  model: NonEmptyText
  model_parameters: dict[str, Any] = Field(default_factory=dict, max_length=0)
  tools: list[NonEmptyText]
  conversation_starters: list[NonEmptyText] = Field(min_length=1, max_length=4)
  distinct_nonblank_names()

class NativeSkillsBuilderPayload(BuilderAgentPayload)
  skills: list[NonEmptyText]
```

#### [`app/schemas/profile.py`](../app/schemas/profile.py)

```text
class KeyDescription(BaseModel)
  key: str = Field(min_length=1)
  description: str = Field(min_length=1)

class AgentVariable(BaseModel)
  description: str = Field(min_length=1)
  value: str | int | float | bool | None

class ToolReference(BaseModel)
  source: Literal['tool_market'] = 'tool_market'
  name: str = Field(min_length=1)
  description: str | None = Field(default=None, min_length=1)
  version: str | None = Field(default=None, min_length=1)
  binding_ref: str | None = Field(default=None, min_length=1)

class SkillReference(BaseModel)
  source: Literal['skillhub'] = 'skillhub'
  name: str = Field(min_length=1)
  description: str | None = Field(default=None, min_length=1)
  version: str | None = Field(default=None, min_length=1)
  content_ref: str | None = Field(default=None, min_length=1)

class AgentProfile(BaseModel)
  name: str = Field(min_length=1)
  description: str = Field(min_length=1)
  instructions: str = Field(min_length=1)
  provider: str = Field(min_length=1)
  model: str = Field(min_length=1)
  model_parameters: dict[str, Any] = Field(default_factory=dict, max_length=0)
  model_selection_reason: str = Field(min_length=1, description='Lý do ngắn gọn đề xuất cặp provider/model; nêu giới hạn thông tin. Metadata nội bộ, không phải trường payload của Builder.')
  tools: list[ToolReference] = Field(default_factory=list)
  skills: list[SkillReference] | None = None
  conversation_starters: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(default_factory=list, max_length=4)
  agent_input: KeyDescription
  agent_output: KeyDescription
  variables: dict[str, AgentVariable] = Field(default_factory=dict)
```

#### [`app/schemas/requests.py`](../app/schemas/requests.py)

```text
class ConversationTurnRequest(BaseModel)
  conversation_id: str = Field(min_length=1, max_length=200)
  message: str = Field(min_length=1, max_length=12000)
```

#### [`app/schemas/requirements.py`](../app/schemas/requirements.py)

```text
class TaskRequirement(BaseModel)
  id: str = Field(min_length=1)
  description: str = Field(min_length=1)
  required: bool = True
  required_capabilities: list[str] = Field(min_length=1)

class RuntimeInput(BaseModel)
  key: str = Field(min_length=1)
  description: str = Field(min_length=1)
  required: bool = True

class ParsedRequirements(BaseModel)
  goal: str = Field(min_length=1)
  tasks: list[TaskRequirement] = Field(default_factory=list)
  runtime_inputs: list[RuntimeInput] = Field(default_factory=list)
  expected_output: str = Field(min_length=1)
  constraints: list[str] = Field(default_factory=list)
  missing_information: list[MissingInformation] = Field(default_factory=list)
  validate_references()
```

#### [`app/schemas/resources.py`](../app/schemas/resources.py)

```text
class ResourceDependency(BaseModel)
  source: Literal['tool_market', 'skillhub']
  name: str = Field(min_length=1)
  version: str | None = Field(default=None, min_length=1)
  required: bool = True

class ToolResource(ToolReference)
  capabilities: list[str] | None = None
  input_schema: dict[str, Any] | bool | None = None
  output_schema: dict[str, Any] | bool | None = None
  dependencies: list[ResourceDependency] | None = None
  required_permissions: list[str] | None = None
  availability: Literal['available', 'unavailable', 'unknown'] = 'unknown'

class SkillResource(SkillReference)
  capabilities: list[str] | None = None
  dependencies: list[ResourceDependency] | None = None
  required_permissions: list[str] | None = None
  availability: Literal['available', 'unavailable', 'unknown'] = 'unknown'
```

#### [`app/schemas/responses.py`](../app/schemas/responses.py)

```text
class MissingInformation(BaseModel)
  task_id: str | None = None
  field: str = Field(min_length=1)
  reason: str = Field(min_length=1)
  question: str = Field(min_length=1)

class MissingCapability(BaseModel)
  task_id: str = Field(min_length=1)
  task_description: str = Field(min_length=1)
  capability: str = Field(min_length=1)
  required: bool = True
  reason: str = Field(min_length=1)

class VerificationIssue(BaseModel)
  task_id: str
  code: str = Field(min_length=1)
  message: str = Field(min_length=1)
  required: bool = True

class CreationFeedback(BaseModel)
  can_build: bool
  missing_information: list[MissingInformation] = Field(default_factory=list)
  missing_capabilities: list[MissingCapability] = Field(default_factory=list)
  verification_issues: list[VerificationIssue] = Field(default_factory=list)
  user_message: str = Field(min_length=1)
  has_blockers [property]
  status [property]
  validate_can_build()

class CreateProfileResponse(BaseModel)
  request_id: str = Field(min_length=1)
  status: Literal['ready', 'needs_clarification', 'unsupported']
  profile: AgentProfile
  creation_feedback: CreationFeedback
  builder_payload: NativeSkillsBuilderPayload | BuilderAgentPayload | None = None
  validate_status()

class AssistantMessage(BaseModel)
  role: Literal['assistant'] = 'assistant'
  content: str = Field(min_length=1)

class ConversationProfileResponse(CreateProfileResponse)
  conversation_id: str
  revision: int = Field(ge=1)
  profile: AgentProfile | None
  assistant_message: AssistantMessage | None = None
  validate_question()
```

#### [`app/schemas/selection.py`](../app/schemas/selection.py)

```text
class CatalogSnapshot(BaseModel)
  tools: list[ToolResource] = Field(default_factory=list)
  skills: list[SkillResource] = Field(default_factory=list)
  unique_names()

class TaskCoverage(BaseModel)
  task_id: str = Field(min_length=1)
  status: Literal['covered', 'uncovered', 'unknown']
  tool_names: list[str] = Field(default_factory=list)
  skill_names: list[str] = Field(default_factory=list)
  reason: str = Field(min_length=1)

class ResourceSelection(BaseModel)
  selected_tools: list[str]
  selected_skills: list[str]
  task_coverage: list[TaskCoverage]
  uncovered_task_ids: list[str]
  consistent_lists()

class SelectionIssue(BaseModel)
  task_id: str
  code: Literal['METADATA_UNKNOWN', 'COVERAGE_UNVERIFIED']
  message: str

class SelectionResult(BaseModel)
  selection: ResourceSelection
  tools: list[ToolResource]
  skills: list[SkillResource]
  verification_issues: list[SelectionIssue] = Field(default_factory=list)
```

#### [`app/services/__init__.py`](../app/services/__init__.py)

File đánh dấu package Python.

#### [`app/services/builder_model_catalog.py`](../app/services/builder_model_catalog.py)

```text
class BuilderModelCatalog(BaseModel)
  providers: dict[str, list[str]] = Field(min_length=1)
  excluded_agent_models: dict[str, str] = Field(default_factory=dict)
  validate_catalog()
  load()
  validate_choice()
  selection_context()
```

#### [`app/services/builder_payload.py`](../app/services/builder_payload.py)

Hàm cấp file gồm `build_builder_payload()`.

```text
class BuilderPayloadError(LLMError)
```

#### [`app/services/creation_feedback.py`](../app/services/creation_feedback.py)

```text
def build_creation_feedback()
```

#### [`app/services/conversation_store.py`](../app/services/conversation_store.py)

```text
class ConversationStoreError(Exception)

class ConversationConflictError(Exception)

class ConversationState
  revision: int
  requirements: ParsedRequirements
  assistant_message: str | None
  history: tuple[ChatMessage, ...] = ()

class ConversationStore
  self.path
  __init__()
  _connect()
  load()
  save()
```

#### [`app/services/profile_creation.py`](../app/services/profile_creation.py)

```text
class ProfileCreationService
  self.settings
  self.client
  self.retriever
  self.conversations
  self.parser
  self.selector
  self.generator
  __init__()
  create_from_turn()
  _build()
```

#### [`app/services/profile_generator.py`](../app/services/profile_generator.py)

```text
class ProfileGenerationError(LLMError)

class ProfileGenerator
  self.settings
  self.client
  self.model_catalog
  self.system_prompt
  __init__()
  generate()
  _verify()
```

#### [`app/services/requirement_parser.py`](../app/services/requirement_parser.py)

```text
class RequirementParsingError(LLMError)

class RequirementsTooLong(ValueError)

class RequirementParser
  self.settings
  self.client
  self.system_prompt
  __init__()
  parse_turn()
  _parse()
  _parse_content()
```

#### [`app/services/resource_retriever.py`](../app/services/resource_retriever.py)

```text
class ResourceRetriever
  self.tool_catalog
  self.skillhub
  __init__()
  retrieve()
```

#### [`app/services/resource_selector.py`](../app/services/resource_selector.py)

```text
class ResourceSelectionError(LLMError)

class CatalogTooLargeError(ResourceSelectionError)

class ResourceSelector
  self.settings
  self.client
  self.system_prompt
  __init__()
  select()
  _check_selection()
```

#### [`app/services/structured_output.py`](../app/services/structured_output.py)

Hàm cấp file gồm `_unique_object()`, `_reject_constant()`, `_validate_strings()`, `load_json_object()`.

File này không khai báo lớp.

### Demo và kiểm thử

#### [`test_llm.py`](../test_llm.py)

Hàm cấp file gồm `main()`.

File này không khai báo lớp.

#### [`examples/builder_payload_demo.py`](../examples/builder_payload_demo.py)

Hàm cấp file gồm `run_demo()`.

- [`DemoLLM`](../examples/builder_payload_demo.py#L20). Trường hoặc thuộc tính gồm `self.calls`. Phương thức gồm `__init__()`, `generate()`.

#### [`examples/selection_demo.py`](../examples/selection_demo.py)

Hàm cấp file gồm `main()`.

- [`DemoLLM`](../examples/selection_demo.py#L13). Phương thức gồm `generate()`.

#### [`tests/test_api.py`](../tests/test_api.py)

```text
def call_api()
class ApiTests(unittest.IsolatedAsyncioTestCase)
  tearDown()
  test_bad_input_does_not_call_service()
  test_technical_errors_are_not_business_feedback_or_secret_leaks()
  test_conversation_questions_and_profile_updates_use_the_same_request()
  test_vague_first_turn_only_asks_for_clarification()
  test_configuration_error_in_dependency_is_handled()
  test_openapi_documents_real_response_and_technical_errors()

class ConversationStoreTests(unittest.TestCase)
  test_stale_revision_does_not_overwrite_saved_requirements()
```

#### [`tests/test_builder_model_catalog.py`](../tests/test_builder_model_catalog.py)

- [`BuilderModelCatalogTests`](../tests/test_builder_model_catalog.py#L11) kế thừa `unittest.TestCase`. Phương thức gồm `test_user_catalog_preserves_provider_pairs_and_distinct_aliases()`, `test_specialized_models_are_kept_in_source_but_not_candidates()`, `test_missing_or_invalid_catalog_is_configuration_failure()`.

#### [`tests/test_builder_pipeline.py`](../tests/test_builder_pipeline.py)

Hàm cấp file gồm `profile()`, `requirements()`.

- [`BuilderPayloadTests`](../tests/test_builder_pipeline.py#L50) kế thừa `unittest.TestCase`. Phương thức gồm `test_exact_builder_keys_compiled_values_and_no_internal_metadata()`, `test_no_payload_for_blocked_profile_or_missing_runtime_placeholder()`, `test_disabled_skills_cannot_be_exported_and_native_skills_stay_separate()`, `test_response_cannot_publish_blocked_or_missing_ready_payload()`.

- [`ClarificationTests`](../tests/test_builder_pipeline.py#L114) kế thừa `unittest.IsolatedAsyncioTestCase`. Phương thức gồm `test_demo_exports_real_json_files_without_network_or_skillhub_calls()`, `test_partial_and_ambiguous_answers_keep_blockers_across_multiple_rounds()`, `test_clarification_validation_and_skill_setting()`.

- [`test_partial_and_ambiguous_answers_keep_blockers_across_multiple_rounds.MultiRoundLLM`](../tests/test_builder_pipeline.py#L135) kế thừa `DemoLLM`. Phương thức gồm `generate()`.

- [`SkillModeTests`](../tests/test_builder_pipeline.py#L176) kế thừa `unittest.IsolatedAsyncioTestCase`. Phương thức gồm `test_native_mode_uses_real_skill_references_without_inlining_content()`, `test_skill_only_task_is_not_ready_when_skills_are_disabled()`.

- [`test_native_mode_uses_real_skill_references_without_inlining_content.NativeLLM`](../tests/test_builder_pipeline.py#L178) kế thừa `DemoLLM`. Phương thức gồm `generate()`.

- [`test_skill_only_task_is_not_ready_when_skills_are_disabled.SkillOnlyLLM`](../tests/test_builder_pipeline.py#L216) kế thừa `DemoLLM`. Phương thức gồm `generate()`.

#### [`tests/test_pipeline_components.py`](../tests/test_pipeline_components.py)

- [`PipelineComponentsTests`](../tests/test_pipeline_components.py#L14) kế thừa `unittest.IsolatedAsyncioTestCase`. Trường hoặc thuộc tính gồm `self.calls`. Phương thức gồm `test_input_to_requirements_to_full_catalog_to_selection()`.

- [`test_input_to_requirements_to_full_catalog_to_selection.FakeLLM`](../tests/test_pipeline_components.py#L16). Trường hoặc thuộc tính gồm `self.calls`. Phương thức gồm `__init__()`, `generate()`.

#### [`tests/test_profile_creation.py`](../tests/test_profile_creation.py)

Hàm cấp file gồm `requirements_data()`, `proposal()`, `catalog()`, `profile_data()`, `checked()`.

- [`FakeLLM`](../tests/test_profile_creation.py#L19). Trường hoặc thuộc tính gồm `self.responses`, `self.calls`. Phương thức gồm `__init__()`, `generate()`.

- [`FeedbackTests`](../tests/test_profile_creation.py#L85) kế thừa `unittest.TestCase`. Phương thức gồm `test_runtime_input_does_not_block_and_missing_configuration_does()`, `test_missing_only_absent_capability_and_optional_task_does_not_block()`, `test_unknown_is_not_reported_as_missing_and_optional_unknown_does_not_block()`.

- [`GeneratorTests`](../tests/test_profile_creation.py#L130) kế thừa `unittest.IsolatedAsyncioTestCase`. Trường hoặc thuộc tính gồm `self.feedback`, `self.req`, `self.snapshot`, `self.result`. Phương thức gồm `asyncSetUp()`, `generate()`, `test_metadata_is_rebound_from_catalog_and_context_keeps_input_contract()`, `test_invalid_model_pair_or_specialized_model_requires_repair()`, `test_model_parameters_are_always_default_and_model_choice_is_required()`, `test_fabricated_missing_or_duplicate_resources_require_repair()`, `test_placeholder_requires_defined_non_null_variable()`, `test_json_validation_repair_and_failure()`, `test_connection_error_timeout_and_input_limit()`.

- [`test_connection_error_timeout_and_input_limit.SlowClient`](../tests/test_profile_creation.py#L220). Phương thức gồm `generate()`.

- [`PipelineTests`](../tests/test_profile_creation.py#L228) kế thừa `unittest.IsolatedAsyncioTestCase`. Phương thức gồm `test_complete_pipeline_for_ready_clarification_unsupported_both_and_unknown()`, `test_technical_failure_stops_pipeline()`.

- [`Retriever`](../tests/test_profile_creation.py#L245). Phương thức gồm `retrieve()`.

- [`test_technical_failure_stops_pipeline.Retriever`](../tests/test_profile_creation.py#L271). Phương thức gồm `retrieve()`.

#### [`tests/test_requirement_parser.py`](../tests/test_requirement_parser.py)

Hàm cấp file gồm `setUpModule()`, `requirements_data()`.

- [`FakeClient`](../tests/test_requirement_parser.py#L50). Trường hoặc thuộc tính gồm `self.responses`, `self.calls`. Phương thức gồm `__init__()`, `generate()`.

- [`ParserTests`](../tests/test_requirement_parser.py#L60) kế thừa `unittest.IsolatedAsyncioTestCase`. Phương thức gồm `test_valid_response_preserves_runtime_inputs_and_clarification()`, `test_shared_system_and_stage_prompt_are_sent_as_system_message()`, `test_requirement_prompt_examples_match_current_schema()`, `test_invalid_json_is_repaired_with_original_request()`, `test_semantic_validation_error_triggers_repair()`, `test_repair_budget_is_bounded()`, `test_network_failure_is_not_a_business_result_or_repair()`, `test_total_timeout()`, `test_forbidden_fields_and_wrong_types_are_rejected()`, `test_duplicate_json_keys_are_rejected()`, `test_code_fence_is_accepted_but_extra_prose_is_rejected()`.

- [`test_network_failure_is_not_a_business_result_or_repair.BrokenClient`](../tests/test_requirement_parser.py#L112). Phương thức gồm `generate()`.

- [`test_total_timeout.SlowClient`](../tests/test_requirement_parser.py#L120). Phương thức gồm `generate()`.

- [`ClientTests`](../tests/test_requirement_parser.py#L149) kế thừa `unittest.IsolatedAsyncioTestCase`. Phương thức gồm `settings()`, `test_unconfigured_client_does_not_choose_provider()`, `test_http_payload_and_content_extraction()`, `test_auth_error_is_not_retried_or_leaked()`, `test_retryable_error_then_success()`, `test_incomplete_or_malformed_provider_response()`.

- [`ConfigTests`](../tests/test_requirement_parser.py#L199) kế thừa `unittest.TestCase`. Phương thức gồm `test_resource_counts_are_unlimited_by_default()`, `test_optional_resource_limits_from_environment()`, `test_environment_config()`, `test_invalid_settings()`.

#### [`tests/test_resource_selector.py`](../tests/test_resource_selector.py)

Hàm cấp file gồm `setUpModule()`, `requirements()`, `selection()`.

- [`FakeLLM`](../tests/test_resource_selector.py#L57). Trường hoặc thuộc tính gồm `self.results`, `self.calls`. Phương thức gồm `__init__()`, `generate()`.

- [`CatalogTests`](../tests/test_resource_selector.py#L67) kế thừa `unittest.IsolatedAsyncioTestCase`. Phương thức gồm `test_full_catalog_and_get_by_name()`, `test_broken_catalog_is_not_empty_catalog()`, `test_duplicate_names_are_rejected_per_source()`.

- [`SelectorTests`](../tests/test_resource_selector.py#L93) kế thừa `unittest.IsolatedAsyncioTestCase`. Trường hoặc thuộc tính gồm `self.catalog`. Phương thức gồm `asyncSetUp()`, `run_selection()`, `test_llm_receives_entire_catalog_without_keyword_filter()`, `test_fabricated_name_triggers_repair()`, `test_wrong_names_missing_tasks_or_unselected_references_are_rejected()`, `test_missing_dependency_is_rejected()`, `test_cycles_are_rejected()`, `test_limits_include_dependencies()`, `test_all_relevant_overlapping_resources_can_exceed_ten_per_type()`, `test_unavailable_and_unrelated_resources_are_rejected()`, `test_metadata_unknown_downgrades_covered_to_unknown()`, `test_declared_permissions_require_verification()`, `test_capability_mismatch_is_rejected()`, `test_missing_export_is_reported_without_hallucinating_tool()`, `test_uncovered_with_unknown_catalog_is_not_confirmed_missing()`, `test_names_only_resources_are_allowed_but_not_verified()`, `test_catalog_too_large_does_not_get_silently_truncated()`, `test_llm_connection_error_propagates()`, `test_selection_timeout()`.

- [`test_llm_connection_error_propagates.BrokenClient`](../tests/test_resource_selector.py#L255). Phương thức gồm `generate()`.

- [`test_selection_timeout.SlowClient`](../tests/test_resource_selector.py#L263). Phương thức gồm `generate()`.
