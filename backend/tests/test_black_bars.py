"""Black bars are cut off stills (imaging/bars.py, stills.py), and nothing that relied on the whole picture breaks."""

import hashlib
import io
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakeplex import jpeg  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from test_cards import _laid_out, _move, client  # noqa: E402, F401

from app import media, stills  # noqa: E402
from app.imaging import bars  # noqa: E402

# How much of each side is a bar: (left and right, above and below).
WIDE, WIDER, FOUR_THREE, ALL_ROUND = (0, 0.128), (0, 0.178), (0.125, 0), (0.125, 0.128)
SQUARE = (0.219, 0)
SHAPES = [WIDE, WIDER, (0, 0.056), FOUR_THREE, SQUARE, ALL_ROUND]


def scene(seed=1, size=(1280, 720)) -> Image.Image:
    return Image.open(io.BytesIO(jpeg(seed, size))).convert("RGB")


def barred(img: Image.Image, shape, bar=(0, 0, 0)) -> Image.Image:
    """`img` squeezed into a frame of the same size with bars around it, as compressed as a real one."""
    w, h = img.size
    x, y = round(shape[0] * w), round(shape[1] * h)
    out = Image.new("RGB", img.size, bar)
    out.paste(img.resize((w - 2 * x, h - 2 * y)), (x, y))
    return Image.open(io.BytesIO(data(out)))


