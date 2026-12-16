import json
import unittest
from unittest.mock import patch

import httpx
from httpx import AsyncClient as RealAsyncClient

from app.core.config import Settings
from app.services.ai.costs import estimate_review_cost
from app.services.ai.local_provider import LocalAIProvider
from app.services.ai.providers import AIProviderInvalidResponse, AIProviderUnavailable, ProviderImage


def _settings() -> Settings:
    return Settings(
        ai_provider="local",
        local_ai_base_url="http://127.0.0.1:8000/v1",
        local_ai_model="qwen-vl-fixture",
        gemini_model_prices_json="",
    )


class LocalAIProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_openai_compatible_response_is_schema_validated(self) -> None:
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps({"findings": []}),
                            }
                        }
                    ]
                },
            )

        provider = LocalAIProvider(_settings())
        with patch(
            "app.services.ai.local_provider.httpx.AsyncClient",
            side_effect=lambda **kwargs: RealAsyncClient(
                transport=httpx.MockTransport(respond),
                **kwargs,
            ),
        ):
            result = await provider.generate_findings(
                "fixture prompt",
                [ProviderImage(1.0, "image/jpeg", b"fixture-image")],
            )

        self.assertEqual(result.findings, [])
        self.assertEqual(str(requests[0].url), "http://127.0.0.1:8000/v1/chat/completions")
        body = json.loads(requests[0].content)
        self.assertEqual(body["model"], "qwen-vl-fixture")
        self.assertTrue(body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    async def test_invalid_model_output_is_not_accepted(self) -> None:
        provider = LocalAIProvider(_settings())
        transport = httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"findings":[{"unexpected":true}]}'}}]},
            )
        )
        with patch(
            "app.services.ai.local_provider.httpx.AsyncClient",
            side_effect=lambda **kwargs: RealAsyncClient(transport=transport, **kwargs),
        ):
            with self.assertRaises(AIProviderInvalidResponse):
                await provider.generate_findings("fixture prompt")

    async def test_unreachable_endpoint_is_an_explicit_provider_failure(self) -> None:
        provider = LocalAIProvider(_settings())
        transport = httpx.MockTransport(
            lambda request: (_ for _ in ()).throw(httpx.ConnectError("unreachable"))
        )
        with patch(
            "app.services.ai.local_provider.httpx.AsyncClient",
            side_effect=lambda **kwargs: RealAsyncClient(transport=transport, **kwargs),
        ):
            with self.assertRaises(AIProviderUnavailable):
                await provider.generate_findings("fixture prompt")

    async def test_local_estimate_is_zero_without_gemini_prices(self) -> None:
        estimate = estimate_review_cost(30, _settings())
        self.assertEqual(estimate.estimated_cost_micros, 0)
        self.assertEqual(estimate.cost_limit_micros, 0)


if __name__ == "__main__":
    unittest.main()
