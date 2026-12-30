"""Fresh TMDB stills for a whole show (fresh_stills.py): every case of issue #133's table, where the text goes, and the counts.

Faces are painted on: a still with a coloured square in its top left corner has a face in the spots that colour stands for."""

import io
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402
from fakeplex import jpeg  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from test_approval import Cards, another_version, drain, fail, plex_down, retry  # noqa: E402,F401  (fixture re-used)
from test_cards import _laid_out, client  # noqa: E402,F401  (fixture re-used)

from app import fresh_stills, settings_store, worker  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.imaging import zones  # noqa: E402
from app.imaging.faces import Box  # noqa: E402
from app.models import (  # noqa: E402
    AIModel,
    ArtistCard,
    Card,
    Episode,
    EpisodeLink,
    Event,
    Job,
    MediaServer,
    Show,
    Still,
)
from app.tmdb import TMDBError, TMDBStill  # noqa: E402

LEFT, RIGHT = Box(0.05, 0.3, 0.25, 0.6), Box(0.7, 0.3, 0.25, 0.6)  # a face counts a third wider
FACES = {
    (255, 0, 0): [LEFT],
    (0, 255, 0): [RIGHT],
    (0, 0, 255): [Box(0.02, 0.2, 0.96, 0.78)],
    (255, 0, 255): [LEFT, Box(0.9, 0.35, 0.04, 0.04), Box(0.9, 0.85, 0.04, 0.04)],  # just touches the right side
}
RED, GREEN, BLUE, PINK = FACES  # a face on the left, on the right, everywhere, and mostly on the left


def picture(seed, faces=None) -> bytes:
    if faces is None:
        return jpeg(seed)
    img = Image.open(io.BytesIO(jpeg(seed))).convert("RGB")
    ImageDraw.Draw(img).rectangle([0, 0, 60, 60], fill=faces)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


class Detector:
    def detect(self, img):
        px = img.convert("RGB").resize((1280, 720)).getpixel((25, 25))
        return next((f for color, f in FACES.items() if sum(abs(a - b) for a, b in zip(px, color, strict=True)) < 90), [])


class TMDB:
    """What TMDB has, for every episode or by episode number. `down`: it doesn't answer, for the list or a picture."""

    def __init__(self):
        self.stills, self.down, self.gone, self.downloads, self.show = [], None, set(), [], 5001

    def find_show(self, **_):
        return self.show

    def check(self):
        pass

    def episode_stills(self, _show, _season, number):
        if self.down == "list":
            raise TMDBError("Can't reach TMDB: ConnectionError", "unreachable")
        mine = self.stills.get(number, []) if isinstance(self.stills, dict) else self.stills
        self.pictures = {**getattr(self, "pictures", {}), **{f"/{hash(p)}.jpg": p for p in mine}}
        return [TMDBStill(f"/{hash(p)}.jpg", 1280, 720, 5.0, None) for p in mine]

    def download(self, path, size="original"):
        self.downloads.append(path)
        if path == self.down:
            raise TMDBError("TMDB image returned 500")
        if path in self.gone:
            raise TMDBError("TMDB image returned 404", "not_found")
        return self.pictures[path][:2000] if path == self.cut else self.pictures[path]

    cut = None  # a picture that arrives broken


@pytest.fixture
def tmdb(monkeypatch):
    from app import pipeline

    fake = TMDB()
    monkeypatch.setattr(pipeline, "TMDB", lambda _key: fake)
    monkeypatch.setattr(pipeline, "get_detector", Detector)
    return fake


@pytest.fixture
def show(client, fake_plex, tmdb):  # noqa: F811
    """A show with two cards on Plex's stills, and a TMDB key."""
    found, eps = _laid_out(client, fake_plex)
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "k" * 32, secret=True)
    return Page(client, found["id"], [e["card_id"] for e in eps], [e["id"] for e in eps])


class Page(Cards):
    def start(self, **body):
        res = self.client.post(f"/api/shows/{self.id}/layout", json={"refresh_tmdb": True, **body})
        assert res.status_code == 200, res.text
        return res.json()

    def fresh(self):
        self.start()
        drain()
        return self.result()

    def result(self):
        r = self.get()["fresh_stills"]
        assert r["left"] == 0
        return r

    def source(self, i=0):
        return self.card(i)["version"]["analysis"]["still_source"]

    def still(self, i=0) -> bytes:
        """The picture the card is on, as it came."""
        with session_scope() as db:
            return db.get(Still, self.card(i)["version"]["still_id"]).original_sha256

    def position(self, where):
        style = self.client.get(f"/api/shows/{self.id}/style").json()["style"]
        res = self.client.put(f"/api/shows/{self.id}/style", json={"style": {**style, "text_position": where}, "apply": False})
        assert res.status_code == 200, res.text


def sha(data):
    import hashlib

    return hashlib.sha256(data).hexdigest()


def counts(r):
    return {k: r[k] for k in ("changed", "made", "same", "failed", "needs_still")}


def only(**kw):
    return {"changed": 0, "made": 0, "same": 0, "failed": 0, "needs_still": 0, **kw}


# -- the table --------------------------------------------------------------------------


def test_a_new_still_is_used_even_if_another_scores_higher(show, tmdb):
    small = Image.open(io.BytesIO(jpeg(50))).resize((800, 450))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=60)
    tmdb.stills = [buf.getvalue()]
    r = show.fresh()
    assert counts(r) == only(changed=2)
    assert show.still() == sha(tmdb.stills[0]) and show.source() == "tmdb"
    offered = {s["id"]: s for s in show.card()["stills"]}
    mine = offered[show.card()["version"]["still_id"]]
    # And again with a new one, next to an older TMDB still that scores higher.
    tmdb.stills = [jpeg(51), *tmdb.stills]
    show.fresh()
    with session_scope() as db:
        for s in db.query(Still).filter(Still.original_sha256 == sha(buf.getvalue())):
            s.quality_score = 1.0
    third = picture(52)
    tmdb.stills = [third, *tmdb.stills]
    assert counts(show.fresh()) == only(changed=2)
    assert show.still() == sha(third) and mine["quality"] < 1


def test_nothing_new_leaves_a_card_on_a_tmdb_still_alone_twice(show, tmdb):
    tmdb.stills = [jpeg(50), jpeg(51)]
    show.fresh()
    show.send(0)
    before, uploads = show.all(), show.card(1)
    assert before[0][0] == "applied"
    for _ in range(2):
        assert counts(show.fresh()) == only(same=2)
        assert show.all() == before and show.card(1) == uploads


def test_a_card_on_a_replaced_still_is_left_alone(show, tmdb):
    """Its untrimmed still gave way to a trimmed copy: that's not a new one, nor a reason to change it."""
    from test_black_bars import WIDE, barred, data, scene

    whole = data(barred(scene(9), WIDE))
    tmdb.stills = [whole]
    show.fresh()
    with session_scope() as db:  # as it was before 2.6: the card on the still with its bars
        from app import assets
        for card_id in show.cards:
            card = db.get(Card, card_id)
            asset = assets.save_image(db, "still", whole)
            old = Still(episode_id=card.episode_id, source="tmdb", asset_id=asset.id, width=1280, height=720, quality_score=0.5,
                        original_sha256=sha(whole), bars_checked=True, replaced=True)
            db.add(old)
            db.flush()
            from app.models import CardVersion
            db.get(CardVersion, card.current_version_id).still_id = old.id
    show.send(0)
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_a_still_trimmed_during_the_run_isnt_new(show, tmdb):
    from test_black_bars import WIDE, barred, data, scene

    whole = data(barred(scene(9), WIDE))
    with session_scope() as db:
        from app import assets
        for card_id in show.cards:
            card = db.get(Card, card_id)
            asset = assets.save_image(db, "still", whole)
            old = Still(episode_id=card.episode_id, source="tmdb", asset_id=asset.id, width=1280, height=720, quality_score=0.5, original_sha256=sha(whole))
            db.add(old)
            db.flush()
            from app.models import CardVersion
            db.get(CardVersion, card.current_version_id).still_id = old.id
    tmdb.stills, before = [whole], show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_nothing_new_moves_a_card_from_another_source_to_the_best_tmdb_still(show, tmdb):
    tmdb.stills = [jpeg(50), jpeg(51)]
    for ep in show.episodes:
        show.client.post(f"/api/episodes/{ep}/stills/tmdb")  # had already, but not on the card
    assert show.source() == "plex"
    assert counts(show.fresh()) == only(changed=2)
    best = max((s for s in show.card()["stills"] if s["source"] == "tmdb"), key=lambda s: s["quality"])
    assert show.source() == "tmdb" and show.card()["version"]["still_id"] == best["id"]


