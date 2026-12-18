"""Path mapping and frame grabs, the TMDB client, and the AI provider adapters."""

import base64
import io
import shutil
import subprocess

import pytest
from fakehttp import FakeHTTP

from app import media
from app.ai import layout_ai
from app.ai.providers import (
    AIError,
    ModelConfig,
    ask_vision,
    list_models,
    normalize_base_url,
)
from app.tmdb import TMDB, TMDBError

# -- media -------------------------------------------------------------------------


def test_map_path_linux_and_windows(tmp_path):
    root = tmp_path / "media"
    assert media.map_path("/data/tv/Show/S01E01.mkv", "/data/tv", root) == root / "Show" / "S01E01.mkv"
    assert media.map_path("D:\\Media\\TV\\Show\\S01E01.mkv", "d:\\media\\tv", root) == root / "Show" / "S01E01.mkv"
    assert media.map_path("/other/Show/x.mkv", "/data/tv", root) is None
    assert media.map_path(None, "/data/tv", root) is None


def test_detect_prefix(tmp_path):
    root = tmp_path / "media"
    (root / "Show A" / "Season 1").mkdir(parents=True)
    (root / "Show A" / "Season 1" / "e1.mkv").write_bytes(b"x")
    (root / "Show B").mkdir()
    (root / "Show B" / "e2.mkv").write_bytes(b"x")
    assert media.detect_prefix(["/srv/plex/tv/Show A/Season 1/e1.mkv", "/srv/plex/tv/Show B/e2.mkv"], root) == "/srv/plex/tv"
    assert media.detect_prefix(["T:\\TV\\Show B\\e2.mkv"], root) == "T:\\TV"
    assert media.detect_prefix(["/nowhere/x.mkv"], root) is None


def test_locate_finds_files_in_other_library_folders(tmp_path):
    root = tmp_path / "media"
    (root / "tv" / "Show A" / "Season 1").mkdir(parents=True)
    (root / "anime" / "Show B").mkdir(parents=True)
    (root / "tv" / "Show A" / "Season 1" / "e1.mkv").write_bytes(b"x")
    (root / "anime" / "Show B" / "e1.mkv").write_bytes(b"x")
    # The prefix was detected from the TV library ("/data" -> /media): that works as before.
    assert media.locate("/data/tv/Show A/Season 1/e1.mkv", "/data", root) == root / "tv" / "Show A" / "Season 1" / "e1.mkv"
    # Another library somewhere else on the Plex side, mounted under /media too: found by the end of its path.
    assert media.locate("/mnt/disk2/anime/Show B/e1.mkv", "/data", root) == root / "anime" / "Show B" / "e1.mkv"
    # A file name alone isn't enough (both shows have an "e1.mkv").
    assert media.locate("/mnt/disk2/elsewhere/e1.mkv", "/data", root) is None
    assert media.locate(None, "/data", root) is None


def test_plex_paths_with_dot_dot_never_leave_the_media_folder(tmp_path):
    # A file outside the media folder that a crafted Plex path would reach with "..".
    root = tmp_path / "media"
    (root / "tv" / "Show").mkdir(parents=True)
    (tmp_path / "outside.mkv").write_bytes(b"x")
    for bad in ("/data/tv/../../outside.mkv", "/mnt/x/../../../outside.mkv", "/data/tv/Show/../../../outside.mkv"):
        assert media.map_path(bad, "/data", root) is None
        assert media.locate(bad, "/data", root) is None
    assert media.locate("/mnt/x/tv/Show/../../../outside.mkv", "/data", root) is None
    assert media.detect_prefix(["/data/tv/../../outside.mkv"], root) is None
    # A normal path with "." is still fine.
    (root / "tv" / "Show" / "e1.mkv").write_bytes(b"x")
    assert media.locate("/data/./tv/Show/e1.mkv", "/data", root) == root / "tv" / "Show" / "e1.mkv"


def test_frame_times_spoiler_safe_first_third():
    assert all(t <= 1800 / 3 for t in media.frame_times(1800, spoiler_safe=True))
    assert max(media.frame_times(1800, spoiler_safe=False)) < 1800 * 0.7


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_grab_frame(tmp_path):
    video = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=10:duration=4",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    assert 3.5 < media.probe_duration(video) < 4.5
    jpg = media.grab_frame(video, 2.0)
    assert jpg[:2] == b"\xff\xd8"
    from PIL import Image

    small = media.grab_frame(video, 2.0, width=320, quality=5)  # a preview while picking a frame
    assert Image.open(io.BytesIO(small)).size == (320, 180)