def data(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def dark(img: Image.Image, share: float) -> Image.Image:
    return img.point(lambda v: int(v * share))


def night() -> Image.Image:
    """A lamp in the dark: black above and below, fading into it."""
    img = Image.new("RGB", (1280, 720))
    d = ImageDraw.Draw(img)
    for r in range(220, 0, -4):
        d.ellipse([640 - 2 * r, 360 - r, 640 + 2 * r, 360 + r], fill=(220 - r, 200 - r * 3 // 4, 120 - r // 2))
    return img


def title_card() -> Image.Image:
    img = Image.new("RGB", (1280, 720))
    d = ImageDraw.Draw(img)
    for i in range(18):
        d.rectangle([300 + i * 38, 330, 322 + i * 38, 390], fill=(255, 255, 255))
    return img


def same_bars(found: bars.Bars, shape) -> bool:
    x, y = shape
    return max(abs(found.left - x), abs(found.right - x), abs(found.top - y), abs(found.bottom - y)) < 0.01


def has_bars(img: Image.Image) -> bool:
    """Any side of the picture that's black from end to end."""
    a = np.asarray(img.convert("L"))
    return min(np.percentile(side, 90) for side in (a[:4], a[-4:], a[:, :4], a[:, -4:])) < 16


# -- finding them ----------------------------------------------------------------------


@pytest.mark.parametrize("shape", SHAPES)
def test_bars_are_found_in_one_picture_and_in_several_frames(shape):
    assert same_bars(bars.of_picture(barred(scene(), shape)), shape)
    assert same_bars(bars.of_picture(barred(scene(), shape, bar=(16, 16, 16))), shape), "dark grey ones"
    frames = [barred(img, shape) for img in (scene(1), scene(2), dark(scene(3), 0.1), title_card(), night())]
    assert same_bars(bars.of_frames(frames), shape), "the dark ones are outvoted"


@pytest.mark.parametrize("img", [scene(), dark(scene(), 0.15), dark(scene(), 0.03), night(), title_card(), Image.new("RGB", (1280, 720))])
def test_a_dark_scene_isnt_mistaken_for_bars(img):
    assert not bars.of_picture(img)
    assert not bars.of_frames([img] * 5)
    assert not bars.of_frames([night(), title_card(), dark(scene(), 0.03), scene(4), scene(5)])


def test_bars_on_one_side_only_arent_bars():
    """The dark floor of a set, say. Real ones match."""
    img = scene()
    img.paste((0, 0, 0), (0, 620, 1280, 720))
    assert not bars.of_picture(img) and not bars.of_frames([img] * 5)


def test_too_few_frames_say_nothing():
    assert not bars.of_frames([barred(scene(1), WIDE), barred(scene(2), WIDE)])


# -- from a video ----------------------------------------------------------------------

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def video(path, size, inner=None):
    pad = f",pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2" if inner else ""
    w, h = inner or size
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=5:duration=10", "-vf", f"format=yuv420p{pad}",
         "-preset", "ultrafast", str(path)],
        check=True,
    )
    return path


@needs_ffmpeg
@pytest.mark.parametrize("size, inner, shape", [
    ((1920, 1080), (1920, 804), WIDE), ((1920, 1080), (1440, 1080), FOUR_THREE), ((3840, 2160), (3840, 1608), WIDE),
])
def test_wide_and_4_3_videos_fill_the_card(tmp_path, size, inner, shape):
    path = video(tmp_path / "clip.mp4", size, inner)
    found = media.video_shape(path, 10)
    assert same_bars(found.bars, shape) and found.width == size[0]
    frame = media.grab_still(path, 5, found)
    whole, cut = frame.whole, frame.cut
    assert whole == media.grab_frame(path, 5), "its fingerprint is the one a frame deleted before had"
    img = Image.open(io.BytesIO(cut))
    assert not has_bars(img) and abs(img.width / img.height - inner[0] / inner[1]) < 0.03
    if size[0] > 1920:  # cut from a bigger frame: still enough to fill a card without enlarging it
        assert img.width >= 1920 and img.height >= 1078
    preview = Image.open(io.BytesIO(media.grab_preview(path, 5, found, 640)))
    assert not has_bars(preview) and abs(preview.width - 640) <= 4


@needs_ffmpeg
def test_a_video_without_bars_isnt_touched(tmp_path):
    path = video(tmp_path / "clip.mp4", (1280, 720))
    found = media.video_shape(path, 10)
    assert not found.bars
    assert media.grab_still(path, 5, found) == media.Frame(media.grab_frame(path, 5))


@needs_ffmpeg
def test_a_wide_4k_video_without_bars_in_it_gives_a_big_enough_frame(tmp_path):
    path = video(tmp_path / "clip.mp4", (3840, 1608))
    found = media.video_shape(path, 10)
    frame = media.grab_still(path, 5, found)
    img = Image.open(io.BytesIO(frame.cut))
    assert not found.bars and frame.whole == media.grab_frame(path, 5)
    assert img.height >= 1078 and abs(img.width / img.height - 3840 / 1608) < 0.01


def test_bars_are_looked_for_once_per_file(tmp_path, monkeypatch):
    path, asked = tmp_path / "a.mkv", []
    path.write_bytes(b"video")
    monkeypatch.setattr(media, "grab_frame", lambda p, t, **_: asked.append(t) or data(barred(scene(int(t)), WIDE)))
    assert media.video_shape(path, 100).bars and media.video_shape(path, 100).bars
    assert len(asked) == 5
    path.write_bytes(b"another video")
    media.video_shape(path, 100)
    assert len(asked) == 10


def test_a_video_that_cant_be_read_is_asked_again_later(tmp_path, monkeypatch):
    path, now, asked = tmp_path / "a.mkv", [1000.0], []
    path.write_bytes(b"video")

    def asleep(*_a, **_k):
        asked.append(1)
        raise media.MediaError("no")

    monkeypatch.setattr(media.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(media, "grab_frame", asleep)
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(lambda _: media.video_shape(path, 100), range(8))) == {None}
    assert len(asked) == 3, "one of them looked, and stopped when enough had failed"
    monkeypatch.setattr(media, "grab_frame", lambda p, t, **_: data(barred(scene(int(t)), WIDE)))
    assert media.video_shape(path, 100) is None
    now[0] += media.TRY_AGAIN
    assert media.video_shape(path, 100).bars


def test_one_unreadable_video_doesnt_hold_up_another(tmp_path, monkeypatch):
    bad, good = tmp_path / "bad.mkv", tmp_path / "good.mkv"
    for path in (bad, good):
        path.write_bytes(b"video")
    looking, go_on = threading.Event(), threading.Event()

    def grab(path, t, **_):
        if path == bad:
            looking.set()
            assert go_on.wait(10)
            raise media.MediaError("no")
        return data(barred(scene(int(t)), WIDE))

    monkeypatch.setattr(media, "grab_frame", grab)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(media.video_shape, bad, 100)
        assert looking.wait(10)
        assert media.video_shape(good, 100).bars and not first.done()
        go_on.set()


def test_a_frame_from_a_video_that_couldnt_be_looked_at(monkeypatch):
    """Clear bars are cut anyway. Else the still is looked at again later."""
    for img, cut in ((barred(scene(), WIDE), True), (scene(), False)):
        monkeypatch.setattr(media, "grab_frame", lambda *_a, img=img, **_: data(img))
        frame = media.grab_still("a.mkv", 5, None)
        assert bool(frame.cut) == cut and frame.checked == cut


# -- in the app ------------------------------------------------------------------------


@pytest.fixture
def card(client, fake_plex):  # noqa: F811
    """A laid-out card: (its id, its episode's id)."""
    _, eps = _laid_out(client, fake_plex)
    return eps[0]["card_id"], eps[0]["id"]


def store(ep_id, source, pic, **kw):
    """The id of the still `pic` becomes, or None."""
    from app.db import session_scope
    from app.models import Episode

    with session_scope() as db:
        s = stills._store(db, db.get(Episode, ep_id), source, pic, **kw)
        return s and s.id


def before_the_update(ep_id, pic, source="tmdb", hidden=False) -> int:
    """A still saved by an older FrameTxt: whole, and never looked at. As migration 0029 leaves it."""
    from app import assets
    from app.db import session_scope
    from app.models import Still

    with session_scope() as db:
        asset = assets.save_image(db, "still", pic)
        s = Still(episode_id=ep_id, source=source, asset_id=asset.id, width=1280, height=720, quality_score=0.9, hidden=hidden,
                  original_sha256=asset.sha256)
        db.add(s)
        db.flush()
        return s.id


def get(still_id) -> Image.Image:
    from app.api_cards import still_canvas
    from app.db import session_scope

    with session_scope() as db:
        return Image.open(still_canvas(still_id, db).path)


def file_of(still_id) -> bytes:
    from app import assets
    from app.db import session_scope
    from app.models import Asset, Still

    with session_scope() as db:
        return assets.abs_path(db.get(Asset, db.get(Still, still_id).asset_id)).read_bytes()


def choices(client, card_id):  # noqa: F811
    return {s["id"]: s for s in client.get(f"/api/cards/{card_id}").json()["stills"]}


def trim(ep_id) -> int:
    from app.db import session_scope

    with session_scope() as db:
        return stills.trim_saved(db, ep_id)


def use(client, card_id, still_id):  # noqa: F811
    """Put the still on the card and save it."""
    d = client.post(f"/api/cards/{card_id}/draft", json={"still_id": still_id, "zone": "auto"}).json()
    return client.post(f"/api/cards/{card_id}/versions", json={"doc": d["doc"]}).json()["version"]


@pytest.mark.parametrize("source", ["tmdb", "plex"])
@pytest.mark.parametrize("shape", SHAPES)
def test_downloaded_stills_fill_the_card(card, source, shape):
    whole = data(barred(scene(9), shape))
    sid = store(card[1], source, whole)
    assert not has_bars(get(sid))
    assert store(card[1], source, whole) == sid, "the same picture again is the same still"


@pytest.mark.parametrize("img", [night(), scene(9)])
def test_stills_without_bars_are_kept_byte_for_byte(card, img):
    assert file_of(store(card[1], "tmdb", data(img))) == data(img)


def test_uploads_are_never_cut(client, card):  # noqa: F811
    from app.db import session_scope
    from app.models import Still

    whole = data(barred(scene(9), WIDE))
    url = f"/api/episodes/{card[1]}/stills/upload"
    sid = client.post(url, content=whole, headers={"content-type": "image/jpeg"}).json()["still_id"]
    assert file_of(sid) == whole
    trim(card[1])
    with session_scope() as db:
        db.get(Still, sid).bars_checked = False  # one uploaded before the update
    assert trim(card[1]) == 0
    assert sid in choices(client, card[0]) and file_of(sid) == whole
    # The same picture as a still from TMDB: that one is trimmed, yours isn't.
    other = data(barred(scene(10), WIDE))
    tmdb = store(card[1], "tmdb", other)
    mine = client.post(url, content=other, headers={"content-type": "image/jpeg"}).json()["still_id"]
    assert mine != tmdb and file_of(mine) == other and not has_bars(get(tmdb))
    assert store(card[1], "tmdb", other) == tmdb
    # The other way round too.
    third = data(barred(scene(11), WIDE))
    mine = client.post(url, content=third, headers={"content-type": "image/jpeg"}).json()["still_id"]
    tmdb = store(card[1], "tmdb", third)
    assert mine != tmdb and file_of(mine) == third and not has_bars(get(tmdb))


def test_uploading_a_picture_you_deleted_makes_it_your_upload(client, card):  # noqa: F811
    whole = data(barred(scene(9), WIDE))
    old = before_the_update(card[1], whole, hidden=True)
    client.post(f"/api/episodes/{card[1]}/stills/upload", content=whole, headers={"content-type": "image/jpeg"})
    assert choices(client, card[0])[old]["source"] == "upload" and file_of(old) == whole


def test_an_upload_thats_the_same_as_an_unchecked_still_stays_whole(client, card):  # noqa: F811
    """Between the update and the look through the library."""
    whole = data(barred(scene(9), WIDE))
    old = before_the_update(card[1], whole)
    client.post(f"/api/episodes/{card[1]}/stills/upload", content=whole, headers={"content-type": "image/jpeg"})
    tmdb = store(card[1], "tmdb", whole)
    trim(card[1])
    have = choices(client, card[0])
    assert have[old]["source"] == "upload" and file_of(old) == whole
    assert tmdb != old and not has_bars(get(tmdb))


def test_nothing_replaces_a_still_while_its_being_uploaded(client, card, monkeypatch):  # noqa: F811
    """From finding the same picture until it's saved, or the upload would be out of the choices again."""
    import sqlite3

    from app.config import get_settings

    whole = data(barred(scene(9), WIDE))
    old = before_the_update(card[1], whole)
    real, tried = stills.source_bonus, []

    def meanwhile(*a):  # called after the look-up, before anything is written
        con = sqlite3.connect(get_settings().db_path, timeout=0)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            con.execute("begin immediate")
        con.close()
        tried.append(True)
        return real(*a)

    monkeypatch.setattr(stills, "source_bonus", meanwhile)
    client.post(f"/api/episodes/{card[1]}/stills/upload", content=whole, headers={"content-type": "image/jpeg"})
    assert tried and old in choices(client, card[0])


def test_an_old_page_gets_the_trimmed_copy_not_your_upload(client, card):  # noqa: F811
    from app.db import session_scope
    from app.models import Still

    whole = data(barred(scene(9), WIDE))
    old = before_the_update(card[1], whole)
    trim(card[1])
    client.post("/api/storage/free", json={"what": "stills"})  # so the upload gets a row of its own
    client.post(f"/api/episodes/{card[1]}/stills/upload", content=whole, headers={"content-type": "image/jpeg"})
    with session_scope() as db:
        assert stills.in_choices(db, db.get(Still, old)).source == "tmdb"


def test_uploading_a_still_that_was_replaced_brings_it_back_whole(client, card):  # noqa: F811
    whole = data(barred(scene(9), WIDE))
    old = before_the_update(card[1], whole)
    assert trim(card[1]) == 1 and old not in choices(client, card[0])
    r = client.post(f"/api/episodes/{card[1]}/stills/upload", content=whole, headers={"content-type": "image/jpeg"}).json()
    assert choices(client, card[0])[r["still_id"]]["source"] == "upload" and file_of(r["still_id"]) == whole
    assert trim(card[1]) == 0


@pytest.mark.parametrize("source", ["tmdb", "plex", "frame"])
def test_deleted_stills_stay_deleted(client, card, source):  # noqa: F811
    cut = data(scene(9)) if source == "frame" else None
    # One deleted before the update, whole.
    before = data(barred(scene(8), WIDE))
    before_the_update(card[1], before, source, hidden=True)
    assert store(card[1], source, before, cut=cut) is None
    # One deleted since, trimmed.
    whole = data(barred(scene(9), WIDE))
    sid = store(card[1], source, whole, cut=cut)
    client.delete(f"/api/stills/{sid}")
    assert store(card[1], source, whole, cut=cut) is None
    # One from before that was replaced by its trimmed copy, and then deleted.
    old = data(barred(scene(10), WIDE))
    first = before_the_update(card[1], old, source)
    assert trim(card[1]) == 1
    now = next(i for i, s in choices(client, card[0]).items() if i > first)
    client.delete(f"/api/stills/{now}")
    assert store(card[1], source, old, cut=cut) is None
    assert client.delete(f"/api/stills/{first}").status_code == 404
    # A page opened before all that still names the whole one.
    assert client.post(f"/api/cards/{card[0]}/draft", json={"still_id": first}).status_code == 404
    assert client.post(f"/api/episodes/{card[1]}/layout", json={"still_id": first}).status_code == 404
    from app import pipeline

    with pytest.raises(pipeline.PipelineError):  # and so can a layout that was in the queue
        pipeline.run_card(card[0], still_id=first)


@pytest.mark.parametrize("saved", ["before", "since"])
@pytest.mark.parametrize("how", ["upload", "original"])
def test_a_server_picture_thats_a_card_is_never_a_still(card, monkeypatch, saved, how):
    """The two ways FrameTxt tells, for a card with black bars: Plex names an upload after its SHA-1, and the original
    that was backed up is known to be an artist's."""
    from app import assets, aura
    from app.db import session_scope
    from app.models import Episode

    theirs = data(barred(scene(9), WIDE))
    sid = before_the_update(card[1], theirs, "plex") if saved == "before" else store(card[1], "plex", theirs)
    if trim(card[1]):
        sid += 1
    names = [f"upload://posters/{hashlib.sha1(theirs).hexdigest()}"] if how == "upload" else []
    monkeypatch.setattr(stills, "_uploads", lambda *a: names)
    monkeypatch.setattr(aura, "original_is_artists", lambda *a: how == "original")
    with session_scope() as db:
        ep = db.get(Episode, card[1])
        if how == "original":
            ep.original_thumb_asset_id = assets.save_image(db, "original_thumb", theirs).id
            db.commit()
        have = stills.gather(db, ep, ep.show, stills.StillSources(None, None, None, None)).stills
        assert not has_bars(get(sid)) and sid not in [s.id for s in have]


def test_a_card_keeps_its_still_and_is_drawn_the_same_again(client, card):  # noqa: F811
    from app import assets, storage
    from app.db import session_scope
    from app.models import Asset, CardVersion

    card_id, ep_id = card
    old = before_the_update(ep_id, data(barred(scene(9), WIDE)))
    first = use(client, card_id, old)
    render = client.get(f"/api/cards/{card_id}/render", params={"v": first["id"]}).content
    assert trim(ep_id) == 1

    # The trimmed copy is in the choices in its place. The card is as it was, also when its text is moved.
    have = choices(client, card_id)
    new = max(have)
    assert old not in have and new > old and not has_bars(get(new)) and has_bars(get(old))
    assert client.get(f"/api/cards/{card_id}").json()["version"]["still_id"] == old
    d = client.post(f"/api/cards/{card_id}/draft", json={"still_id": old, "zone": "auto"}).json()
    assert d["still_id"] == old
    second = client.post(f"/api/cards/{card_id}/versions", json={"doc": _move(d["doc"], dx=0.01)}).json()["version"]
    assert second["still_id"] == old

    # Its pictures are freed: the still stays, and the older version is drawn again exactly.
    client.post("/api/storage/free", json={"what": "stills"})
    client.post("/api/storage/free", json={"what": "renders"})
    with session_scope() as db:
        version = db.get(CardVersion, first["id"])
        assert not assets.abs_path(db.get(Asset, version.render_asset_id)).exists()
        assert storage.render_path(db, version).read_bytes() == render

    # Picking the copy, or a page that still names the old one, uses the trimmed one once it's off the card.
    assert use(client, card_id, new)["still_id"] == new
    assert client.post(f"/api/cards/{card_id}/draft", json={"still_id": old, "zone": "auto"}).json()["still_id"] == new


@pytest.mark.parametrize("still", [None, "old"])
def test_laying_out_again_uses_the_trimmed_copy(client, card, still):  # noqa: F811
    from app import worker
    from app.db import session_scope
    from app.models import Still

    card_id, ep_id = card
    old = before_the_update(ep_id, data(barred(scene(9), WIDE)))
    use(client, card_id, old)
    with session_scope() as db:
        db.get(Still, old).quality_score = 1.0
    client.post(f"/api/episodes/{ep_id}/layout", json={"still_id": old} if still else {})
    while worker.process_one():
        pass
    now = client.get(f"/api/cards/{card_id}").json()["version"]["still_id"]
    assert now > old and now in choices(client, card_id) and not has_bars(get(now))


def test_a_replaced_still_no_card_uses_can_be_freed(client, card):  # noqa: F811
    old = before_the_update(card[1], data(barred(scene(9), WIDE)))
    trim(card[1])
    new = max(choices(client, card[0]))
    rows = {r["key"]: r for r in client.get("/api/storage").json()["rows"]}
    assert rows["stills"]["free"]["files"] == 1
    client.post("/api/storage/free", json={"what": "stills"})
    with pytest.raises(FileNotFoundError):
        file_of(old)
    assert file_of(new)


def test_a_file_two_episodes_share_isnt_freed_while_a_card_uses_it(client, card, fake_plex):  # noqa: F811
    """After Make main a copy of an episode has stills of its own with the same files."""
    from app.db import session_scope
    from app.models import Episode, Still

    old = before_the_update(card[1], data(barred(scene(9), WIDE)))
    use(client, card[0], old)
    with session_scope() as db:
        other = db.query(Episode).filter(Episode.id != card[1]).first().id
        db.add(Still(episode_id=other, source="tmdb", asset_id=db.get(Still, old).asset_id, hidden=True))
    trim(card[1])
    client.post("/api/storage/free", json={"what": "stills"})
    assert file_of(old)


def test_freeing_twice_keeps_an_upload_a_card_uses(client, card):  # noqa: F811
    """Its file was freed once as a replaced still's, and came back with the upload: two rows for one file."""
    whole = data(barred(scene(9), WIDE))
    before_the_update(card[1], whole)
    trim(card[1])
    client.post("/api/storage/free", json={"what": "stills"})
    mine = client.post(f"/api/episodes/{card[1]}/stills/upload", content=whole, headers={"content-type": "image/jpeg"}).json()["still_id"]
    use(client, card[0], mine)
    client.post("/api/storage/free", json={"what": "stills"})
    assert file_of(mine) == whole


def test_a_frame_whose_bars_werent_seen_is_trimmed_when_its_grabbed_again(client, card):  # noqa: F811
    img = barred(scene(7), WIDE)
    old = store(card[1], "frame", data(img))  # kept whole: nothing was found then
    cut = bars.to_jpeg(bars.trim(img, bars.of_picture(img)))
    new = store(card[1], "frame", data(img), cut=cut)
    assert new != old and old not in choices(client, card[0]) and not has_bars(get(new))
    assert store(card[1], "frame", data(img), cut=cut) == new


def test_a_frame_picked_again_after_deleting_it_stays(client, card):  # noqa: F811
    """Picked whole, while the video couldn't be looked at. Grabbing it again later cuts it, and doesn't lose it."""
    from app.db import session_scope
    from app.models import Episode

    img = barred(scene(7), WIDE)
    cut = bars.to_jpeg(bars.trim(img, bars.of_picture(img)))
    client.delete(f"/api/stills/{store(card[1], 'frame', data(img), cut=cut)}")
    with session_scope() as db:
        picked = stills.store_upload(db, db.get(Episode, card[1]), data(img), source="frame", checked=False).id
    assert picked in choices(client, card[0])
    again = store(card[1], "frame", data(img), cut=cut)
    assert again in choices(client, card[0]) and not has_bars(get(again))


def test_a_still_saved_meanwhile_isnt_called_checked(card, monkeypatch):
    from app.db import session_scope
    from app.models import Still

    before_the_update(card[1], data(barred(scene(9), WIDE)))
    real, new = stills._cut_saved, []

    def meanwhile(rows, wanted):
        new.append(before_the_update(card[1], data(barred(scene(10), WIDE))))
        return real(rows, wanted)

    monkeypatch.setattr(stills, "_cut_saved", meanwhile)
    assert trim(card[1]) == 1
    with session_scope() as db:
        assert not db.get(Still, new[0]).bars_checked


def test_a_preview_that_may_have_bars_isnt_kept_by_the_browser(client, card, tmp_path, monkeypatch):  # noqa: F811
    from app import api_cards

    monkeypatch.setattr(api_cards, "_video", lambda _id: (tmp_path / "a.mkv", 100.0, False))
    monkeypatch.setattr(media, "grab_frame", lambda *_a, **_k: data(scene()))
    for shape, kept in ((None, False), (media.VideoShape(), True)):
        monkeypatch.setattr(media, "video_shape", lambda *_a, shape=shape: shape)
        got = client.get(f"/api/episodes/{card[1]}/video/frame", params={"t": 5}).headers["cache-control"]
        assert ("max-age" in got) == kept and ("no-store" in got) != kept


def test_the_sample_card_shows_the_copy_without_bars(client, card):  # noqa: F811
    from app.api_style_defaults import _recent_stills
    from app.db import session_scope

    old = before_the_update(card[1], data(barred(scene(9), WIDE)))
    use(client, card[0], old)
    trim(card[1])
    with session_scope() as db:
        got = _recent_stills(db)
    assert old not in got and max(choices(client, card[0])) in got


def test_picking_a_frame_thats_there_already_makes_no_second_one(card):
    """Also when it was cut from a smaller frame then."""
    from app.db import session_scope
    from app.models import Episode

    img = barred(scene(7), WIDE)
    small, big = (bars.to_jpeg(bars.trim(i, bars.of_picture(i))) for i in (img, img.resize((1920, 1080))))
    there = store(card[1], "frame", data(img), cut=small)
    from app import assets

    files = set(assets.root().glob("still/**/*.jpg"))
    with session_scope() as db:
        assert stills.store_upload(db, db.get(Episode, card[1]), data(img), source="frame", cut=big).id == there
    assert set(assets.root().glob("still/**/*.jpg")) == files, "no file left that nothing points at"


def test_a_trimmed_still_scores_like_the_same_picture_downloaded_now(client, card):  # noqa: F811
    from app.db import session_scope
    from app.imaging.quality import assess
    from app.models import Still

    img = barred(scene(9), FOUR_THREE)
    old = before_the_update(card[1], data(img))
    with session_scope() as db:
        db.get(Still, old).quality_score = assess(img).score
    trim(card[1])
    trimmed = max(choices(client, card[0]).items())[1]["quality"]
    cut = bars.trim(img, bars.of_picture(img))
    assert abs(trimmed - assess(cut, img.size).score) < 0.01
    assert assess(cut, img.size).score > assess(cut).score, "being narrower now isn't held against it"


def test_faces_are_looked_for_on_what_the_card_shows():
    from app.imaging.faces import FaceDetector

    class Net:
        def setInputSize(self, size):
            self.size = size

        def detect(self, bgr):
            assert bgr.shape[1::-1] == self.size == (960, 540)
            return 1, np.array([[96, 54, 96, 54, 0.9]])

    detector = FaceDetector.__new__(FaceDetector)
    detector._net, detector._lock = Net(), threading.Lock()
    (face,) = detector.detect(Image.new("RGB", (1440, 1080)))
    assert (face.x, face.y, face.w, face.h) == (0.1, 0.1, 0.1, 0.1)


@pytest.mark.parametrize("size", [(1440, 1080), (1920, 804), (1920, 1080)])
def test_faces_are_where_they_are_on_the_card(size):
    """A face is found on the part of the still the card shows, so text on it is noticed."""
    from app.imaging import render, zones
    from app.imaging.faces import Box

    img = Image.new("RGB", size, (90, 90, 90))
    on_card = render.framed(img)
    assert abs(on_card.width / on_card.height - 16 / 9) < 0.01 and (on_card is img) == (size == (1920, 1080))
    # Busy only where the card doesn't show it: the spot there is as calm as the others.
    d = ImageDraw.Draw(img)
    if size == (1440, 1080):
        for x in range(0, 1440, 12):
            d.rectangle([x, 960, x + 5, 1079], fill=(255, 255, 255))
        assert zones.analyse(img, [])["bottom_left"].busy < 0.05
    assert not zones.analyse(img, [Box(0.1, 0.7, 0.1, 0.1)])["bottom_left"].eligible


def test_saved_frames_are_compared_with_each_other(client, card):  # noqa: F811
    """One of them is far too dark to show its bars by itself."""
    pics = [barred(dark(scene(7), 0.02), WIDE), *(barred(scene(i), WIDE) for i in (8, 9))]
    assert not bars.of_picture(pics[0])
    ids = [before_the_update(card[1], data(p), "frame", hidden=i == 2) for i, p in enumerate(pics)]
    assert trim(card[1]) == 2, "the deleted one is only compared with"
    have = choices(client, card[0])
    assert not set(ids) & set(have) and sum(s["source"] == "frame" for s in have.values()) == 2


def test_the_library_is_gone_through_once(client, card):  # noqa: F811
    from app.db import session_scope
    from app.models import Still

    old = before_the_update(card[1], data(barred(scene(9), WIDE)))
    plain = before_the_update(card[1], data(scene(10)))
    for _ in range(2):
        stills.BarTrimmer()._run()
    have = choices(client, card[0])
    assert old not in have and plain in have
    with session_scope() as db:
        assert db.query(Still).filter(Still.original_sha256 == db.get(Still, old).original_sha256).count() == 2
        assert db.query(Still).filter(Still.offered(), Still.bars_checked.is_(False)).count() == 0


def test_two_at_once_make_one_copy(client, card, monkeypatch):  # noqa: F811
    """The look through the library and a layout, both at the same episode."""
    old = before_the_update(card[1], data(barred(scene(9), WIDE)))
    real, other = stills._cut_saved, []

    def meanwhile(rows, wanted):
        if not other:
            other.append(True)
            assert trim(card[1]) == 1
        return real(rows, wanted)

    monkeypatch.setattr(stills, "_cut_saved", meanwhile)
    assert trim(card[1]) == 0
    assert len([i for i in choices(client, card[0]) if i > old]) == 1


def test_a_trimmed_copy_isnt_a_new_tmdb_still(client, card, monkeypatch):  # noqa: F811
    from app import pipeline, settings_store
    from app.db import session_scope

    whole = data(barred(scene(9), WIDE))
    before_the_update(card[1], whole)

    class OneStill:
        def find_show(self, **_):
            return 1

        def episode_stills(self, *_):
            from app.tmdb import TMDBStill

            return [TMDBStill("/a.jpg", 1280, 720, 5.0, None)]

        def download(self, _path):
            return whole

    real = pipeline.still_sources

    def sources(*a):
        src = real(*a)
        src.tmdb = OneStill()
        return src

    monkeypatch.setattr(pipeline, "still_sources", sources)
    with session_scope() as db:
        settings_store.put(db, settings_store.TMDB_KEY, "k" * 32, secret=True)
    got = client.post(f"/api/episodes/{card[1]}/stills/tmdb").json()
    assert got["added"] == [] and len(got["tmdb"]) == 1 and not has_bars(get(got["tmdb"][0]))


@needs_ffmpeg
def test_pick_a_frame_shows_and_keeps_it_without_bars(client, card, tmp_path, monkeypatch):  # noqa: F811
    from app.config import get_settings
    from app.db import session_scope
    from app.models import Episode

    root = tmp_path / "media" / "Harbor Lights"
    root.mkdir(parents=True)
    path = video(root / "S01E01.mp4", (1920, 1080), (1920, 804))
    monkeypatch.setenv("FRAMETXT_MEDIA", str(root.parent))
    get_settings.cache_clear()
    with session_scope() as db:
        ep = db.get(Episode, card[1])
        ep.file_path, ep.duration_ms = "/srv/tv/Harbor Lights/S01E01.mp4", 10_000
    base = f"/api/episodes/{card[1]}"
    preview = Image.open(io.BytesIO(client.get(f"{base}/video/frame", params={"t": 4, "w": 640}).content))
    assert not has_bars(preview) and preview.width / preview.height > 2.3
    sid = client.post(f"{base}/stills/frame", json={"t": 4}).json()["still_id"]
    assert not has_bars(get(sid))
    # Deleted, it stays away when frames are grabbed, but picking it again brings it back.
    client.delete(f"/api/stills/{sid}")
    assert store(card[1], "frame", media.grab_frame(path, 4)) is None
    assert client.post(f"{base}/stills/frame", json={"t": 4}).json()["still_id"] == sid
    # Grabbing the usual frames cuts them too.
    added = client.post(f"{base}/stills/frames").json()["added"]
    assert added and not any(has_bars(get(i)) for i in added)


def test_a_copy_of_an_episode_keeps_what_its_stills_were_cut_from(card):
    """Make main can give an episode a copy (servers/swap.py): deleted stills stay deleted there too."""
    from app.db import session_scope
    from app.models import Card, Episode, Still
    from app.servers import swap

    whole = data(barred(scene(9), WIDE))
    sid = before_the_update(card[1], whole)
    trim(card[1])
    with session_scope() as db:
        db.query(Still).filter(Still.id > sid).one().hidden = True
        ep = db.get(Episode, card[1])
        twin, _, _ = swap._copy(db, ep, db.get(Card, card[0]), None, {})
        twin_id = twin.id
    assert store(twin_id, "tmdb", whole) is None
