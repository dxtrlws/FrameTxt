"""Cards already made follow a changed default title style, unless someone changed them by hand."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakehttp import FakeHTTP  # noqa: E402
from test_cards import _laid_out, client  # noqa: E402,F401  (fixture re-used)

from app.models import AIModel  # noqa: E402

URL = "/api/settings/title-style"
BOLD = {"defaults": {"label_weight": 800}}


def _drain():
    from app import worker

    while worker.process_one():
        pass


def _send(client, *card_ids):  # noqa: F811
    for card_id in card_ids:
        client.post(f"/api/cards/{card_id}/approve")
        assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()


def _card(client, card_id):  # noqa: F811
    """Its status, version number, and the weight of its S/E line."""
    c = client.get(f"/api/cards/{card_id}").json()
    label = next(ly for ly in c["version"]["layers"]["layers"] if ly.get("id") == "label")
    return c["card"]["status"], c["version"]["version_no"], label["weight"]


def _same_version_sent(client, card_id):  # noqa: F811
    card = client.get(f"/api/cards/{card_id}").json()["card"]
    return card["applied_version_id"] == card["current_version_id"]


def test_cards_follow_and_sent_ones_go_out_again(client, fake_plex):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    ids = [e["card_id"] for e in eps]
    _send(client, ids[0])
    uploads = len(fake_plex.uploads)

    count = client.post(f"{URL}/cards", json=BOLD).json()
    assert (count["cards"], count["send"], count["ai_requests"]) == (len(ids), 1, 0)
    saved = client.put(URL, json={**BOLD, "redo": True}).json()
    assert (saved["queued"], saved["send"]) == (len(ids), 1)
    _drain()
    assert _card(client, ids[0]) == ("applied", 2, 800) and _same_version_sent(client, ids[0])
    assert len(fake_plex.uploads) == uploads + 1
    assert all(_card(client, i) == ("needs_review", 2, 800) for i in ids[1:])  # never sent: still reviewed first

    # The same again changes nothing; going back to the built-in style does.
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == 0
    assert client.put(URL, json={**BOLD, "redo": True}).json()["queued"] == 0
    assert client.post(f"{URL}/cards", json={"defaults": {}}).json()["cards"] == len(ids)
    assert client.delete(f"{URL}?redo=true").json()["queued"] == len(ids)
    _drain()
    assert _card(client, ids[0]) == ("applied", 3, 600)


def test_only_saving_leaves_the_cards(client, fake_plex):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    assert client.put(URL, json=BOLD).json()["queued"] == 0
    _drain()
    assert _card(client, eps[0]["card_id"])[1:] == (1, 600)


def test_what_someone_changed_stays(client, fake_plex):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    edited, went_back = eps[0]["card_id"], eps[1]["card_id"]
    doc = client.get(f"/api/cards/{edited}").json()["version"]["layers"]
    client.post(f"/api/cards/{edited}/versions", json={"doc": doc})
    first = client.get(f"/api/cards/{went_back}").json()["version"]["id"]
    client.post(f"/api/episodes/{eps[1]['id']}/layout", json={})
    _drain()
    count = client.post(f"{URL}/cards", json=BOLD).json()["cards"]
    client.post(f"/api/cards/{went_back}/current", json={"version_id": first})
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == count - 1
    _send(client, edited, went_back)

    assert client.put(URL, json={**BOLD, "redo": True}).json()["queued"] == count - 1
    _drain()
    assert _card(client, edited) == ("applied", 2, 600) and _card(client, went_back) == ("applied", 1, 600)


def test_a_style_changed_for_one_episode_stays(client, fake_plex):  # noqa: F811
    """Also after its card was laid out again by the rules, which keeps the change."""
    from app.db import session_scope
    from app.models import Card

    _, eps = _laid_out(client, fake_plex)
    with session_scope() as db:
        db.get(Card, eps[0]["card_id"]).style_overrides = {"label_scale": 0.06}
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == len(eps) - 1


def test_shows_with_a_style_of_their_own_and_skipped_ones_stay(client, fake_plex):  # noqa: F811
    show, _ = _laid_out(client, fake_plex)
    client.put(f"/api/shows/{show['id']}/skip", json={"skipped": True})
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == 0
    client.put(f"/api/shows/{show['id']}/skip", json={"skipped": False})
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] > 0
    own = client.get(f"/api/shows/{show['id']}/style").json()["style"]
    client.put(f"/api/shows/{show['id']}/style", json={"style": {**own, "source": "user"}, "apply": False})
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == 0


def test_ai_requests_are_counted_with_the_new_defaults(client, fake_plex):  # noqa: F811
    from app import settings_store
    from app.db import session_scope

    _, eps = _laid_out(client, fake_plex)
    with session_scope() as db:
        settings_store.put(db, settings_store.PLACEMENT_KEY, "ai")
    assert client.post(f"{URL}/cards", json=BOLD).json()["ai_requests"] == 0  # no model to ask
    with FakeHTTP({}) as llm:
        client.post("/api/ai-models", json={"provider": "openai_compatible", "model": "llava", "base_url": llm.url})
        with session_scope() as db:
            db.query(AIModel).update({"supports_vision": True, "is_default": True})
        llm.requests.clear()
        assert client.post(f"{URL}/cards", json=BOLD).json()["ai_requests"] == len(eps)
        fixed = {"defaults": {"text_position": "bottom_left"}}  # one spot for all: the AI isn't asked
        assert client.post(f"{URL}/cards", json=fixed).json()["ai_requests"] == 0
        assert not llm.requests  # counting asks nothing


def test_a_card_the_ai_was_asked_about_stays(client, fake_plex):  # noqa: F811
    """Ask AI in the editor is for that one card, whatever the AI answered."""
    _, eps = _laid_out(client, fake_plex)
    client.post(f"/api/episodes/{eps[0]['id']}/layout", json={"ai": True})
    _drain()
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == len(eps) - 1


def test_a_library_thats_off_is_left_alone(client, fake_plex):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    _send(client, eps[0]["card_id"])
    lib = client.get("/api/libraries").json()["libraries"][0]
    client.put("/api/libraries", json={"libraries": [{"id": lib["id"], "enabled": False}]})
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == 0
    assert client.put(URL, json={**BOLD, "redo": True}).json()["queued"] == 0


def test_a_card_waiting_for_a_pick_is_left_alone(client, fake_plex, monkeypatch):  # noqa: F811
    from app import aura

    _, eps = _laid_out(client, fake_plex)
    monkeypatch.setattr(aura.Cover, "showing", lambda self, ep, card, show=None: ep.id == eps[0]["id"])
    assert client.post(f"{URL}/cards", json=BOLD).json()["cards"] == len(eps) - 1
    assert client.put(URL, json={**BOLD, "redo": True}).json()["queued"] == len(eps) - 1


def _fails_once(monkeypatch, name):
    from app import worker
    from app.pipeline import PipelineError

    real, failed = getattr(worker, name), []

    def run(card_id, *args, **kwargs):
        if not failed:
            failed.append(card_id)
            raise PipelineError("No room", "error")
        return real(card_id, *args, **kwargs)

    monkeypatch.setattr(worker, name, run)


def test_a_retried_redo_still_goes_out(client, fake_plex, monkeypatch):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    _fails_once(monkeypatch, "run_card")
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _card(client, card_id) == ("failed", 1, 600)
    client.post("/api/queue/retry", json={})
    _drain()
    assert _card(client, card_id) == ("applied", 2, 800) and _same_version_sent(client, card_id)


def test_a_restart_in_between_still_sends_it(client, fake_plex):  # noqa: F811
    from app import worker

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    client.put(URL, json={**BOLD, "redo": True})
    assert worker._claim()[1] == card_id  # started, and then the container stops
    worker.recover()
    _drain()
    assert _card(client, card_id) == ("applied", 2, 800)


@pytest.mark.parametrize("fails", [False, True])
def test_a_redo_given_up_leaves_the_sent_card_sent(client, fake_plex, monkeypatch, fails):  # noqa: F811
    from app import worker
    from app.db import session_scope

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    client.put(URL, json={**BOLD, "redo": True})
    if fails:
        _fails_once(monkeypatch, "run_card")
        _drain()
    with session_scope() as db:
        worker.clear_failed(db) if fails else worker.cancel_queued(db)
    assert _card(client, card_id) == ("applied", 1, 600)
    assert client.post(f"{URL}/cards", json={"defaults": {}}).json()["send"] == 1


def test_a_send_that_fails_while_the_style_changes(client, fake_plex, monkeypatch):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _fails_once(monkeypatch, "apply_card")
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _card(client, card_id) == ("needs_review", 2, 800)  # it never got there, so it's reviewed


def test_saving_again_counts_the_cards_still_in_the_queue(client, fake_plex):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    _send(client, eps[0]["card_id"])
    client.put(URL, json={**BOLD, "redo": True})
    count = client.post(f"{URL}/cards", json={"defaults": {"label_weight": 500}}).json()
    assert (count["cards"], count["waiting"], count["send"]) == (len(eps), len(eps), 1)
    client.put(URL, json={"defaults": {"label_weight": 500}, "redo": True})
    _drain()
    assert _card(client, eps[0]["card_id"]) == ("applied", 2, 500)  # once, with the newest


def test_editing_a_card_after_a_failed_redo_sends_nothing(client, fake_plex, monkeypatch):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    _fails_once(monkeypatch, "run_card")
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    doc = client.get(f"/api/cards/{card_id}").json()["version"]["layers"]
    client.post(f"/api/cards/{card_id}/versions", json={"doc": doc})
    uploads = len(fake_plex.uploads)
    client.post(f"/api/episodes/{eps[0]['id']}/layout", json={})  # by hand: reviewed
    _drain()
    assert _card(client, card_id)[0] == "needs_review" and len(fake_plex.uploads) == uploads


def test_a_card_being_sent_meanwhile_follows_after_it(client, fake_plex):  # noqa: F811
    """Saved twice in a row, the second time while the first change's cards are still going out."""
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.post(f"/api/cards/{card_id}/approve")
    client.post(f"/api/cards/{card_id}/apply")  # waits in the queue
    assert client.post(f"{URL}/cards", json=BOLD).json()["send"] == 1
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _card(client, card_id) == ("applied", 2, 800) and _same_version_sent(client, card_id)


