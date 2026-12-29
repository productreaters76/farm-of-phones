"""OpenAI Responses & Chat Completions client with PFVF Vision, Prompt Cache Key,
token usage & quota guard.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any, Protocol

import httpx

from phonefarm.ai.cached_foundation import derive_prompt_cache_key
from phonefarm.ai.modules import AiFailureKind
from phonefarm.ai.telemetry import (
    AiTokenUsage,
    GatewayRateLimitHeaders,
    extract_gateway_usage,
    extract_rate_limit_headers,
)
from phonefarm.config import AiProtocolName, CoreSettings

PFVF_HEADER_LEN = 17
PFVF_CODEC_JPEG = 0x01
PFVF_CODEC_PNG = 0x03

_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_QUOTA_KEYWORDS: tuple[str, ...] = (
    "insufficient_quota",
    "quota",
    "rate_limit",
    "rate limit",
    "limit exceeded",
    "credits",
    "billing",
)
_OPTIONAL_TUNING_PARAMS: frozenset[str] = frozenset(
    {"temperature", "reasoning", "reasoning_effort", "prompt_cache_key"}
)


class AiGatewayError(RuntimeError):
    """Structured AI gateway failure classified for Circuit Breaker & sequential fallback."""

    def __init__(
        self,
        error_kind: AiFailureKind,
        message: str,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.error_kind: AiFailureKind = error_kind
        self.status_code: int | None = status_code


class AiStructuredClient(Protocol):
    """Protocol for structured JSON completion clients (mockable in offline CI tests)."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]: ...


