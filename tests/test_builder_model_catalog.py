"""Kiểm tra danh sách Builder và cặp model, không gọi provider."""

import tempfile
import unittest
from pathlib import Path

from app.clients.llm import LLMConfigurationError
from app.services.builder_model_catalog import BuilderModelCatalog


class BuilderModelCatalogTests(unittest.TestCase):
    def test_user_catalog_preserves_provider_pairs_and_distinct_aliases(self):
        catalog = BuilderModelCatalog.load()
        self.assertEqual(set(catalog.providers), {"VietinBank AI", "CRM", "HR", "Genie App", "Bot TOI"})
        self.assertEqual(sum(len(models) for models in catalog.providers.values()), 48)
        for provider in ("VietinBank AI", "CRM", "HR", "Genie App"):
            catalog.validate_choice(provider, "azure/gpt-4.1-mini")
        catalog.validate_choice("Genie App", "gpt-4.1-GS")
        catalog.validate_choice("Genie App", "azure/gpt-4.1-GS")
        catalog.validate_choice("Bot TOI", "TOI_LanhDao")
        with self.assertRaises(ValueError):
            catalog.validate_choice("VietinBank AI", "gpt-4.1-GS")

    def test_specialized_models_are_kept_in_source_but_not_candidates(self):
        catalog = BuilderModelCatalog.load()
        context = catalog.selection_context()
        self.assertIn("azure/text-embedding-3-small", catalog.providers["VietinBank AI"])
        self.assertIn("dall-e-3", catalog.providers["Genie App"])
        for provider, models in catalog.providers.items():
            for model in models:
                if model in catalog.excluded_agent_models:
                    self.assertNotIn(model, context["candidates"][provider])
                    with self.assertRaises(ValueError):
                        catalog.validate_choice(provider, model)
        self.assertIn("chưa có benchmark", context["metadata_limitations"])

    def test_missing_or_invalid_catalog_is_configuration_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "models.json"
            with self.assertRaises(LLMConfigurationError):
                BuilderModelCatalog.load(path)
            for content in (
                '{"providers":{"CRM":["one","one"]}}',
                '{"providers":{"CRM":[]}}',
                '{"providers":{"CRM":["one"]},"excluded_agent_models":{"other":"excluded"}}',
                '{"providers":{"CRM":["one"]},"excluded_agent_models":{"one":"excluded"}}',
                '{"providers":{"CRM":["one"],"CRM":["two"]}}',
            ):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(LLMConfigurationError):
                    BuilderModelCatalog.load(path)