def test_tmdb_has_no_still(show, tmdb):
    show.send(0)
    before = show.all()
    ep3 = show.get()["seasons"][0]["episodes"][2]
    assert ep3["card_id"] is None
    with session_scope() as db:
        db.get(Episode, ep3["id"]).title = "A Real Title"
    r = show.fresh()
    assert counts(r) == only(same=2, made=1)
    assert show.all() == before
    new = next(e for e in show.get()["seasons"][0]["episodes"] if e["id"] == ep3["id"])
    card = show.client.get(f"/api/cards/{new['card_id']}").json()
    assert new["status"] == "needs_review" and card["version"]["analysis"]["still_source"] == "plex"


def test_cards_changed_by_hand_are_skipped(show, tmdb):
    doc = show.card()["version"]["layers"]
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": doc})
    tmdb.stills, before = [jpeg(50)], show.all()
    count = show.client.get(f"/api/shows/{show.id}/layout/count?fresh=true").json()
    assert (count["episodes"], count["by_hand"]) == (1, 1)
    r = show.fresh()
    assert counts(r) == only(changed=1) and r["skipped"] == {"by_hand": 1, "title": 1}
    assert show.all()[0] == before[0] and show.source(1) == "tmdb"
    # The editor's button still changes it.
    got = show.client.post(f"/api/episodes/{show.episodes[0]}/stills/tmdb").json()
    assert got["added"]


def test_a_card_on_an_uploaded_still_is_skipped(show, tmdb):
    """Also when the rules put it there: an uploaded still comes first when a card is laid out again."""
    show.client.post(f"/api/episodes/{show.episodes[0]}/stills/upload", content=jpeg(60), headers={"Content-Type": "image/jpeg", "X-FrameTxt": "1"})
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    drain()
    assert show.source() == "upload"
    tmdb.stills = [jpeg(50)]
    assert show.fresh()["skipped"]["by_hand"] == 1 and show.source() == "upload"


def test_an_upload_of_the_same_picture_doesnt_make_it_old(show, tmdb):
    show.client.post(f"/api/episodes/{show.episodes[0]}/stills/upload", content=jpeg(50), headers={"Content-Type": "image/jpeg", "X-FrameTxt": "1"})
    tmdb.stills = [jpeg(50)]
    assert counts(show.fresh()) == only(changed=2)
    assert show.still() == sha(jpeg(50))
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_artists_cards_and_skipped_seasons_are_left_alone(show, tmdb):
    with session_scope() as db:
        ep = db.get(Episode, show.episodes[0])
        settings_store.put(db, settings_store.AURA_ON_KEY, "1")
        settings_store.put(db, settings_store.AURA_URL_KEY, "http://aura.invalid")
        db.add(ArtistCard(episode_id=ep.id, creator="mia", set_id="1", set_title="Set", image_id="i", on_server=True, judged_thumb=ep.server_thumb))
        db.get(Card, show.cards[0]).status = "artist"
    if not show.get()["seasons"][0]["episodes"][0]["artist_covers"]:
        pytest.fail("AURA isn't on in this test")
    tmdb.stills, before = [jpeg(50)], show.all()
    r = show.fresh()
    assert r["skipped"] == {"artist": 1, "title": 1} and counts(r) == only(changed=1)
    assert show.all()[0] == before[0]
    show.client.put(f"/api/shows/{show.id}/skip", json={"skipped": True, "season": 1})
    before = show.all()
    assert show.start(season=9)["queued"] == 0 and show.result()["skipped"] == {}  # just that season
    out = show.start()
    assert out["queued"] == 0 and show.result()["skipped"] == {"skipped": len(show.get()["seasons"][0]["episodes"])} and show.all() == before


def test_what_changes_while_a_card_waits_counts_too(show, tmdb):
    """It was changed by hand, or its artist's card arrived, after the button and before its turn."""
    tmdb.stills = [jpeg(50)]
    show.start()
    with session_scope() as db:
        from app.models import CardVersion
        db.get(CardVersion, db.get(Card, show.cards[0]).current_version_id).layout_source = "user"
    drain()
    r = show.result()
    assert counts(r) == only(changed=1) and r["skipped"]["by_hand"] == 1 and show.all()[0][0] == "needs_review"


# -- sent cards ---------------------------------------------------------------------------


def test_a_sent_card_that_changes_waits_in_review(show, tmdb, fake_plex):
    show.send(0)
    uploads, old = len(fake_plex.uploads), show.card()["card"]["applied_version_id"]
    tmdb.stills = [jpeg(50)]
    show.fresh()
    card = show.card()["card"]
    assert card["status"] == "needs_review" and card["applied_version_id"] == old != card["current_version_id"]
    assert len(fake_plex.uploads) == uploads  # the server keeps the old one
    show.send(0)
    assert len(fake_plex.uploads) == uploads + 1 and show.card()["card"]["status"] == "applied"


@pytest.mark.parametrize("status", ["needs_review", "approved", "applied", "stale", "taken_over", "failed"])
def test_a_card_left_alone_keeps_its_status(show, tmdb, status):
    show.send(0)
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = status
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_cancelling_puts_the_cards_back(show, tmdb):
    show.send(0)
    before, tmdb.stills = show.all(), [jpeg(50)]
    show.start()
    assert show.get()["fresh_stills"]["left"] == 2 and show.all() != before
    show.client.put(f"/api/shows/{show.id}/skip", json={"skipped": True})
    assert show.result()["cancelled"] == 2 and show.all() == before


def test_a_restart_halfway_carries_on(show, tmdb):
    show.send(0)
    before = show.all()
    tmdb.stills = []
    show.start()
    worker._claim()
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = "generating"
    worker.recover()
    drain()
    assert counts(show.result()) == only(same=2) and show.all() == before


def test_a_new_default_style_meanwhile_still_reaches_the_card(show, tmdb, fake_plex):
    """Fresh TMDB stills leaves the card alone, so it can't bring the new style along."""
    show.send(0)
    show.start()
    url, bold = "/api/settings/title-style", {"defaults": {"label_weight": 800}}
    n = show.client.post(f"{url}/cards", json=bold).json()
    assert (n["cards"], n["send"], n["waiting"]) == (2, 1, 0)
    show.client.put(url, json={**bold, "redo": True})
    drain()
    assert counts(show.result()) == only(same=2)
    for i, status in enumerate(("applied", "needs_review")):
        label = next(ly for ly in show.card(i)["version"]["layers"]["layers"] if ly.get("id") == "label")
        assert (show.card(i)["card"]["status"], label["weight"]) == (status, 800)


def test_make_main_waits(show, tmdb):
    from app.servers import swap

    show.start()
    with session_scope() as db, pytest.raises(swap.Busy, match="Fresh TMDB stills"), swap.quiet(db):
        pass


# -- TMDB doesn't answer --------------------------------------------------------------------


