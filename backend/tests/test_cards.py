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
        assert res["warnings"] == [], res
        assert res["zone"] == card["version"]["layers"]["zone"]
        assert res["contrast"] and res["contrast"] > 1


def test_draft_each_spot_and_save_an_edit(client, fake_plex):
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    before = client.get(f"/api/cards/{card_id}").json()
    for zone in ("bottom_left", "bottom_right", "middle_left", "middle_right"):
        d = client.post(f"/api/cards/{card_id}/draft", json={"zone": zone}).json()
        assert d["doc"]["zone"] == zone and d["check"]["warnings"] == []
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


def test_hand_edits_that_break_the_rules_are_saved_with_a_warning(client, fake_plex):
    """Only the automatic layout follows the rules; a hand edit is always saved, and the
    editor is told which rules it breaks."""
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    d = client.post(f"/api/cards/{card_id}/draft", json={"zone": "bottom_left"}).json()
    doc = d["doc"]
    wide = copy.deepcopy(doc)
    title = next(ly for ly in wide["layers"] if ly["id"] == "title")
    title["lines"] = ["AN EXTREMELY LONG SINGLE LINE OF TITLE TEXT"]
    cases = {
        "left edge": _move(doc, dx=-0.04),
        "bottom edge": _move(doc, dy=0.04),
        "top part": _move(doc, dy=-0.6),
        "too wide": wide,
    }
    for name, bad in cases.items():
        assert client.post(f"/api/cards/{card_id}/check", json={"doc": bad}).json()["warnings"], name
        res = client.post(f"/api/cards/{card_id}/versions", json={"doc": bad})
        assert res.status_code == 200, name
        assert res.json()["version"]["layout_source"] == "user"

    # A card with no title at all still can't be saved.
    empty = copy.deepcopy(doc)
    empty["layers"] = [ly for ly in empty["layers"] if ly.get("type") not in ("text", "art")]
    assert client.post(f"/api/cards/{card_id}/versions", json={"doc": empty}).status_code == 422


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


class _FakeTMDB:
    """Two stills per episode, always the same two."""

    def find_show(self, **_):
        return 5001

    def episode_stills(self, *_):
        from app.tmdb import TMDBStill

        return [TMDBStill(file_path=f"/{n}.jpg", width=1280, height=720, votes=5.0, language=None) for n in (41, 42)]

    def download(self, file_path, size="original"):
        from fakeplex import jpeg

        return jpeg(int(file_path.strip("/.jpg")))


def test_fresh_tmdb_stills_and_delete(client, fake_plex, monkeypatch):
    from app import api_cards, pipeline, settings_store
    from app.db import session_scope

    _, eps = _laid_out(client, fake_plex)
    ep_id, card_id = eps[0]["id"], eps[0]["card_id"]
    assert client.post(f"/api/episodes/{ep_id}/stills/tmdb").status_code == 409  # no TMDB key yet

    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "k" * 32, secret=True)
    real = pipeline.still_sources

    def fake_sources(db, show, plex, key):
        src = real(db, show, plex, key)
        src.tmdb = _FakeTMDB()
        return src

    monkeypatch.setattr(api_cards.pipeline, "still_sources", fake_sources)
    res = client.post(f"/api/episodes/{ep_id}/stills/tmdb").json()
    assert len(res["added"]) == 2 and res["reason"] is None
    assert {s["id"] for s in res["stills"]} >= set(res["added"])
    # Asking again finds nothing new, but still lists TMDB's stills so the editor can use one.
    again = client.post(f"/api/episodes/{ep_id}/stills/tmdb").json()
    assert again["added"] == [] and set(again["tmdb"]) == set(res["added"]) and again["reason"] is None

    # The still on the card can't be deleted; another one can, and it doesn't come back.
    current = client.get(f"/api/cards/{card_id}").json()["version"]["still_id"]
    assert client.delete(f"/api/stills/{current}").status_code == 409
    gone = res["added"][0]
    left = client.delete(f"/api/stills/{gone}").json()["stills"]
    assert gone not in {s["id"] for s in left}
    assert gone not in {s["id"] for s in client.get(f"/api/cards/{card_id}").json()["stills"]}
    again = client.post(f"/api/episodes/{ep_id}/stills/tmdb").json()
    assert again["added"] == [] and gone not in {s["id"] for s in again["stills"]}
    assert client.post(f"/api/cards/{card_id}/draft", json={"still_id": gone}).status_code == 404


