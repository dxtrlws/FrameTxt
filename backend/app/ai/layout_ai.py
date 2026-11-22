"""JSON helpers for model replies, and the AI model "Test" button.

(The model used to pick the text spot here; since Nov 21, 2026 the built-in rules always do.)"""

from __future__ import annotations

import io
import json
import re

from PIL import Image, ImageDraw

from .providers import AIError, ModelConfig, ask_vision, timed

SYSTEM = (
    "You are the layout designer for FrameTxt, which adds an episode title to TV episode thumbnails. "
    "You look at the still and decide where the title block goes so it never covers a face, a person, "
    "or the main subject, and stays easy to read. Reply with a single JSON object and nothing else."
)


def _repair(cand: str) -> str:
    """Fix what models often get wrong in JSON: curly quotes, // comments, trailing commas."""
    cand = cand.replace("\u201c", '"').replace("\u201d", '"')
    out, in_str, i = [], False, 0
    while i < len(cand):  # drop // comments outside strings
        ch = cand[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < len(cand):
                out.append(cand[i + 1])
                i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            out.append(ch)
        elif cand.startswith("//", i):
            while i < len(cand) and cand[i] != "\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return re.sub(r",\s*([}\]])", r"\1", "".join(out))


def extract_json(text: str) -> dict:
    """First JSON object in the reply (models sometimes wrap it in prose or ``` fences, think
    out loud first, or leave a trailing comma)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [fenced.group(1)] if fenced else []
    depth, start = 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                candidates.append(text[start : i + 1])
                start = None
    for cand in candidates + [_repair(c) for c in candidates]:
        try:
            value = json.loads(cand)
            if isinstance(value, dict):
                return value
        except ValueError:
            continue
    raise AIError("The model's reply didn't contain valid JSON", "bad_reply")


def said(reply: str, limit: int = 160) -> str:
    """A short quote of a reply, for an error message."""
    text = " ".join(re.sub(r"<think>.*?</think>", "", reply or "", flags=re.S).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# -- "Test" button ------------------------------------------------------------------


def _test_image() -> bytes:
    img = Image.new("RGB", (512, 288), (40, 70, 200))
    ImageDraw.Draw(img).rectangle([0, 0, 255, 288], fill=(210, 40, 40))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


_REDS = ("red", "crimson", "scarlet", "maroon", "ruby", "cherry", "vermilion")


def test_model(cfg: ModelConfig) -> dict:
    """Checks the model can see an image and answer in JSON. Never raises.
    The reply (first 300 characters) is returned so a failure can be explained."""
    prompt = (
        "Look at the image: it is split into a left half and a right half of solid colour. "
        "Reply with JSON only, exactly in this shape: "
        '{"left_half_color": "<one colour word>", "zone": "bottom_left", "reason": "test"}'
    )
    result = {
        "ok": False, "reads_images": False, "valid_json": False, "seconds": None, "error": None, "kind": None, "reply": None,
        "asked": cfg.model,  # the model FrameTxt asked for
        "model": None,  # the model the server says answered
    }
    meta: dict = {}
    reply = ""
    try:
        reply, seconds = timed(ask_vision, cfg, _test_image(), SYSTEM, prompt, meta)
        result["model"] = meta.get("model")
        result["seconds"] = round(seconds, 1)
        result["reply"] = reply.strip()[:300]
        try:
            data = extract_json(reply)
        except AIError:
            data = {}
        result["valid_json"] = "zone" in data
        said = str(data.get("left_half_color", "")).lower() or reply.lower()
        result["reads_images"] = any(word in said for word in _REDS)
        result["ok"] = result["valid_json"] and result["reads_images"]
        if not reply.strip():
            result["error"] = "The model sent an empty reply."
        elif not result["reads_images"]:
            result["error"] = "The model answered but didn't see the red half of the test image, so it may not support images."
        elif not result["valid_json"]:
            result["error"] = "The model saw the image but didn't answer in the JSON format FrameTxt needs."
    except AIError as exc:
        result["error"] = str(exc)
        result["kind"] = exc.kind
    return result
