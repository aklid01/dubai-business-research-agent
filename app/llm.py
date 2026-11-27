import asyncio
import json
import re
from typing import TypeVar

import litellm
from pydantic import BaseModel

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)

LAST_USAGE: dict[str, int] = {
    "tokens": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "calls": 0,
}

REQUEST_TIMEOUT_S = 90
TRANSIENT_BACKOFF_S = 2.0

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*([\s\S]*?)\s*```")


class ContentFilteredError(RuntimeError):
    pass


def _is_content_filter(exc: Exception) -> bool:
    if isinstance(exc, litellm.ContentPolicyViolationError):
        return True
    text = str(exc).lower()
    return "content_filter" in text or "content management policy" in text


def reset_usage() -> None:
    LAST_USAGE["tokens"] = 0
    LAST_USAGE["prompt_tokens"] = 0
    LAST_USAGE["completion_tokens"] = 0
    LAST_USAGE["calls"] = 0


def _record_usage(response) -> None:
    usage = getattr(response, "usage", None)
    if isinstance(usage, dict):
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        total = int(usage.get("total_tokens") or (prompt + completion))
    else:
        prompt = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion = int(getattr(usage, "completion_tokens", 0) or 0)
        total = int(getattr(usage, "total_tokens", 0) or (prompt + completion))
    LAST_USAGE["prompt_tokens"] += prompt
    LAST_USAGE["completion_tokens"] += completion
    LAST_USAGE["tokens"] += total
    LAST_USAGE["calls"] += 1


async def complete_json(
    system: str,
    user: str,
    schema: type[BaseModel],
    steering: list[str] | None = None,
    retries: int = 2,
) -> BaseModel:
    settings = get_settings()
    system_text = system
    clean_steering = [s.strip() for s in (steering or []) if s and s.strip()]
    if clean_steering:
        joined = "; ".join(clean_steering)
        system_text += (
            f"\n\nThe user steered the research mid-run with these instructions: "
            f"{joined}. Honor them for remaining work."
        )

    messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": user},
    ]

    if not settings.azure_api_key or not settings.azure_endpoint:
        raise RuntimeError(
            "Azure OpenAI is not configured (AZURE_OPENAI_API_KEY / AZURE_OPENAI_ENDPOINT missing). "
            "Add the integrator's .env or run with FAKE_MODE=1."
        )

    last_error: Exception | None = None
    attempts = max(retries, 0) + 1
    for attempt in range(attempts):
        try:
            response = await litellm.acompletion(
                model=f"azure/{settings.azure_deployment}",
                api_base=settings.azure_endpoint,
                api_key=settings.azure_api_key,
                api_version=settings.azure_api_version,
                messages=messages,
                response_format={"type": "json_object"},
                timeout=REQUEST_TIMEOUT_S,
            )
        except Exception as exc:
            if _is_content_filter(exc):
                raise ContentFilteredError(
                    f"LLM call for {schema.__name__} was blocked by the content filter: {exc}"
                ) from exc
            last_error = exc
            if attempt < attempts - 1:
                await asyncio.sleep(TRANSIENT_BACKOFF_S * (attempt + 1))
                continue
            raise RuntimeError(
                f"LLM call failed for {schema.__name__} after {attempts} attempt(s): "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        _record_usage(response)
        choice = response.choices[0]
        if getattr(choice, "finish_reason", None) == "content_filter":
            raise ContentFilteredError(
                f"LLM output for {schema.__name__} was blocked by the content filter"
            )
        content = choice.message.content or ""
        try:
            return schema.model_validate_json(_extract_json(content))
        except Exception as exc:
            last_error = exc
            messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"The previous output failed schema validation: {exc}. "
                        "Return ONLY valid JSON matching the requested schema, with no extra text or markdown."
                    ),
                }
            )

    raise RuntimeError(
        f"LLM output failed validation for {schema.__name__} after {attempts} attempt(s): {last_error}"
    ) from last_error


def _extract_json(content: str) -> str:
    text = (content or "").strip()
    if not text:
        return ""

    decoder = json.JSONDecoder()

    for match in _FENCE_RE.finditer(text):
        candidate = match.group(1).strip()
        extracted = _scan_json_value(candidate, decoder)
        if extracted is not None:
            return extracted

    extracted = _scan_json_value(text, decoder)
    if extracted is not None:
        return extracted

    cleaned = _FENCE_RE.sub(r"\1", text).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _scan_json_value(text: str, decoder: json.JSONDecoder) -> str | None:
    for idx, ch in enumerate(text):
        if ch in "{[":
            try:
                _, end = decoder.raw_decode(text, idx)
                return text[idx:end]
            except json.JSONDecodeError:
                continue
    return None
