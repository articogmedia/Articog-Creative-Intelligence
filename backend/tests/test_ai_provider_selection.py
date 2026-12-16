import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.ai.providers import (
    AIProviderUnavailable,
    LocalAIProviderStub,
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

    async def test_local_stub_makes_no_provider_call_and_marks_ai_unavailable(self) -> None:
        settings = SimpleNamespace(ai_provider="local", gemini_api_key="configured")
        with patch("app.services.ai.providers.get_settings", return_value=settings):
            provider = get_ai_provider()

        self.assertIsInstance(provider, LocalAIProviderStub)
        with self.assertRaisesRegex(AIProviderUnavailable, "documented stub"):
            await provider.generate_findings("prompt")
        self.assertEqual(
            ai_provider_unavailable_reason(settings),
            (
                "LOCAL_AI_PROVIDER_STUB",
                "AI review was not run because the selected local provider is a documented stub. "
                "Local media checks still run.",
            ),
        )

    async def test_gemini_without_a_key_is_not_available(self) -> None:
        self.assertEqual(
            ai_provider_unavailable_reason(
                SimpleNamespace(ai_provider="gemini", gemini_api_key="")
            )[0],
            "GEMINI_NOT_CONFIGURED",
        )


if __name__ == "__main__":
    unittest.main()
