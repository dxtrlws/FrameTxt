"""Title art: cutting out the lettering, the spelling check and retry, the art layer, and the
Title style flow end to end (sample -> use for all episodes -> drawn in the queue)."""

import base64
import io
import json
import re

import pytest
from fakehttp import FakeHTTP
from PIL import Image, ImageDraw

from app import title_art
from app.ai.image_gen import ImageModelConfig
from app.ai.providers import ModelConfig
from app.fonts import FontRegistry
from app.imaging import layout, render


def _art_png(text: str = "Pilot", transparent: bool = False, bg=(0, 255, 0)) -> bytes:
    """What an image model might send back: big gold letters on green, or on transparency."""
    img = Image.new("RGBA", (1536, 1024), (0, 0, 0, 0) if transparent else (*bg, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((300, 400, 1200, 620), fill=(212, 175, 55, 255))  # stands in for the lettering
    d.rectangle((310, 410, 400, 610), fill=(120, 90, 20, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def test_cut_out_keys_out_a_flat_background():
    art = title_art.cut_out(_art_png())
    assert art.mode == "RGBA"
    assert 890 <= art.width <= 925 and 210 <= art.height <= 240  # trimmed to the lettering
    a = art.getchannel("A")
    assert a.getpixel((0, 0)) == 0 and a.getpixel((art.width // 2, art.height // 2)) == 255
    r, g, b, _ = art.getpixel((art.width // 2, art.height // 2))
    assert (r, g, b) == (212, 175, 55)


def test_cut_out_keeps_real_transparency():
    art = title_art.cut_out(_art_png(transparent=True))
    assert art.getchannel("A").getpixel((0, 0)) == 0 and art.width < 1000


def test_cut_out_rejects_empty_or_unkeyed_images():
    blank = io.BytesIO()
    Image.new("RGB", (800, 400), (0, 255, 0)).save(blank, "PNG")
    with pytest.raises(title_art.TitleArtError) as exc:
        title_art.cut_out(blank.getvalue())
    assert exc.value.kind == "art_empty"


def test_key_colour_avoids_green_lettering():
    assert title_art.pick_key_hex("#F5F1E8") == "#00FF00"
    assert title_art.pick_key_hex("#20C040") == "#FF00FF"


def test_prompt_spells_the_title_and_asks_for_the_logo_style():
    p = title_art.build_prompt("Pilot", "Cupertino", has_sample=True, transparent=False, key_hex="#00FF00")
    assert "P i l o t" in p and "Photoshop" in p and "#00FF00" in p and "approved title art" in p


def _image_routes(texts: list[str], reads: list[str]):
    """Fake OpenAI: images/edits returns art; chat/completions reads the art back in turn."""
    seen = iter(reads)

    def edits(r):
        texts.append(r["raw"].decode("latin-1"))
        return 200, {"data": [{"b64_json": base64.b64encode(_art_png(transparent=True)).decode()}]}

    def chat(r):
        return 200, {"choices": [{"message": {"content": json.dumps({"text": next(seen)})}}]}

    return {("POST", "/v1/images/edits"): edits, ("POST", "/v1/chat/completions"): chat}


def test_draw_retries_a_misspelt_title_once():
    sent: list[str] = []
    poster = Image.new("RGB", (400, 600), (30, 30, 60))
    with FakeHTTP(_image_routes(sent, ["Pilor", "Pilot"])) as srv:
        cfg = ImageModelConfig(provider="openai", model="gpt-image-1", api_key="sk-test", base_url=srv.url)
        check = ModelConfig(provider="openai_compatible", model="llava", base_url=srv.url)
        drawn = title_art.draw(cfg, text="Pilot", show_title="Cupertino", posters=[poster], check=check)
    assert drawn.tries == 2 and drawn.flags == [] and drawn.read_back == "Pilot"
    assert len(sent) == 2 and "P i l o t" in sent[0] and 'name="background"' in sent[0]


def test_draw_gives_up_after_two_misspellings():
    poster = Image.new("RGB", (400, 600), (30, 30, 60))
    with FakeHTTP(_image_routes([], ["Pilor", "Pliot"])) as srv:
        cfg = ImageModelConfig(provider="openai", model="gpt-image-1", api_key="sk-test", base_url=srv.url)
        check = ModelConfig(provider="openai_compatible", model="llava", base_url=srv.url)
        with pytest.raises(title_art.TitleArtError) as exc:
            title_art.draw(cfg, text="Pilot", show_title="Cupertino", posters=[poster], check=check)
    assert exc.value.kind == "misspelt"


def test_draw_with_google_keys_out_the_background():
    def gen(r):
        assert r["body"]["generationConfig"]["responseModalities"] == ["TEXT", "IMAGE"]
        data = base64.b64encode(_art_png()).decode()
        return 200, {"candidates": [{"content": {"parts": [{"text": "here"}, {"inlineData": {"mimeType": "image/png", "data": data}}]}}]}

    poster = Image.new("RGB", (400, 600), (30, 30, 60))
    with FakeHTTP({("POST", "/v1beta/models/gemini-2.5-flash-image:generateContent"): gen}) as srv:
        cfg = ImageModelConfig(provider="google", model="gemini-2.5-flash-image", api_key="g-test", base_url=srv.url)
        drawn = title_art.draw(cfg, text="Pilot", show_title="Cupertino", posters=[poster])
    assert drawn.flags == ["title_art_unchecked"]
    assert drawn.art.getchannel("A").getpixel((0, 0)) == 0


def test_art_layer_replaces_the_typed_title():
    fonts = FontRegistry()
    still = Image.new("RGB", (1920, 1080), (40, 60, 80))
    art = title_art.cut_out(_art_png(transparent=True))
    theme = layout.Theme(title_font="Gelasio", title_color="#F5F1E8", label_font="Inter")
    res = layout.build(still, title="Pilot", label="S01 · E01", zone="bottom_left", theme=theme, fonts=fonts, art=art, art_asset_id=7)
    by_id = {ly["id"]: ly for ly in res.doc["layers"]}
    assert res.doc["layers"][3]["id"] == "title" and by_id["title"]["hidden"] is True
    a = by_id["title_art"]
    assert a["type"] == "art" and a["asset_id"] == 7 and a["w"] <= layout.WIDE_MAX_WIDTH + 1e-6
    assert a["x"] == pytest.approx(0.05, abs=1e-3) and a["y"] + a["h"] <= 0.951  # inside the safe margin
    assert by_id["label"]["y"] < a["y"]  # the S/E line sits above the art

    out = render.render(res.doc, still, fonts, load_art=lambda _id: art)
    cx, cy = int((a["x"] + a["w"] / 2) * 1920), int((a["y"] + a["h"] / 2) * 1080)
    assert out.getpixel((cx, cy)) == (212, 175, 55)
    # Without the art file the card falls back to the typed title (never blank).
    fallback = render.render(res.doc, still, fonts, load_art=None)
    assert fallback.getpixel((cx, cy)) != (212, 175, 55)
    assert fallback.tobytes() != render.cover(still).tobytes()


def test_art_width_follows_the_title_rule():
    """Like a typed title: art that fits 40% keeps its size, wider art keeps the show's size up to
    50%, and only art wider than 50% is scaled down to 50%."""
    W, H = layout.CANVAS
    h_one_line = layout.TITLE_SCALE * H * 1.15  # wide art (aspect >= 2.6) is one line tall

    narrow = Image.new("RGBA", (300, 100))  # 3:1 -> about 0.27 of the width
    w, h = layout.art_size(narrow)
    assert w / W < layout.MAX_WIDTH and h == pytest.approx(h_one_line)

    mid = Image.new("RGBA", (450, 100))  # 4.5:1 -> about 0.42: the show's size, past 40%
    w, h = layout.art_size(mid)
    assert layout.MAX_WIDTH < w / W <= layout.WIDE_MAX_WIDTH and h == pytest.approx(h_one_line)

    wide = Image.new("RGBA", (800, 100))  # 8:1 -> too wide even for 50%: scaled down to 50%
    w, h = layout.art_size(wide)
    assert w / W == pytest.approx(layout.WIDE_MAX_WIDTH) and h < h_one_line

    theme = layout.Theme(title_font="Gelasio", title_color="#F5F1E8", label_font="Inter")
    bw, _ = layout.measure("x", "S01 · E01", theme, FontRegistry(), art=mid)
    assert layout.MAX_WIDTH < bw <= layout.WIDE_MAX_WIDTH
    bw, _ = layout.measure("x", "S01 · E01", theme, FontRegistry(), art=narrow)
    assert bw <= layout.MAX_WIDTH


# -- end to end ----------------------------------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def test_title_art_from_the_title_style_window(client, fake_plex):
    from fakeplex import TOKEN

    from app import worker

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    harbor = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    url = f"/api/shows/{harbor['id']}/style"

    drawn: list[str] = []
    labels: list[str] = []

    def edits(r):
        drawn.append(re.search(rb'episode title "([^"]+)"', r["raw"]).group(1).decode())
        labels.append(re.search(rb'season/episode line "([^"]+)"', r["raw"]).group(1).decode("utf-8"))
        return 200, {"data": [{"b64_json": base64.b64encode(_art_png(transparent=True)).decode()}]}

    def chat(r):
        text = r["body"]["messages"][1]["content"][0]["text"]
        if "left_half_color" in text:  # the AI model's image test
            return 200, {"choices": [{"message": {"content": '{"left_half_color": "red"}'}}]}
        if "What words are written" in text:
            return 200, {"choices": [{"message": {"content": json.dumps({"text": f"{labels[-1]} {drawn[-1]}"})}}]}
        return 200, {"choices": [{"message": {"content": '{"zone": "bottom_left", "avoid": [], "reason": "calm"}'}}]}

    routes = {
        ("POST", "/v1/images/edits"): edits,
        ("POST", "/v1/chat/completions"): chat,
        ("GET", "/v1/models"): lambda r: (200, {"data": [{"id": "gpt-image-1"}, {"id": "llava"}]}),
    }
    with FakeHTTP(routes) as srv:
        assert client.get(url).json()["art"]["image_model"] is None
        assert client.post(url + "/art/sample").status_code == 409  # no image model yet

        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": srv.url})
        saved = client.put("/api/settings/image-model", json={"provider": "openai", "model": "", "base_url": srv.url, "api_key": "sk-test"}).json()
        assert saved["test"]["ok"] and saved["model"] == "gpt-image-1"
        assert client.get("/api/settings/capabilities").json()["image_model"] == "gpt-image-1 (OpenAI)"

        # Laying out never draws art, even with an image model saved.
        client.post(f"/api/shows/{harbor['id']}/layout", json={})
        while worker.process_one():
            pass
        assert drawn == []

        sample = client.post(url + "/art/sample").json()
        assert sample["checked"] and sample["tries"] == 1 and sample["preview"]["url"]
        assert client.get(sample["art"]["pending"]["url"]).headers["content-type"] == "image/png"
        assert len(drawn) == 1

        style = client.get(url).json()["style"]
        r = client.put(url, json={"style": style, "apply": True, "art": True}).json()
        assert r["art"]["on"] and r["queued"]["queued"] == 2
        while worker.process_one():
            pass

    assert sorted(drawn[1:]) == ["Driftwood", "Low Tide"]  # one image request per episode
    eps = client.get(f"/api/shows/{harbor['id']}").json()["seasons"][0]["episodes"]
    card = client.get(f"/api/cards/{next(e for e in eps if e['card_id'])['card_id']}").json()["version"]
    art_layer = next(ly for ly in card["layers"]["layers"] if ly["type"] == "art")
    assert r["art"]["sample_url"] == f"/api/title-art/{art_layer['sample_asset_id']}"
    assert card["layers"]["layers"][3]["hidden"] is True
    # The S/E line is drawn into the art in the same style; the typed one is hidden.
    assert art_layer["label"] in ("S01 · E01", "S01 · E02") and card["layers"]["layers"][2]["hidden"] is True
    assert not any(f.startswith("title_art_") for f in card["flags"])
    assert client.get(url).json()["art"]["missing"] == 0

    # Laying out again (no image model call) reuses each episode's art.
    count = len(drawn)
    client.post(f"/api/shows/{harbor['id']}/layout", json={"force": True})
    while worker.process_one():
        pass
    assert len(drawn) == count
    card = client.get(f"/api/cards/{next(e for e in eps if e['card_id'])['card_id']}").json()["version"]
    assert any(ly["type"] == "art" for ly in card["layers"]["layers"])

    # "Redraw every episode from this sample" draws them all again, even with matching art.
    # (A new fake server: the AI model's old address is gone, so placement falls back to rules.)
    with FakeHTTP(routes) as srv2:
        client.put("/api/settings/image-model", json={"provider": "openai", "model": "", "base_url": srv2.url, "api_key": "sk-test"})
        before = len(drawn)
        assert client.post(url + "/art/draw", json={"all": True}).json()["queued"] == 2
        while worker.process_one():
            pass
    assert len(drawn) == before + 2

    # Back to the typed title.
    r = client.put(url, json={"style": style, "apply": True, "art": False}).json()
    assert not r["art"]["on"]


# -- local image models (Ollama, OpenAI-style local servers) ----------------------------


def test_ollama_draws_from_a_description_with_a_fixed_seed():
    bodies: list[dict] = []

    def gen(r):
        bodies.append(r["body"])
        img = base64.b64encode(_art_png()).decode()
        # Ollama may stream newline-delimited JSON even when asked not to.
        return 200, (json.dumps({"done": False}) + "\n" + json.dumps({"image": img, "done": True}) + "\n").encode()

    with FakeHTTP({("POST", "/api/generate"): gen}) as srv:
        cfg = ImageModelConfig(provider="ollama", model="x/z-image-turbo", base_url=srv.url)
        assert not cfg.takes_references
        with pytest.raises(title_art.TitleArtError):  # local models need the logo described in words
            title_art.draw(cfg, text="Pilot", show_title="Cupertino", posters=[])
        drawn = title_art.draw(
            cfg, text="Pilot", show_title="Cupertino", posters=[], description="Wide white capitals, thin serifs.", seed=42
        )
    assert drawn.art.getchannel("A").getpixel((0, 0)) == 0
    body = bodies[0]
    assert body["model"] == "x/z-image-turbo" and body["stream"] is False and body["options"]["seed"] == 42
    assert "Wide white capitals" in body["prompt"] and "P i l o t" in body["prompt"] and "images" not in body


def test_openai_style_local_server_uses_images_generations():
    def gen(r):
        assert r["body"]["response_format"] == "b64_json" and "Gold" in r["body"]["prompt"]
        return 200, {"data": [{"b64_json": base64.b64encode(_art_png()).decode()}]}

    with FakeHTTP({("POST", "/v1/images/generations"): gen}) as srv:
        cfg = ImageModelConfig(provider="openai_local", model="flux", base_url=srv.url)
        drawn = title_art.draw(cfg, text="Pilot", show_title="Cupertino", posters=[], description="Gold metal letters.")
    assert drawn.art.mode == "RGBA"


def test_describe_logo_uses_the_ai_model_or_the_saved_style():
    poster = Image.new("RGB", (400, 600), (30, 30, 60))
    reply = "Tall condensed white capitals with wide letter spacing and a faint blue glow, no outline."
    with FakeHTTP({("POST", "/v1/chat/completions"): lambda r: (200, {"choices": [{"message": {"content": reply}}]})}) as srv:
        check = ModelConfig(provider="openai_compatible", model="llava", base_url=srv.url)
        assert title_art.describe_logo(check, [poster]) == reply
    fallback = title_art.describe_logo(None, [poster], {"title_font": "Anton", "title_case": "upper", "title_color": "#B5121B", "effect": "glow"})
    assert "Anton" in fallback and "#B5121B" in fallback and "capital" in fallback


def test_ollama_image_model_settings(client, fake_plex):
    with FakeHTTP({("GET", "/api/tags"): lambda r: (200, {"models": [{"name": "x/z-image-turbo:latest"}, {"name": "llava:7b"}]})}) as srv:
        r = client.put("/api/settings/image-model", json={"provider": "ollama", "model": "", "base_url": srv.url})
        assert r.status_code == 200
        saved = r.json()
        assert saved["test"]["ok"] and saved["local"] and saved["model"] == "x/z-image-turbo"
        assert client.get("/api/settings/capabilities").json()["image_model"] == "x/z-image-turbo (Ollama)"
        bad = client.put("/api/settings/image-model", json={"provider": "ollama", "model": "nope", "base_url": srv.url}).json()
        assert not bad["test"]["ok"] and "x/z-image-turbo" in bad["test"]["message"]
    # An OpenAI-style local server needs an address and a model name.
    assert client.put("/api/settings/image-model", json={"provider": "openai_local", "model": "flux"}).status_code == 400


def test_local_title_art_end_to_end(client, fake_plex):
    from fakeplex import TOKEN

    from app import worker

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    harbor = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    url = f"/api/shows/{harbor['id']}/style"
    prompts: list[str] = []
    description = "Thin elegant teal serif capitals with generous spacing and a soft glow."

    def gen(r):
        prompts.append(r["body"]["prompt"])
        return 200, {"image": base64.b64encode(_art_png()).decode(), "done": True}

    def chat(r):
        text = r["body"]["messages"][1]["content"][0]["text"]
        if "left_half_color" in text:
            return 200, {"choices": [{"message": {"content": '{"left_half_color": "red"}'}}]}
        if "TITLE LOGO" in text:
            return 200, {"choices": [{"message": {"content": description}}]}
        if "What words are written" in text:
            word = re.search(r'the words "([^"]+)"', prompts[-1]).group(1)
            small = re.search(r'small line "([^"]+)"', prompts[-1]).group(1)
            return 200, {"choices": [{"message": {"content": json.dumps({"text": f"{word} {small}"})}}]}
        return 200, {"choices": [{"message": {"content": '{"zone": "bottom_right", "avoid": [], "reason": "calm"}'}}]}

    routes = {
        ("POST", "/api/generate"): gen,
        ("GET", "/api/tags"): lambda r: (200, {"models": [{"name": "x/z-image-turbo:latest"}]}),
        ("POST", "/v1/chat/completions"): chat,
    }
    with FakeHTTP(routes) as srv:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": srv.url})
        assert client.put("/api/settings/image-model", json={"provider": "ollama", "model": "", "base_url": srv.url}).json()["test"]["ok"]
        sample = client.post(url + "/art/sample").json()
        assert sample["art"]["local"] and sample["art"]["description"] == description
        style = client.get(url).json()["style"]
        r = client.put(url, json={"style": style, "apply": True, "art": True}).json()
        while worker.process_one():
            pass
    assert len(prompts) == 3 and all(description in p for p in prompts)  # sample + two episodes
    assert client.get(url).json()["art"]["missing"] == 0 and r["art"]["description"] == description


# -- keeping a show's art consistent ---------------------------------------------------


def test_episodes_edit_the_approved_sample():
    sent: list[bytes] = []

    def edits(r):
        sent.append(r["raw"])
        if b'name="input_fidelity"' in r["raw"] and len(sent) == 1:
            return 400, {"error": {"message": "Unknown parameter: 'input_fidelity'."}}  # older models
        return 200, {"data": [{"b64_json": base64.b64encode(_art_png(transparent=True)).decode()}]}

    poster = Image.new("RGB", (400, 600), (30, 30, 60))
    sample = title_art.cut_out(_art_png(transparent=True))
    with FakeHTTP({("POST", "/v1/images/edits"): edits}) as srv:
        cfg = ImageModelConfig(provider="openai", model="gpt-image-1", api_key="sk-test", base_url=srv.url)
        title_art.draw(cfg, text="Driftwood", show_title="Harbor Lights", posters=[poster, poster], sample=sample, sample_text="Low Tide")
    assert len(sent) == 2 and b'name="input_fidelity"' not in sent[1]  # retried without the setting
    raw = sent[1].decode("latin-1")
    assert 'Image 1 is the approved title art' in raw and 'it reads "Low Tide"' in raw and "Edit it" in raw
    assert "season" not in raw.split("Spell it", 1)[0]
    assert raw.index('filename="ref0.png"') < raw.index('filename="ref1.png"')
    # The sample goes first: its PNG is the same size as the cut-out sample, not the 1400 px poster sheet.
    first = raw.split('filename="ref0.png"', 1)[1]
    assert "IHDR" in first[:200]
    w = int.from_bytes(first.encode("latin-1")[first.encode("latin-1").index(b"IHDR") + 4:][:4], "big")
    assert w == sample.width


def test_only_the_show_poster_is_used_so_every_season_matches():
    from types import SimpleNamespace

    from app import style_auto

    buf = io.BytesIO()
    Image.new("RGB", (60, 90), (200, 10, 10)).save(buf, "JPEG")
    calls: list[str] = []

    class Client:
        def season_posters(self, key):
            calls.append("seasons")
            return {1: "/s1.jpg", 3: "/s3.jpg"}

        def image(self, path, w, h):
            calls.append(path)
            return SimpleNamespace(content=buf.getvalue())

    with_poster = SimpleNamespace(poster_path="/show.jpg", rating_key="1", title="Show")
    assert len(style_auto.posters(with_poster, Client())) == 1 and calls == ["/show.jpg"]
    calls.clear()
    no_poster = SimpleNamespace(poster_path=None, rating_key="1", title="Show")
    assert len(style_auto.posters(no_poster, Client())) == 1 and calls == ["seasons", "/s3.jpg"]
    p = title_art.build_prompt("Pilot", "Cupertino", has_sample=False, transparent=True, key_hex="#00FF00", n_posters=1)
    assert "the show's poster" in p and "season" not in p


def test_local_servers_get_the_sample_too_and_fall_back_to_text():
    sample = title_art.cut_out(_art_png(transparent=True))
    seen: list[dict] = []

    def gen(r):
        seen.append(r["body"])
        if "images" in r["body"]:
            return 400, {"error": "this model does not support image input"}
        return 200, {"image": base64.b64encode(_art_png()).decode()}

    with FakeHTTP({("POST", "/api/generate"): gen}) as srv:
        cfg = ImageModelConfig(provider="ollama", model="x/flux2-klein", base_url=srv.url)
        title_art.draw(cfg, text="Driftwood", show_title="Harbor", posters=[], sample=sample, description="Gold caps.", seed=5)
    assert len(seen) == 2 and seen[0]["images"] and "images" not in seen[1]
    assert seen[0]["prompt"].startswith("Edit the input image") and seen[0]["options"]["seed"] == seen[1]["options"]["seed"] == 5

    paths: list[str] = []

    def edits(r):
        paths.append("edits")
        return 404, {"error": "no route"}

    def generations(r):
        paths.append("generations")
        return 200, {"data": [{"b64_json": base64.b64encode(_art_png()).decode()}]}

    with FakeHTTP({("POST", "/v1/images/edits"): edits, ("POST", "/v1/images/generations"): generations}) as srv:
        cfg = ImageModelConfig(provider="openai_local", model="flux", base_url=srv.url)
        title_art.draw(cfg, text="Driftwood", show_title="Harbor", posters=[], sample=sample, description="Gold caps.")
    assert paths == ["edits", "generations"]

    with FakeHTTP({("POST", "/v1/images/edits"): lambda r: (200, {"data": [{"b64_json": base64.b64encode(_art_png()).decode()}]})}) as srv:
        cfg = ImageModelConfig(provider="openai_local", model="flux", base_url=srv.url)
        title_art.draw(cfg, text="Driftwood", show_title="Harbor", posters=[], sample=sample, description="Gold caps.")
        assert b'name="image"; filename="ref0.png"' in srv.requests[0]["raw"]



# -- the S/E line drawn into the art ----------------------------------------------------


def test_prompts_ask_for_the_season_episode_line_in_the_same_style():
    p = title_art.build_prompt("Pilot", "Ahsoka", False, True, "#00FF00", label="S01 · E01", label_position="below")
    assert '"S01 · E01" below the title' in p and "same style family" in p and "S 0 1" in p
    e = title_art.build_prompt("Part Two", "Ahsoka", True, True, "#00FF00", sample_text="Pilot", label="S01 · E02", sample_label="S01 · E01")
    assert 'it reads "S01 · E01 / Pilot"' in e and 'season/episode line "S01 · E02"' in e and "small season/episode line" in e
    plain = title_art.build_prompt("Part Two", "Ahsoka", True, True, "#00FF00", sample_text="Pilot")
    assert "season/episode" not in plain
    local = title_art.build_local_prompt("Pilot", "Gold caps.", "#00FF00", label="S01 · E01")
    assert 'small line "S01 · E01" above it' in local


def test_spelling_check_needs_the_season_episode_line_too():
    assert title_art.spelled_right("S01 · E01 PART ONE: MASTER AND APPRENTICE", "Part One: Master and Apprentice", "S01 · E01")
    assert title_art.spelled_right("Pilot S01 E01", "Pilot", "S01 · E01")  # read below the title
    assert not title_art.spelled_right("Pilot", "Pilot", "S01 · E01")  # the S/E line is missing
    assert not title_art.spelled_right("S01 E02 Pilot", "Pilot", "S01 · E01")


def test_art_with_the_season_episode_line_fills_the_text_block():
    fonts = FontRegistry()
    still = Image.new("RGB", (1920, 1080), (40, 60, 80))
    art = title_art.cut_out(_art_png(transparent=True))
    theme = layout.Theme(title_font="Gelasio", title_color="#F5F1E8", label_font="Inter")
    res = layout.build(still, title="Pilot", label="S01 · E01", zone="bottom_right", theme=theme, fonts=fonts, art=art, art_label=True)
    by_id = {ly["id"]: ly for ly in res.doc["layers"]}
    a = by_id["title_art"]
    assert by_id["label"]["hidden"] is True and by_id["title"]["hidden"] is True and a["label"] == "S01 · E01"
    assert a["x"] + a["w"] == pytest.approx(0.95, abs=1e-3) and a["y"] + a["h"] == pytest.approx(0.95, abs=2e-3)
    assert res.block.h == pytest.approx(a["h"], abs=1e-3)  # no room kept for a typed S/E line
    plain = layout.build(still, title="Pilot", label="S01 · E01", zone="bottom_right", theme=theme, fonts=fonts, art=art)
    assert plain.doc["layers"][2].get("hidden") is not True

    # If the art file is missing, the typed S/E line and title both come back.
    base = render.render(res.doc, still, fonts, load_art=None)
    no_label = dict(res.doc, layers=[ly for ly in res.doc["layers"] if ly["id"] != "label"])
    assert base.tobytes() != render.render(no_label, still, fonts, load_art=None).tobytes()
