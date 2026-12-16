import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.ai.providers import (
    AIProviderUnavailable,
    ai_provider_unavailable_reason,
    get_ai_provider,
)


class AIProviderSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_is_selected_by_default_setting(self) -> None:
        sentinel = object()
        with (
            patch(
                "app.services.ai.providers.get_settings",
                return_value=SimpleNamespace(ai_provider="gemini"),
            ),
            patch("app.services.ai.gemini.GeminiProvider", return_value=sentinel),
        ):
            self.assertIs(get_ai_provider(), sentinel)

    async def test_local_provider_is_available_when_endpoint_and_model_are_configured(self) -> None:
        settings = SimpleNamespace(
            ai_provider="local",
            local_ai_base_url="http://127.0.0.1:8000/v1",
            local_ai_model="qwen-vl",
        )
        with patch("app.services.ai.providers.get_settings", return_value=settings):
            provider = get_ai_provider()

        self.assertEqual(type(provider).__name__, "LocalAIProvider")
        self.assertIsNone(ai_provider_unavailable_reason(settings))

    async def test_local_provider_requires_explicit_endpoint_and_model(self) -> None:
        reason = ai_provider_unavailable_reason(
            SimpleNamespace(ai_provider="local", gemini_api_key="configured")
        )
        self.assertEqual(reason[0], "LOCAL_AI_NOT_CONFIGURED")
        self.assertIn("LOCAL_AI_BASE_URL", reason[1])

    async def test_gemini_without_a_key_is_not_available(self) -> None:
        self.assertEqual(
            ai_provider_unavailable_reason(
                SimpleNamespace(ai_provider="gemini", gemini_api_key="")
            )[0],
            "GEMINI_NOT_CONFIGURED",
        )


if __name__ == "__main__":
    unittest.main()