@pytest.mark.parametrize("when", ["while it's drawn", "right after"])
def test_a_layout_running_meanwhile_isnt_sent_with_the_old_style(client, fake_plex, monkeypatch, when):  # noqa: F811
    from app import worker

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    uploads = len(fake_plex.uploads)
    real, saved = worker.run_card, []

    def save_again():
        if not saved:
            saved.append(client.put(URL, json={"defaults": {"label_weight": 500}, "redo": True}).json())

    def run(*args, progress, **kwargs):
        out = real(*args, progress=lambda msg: save_again() if msg == "Rendering" and when != "right after" else None, **kwargs)
        save_again()
        return out

    monkeypatch.setattr(worker, "run_card", run)
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _card(client, card_id) == ("applied", 3, 500) and _same_version_sent(client, card_id)
    assert len(fake_plex.uploads) == uploads + 1  # only the newest went out


def test_an_artists_card_that_came_meanwhile_stays(client, fake_plex, monkeypatch):  # noqa: F811
    from app import aura

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    uploads = len(fake_plex.uploads)
    monkeypatch.setattr(aura, "arrived", lambda _card_id: True)
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _card(client, card_id)[0] == "needs_review" and len(fake_plex.uploads) == uploads


def _status_of(client, card_id):  # noqa: F811
    return client.get(f"/api/cards/{card_id}").json()["card"]["status"]