@pytest.mark.parametrize("what", ["list", "picture"])
def test_tmdb_not_answering_isnt_nothing_new(show, tmdb, what):
    show.send(0)
    before = show.all()
    tmdb.stills = [jpeg(50), jpeg(51)]
    tmdb.down = "list" if what == "list" else f"/{hash(tmdb.stills[1])}.jpg"
    r = show.fresh()
    assert counts(r) == only(failed=2) and "TMDB" in r["why"] and show.all() == before
    failed = show.client.get("/api/queue").json()["failed"]
    assert all(j["fresh"] for j in failed)  # Activity says to press Fresh TMDB stills again, not Lay out
    assert len(failed) == 2
    # Retry, or the button again.
    tmdb.down = None
    if what == "list":
        assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 2
        drain()
        r = show.result()
    else:
        r = show.fresh()
    assert counts(r) == only(changed=2) and r["why"] is None
    assert show.client.get("/api/queue").json()["failed"] == []


def test_what_an_interrupted_try_downloaded_is_still_new(show, tmdb, monkeypatch):
    tmdb.stills = [jpeg(50)]
    show.fresh()
    tmdb.stills = [jpeg(51), jpeg(50)]
    from app import pipeline

    real = pipeline.save
    monkeypatch.setattr(pipeline, "save", lambda *a, **k: 1 / 0)
    assert counts(show.fresh()) == only(failed=2)
    monkeypatch.setattr(pipeline, "save", real)
    show.client.post("/api/queue/retry", json={})
    drain()
    assert counts(show.result()) == only(changed=2) and show.still() == sha(jpeg(51))


def test_a_picture_thats_gone_from_tmdb_doesnt_stop_the_rest(show, tmdb):
    tmdb.stills = [jpeg(50), jpeg(51)]
    tmdb.gone = {f"/{hash(tmdb.stills[0])}.jpg"}
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(51))


def test_it_needs_a_key(client, fake_plex):  # noqa: F811
    found, _ = _laid_out(client, fake_plex)
    assert client.post(f"/api/shows/{found['id']}/layout", json={"refresh_tmdb": True}).status_code == 409


def test_a_still_tmdb_added_is_noticed_however_low_it_ranks(show, tmdb):
    """Only its best few are downloaded, and a new one has no votes yet."""
    tmdb.stills = [jpeg(n) for n in range(50, 57)]
    show.fresh()
    assert len(set(tmdb.downloads)) == 4
    assert counts(show.fresh()) == only(same=2)
    tmdb.stills = [*tmdb.stills, jpeg(90)]
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(90))
    assert counts(show.fresh()) == only(same=2)


# -- where the text goes ----------------------------------------------------------------------


def zone(card):
    return card["version"]["layers"]["zone"]


def test_automatic_keeps_clear_of_faces(show, tmdb):
    tmdb.stills = [picture(50, RED)]
    assert counts(show.fresh()) == only(changed=2)
    assert zone(show.card()).endswith("right") and "pick_a_still" not in show.card()["version"]["flags"]


def test_automatic_tries_the_other_tmdb_stills(show, tmdb):
    """The best four are full of faces: one further down the list has room."""
    tmdb.stills = [*(picture(n, BLUE) for n in range(50, 55)), picture(60)]
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(tmdb.stills[-1])


def test_automatic_leaves_a_good_card_when_the_new_still_has_no_room(show, tmdb):
    tmdb.stills = [jpeg(50), jpeg(51)]
    show.fresh()
    before = show.all()
    tmdb.stills = [picture(52, BLUE), *tmdb.stills]
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_automatic_with_faces_everywhere_covers_the_least(show, tmdb):
    tmdb.stills = [picture(50, BLUE), picture(51, PINK)]
    r = show.fresh()
    assert counts(r) == only(changed=2, needs_still=2)
    v = show.card()["version"]
    assert show.still() == sha(tmdb.stills[1]) and v["layers"]["zone"].endswith("right") and "pick_a_still" in v["flags"]
    before = show.all()
    assert counts(show.fresh()) == only(same=2, needs_still=2) and show.all() == before


def test_a_chosen_spot_uses_the_still_with_room_there(show, tmdb):
    show.position("bottom_left")
    tmdb.stills = [picture(50, RED), picture(51, GREEN)]
    assert counts(show.fresh()) == only(changed=2)
    assert show.still() == sha(tmdb.stills[1]) and zone(show.card()) == "bottom_left"


def test_a_chosen_spot_with_room_on_no_still_keeps_the_card(show, tmdb):
    show.position("bottom_left")
    show.send(0)
    before = show.all()
    tmdb.stills = [picture(n, RED) for n in range(50, 56)]
    for _ in range(2):
        assert counts(show.fresh()) == only(same=2, needs_still=2) and show.all() == before
        assert "pick_a_still" in show.get()["seasons"][0]["episodes"][0]["flags"]
    # Picking one by hand settles it.
    v = show.card()["version"]
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": v["layers"]})
    assert "pick_a_still" not in show.card()["version"]["flags"]


def without_cards(show):
    with session_scope() as db:
        for i in show.cards:
            db.delete(db.get(Card, i))


def cards_now(show):
    return [show.client.get(f"/api/cards/{e['card_id']}").json() for e in show.get()["seasons"][0]["episodes"] if e["card_id"]]


def test_a_chosen_spot_and_no_card_tries_the_other_sources(show, tmdb):
    show.position("bottom_left")
    without_cards(show)
    tmdb.stills = [picture(50, RED)]
    assert counts(show.fresh()) == only(made=2)
    for card in cards_now(show):
        assert card["version"]["analysis"]["still_source"] == "plex" and zone(card) == "bottom_left"
        assert "pick_a_still" not in card["version"]["flags"]


def test_a_chosen_spot_and_no_card_moves_the_text_as_a_last_resort(show, tmdb):
    show.position("bottom_left")
    without_cards(show)
    with session_scope() as db:
        db.query(Still).delete()
        settings_store.put(db, settings_store.STILLS_USE_PLEX_KEY, "0")
        settings_store.put(db, settings_store.FRAMES_KEY, "0")
    tmdb.stills = [picture(50, RED)]
    assert counts(show.fresh()) == only(made=2, needs_still=2)
    for card in cards_now(show):
        assert zone(card).endswith("right") and {"pick_a_still", "position_moved"} <= set(card["version"]["flags"])


def test_lay_out_all_again_still_moves_the_text(show, tmdb):
    """The strict rule is only for Fresh TMDB stills."""
    show.position("bottom_left")
    with session_scope() as db:
        settings_store.put(db, settings_store.STILLS_USE_PLEX_KEY, "0")
        db.query(Still).delete()
    tmdb.stills = [picture(50, RED)]
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    drain()
    flags = show.card()["version"]["flags"]
    assert zone(show.card()).endswith("right") and "position_moved" in flags and "pick_a_still" not in flags


# -- AI placement ---------------------------------------------------------------------------------


@pytest.fixture
def llm(show, monkeypatch):
    from app.imaging import layout

    monkeypatch.setattr(layout, "TARGET_CONTRAST", 0.0)

    def reply(_r):
        content = {"left_half_color": "red", "zone": "bottom_left", "pick": len(http.requests), "reason": "Calm."}
        return 200, {"choices": [{"message": {"content": json.dumps(content)}}]}

    with FakeHTTP({("POST", "/v1/chat/completions"): reply}) as http:
        show.client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": http.url})
        with session_scope() as db:
            db.query(AIModel).update({"supports_vision": True, "is_default": True})
            settings_store.put(db, settings_store.PLACEMENT_KEY, "ai")
        http.requests.clear()
        yield http


def test_the_ai_picks_only_from_tmdb_stills(show, tmdb, llm):
    tmdb.stills = [picture(50, RED)]
    n = show.client.get(f"/api/shows/{show.id}/layout/count?fresh=true").json()
    assert (n["episodes"], n["ai_requests"]) == (2, 2)
    assert counts(show.fresh()) == only(changed=2) and len(llm.requests) == 2
    v = show.card()["version"]
    assert len({zone(show.card(i)) for i in (0, 1)}) == 2  # the first and second option it was shown, on the same picture
    assert v["layout_source"] == "vision_model" and show.source() == "tmdb" and v["layers"]["zone"].endswith("right")
    # A card left alone doesn't use one.
    assert counts(show.fresh()) == only(same=2) and len(llm.requests) == 2


