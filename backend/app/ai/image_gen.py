"""Ask an image model (OpenAI gpt-image or Google Gemini image) to draw a picture from
reference images and instructions. Used only for title art (see app/title_art.py)."""

from __future__ import annotations

import base64
from dataclasses import dataclass

import requests

from .providers import AIError, ModelConfig, _check, list_models, normalize_base_url

IMAGE_PROVIDERS = ("openai", "google")
DEFAULT_IMAGE_MODELS = {"openai": "gpt-image-1", "google": "gemini-2.5-flash-image"}


@dataclass
class ImageModelConfig:
    provider: str  # "openai" or "google"
    model: str
    api_key: str | None = None
    base_url: str | None = None
    quality: str = "medium"  # OpenAI only: low / medium / high
    timeout: float = 180.0

    @property
    def name(self) -> str:
        return f"{self.model} ({'OpenAI' if self.provider == 'openai' else 'Google'})"


def _send(method, url: str, timeout: float, **kw) -> dict:
    try:
        resp = method(url, timeout=timeout, **kw)
    except requests.Timeout as exc:
        raise AIError(f"The image model didn't answer within {timeout:.0f} s", "timeout") from exc
    except requests.RequestException as exc:
        raise AIError(f"Can't reach the image model: {exc.__class__.__name__}", "unreachable") from exc
    return _check(resp)


def generate_image(cfg: ImageModelConfig, prompt: str, refs: list[bytes], *, transparent: bool = True) -> bytes:
    """One generated image (PNG or JPEG bytes). `refs` are PNG/JPEG reference images."""
    if cfg.provider == "openai":
        base = normalize_base_url("openai_compatible", cfg.base_url)
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        data = {
            "model": cfg.model,
            "prompt": prompt,
            "n": "1",
            "size": "1536x1024",
            "quality": cfg.quality,
            "output_format": "png",
        }
        if transparent:
            data["background"] = "transparent"
        files = [("image[]", (f"ref{i}.png", ref, "image/png")) for i, ref in enumerate(refs)]
        reply = _send(requests.post, f"{base}/images/edits", cfg.timeout, headers=headers, data=data, files=files)
        try:
            return base64.b64decode(reply["data"][0]["b64_json"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIError("The image model returned no image") from exc
    if cfg.provider == "google":
        base = normalize_base_url("google", cfg.base_url)
        headers = {"x-goog-api-key": cfg.api_key or "", "Content-Type": "application/json"}
        parts: list[dict] = [{"inline_data": {"mime_type": "image/png", "data": base64.b64encode(r).decode()}} for r in refs]
        parts.append({"text": prompt})
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": "16:9"}},
        }
        reply = _send(requests.post, f"{base}/v1beta/models/{cfg.model}:generateContent", cfg.timeout, headers=headers, json=body)
        try:
            out_parts = reply["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIError("The image model returned no image (it may have been blocked)") from exc
        for p in out_parts:
            inline = p.get("inlineData") or p.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"])
        raise AIError("The image model answered with text instead of an image")
    raise AIError(f"Unknown image provider {cfg.provider!r}", "bad_request")


def check_image_model(cfg: ImageModelConfig) -> dict:
    """Free check: the key works and the model exists (no image is drawn)."""
    probe = "openai_compatible" if cfg.provider == "openai" else "google"
    names = list_models(ModelConfig(provider=probe, model=cfg.model, base_url=cfg.base_url, api_key=cfg.api_key))
    if cfg.model not in names:
        close = [n for n in names if "image" in n.lower()][:6]
        hint = f" Image models on this key: {', '.join(close)}." if close else ""
        raise AIError(f"{cfg.model} isn't available with this key.{hint}", "not_found")
    return {"ok": True, "message": f"{cfg.name} is ready."}
