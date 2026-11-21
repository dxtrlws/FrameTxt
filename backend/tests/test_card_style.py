"""Per-episode title style overrides: draft, save, kept on re-layout, "Use for whole show", reset."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from test_cards import _laid_out, client  # noqa: E402,F401  (fixture re-used)


def _layer(doc, layer_id):
    return next(ly for ly in doc["layers"] if ly.get("id") == layer_id)


def _other_font(card):
    show_font = card["style"]["show"]["title_font"]
    return next(f for f in card["style"]["fonts"] if f != show_font)


def test_one_episode_changes_its_own_style(client, fake_plex):  # noqa: F811
    from app import worker

    _, eps = _laid_out(client, fake_plex)
    mine, other = eps[0]["card_id"], eps[1]["card_id"]
    card = client.get(f"/api/cards/{mine}").json()
    assert card["style"]["overrides"] == {}
    font = _other_font(card)
    show_color = card["style"]["show"]["title_color"]

    # Draft with a new colour and font: the preview uses them exactly; nothing is saved yet.
    d = client.post(f"/api/cards/{mine}/draft", json={"style": {"title_color": "#ff3366", "title_font": font, "source": "ai"}}).json()
    assert d["style_overrides"] == {"title_color": "#FF3366", "title_font": font}  # unknown keys dropped
    title = _layer(d["doc"], "title")
    assert title["color"] == "#FF3366" and title["font"] == font
    assert client.get(f"/api/cards/{mine}").json()["style"]["overrides"] == {}

    # A value equal to the show's style isn't an override.
    same = client.post(f"/api/cards/{mine}/draft", json={"style": {"title_color": show_color}}).json()
    assert same["style_overrides"] == {}

    # Saving keeps them on the card, and a re-layout (L) keeps them too.
    client.post(f"/api/cards/{mine}/versions", json={"doc": d["doc"], "style_overrides": d["style_overrides"]})
    assert client.get(f"/api/cards/{mine}").json()["style"]["overrides"] == d["style_overrides"]
    ep_id = client.get(f"/api/cards/{mine}").json()["episode"]["id"]
    client.post(f"/api/episodes/{ep_id}/layout", json={})
    while worker.process_one():
        pass
    again = client.get(f"/api/cards/{mine}").json()
    assert again["version"]["layout_source"] != "user"
    assert _layer(again["version"]["layers"], "title")["color"] == "#FF3366"

    # Other episodes keep the show's style.
    other_title = _layer(client.get(f"/api/cards/{other}").json()["version"]["layers"], "title")
    assert other_title["font"] != font

    review = client.get("/api/review").json()["items"]
    assert {i["card_id"]: i["custom_style"] for i in review}[mine] is True

    # Reset to the show's style: {} clears it.
    reset = client.post(f"/api/cards/{mine}/draft", json={"style": {}}).json()
    client.post(f"/api/cards/{mine}/versions", json={"doc": reset["doc"], "style_overrides": {}})
    assert client.get(f"/api/cards/{mine}").json()["style"]["overrides"] == {}
    actions = [e["action"] for e in client.get("/api/events").json().get("events", [])]
    assert actions.count("card_style_changed") == 2


def test_use_for_whole_show(client, fake_plex):  # noqa: F811
    from app import worker

    show, eps = _laid_out(client, fake_plex)
    mine, other = eps[0]["card_id"], eps[1]["card_id"]
    font = _other_font(client.get(f"/api/cards/{mine}").json())
    d = client.post(f"/api/cards/{mine}/draft", json={"style": {"title_color": "#33AAFF", "title_font": font}}).json()
    client.post(f"/api/cards/{mine}/versions", json={"doc": d["doc"], "style_overrides": d["style_overrides"]})

    assert client.post(f"/api/cards/{other}/style/promote", json={}).status_code == 409  # nothing to promote

    res = client.post(f"/api/cards/{mine}/style/promote", json={"keys": ["title_color"]}).json()
    assert res["style"]["title_color"] == "#33AAFF" and res["style"]["source"] == "user"
    assert res["style_overrides"] == {"title_font": font}  # the font stays this episode's own
    assert res["queued"]["queued"] >= 2
    while worker.process_one():
        pass

    assert client.get(f"/api/shows/{show['id']}/style").json()["style"]["title_color"] == "#33AAFF"
    other_title = _layer(client.get(f"/api/cards/{other}").json()["version"]["layers"], "title")
    assert other_title["color"] == "#33AAFF" and other_title["font"] != font
    mine_card = client.get(f"/api/cards/{mine}").json()
    assert _layer(mine_card["version"]["layers"], "title")["font"] == font
    assert mine_card["style"]["overrides"] == {"title_font": font}