def test_approve_whole_show(client, fake_plex):
    show, eps = _laid_out(client, fake_plex)
    client.post(f"/api/cards/{eps[0]['card_id']}/approve")
    res = client.post(f"/api/shows/{show['id']}/approve", json={}).json()
    assert res["approved"] == len(eps) - 1
    statuses = {e["status"] for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]}
    assert statuses == {"approved"}
    assert client.get("/api/review", params={"show_id": show["id"]}).json()["count"] == 0
    assert client.post(f"/api/shows/{show['id']}/approve", json={}).json()["approved"] == 0


def test_approve_ticked_cards(client, fake_plex):
    show, eps = _laid_out(client, fake_plex)
    ticked = [eps[0]["card_id"]]
    assert client.post("/api/shows/999999/approve", json={"card_ids": ticked}).status_code == 404
    res = client.post(f"/api/shows/{show['id']}/approve", json={"card_ids": ticked + [987654]}).json()
    assert res["approved"] == 1  # a card that isn't this show's is skipped
    by_card = {e["card_id"]: e["status"] for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]}
    assert by_card[eps[0]["card_id"]] == "approved"
    assert by_card[eps[1]["card_id"]] == "needs_review"  # not ticked, so still waiting
    # Ticking one already approved approves nothing; an empty list approves nothing either.
    assert client.post(f"/api/shows/{show['id']}/approve", json={"card_ids": ticked}).json()["approved"] == 0
    assert client.post(f"/api/shows/{show['id']}/approve", json={"card_ids": []}).json()["approved"] == 0
    assert by_card[eps[1]["card_id"]] == client.get(f"/api/cards/{eps[1]['card_id']}").json()["card"]["status"]


def test_skipping_a_season_leaves_it_out_of_layouts(client, fake_plex):
    show, eps = _laid_out(client, fake_plex)
    sid = show["id"]
    assert client.put("/api/shows/999999/skip", json={"skipped": True}).status_code == 404
    before = client.get(f"/api/shows/{sid}/layout/count?force=true").json()
    assert before["episodes"] == len(eps) and before["skipped"] == 0

    assert client.put(f"/api/shows/{sid}/skip", json={"skipped": True, "season": 1}).status_code == 200
    detail = client.get(f"/api/shows/{sid}").json()
    assert detail["show"]["skipped"] is False and detail["seasons"][0]["skipped"] is True
    listed = next(s for s in client.get("/api/shows").json()["shows"] if s["id"] == sid)
    assert listed["skipped_seasons"] == [1] and listed["skipped"] is False
    count = client.get(f"/api/shows/{sid}/layout/count?force=true").json()
    assert count["episodes"] == 0 and count["skipped"] == 3  # Lay out all again says nothing would be laid out
    redo = client.post(f"/api/shows/{sid}/layout", json={"force": True}).json()
    assert redo["queued"] == 0 and redo["skipped_show"] == 3
    # Cards already made stay; one episode laid out by hand still works.
    assert client.get(f"/api/cards/{eps[0]['card_id']}").json()["card"]["status"] == "needs_review"
    one = client.post(f"/api/episodes/{eps[0]['id']}/layout", json={}).json()
    assert one["queued"] == 1
    # Skipping the whole show cancels its layouts still waiting in the queue.
    assert client.put(f"/api/shows/{sid}/skip", json={"skipped": True}).json()["cancelled"] == 1
    assert client.get(f"/api/cards/{eps[0]['card_id']}").json()["card"]["status"] == "needs_review"
    client.put(f"/api/shows/{sid}/skip", json={"skipped": False})
    actions = [e["action"] for e in client.get("/api/events").json()["events"]]
    assert "show_skipped" in actions

    client.put(f"/api/shows/{sid}/skip", json={"skipped": False, "season": 1})
    assert client.get(f"/api/shows/{sid}").json()["seasons"][0]["skipped"] is False