def test_the_ai_isnt_asked_when_faces_are_everywhere(show, tmdb, llm):
    tmdb.stills = [picture(50, PINK)]
    assert counts(show.fresh()) == only(changed=2, needs_still=2) and not llm.requests
    v = show.card()["version"]
    assert v["layout_source"] == "rules" and {"ai_nothing_to_pick", "pick_a_still"} <= set(v["flags"])


# -- counting --------------------------------------------------------------------------------------


def test_the_counts_add_up_and_history_has_them(show, tmdb):
    """One of each: changed, the same, skipped, and one that needs a still."""
    show.position("bottom_left")
    with session_scope() as db:
        db.get(Episode, show.get()["seasons"][0]["episodes"][2]["id"]).title = "A Real Title"
    show.client.post(f"/api/shows/{show.id}/layout", json={})
    drain()
    doc = show.card()["version"]["layers"]
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": doc})
    tmdb.stills = {2: [picture(50, RED)], 3: [jpeg(51)]}
    r = show.fresh()
    assert counts(r) == only(changed=1, same=1, needs_still=1) and r["skipped"] == {"by_hand": 1}
    event = next(e for e in show.client.get(f"/api/events?show_id={show.id}").json()["events"] if e["action"] == "fresh_stills")
    assert event["details"]["changed"] == 1 and event["details"]["left"] == 0
    with session_scope() as db:
        assert db.query(Event).filter(Event.action == "fresh_stills").count() == 1


def test_a_deleted_card_doesnt_keep_the_page_waiting(show, tmdb):
    show.start()
    without_cards(show)
    assert show.result()["left"] == 0


def test_pressing_it_twice_queues_once(show, tmdb):
    show.start()
    assert show.start()["queued"] == 0
    with session_scope() as db:
        assert db.query(Job).filter(Job.run_id.is_not(None)).count() == 2
        assert db.get(Show, show.id) is not None and fresh_stills.was(db) == dict.fromkeys(show.cards, "needs_review")


# -- odd stills and answers --------------------------------------------------------------------


def path(data):
    return f"/{hash(data)}.jpg"


def test_a_still_found_before_a_failure_is_still_new_with_the_button_too(show, tmdb):
    """The new still has no room, and TMDB goes down while the others are tried."""
    show.position("bottom_left")
    tmdb.stills = [picture(n, RED) for n in range(50, 54)] + [jpeg(60)]
    show.fresh()
    assert show.still() == sha(jpeg(60))
    with session_scope() as db:  # so the last one has to be fetched again
        db.query(Still).filter(Still.original_sha256 == sha(jpeg(60))).update({"hidden": True})
    tmdb.stills = [picture(70, RED), *tmdb.stills[1:4], picture(71, RED), jpeg(61)]
    with session_scope() as db:
        for ep in show.episodes:
            db.get(Episode, ep).tmdb_listed = [path(p) for p in tmdb.stills[1:]]
        for c in show.cards:
            db.get(Card, c).approve()
    from app.models import CardVersion
    with session_scope() as db:
        plex = db.query(Still).filter(Still.source == "plex").first()
        for c in show.cards:
            db.get(CardVersion, db.get(Card, c).current_version_id).still_id = plex.id
    tmdb.down = path(jpeg(61))
    assert counts(show.fresh()) == only(failed=2) and show.all()[0][0] == "approved"
    tmdb.down = None
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(61))


def test_a_crash_then_the_button_again_uses_the_new_still(show, tmdb, monkeypatch):
    from app import pipeline

    tmdb.stills = [jpeg(50)]
    show.fresh()
    tmdb.stills, real = [jpeg(51), jpeg(50)], pipeline.save
    monkeypatch.setattr(pipeline, "save", lambda *a, **k: 1 / 0)
    assert counts(show.fresh()) == only(failed=2)
    monkeypatch.setattr(pipeline, "save", real)
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(51))


@pytest.mark.parametrize("how", ["gone", "cut"])
def test_a_low_still_that_couldnt_be_read_is_tried_again(show, tmdb, how):
    tmdb.stills = [jpeg(n) for n in range(50, 55)]
    show.fresh()
    tmdb.stills = [*tmdb.stills, jpeg(90)]
    tmdb.gone, tmdb.cut = ({path(jpeg(90))}, None) if how == "gone" else (set(), path(jpeg(90)))
    assert counts(show.fresh()) == only(same=2)
    tmdb.gone, tmdb.cut = set(), None
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(90))


def test_an_unreadable_best_still_at_the_first_look_is_new_later(show, tmdb):
    """Also when that first look was an ordinary layout's."""
    tmdb.stills, tmdb.cut = [jpeg(50), jpeg(51)], path(jpeg(50))
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True, "refresh_stills": True})
    drain()
    show.fresh()
    assert show.still() == sha(jpeg(51))
    tmdb.cut = None
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(50))


def test_a_new_still_behind_dozens_of_others_is_noticed(show, tmdb):
    tmdb.stills = [jpeg(n) for n in range(50, 75)]
    show.fresh()
    tmdb.stills = [*tmdb.stills, jpeg(90)]
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(90))


def test_votes_that_move_a_still_up_dont_make_it_new(show, tmdb):
    tmdb.stills = [jpeg(n) for n in range(50, 56)]
    show.fresh()
    before = show.all()
    tmdb.stills.reverse()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_a_show_tmdb_doesnt_know_says_so(show, tmdb):
    tmdb.show = None
    with session_scope() as db:
        db.get(Show, show.id).tmdb_id = None
    r = show.fresh()
    assert counts(r) == only(same=2) and r["unknown_show"]
    tmdb.show, tmdb.stills = 5001, [jpeg(n) for n in range(50, 58)]
    r = show.fresh()
    assert counts(r) == only(changed=2) and not r["unknown_show"]
    assert len(set(tmdb.downloads)) == 4  # that was the first look at its list, so the lower ones aren't taken for new


def test_the_media_server_not_answering_isnt_a_face_on_every_still(show, tmdb, monkeypatch):
    from app import stills
    from app.servers.base import ServerError

    show.position("bottom_left")
    without_cards(show)
    with session_scope() as db:
        db.query(Still).delete()
    tmdb.stills, real = [picture(50, RED)], stills.fetch_plex_choices

    def down(*_a, **_k):
        raise ServerError("Can't reach Plex")

    monkeypatch.setattr(stills, "fetch_plex_choices", down)
    from app.plex.client import PlexClient
    image = PlexClient.image
    monkeypatch.setattr(PlexClient, "image", down)
    r = show.fresh()
    assert counts(r) == only(failed=2) and "Can't reach Plex" in r["why"]
    monkeypatch.setattr(stills, "fetch_plex_choices", real)
    monkeypatch.setattr(PlexClient, "image", image)
    assert counts(show.fresh()) == only(made=2)


# Other jobs of a card that waits


@pytest.mark.parametrize(("kind", "status"), [("apply", "approved"), ("layout", "failed")])
def test_retry_leaves_a_waiting_card_to_its_turn(show, tmdb, kind, status):
    fail(show.cards[0], kind, status)
    before = show.all()
    show.start()
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 0
    drain()
    assert show.all() == before
    # What failed before still did, so it's still in Activity.
    assert len(show.client.get("/api/queue").json()["failed"]) == 1


def test_a_changed_card_clears_an_older_failed_layout(show, tmdb):
    fail(show.cards[0], "layout", "failed")
    tmdb.stills = [jpeg(50)]
    show.fresh()
    assert show.client.get("/api/queue").json()["failed"] == [] and show.all()[0][0] == "needs_review"


