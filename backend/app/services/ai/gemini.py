import json

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.services.ai.providers import (
    AIProviderError,
    AIProviderRateLimited,
    AIProviderTimeout,
    AIProviderUnavailable,
    FindingBatch,
)


class GeminiProvider:
    async def generate_findings(self, prompt: str) -> FindingBatch:
        settings = get_settings()
        if not settings.gemini_api_key:
            raise AIProviderUnavailable("Gemini is not configured; no findings were generated.")

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{settings.gemini_model}:generateContent"
        )
        request_body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        try:
            async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds) as client:
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": settings.gemini_api_key},
                    json=request_body,
                )
        except httpx.TimeoutException as error:
            raise AIProviderTimeout("Gemini request timed out.") from error
        except httpx.RequestError as error:
            raise AIProviderUnavailable("Gemini could not be reached.") from error

        if response.status_code == 429:
            raise AIProviderRateLimited(response.headers.get("Retry-After"))
        if response.status_code >= 500:
            raise AIProviderUnavailable("Gemini is temporarily unavailable.")
        if response.is_error:
            raise AIProviderError(f"Gemini rejected the request (HTTP {response.status_code}).")

        try:
            response_body = response.json()
            text = response_body["candidates"][0]["content"]["parts"][0]["text"]
            return FindingBatch.model_validate(json.loads(text))
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as error:
            raise AIProviderError("Gemini returned a response that did not match the findings schema.") from error