def extract_pfvf_raster_image(pfvf_frame: bytes | None) -> tuple[bytes, str] | None:
    """Extract raw JPEG/PNG payload and MIME type from a 17-byte PFVF binary frame."""
    if pfvf_frame is None or len(pfvf_frame) <= PFVF_HEADER_LEN:
        return None
    if pfvf_frame[:4] != b"PFVF":
        return None
    codec = pfvf_frame[4]
    payload = pfvf_frame[PFVF_HEADER_LEN:]
    if not payload:
        return None
    if codec == PFVF_CODEC_JPEG:
        return payload, "image/jpeg"
    if codec == PFVF_CODEC_PNG:
        return payload, "image/png"
    return None


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from model output, tolerating Markdown ```json fences."""
    cleaned = raw_text.strip()
    if not cleaned:
        raise AiGatewayError("invalid_response", "Пустой ответ от AI-модели")

    fenced = _CODE_FENCE_RE.search(cleaned)
    candidate = fenced.group(1).strip() if fenced is not None else cleaned

    if not candidate.startswith("{"):
        first_brace = candidate.find("{")
        last_brace = candidate.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            candidate = candidate[first_brace : last_brace + 1]

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise AiGatewayError(
            "invalid_response",
            f"AI-модель вернула некорректный JSON: {exc}",
        ) from exc

    if not isinstance(parsed, dict):
        raise AiGatewayError("invalid_response", "AI-модель вернула не JSON-объект")
    return parsed


def _extract_gateway_text(payload: dict[str, Any]) -> str:
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct

    output_items = payload.get("output")
    if isinstance(output_items, list):
        chunks: list[str] = []
        for item in output_items:
            if not isinstance(item, dict):
                continue
            content_list = item.get("content")
            if isinstance(content_list, list):
                for part in content_list:
                    if not isinstance(part, dict):
                        continue
                    part_type = part.get("type")
                    text_val = part.get("text")
                    if part_type in ("output_text", "text", None) and isinstance(text_val, str):
                        chunks.append(text_val)
        if chunks:
            return "\n".join(chunks)

    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict):
                content = msg.get("content")
                if isinstance(content, str):
                    return content

    raise AiGatewayError("invalid_response", "Не удалось извлечь текст ответа из ответа AI-шлюза")


def _detect_unsupported_optional_param(status_code: int, body_text: str) -> str | None:
    if status_code not in (400, 422):
        return None
    if "prompt_cache_key" in body_text:
        return "prompt_cache_key"
    try:
        parsed = json.loads(body_text)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    err = parsed.get("error")
    if not isinstance(err, dict):
        return None
    code = str(err.get("code", "")).strip()
    param = str(err.get("param", "")).strip()
    root_param = param.split(".", 1)[0]
    if code == "unsupported_parameter" and root_param in _OPTIONAL_TUNING_PARAMS:
        return root_param
    return None


def _classify_http_error(status_code: int, body_text: str) -> AiGatewayError:
    lower_body = body_text.lower()
    has_quota_marker = any(k in lower_body for k in _QUOTA_KEYWORDS)
    snippet = body_text.strip()[:180] or f"HTTP {status_code}"

    if status_code in (402, 429) or has_quota_marker:
        return AiGatewayError(
            "quota_exhausted",
            f"HTTP {status_code}: {snippet}",
            status_code=status_code,
        )
    if status_code in (401, 403):
        return AiGatewayError(
            "auth_error",
            f"HTTP {status_code}: ошибка ключа доступа ({snippet})",
            status_code=status_code,
        )
    if status_code in (400, 422):
        return AiGatewayError(
            "invalid_response",
            f"HTTP {status_code}: некорректный параметр запроса к AI-шлюзу ({snippet})",
            status_code=status_code,
        )
    return AiGatewayError(
        "unavailable",
        f"HTTP {status_code}: шлюз недоступен ({snippet})",
        status_code=status_code,
    )


class HttpAiGatewayClient:
    """Async HTTP client for `/v1/responses` and `/v1/chat/completions` (+ Vision & Cache Key)."""

    def __init__(
        self,
        *,
        base_url: str = "https://apiai.cods.live/v1",
        api_key: str = "",
        model: str = "grok-4.7",
        protocol: AiProtocolName = "responses",
        effort: str = "",
        timeout_sec: float = 18.0,
        enable_prompt_cache_key: bool = True,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self._model = model.strip() or "grok-4.7"
        self._protocol: AiProtocolName = protocol
        self._effort = effort.strip()
        self._timeout_sec = timeout_sec
        self._supports_prompt_cache_key = enable_prompt_cache_key
        self._async_transport: httpx.AsyncBaseTransport | None = (
            transport if isinstance(transport, httpx.AsyncBaseTransport) else None
        )
        self.last_call_usage: AiTokenUsage | None = None
        self.last_rate_limits: GatewayRateLimitHeaders | None = None

    @classmethod
    def from_settings(cls, settings: CoreSettings) -> HttpAiGatewayClient:
        return cls(
            base_url=settings.ai_base_url,
            api_key=settings.ai_api_key,
            model=settings.ai_model,
            protocol=settings.ai_protocol,
            effort=settings.ai_effort,
            timeout_sec=settings.ai_timeout_sec,
        )

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        self.last_call_usage = None
        self.last_rate_limits = None
        raster = extract_pfvf_raster_image(pfvf_frame)
        use_chat_completions = self._protocol == "chat_completions"

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        if use_chat_completions:
            endpoint = f"{self._base_url}/chat/completions"
            user_content: str | list[dict[str, Any]]
            if raster is not None:
                img_bytes, mime = raster
                b64 = base64.b64encode(img_bytes).decode("ascii")
                user_content = [
                    {"type": "text", "text": user_prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ]
            else:
                user_content = user_prompt

            body: dict[str, Any] = {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
            }
            if self._effort:
                body["reasoning_effort"] = self._effort
        else:
            endpoint = f"{self._base_url}/responses"
            resp_input: str | list[dict[str, Any]]
            if raster is not None:
                img_bytes, mime = raster
                b64 = base64.b64encode(img_bytes).decode("ascii")
                resp_input = [
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": user_prompt},
                            {"type": "input_image", "image_url": f"data:{mime};base64,{b64}"},
                        ],
                    }
                ]
            else:
                resp_input = user_prompt

            body = {
                "model": self._model,
                "instructions": system_prompt,
                "input": resp_input,
            }
            if self._effort:
                body["reasoning"] = {"effort": self._effort}

        if self._supports_prompt_cache_key and system_prompt:
            body["prompt_cache_key"] = derive_prompt_cache_key(system_prompt)

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_sec,
                transport=self._async_transport,
            ) as client:
                resp = await client.post(endpoint, headers=headers, json=body)
                for _ in range(2):
                    bad_opt_param = _detect_unsupported_optional_param(resp.status_code, resp.text)
                    if bad_opt_param is None or bad_opt_param not in body:
                        break
                    if bad_opt_param == "prompt_cache_key":
                        self._supports_prompt_cache_key = False
                    body = {k: v for k, v in body.items() if k != bad_opt_param}
                    resp = await client.post(endpoint, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise AiGatewayError(
                "unavailable",
                f"Таймаут ответа AI-шлюза ({self._timeout_sec:.1f} с)",
            ) from exc
        except httpx.RequestError as exc:
            raise AiGatewayError(
                "unavailable",
                f"Сетевая ошибка подключения к AI-шлюзу: {exc}",
            ) from exc

        self.last_rate_limits = extract_rate_limit_headers(resp.headers)

        if resp.status_code >= 400:
            raise _classify_http_error(resp.status_code, resp.text)

        try:
            raw_json = resp.json()
        except ValueError as exc:
            raise AiGatewayError(
                "invalid_response",
                f"AI-шлюз вернул не-JSON ответ: {exc}",
            ) from exc

        if not isinstance(raw_json, dict):
            raise AiGatewayError("invalid_response", "Некорректный формат конверта AI-шлюза")

        self.last_call_usage = extract_gateway_usage(raw_json)
        raw_output_text = _extract_gateway_text(raw_json)
        return extract_json_object(raw_output_text)
