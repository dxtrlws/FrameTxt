"""AI placement: the AI model picks each card's still and spot among the options the rules allow."""

import io
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402
from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _setup(client, fake_plex):
    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    assert client.post("/api/sync").json()["job"]["status"] == "succeeded"
    shows = client.get("/api/shows").json()["shows"]
    return next(s for s in shows if s["title"] == "Harbor Lights")


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _llm(pick=2, reason="The wall on the left is calm."):
    """A model that passes the Test button and answers placement with `pick`."""
    def reply(r):
        content = {"left_half_color": "red", "zone": "bottom_left", "pick": pick, "reason": reason}
        return 200, {"choices": [{"message": {"content": json.dumps(content)}}]}
    return FakeHTTP({("POST", "/v1/chat/completions"): reply})


def _placement_requests(llm):
    return [r for r in llm.requests if "candidate thumbnails" in json.dumps(r["body"])]


def _cards(client, show_id):
    eps = client.get(f"/api/shows/{show_id}").json()["seasons"][0]["episodes"]
    return [client.get(f"/api/cards/{e['card_id']}").json() for e in eps if e["status"] == "needs_review"]


def _many_options(monkeypatch):
    """Plenty of options on every still (the fake stills are plain), so the AI is asked."""
    from app import pipeline
    from app.imaging import layout

    real = pipeline._ai_options

    def opts(analysed, build_at):
        out = real(analysed, build_at)
        if len(out) < 2:  # make sure there's something to choose between
            out = [(a, z, build_at(a, z)) for a in analysed for z in ("bottom_left", "bottom_right")][:4]
        return out

    monkeypatch.setattr(pipeline, "_ai_options", opts)
    monkeypatch.setattr(layout, "TARGET_CONTRAST", 0.0)


def test_contact_sheet_and_reply():
    from app import placement
    from app.ai.providers import AIError, ModelConfig

    opts = [placement.Option(i, Image.new("RGB", (1920, 1080), (i * 40, 80, 120))) for i in range(6)]
    sheet = Image.open(io.BytesIO(placement.contact_sheet(opts)))
    assert sheet.format == "JPEG" and sheet.size == (4 * 480 + 5 * 12, 2 * 270 + 3 * 12)

    def reply(content):
        return FakeHTTP({("POST", "/v1/chat/completions"): lambda r: (200, {"choices": [{"message": {"content": content}}]})})

    with reply('Sure! {"pick": 3, "reason": "  Calm   sky. "}') as llm:
        cfg = ModelConfig(provider="openai_compatible", model="llava", base_url=llm.url)
        choice = placement.ask(cfg, b"jpeg", "Harbor Lights", "Pilot", 6)
        assert choice.index == 2 and choice.reason == "Calm sky."
        assert "6 numbered candidate" in json.dumps(llm.requests[0]["body"])
    for bad in ('{"pick": 9}', '{"pick": "left"}', '{"pick": true}'):
        with reply(bad) as llm:
            cfg = ModelConfig(provider="openai_compatible", model="llava", base_url=llm.url)
            with pytest.raises(AIError):
                placement.ask(cfg, b"jpeg", "Harbor Lights", "Pilot", 6)


def test_rules_stay_the_default(client, fake_plex):
    show = _setup(client, fake_plex)
    with _llm() as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        info = client.get("/api/settings/placement").json()
        assert info["mode"] == "rules" and info["usable"] and info["model"] == "llava"
        detail = client.get(f"/api/shows/{show['id']}").json()
        assert detail["placement"]["ai"] is False and detail["placement"]["mode"] == "default"
        assert client.get(f"/api/shows/{show['id']}/layout/count").json() == {"episodes": 2, "ai_requests": 0, "model": "llava", "skipped": 0, "by_hand": 0}
        client.post(f"/api/shows/{show['id']}/layout", json={})
        _drain()
        assert not _placement_requests(llm)
    assert all(c["version"]["layout_source"] == "rules" for c in _cards(client, show["id"]))