def test_font_library(client):
    fams = client.get("/api/fonts/library").json()["families"]
    names = {f["name"] for f in fams}
    assert "Montserrat" in names and all(f["source"] in ("bundled", "google", "yours") for f in fams)
    mont = next(f for f in fams if f["name"] == "Montserrat")
    assert mont["variable"] and "comedy" in mont["genres"]


def test_export_zip_and_layers(client, fake_plex):
    import io
    import zipfile

    import numpy as np
    from PIL import Image

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    res = client.get(f"/api/cards/{card_id}/export.zip")
    assert res.status_code == 200 and res.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(res.content))
    names = z.namelist()
    assert "card.jpg" in names and "layers.json" in names and "README.txt" in names
    pngs = sorted(n for n in names if n.startswith("layers/"))
    assert [n.split(" ", 1)[1] for n in pngs][:2] == ["Still.png", "Shadow behind the text.png"]

    # Stacking the visible layers gives back the card.
    stack = None
    for n in pngs:
        if "(hidden)" in n:
            continue
        im = Image.open(io.BytesIO(z.read(n))).convert("RGBA")
        assert im.size == (1920, 1080)
        stack = im if stack is None else Image.alpha_composite(stack, im)
    card = np.asarray(Image.open(io.BytesIO(z.read("card.jpg"))).convert("RGB"), dtype=np.int16)
    mine = np.asarray(stack.convert("RGB"), dtype=np.int16)
    assert np.abs(card - mine).mean() < 2.0  # JPEG compression and 8-bit rounding only

    listing = client.get(f"/api/cards/{card_id}/export/layers").json()
    assert [ly["id"] for ly in listing["layers"]][:2] == ["bg", "scrim"]
    png = client.get(f"/api/cards/{card_id}/export/layer/3.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert client.get(f"/api/cards/{card_id}/export/layer/99.png").status_code == 404


class _NoStillsTMDB(_FakeTMDB):
    def episode_stills(self, *_):
        return []


def test_fresh_tmdb_says_why_there_is_no_still(client, fake_plex, monkeypatch):
    from app import api_cards, pipeline, settings_store
    from app.db import session_scope

    _, eps = _laid_out(client, fake_plex)
    ep = eps[0]
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "k" * 32, secret=True)
    real = pipeline.still_sources
    tmdb = _NoStillsTMDB()

    def fake_sources(db, show, plex, key):
        src = real(db, show, plex, key)
        src.tmdb = tmdb
        return src

    monkeypatch.setattr(api_cards.pipeline, "still_sources", fake_sources)
    res = client.post(f"/api/episodes/{ep['id']}/stills/tmdb").json()
    assert res["added"] == [] and res["tmdb"] == []
    assert res["reason"] == f"TMDB has no still for S{ep['season']:02d} · E{ep['number']:02d} yet."

    tmdb.find_show = lambda **_: None
    with session_scope() as db:
        from app.models import Episode

        db.get(Episode, ep["id"]).show.tmdb_id = None
    assert "doesn't know this show" in client.post(f"/api/episodes/{ep['id']}/stills/tmdb").json()["reason"]


def test_upload_your_own_still(client, fake_plex):
    import io

    from fakeplex import jpeg
    from PIL import Image

    _, eps = _laid_out(client, fake_plex)
    ep_id, card_id = eps[0]["id"], eps[0]["card_id"]
    url = f"/api/episodes/{ep_id}/stills/upload"

    r = client.post(url, content=jpeg(77, (1920, 1080)), headers={"content-type": "image/jpeg"})
    assert r.status_code == 200, r.text
    sid = r.json()["still_id"]
    st = next(s for s in r.json()["stills"] if s["id"] == sid)
    assert st["source"] == "upload" and st["width"] == 1920
    assert r.json()["stills"][0]["id"] == sid  # preferred over the others

    # Putting it on the card is a normal draft + save.
    d = client.post(f"/api/cards/{card_id}/draft", json={"still_id": sid, "zone": "auto"}).json()
    saved = client.post(f"/api/cards/{card_id}/versions", json={"doc": d["doc"]}).json()
    assert saved["version"]["still_id"] == sid

    # The same file again: the same still, not a copy.
    assert client.post(url, content=jpeg(77, (1920, 1080)), headers={"content-type": "image/jpeg"}).json()["still_id"] == sid

    png = io.BytesIO()
    Image.open(io.BytesIO(jpeg(5))).save(png, "PNG")
    assert client.post(url, content=png.getvalue(), headers={"content-type": "image/png"}).status_code == 200

    assert client.post(url, content=b"not an image", headers={"content-type": "image/jpeg"}).status_code == 422
    assert "too small" in client.post(url, content=jpeg(3, (320, 180)), headers={"content-type": "image/jpeg"}).json()["detail"]
    assert client.post(url, content=b"", headers={"content-type": "image/jpeg"}).status_code == 400
    assert client.post("/api/episodes/9999/stills/upload", content=jpeg(1), headers={"content-type": "image/jpeg"}).status_code == 404


