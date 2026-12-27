"""Only the version someone approved goes to a server (`Card.approved_version_id`), or one that skips review by itself.
A card's status isn't enough: a restart, a Restore, an artist's card or two things at once change it too."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from test_cards import _laid_out, client  # noqa: E402,F401  (fixture re-used)

from app import worker  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.models import Card, Job  # noqa: E402


@pytest.fixture
def show(client, fake_plex):  # noqa: F811
    """A show with two cards that nobody reviewed yet."""
    found, eps = _laid_out(client, fake_plex)
    return Cards(client, found["id"], [e["card_id"] for e in eps], [e["id"] for e in eps])


class Cards:
    """A show's first two cards."""

    def __init__(self, client, show_id, cards, episodes):  # noqa: F811
        self.client, self.id, self.cards, self.episodes = client, show_id, cards, episodes

    def get(self):
        return self.client.get(f"/api/shows/{self.id}").json()

    def card(self, i=0):
        return self.client.get(f"/api/cards/{self.cards[i]}").json()

    def all(self):
        """Everything about the cards that a run mustn't touch when it leaves them alone."""
        with session_scope() as db:
            return [
                (c.status, c.current_version_id, c.applied_version_id, c.applied_at, c.applied_thumb_url, c.send_again, c.redo_after)
                for c in (db.get(Card, i) for i in self.cards)
            ]

    def send(self, *which):
        for i in which:
            self.client.post(f"/api/cards/{self.cards[i]}/approve")
            assert self.client.post(f"/api/cards/{self.cards[i]}/apply").status_code == 200
        drain()


def drain():
    while worker.process_one():
        pass


def fail(card_id, kind, status):
    with session_scope() as db:
        card = db.get(Card, card_id)
        card.status = status
        if status == "approved":
            card.approve()
        db.add(Job(type=kind, card_id=card_id, status="failed", error="No", message="error"))


def another_version(show):
    """The first card is made anew, and nothing looks at its status."""
    with session_scope() as db:
        from app.models import CardVersion
        old = db.get(CardVersion, db.get(Card, show.cards[0]).current_version_id)
        new = CardVersion(card_id=old.card_id, version_no=9, still_id=old.still_id, layers=old.layers, layout_source="rules", flags=[], render_asset_id=old.render_asset_id)
        db.add(new)
        db.flush()
        db.get(Card, show.cards[0]).current_version_id = new.id


@pytest.fixture
def plex_down(monkeypatch):
    """Call it with True and False: sending and Restore fail, and work again."""
    from app.plex_apply import ApplyError

    real = worker.apply_card, worker.restore_card

    def no(*_a, **_k):
        raise ApplyError("Can't reach Plex", "unreachable")

    def switch(down):
        monkeypatch.setattr(worker, "apply_card", no if down else real[0])
        monkeypatch.setattr(worker, "restore_card", no if down else real[1])

    return switch


def retry(show):
    done = show.client.post("/api/queue/retry", json={}).json()["retried"]
    drain()
    return done


def edit(show):
    """Someone saves the first card in the editor: a new version, to review."""
    assert show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]}).status_code == 200


@pytest.mark.parametrize("status", ["approved", "stale", "taken_over", "applied", "applying", "artist", "failed", "needs_review"])
@pytest.mark.parametrize("sent", [True, False])
def test_no_status_sends_a_version_nobody_approved(show, fake_plex, status, sent):
    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    if sent:
        show.send(0)
    another_version(show)
    first, latest = show.all()[0][2], show.all()[0][1]
    with session_scope() as db:
        card = db.get(Card, show.cards[0])
        card.status = status
        if status == "applying":  # the send was queued before
            db.add(Job(type="apply", card_id=card.id, status="queued"))
    uploads = len(fake_plex.uploads)
    show.client.post(f"/api/cards/{show.cards[0]}/apply")
    show.client.post(f"/api/shows/{show.id}/apply", json={})
    show.client.post("/api/shows/bulk", json={"show_ids": [show.id], "action": "send"})
    drain()
    assert len(fake_plex.uploads) == uploads and show.all()[0][2] == first
    if status in ("approved", "stale", "taken_over", "applying"):
        assert show.all()[0][0] == "needs_review"  # so it can be approved
        show.send(0)
        assert show.all()[0][2] == latest