def test_ai_needs_a_model_that_reads_images(client, fake_plex):
    _setup(client, fake_plex)
    res = client.put("/api/settings/placement", json={"mode": "ai"})
    assert res.status_code == 400
    assert client.get("/api/settings/placement").json()["why_not"] == "no_model"


def test_ai_picks_the_still_and_spot(client, fake_plex, monkeypatch):
    _many_options(monkeypatch)
    show = _setup(client, fake_plex)
    with _llm(pick=2) as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        assert client.put("/api/settings/placement", json={"mode": "ai"}).json()["shows_using_ai"] >= 1
        count = client.get(f"/api/shows/{show['id']}/layout/count", params={"force": True}).json()
        assert count["ai_requests"] == count["episodes"] == 2
        client.post(f"/api/shows/{show['id']}/layout", json={})
        _drain()
        asked = _placement_requests(llm)
        assert len(asked) == 2  # one request per card
    for card in _cards(client, show["id"]):
        v = card["version"]
        assert v["layout_source"] == "vision_model" and v["model_used"] == "llava"
        assert v["reason"].startswith("AI (") and "option 2 of" in v["reason"] and "wall on the left" in v["reason"]
        assert v["layers"]["zone"] != "top"
    stats = client.get("/api/storage").json()
    assert stats["stats"]["ai_placement_requests"] == 2


def test_show_can_turn_ai_off_and_a_fixed_spot_skips_it(client, fake_plex, monkeypatch):
    _many_options(monkeypatch)
    show = _setup(client, fake_plex)
    url = f"/api/shows/{show['id']}/style"
    with _llm() as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        client.put("/api/settings/placement", json={"mode": "ai"})
        style = client.get(url).json()["style"]
        client.put(url, json={"style": {**style, "placement": "rules", "source": "user"}})
        assert client.get(f"/api/shows/{show['id']}").json()["placement"]["ai"] is False
        client.put(url, json={"style": {**style, "placement": "ai", "text_position": "bottom_right", "source": "user"}})
        info = client.get(f"/api/shows/{show['id']}").json()["placement"]
        assert info["mode"] == "ai" and info["fixed"] and info["ai"] is False
        client.post(f"/api/shows/{show['id']}/layout", json={"force": True})
        _drain()
        assert not _placement_requests(llm)


def test_bad_answer_falls_back_to_the_rules_with_a_flag(client, fake_plex, monkeypatch):
    _many_options(monkeypatch)
    show = _setup(client, fake_plex)
    with _llm(pick=40) as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        client.put("/api/settings/placement", json={"mode": "ai"})
        client.post(f"/api/shows/{show['id']}/layout", json={})
        _drain()
    for card in _cards(client, show["id"]):
        v = card["version"]
        assert v["layout_source"] == "rules" and "ai_failed" in v["flags"]
        assert "AI placement failed" in v["reason"]


def test_no_model_falls_back_with_a_flag(client, fake_plex, monkeypatch):
    from app import placement

    show = _setup(client, fake_plex)
    monkeypatch.setattr(placement, "global_mode", lambda db: "ai")  # the model was removed after turning it on
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    for card in _cards(client, show["id"]):
        assert "ai_no_model" in card["version"]["flags"] and card["version"]["layout_source"] == "rules"


def test_ask_ai_for_one_card_whatever_the_setting(client, fake_plex, monkeypatch):
    _many_options(monkeypatch)
    show = _setup(client, fake_plex)
    with _llm(pick=1) as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        client.post(f"/api/shows/{show['id']}/layout", json={})
        _drain()
        assert not _placement_requests(llm)
        card = _cards(client, show["id"])[0]
        ep_id = card["episode"]["id"]
        assert client.post(f"/api/episodes/{ep_id}/layout", json={"ai": True}).json()["queued"] == 1
        _drain()
        assert len(_placement_requests(llm)) == 1
    v = client.get(f"/api/cards/{card['card']['id']}").json()["version"]
    assert v["layout_source"] == "vision_model" and "option 1 of" in v["reason"]
