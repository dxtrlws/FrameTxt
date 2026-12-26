"""Send one image + instructions to a vision model and get its text reply back."""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import requests

OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com"
GOOGLE_URL = "https://generativelanguage.googleapis.com"

PROVIDERS = ("openai_compatible", "anthropic", "google")


class AIError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind  # unreachable / unauthorized / timeout / bad_request / not_found / error


@dataclass
class ModelConfig:
    provider: str
    model: str
    base_url: str | None = None
    api_key: str | None = None
    timeout: float = 60.0


def normalize_base_url(provider: str, base_url: str | None) -> str:
    if provider == "anthropic":
        return (base_url or ANTHROPIC_URL).rstrip("/")
    if provider == "google":
        return (base_url or GOOGLE_URL).rstrip("/")
    url = (base_url or OPENAI_URL).strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    # "http://192.168.1.20:11434" (Ollama) or ":1234" (LM Studio) -> add the OpenAI-compatible /v1 path.
    if urlparse(url).path in ("", "/"):
        url += "/v1"
    return url


def same_address(provider: str, base_url: str | None, other_provider: str, other_url: str | None) -> bool:
    """Whether a key saved for one goes to the same place at the other. Nowhere else gets a saved key."""
    return provider == other_provider and normalize_base_url(provider, base_url) == normalize_base_url(other_provider, other_url)


def _post(url: str, headers: dict, body: dict, timeout: float) -> dict:
    try:
        resp = requests.post(url, headers=headers, json=body, timeout=timeout, allow_redirects=False)
    except requests.Timeout as exc:
        raise AIError(f"The model didn't answer within {timeout:.0f} s", "timeout") from exc
    except requests.RequestException as exc:
        raise AIError(f"Can't reach the model server: {exc.__class__.__name__}", "unreachable") from exc
    return _check(resp)


def _get(url: str, headers: dict, timeout: float) -> dict:
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=False)
    except requests.RequestException as exc:
        raise AIError(f"Can't reach the model server: {exc.__class__.__name__}", "unreachable") from exc
    return _check(resp)


def _check(resp: requests.Response) -> dict:
    if 300 <= resp.status_code < 400:  # not followed: the key would go along to wherever it points
        raise AIError("The model server sends FrameTxt to another address. Enter that address instead.", "unreachable")
    if resp.status_code in (401, 403):
        raise AIError("The model server refused the API key", "unauthorized")
    if resp.status_code == 404:
        raise AIError("The model server says that model or address doesn't exist (404)", "not_found")
    if resp.status_code == 429:
        raise AIError("The model server is rate-limiting FrameTxt (429)", "rate_limited")
    if resp.status_code >= 400:
        detail = resp.text[:300].replace("\n", " ")
        raise AIError(f"The model server returned {resp.status_code}: {detail}", "bad_request" if resp.status_code < 500 else "error")
    try:
        return resp.json()
    except ValueError as exc:
        raise AIError("The model server sent something that isn't JSON") from exc


def _openai_text(data: dict) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError("Unexpected reply shape from the model server") from exc
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def _first(items) -> dict:
    return items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}


def _answered_by(data: dict) -> str | None:
    """The model the server says actually answered (it can differ from the one asked for:
    an alias resolves to a dated version, or a proxy swaps models)."""
    value = data.get("model") or data.get("modelVersion")
    return str(value) if value else None


def ask_vision(cfg: ModelConfig, image_jpeg: bytes, system: str, prompt: str, meta: dict | None = None) -> str:
    """The model's text reply to `prompt` about the image. Pass `meta` (a dict) to get
    `meta["model"]`: the model the server says answered."""
    if meta is None:
        meta = {}
    b64 = base64.b64encode(image_jpeg).decode()
    base = normalize_base_url(cfg.provider, cfg.base_url)
    if cfg.provider == "openai_compatible":
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        body = {
            "model": cfg.model,
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                },
            ],
        }
        data = _post(f"{base}/chat/completions", headers, body, cfg.timeout)
        meta["model"] = _answered_by(data)
        meta["cut_off"] = _first(data.get("choices")).get("finish_reason") == "length"
        return _openai_text(data)
    if cfg.provider == "anthropic":
        headers = {"x-api-key": cfg.api_key or "", "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
        body = {
            "model": cfg.model,
            "max_tokens": 1500,
            "system": system,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }
        data = _post(f"{base}/v1/messages", headers, body, cfg.timeout)
        meta["model"] = _answered_by(data)
        meta["cut_off"] = data.get("stop_reason") == "max_tokens"
        return "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")
    if cfg.provider == "google":
        headers = {"x-goog-api-key": cfg.api_key or "", "Content-Type": "application/json"}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": "image/jpeg", "data": b64}}, {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        data = _post(f"{base}/v1beta/models/{quote(cfg.model, safe='')}:generateContent", headers, body, cfg.timeout)
        meta["model"] = _answered_by(data)
        meta["cut_off"] = _first(data.get("candidates")).get("finishReason") == "MAX_TOKENS"
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIError("The model returned no answer (it may have been blocked)") from exc
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))
    raise AIError(f"Unknown provider {cfg.provider!r}", "bad_request")


def list_models(cfg: ModelConfig) -> list[str]:
    base = normalize_base_url(cfg.provider, cfg.base_url)
    if cfg.provider == "openai_compatible":
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        data = _get(f"{base}/models", headers, 15)
        return sorted(m["id"] for m in data.get("data") or [] if m.get("id"))
    if cfg.provider == "anthropic":
        # The list comes in pages (20 by default): ask for all of them at once.
        data = _get(f"{base}/v1/models?limit=1000", {"x-api-key": cfg.api_key or "", "anthropic-version": "2023-06-01"}, 15)
        return [m["id"] for m in data.get("data") or [] if m.get("id")]
    if cfg.provider == "google":
        data = _get(f"{base}/v1beta/models?pageSize=1000", {"x-goog-api-key": cfg.api_key or ""}, 15)
        return sorted(
            m["name"].removeprefix("models/")
            for m in data.get("models") or []
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        )
    raise AIError(f"Unknown provider {cfg.provider!r}", "bad_request")


def timed(fn, *args, **kwargs):
    start = time.monotonic()
    result = fn(*args, **kwargs)
    return result, time.monotonic() - start