def test_plex_stills_skip_app_uploads(client, fake_plex):
    _, eps = _laid_out(client, fake_plex)
    ep_id, card_id = eps[0]["id"], eps[0]["card_id"]

    r = client.post(f"/api/episodes/{ep_id}/stills/plex")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["plex"]) == 2 and body["reason"] is None  # the app-uploaded one is skipped
    assert set(body["added"]) <= set(body["plex"]) and body["added"]
    sources = {s["id"]: s["source"] for s in body["stills"]}
    assert all(sources[i] == "plex" for i in body["plex"])
    assert not any("upload%3A%2F%2F" in q for q in fake_plex.requests if q.startswith("/photo/:/transcode"))

    # Again: nothing new, the same two.
    again = client.post(f"/api/episodes/{ep_id}/stills/plex").json()
    assert again["added"] == [] and sorted(again["plex"]) == sorted(body["plex"])

    # One goes on the card like any other still.
    d = client.post(f"/api/cards/{card_id}/draft", json={"still_id": body["plex"][0], "zone": "auto"}).json()
    assert client.post(f"/api/cards/{card_id}/versions", json={"doc": d["doc"]}).json()["version"]["still_id"] == body["plex"][0]

    # A deleted one isn't brought back.
    assert client.delete(f"/api/stills/{body['plex'][1]}").status_code == 200
    assert body["plex"][1] not in client.post(f"/api/episodes/{ep_id}/stills/plex").json()["plex"]

    assert client.post("/api/episodes/99999/stills/plex").status_code == 404


def test_plex_stills_only_uploads(client, fake_plex, monkeypatch):
    from app.plex.client import PlexClient

    _, eps = _laid_out(client, fake_plex)
    monkeypatch.setattr(
        PlexClient, "thumb_choices", lambda self, rk: [{"url": "/x?url=upload%3A%2F%2Fa", "provider": "", "selected": True, "uploaded": True}]
    )
    body = client.post(f"/api/episodes/{eps[0]['id']}/stills/plex").json()
    assert body["plex"] == [] and "apps uploaded" in body["reason"]


def test_plex_stills_not_for_spoiler_safe(client, fake_plex):
    _, eps = _laid_out(client, fake_plex)
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True, "spoiler_safe": True}]})
    r = client.post(f"/api/episodes/{eps[0]['id']}/stills/plex")
    assert r.status_code == 409 and "spoiler-safe" in r.json()["detail"]


def test_plex_thumb_choices(fake_plex):
    from app.plex.client import PlexClient

    rk = fake_plex.episodes[0]["ratingKey"]
    choices = PlexClient(fake_plex.url, TOKEN, "test").thumb_choices(rk)
    assert [c["uploaded"] for c in choices] == [False, False, True]
    assert choices[2]["selected"] and choices[0]["provider"] == "tv.plex.agents.series"


def test_one_version_in_full(client, fake_plex):
    """Compare versions: GET /api/cards/{id}/versions/{vid} gives that version's layers, flags and still."""
    _, eps = _laid_out(client, fake_plex)
    card_id, other = eps[0]["card_id"], eps[1]["card_id"]
    vid = client.get(f"/api/cards/{card_id}").json()["versions"][0]["id"]
    r = client.get(f"/api/cards/{card_id}/versions/{vid}").json()
    assert r["id"] == vid and r["layers"]["layers"] and isinstance(r["flags"], list)
    assert r["still"]["source"] in ("tmdb", "plex", "frame", "upload")
    assert client.get(f"/api/cards/{card_id}/versions/999999").status_code == 404
    assert client.get(f"/api/cards/{other}/versions/{vid}").status_code == 404