def test_a_cancelled_redo_does_nothing_later(client, fake_plex):  # noqa: F811
    from app import worker
    from app.db import session_scope

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    client.put(URL, json={**BOLD, "redo": True})
    with session_scope() as db:
        worker.cancel_queued(db)
    _send(client, card_id)  # the old one, approved as it is
    assert _card(client, card_id) == ("applied", 1, 600)


def test_approval_taken_back_is_reviewed_next_time(client, fake_plex, monkeypatch):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    _fails_once(monkeypatch, "apply_card")
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _status_of(client, card_id) == "approved"
    client.post(f"/api/cards/{card_id}/unapprove")
    client.put(URL, json={"defaults": {"label_weight": 500}, "redo": True})
    _drain()
    assert _card(client, card_id) == ("needs_review", 3, 500)


@pytest.mark.parametrize("apply", [False, True])
def test_a_style_saved_for_the_show_meanwhile_is_reviewed(client, fake_plex, apply):  # noqa: F811
    show, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    uploads = len(fake_plex.uploads)
    client.put(URL, json={**BOLD, "redo": True})
    own = client.get(f"/api/shows/{show['id']}/style").json()["style"]
    client.put(f"/api/shows/{show['id']}/style", json={"style": {**own, "label_weight": 300, "source": "user"}, "apply": apply})
    _drain()
    assert _card(client, card_id) == ("needs_review", 2, 300) and len(fake_plex.uploads) == uploads


