"""Settings -> Title style and fonts: what a new show starts with, and what still wins over it."""

from __future__ import annotations

import pytest

from app import style
from app.fonts import FontRegistry

MINE = {
    "text_position": "bottom_center",
    "title_scale": 0.12,
    "max_width": 0.7,
    "scrim_style": "gradient",
    "scrim_strength": 0.4,
    "label_format": "Season {season} · Episode {episode}",
    "label_scale": 0.06,
    "label_weight": 800,
    "label_bold": "episode",
}


def test_only_the_default_fields_are_kept_and_checked():
    fonts = FontRegistry()
    clean = style.clean_defaults(
        {**MINE, "title_color": "#FF0000", "title_font": "Anton", "placement": "ai", "max_width": 5, "title_scale": "big"},
        fonts,
    )
    assert "title_color" not in clean and "title_font" not in clean and "placement" not in clean  # poster / genre stuff
    assert clean["max_width"] == 0.8  # 30-80%
    assert "title_scale" not in clean  # not a number: the built-in value stays
    assert style.clean_defaults({"text_position": "top_left"}, fonts) == {}  # never the top
    assert style.clean_defaults(dict(style.BUILTIN_DEFAULTS), fonts) == {}  # same as built in: nothing to keep
    assert style.clean_defaults({"label_format": "x" * 61}, fonts) == {}


def test_defaults_sit_on_top_of_the_built_in_style():
    fonts = FontRegistry()
    built_in = style.defaults("Anton", "#FFFFFF", fonts)
    assert built_in["label_format"] == "S{season2} · E{episode2}" and built_in["scrim_style"] == "soft"
    mine = style.defaults("Anton", "#FFFFFF", fonts, style.clean_defaults(MINE, fonts))
    assert {k: mine[k] for k in MINE} == MINE
    assert mine["title_font"] == built_in["title_font"] and mine["title_color"] == built_in["title_color"]
    theme = style.to_theme(mine)
    assert (theme.scrim_style, theme.scrim_opacity, theme.max_width, theme.label_bold) == ("gradient", 0.4, 0.7, "episode")


# -- through the API, with fake Plex -------------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from test_cards import _laid_out, client  # noqa: E402,F401  (fixture re-used)


def _layer(doc, layer_id):
    return next(ly for ly in doc["layers"] if ly.get("id") == layer_id)


def _jobs():
    from app.db import session_scope
    from app.models import Job

    with session_scope() as db:
        return db.query(Job).filter(Job.type == "layout").count()


def _drain():
    from app import worker

    while worker.process_one():
        pass


def test_settings_round_trip(client):  # noqa: F811
    got = client.get("/api/settings/title-style").json()
    assert got["defaults"] == style.BUILTIN_DEFAULTS and got["changed"] == []
    assert got["presets"]["short"] == "S{season2} · E{episode2}"
    saved = client.put("/api/settings/title-style", json={"defaults": {**got["defaults"], "label_bold": "season", "title_color": "#000000"}}).json()
    assert saved["defaults"]["label_bold"] == "season" and saved["changed"] == ["label_bold"]
    assert "title_color" not in saved["defaults"]
    assert client.get("/api/settings/title-style").json()["changed"] == ["label_bold"]
    reset = client.delete("/api/settings/title-style").json()
    assert reset["defaults"] == style.BUILTIN_DEFAULTS and reset["changed"] == []


def test_new_shows_follow_the_defaults_and_saved_styles_win(client, fake_plex):  # noqa: F811
    show, eps = _laid_out(client, fake_plex)
    harbor = f"/api/shows/{show['id']}/style"
    # Harbor Lights has a title style of its own (saved by hand in Title style).
    own = client.get(harbor).json()["style"]
    client.put(harbor, json={"style": {**own, "label_weight": 500, "source": "user"}, "apply": False})

    before = _jobs()
    client.put("/api/settings/title-style", json={"defaults": MINE})
    assert _jobs() == before  # saving the defaults lays nothing out again

    # The show's own style keeps its values.
    kept = client.get(harbor).json()["style"]
    assert kept["label_weight"] == 500 and kept["text_position"] == "auto" and kept["scrim_style"] == "soft"

    # A show with no style of its own picks them up, and its cards are laid out with them.
    quiet = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "The Quiet Year")
    fresh = client.get(f"/api/shows/{quiet['id']}/style").json()["style"]
    assert {k: fresh[k] for k in MINE} == MINE
    client.post(f"/api/shows/{quiet['id']}/layout", json={})
    _drain()
    seasons = client.get(f"/api/shows/{quiet['id']}").json()["seasons"]
    card_id = next(e["card_id"] for s in seasons for e in s["episodes"] if e["card_id"])
    card = client.get(f"/api/cards/{card_id}").json()
    doc = card["version"]["layers"]
    assert doc["zone"] == "bottom_center"
    label = _layer(doc, "label")
    assert label["text"].startswith("SEASON ") and " · EPISODE " in label["text"]
    assert label["text"][label["bold"][0] : label["bold"][1]].startswith("EPISODE")
    assert doc["max_width"] == 0.7

    # Resetting the show's own style goes back to the defaults, not the built-in ones.
    back = client.delete(harbor).json()["style"]
    assert back["text_position"] == "bottom_center" and back["label_weight"] == 800


def test_an_episode_edit_still_wins(client, fake_plex):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    client.put("/api/settings/title-style", json={"defaults": {"label_weight": 800}})
    mine = eps[0]["card_id"]
    d = client.post(f"/api/cards/{mine}/draft", json={"style": {"label_weight": 400}}).json()
    assert d["style_overrides"] == {"label_weight": 400}
    assert _layer(d["doc"], "label")["weight"] == 400


def test_sample_card_needs_no_ai(client, fake_plex):  # noqa: F811
    from fakehttp import FakeHTTP

    with FakeHTTP({}) as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        llm.requests.clear()
        res = client.post("/api/settings/title-style/sample", json={"defaults": {**MINE, "label_format": "S{season2} · E{episode2}"}})
        assert res.status_code == 200
        body = res.json()
        assert not llm.requests  # laid out by the rules
    assert body["doc"]["zone"] == "bottom_center" and body["background"] == "/api/settings/title-style/sample.jpg"
    assert _layer(body["doc"], "label")["text"] == "S02 · E01"
    assert _layer(body["doc"], "title")["text"]
    assert client.get("/api/settings/title-style").json()["changed"] == []  # trying values saves nothing
    jpg = client.get(body["background"])
    assert jpg.status_code == 200 and jpg.headers["content-type"] == "image/jpeg"

    # On one of your own stills.
    _laid_out(client, fake_plex)
    stills = client.get("/api/settings/title-style").json()["stills"]
    assert stills
    on_still = client.post("/api/settings/title-style/sample", json={"still_id": stills[0], "title": "Low Tide"}).json()
    assert on_still["background"] == f"/api/stills/{stills[0]}/canvas"
    assert on_still["doc"]["zone"] in ("bottom_left", "bottom_right", "middle_left", "middle_right")
    assert client.post("/api/settings/title-style/sample", json={"still_id": 99999}).status_code == 404
