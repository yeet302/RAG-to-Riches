"""Shared JSON transport for Azure Chat Completions and explicit Responses endpoints."""
from __future__ import annotations

import asyncio
import time

import httpx

from settings import Settings


# Entra token reused until 5 minutes before it expires. Getting one through `az login` takes
# seconds on Windows, and planning and answer generation each needed one per question; inside
# planning's deadline that alone could use most of the time.
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_MARGIN_SECONDS = 300


def clear_token_cache() -> None:
    _TOKEN_CACHE.clear()


async def model_headers(auth_mode: str, api_key: str) -> dict[str, str]:
    if auth_mode == "api_key":
        return {"api-key": api_key}
    scope = "https://cognitiveservices.azure.com/.default"
    cached = _TOKEN_CACHE.get(scope)
    if cached and cached[1] - time.time() > _TOKEN_MARGIN_SECONDS:
        return {"Authorization": "Bearer " + cached[0]}

    def acquire_token():
        from azure.core.exceptions import AzureError
        from azure.identity import DefaultAzureCredential

        try:
            with DefaultAzureCredential() as credential:
                return credential.get_token(scope)
        except AzureError as exc:
            raise ModelResponseError("Azure sign-in failed (run az login in the terminal that starts the services)") from exc

    token = await asyncio.to_thread(acquire_token)
    expires_on = getattr(token, "expires_on", None)
    if isinstance(expires_on, (int, float)) and not isinstance(expires_on, bool):
        _TOKEN_CACHE[scope] = (token.token, float(expires_on))
    return {"Authorization": "Bearer " + token.token}


class ModelResponseError(ValueError):
    """The model answered, but not with usable text. The message is always one of this module's fixed
    sentences plus Azure's short reason code (for example max_output_tokens or content_filter), so it is
    safe to show to users and write to logs."""


def completion_url(settings: Settings) -> str:
    endpoint = settings.llm_endpoint.rstrip("/")
    if endpoint.endswith(("/chat/completions", "/responses")):
        return endpoint
    if endpoint.endswith(("/openai/v1", "/models")):
        return endpoint + "/chat/completions"
    suffix = "/openai/v1/chat/completions" if settings.llm_api_style == "openai_v1" else "/models/chat/completions"
    return endpoint + suffix


async def complete_json(settings: Settings, system_prompt: str, user_content: str, *,
                        timeout_seconds: float,
                        transport: httpx.AsyncBaseTransport | None = None) -> str:
    params = {}
    if settings.llm_api_version:
        params["api-version"] = settings.llm_api_version
    elif settings.llm_api_style == "inference":
        params["api-version"] = "2024-05-01-preview"
    url = completion_url(settings)
    uses_responses = url.endswith("/responses")
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]
    if uses_responses:
        payload = {
            "model": settings.llm_model,
            "input": messages,
            "text": {"format": {"type": "json_object"}},
            "store": False,
        }
    else:
        payload = {
            "model": settings.llm_model,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
    headers = await model_headers(settings.llm_auth_mode, settings.llm_api_key)
    async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=False,
                                 trust_env=False, transport=transport) as client:
        response = await client.post(
            url, params=params, headers=headers, json=payload,
        )
        response.raise_for_status()
        body = response.json()
        if uses_responses:
            content = responses_text(body)
        else:
            choice = body["choices"][0]
            message = choice["message"]
            if message.get("refusal"):
                raise ModelResponseError("The model refused to answer")
            if choice.get("finish_reason") != "stop":
                raise ModelResponseError(f"The model stopped early (finish_reason={_code(choice.get('finish_reason'))})")
            content = message["content"]
        if not isinstance(content, str) or not content.strip():
            raise ModelResponseError("The model returned no text")
        return content


def responses_text(body: dict) -> str:
    """Extract completed assistant text, ignoring reasoning and rejecting refusals."""
    if body.get("error"):
        raise ModelResponseError(f"The model call failed (code={_code((body.get('error') or {}).get('code'))})")
    if body.get("status") != "completed":
        reason = (body.get("incomplete_details") or {}).get("reason")
        raise ModelResponseError(f"The model did not finish (status={_code(body.get('status'))}, reason={_code(reason)})")
    chunks = []
    for item in body["output"]:
        if item.get("type") != "message":
            continue
        if item.get("role") != "assistant" or item.get("status") != "completed":
            raise ModelResponseError("The model's message was incomplete")
        for part in item["content"]:
            if part.get("type") == "refusal":
                raise ModelResponseError("The model refused to answer")
            if part.get("type") == "output_text":
                text = part["text"]
                if not isinstance(text, str):
                    raise ModelResponseError("The model returned text in an unexpected form")
                chunks.append(text)
    return "".join(chunks)


def _code(value) -> str:
    """Azure's short reason codes only (letters, digits, _ and -); anything else is not shown."""
    text = str(value) if value is not None else "none"
    return text[:40] if all(ch.isalnum() or ch in "_-" for ch in text) else "unknown"
