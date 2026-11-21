"""Ask the model where the title should go, and check its answer."""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from ..imaging.faces import Box
from ..imaging.render import cover, to_jpeg
from ..imaging.zones import ZONES, ZoneScore, zone_box
from .providers import AIError, ModelConfig, ask_vision, timed

SYSTEM = (
    "You are the layout designer for FrameTxt, which adds an episode title to TV episode thumbnails. "
    "You look at the still and decide where the title block goes so it never covers a face, a person, "
    "or the main subject, and stays easy to read. Reply with a single JSON object and nothing else."
)


@dataclass
class AIChoice:
    zone: str
    title_scale: float
    avoid: list[str] = field(default_factory=list)
    reason: str = ""


def extract_json(text: str) -> dict:
    """First JSON object in the reply (models sometimes wrap it in prose or ``` fences)."""
    text = text.strip()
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
    for cand in candidates:
        try:
            value = json.loads(cand)
            if isinstance(value, dict):
                return value
        except ValueError:
            continue
    raise AIError("The model's reply didn't contain valid JSON", "bad_reply")


def build_prompt(
    title: str,
    label: str,
    scores: dict[str, ZoneScore],
    faces: list[Box],
    block: tuple[float, float],
    readable: dict[str, bool] | None = None,
) -> str:
    lines = [
        f'Episode title: "{title}" (label above it: "{label}"). The image is 16:9.',
        "Choose where the title block goes. Allowed spots, as [x, y, width, height] fractions of the image:",
    ]
    for zone in ZONES:
        z = scores.get(zone)
        if z is None:
            continue
        b = zone_box(zone, *block)
        lines.append(
            f"- {zone}: [{b.x:.2f}, {b.y:.2f}, {b.w:.2f}, {b.h:.2f}], "
            f"{'free of detected faces' if z.eligible else 'OVERLAPS A DETECTED FACE'}, "
            f"busyness {z.busy:.2f}, brightness {z.brightness:.2f}"
            + ("" if readable is None or zone not in readable else (", title readable" if readable[zone] else ", title hard to read here"))
        )
    if faces:
        boxes = ", ".join(f"[{f.x:.2f}, {f.y:.2f}, {f.w:.2f}, {f.h:.2f}]" for f in faces)
        lines.append(f"Faces found by the detector: {boxes}.")
    else:
        lines.append("The face detector found no faces.")
    lines += [
        "The detector misses cartoon, animal, masked and turned-away faces, so check the picture yourself.",
        "Rules: never cover a face, a person's head or body, or the main subject; never put text at the top; "
        "prefer calm, darker areas where light text will read well.",
        'Reply exactly like: {"zone": "bottom_left", '
        '"avoid": ["spots that would cover something important"], "reason": "one short sentence"}',
    ]
    return "\n".join(lines)


def parse_choice(data: dict) -> AIChoice:
    zone = str(data.get("zone", "")).strip().lower().replace("-", "_").replace(" ", "_")
    if zone not in ZONES:
        raise AIError(f"The model picked an unknown spot: {data.get('zone')!r}", "bad_reply")
    try:
        scale = float(data.get("title_scale", 0.15))
    except (TypeError, ValueError):
        scale = 0.15
    avoid = [str(a).strip().lower().replace("-", "_").replace(" ", "_") for a in data.get("avoid") or [] if a]
    return AIChoice(
        zone=zone,
        title_scale=min(0.17, max(0.13, scale)),
        avoid=[a for a in avoid if a in ZONES],
        reason=str(data.get("reason", ""))[:300],
    )


def model_image(still: Image.Image, width: int = 1024) -> bytes:
    return to_jpeg(cover(still, (width, round(width * 9 / 16))), quality=85)


def choose_zone(
    cfg: ModelConfig,
    still: Image.Image,
    title: str,
    label: str,
    scores: dict[str, ZoneScore],
    faces: list[Box],
    block: tuple[float, float],
    readable: dict[str, bool] | None = None,
) -> AIChoice:
    reply = ask_vision(cfg, model_image(still), SYSTEM, build_prompt(title, label, scores, faces, block, readable))
    return parse_choice(extract_json(reply))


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
    result = {"ok": False, "reads_images": False, "valid_json": False, "seconds": None, "error": None, "kind": None, "reply": None}
    reply = ""
    try:
        reply, seconds = timed(ask_vision, cfg, _test_image(), SYSTEM, prompt)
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
