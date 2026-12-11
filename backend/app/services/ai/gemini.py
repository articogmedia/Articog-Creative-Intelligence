import base64
import json
from typing import Sequence

import httpx

from app.core.config import get_settings
from app.services.ai.providers import (
    AIProviderError,
    AIProviderInvalidResponse,
    AIProviderRateLimited,
    AIProviderTimeout,
    AIProviderUnavailable,
    FindingBatch,
    ProviderImage,
)

_FINDING_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "required": ["findings"],
    "properties": {
        "findings": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": [
                    "code",
                    "severity",
                    "title",
                    "description",
                    "suggested_fix",
                    "confidence",
                    "evidence",
                ],
                "properties": {
                    "code": {"type": "STRING"},
                    "severity": {
                        "type": "STRING",
                        "enum": ["must_fix", "should_fix", "can_accept"],
                    },
                    "title": {"type": "STRING"},
                    "description": {"type": "STRING"},
                    "suggested_fix": {"type": "STRING"},
                    "confidence": {"type": "NUMBER"},
                    "evidence": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": [
                                "start_seconds",
                                "end_seconds",
                                "evidence_type",
                                "evidence_class",
                                "quote_or_observation",
                            ],
                            "properties": {
                                "start_seconds": {"type": "NUMBER"},
                                "end_seconds": {"type": "NUMBER"},
                                "evidence_type": {"type": "STRING"},
                                "evidence_class": {"type": "STRING", "enum": ["B"]},
                                "quote_or_observation": {"type": "STRING"},
                            },
                        },
                    },
                },
            },
        }
    },
}


class GeminiProvider:
    async def generate_findings(
        self,
        prompt: str,
        images: Sequence[ProviderImage] = (),
    ) -> FindingBatch:
        settings = get_settings()
        if not settings.gemini_api_key:
            raise AIProviderUnavailable("Gemini is not configured; no findings were generated.")

        parts: list[dict[str, object]] = [{"text": prompt}]
        for image in images:
            parts.extend(
                [
                    {"text": f"Supplied video frame at {image.timestamp_seconds:.3f} seconds."},
                    {
                        "inline_data": {
                            "mime_type": image.mime_type,
                            "data": base64.b64encode(image.data).decode("ascii"),
                        }
                    },
                ]
            )
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{settings.gemini_model}:generateContent"
        )
        request_body = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": _FINDING_RESPONSE_SCHEMA,
            },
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
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise AIProviderInvalidResponse(
                "Gemini returned a response that did not match the findings schema."
            ) from error
