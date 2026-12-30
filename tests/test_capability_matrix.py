"""Các ca kiểm tra năng lực với catalog all. Không gọi dịch vụ bên ngoài."""

import unittest
from unittest.mock import AsyncMock

from app.clients.mock_catalog import create_mock_catalogs
from app.config import Settings
from app.schemas.requirements import ParsedRequirements, TaskRequirement
from app.schemas.selection import ResourceSelection, TaskCoverage
from app.services.creation_feedback import build_creation_feedback
from app.services.resource_retriever import ResourceRetriever
from app.services.resource_selector import ResourceSelector


# Nhãn từ parser, tên tài nguyên được phép, nhãn mà tài nguyên công bố.
CASES = [
    ("crm.revenue.read", "read_crm_revenue", "crm.revenue.read"),
    ("crm.customers.read", "read_crm_customers", "crm.customers.read"),
    ("crm.activities.read", "read_crm_activities", "crm.activities.read"),
    ("crm.opportunities.read", "read_crm_opportunities", "crm.opportunities.read"),
    ("bank.transactions.read", "read_bank_transactions", "bank.transactions.read"),
    ("bank.balances.read", "read_bank_balances", "bank.balances.read"),
    ("loan.contracts.read", "read_loan_contracts", "loan.contracts.read"),
    ("loan.repayments.schedule.read", "read_repayment_schedule", "loan.repayments.schedule.read"),
    ("loan.overdue.read", "read_overdue_loans", "loan.overdue.read"),
    ("file.excel.export", "export_excel", "report.export.xlsx"),
    ("report.export.pdf", "export_pdf", "report.export.pdf"),
    ("report.export.csv", "gen_file", "report.export.csv"),
    ("report.export.csv", "write_csv", "file.csv.write"),
    ("file.csv.write", "gen_file", "report.export.csv"),
    ("file.csv.read", "read_csv", "file.csv.read"),
    ("file.xlsx.read", "read_excel", "file.xlsx.read"),
    ("document.pdf.text.read", "read_pdf_text", "document.pdf.text.read"),
    ("document.docx.text.read", "read_docx_text", "document.docx.text.read"),
    ("knowledge.documents.search", "search_documents", "knowledge.documents.search"),
    ("knowledge.documents.read", "read_document_content", "knowledge.documents.read"),
    ("database.query.read", "query_database_readonly", "database.query.readonly"),
    ("mail.send", "send_email", "email.send"),
    ("email.read", "email", "email.read"),
    ("email.draft", "email", "email.draft"),
    ("document.approval.submit", "trinh_ky", "approval.submit"),
    ("approval.status.read", "trinh_ky", "approval.status.read"),
    ("task.create", "task_tools", "task.create"),
    ("task.list", "task_tools", "task.list"),
    ("task.update", "task_tools", "task.update"),
    ("task.report", "task_tools", "task.report"),
    ("staff.directory.read", "task_tools", "staff.directory.read"),
    ("fx.rates.read", "read_exchange_rates", "fx.rates.read"),
    ("schedule.create", "schedule_tool", "schedule.create"),
    ("support.ticket.create", "create_support_ticket", "support.ticket.create"),
]


class CapabilityMatrixTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_alias_wrong_channel_and_unrelated_tool_for_each_operation(self):
        catalog = await ResourceRetriever(*create_mock_catalogs("all")).retrieve(include_skills=False)
        selector = ResourceSelector(settings=Settings(), client=AsyncMock())

        def check(requirements, names, matches):
            choice = ResourceSelection(
                selected_tools=names, selected_skills=[],
                task_coverage=[TaskCoverage(task_id="action", status="covered", tool_names=names,
                                            capability_matches=matches, reason="Kiểm tra catalog")],
            )
            result = selector._check_selection(choice, requirements, catalog)
            return build_creation_feedback(requirements, result, catalog)

        for need, tool, offered in CASES:
            with self.subTest(need=need):
                requirements = ParsedRequirements(goal=need, expected_output=need, tasks=[
                    TaskRequirement(id="action", description=need, required_capabilities=[need]),
                ])
                matches = {} if need == offered else {need: offered}
                self.assertTrue(check(requirements, [tool], matches).can_build)
                other, wrong = ("read_crm_revenue", "crm.revenue.read") if tool == "send_email" else (
                    "send_email", "email.send"
                )
                with self.assertRaisesRegex(ValueError, "Ánh xạ"):
                    check(requirements, [other], {need: wrong})
                with self.assertRaisesRegex(ValueError, "không phục vụ"):
                    check(requirements, [tool, other], matches)

    async def test_all_catalog_pairs_against_declared_labels_and_csv_equivalence(self):
        catalog = await ResourceRetriever(*create_mock_catalogs("all")).retrieve(include_skills=True)
        labels = {label for item in catalog.tools + catalog.skills for label in item.capabilities}
        csv = {"file.csv.write", "report.export.csv"}
        for tool in catalog.tools:
            valid = set(tool.capabilities)
            if valid.intersection(csv):
                valid.update(csv)
            for label in labels:
                row = TaskCoverage(task_id="x", status="covered", reason="Kiểm tra", tool_names=[tool.name])
                try:
                    ResourceSelector._check_coverage(row, [label], [tool])
                except ValueError:
                    accepted = False
                else:
                    accepted = True
                self.assertEqual(accepted, label in valid, (tool.name, label))