# -- TMDB --------------------------------------------------------------------------


def test_tmdb_stills_and_auth_styles():
    routes = {
        ("GET", "/3/configuration"): lambda r: (200, {}) if (r["query"].get("api_key") == "k" * 32 or r["headers"].get("Authorization") == "Bearer eyJabc.def.ghi") else (401, {}),
        ("GET", "/3/find/7001"): lambda r: (200, {"tv_results": [{"id": 5001}]}),
        ("GET", "/3/tv/5001/season/1/episode/2/images"): lambda r: (200, {"stills": [
            {"file_path": "/a.jpg", "width": 1280, "height": 720, "vote_average": 5.0, "iso_639_1": None},
            {"file_path": "/b.jpg", "width": 1920, "height": 1080, "vote_average": 6.0, "iso_639_1": "en"},
            {"file_path": "/c.jpg", "width": 1920, "height": 1080, "vote_average": 7.0, "iso_639_1": None},
        ]}),
        ("GET", "/img/original/c.jpg"): lambda r: (200, b"\xff\xd8jpeg"),
    }
    with FakeHTTP(routes) as srv:
        t = TMDB("k" * 32, api=srv.url + "/3", images=srv.url + "/img/")
        t.check()
        assert t.find_show(tvdb_id=7001) == 5001
        stills = t.episode_stills(5001, 1, 2)
        assert [s.file_path for s in stills] == ["/c.jpg", "/a.jpg", "/b.jpg"]  # text-free first, then votes
        assert t.episode_stills(5001, 9, 9) == []  # 404 -> nothing
        assert t.download("/c.jpg") == b"\xff\xd8jpeg"
        TMDB("eyJabc.def.ghi", api=srv.url + "/3").check()
        with pytest.raises(TMDBError) as err:
            TMDB("wrong-key-123", api=srv.url + "/3").check()
        assert err.value.kind == "unauthorized"


# -- AI providers ------------------------------------------------------------------


def test_normalize_base_url():
    assert normalize_base_url("openai_compatible", None) == "https://api.openai.com/v1"
    assert normalize_base_url("openai_compatible", "http://192.168.1.20:11434") == "http://192.168.1.20:11434/v1"
    assert normalize_base_url("openai_compatible", "192.168.1.20:1234/v1/") == "http://192.168.1.20:1234/v1"
    assert normalize_base_url("anthropic", None) == "https://api.anthropic.com"


def test_extract_json_variants():
    assert layout_ai.extract_json('{"zone": "bottom_left"}') == {"zone": "bottom_left"}
    assert layout_ai.extract_json('Sure!\n```json\n{"zone": "middle_right"}\n```') == {"zone": "middle_right"}
    assert layout_ai.extract_json('I pick {"zone": "bottom_right", "reason": "calm {dark} area"} ok')["zone"] == "bottom_right"
    with pytest.raises(AIError):
        layout_ai.extract_json("no json here")


def _openai_reply(text):
    return lambda r: (200, {"choices": [{"message": {"content": text}}]})


def test_openai_compatible_request_shape():
    with FakeHTTP({("POST", "/v1/chat/completions"): _openai_reply('{"zone":"bottom_right","title_scale":0.15}')}) as srv:
        cfg = ModelConfig("openai_compatible", "qwen2.5-vl:7b", srv.url, None)
        assert '"bottom_right"' in ask_vision(cfg, b"\xff\xd8x", "sys", "hello")
        req = srv.requests[-1]
        content = req["body"]["messages"][1]["content"]
        assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert "Authorization" not in req["headers"]  # local servers need no key