def test_clearing_a_failure_while_the_card_waits(show, tmdb):
    fail(show.cards[0], "layout", "failed")
    show.start()
    show.client.post("/api/queue/clear", json={})
    assert show.all()[0][0] == "queued"
    drain()
    assert show.all()[0][0] == "needs_review"


def test_a_change_on_another_server_while_the_card_waits_isnt_lost(show, tmdb):
    from app.servers import links

    show.send(0)
    with session_scope() as db:
        server = MediaServer(name="Other", base_url="http://other.invalid", token="x", kind="jellyfin", role="extra")
        db.add(server)
        db.flush()
        db.add(EpisodeLink(episode_id=show.episodes[0], server_id=server.id, remote_id="9", state=links.ARTIST, artist_there=True,
                           sent_version_id=db.get(Card, show.cards[0]).current_version_id))
    show.start()
    with session_scope() as db:
        links.settle_artists(db)  # AURA doesn't have that card any more
    drain()
    assert show.all()[0][0] == "stale"


def test_cancelling_after_a_new_default_style_leaves_nothing_behind(show, tmdb):
    show.send(0)
    before = show.all()
    show.start()
    show.client.put("/api/settings/title-style", json={"defaults": {"label_weight": 800}, "redo": True})
    show.client.post("/api/queue/cancel", json={})
    assert show.all() == before


def test_history_and_storage_keep_the_counts_right(show, tmdb):
    from datetime import timedelta

    from app import storage

    tmdb.stills = {1: [jpeg(50)], 2: [jpeg(51)]}
    tmdb.down = path(jpeg(51))
    assert counts(show.fresh()) == only(changed=1, failed=1)
    with session_scope() as db:
        for job in db.query(Job).filter(Job.run_id.is_not(None)):
            job.finished_at -= timedelta(days=400)
    with session_scope() as db:
        storage.compact_database(db)
    tmdb.down = None
    show.client.post("/api/queue/retry", json={})
    drain()
    assert counts(show.result()) == only(changed=2)
    show.start()
    without_cards(show)
    event = next(e for e in show.client.get("/api/events").json()["events"] if e["action"] == "fresh_stills")
    assert event["details"]["left"] == 0


# Rules that had no test of their own


def test_an_artists_card_or_a_skip_that_arrives_while_a_card_waits(show, tmdb):
    tmdb.stills, before = [jpeg(50)], show.all()
    show.start()
    with session_scope() as db:
        ep = db.get(Episode, show.episodes[0])
        settings_store.put(db, settings_store.AURA_ON_KEY, "1")
        settings_store.put(db, settings_store.AURA_URL_KEY, "http://aura.invalid")
        db.add(ArtistCard(episode_id=ep.id, creator="mia", set_id="1", set_title="Set", image_id="i", on_server=True, judged_thumb=ep.server_thumb))
    worker.process_one()
    with session_scope() as db:
        db.get(Show, show.id).skipped_seasons = [1]
    drain()
    r = show.result()
    assert (r["skipped"]["artist"], r["skipped"]["skipped"], r["changed"]) == (1, 1, 0)
    assert [c[1] for c in show.all()] == [c[1] for c in before] and show.all()[1] == before[1]


def test_a_card_meant_to_go_out_again_waits_in_review_when_its_picture_changes(show, tmdb, fake_plex):
    show.send(0)
    with session_scope() as db:
        db.get(Card, show.cards[0]).send_again = True
    tmdb.stills, uploads = [jpeg(50)], len(fake_plex.uploads)
    show.fresh()
    assert show.all()[0][0] == "needs_review" and not show.all()[0][5] and len(fake_plex.uploads) == uploads


def test_a_restart_after_the_card_was_done_doesnt_do_it_twice(show, tmdb):
    tmdb.stills = [jpeg(50)]
    show.fresh()
    versions = [show.card(i)["version"]["version_no"] for i in (0, 1)]
    with session_scope() as db:
        for job in db.query(Job).filter(Job.run_id.is_not(None)):
            job.status = "running"
        db.query(Still).update({"tmdb_new": True})
    tmdb.stills = [jpeg(51)]
    worker.recover()
    drain()
    assert [show.card(i)["version"]["version_no"] for i in (0, 1)] == versions and counts(show.result()) == only(changed=2)


