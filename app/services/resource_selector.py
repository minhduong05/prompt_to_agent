"""Đưa toàn bộ catalog cho LLM chọn, rồi kiểm tra tên và metadata bằng code."""

import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.schemas.resources import CatalogResource, ToolResource
from app.schemas.selection import CatalogSnapshot, ResourceSelection, SelectionResult, TaskCoverage
from app.services.capabilities import can_run_locally, canonical_capability, supported_capabilities
from app.services.structured_output import load_json_object
from app.trace import trace_event


# Khi đã biết toàn bộ catalog, thao tác đọc không thể thay cho các thao tác này.
_NON_SUBSTITUTABLE = {
    "document.pdf.ocr": "Catalog thiếu công cụ OCR. Đọc lớp văn bản không nhận dạng được ảnh scan.",
    "bank.transfer.execute": "Catalog thiếu công cụ chuyển tiền. Đọc giao dịch không thể chuyển tiền.",
    "database.query.write": "Catalog thiếu công cụ ghi dữ liệu. Kết nối chỉ đọc không thể cập nhật bản ghi.",
}


class ResourceSelectionError(LLMError):
    """Chọn tài nguyên thất bại; không tự kết luận nghiệp vụ unsupported."""


class CatalogTooLargeError(ResourceSelectionError):
    pass


