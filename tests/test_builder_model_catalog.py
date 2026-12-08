"""Kiểm tra danh sách Builder và cặp model (chế độ default và catalog), không gọi provider."""

import tempfile
import unittest
from pathlib import Path

from app.clients.llm import LLMConfigurationError
from app.config import Settings
from app.services.builder_model_catalog import BuilderModelCatalog


class BuilderModelCatalogTests(unittest.TestCase):
    def test_mygenie_catalog_has_single_provider_and_default_model(self):
        catalog = BuilderModelCatalog.load()
        self.assertEqual((catalog.default_model.provider, catalog.default_model.model), ("MyOpenAI", "gpt-4.1-mini"))
        self.assertEqual(set(catalog.providers), {"VietinBank AI"})
        self.assertEqual(
            catalog.providers["VietinBank AI"],
            [
                "azure/gpt-4.1-mini",
                "azure/gpt-5.4",
                "azure/text-embedding-3-small",
                "text-embedding-3-small",
            ],
        )
        catalog.validate_choice("VietinBank AI", "azure/gpt-4.1-mini", mode="catalog")
        catalog.validate_choice("VietinBank AI", "azure/gpt-5.4", mode="catalog")
        with self.assertRaises(ValueError):
            catalog.validate_choice("CRM", "azure/gpt-4.1-mini", mode="catalog")
        with self.assertRaises(ValueError):
            catalog.validate_choice("VietinBank AI", "gpt-4.1-mini", mode="catalog")

    def test_default_mode_uses_myopenai_gpt41_mini_and_allows_env_override(self):
        catalog = BuilderModelCatalog.load()
        context = catalog.selection_context(mode="default")
        self.assertEqual(context["mode"], "default")
        self.assertEqual(context["candidates"], {"MyOpenAI": ["gpt-4.1-mini"]})
        catalog.validate_choice("MyOpenAI", "gpt-4.1-mini", mode="default")
        with self.assertRaises(ValueError):
            catalog.validate_choice("VietinBank AI", "azure/gpt-4.1-mini", mode="default")

        custom = Settings(
            builder_model_mode="default",
            builder_default_provider="VietinBank AI",
            builder_default_model="azure/gpt-4.1-mini",
        )
        self.assertEqual(catalog.resolve_default(custom), ("VietinBank AI", "azure/gpt-4.1-mini"))
        catalog.validate_choice("VietinBank AI", "azure/gpt-4.1-mini", mode="default", settings=custom)
        with self.assertRaises(ValueError):
            catalog.validate_choice("MyOpenAI", "gpt-4.1-mini", mode="default", settings=custom)

    def test_embedding_models_are_kept_in_source_but_not_candidates(self):
        catalog = BuilderModelCatalog.load()
        context = catalog.selection_context(mode="catalog")
        self.assertEqual(context["candidates"], {"VietinBank AI": ["azure/gpt-4.1-mini", "azure/gpt-5.4"]})
        self.assertIn("azure/text-embedding-3-small", catalog.providers["VietinBank AI"])
        self.assertIn("text-embedding-3-small", catalog.providers["VietinBank AI"])
        for model in catalog.excluded_agent_models:
            self.assertNotIn(model, context["candidates"]["VietinBank AI"])
            with self.assertRaises(ValueError):
                catalog.validate_choice("VietinBank AI", model, mode="catalog")
        self.assertIn("chưa có benchmark", context["metadata_limitations"])

    def test_missing_or_invalid_catalog_is_configuration_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "models.json"
            with self.assertRaises(LLMConfigurationError):
                BuilderModelCatalog.load(path)
            for content in (
                '{"providers":{"VietinBank AI":["one","one"]}}',
                '{"providers":{"VietinBank AI":[]}}',
                '{"providers":{"VietinBank AI":["one"]},"excluded_agent_models":{"other":"excluded"}}',
                '{"providers":{"VietinBank AI":["one"]},"excluded_agent_models":{"one":"excluded"}}',
                '{"providers":{"VietinBank AI":["one"],"VietinBank AI":["two"]}}',
                '{"default_model":{"provider":" ","model":"gpt-4.1-mini"},"providers":{"VietinBank AI":["one"]}}',
            ):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(LLMConfigurationError):
                    BuilderModelCatalog.load(path)