def test_two_at_once_queue_it_once(show, tmdb, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    both, real = threading.Barrier(2, timeout=0.5), fresh_stills._split

    def split(*a):
        out = real(*a)
        try:
            both.wait()  # without `write_alone` both get here before either has queued anything
        except threading.BrokenBarrierError:
            pass
        return out

    monkeypatch.setattr(fresh_stills, "_split", split)
    with ThreadPoolExecutor(2) as pool:
        queued = sorted(r["queued"] for r in pool.map(lambda _: show.start(), range(2)))
    assert queued == [0, 2]


def test_nothing_new_doesnt_look_at_where_the_text_is(show, tmdb):
    """The show's spot was changed after the card was made. With nothing new it's still left completely alone."""
    tmdb.stills = [picture(50, RED)]
    show.fresh()
    show.position("bottom_left")
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_an_upload_doesnt_make_a_new_still_old(show, tmdb):
    tmdb.stills = [jpeg(50)]
    show.fresh()
    show.client.post(f"/api/episodes/{show.episodes[0]}/stills/upload", content=jpeg(51), headers={"Content-Type": "image/jpeg", "X-FrameTxt": "1"})
    tmdb.stills = [jpeg(50), jpeg(51)]
    assert counts(show.fresh()) == only(changed=2) and show.still() == sha(jpeg(51))


def test_a_card_on_the_servers_copy_of_tmdbs_still_stays(show, tmdb):
    before = show.all()
    from app import assets
    from app.models import Asset
    with session_scope() as db:
        asset = db.get(Asset, db.query(Still).filter(Still.episode_id == show.episodes[0]).first().asset_id)
        whole = assets.abs_path(asset).read_bytes()
    tmdb.stills = {1: [whole], 2: []}
    assert counts(show.fresh()) == only(same=2) and show.all() == before


@pytest.mark.parametrize("clear", [True, False])
def test_a_new_still_without_room_and_the_cards_own(show, tmdb, clear):
    """It stays when its text is clear of faces, though another TMDB still scores higher. Otherwise that one is used."""
    from app.models import CardVersion

    mine, other = picture(50, RED), jpeg(51)
    tmdb.stills = [mine]
    show.fresh()
    with session_scope() as db:
        for c in show.cards:
            v = db.get(CardVersion, db.get(Card, c).current_version_id)
            v.layers = {**v.layers, "zone": "bottom_right" if clear else "bottom_left"}
    for ep in show.episodes:
        tmdb.stills = [mine, other]
        show.client.post(f"/api/episodes/{ep}/stills/tmdb")
    with session_scope() as db:
        db.query(Still).filter(Still.original_sha256 == sha(other)).update({"quality_score": 1.0})
    tmdb.stills = [mine, other, picture(52, BLUE)]
    assert counts(show.fresh()) == (only(same=2) if clear else only(changed=2))
    assert show.still() == sha(mine if clear else other)


def test_the_text_moves_off_the_face_on_the_editors_still_as_before(show, tmdb):
    """The editor's Fresh TMDB still: the picture goes on a draft, and saving it changes the card."""
    tmdb.stills = [picture(50, RED)]
    got = show.client.post(f"/api/episodes/{show.episodes[0]}/stills/tmdb").json()
    draft = show.client.post(f"/api/cards/{show.cards[0]}/draft", json={"still_id": got["added"][0], "zone": "auto"}).json()
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": draft["doc"]})
    assert show.still() == sha(tmdb.stills[0]) and show.card()["version"]["layout_source"] == "user"


def test_no_requests_are_counted_without_a_model(show, tmdb):
    with session_scope() as db:
        settings_store.put(db, settings_store.PLACEMENT_KEY, "ai")
    assert show.client.get(f"/api/shows/{show.id}/layout/count?fresh=true").json()["ai_requests"] == 0


def test_a_new_still_that_had_its_turn_isnt_new_any_more(show, tmdb):
    show.position("bottom_left")
    tmdb.stills = [jpeg(50)]
    show.fresh()
    tmdb.stills = [picture(51, RED), jpeg(50)]
    assert counts(show.fresh()) == only(same=2)
    show.position("auto")  # it would fit now, but nothing is new
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


# -- Retry, marks and what else can happen to a card that waits --------------------------------


@pytest.mark.parametrize("kind", ["apply", "layout"])
def test_retrying_everything_doesnt_queue_a_card_twice(show, tmdb, kind):
    """The run failed first, then sending the card did: a card nobody reviewed mustn't go out."""
    tmdb.stills, tmdb.down = [jpeg(50)], "list"
    show.fresh()
    fail(show.cards[0], kind, "approved" if kind == "apply" else "failed")
    tmdb.down = None
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 2
    with session_scope() as db:
        assert db.query(Job).filter(Job.card_id == show.cards[0], Job.status == "queued").count() == 1
    drain()
    assert show.all()[0][0] == "needs_review" and show.all()[0][2] is None


def weight(show, i):
    return next(ly for ly in show.card(i)["version"]["layers"]["layers"] if ly.get("id") == "label")["weight"]


@pytest.mark.parametrize("when", ["waiting", "running"])
@pytest.mark.parametrize("stills", [[], [jpeg(50)]])
def test_a_title_style_saved_for_the_show_meanwhile_reaches_every_card(show, tmdb, stills, when, monkeypatch):
    tmdb.stills = stills

    def save():
        style = show.client.get(f"/api/shows/{show.id}/style").json()["style"]
        res = show.client.put(f"/api/shows/{show.id}/style", json={"style": {**style, "label_weight": 800}, "apply": True}).json()
        assert res["queued"]["queued"] == 2

    show.start()
    if when == "waiting":
        save()
    else:
        real, saved = tmdb.episode_stills, []

        def during(*a):
            if not saved:
                saved.append(save())
            return real(*a)

        monkeypatch.setattr(tmdb, "episode_stills", during)
    drain()
    assert [weight(show, i) for i in (0, 1)] == [800, 800] and all(c[0] == "needs_review" for c in show.all())
    # A card made anew after the style was saved has it already.
    versions = [show.card(i)["version"]["version_no"] for i in (0, 1)]
    assert versions == ([2, 2] if when == "waiting" or not stills else [3, 2])


@pytest.mark.parametrize(("kind", "part", "result"), [
    ("not_found", "current", only(made=2, needs_still=2)), ("unreachable", "current", only(failed=2)), ("unreachable", "choices", only(failed=2)),
    ("not_found", "choices", only(made=2, needs_still=2)), ("not_found", "list", only(made=2, needs_still=2)), ("unreachable", "list", only(failed=2)),
])
def test_a_missing_picture_on_the_server_isnt_the_server_not_answering(show, tmdb, monkeypatch, kind, part, result):
    from app.servers.base import ServerError
    from app.servers.plex import PlexServerClient

    show.position("bottom_left")
    without_cards(show)
    with session_scope() as db:
        db.query(Still).delete()
    tmdb.stills = [picture(50, RED)]

    def no(*_a, **_k):
        raise ServerError("No picture", kind=kind)

    choice = {"url": "/other", "uploaded": False, "selected": False, "provider": ""}
    monkeypatch.setattr(PlexServerClient, "thumb_choices", no if part == "list" else lambda *_a: [choice] if part == "choices" else [])
    monkeypatch.setattr(PlexServerClient, "choice_image", no)
    if part == "current":
        monkeypatch.setattr(PlexServerClient, "image", no)
    else:
        monkeypatch.setattr(PlexServerClient, "image", lambda *_a, **_k: type("R", (), {"content": picture(5, RED)}))
    assert counts(show.fresh()) == result


def test_more_new_stills_than_it_downloads_dont_change_the_card_again(show, tmdb):
    show.fresh()  # TMDB has none yet
    tmdb.stills = [jpeg(n) for n in range(50, 80)]
    assert counts(show.fresh()) == only(changed=2)
    show.send(0)
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_the_same_picture_from_further_down_the_list_isnt_a_change(show, tmdb):
    from app import assets
    from app.models import Asset

    with session_scope() as db:
        asset = db.get(Asset, db.query(Still).filter(Still.episode_id == show.episodes[0]).first().asset_id)
        whole = assets.abs_path(asset).read_bytes()
    show.send(0)
    before = show.all()
    tmdb.stills = {1: [*(picture(n, BLUE) for n in range(50, 54)), whole]}
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_an_upload_stays_when_tmdb_has_the_same_picture(show, tmdb):
    show.client.post(f"/api/episodes/{show.episodes[0]}/stills/upload", content=jpeg(50), headers={"Content-Type": "image/jpeg", "X-FrameTxt": "1"})
    show.client.post(f"/api/episodes/{show.episodes[0]}/stills/tmdb")
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    drain()
    tmdb.stills = [jpeg(50)]
    show.client.post(f"/api/episodes/{show.episodes[0]}/stills/tmdb")
    assert show.source() == "upload"
    tmdb.stills = [jpeg(51), jpeg(50)]
    assert show.fresh()["skipped"]["by_hand"] == 1 and show.still() == sha(jpeg(50))


def test_the_mark_goes_when_the_card_has_room_after_all(show, tmdb):
    tmdb.stills = [picture(50, RED)]
    show.fresh()
    show.position("bottom_left")
    tmdb.stills = [picture(51, RED), *tmdb.stills]
    assert counts(show.fresh()) == only(same=2, needs_still=2)
    show.position("auto")
    before = show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before


def test_an_unknown_show_is_said_for_first_cards_too(show, tmdb):
    without_cards(show)
    tmdb.show = None
    with session_scope() as db:
        db.get(Show, show.id).tmdb_id = None
    r = show.fresh()
    assert counts(r) == only(made=2) and r["unknown_show"]


def test_the_mark_goes_when_the_new_stills_have_no_room_but_the_cards_own_does(show, tmdb):
    show.position("bottom_left")
    tmdb.stills = [picture(50, RED)]
    show.fresh()  # no room there, so the cards on Plex's stills are marked
    show.position("bottom_right")
    assert counts(show.fresh()) == only(changed=2)
    show.position("bottom_left")
    tmdb.stills = [picture(51, RED), *tmdb.stills]
    assert counts(show.fresh()) == only(same=2, needs_still=2)
    show.position("bottom_right")
    tmdb.stills = [picture(52, GREEN), *tmdb.stills]
    assert counts(show.fresh()) == only(same=2) and "pick_a_still" not in show.card()["version"]["flags"]


def test_retry_puts_the_card_back_as_it_is_now(show, tmdb):
    """The card was sent after the run failed."""
    tmdb.down = "list"
    show.fresh()
    show.send(0)
    before, tmdb.down = show.all(), None
    show.client.post("/api/queue/retry", json={})
    drain()
    assert before[0][0] == "applied" and show.all() == before


def test_retry_leaves_a_card_that_waits_for_a_newer_run(show, tmdb):
    tmdb.down, before = "list", show.all()
    show.fresh()
    tmdb.down = None
    show.start()
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 0
    drain()
    assert show.all() == before


def test_text_that_has_to_move_stays_on_tmdbs_still(show, tmdb, monkeypatch):
    """No still has room at the chosen spot, and the server's scores higher."""
    from app.servers.plex import PlexServerClient

    show.position("bottom_left")
    without_cards(show)
    with session_scope() as db:
        db.query(Still).delete()
        settings_store.put(db, settings_store.STILLS_PREFER_KEY, "plex")
    tmdb.stills = [picture(50, RED)]
    monkeypatch.setattr(PlexServerClient, "thumb_choices", lambda *_a: [])
    monkeypatch.setattr(PlexServerClient, "image", lambda *_a, **_k: type("R", (), {"content": picture(5, RED)}))
    assert counts(show.fresh()) == only(made=2, needs_still=2)
    with session_scope() as db:
        stills = {s.source: s.quality_score for s in db.query(Still).filter(Still.episode_id == show.episodes[0])}
    assert stills["plex"] > stills["tmdb"] and cards_now(show)[0]["version"]["analysis"]["still_source"] == "tmdb"


def test_clearing_a_failure_keeps_a_new_default_style_for_the_waiting_card(show, tmdb):
    fail(show.cards[0], "layout", "failed")
    show.start()
    with session_scope() as db:
        db.get(Card, show.cards[0]).redo_after = True
    show.client.post("/api/queue/clear", json={})
    assert show.all()[0][6]


# -- more of what happens while a card waits ---------------------------------------------------


@pytest.mark.parametrize("how", ["fresh", "again", "again_waiting"])
def test_retry_doesnt_send_a_card_made_anew_since(show, tmdb, fake_plex, monkeypatch, how):
    """Sending it failed, and then it got another picture nobody has reviewed. A card that's still approved is sent."""
    from app.plex_apply import ApplyError

    real = worker.apply_card

    def down(*_a, **_k):
        raise ApplyError("Can't reach Plex", "unreachable")

    monkeypatch.setattr(worker, "apply_card", down)
    show.send(0, 1)
    monkeypatch.setattr(worker, "apply_card", real)
    assert [c[0] for c in show.all()] == ["approved", "approved"]
    tmdb.stills, uploads = {1: [jpeg(50)]}, len(fake_plex.uploads)
    if how == "fresh":
        assert counts(show.fresh()) == only(changed=1, same=1)
    else:
        assert show.client.post(f"/api/episodes/{show.episodes[0]}/layout", json={"force": True}).status_code == 200
        if how == "again":
            drain()
    assert show.all()[0][0] == ("queued" if how == "again_waiting" else "needs_review")
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 1
    drain()
    show.client.post("/api/queue/retry", json={})  # what a busy card kept is looked at as the card is now
    drain()
    assert [c[0] for c in show.all()] == ["needs_review", "applied"] and len(fake_plex.uploads) == uploads + 1
    assert show.client.get("/api/queue").json()["failed"] == []


def test_the_mark_goes_when_tmdb_adds_the_cards_own_picture(show, tmdb):
    from app import assets
    from app.models import Asset

    spot = zone(show.card())
    show.position(spot)
    with session_scope() as db:
        asset = db.get(Asset, db.query(Still).filter(Still.episode_id == show.episodes[0]).first().asset_id)
        whole = assets.abs_path(asset).read_bytes()
    blocked = picture(50, BLUE)
    tmdb.stills = {1: [blocked]}
    assert counts(show.fresh()) == only(same=2, needs_still=1)
    tmdb.stills = {1: [blocked, whole]}
    assert counts(show.fresh()) == only(same=2) and "pick_a_still" not in show.card()["version"]["flags"]


@pytest.mark.parametrize("left", ["nothing", "unusable"])
def test_the_mark_goes_when_tmdb_has_no_still_any_more(show, tmdb, left):
    """The card is on the server's still, and its text has room. Stills that are listed but gone are no stills either."""
    show.position(zone(show.card()))
    listed = [jpeg(n) for n in range(60, 67)] if left == "unusable" else []
    tmdb.stills, tmdb.gone = {1: [picture(50, BLUE), *listed]}, {path(p) for p in listed}
    assert counts(show.fresh()) == only(same=2, needs_still=1)
    with session_scope() as db:
        db.query(Still).filter(Still.source == "tmdb").delete()
    tmdb.stills, before = {1: listed}, show.all()
    assert counts(show.fresh()) == only(same=2) and show.all() == before
    assert "pick_a_still" not in show.card()["version"]["flags"]


def test_a_layout_that_works_leaves_the_failed_look_to_retry(show, tmdb):
    tmdb.down = "list"
    show.fresh()
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    drain()
    assert len(show.client.get("/api/queue").json()["failed"]) == 2
    tmdb.down, tmdb.stills = None, [jpeg(50)]
    show.client.post("/api/queue/retry", json={})
    drain()
    assert counts(show.result()) == only(changed=2) and show.client.get("/api/queue").json()["failed"] == []


def test_cancelling_a_card_that_was_done_right_before_a_restart_still_counts_it(show, tmdb):
    tmdb.stills = [jpeg(50)]
    show.fresh()
    with session_scope() as db:
        for job in db.query(Job).filter(Job.run_id.is_not(None)):
            job.status = "running"
    worker.recover()
    show.client.post("/api/queue/cancel", json={})
    r = show.result()
    assert (r["changed"], r["cancelled"]) == (2, 0) and show.all()[0][0] == "needs_review"


def test_a_layout_asked_for_meanwhile_is_queued_as_the_job_ends(show, tmdb, monkeypatch):
    """In one go, so a restart in between can't lose it."""
    show.start()
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    monkeypatch.setattr(worker, "_style_changed", lambda *_a: (_ for _ in ()).throw(SystemExit))
    with pytest.raises(SystemExit):
        worker.process_one()  # stopped right after the job ended
    with session_scope() as db:
        assert db.query(Job).filter(Job.card_id == show.cards[0], Job.status == "queued", Job.run_id.is_(None)).count() == 1


def test_a_chosen_spot_uses_the_best_still_with_room(show, tmdb):
    show.position("bottom_left")
    tmdb.stills = [jpeg(50), jpeg(51)]
    for ep in show.episodes:
        show.client.post(f"/api/episodes/{ep}/stills/tmdb")
    for best in (0, 1):
        with session_scope() as db:
            for s in db.query(Still).filter(Still.source == "tmdb"):
                s.quality_score, s.tmdb_new = (1.0 if s.original_sha256 == sha(tmdb.stills[best]) else 0.1), True
        show.fresh()
        assert show.still() == sha(tmdb.stills[best]) and zone(show.card()) == "bottom_left"


def test_a_change_saved_as_the_card_is_queued_keeps_its_status(show, tmdb):
    show.send(0)
    show.start()
    with session_scope() as db:  # the save had looked at the card before it was queued
        db.get(Card, show.cards[0]).status = "needs_review"
    drain()
    assert show.all()[0][0] == "needs_review"


def test_a_change_saved_while_the_card_has_its_turn_keeps_its_status(show, tmdb, monkeypatch):
    show.send(0)
    real = tmdb.episode_stills

    def during(tmdb_show, season, number):
        if number == 1:
            with session_scope() as db:
                db.get(Card, show.cards[0]).status = "needs_review"
        return real(tmdb_show, season, number)

    monkeypatch.setattr(tmdb, "episode_stills", during)
    show.fresh()
    assert show.all()[0][0] == "needs_review"


# -- Retry and sends ---------------------------------------------------------------------------


@pytest.mark.parametrize("restore", ["fails", "cancelled", "works"])
def test_restore_doesnt_approve_a_card_that_waits_in_review(show, tmdb, plex_down, restore):  # noqa: F811
    """It was sent, sending it again failed, and then it got another picture."""
    show.send(0)
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]})
    plex_down(True)
    show.send(0)
    plex_down(False)
    with session_scope() as db:  # not by hand, so the run changes it
        from app.models import CardVersion
        db.query(CardVersion).update({"layout_source": "rules"})
    tmdb.stills = [jpeg(50)]
    show.fresh()
    sent, latest = show.all()[0][2], show.all()[0][1]
    assert show.all()[0][0] == "needs_review" and sent != latest
    plex_down(restore == "fails")
    assert show.client.post(f"/api/cards/{show.cards[0]}/restore").status_code == 200
    if restore == "cancelled":
        show.client.post("/api/queue/cancel", json={})
    drain()
    plex_down(False)
    after = None if restore == "works" else sent
    assert show.all()[0][:3] == ("needs_review", latest, after)
    for _ in range(2):  # the failed Restore first
        retry(show)
    assert show.all()[0][:2] == ("needs_review", latest) and show.all()[0][2] != latest
    show.client.post(f"/api/shows/{show.id}/apply", json={})
    drain()
    assert show.all()[0][2] != latest


