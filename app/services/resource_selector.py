"""Đưa toàn bộ catalog cho LLM chọn, rồi kiểm tra tên và metadata bằng code."""

import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from app.clients.llm import ChatMessage, LLMClient, LLMError, LLMResponseError, create_llm_client
from app.config import Settings
from app.schemas.requirements import ParsedRequirements
from app.schemas.resources import SkillResource, ToolResource
from app.schemas.selection import (
    CatalogSnapshot, ResourceSelection, SelectionIssue, SelectionResult,
)
from app.services.structured_output import load_json_object
from app.trace import trace_event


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
            "catalog": catalog.model_dump(mode="json"),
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
                        return self._check_selection(selection, requirements, catalog)
                    except (ValueError, RecursionError) as exc:
                        trace_event("llm.output_rejected", attempt=attempt + 1, error=type(exc).__name__)
                        if attempt == self.settings.selector_max_repairs:
                            raise ResourceSelectionError("Lựa chọn tài nguyên chưa hợp lệ sau các lượt sửa.") from None
                        if isinstance(exc, ValidationError):
                            errors = [{"path": list(item["loc"]), "message": item["msg"]}
                                      for item in exc.errors(include_input=False, include_url=False)]
                        elif isinstance(exc, RecursionError):
                            errors = [{"message": "JSON hoặc phụ thuộc lồng quá sâu."}]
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
            self.settings.max_tools is not None
            and len(selection.selected_tools) > self.settings.max_tools
        ) or (
            self.settings.max_skills is not None
            and len(selection.selected_skills) > self.settings.max_skills
        ):
            raise ValueError("Số tool/skill đã chọn, gồm cả phụ thuộc, vượt giới hạn server.")
        tasks = {task.id: task for task in requirements.tasks}
        if {row.task_id for row in selection.task_coverage} != tasks.keys():
            raise ValueError("task_coverage phải chứa đúng toàn bộ nhiệm vụ, không được bỏ sót hoặc thêm task_id.")
        selected = {
            **{("tool_market", name): tools[name] for name in selection.selected_tools},
            **{("skillhub", name): skills[name] for name in selection.selected_skills},
        }
        for resource in selected.values():
            if resource.availability == "unavailable":
                raise ValueError(f"Tài nguyên {resource.source}/{resource.name} không khả dụng.")
            for dependency in resource.dependencies or []:
                if not dependency.required:
                    continue
                target = selected.get((dependency.source, dependency.name))
                if target is None:
                    raise ValueError(f"Thiếu phụ thuộc bắt buộc {dependency.source}/{dependency.name} của {resource.name}.")
                if dependency.version and target.version and dependency.version != target.version:
                    raise ValueError(f"Sai phiên bản phụ thuộc {dependency.name}.")

        def closure(key: tuple[str, str], visiting: set, resolved: dict) -> None:
            if key in visiting:
                raise ValueError("Có vòng phụ thuộc trong tập tài nguyên được chọn.")
            if key in resolved:
                return
            visiting.add(key)
            resource = selected[key]
            for dependency in resource.dependencies or []:
                dependency_key = (dependency.source, dependency.name)
                if dependency.required:
                    closure(dependency_key, visiting, resolved)
            visiting.remove(key)
            resolved[key] = resource

        # Kiểm tra cả các tài nguyên chưa được dòng coverage nào sử dụng.
        for key in selected:
            closure(key, set(), {})

        issues = []
        used = set()
        catalog_capabilities_known = all(item.capabilities is not None for item in [*catalog.tools, *catalog.skills])
        for row in selection.task_coverage:
            task = tasks[row.task_id]
            evidence: dict[tuple[str, str], ToolResource | SkillResource] = {}
            for name in row.tool_names:
                closure(("tool_market", name), set(), evidence)
            for name in row.skill_names:
                closure(("skillhub", name), set(), evidence)
            used.update(evidence)
            if not task.requires_external_resources and not evidence:
                if row.status == "uncovered":
                    raise ValueError(
                        f"Nhiệm vụ thuần LLM ({row.task_id}) không cần tài nguyên ngoài; "
                        "đánh dấu covered với danh sách tool/skill rỗng."
                    )
                if row.status == "unknown":
                    issues.append(SelectionIssue(
                        task_id=row.task_id, code="COVERAGE_UNVERIFIED",
                        message="Mức đáp ứng chưa được xác minh; chưa được coi là covered hoặc thiếu năng lực đã xác nhận.",
                    ))
                continue
            if row.status == "uncovered" and evidence:
                raise ValueError("Nhiệm vụ uncovered không được gắn tài nguyên; dùng unknown nếu còn chưa rõ.")
            if row.status == "uncovered" and not catalog_capabilities_known:
                row.status = "unknown"
                row.reason += " Catalog chưa đủ metadata để xác nhận thiếu năng lực."
            elif row.status == "uncovered":
                possible_capabilities = {
                    capability for resource in [*catalog.tools, *catalog.skills]
                    if resource.availability != "unavailable"
                    for capability in resource.capabilities or []
                }
                if set(task.required_capabilities) <= possible_capabilities:
                    row.status = "unknown"
                    row.reason += " Catalog còn ứng viên công bố các năng lực cần thiết; cần xác minh tập khả thi."
            elif row.status == "covered":
                capabilities = {capability for resource in evidence.values() for capability in resource.capabilities or []}
                metadata_unknown = not evidence or any(
                    resource.capabilities is None or resource.dependencies is None
                    or resource.required_permissions is None or bool(resource.required_permissions)
                    or resource.availability != "available"
                    or any(dependency.required and dependency.version and not selected[(dependency.source, dependency.name)].version
                           for dependency in resource.dependencies or [])
                    for resource in evidence.values()
                )
                if metadata_unknown:
                    row.status = "unknown"
                    row.reason += " Cần xác minh metadata/quyền trước khi xác nhận đáp ứng."
                elif not set(task.required_capabilities) <= capabilities:
                    missing_caps = sorted(set(task.required_capabilities) - capabilities)
                    trace_event("selection.capability_mismatch",
                                task_id=row.task_id, unmatched=missing_caps)
                    raise ValueError(
                        f"Tài nguyên của task {row.task_id} chưa chứng minh đủ capabilities bắt buộc "
                        f"(thiếu: {missing_caps}; tài nguyên đã chọn chỉ công bố: {sorted(capabilities)}). "
                        "Hãy chọn tài nguyên khác công bố đúng capabilities đó, hoặc đổi status sang "
                        "uncovered (không gắn tool) nếu catalog không hỗ trợ, hoặc unknown nếu cần xác minh."
                    )
            if row.status == "unknown":
                issues.append(SelectionIssue(
                    task_id=row.task_id, code="COVERAGE_UNVERIFIED",
                    message="Mức đáp ứng chưa được xác minh; chưa được coi là covered hoặc thiếu năng lực đã xác nhận.",
                ))
        # LLM chọn đủ tài nguyên cần thiết theo prompt; code kiểm tra mỗi
        # tài nguyên có gắn với nhiệm vụ hoặc là phụ thuộc bắt buộc.
        if used != selected.keys():
            raise ValueError("Mỗi tài nguyên được chọn phải gắn với nhiệm vụ hoặc là phụ thuộc bắt buộc.")
        selection.uncovered_task_ids = [row.task_id for row in selection.task_coverage if row.status == "uncovered"]
        selection = ResourceSelection.model_validate(selection.model_dump(), strict=True)
        return SelectionResult(
            selection=selection,
            tools=[tools[name] for name in selection.selected_tools],
            skills=[skills[name] for name in selection.selected_skills],
            verification_issues=issues,
        )