@pytest.mark.parametrize("then", ["finishes", "cancelled"])
def test_a_restart_during_restore_doesnt_approve_the_card(show, then):
    show.send(0)
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]})
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    worker._claim()
    worker.recover()
    if then == "cancelled":
        show.client.post("/api/queue/cancel", json={})
    drain()
    assert show.all()[0][0] == "needs_review"


def test_restore_of_an_approved_card_leaves_it_ready_to_send(show):
    show.send(0)
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    drain()
    assert show.all()[0][0] == "approved" and show.all()[0][2] is None
    show.client.post(f"/api/cards/{show.cards[0]}/unapprove")
    show.client.post(f"/api/shows/{show.id}/apply", json={})
    drain()
    assert show.all()[0][0] == "needs_review"


def test_an_artists_card_doesnt_make_a_newer_version_look_sent(show, monkeypatch):
    from app import aura

    show.send(0)
    monkeypatch.setattr(aura.Cover, "showing", lambda *_a: True)
    with session_scope() as db:
        assert aura.back_to_review(aura.Cover(db), db.get(Card, show.cards[0])) and db.get(Card, show.cards[0]).status == "stale"
    another_version(show)
    with session_scope() as db:
        assert aura.back_to_review(aura.Cover(db), db.get(Card, show.cards[0])) and db.get(Card, show.cards[0]).status == "needs_review"


@pytest.mark.parametrize("meanwhile", ["approve", "send", "restore"])
def test_a_save_that_overlaps_something_else_never_goes_out(show, fake_plex, monkeypatch, meanwhile):
    """While the editor's version was being drawn, another tab did something with the card."""
    from app import api_cards

    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    if meanwhile == "restore":
        show.send(0)
    show.client.post(f"/api/cards/{show.cards[0]}/unapprove")
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = "needs_review"
    real, done = api_cards._check, []

    def during(db, card, doc):
        out = real(db, card, doc)
        if not done:
            done.append(1)
            db.commit()
            show.client.post(f"/api/cards/{card.id}/{'restore' if meanwhile == 'restore' else 'approve'}")
            if meanwhile == "send":
                show.client.post(f"/api/cards/{card.id}/apply")
        return out

    monkeypatch.setattr(api_cards, "_check", during)
    before = show.all()[0][1]
    saved = show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]})
    if meanwhile != "approve":  # it's in the queue now, so the save is refused and the editor keeps the changes
        assert saved.status_code == 409 and show.all()[0][1] == before
        return
    assert saved.status_code == 200
    latest = show.all()[0][1]
    drain()
    show.client.post(f"/api/shows/{show.id}/apply", json={})
    drain()
    assert show.all()[0][0] == "needs_review" and show.all()[0][2] != latest


@pytest.mark.parametrize("how", ["one_server", "up_to_date"])
def test_a_card_made_anew_during_a_send_to_other_servers_waits_in_review(show, monkeypatch, how):
    from app.plex_apply import apply_card
    from app.servers import links

    show.send(0)
    if how == "one_server":
        monkeypatch.setattr(links, "send", lambda *_a, **_k: another_version(show))
        apply_card(show.cards[0], server_id=99)
    else:
        from app import storage
        real, seen = storage.render_path, []

        def drawn(db, version):
            out = real(db, version)
            if not seen:
                seen.append(1)
                db.commit()
                another_version(show)
            return out

        monkeypatch.setattr(storage, "render_path", drawn)
        apply_card(show.cards[0])
    assert show.all()[0][0] == "needs_review"


def test_a_card_made_anew_while_the_old_one_is_sent_waits_in_review(show, monkeypatch):
    from app import plex_apply

    first, real = show.all()[0][1], plex_apply.backup_original
    monkeypatch.setattr(plex_apply, "backup_original", lambda card_id: (another_version(show), real(card_id))[1])
    show.send(0)
    status, current, sent, *_ = show.all()[0]
    assert (status, sent) == ("needs_review", first) and current != first


def test_make_main_doesnt_make_a_newer_version_look_sent(show):
    from types import SimpleNamespace

    from app.models import EpisodeLink
    from app.servers import swap

    show.send(0)
    with session_scope() as db:
        card = db.get(Card, show.cards[0])
        link = EpisodeLink(episode_id=card.episode_id, server_id=1, remote_id="9", state="stale", sent_version_id=card.current_version_id, sent_thumb="/a")
        item = SimpleNamespace(info=SimpleNamespace(thumb_ref="/b"), link=link)
        card.status = "artist"
        assert swap._on_new_main(card, item, set())["status"] == "stale"
        card.current_version_id += 100
        assert swap._on_new_main(card, item, set())["status"] == "needs_review"
        db.rollback()


