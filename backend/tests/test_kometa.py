"""Kometa and labels (docs/Kometa-Plan.md): a send takes Kometa's `Overlay` label off and adds `FrameTxt`,
Restore puts them back, and Kometa drawing its badges on a sent card doesn't send it back to Review."""

import io

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from adding import add_server
from fakeplex import jpeg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_plex_apply import _actions, _drain, _setup  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    with TestClient(main.app) as c:
        yield c


def _kometa_on(client, **kw):
    body = {"on": True, "mode": "on_top", "add": ["FrameTxt"], "remove": ["Overlay"], "undo_on_restore": True, **kw}
    res = client.put("/api/kometa", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def _send(client, card_id):
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()
    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"


def _event(client, action):
    return next(e for e in client.get("/api/events").json()["events"] if e["action"] == action)


def _with_badges(picture: bytes) -> bytes:
    """The card as Kometa leaves it: a couple of badges in the corners."""
    from PIL import Image, ImageDraw

    img = Image.open(io.BytesIO(picture)).convert("RGB")
    w, h = img.size
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([int(w * 0.02), int(h * 0.03), int(w * 0.27), int(h * 0.3)], 12, fill=(10, 10, 10))
    d.rounded_rectangle([int(w * 0.74), int(h * 0.03), int(w * 0.98), int(h * 0.2)], 12, fill=(15, 15, 15))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _overlay_on_first(fake_plex):
    fake_plex.set_labels("101", ["Overlay", "Favourite"])  # Kometa had drawn on Harbor Lights 1x1


def test_settings_defaults_and_checks(client, fake_plex):
    out = client.get("/api/kometa").json()
    assert out["on"] is False and out["mode"] == "on_top" and out["add"] == ["FrameTxt"] and out["remove"] == ["Overlay"]
    assert out["undo_on_restore"] is True and out["available"] is False
    assert client.put("/api/kometa", json={"on": True}).status_code == 409  # no Plex server yet

    _setup(client, fake_plex)
    assert client.get("/api/kometa").json()["available"] is True
    out = _kometa_on(client, add=["  FrameTxt ", "frametxt", "Title card"], mode="skip")
    assert out["add"] == ["FrameTxt", "Title card"] and out["mode"] == "skip"
    assert "kometa_saved" in _actions(client)

    assert client.put("/api/kometa", json={"on": True, "mode": "later"}).status_code == 422
    assert client.put("/api/kometa", json={"on": True, "add": ["Overlay"], "remove": ["overlay"]}).status_code == 422
    assert client.put("/api/kometa", json={"on": True, "add": [f"L{i}" for i in range(11)]}).status_code == 422
    assert client.put("/api/kometa", json={"on": True, "add": ["x" * 65]}).status_code == 422
    assert client.get("/api/kometa").json()["mode"] == "skip"  # refused saves change nothing


def test_off_by_default_changes_no_labels(client, fake_plex):
    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    _send(client, eps[0]["card_id"])
    assert fake_plex.labels("101") == ["Overlay", "Favourite"]
    assert not [r for r in fake_plex.requests if "label" in r]
    # The Send confirm still warns: Kometa may put its picture back over the card.
    client.post(f"/api/cards/{eps[1]['card_id']}/approve")
    fake_plex.set_labels("102", ["Overlay"])
    client.post("/api/sync")
    assert client.get("/api/ready").json()["shows"][0]["kometa"] == 1


def test_send_swaps_labels_and_restore_puts_them_back(client, fake_plex):
    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    _kometa_on(client)
    assert client.get("/api/kometa").json()["stats"]["found_overlay"] == 2  # 1x1 here and The Quiet Year 1x1

    client.post(f"/api/cards/{card_id}/approve")
    assert client.get("/api/ready").json()["shows"][0]["kometa"] == 0  # no warning: Overlay comes off on send
    _send(client, card_id)
    assert fake_plex.labels("101") == ["Favourite", "FrameTxt"]  # other labels left alone
    sent = _event(client, "card_applied")["details"]
    assert sent["labels_added"] == ["FrameTxt"] and sent["labels_removed"] == ["Overlay"]
    stats = client.get("/api/kometa").json()["stats"]
    assert stats["sent"] == 1 and stats["labelled"] == 1 and stats["waiting"] == 1 and stats["overlays_on_top"] == 0

    # Sending again changes nothing more (FrameTxt is there, Overlay already off).
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    assert fake_plex.labels("101") == ["Favourite", "FrameTxt"]

    assert client.post(f"/api/cards/{card_id}/restore").status_code == 200
    _drain()
    assert sorted(fake_plex.labels("101")) == ["Favourite", "Overlay"]
    restored = _event(client, "card_restored")["details"]
    assert restored["labels_added"] == ["Overlay"] and restored["labels_removed"] == ["FrameTxt"]


def test_restore_can_leave_labels(client, fake_plex):
    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    _kometa_on(client, undo_on_restore=False)
    _send(client, eps[0]["card_id"])
    client.post(f"/api/cards/{eps[0]['card_id']}/restore")
    _drain()
    assert fake_plex.labels("101") == ["Favourite", "FrameTxt"]


def test_label_problem_never_fails_the_send(client, fake_plex):
    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    _kometa_on(client)
    fake_plex.fail_labels = True
    _send(client, eps[0]["card_id"])  # still applied
    failed = _event(client, "labels_failed")["details"]
    assert failed["when"] == "send"
    assert fake_plex.labels("101") == ["Overlay", "Favourite"]

    client.post(f"/api/cards/{eps[0]['card_id']}/restore")
    _drain()
    assert client.get(f"/api/cards/{eps[0]['card_id']}").json()["card"]["status"] != "applied"


def test_kometa_badges_on_the_card_keep_it_sent(client, fake_plex):
    from app.plex_apply import picture_diff

    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    _kometa_on(client)
    _send(client, card_id)

    # Kometa's next run: the card with its badges, and Overlay back on.
    card = fake_plex.uploads[fake_plex.episode("101")["thumb"]]
    badged = _with_badges(card)
    diff = picture_diff(badged, card)
    assert 8.0 <= diff < 30.0, diff
    fake_plex.change_thumb("101", badged)
    fake_plex.set_labels("101", fake_plex.labels("101") + ["Overlay"])
    client.post("/api/sync")

    assert client.get(f"/api/cards/{card_id}").json()["card"]["status"] == "applied"
    assert "kometa_redrawn" in _actions(client) and "plex_changed" not in _actions(client)
    assert client.get("/api/kometa").json()["stats"]["overlays_on_top"] == 1
    # Checked once: the next sync leaves it be.
    client.post("/api/sync")
    assert _actions(client).count("kometa_redrawn") == 1


def test_kometa_putting_its_own_picture_back_is_named(client, fake_plex):
    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    _kometa_on(client)
    _send(client, card_id)

    fake_plex.change_thumb("101", jpeg(91))  # a different picture altogether
    fake_plex.set_labels("101", fake_plex.labels("101") + ["Overlay"])
    client.post("/api/sync")
    card = client.get(f"/api/cards/{card_id}").json()["card"]
    assert card["status"] == "stale" and card["plex_change"]["source"] == "kometa"


def test_other_changes_still_go_back_to_review(client, fake_plex):
    """A changed picture without Overlay coming back isn't Kometa."""
    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    _kometa_on(client)
    _send(client, card_id)
    fake_plex.change_thumb("101", _with_badges(fake_plex.uploads[fake_plex.episode("101")["thumb"]]))
    client.post("/api/sync")
    card = client.get(f"/api/cards/{card_id}").json()["card"]
    assert card["status"] == "stale" and card["plex_change"]["source"] != "kometa"


def test_labels_merge():
    from app import kometa

    first = kometa.merge(None, ["FrameTxt"], ["Overlay"])
    assert first == {"added": ["FrameTxt"], "removed": ["Overlay"]}
    # Kometa put Overlay back and it's taken off again: still one change to undo.
    assert kometa.merge(first, [], ["overlay"]) == first
    # A label FrameTxt added and later took off cancels out.
    assert kometa.merge(first, [], ["FrameTxt"]) == {"added": [], "removed": ["Overlay"]}
    assert kometa.merge({"added": ["A"], "removed": []}, [], ["a"]) is None


def test_a_second_plex_server_gets_its_labels_changed_too(client, fake_plex):
    from fakeplex import TOKEN, FakePlex

    _overlay_on_first(fake_plex)
    show, eps = _setup(client, fake_plex)
    card_id = eps[0]["card_id"]
    with FakePlex(machine_id="fake-machine-456") as other:
        other.set_labels("101", ["Overlay"])
        res = add_server(client, "/api/plex/manual", {"base_url": other.url, "token": TOKEN})
        assert res.status_code == 200, res.text
        client.post("/api/sync")
        _kometa_on(client)
        _send(client, card_id)
        assert other.labels("101") == ["FrameTxt"] and fake_plex.labels("101") == ["Favourite", "FrameTxt"]
        sent = [e for e in client.get("/api/events").json()["events"] if e["action"] == "card_applied"]
        assert any(e["details"].get("server_id") and e["details"].get("labels_removed") == ["Overlay"] for e in sent)

        # Kometa draws on the copy on the second server: still sent there.
        mine = other.uploads[other.episode("101")["thumb"]]
        other.change_thumb("101", _with_badges(mine))
        other.set_labels("101", ["FrameTxt", "Overlay"])
        client.post("/api/sync")
        redrawn = [e for e in client.get("/api/events").json()["events"] if e["action"] == "kometa_redrawn"]
        assert redrawn and redrawn[0]["details"].get("server_id")
        servers = {s["kind"] + str(s.get("role", "")): s for s in client.get(f"/api/cards/{card_id}").json()["card"]["servers"]}
        assert all(s["state"] == "sent" for s in servers.values()), servers

        client.post(f"/api/cards/{card_id}/restore")
        _drain()
        assert other.labels("101") == ["Overlay"]