class ResourceSelector:
    def __init__(self, client: LLMClient | None = None, settings: Settings | None = None):
        self.settings = settings or Settings.from_env()
        self.client = client if client is not None else create_llm_client(self.settings)
        prompts_dir = Path(__file__).resolve().parents[1] / "prompts"
        common = (prompts_dir / "system.md").read_text(encoding="utf-8")
        template = (prompts_dir / "selection.md").read_text(encoding="utf-8")
        if template.count("{{schema}}") != 1:
            raise ValueError("Prompt lựa chọn phải có đúng một vị trí chèn {{schema}}.")
        self.system_prompt = common + "\n\n" + template.replace(
            "{{schema}}", json.dumps(ResourceSelection.model_json_schema(), ensure_ascii=False, indent=2)
        )

    async def select(self, requirements: ParsedRequirements, catalog: CatalogSnapshot) -> SelectionResult:
        # Giữ một snapshot độc lập xuyên suốt các lượt sửa.
        requirements = ParsedRequirements.model_validate(requirements.model_dump(), strict=True)
        catalog = CatalogSnapshot.model_validate(catalog.model_dump(), strict=True)
        payload = json.dumps({
            "requirements": requirements.model_dump(mode="json"),
            # Bỏ trường null để prompt gọn; null và vắng mặt cùng nghĩa "chưa có metadata".
            "catalog": catalog.model_dump(mode="json", exclude_none=True),
            "limits": {"max_tools": self.settings.max_tools, "max_skills": self.settings.max_skills},
        }, ensure_ascii=False)
        if len(self.system_prompt) + len(payload) > self.settings.selector_max_input_chars:
            # Không cắt danh sách rồi giả vờ đã đọc đầy đủ catalog.
            raise CatalogTooLargeError("Catalog/yêu cầu quá lớn cho cấu hình selector; chưa gọi LLM.")
        messages = [ChatMessage("system", self.system_prompt), ChatMessage("user", payload)]
        try:
            async with asyncio.timeout(self.settings.selector_timeout_seconds):
                for attempt in range(self.settings.selector_max_repairs + 1):
                    content = await self.client.generate(messages)
                    if not isinstance(content, str):
                        raise LLMResponseError("LLM client phải trả nội dung văn bản.")
                    try:
                        selection = ResourceSelection.model_validate(
                            load_json_object(content), strict=True, extra="forbid"
                        )
                        result = self._check_selection(selection, requirements, catalog)
                        # Thử chọn lại khi có bằng chứng xuất CSV nhưng LLM bỏ sót tool.
                        # Hết lượt sửa vẫn giữ unknown thay vì tự cấp quyền.
                        if attempt < self.settings.selector_max_repairs and self.settings.max_tools != 0:
                            missing = {row.task_id for row in result.selection.task_coverage
                                       if row.status == "unknown" and not row.tool_names}
                            if any(t.required and t.id in missing and "report.export.csv" in t.required_capabilities
                                   for t in requirements.tasks):
                                candidates = [tool.name for tool in catalog.tools if tool.availability == "available"
                                              and "report.export.csv" in supported_capabilities([tool])]
                                if candidates:
                                    raise ValueError(f"Kiểm tra lại tool xuất CSV trong {candidates}.")
                        return result
                    except (ValueError, RecursionError) as exc:
                        trace_event("llm.output_rejected", attempt=attempt + 1, error=type(exc).__name__)
                        if attempt == self.settings.selector_max_repairs:
                            raise ResourceSelectionError("Lựa chọn tài nguyên chưa hợp lệ sau các lượt sửa.") from None
                        if isinstance(exc, ValidationError):
                            errors = [{"path": list(item["loc"]), "message": item["msg"]}
                                      for item in exc.errors(include_input=False, include_url=False)]
                        elif isinstance(exc, RecursionError):
                            errors = [{"message": "JSON lồng quá sâu."}]
                        else:
                            errors = [{"message": str(exc)}]
                        repair = "Sửa lựa chọn theo schema và lỗi sau; giữ nguyên yêu cầu, catalog và giới hạn. Chỉ trả JSON: "
                        messages.extend([
                            ChatMessage("assistant", content[:80_000]),
                            ChatMessage("user", repair + json.dumps(errors, ensure_ascii=False)),
                        ])
                        if sum(len(message.content) for message in messages) > self.settings.selector_max_input_chars:
                            raise CatalogTooLargeError("Lịch sử sửa vượt giới hạn đầu vào selector.")
        except TimeoutError:
            raise ResourceSelectionError("Đã hết thời gian chọn tài nguyên.") from None
        raise AssertionError("Unreachable selector state")

    def _check_selection(
        self, selection: ResourceSelection, requirements: ParsedRequirements, catalog: CatalogSnapshot,
    ) -> SelectionResult:
        tools = {item.name: item for item in catalog.tools}
        skills = {item.name: item for item in catalog.skills}
        if not set(selection.selected_tools) <= tools.keys():
            raise ValueError("Tên tool được chọn không có trong catalog đã cung cấp.")
        if not set(selection.selected_skills) <= skills.keys():
            raise ValueError("Tên skill được chọn không có trong catalog đã cung cấp.")
        if (
            self.settings.max_tools is not None and len(selection.selected_tools) > self.settings.max_tools
        ) or (
            self.settings.max_skills is not None and len(selection.selected_skills) > self.settings.max_skills
        ):
            raise ValueError("Số tool/skill đã chọn vượt giới hạn server.")
        tasks = {task.id: task for task in requirements.tasks}
        if {row.task_id for row in selection.task_coverage} != tasks.keys():
            raise ValueError("task_coverage phải chứa đúng toàn bộ nhiệm vụ, không được bỏ sót hoặc thêm task_id.")
        for name in selection.selected_tools:
            if tools[name].availability == "unavailable":
                raise ValueError(f"Tool {name} không khả dụng.")
        for name in selection.selected_skills:
            if skills[name].availability == "unavailable":
                raise ValueError(f"Skill {name} không khả dụng.")

        everything = [*catalog.tools, *catalog.skills]
        # Một tài nguyên thiếu metadata vẫn có thể hỗ trợ tác vụ.
        # Chỉ kết luận thiếu năng lực khi có đủ thông tin để loại trừ.
        catalog_capabilities_known = all(item.capabilities is not None for item in everything)
        possible_capabilities = supported_capabilities(everything)
        used_tools: set[str] = set()
        used_skills: set[str] = set()
        for row in selection.task_coverage:
            task = tasks[row.task_id]
            resources = [tools[name] for name in row.tool_names] + [skills[name] for name in row.skill_names]
            used_tools.update(row.tool_names)
            used_skills.update(row.skill_names)
            blocked = [reason for label, reason in _NON_SUBSTITUTABLE.items()
                       if label in task.required_capabilities and label not in possible_capabilities]
            if blocked and catalog_capabilities_known:
                row.status = "uncovered"
                row.reason = " ".join(blocked)
                row.tool_names = []
                row.skill_names = []
                row.capability_matches = {}
                continue
            if row.status != "covered":
                row.capability_matches = {}
            if not task.requires_external_resources and can_run_locally(task.required_capabilities):
                if resources:
                    raise ValueError(f"Nhiệm vụ thuần LLM {row.task_id} không được gắn tool/skill.")
                if row.status == "uncovered":
                    raise ValueError(
                        f"Nhiệm vụ thuần LLM ({row.task_id}) không cần tài nguyên ngoài; "
                        "đánh dấu covered với danh sách tool/skill rỗng."
                    )
                row.capability_matches = {}
                continue
            if row.status == "uncovered":
                if resources:
                    raise ValueError("Nhiệm vụ uncovered không được gắn tài nguyên; dùng unknown nếu còn chưa rõ.")
                if not catalog_capabilities_known:
                    row.status = "unknown"
                    row.reason = f"Catalog chưa đủ thông tin để xác minh nhiệm vụ {task.description}."
                elif set(map(canonical_capability, task.required_capabilities)) <= possible_capabilities:
                    row.status = "unknown"
                    row.reason = f"Cần xác minh tài nguyên phù hợp cho nhiệm vụ {task.description}."
            elif row.status == "covered":
                if not resources or any(
                    item.capabilities is None or item.availability != "available" for item in resources
                ):
                    row.status = "unknown"
                    row.capability_matches = {}
                    row.reason = (
                        f"Chưa chọn được tài nguyên cho nhiệm vụ {task.description}."
                        if not resources else
                        f"Chưa xác minh được năng lực hoặc trạng thái tài nguyên cho nhiệm vụ {task.description}."
                    )
                    continue
                self._check_coverage(row, task.required_capabilities, resources)
        if used_tools != set(selection.selected_tools) or used_skills != set(selection.selected_skills):
            raise ValueError("Mỗi tài nguyên được chọn phải gắn với ít nhất một nhiệm vụ trong task_coverage.")
        # Nhiệm vụ tùy chọn chưa xác minh không chặn ready, cũng không được cấp tài nguyên.
        for row in selection.task_coverage:
            if row.status == "unknown" and not tasks[row.task_id].required:
                row.tool_names = []
                row.skill_names = []
        retained_tools = {name for row in selection.task_coverage for name in row.tool_names}
        retained_skills = {name for row in selection.task_coverage for name in row.skill_names}
        selection.selected_tools = [name for name in selection.selected_tools if name in retained_tools]
        selection.selected_skills = [name for name in selection.selected_skills if name in retained_skills]
        selection = ResourceSelection.model_validate(selection.model_dump(), strict=True)
        return SelectionResult(
            selection=selection,
            tools=[tools[name] for name in selection.selected_tools],
            skills=[skills[name] for name in selection.selected_skills],
        )

    @staticmethod
    def _check_coverage(row: TaskCoverage, required: list[str], resources: list[CatalogResource]) -> None:
        """Đã có metadata. Đối chiếu cả nhiệm vụ và đóng góp của từng tài nguyên."""
        needs = set(map(canonical_capability, required))
        declared = {label for item in resources for label in item.capabilities or []}
        for need, offered in row.capability_matches.items():
            if (need not in required or offered not in declared
                    or canonical_capability(need) != canonical_capability(offered)):
                raise ValueError(
                    f"Ánh xạ {need} -> {offered} của {row.task_id} chưa được xác nhận. "
                    "Dùng nhãn đúng hoặc báo uncovered nếu catalog không hỗ trợ."
                )
        unmatched = needs - supported_capabilities(resources)
        if unmatched:
            trace_event("selection.capability_mismatch", task_id=row.task_id, count=len(unmatched))
            raise ValueError(
                f"Nhiệm vụ {row.task_id} còn thiếu {sorted(unmatched)}. Thao tác ngoài cần tool phù hợp "
                "hoặc báo uncovered nếu catalog không hỗ trợ, unknown nếu chưa đủ bằng chứng."
            )
        # Không loại tài nguyên chỉ vì trùng nhãn phân tích hoặc thuộc hai nguồn khác nhau.
        # Cùng một hành động gửi/xuất trên một task chỉ có một tool thực thi.
        for label in needs & {"email.send", "email.draft", "report.export.csv", "report.export.xlsx",
                              "report.export.pdf", "report.export.docx", "report.export.pptx"}:
            providers = {item.name for item in resources if isinstance(item, ToolResource)
                         and label in supported_capabilities([item])}
            if len(providers) > 1:
                raise ValueError(f"Chỉ chọn một tool thực thi {label} trong nhiệm vụ {row.task_id}.")
        for item in resources:
            if needs.isdisjoint(map(canonical_capability, item.capabilities or [])):
                raise ValueError(f"Bỏ tài nguyên {item.name} không phục vụ nhiệm vụ {row.task_id}.")
        row.capability_matches = {
            need: offered for need, offered in row.capability_matches.items() if need not in declared
        }