def test_a_card_that_was_sent_stays_ready_on_a_server_that_didnt_get_it(show):
    """Being sent is all that said it was approved, and Make main forgets that."""
    from types import SimpleNamespace

    from app.servers import swap

    show.send(0)
    with session_scope() as db:
        card = db.get(Card, show.cards[0])
        card.status, card.approved_version_id = "stale", None
        out = swap._on_new_main(card, SimpleNamespace(info=SimpleNamespace(thumb_ref="/b"), link=None), set())
        assert out["status"] == "approved" and out["applied_version_id"] is None and out["approved_version_id"] == card.current_version_id
        db.rollback()


def test_restore_after_going_to_another_version_and_back_leaves_it_ready_to_send(show):
    show.send(0)
    first = show.all()[0][1]
    edit(show)
    show.client.post(f"/api/cards/{show.cards[0]}/current", json={"version_id": first})
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    show.client.post("/api/queue/cancel", json={})
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    drain()
    assert show.all()[0][:3] == ("approved", first, None)


def test_going_back_to_a_version_as_the_card_gets_busy_changes_nothing(show, monkeypatch):
    from app import storage

    first = show.all()[0][1]
    edit(show)
    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    latest, real = show.all()[0][1], storage.render_path

    def drawn(db, version):
        monkeypatch.setattr(storage, "render_path", real)
        out = real(db, version)
        db.commit()
        assert show.client.post(f"/api/cards/{show.cards[0]}/apply").status_code == 200
        return out

    monkeypatch.setattr(storage, "render_path", drawn)
    assert show.client.post(f"/api/cards/{show.cards[0]}/current", json={"version_id": first}).status_code == 409
    drain()
    assert show.all()[0][:3] == ("applied", latest, latest)


def test_send_puts_a_card_nobody_approved_back_in_review(show):
    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    another_version(show)
    with session_scope() as db:
        assert worker.enqueue_apply(db, [db.get(Card, show.cards[0])])["queued"] == 0
    assert show.all()[0][0] == "needs_review"


def test_retry_keeps_an_edit_made_since_the_layout_failed(show):
    fail(show.cards[0], "layout", "failed")
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]})
    before = show.all()
    assert retry(show) == 0 and show.all() == before
    # One that failed after the edit was asked for.
    fail(show.cards[0], "layout", "failed")
    assert retry(show) == 1


def test_restore_of_a_card_whose_layout_failed_doesnt_leave_it_failed(show):
    show.send(0)
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]})
    fail(show.cards[0], "layout", "failed")
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    show.client.post("/api/queue/clear", json={})
    drain()
    assert show.all()[0][0] == "needs_review"


@pytest.mark.parametrize("when", ["retried", "queued"])
def test_a_send_is_for_the_version_that_was_approved(show, fake_plex, plex_down, when):
    plex_down(when == "retried")
    show.client.post(f"/api/cards/{show.cards[0]}/approve")
    show.client.post(f"/api/cards/{show.cards[0]}/apply")
    if when == "retried":
        drain()
        plex_down(False)
    was = show.all()[0][0]
    another_version(show)
    assert was == ("approved" if when == "retried" else "applying")
    uploads = len(fake_plex.uploads)
    assert retry(show) == 0 and len(fake_plex.uploads) == uploads and show.all()[0][2] is None
    assert show.all()[0][0] == (was if when == "retried" else "needs_review")
    assert show.client.get("/api/queue").json()["failed"] == []


def test_a_retried_send_isnt_for_a_version_that_came_after(show):
    fail(show.cards[0], "apply", "approved")
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 1
    another_version(show)
    drain()
    assert show.all()[0][0] == "needs_review" and show.all()[0][2] is None


def test_the_version_that_was_sent_can_be_sent_again(show, fake_plex):
    """Someone went to another version and back, a Restore was cancelled, and then Plex's picture changed."""
    show.send(0)
    first = show.all()[0][1]
    show.client.post(f"/api/cards/{show.cards[0]}/versions", json={"doc": show.card()["version"]["layers"]})
    show.client.post(f"/api/cards/{show.cards[0]}/current", json={"version_id": first})
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    show.client.post("/api/queue/cancel", json={})
    assert show.all()[0][:3] == ("applied", first, first)
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = "stale"
    assert show.client.post(f"/api/shows/{show.id}/apply", json={}).json()["queued"] == 1
    drain()
    assert show.all()[0][0] == "applied"