def test_retry_keeps_a_failed_send_while_the_card_waits_for_a_run(show, tmdb, plex_down):  # noqa: F811
    """It was laid out again for a new default style, to be sent without review. The run may leave it alone."""
    show.send(0)
    plex_down(True)
    show.client.put("/api/settings/title-style", json={"defaults": {"label_weight": 800}, "redo": True})
    drain()
    plex_down(False)
    assert show.all()[0][0] == "approved" and show.all()[0][5]
    show.start()
    retry(show)
    assert retry(show) == 1
    status, current, sent, *_ = show.all()[0]
    assert (status, sent) == ("applied", current)


def test_retry_brings_the_last_result_up_to_date(show, tmdb):
    tmdb.down = "list"
    show.fresh()
    assert show.fresh()["retry"]
    tmdb.down, tmdb.stills = None, [jpeg(50)]
    assert retry(show) == 2
    r = show.result()
    assert counts(r) == only(changed=2) and not r["retry"] and show.client.get("/api/queue").json()["failed"] == []
    with session_scope() as db:  # the first one's too, in History
        assert [e.details["retry"] for e in db.query(Event).filter(Event.action == "fresh_stills")] == [False, False]


@pytest.mark.parametrize("how", ["cleared", "key"])
def test_the_result_only_offers_a_retry_there_is(show, tmdb, monkeypatch, how):
    if how == "key":
        def refused(*_a):
            raise TMDBError("TMDB refused the key (401). Check it in Settings.", "unauthorized")

        monkeypatch.setattr(tmdb, "episode_stills", refused)
    else:
        tmdb.down = "list"
    r = show.fresh()
    assert r["failed"] == 2 and r["retry"] == (how == "cleared")
    show.client.post("/api/queue/clear", json={})
    assert show.result()["failed"] == 2 and not show.result()["retry"]


