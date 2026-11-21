"""Card editor and review API: drafts, rule checks, saving edits as versions, approval, review list."""

import copy

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakeplex import TOKEN  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual": real_start(reason, background=False))
    with TestClient(main.app) as c:
        yield c


def _laid_out(client, fake_plex):
    from app import worker

    client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": TOKEN})
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    while worker.process_one():
        pass
    eps = client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"]
    return show, [e for e in eps if e["card_id"]]


def _move(doc, dx=0.0, dy=0.0):
    doc = copy.deepcopy(doc)
    for ly in doc["layers"]:
        if ly["type"] in ("text", "art"):
            ly["x"] += dx
            ly["y"] += dy
    return doc


def test_files_for_the_browser(client, fake_plex):
    show, eps = _laid_out(client, fake_plex)
    faces = client.get("/api/fonts/faces").json()["faces"]
    assert faces and all(0.5 < f["ascent"] < 1.5 for f in faces)
    f = faces[0]
    res = client.get("/api/fonts/file", params={"family": f["family"], "key": f["key"]})
    assert res.status_code == 200 and len(res.content) > 1000
    assert client.get("/api/fonts/file", params={"family": "Nope", "key": "400"}).status_code == 404

    card = client.get(f"/api/cards/{eps[0]['card_id']}").json()
    canvas = client.get(f"/api/stills/{card['version']['still_id']}/canvas")
    assert canvas.status_code == 200 and canvas.headers["content-type"] == "image/jpeg"
    import io

    from PIL import Image

    assert Image.open(io.BytesIO(canvas.content)).size == (1920, 1080)


def test_untouched_layout_passes_the_rules(client, fake_plex):
    _, eps = _laid_out(client, fake_plex)
    for ep in eps:
        card = client.get(f"/api/cards/{ep['card_id']}").json()
        res = client.post(f"/api/cards/{ep['card_id']}/check", json={"doc": card["version"]["layers"]}).json()
        assert res["problems"] == [], res
        assert res["zone"] == card["version"]["layers"]["zone"]
        assert res["contrast"] and res["contrast"] > 1


def test_draft_each_spot_and_save_an_edit(client, fake_plex):
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    before = client.get(f"/api/cards/{card_id}").json()
    for zone in ("bottom_left", "bottom_right", "middle_left", "middle_right"):
        d = client.post(f"/api/cards/{card_id}/draft", json={"zone": zone}).json()
        assert d["doc"]["zone"] == zone and d["check"]["problems"] == []
    assert client.post(f"/api/cards/{card_id}/draft", json={"zone": "top_left"}).status_code == 422

    d = client.post(f"/api/cards/{card_id}/draft", json={"zone": "bottom_right", "title": "A New Name", "label": "PART 1"}).json()
    title = next(ly for ly in d["doc"]["layers"] if ly["id"] == "title")
    label = next(ly for ly in d["doc"]["layers"] if ly["id"] == "label")
    assert "A New Name".upper() in " ".join(title["lines"]).upper() and label["text"] == "PART 1"

    saved = client.post(f"/api/cards/{card_id}/versions", json={"doc": _move(d["doc"], dx=-0.02)}).json()
    v = saved["version"]
    assert v["layout_source"] == "user" and v["version_no"] == before["version"]["version_no"] + 1
    assert saved["card"]["status"] == "needs_review"
    assert client.get(f"/api/cards/{card_id}/render").status_code == 200

    # Going back to the first version.
    first = before["version"]["id"]
    back = client.post(f"/api/cards/{card_id}/current", json={"version_id": first}).json()
    assert back["version"]["id"] == first
    events = client.get("/api/events").json()
    actions = {e["action"] for e in events.get("events", events.get("items", []))}
    assert {"card_edited", "card_version_restored"} <= actions


def test_edits_that_break_the_rules_are_refused(client, fake_plex):
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    d = client.post(f"/api/cards/{card_id}/draft", json={"zone": "bottom_left"}).json()
    doc = d["doc"]
    cases = {
        "left edge": _move(doc, dx=-0.04),
        "bottom edge": _move(doc, dy=0.04),
        "top part": _move(doc, dy=-0.6),
    }
    for name, bad in cases.items():
        res = client.post(f"/api/cards/{card_id}/versions", json={"doc": bad})
        assert res.status_code == 422, name
        assert client.post(f"/api/cards/{card_id}/check", json={"doc": bad}).json()["problems"], name
    wide = copy.deepcopy(doc)
    title = next(ly for ly in wide["layers"] if ly["id"] == "title")
    title["lines"] = ["AN EXTREMELY LONG SINGLE LINE OF TITLE TEXT"]
    assert client.post(f"/api/cards/{card_id}/versions", json={"doc": wide}).status_code == 422


def test_approve_and_review_list(client, fake_plex):
    show, eps = _laid_out(client, fake_plex)
    items = client.get("/api/review", params={"show_id": show["id"]}).json()["items"]
    assert [i["card_id"] for i in items] == [e["card_id"] for e in eps]
    res = client.post(f"/api/cards/{eps[0]['card_id']}/approve").json()
    assert res["card"]["status"] == "approved"
    left = client.get("/api/review", params={"show_id": show["id"]}).json()["items"]
    assert [i["card_id"] for i in left] == [e["card_id"] for e in eps[1:]]
    client.post(f"/api/cards/{eps[0]['card_id']}/unapprove")
    assert client.get("/api/review").json()["count"] == len(eps)