def test_anthropic_and_google_shapes():
    routes = {
        ("POST", "/v1/messages"): lambda r: (200, {"model": "claude-x-20261101", "content": [{"type": "text", "text": '{"zone":"middle_right"}'}]}),
        ("POST", "/v1beta/models/gemini-x:generateContent"): lambda r: (
            200, {"modelVersion": "gemini-x-001", "candidates": [{"content": {"parts": [{"text": '{"zone":"bottom_left"}'}]}}]}
        ),
        ("GET", "/v1/models"): lambda r: (200, {"data": [{"id": "claude-x"}, {"id": "claude-y"}]}),
        ("GET", "/v1beta/models"): lambda r: (200, {"models": [
            {"name": "models/gemini-x", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]},
        ]}),
    }
    with FakeHTTP(routes) as srv:
        meta: dict = {}
        a = ask_vision(ModelConfig("anthropic", "claude-x", srv.url, "sk-ant"), b"\xff\xd8", "sys", "p", meta)
        assert "middle_right" in a and meta["model"] == "claude-x-20261101"  # which model answered
        req = srv.requests[-1]
        assert req["headers"]["x-api-key"] == "sk-ant" and req["body"]["messages"][0]["content"][0]["type"] == "image"
        g = ask_vision(ModelConfig("google", "gemini-x", srv.url, "gk"), b"\xff\xd8", "sys", "p", meta)
        assert "bottom_left" in g and meta["model"] == "gemini-x-001"
        assert srv.requests[-1]["headers"]["x-goog-api-key"] == "gk"
        assert list_models(ModelConfig("google", "", srv.url, "gk")) == ["gemini-x"]
        assert srv.requests[-1]["query"]["pageSize"] == "1000"  # every page, not just the first 50
        assert list_models(ModelConfig("anthropic", "", srv.url, "sk-ant")) == ["claude-x", "claude-y"]
        assert srv.requests[-1]["query"]["limit"] == "1000"  # every page, not just the first 20


def test_model_test_button_checks_vision():
    def reply(r):
        img_b64 = r["body"]["messages"][1]["content"][1]["image_url"]["url"].split(",", 1)[1]
        assert base64.b64decode(img_b64)[:2] == b"\xff\xd8"
        return 200, {"choices": [{"message": {"content": '{"left_half_color": "Red", "zone": "bottom_left"}'}}]}

    with FakeHTTP({("POST", "/v1/chat/completions"): reply}) as srv:
        result = layout_ai.test_model(ModelConfig("openai_compatible", "m", srv.url))
    assert result["ok"] and result["reads_images"] and result["valid_json"] and result["seconds"] is not None

    with FakeHTTP({("POST", "/v1/chat/completions"): _openai_reply('{"left_half_color": "unknown", "zone": "x"}')}) as srv:
        result = layout_ai.test_model(ModelConfig("openai_compatible", "m", srv.url))
    assert not result["ok"] and result["valid_json"] and not result["reads_images"]

    with FakeHTTP({("POST", "/v1/chat/completions"): lambda r: (401, {"error": "bad key"})}) as srv:
        result = layout_ai.test_model(ModelConfig("openai_compatible", "m", srv.url, "x"))
    assert result["kind"] == "unauthorized"


def test_extract_json_repairs_common_slips():
    reply = """<think>The poster uses {tall} capitals.</think>
Here's the style:
{
  "title_font": "Oswald", // condensed, like the poster
  "title_color": "#F2EEE6",
  "reason": "see https://fonts.google.com",
}"""
    out = layout_ai.extract_json(reply)
    assert out == {"title_font": "Oswald", "title_color": "#F2EEE6", "reason": "see https://fonts.google.com"}
    assert layout_ai.extract_json("{\u201ctitle_font\u201d: \u201cAnton\u201d}") == {"title_font": "Anton"}


def test_reading_the_poster_asks_again_then_says_what_the_model_said(monkeypatch):
    from PIL import Image

    from app.ai import style_ai
    from app.ai.providers import AIError, ModelConfig

    replies = ["The poster shows 1883 in a weathered western serif.", '{"title_font": "Rye"}']
    prompts = []

    def fake(cfg, image, system, prompt, meta=None):
        prompts.append(prompt)
        return replies.pop(0)

    monkeypatch.setattr(style_ai, "ask_vision", fake)
    cfg = ModelConfig(provider="anthropic", model="m", api_key="k")
    poster = Image.new("RGB", (400, 600))
    assert style_ai.design_style(cfg, "1883", ["Western"], [poster])["title_font"] == "Rye"
    assert len(prompts) == 2 and "JSON object only" in prompts[1]

    replies[:] = ["I can't help with that.", "Still no."]
    with pytest.raises(AIError) as err:
        style_ai.design_style(cfg, "1883", ["Western"], [poster])
    assert "Still no." in str(err.value) and err.value.kind == "bad_reply"

    replies[:] = ["", ""]
    with pytest.raises(AIError, match="empty reply"):
        style_ai.design_style(cfg, "1883", ["Western"], [poster])