@pytest.mark.parametrize("busy", ["applying", "restoring", "queued", "generating"])
@pytest.mark.parametrize("kind", ["layout", "apply", "restore"])
def test_retry_never_gives_a_busy_card_a_second_job(show, busy, kind):
    """A layout before a send that waits would send a card nobody has reviewed."""
    fail(show.cards[0], kind, busy)
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 0
    assert show.all()[0][0] == busy and len(show.client.get("/api/queue").json()["failed"]) == 1


def test_retry_doesnt_send_a_card_whose_layout_failed(show):
    fail(show.cards[0], "apply", "failed")
    assert show.client.post("/api/queue/retry", json={}).json()["retried"] == 0
    assert show.client.get("/api/queue").json()["failed"] == [] and show.all()[0][0] == "failed"


@pytest.mark.parametrize("restore", ["fails", "cancelled", "works"])
def test_restore_doesnt_approve_a_newer_version(show, plex_down, restore):
    show.send(0)
    edit(show)
    sent, latest = show.all()[0][2], show.all()[0][1]
    plex_down(restore == "fails")
    show.client.post(f"/api/cards/{show.cards[0]}/restore")
    if restore == "cancelled":
        show.client.post("/api/queue/cancel", json={})
    drain()
    plex_down(False)
    assert show.all()[0][:3] == ("needs_review", latest, None if restore == "works" else sent)
    for _ in range(2):
        retry(show)
    assert show.all()[0][2] != latest


@pytest.mark.parametrize("when", ["done", "waiting"])
def test_retry_doesnt_send_a_card_laid_out_again_since(show, plex_down, when):
    """One that's still approved is sent."""
    plex_down(True)
    show.send(0, 1)
    plex_down(False)
    show.client.post(f"/api/episodes/{show.episodes[0]}/layout", json={"force": True})
    if when == "done":
        drain()
    assert retry(show) == 1
    retry(show)  # what a busy card kept is looked at as the card is now
    assert [c[0] for c in show.all()] == ["needs_review", "applied"] and show.client.get("/api/queue").json()["failed"] == []


def test_retry_doesnt_send_a_card_whose_approval_was_taken_back(show, plex_down):
    plex_down(True)
    show.send(0)
    plex_down(False)
    show.client.post(f"/api/cards/{show.cards[0]}/unapprove")
    assert retry(show) == 0 and show.all()[0][::2][:2] == ("needs_review", None)


def test_picking_frametxts_card_approves_it(show):
    """For an episode that has an artist's card too."""
    assert show.client.post(f"/api/cards/{show.cards[0]}/pick", json={"use": "frametxt"}).json()["queued"] == 1
    drain()
    status, current, sent, *_ = show.all()[0]
    assert (status, sent) == ("applied", current)


def test_the_send_button_says_to_approve_first(show):
    """The card's page offered to send it again: it goes to Review, so the page offers Approve."""
    show.send(0)
    another_version(show)
    with session_scope() as db:
        db.get(Card, show.cards[0]).status = "stale"
    counts = show.client.post("/api/shows/bulk/count", json={"show_ids": [show.id]}).json()
    assert counts["send"] == 0
    r = show.client.post(f"/api/cards/{show.cards[0]}/apply")
    assert r.status_code == 409 and "Approve" in r.json()["detail"] and show.all()[0][0] == "needs_review"


@pytest.mark.parametrize("what", ["edit", "lay_out"])
def test_what_skips_review_is_the_version_that_was_laid_out(show, monkeypatch, what):
    """AURA was being asked about the show, and meanwhile the card got another version."""
    from app import aura

    show.send(0)
    with session_scope() as db:
        db.get(Card, show.cards[0]).send_again = True
    asked = []

    def arrived(card_id):
        if not asked:
            asked.append(card_id)
            if what == "edit":
                edit(show)
            else:
                another_version(show)
        return False

    monkeypatch.setattr(aura, "arrived", arrived)
    show.client.put("/api/settings/title-style", json={"defaults": {"label_weight": 800}, "redo": True})
    first = show.all()[0][2]
    drain()
    assert asked and show.all()[0][0] == "needs_review" and show.all()[0][2] == first