def test_a_card_that_is_being_sent_when_its_turn_comes_is_left_alone(show, tmdb):
    """An edit saved at the very moment it was queued, approved and sent since."""
    show.start()
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = "needs_review"
    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    show.client.post(f"/api/cards/{show.cards[0]}/apply")
    tmdb.stills, approved = [jpeg(50)], show.all()[0][1]
    drain()
    assert show.all()[0][:3] == ("applied", approved, approved) and show.result()["skipped"]["busy"] == 1


def test_a_layout_that_follows_takes_the_mark_and_its_count(show, tmdb):
    show.position("bottom_left")
    tmdb.stills = [picture(50, RED)]
    show.start()
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    drain()
    marked = sum("pick_a_still" in show.card(i)["version"]["flags"] for i in (0, 1))
    assert show.result()["needs_still"] == marked == 0


def test_retry_of_a_run_and_a_failed_send_keeps_the_send(show, tmdb, plex_down):  # noqa: F811
    """The run may leave the card alone, and then it still has to go out."""
    tmdb.down = "list"
    show.fresh()
    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    plex_down(True)
    show.client.post(f"/api/cards/{show.cards[0]}/apply")
    drain()
    plex_down(False)
    with session_scope() as db:
        db.get(Card, show.cards[0]).send_again = True
    tmdb.down = None
    assert retry(show) == 2 and show.all()[0][0] == "approved"
    assert retry(show) == 1 and show.all()[0][0] == "applied"


# -- counts and a new default style ------------------------------------------------------------


def test_the_mark_and_its_count_stay_when_the_layout_that_follows_is_cancelled(show, tmdb):
    show.position("bottom_left")
    tmdb.stills = [picture(50, RED)]
    show.start()
    show.client.post(f"/api/shows/{show.id}/layout", json={"force": True})
    worker.process_one()
    worker.process_one()
    show.client.post("/api/queue/cancel", json={})
    marked = sum("pick_a_still" in show.card(i)["version"]["flags"] for i in (0, 1))
    assert show.result()["needs_still"] == marked == 2


def test_retrying_an_older_runs_rows_brings_the_last_result_up_to_date(show, tmdb):
    tmdb.down = "list"
    first, second = show.fresh()["id"], show.fresh()["id"]
    tmdb.down, tmdb.stills = None, [jpeg(50)]
    with session_scope() as db:
        rows = [j.id for j in db.query(Job).filter(Job.run_id == first)]
    show.client.post("/api/queue/retry", json={"job_ids": rows})
    drain()
    r = show.result()
    assert r["id"] == second and counts(r) == only(changed=2) and not r["retry"]


def test_a_card_that_is_being_sent_still_gets_a_new_default_style(show, tmdb):
    show.send(0)
    show.start()
    show.client.put("/api/settings/title-style", json={"defaults": {"label_weight": 800}, "redo": True})
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = "applying"
        db.add(Job(type="apply", card_id=show.cards[0], status="queued"))
    drain()
    assert weight(show, 0) == 800


def test_a_still_tmdb_left_out_for_a_while_isnt_new(show, tmdb):
    tmdb.stills = [jpeg(i) for i in range(50, 56)]
    show.fresh()
    tmdb.stills = []
    show.fresh()
    tmdb.stills = [jpeg(i) for i in range(50, 56)]
    assert counts(show.fresh()) == only(same=2)


def test_an_edit_saved_as_the_run_starts_isnt_replaced(show, tmdb, monkeypatch):
    """The editor was drawing the card when Fresh TMDB stills was pressed: it says so, and works again afterwards."""
    from app import api_cards

    tmdb.stills = [jpeg(50)]
    real, once = api_cards._check, []

    def during(db, card, doc):
        out = real(db, card, doc)
        if not once:
            once.append(1)
            db.commit()
            show.start()
        return out

    monkeypatch.setattr(api_cards, "_check", during)
    body = {"doc": show.card()["version"]["layers"]}
    before = show.all()[0][1]
    assert show.client.post(f"/api/cards/{show.cards[0]}/versions", json=body).status_code == 409 and show.all()[0][1] == before
    drain()
    assert show.client.post(f"/api/cards/{show.cards[0]}/versions", json=body).status_code == 200
    mine = show.all()[0][1]
    show.fresh()
    assert show.all()[0][1] == mine


def test_a_layout_asked_for_right_as_the_run_ends_isnt_lost_silently(show, tmdb):
    """The run ended after the card was read: there's nothing to wait for any more, so it isn't counted as queued."""
    show.start()
    with session_scope() as db:
        card = db.get(Card, show.cards[0])
        assert fresh_stills.lay_out_after(db, card)
        db.query(Job).update({"status": "succeeded"})
        assert not fresh_stills.lay_out_after(db, card)
        db.rollback()


def test_text_that_stays_on_a_face_doesnt_say_its_clear(show, tmdb):
    """No still has room anywhere, and for one of the chosen spots that's the one with the least face in the way."""
    without_cards(show)
    with session_scope() as db:
        db.query(Still).delete()
        settings_store.put(db, settings_store.STILLS_USE_PLEX_KEY, "0")
        settings_store.put(db, settings_store.FRAMES_KEY, "0")
    tmdb.stills = [picture(50, BLUE)]
    stayed = []
    for spot in zones.ALL_ZONES:
        show.position(spot)
        with session_scope() as db:
            for card in db.query(Card).filter(Card.episode_id.in_(show.episodes)):
                db.delete(card)
        show.fresh()
        for card in cards_now(show):
            why, flags = card["version"]["reason"], card["version"]["flags"]
            stayed.append(zone(card) == spot)
            assert "clear of faces" not in why and ("another spot" in why) == ("position_moved" in flags) == (not stayed[-1]), why
            assert "pick_a_still" in flags
    assert any(stayed) and not all(stayed)
