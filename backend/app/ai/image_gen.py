"""Ask an image model to draw a picture. Used only for title art (see app/title_art.py).

Providers:
- "openai": OpenAI gpt-image (cloud). Takes the poster as a reference image; transparent background.
- "google": Gemini image models (cloud). Takes the poster as a reference image.
- "ollama": a local Ollama server with an image model (e.g. x/z-image-turbo, x/flux2-klein).
  Ollama's image generation is experimental and text-to-image only, so it can't see the poster:
  FrameTxt describes the logo in words first (see title_art.describe_logo).
- "openai_local": any local server with an OpenAI-style /v1/images/generations endpoint
  (LocalAI, ComfyUI or Stable Diffusion wrappers). Also text-to-image only.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

import requests

from .providers import AIError, ModelConfig, _check, list_models, normalize_base_url

IMAGE_PROVIDERS = ("openai", "google", "ollama", "openai_local")
LOCAL_PROVIDERS = ("ollama", "openai_local")
DEFAULT_IMAGE_MODELS = {
    "openai": "gpt-image-1",
    "google": "gemini-2.5-flash-image",
    "ollama": "x/z-image-turbo",
    "openai_local": "",
}
PROVIDER_NAMES = {"openai": "OpenAI", "google": "Google", "ollama": "Ollama", "openai_local": "local server"}


@dataclass
class ImageModelConfig:
    provider: str  # see IMAGE_PROVIDERS
    model: str
    api_key: str | None = None
    base_url: str | None = None
    quality: str = "medium"  # OpenAI only: low / medium / high
    timeout: float = 180.0

    @property
    def name(self) -> str:
        return f"{self.model} ({PROVIDER_NAMES.get(self.provider, self.provider)})"

    @property
    def is_local(self) -> bool:
        return self.provider in LOCAL_PROVIDERS

    @property
    def takes_references(self) -> bool:
        """Whether the model can be shown the poster (cloud models) or only read a description."""
        return not self.is_local


def ollama_base(base_url: str | None) -> str:
    url = (base_url or "http://localhost:11434").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url.removesuffix("/v1").removesuffix("/api")


def _send(method, url: str, timeout: float, **kw) -> requests.Response:
    try:
        return method(url, timeout=timeout, **kw)
    except requests.Timeout as exc:
        raise AIError(f"The image model didn't answer within {timeout:.0f} s", "timeout") from exc
    except requests.RequestException as exc:
        raise AIError(f"Can't reach the image model: {exc.__class__.__name__}", "unreachable") from exc


def _ollama_image(resp: requests.Response) -> bytes:
    """Ollama answers with one JSON object, or newline-delimited JSON when it streams anyway;
    the picture is a base64 PNG in `image` (or `images[0]`) on the last object that has one."""
    if resp.status_code >= 400:
        text = resp.text[:300].replace("\n", " ")
        if "not currently supported" in text or "does not support" in text:
            raise AIError(f"This Ollama version can't generate images with that model: {text}", "bad_request")
        _check(resp)
    found = None
    for line in resp.text.splitlines() or [resp.text]:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("error"):
            raise AIError(f"Ollama: {obj['error']}", "error")
        img = obj.get("image") or (obj.get("images") or [None])[0]
        if img:
            found = img
    if not found:
        raise AIError("Ollama answered without an image. Is it an image generation model (e.g. x/z-image-turbo)?")
    return base64.b64decode(found)


def generate_image(
    cfg: ImageModelConfig, prompt: str, refs: list[bytes], *, transparent: bool = True, seed: int | None = None
) -> bytes:
    """One generated image (PNG or JPEG bytes). `refs` are PNG/JPEG reference images (ignored by
    local models, which only take text). `seed` keeps a show's local art consistent."""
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
        if refs:
            # Copy the input images closely (keeps every episode's art like the sample). Not every
            # model takes this setting, so it's dropped if the API rejects it.
            data["input_fidelity"] = "high"
        files = [("image[]", (f"ref{i}.png", ref, "image/png")) for i, ref in enumerate(refs)]
        resp = _send(requests.post, f"{base}/images/edits", cfg.timeout, headers=headers, data=data, files=files)
        if resp.status_code == 400 and "input_fidelity" in resp.text:
            data.pop("input_fidelity")
            resp = _send(requests.post, f"{base}/images/edits", cfg.timeout, headers=headers, data=data, files=files)
        reply = _check(resp)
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
        reply = _check(_send(requests.post, f"{base}/v1beta/models/{cfg.model}:generateContent", cfg.timeout, headers=headers, json=body))
        try:
            out_parts = reply["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIError("The image model returned no image (it may have been blocked)") from exc
        for p in out_parts:
            inline = p.get("inlineData") or p.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"])
        raise AIError("The image model answered with text instead of an image")
    if cfg.provider == "ollama":
        body: dict = {"model": cfg.model, "prompt": prompt, "stream": False, "width": 1344, "height": 768}
        if seed is not None:
            body["options"] = {"seed": seed}
        url = f"{ollama_base(cfg.base_url)}/api/generate"
        if refs:  # image-editing models (e.g. FLUX.2 klein) can follow the show's sample
            try:
                return _ollama_image(_send(requests.post, url, cfg.timeout, json={**body, "images": [base64.b64encode(r).decode() for r in refs]}))
            except AIError as exc:
                if exc.kind in ("timeout", "unreachable", "unauthorized"):
                    raise
                # This model or Ollama version doesn't take an input image: text only.
        return _ollama_image(_send(requests.post, url, cfg.timeout, json=body))
    if cfg.provider == "openai_local":
        base = normalize_base_url("openai_compatible", cfg.base_url)
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        body = {"model": cfg.model, "prompt": prompt, "n": 1, "size": "1344x768", "response_format": "b64_json"}
        if seed is not None:
            body["seed"] = seed
        resp = None
        if refs:  # servers with /images/edits can follow the show's sample; others fall back to text only
            form = {k: str(v) for k, v in body.items()}
            files = [("image", ("ref0.png", refs[0], "image/png"))]
            resp = _send(requests.post, f"{base}/images/edits", cfg.timeout, headers=headers, data=form, files=files)
            if resp.status_code in (400, 404, 405, 415, 422, 501):
                resp = None
        if resp is None:
            resp = _send(requests.post, f"{base}/images/generations", cfg.timeout, headers=headers, json=body)
        reply = _check(resp)
        try:
            item = reply["data"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIError("The local server returned no image") from exc
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        if item.get("url"):
            resp = _send(requests.get, item["url"], cfg.timeout)
            if resp.status_code < 400:
                return resp.content
        raise AIError("The local server returned no image")
    raise AIError(f"Unknown image provider {cfg.provider!r}", "bad_request")


def check_image_model(cfg: ImageModelConfig) -> dict:
    """Free check: the server answers, the key works and the model exists (nothing is drawn)."""
    if cfg.provider == "ollama":
        resp = _send(requests.get, f"{ollama_base(cfg.base_url)}/api/tags", 15)
        names = [m.get("name", "") for m in _check(resp).get("models") or []]
        if cfg.model not in names and f"{cfg.model}:latest" not in names:
            close = [n for n in names if any(k in n.lower() for k in ("image", "flux", "z-image", "sd"))][:6]
            hint = f" Image models on this server: {', '.join(close)}." if close else " Run `ollama pull x/z-image-turbo` first."
            raise AIError(f"Ollama doesn't have {cfg.model}.{hint}", "not_found")
        return {"ok": True, "message": f"{cfg.name} is ready. Ollama's image generation is experimental; draw a sample to be sure."}
    probe = "google" if cfg.provider == "google" else "openai_compatible"
    names = list_models(ModelConfig(provider=probe, model=cfg.model, base_url=cfg.base_url, api_key=cfg.api_key))
    if cfg.model not in names:
        close = [n for n in names if "image" in n.lower()][:6]
        hint = f" Image models available: {', '.join(close)}." if close else ""
        raise AIError(f"{cfg.model} isn't available here.{hint}", "not_found")
    return {"ok": True, "message": f"{cfg.name} is ready."}