def test_an_old_failed_send_isnt_retried_over_a_new_redo(client, fake_plex, monkeypatch):  # noqa: F811
    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    _fails_once(monkeypatch, "apply_card")
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    uploads = len(fake_plex.uploads)
    client.put(URL, json={"defaults": {"label_weight": 500}, "redo": True})
    client.post("/api/queue/retry", json={})
    _drain()
    assert _card(client, card_id) == ("applied", 3, 500) and len(fake_plex.uploads) == uploads + 1


def test_a_change_just_before_a_layout_ends_isnt_missed(client, fake_plex, monkeypatch):  # noqa: F811
    from app import worker

    _, eps = _laid_out(client, fake_plex)
    card_id = eps[0]["card_id"]
    _send(client, card_id)
    real, saved = worker._finish, []

    def finish(*args, **kwargs):
        if kwargs.get("job_type") == "layout" and not saved:
            saved.append(client.put(URL, json={"defaults": {"label_weight": 500}, "redo": True}).json())
        return real(*args, **kwargs)

    monkeypatch.setattr(worker, "_finish", finish)
    client.put(URL, json={**BOLD, "redo": True})
    _drain()
    assert _card(client, card_id) == ("applied", 3, 500) and saved[0]["queued"] == len(eps)


def test_two_workers_and_a_change_halfway(client, fake_plex):  # noqa: F811
    """Everything ends up sent, in the newest style, whoever was doing what."""
    import threading

    from app import worker

    _, eps = _laid_out(client, fake_plex)
    ids = [e["card_id"] for e in eps]
    _send(client, *ids)
    client.put(URL, json={**BOLD, "redo": True})
    workers = [threading.Thread(target=_drain) for _ in range(2)]
    for w in workers:
        w.start()
    for weight in (500, 700, 400):
        client.put(URL, json={"defaults": {"label_weight": weight}, "redo": True})
    for w in workers:
        w.join()
    while worker.process_one():
        pass
    assert all(_card(client, i)[::2] == ("applied", 400) and _same_version_sent(client, i) for i in ids)


def _by_hand(client, show_id):  # noqa: F811
    one = client.get(f"/api/shows/{show_id}/layout/count?force=true").json()["by_hand"]
    ticked = client.post("/api/shows/bulk/count", json={"show_ids": [show_id]}).json()
    assert ticked["by_hand"] == one  # Pick shows says the same
    return one


def test_laying_out_again_says_how_many_changed_by_hand(client, fake_plex):  # noqa: F811
    """An edit, a picked still (or Ask AI) and an older version put back are replaced. A style of its own is kept."""
    from app.db import session_scope
    from app.models import Card

    show, eps = _laid_out(client, fake_plex)
    ids = [e["card_id"] for e in eps]
    count = lambda: _by_hand(client, show["id"])  # noqa: E731
    follow = lambda: client.post(f"{URL}/cards", json=BOLD).json()["cards"]  # noqa: E731
    assert (count(), follow()) == (0, len(ids))

    first = client.get(f"/api/cards/{ids[0]}").json()["version"]
    client.post(f"/api/cards/{ids[0]}/versions", json={"doc": first["layers"]})
    assert (count(), follow()) == (1, len(ids) - 1)
    client.post(f"/api/episodes/{eps[0]['id']}/layout", json={})
    _drain()
    assert count() == 0  # laid out by the rules again
    client.post(f"/api/cards/{ids[0]}/current", json={"version_id": first["id"]})
    assert count() == 1

    still = client.get(f"/api/cards/{ids[1]}").json()["version"]["still_id"]
    client.post(f"/api/episodes/{eps[1]['id']}/layout", json={"still_id": still})
    _drain()
    assert count() == 2
    client.post(f"/api/episodes/{eps[1]['id']}/layout", json={})
    _drain()
    assert count() == 1
    with session_scope() as db:
        db.get(Card, ids[1]).style_overrides = {"label_scale": 0.06}
    assert (count(), follow()) == (1, len(ids) - 2)
    client.post(f"/api/episodes/{eps[0]['id']}/layout", json={})
    _drain()
    assert count() == 0
    client.post(f"/api/episodes/{eps[0]['id']}/layout", json={"ai": True})
    _drain()
    assert count() == 1

    # Only what would be laid out counts: these have a card already, and a skipped show is left alone.
    assert client.get(f"/api/shows/{show['id']}/layout/count").json()["by_hand"] == 0
    client.put(f"/api/shows/{show['id']}/skip", json={"skipped": True})
    assert count() == 0
