"""Make main: another server becomes the main one, and the main one becomes another server. Cards, originals and what was
sent are kept for each."""

import shutil
import threading
from dataclasses import replace

import pytest
from adding import add_server
from fakejellyfin import TOKEN as JELLYFIN_TOKEN
from fakejellyfin import FakeJellyfin, gid
from fakeplex import TOKEN as PLEX_TOKEN
from fakeplex import FakePlex, jpeg
from faketofa import SERVER_ID as TOFA_ID
from faketofa import TOKEN as TOFA_TOKEN
from faketofa import FakeTofa, uid
from test_several_servers import client  # noqa: F401
from test_tofa import _drain

PASSWORD = "harbour-lights-42"


@pytest.fixture
def owner(client):  # noqa: F811
    from app import auth

    auth.reset_limits()
    client.headers["X-FrameTxt"] = "1"
    client.post("/api/auth/setup", json={"username": "dexter", "password": PASSWORD})
    yield client
    auth.reset_limits()


@pytest.fixture
def plex(owner):
    with FakePlex() as fake:
        assert owner.post("/api/plex/manual", json={"base_url": fake.url, "token": PLEX_TOKEN}).status_code == 200
        libs = owner.get("/api/libraries").json()["libraries"]
        owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs if x["title"] == "TV Shows"]})
        owner.post("/api/sync")
        yield fake


@pytest.fixture
def tofa(owner, plex):
    with FakeTofa() as fake:
        added = add_server(owner, "/api/servers/tofa/api-key", {"base_url": fake.url, "api_key": TOFA_TOKEN})
        assert added.status_code == 200, added.text
        owner.post("/api/sync")
        yield fake


def _servers(client):  # noqa: F811
    got = client.get("/api/servers").json()
    return got["main"], got["extras"]


def _other(client, kind):  # noqa: F811
    return next(s for s in _servers(client)[1] if s["kind"] == kind)


def _show(client, title="Harbor Lights"):  # noqa: F811
    return next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == title)


def _episodes(client, title="Harbor Lights", season=1):  # noqa: F811
    got = client.get(f"/api/shows/{_show(client, title)['id']}").json()
    return {e["number"]: e for s in got["seasons"] if s["season"] == season for e in s["episodes"]}


def _card(client, number, title="Harbor Lights", season=1):  # noqa: F811
    ep = _episodes(client, title, season)[number]
    if ep["card_id"] is None:
        client.post(f"/api/episodes/{ep['id']}/layout", json={})
        _drain()
    return _episodes(client, title, season)[number]["card_id"]


def _send(client, card):  # noqa: F811
    client.post(f"/api/cards/{card}/approve")
    assert client.post(f"/api/cards/{card}/apply").status_code == 200
    _drain()


def _status(client, card):  # noqa: F811
    return client.get(f"/api/cards/{card}").json()["card"]["status"]


def _render(client, card):  # noqa: F811
    return client.get(f"/api/cards/{card}/render").content


def _preview(client, kind):  # noqa: F811
    r = client.post(f"/api/servers/{_other(client, kind)['id']}/main/preview")
    assert r.status_code == 200, r.text
    return r.json()


def _numbers(plan):
    return {k: plan[k] for k in ("kept", "there", "to_send", "deleted")}


def _agree(plan):
    return {k: plan[k] for k in ("added_at", "digest")}


def _make_main(client, kind, **body):  # noqa: F811
    server = _other(client, kind)["id"]
    return client.post(f"/api/servers/{server}/main", json={"password": PASSWORD, "agreed": _agree(_preview(client, kind)), **body})


def _snapshot():
    from app.db import session_scope
    from app.models import (
        Card,
        CardVersion,
        Episode,
        EpisodeLink,
        Event,
        Library,
        MediaServer,
        Setting,
        Show,
    )

    with session_scope() as db:
        return {
            t.__tablename__: sorted(str({c.name: getattr(row, c.key) for c in t.__table__.columns}) for row in db.query(t))
            for t in (Card, CardVersion, Episode, EpisodeLink, Event, Library, MediaServer, Setting, Show)
        }


# -- the question -----------------------------------------------------------------------------------------


def test_it_says_what_happens_first(owner, plex, tofa):
    sent, waiting = _card(owner, 1), _card(owner, 2)
    _card(owner, 1, "The Quiet Year")
    _send(owner, sent)
    owner.post(f"/api/cards/{waiting}/approve")
    tofa.shows = [s for s in tofa.shows if s["title"] == "Harbor Lights"]
    tofa.episodes = [e for e in tofa.episodes if e["show"] == tofa.shows[0]["id"]]
    before = _snapshot()
    got = _preview(owner, "tofa")
    assert _numbers(got) == {"kept": 2, "there": 1, "to_send": 1, "deleted": 1}
    assert got["missing"] == ["The Quiet Year"] and got["fewer"] == []
    assert _snapshot() == before


def test_it_needs_the_password_and_the_same_numbers(owner, plex, tofa):
    from app import auth

    card = _card(owner, 1)
    agreed = _agree(_preview(owner, "tofa"))
    before = _snapshot()
    assert _make_main(owner, "tofa", password="not-my-password").status_code == 403
    auth.reset_limits()
    assert _snapshot()["media_server"] == before["media_server"]

    owner.post(f"/api/cards/{card}/approve")
    changed = _make_main(owner, "tofa", agreed=agreed)
    assert changed.status_code == 409 and _numbers(changed.json()["detail"]["plan"]) == {"kept": 1, "there": 0, "to_send": 1, "deleted": 0}
    assert _servers(owner)[0]["kind"] == "plex"


def test_it_needs_the_same_cards_too(owner, plex, tofa):
    """The numbers can stay the same while they're about other cards. Matching a show by hand doesn't need the password."""
    lights, quiet = _card(owner, 1), _card(owner, 1, "The Quiet Year")
    there = {s["title"]: s for s in tofa.shows}
    tofa.shows = [there["Harbor Lights"]]
    tofa.episodes = [e for e in tofa.episodes if e["show"] == there["Harbor Lights"]["id"]]
    before = _preview(owner, "tofa")
    assert before["deleted"] == 1 and before["missing"] == ["The Quiet Year"]
    there["Harbor Lights"].update(there["The Quiet Year"] | {"id": there["Harbor Lights"]["id"]})
    after = _make_main(owner, "tofa", agreed=_agree(before))
    assert after.status_code == 409 and after.json()["detail"]["plan"]["missing"] == ["Harbor Lights"]
    assert _numbers(after.json()["detail"]["plan"]) == _numbers(before)
    assert all(owner.get(f"/api/cards/{c}").status_code == 200 for c in (lights, quiet))


def test_an_episode_it_doesnt_have(owner, plex, tofa):
    _card(owner, 1), _card(owner, 2)
    tofa.episodes = [e for e in tofa.episodes if e["id"] != uid(102)]
    got = _preview(owner, "tofa")
    assert (got["deleted"], got["missing"], got["fewer"]) == (1, [], ["Harbor Lights"])


# -- the swap ---------------------------------------------------------------------------------------------


def test_both_keep_their_cards_and_originals(owner, plex, tofa):
    sent, waiting = _card(owner, 1), _card(owner, 2)
    _send(owner, sent)
    render = _render(owner, sent)
    uploads = (len(plex.uploads), len(tofa.files))
    r = _make_main(owner, "tofa")
    assert r.status_code == 200, r.text
    main, extras = _servers(owner)
    assert (main["kind"], [e["kind"] for e in extras]) == ("tofa", ["plex"])
    assert (len(plex.uploads), len(tofa.files)) == uploads, "nothing was sent"

    assert _card(owner, 1) == sent and _status(owner, sent) == "applied" and _render(owner, sent) == render
    assert _status(owner, waiting) == "needs_review"
    there = owner.get(f"/api/cards/{sent}").json()["card"]["servers"][0]
    assert (there["kind"], there["state"], there["held"]) == ("plex", "sent", True)
    owner.post("/api/sync")
    assert _status(owner, sent) == "applied"

    assert owner.post(f"/api/cards/{sent}/restore").status_code == 200
    _drain()
    assert tofa.episode(uid(101))["uploads"] == [] and plex.uploads[plex.episode("101")["thumb"]] != render


def test_versions_styles_and_edits_are_kept(owner, plex, tofa):
    card = _card(owner, 1)
    detail = owner.get(f"/api/cards/{card}").json()
    owner.post(f"/api/episodes/{detail['episode']['id']}/layout", json={"force": True})
    _drain()
    show = _show(owner)["id"]
    versions = [v["id"] for v in owner.get(f"/api/cards/{card}").json()["versions"]]
    assert len(versions) == 2
    theme = owner.get(f"/api/shows/{show}/style").json()
    assert _make_main(owner, "tofa").status_code == 200
    assert _show(owner)["id"] == show and owner.get(f"/api/shows/{show}/style").json() == theme
    assert [v["id"] for v in owner.get(f"/api/cards/{card}").json()["versions"]] == versions


def test_shows_it_doesnt_have_go(owner, plex, tofa):
    gone, kept = _card(owner, 1, "The Quiet Year"), _card(owner, 1)
    tofa.shows = [s for s in tofa.shows if s["title"] == "Harbor Lights"]
    tofa.episodes = [e for e in tofa.episodes if e["show"] == tofa.shows[0]["id"]]
    assert _make_main(owner, "tofa").status_code == 200
    assert owner.get(f"/api/cards/{gone}").status_code == 404 and owner.get(f"/api/cards/{kept}").status_code == 200
    assert [s["title"] for s in owner.get("/api/shows").json()["shows"]] == ["Harbor Lights"]


def test_what_changed_there_goes_to_review(owner, plex, tofa):
    changed, kept = _card(owner, 1), _card(owner, 2)
    _send(owner, changed)
    _send(owner, kept)
    for n in (1, 2):
        tofa.change_picture(uid(100 + n), jpeg(70 + n))
    owner.post("/api/sync")
    server = _other(owner, "tofa")["id"]
    owner.post(f"/api/servers/{server}/keep", json={"episode_id": _episodes(owner)[2]["id"]})
    theirs = tofa.picture(uid(102))
    assert _make_main(owner, "tofa").status_code == 200
    assert _status(owner, changed) == "stale" and _status(owner, kept) == "needs_review"
    assert _episodes(owner)[1]["main"]["state"] == "stale"
    owner.post("/api/ready/send")
    _drain()
    assert tofa.picture(uid(102)) == theirs


def test_what_changed_on_the_old_main_server_isnt_the_new_ones_problem(owner, plex, tofa):
    card = _card(owner, 1)
    _send(owner, card)
    plex.change_thumb("101", jpeg(70))
    owner.post("/api/sync")
    assert _status(owner, card) == "stale"
    assert _make_main(owner, "tofa").status_code == 200
    ep = _episodes(owner)[1]
    assert ep["main"]["state"] == "sent" and ep["others"][0]["state"] == "stale"
    assert _status(owner, card) == "stale", "still in Review"


def test_libraries_and_mappings_turn_round(owner, plex, tofa):
    libs = owner.get("/api/libraries").json()["libraries"]
    tv = next(x for x in libs if x["title"] == "TV Shows")
    owner.put("/api/libraries", json={"libraries": [{"id": tv["id"], "spoiler_safe": True, "auto_apply": True}]})
    mine = _other(owner, "tofa")
    owner.put(f"/api/servers/{mine['id']}", json={"libraries": [{"id": mine["libraries"][0]["id"], "source_id": tv["id"]}]})
    assert _make_main(owner, "tofa").status_code == 200
    main, extras = _servers(owner)
    now = main["libraries"][0]
    assert (now["enabled"], now["spoiler_safe"], now["auto_apply"]) == (True, True, True)
    back = {x["title"]: x for x in extras[0]["libraries"]}
    assert back["TV Shows"]["source_id"] == now["id"] and back["TV Shows"]["matches"][str(now["id"])] == 2
    assert extras[0]["held"], "nothing goes to the old main server until its mapping is checked"
    assert not any(x["enabled"] for t, x in back.items() if t != "TV Shows"), "what wasn't included gets no cards"


def test_a_library_thats_off_there_isnt_included(owner, plex, tofa):
    card = _card(owner, 1)
    mine = _other(owner, "tofa")
    owner.put(f"/api/servers/{mine['id']}", json={"libraries": [{"id": mine["libraries"][0]["id"], "enabled": False}]})
    got = _preview(owner, "tofa")
    assert got["deleted"] == 1 and got["missing"] == ["Harbor Lights"]
    assert _make_main(owner, "tofa").status_code == 200
    assert not _servers(owner)[0]["libraries"][0]["enabled"] and owner.get(f"/api/cards/{card}").status_code == 404


def test_a_third_server_keeps_its_cards(owner, plex, tofa):
    with FakeJellyfin() as jellyfin:
        assert add_server(owner, "/api/servers/jellyfin/password", {"base_url": jellyfin.url, "username": "admin", "password": "secret"}).status_code == 200
        owner.post("/api/sync")
        card = _card(owner, 1)
        _send(owner, card)
        render = _render(owner, card)
        assert jellyfin.pictures[gid(101)] == render
        assert _make_main(owner, "tofa").status_code == 200
        assert all(s["held"] for s in _servers(owner)[1])
        states = {s["kind"]: s["state"] for s in owner.get(f"/api/cards/{card}").json()["card"]["servers"]}
        assert states == {"plex": "sent", "jellyfin": "sent"}
        owner.post(f"/api/cards/{card}/restore")
        _drain()
        assert jellyfin.pictures.get(gid(101)) != render


def test_a_show_matched_by_hand_is_found_the_other_way_round(owner, plex, tofa):
    for s in tofa.shows:
        if s["title"] == "Harbor Lights":
            s.update(title="Havenlichten", tmdb_id=9, imdb_id=None, tvdb_id=None)
    show, server = _show(owner), _other(owner, "tofa")["id"]
    owner.put(f"/api/servers/{server}/match", json={"show_id": show["id"], "remote_id": uid(100)})
    card = _card(owner, 1)
    _send(owner, card)
    assert _make_main(owner, "tofa").status_code == 200
    owner.post("/api/sync")
    assert _show(owner, "Havenlichten")["id"] == show["id"]
    assert owner.get(f"/api/cards/{card}").json()["card"]["servers"][0]["state"] == "sent"


def test_the_first_sync_after_it_lays_out_nothing(owner, plex, tofa):
    """An episode only the new main server has isn't new: it was there all along."""
    libs = owner.get("/api/libraries").json()["libraries"]
    owner.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "auto_apply": True}]})
    _card(owner, 1)
    tofa.episodes.append({**tofa.episode(uid(103)), "id": uid(104), "number": 4, "title": "Only there", "uploads": []})
    assert _make_main(owner, "tofa").status_code == 200
    _drain()
    assert _episodes(owner)[4]["card_id"] is None
    tofa.episodes.append({**tofa.episode(uid(103)), "id": uid(105), "number": 5, "title": "New", "uploads": []})
    owner.post("/api/sync")
    assert _episodes(owner)[5]["card_id"] is not None, "later ones are new"


# -- when it can't ----------------------------------------------------------------------------------------


def test_not_while_something_runs(owner, plex, tofa):
    from app.db import session_scope
    from app.models import Job

    card = _card(owner, 1)
    agreed, server = _agree(_preview(owner, "tofa")), _other(owner, "tofa")["id"]
    for job in ({"type": "sync", "status": "running"}, {"type": "apply", "status": "queued", "card_id": card}):
        with session_scope() as db:
            row = Job(**job)
            db.add(row)
            db.flush()
            job_id = row.id
        assert owner.post(f"/api/servers/{server}/main/preview").status_code == 409
        r = owner.post(f"/api/servers/{server}/main", json={"password": PASSWORD, "agreed": agreed})
        assert r.status_code == 409 and "Try again" in r.json()["detail"]
        with session_scope() as db:
            db.delete(db.get(Job, job_id))
    assert _servers(owner)[0]["kind"] == "plex"


def test_a_server_that_cant_be_read_changes_nothing(owner, plex, tofa):
    _card(owner, 1)
    agreed, server = _agree(_preview(owner, "tofa")), _other(owner, "tofa")["id"]
    tofa.claimed = False
    before = _snapshot()
    real, tofa.shows = tofa.shows, None  # every list of shows fails
    assert owner.post(f"/api/servers/{server}/main", json={"password": PASSWORD, "agreed": agreed}).status_code >= 400
    tofa.shows = real
    assert _snapshot() == before


def test_a_failure_halfway_changes_nothing(owner, plex, tofa, monkeypatch):
    from app import aura

    _send(owner, _card(owner, 1))
    agreed, server = _agree(_preview(owner, "tofa")), _other(owner, "tofa")["id"]
    before = _snapshot()

    def fail(*_a, **_k):
        raise RuntimeError("the disk is full")

    with monkeypatch.context() as m:
        m.setattr(aura, "settle", fail)
        with pytest.raises(RuntimeError):
            owner.post(f"/api/servers/{server}/main", json={"password": PASSWORD, "agreed": agreed})
    assert _snapshot() == before
    assert _make_main(owner, "tofa").status_code == 200, "and it can be tried again"


@pytest.mark.parametrize("method, path, body", [
    ("DELETE", "", None), ("POST", "/send", {}), ("POST", "/keep", {"episode_id": 1}), ("PUT", "/match", {"show_id": 1, "remote_id": "1"}),
])
def test_what_waits_for_a_swap_sees_the_new_roles(owner, plex, tofa, method, path, body):
    """Removing a server just as it became the main one took every card with it."""
    from app.db import session_scope, write_alone
    from app.models import MediaServer

    server = _other(owner, "tofa")["id"]
    got = []
    late = threading.Thread(target=lambda: got.append(owner.request(method, f"/api/servers/{server}{path}", json=body).status_code))
    with session_scope() as db:
        write_alone(db)
        late.start()
        late.join(0.5)
        assert late.is_alive(), "it has to wait"
        db.query(MediaServer).filter_by(role="main").one().role = "extra"
        db.flush()
        db.get(MediaServer, server).role = "main"
    late.join(20)
    assert got == [404]


def test_only_the_server_that_was_looked_at(owner, plex, tofa):
    """Someone at home without the password could put a server of their own in its place, under the same id."""
    from app.db import session_scope
    from app.models import MediaServer

    row, agreed = _other(owner, "tofa")["id"], _agree(_preview(owner, "tofa"))
    owner.delete(f"/api/servers/{row}")
    assert add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN}).status_code == 200
    with session_scope() as db:
        assert db.get(MediaServer, row) is not None, "the id is used again"
    r = _make_main(owner, "tofa", agreed=agreed)
    assert r.status_code == 409 and "look again" in r.json()["detail"]
    assert _servers(owner)[0]["kind"] == "plex"


def test_a_library_that_came_since_the_last_sync(owner, plex, tofa):
    before = FakeTofa(four_k=True)
    tofa.library_names, tofa.shows, tofa.episodes = before.library_names, before.shows, before.episodes
    card, was = _card(owner, 1), _snapshot()
    assert _numbers(_preview(owner, "tofa"))["kept"] == 1 and _snapshot() == was
    assert _make_main(owner, "tofa").status_code == 200
    assert {x["title"] for x in _servers(owner)[0]["libraries"]} == {"TV Shows", "4K TV Shows"} and _status(owner, card) == "needs_review"


# -- there and back again ---------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["plex", "jellyfin", "emby", "tofa"])
def test_there_and_back(owner, plex, kind):
    fakes = {"plex": lambda: FakePlex(machine_id="second"), "jellyfin": FakeJellyfin, "emby": lambda: FakeJellyfin(emby=True), "tofa": FakeTofa}
    with fakes[kind]() as other:
        if kind == "plex":
            path, body = "/api/plex/manual", {"base_url": other.url, "token": PLEX_TOKEN}
        elif kind == "tofa":
            path, body = "/api/servers/tofa/api-key", {"base_url": other.url, "api_key": TOFA_TOKEN}
        else:
            path, body = f"/api/servers/{kind}/api-key", {"base_url": other.url, "api_key": JELLYFIN_TOKEN}
        added = add_server(owner, path, body)
        assert added.status_code == 200, added.text
        there = added.json()["server"]["id"]
        owner.post("/api/sync")
        sent, waiting = _card(owner, 1), _card(owner, 2)
        _send(owner, sent)
        render, home = _render(owner, sent), _servers(owner)[0]["id"]

        def swap(server):
            plan = owner.post(f"/api/servers/{server}/main/preview").json()
            assert _numbers(plan) == {"kept": 2, "there": 1, "to_send": 0, "deleted": 0}, plan
            r = owner.post(f"/api/servers/{server}/main", json={"password": PASSWORD, "agreed": _agree(plan)})
            assert r.status_code == 200, r.text
            assert _servers(owner)[0]["id"] == server

        swap(there)
        assert _status(owner, sent) == "applied" and _status(owner, waiting) == "needs_review"
        assert owner.put(f"/api/servers/{home}", json={"checked": True}).status_code == 200
        swap(home)
        assert _status(owner, sent) == "applied" and _status(owner, waiting) == "needs_review"
        assert _render(owner, sent) == render == plex.uploads[plex.episode("101")["thumb"]]

        owner.put(f"/api/servers/{there}", json={"checked": True})
        owner.post(f"/api/cards/{sent}/restore")
        _drain()
        assert plex.uploads[plex.episode("101")["thumb"]] != render
        assert owner.get(f"/api/cards/{sent}").json()["card"]["servers"][0]["state"] == ""
        assert any(e["action"] == "main_server_changed" for e in owner.get("/api/events").json()["events"])


def _sent_there_and_changed(owner, tofa, *numbers):
    """These episodes' cards, sent, and replaced on Tofa by another picture that's kept there. Returns the pictures."""
    server = _other(owner, "tofa")["id"]
    for n in numbers:
        _send(owner, _card(owner, n))
        tofa.change_picture(uid(100 + n), jpeg(70 + n))
    owner.post("/api/sync")
    for n in numbers:
        assert owner.post(f"/api/servers/{server}/keep", json={"episode_id": _episodes(owner)[n]["id"]}).status_code == 200
    return [tofa.picture(uid(100 + n)) for n in numbers]


def test_a_kept_picture_isnt_sent_over_by_an_approved_card(owner, plex, tofa):
    theirs = _sent_there_and_changed(owner, tofa, 1)
    card = _card(owner, 1)
    owner.post(f"/api/episodes/{_episodes(owner)[1]['id']}/layout", json={"force": True})
    _drain()
    owner.post(f"/api/cards/{card}/approve")
    assert _status(owner, card) == "approved"
    assert _make_main(owner, "tofa").status_code == 200
    assert _status(owner, card) == "needs_review"
    owner.post("/api/ready/send")
    _drain()
    assert [tofa.picture(uid(101))] == theirs


def _during_the_swap(monkeypatch, call):
    """Runs `call` in another thread once Make main has begun to write, so it can only write after it. Returns what it returned."""
    from app.servers import swap

    got, make = [], swap.make
    late = threading.Thread(target=lambda: got.append(call()))

    def slowly(*args):
        late.start()
        late.join(0.7)
        assert late.is_alive(), "it has to wait"
        make(*args)

    monkeypatch.setattr(swap, "make", slowly)

    def result():
        late.join(30)
        return got[0]

    return result


@pytest.mark.parametrize("path, body", [
    ("/api/cards/{card}/apply", None), ("/api/cards/{card}/pick", {"use": "frametxt"}), ("/api/shows/{show}/apply", {}), ("/api/ready/send", None),
    ("/api/shows/bulk", {"action": "send"}), ("/api/queue/retry", {}),
])
def test_a_kept_picture_isnt_sent_over_by_a_send_just_then(owner, plex, tofa, monkeypatch, path, body):
    """The send was asked for while the old server was the main one, where the card was ready to go."""
    theirs = _sent_there_and_changed(owner, tofa, 1)
    card, show = _card(owner, 1), _show(owner)["id"]
    owner.post(f"/api/episodes/{_episodes(owner)[1]['id']}/layout", json={"force": True})
    _drain()
    owner.post(f"/api/cards/{card}/approve")
    if "retry" in path:
        _failed_send(card)
    if "bulk" in path:
        body = {**body, "show_ids": [show]}
    result = _during_the_swap(monkeypatch, lambda: owner.post(path.format(card=card, show=show), json=body).status_code)
    assert _make_main(owner, "tofa").status_code == 200
    assert result() in (200, 409)
    _drain()
    assert [tofa.picture(uid(101))] == theirs
    assert _status(owner, card) == "needs_review"


@pytest.mark.parametrize("path, body", [("/api/cards/{card}/approve", None), ("/api/shows/{show}/approve", {}), ("/api/shows/bulk", {"action": "approve"})])
def test_approving_just_then_isnt_choosing_it_over_a_kept_picture(owner, plex, tofa, monkeypatch, path, body):
    theirs = _sent_there_and_changed(owner, tofa, 1)
    card, show = _card(owner, 1), _show(owner)["id"]
    owner.post(f"/api/episodes/{_episodes(owner)[1]['id']}/layout", json={"force": True})
    _drain()
    if "bulk" in path:
        body = {**body, "show_ids": [show]}
    result = _during_the_swap(monkeypatch, lambda: owner.post(path.format(card=card, show=show), json=body))
    assert _make_main(owner, "tofa").status_code == 200
    assert result().status_code == 409 and "main media server just changed" in result().json()["detail"]
    assert _status(owner, card) == "needs_review"
    owner.post("/api/ready/send")
    _drain()
    assert [tofa.picture(uid(101))] == theirs


@pytest.mark.parametrize("path, body", [
    ("/api/cards/1/restore", None), ("/api/shows/1/restore", {}), ("/api/data/restore-all", None), ("/api/shows/bulk", {"action": "restore", "show_ids": [1]}),
    ("/api/queue/clear", {}), ("/api/queue/cancel", {}),
])
def test_what_changes_cards_has_the_database_to_itself_first(owner, plex, tofa, path, body):
    """So a Make main can't come between looking at the cards and changing them."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    _send(owner, _card(owner, 1))
    _failed_send(_card(owner, 1))
    said = []

    def note(_conn, _cursor, statement, *_):
        said.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        assert owner.post(path, json=body).status_code == 200
    finally:
        event.remove(Engine, "before_cursor_execute", note)
    looks = next(i for i, s in enumerate(said) if "FROM card" in s or "FROM job" in s)
    assert any(s.startswith("BEGIN IMMEDIATE") for s in said[:looks])


def test_a_failed_send_isnt_for_the_new_main_server(owner, plex, tofa):
    card = _card(owner, 1)
    owner.post(f"/api/cards/{card}/approve")
    _failed_send(card)
    assert _make_main(owner, "tofa").status_code == 200
    assert owner.get("/api/queue").json()["summary"]["failed"] == 0
    assert _status(owner, card) == "approved" and owner.get("/api/ready").json()["count"] == 1


@pytest.mark.parametrize("status", ["queued", "failed"])
def test_trying_again_while_a_layout_waits(owner, plex, tofa, status):
    from app.db import session_scope
    from app.models import Card

    theirs = _sent_there_and_changed(owner, tofa, 1)
    card = _card(owner, 1)
    assert _make_main(owner, "tofa").status_code == 200
    _failed_send(card)
    with session_scope() as db:
        db.get(Card, card).status = status
    owner.post("/api/queue/retry", json={})
    _drain()
    assert [tofa.picture(uid(101))] == theirs


def test_a_kept_picture_isnt_sent_over_without_review(owner, plex, tofa):
    from app import worker
    from app.db import session_scope
    from app.models import Card, Library

    theirs = _sent_there_and_changed(owner, tofa, 1)
    card = _card(owner, 1)
    assert _make_main(owner, "tofa").status_code == 200
    with session_scope() as db:
        db.query(Library).update({"auto_apply": True})
        worker.enqueue_layout(db, [db.get(Card, card).episode], force=True, auto=True)
    _drain()
    assert [tofa.picture(uid(101))] == theirs and _status(owner, card) == "needs_review"


def _failed_send(card):
    from app.db import session_scope
    from app.models import Job

    with session_scope() as db:
        db.add(Job(type="apply", card_id=card, status="failed", message="plex_unreachable", error="It didn't answer"))


def test_a_kept_picture_isnt_sent_over_by_trying_again(owner, plex, tofa):
    """A send that failed on the old main server, tried again after the swap."""
    theirs = _sent_there_and_changed(owner, tofa, 1, 2)
    one, two = _card(owner, 1), _card(owner, 2)
    assert _make_main(owner, "tofa").status_code == 200
    _failed_send(one), _failed_send(two)
    owner.post(f"/api/cards/{two}/approve")  # chosen after all
    assert owner.post("/api/queue/retry", json={}).json()["retried"] == 1
    _drain()
    assert tofa.picture(uid(101)) == theirs[0] and tofa.picture(uid(102)) == _render(owner, two)
    assert (_status(owner, one), _status(owner, two)) == ("needs_review", "applied")
    assert owner.get("/api/queue").json()["summary"]["failed"] == 0


def test_a_kept_picture_isnt_sent_over_by_a_new_style(owner, plex, tofa):
    """A sent card waiting to be laid out again for a new default title style, and to go out again after that."""
    from app import worker
    from app.db import session_scope
    from app.models import Card

    theirs = _sent_there_and_changed(owner, tofa, 1)
    card = _card(owner, 1)
    with session_scope() as db:
        worker.enqueue_layout(db, [db.get(Card, card).episode], force=True, send_again=True)
    assert _make_main(owner, "tofa").status_code == 200
    _drain()
    assert [tofa.picture(uid(101))] == theirs and _status(owner, card) == "needs_review"


def test_looking_for_libraries_just_then(owner, plex, tofa, monkeypatch):
    """The old main server answers after the swap: that's not the main server's list any more."""
    from app.servers.plex import PlexServerClient

    look, swapped = PlexServerClient.tv_libraries, []

    def slowly(self):
        there = look(self)
        if not swapped:
            swapped.append(True)
            assert _make_main(owner, "tofa").status_code == 200
        return [*there, replace(there[0], key="99", title="Just added")]

    before = {x["id"] for x in owner.get("/api/libraries").json()["libraries"]}
    tofas = [x["title"] for x in _other(owner, "tofa")["libraries"]]
    monkeypatch.setattr(PlexServerClient, "tv_libraries", slowly)
    after = owner.get("/api/libraries?refresh=true").json()["libraries"]
    assert swapped and after and not before & {x["id"] for x in after}
    assert [x["title"] for x in after] == tofas
    assert "Just added" not in [x["title"] for x in _other(owner, "plex")["libraries"]], "the next sync finds it"


def test_a_kept_picture_is_still_kept_after_there_and_back(owner, plex, tofa):
    _sent_there_and_changed(owner, tofa, 1, 2)
    one, two = _card(owner, 1), _card(owner, 2)
    assert _make_main(owner, "tofa").status_code == 200
    _looks_right(owner, "plex")
    _send(owner, two)  # not kept any more
    assert _make_main(owner, "plex").status_code == 200
    states = {c: owner.get(f"/api/cards/{c}").json()["card"]["servers"][0]["state"] for c in (one, two)}
    assert states == {one: "kept", two: "sent"}
    assert _status(owner, one) == _status(owner, two) == "applied"


def test_a_card_that_went_only_to_the_old_main_server(owner, plex, tofa):
    """It's to send on the new one, and sent again once the old one is back."""
    from app.db import session_scope
    from app.models import EpisodeLink

    card = _card(owner, 1)
    _send(owner, card)
    with session_scope() as db:
        link = db.query(EpisodeLink).filter(EpisodeLink.remote_id.endswith(uid(101))).one()
        link.state, link.sent_version_id, link.sent_thumb = "", None, None
    assert _make_main(owner, "tofa").status_code == 200 and _status(owner, card) == "approved"
    _looks_right(owner, "plex")
    assert _numbers(_preview(owner, "plex")) == {"kept": 1, "there": 1, "to_send": 0, "deleted": 0}
    assert _make_main(owner, "plex").status_code == 200 and _status(owner, card) == "applied"


def test_a_library_that_was_off_stays_off(owner, plex, tofa):
    card = _card(owner, 1)
    libs = owner.get("/api/libraries").json()["libraries"]
    owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": False, "auto_apply": True} for x in libs]})
    assert _make_main(owner, "tofa").status_code == 200
    assert not any(x["enabled"] or x["auto_apply"] for x in _servers(owner)[0]["libraries"])
    assert owner.get(f"/api/cards/{card}").status_code == 200, "its cards are kept, as when it was turned off"


def test_every_show_that_goes_is_named(owner, plex, tofa):
    from app.db import session_scope
    from app.models import Card, Episode, Library, Show

    with session_scope() as db:
        lib = db.query(Library).filter_by(title="TV Shows").first()
        for n in range(12):
            show = Show(library_id=lib.id, remote_id=f"gone-{n}", title=f"Gone {n:02d}")
            show.episodes.append(Episode(remote_id=f"gone-ep-{n}", season=1, number=1, title="One"))
            db.add(show)
            db.flush()
            db.add(Card(episode_id=show.episodes[0].id, status="needs_review", current_version_id=9000 + n))
    assert _preview(owner, "tofa")["missing"] == [f"Gone {n:02d}" for n in range(12)]


def test_a_mapping_with_nothing_to_go_with_is_chosen_again(owner):
    """Jellyfin's library got the 4K cards, and Tofa has no 4K library. It doesn't turn into any library."""
    with FakePlex(four_k=True) as plex, FakeTofa() as tofa, FakeJellyfin() as jellyfin:
        owner.post("/api/plex/manual", json={"base_url": plex.url, "token": PLEX_TOKEN})
        libs = owner.get("/api/libraries").json()["libraries"]
        owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs]})
        owner.post("/api/sync")
        four_k = next(x["id"] for x in libs if x["title"] == "TV Shows 4K")
        tv = next(x["id"] for x in libs if x["title"] == "TV Shows")
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN}, [{"id": 0, "source_id": tv}])
        add_server(owner, "/api/servers/jellyfin/api-key", {"base_url": jellyfin.url, "api_key": JELLYFIN_TOKEN}, [{"id": 0, "source_id": four_k}])
        owner.post("/api/sync")
        assert _make_main(owner, "tofa").status_code == 200
        lib = _other(owner, "jellyfin")["libraries"][0]
        assert (lib["source_id"], lib["source_lost"]) == (None, True)
        assert owner.put(f"/api/servers/{_other(owner, 'jellyfin')['id']}", json={"checked": True}).status_code == 409


# -- several copies ---------------------------------------------------------------------------------------


def test_each_copy_there_gets_a_card_of_its_own(owner, plex):
    """Tofa's TV and 4K copies had the same card. Each keeps it, sent, and its own original."""
    with FakeTofa(four_k=True) as tofa:
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
        owner.post("/api/sync")
        card = _card(owner, 1)
        _send(owner, card)
        render = _render(owner, card)
        assert tofa.picture(uid(101)) == tofa.picture(uid(301)) == render
        assert _numbers(_preview(owner, "tofa")) == {"kept": 1, "there": 1, "to_send": 0, "deleted": 0}
        assert _make_main(owner, "tofa").status_code == 200
        owner.post("/api/sync")

        both = {}
        for s in owner.get("/api/shows").json()["shows"]:
            if s["title"] == "Harbor Lights":
                ep = next(e for e in owner.get(f"/api/shows/{s['id']}").json()["seasons"][0]["episodes"] if e["number"] == 1)
                both[s["library_title"]] = ep["card_id"]
        assert set(both) == {"TV Shows", "4K TV Shows"} and both["TV Shows"] == card
        copy = both["4K TV Shows"]
        assert _status(owner, card) == _status(owner, copy) == "applied" and _render(owner, copy) == render

        owner.post(f"/api/cards/{copy}/restore")
        _drain()
        assert tofa.episode(uid(301))["uploads"] == [] and tofa.picture(uid(101)) == render, "one at a time"
        owner.post(f"/api/cards/{card}/restore")
        _drain()
        assert tofa.episode(uid(101))["uploads"] == []


def test_an_approved_card_and_its_copy_are_ready_to_send_after_it(owner, plex):
    """Approved, and not sent yet. Both go to the new main server, and then with Send N cards to the old one."""
    with FakeTofa(four_k=True) as tofa:
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
        owner.post("/api/sync")
        card = _card(owner, 1)
        owner.post(f"/api/cards/{card}/approve")
        render = _render(owner, card)
        assert _make_main(owner, "tofa").status_code == 200
        assert owner.post("/api/ready/send").json()["queued"] == 2
        _drain()
        assert tofa.picture(uid(101)) == tofa.picture(uid(301)) == render

        assert not plex.uploads, "its mapping isn't checked yet"
        _looks_right(owner, "plex")
        owner.post("/api/sync")
        assert _other(owner, "plex")["counts"]["to_send"] == 1
        assert owner.post(f"/api/servers/{_other(owner, 'plex')['id']}/send").json()["queued"] >= 1
        _drain()
        assert plex.uploads[plex.episode("101")["thumb"]] == render


@pytest.mark.parametrize("before", ["kept there", "edited and back"])
def test_a_card_that_was_sent_can_go_to_the_next_main_server(owner, plex, tofa, before):
    """It went back to Review for a while, which took its approval back, and then it was the one that server shows."""
    card = _card(owner, 1)
    if before == "kept there":
        _sent_there_and_changed(owner, tofa, 1)
        assert _make_main(owner, "tofa").status_code == 200
        _looks_right(owner, "plex")
        assert _make_main(owner, "plex").status_code == 200
    else:
        _send(owner, card)
        version = owner.get(f"/api/cards/{card}").json()["version"]
        owner.post(f"/api/cards/{card}/versions", json={"doc": version["layers"]})
        owner.post(f"/api/cards/{card}/current", json={"version_id": version["id"]})
        assert _make_main(owner, "tofa").status_code == 200
    assert _status(owner, card) == "applied"
    with FakeJellyfin() as jellyfin:
        add_server(owner, "/api/servers/jellyfin/api-key", {"base_url": jellyfin.url, "api_key": JELLYFIN_TOKEN})
        owner.post("/api/sync")
        assert _make_main(owner, "jellyfin").status_code == 200 and _status(owner, card) == "approved"
        assert owner.post("/api/ready/send").json()["queued"] == 1
        _drain()
        assert jellyfin.pictures[gid(101)] == _render(owner, card)


def test_restore_leaves_a_card_that_was_sent_ready_to_send(owner, plex, tofa):
    card = _card(owner, 1)
    _sent_there_and_changed(owner, tofa, 1)
    assert _make_main(owner, "tofa").status_code == 200
    _looks_right(owner, "plex")
    assert _make_main(owner, "plex").status_code == 200
    owner.post(f"/api/cards/{card}/restore")
    _drain()
    assert _status(owner, card) == "approved"


@pytest.mark.parametrize("state", ["stale", "taken_over"])
def test_a_newer_card_replaced_on_the_new_main_server_can_be_sent_after_the_update(owner, plex, tofa, monkeypatch, state):
    """2.5.1 didn't keep which version was approved (migration 0030). This one went to the old main server only."""
    import importlib

    from sqlalchemy import text

    from app.db import session_scope

    card = _card(owner, 1)
    _send(owner, card)
    if state == "taken_over":
        tofa.change_picture(uid(101), jpeg(71))
        owner.post("/api/sync")
        _send(owner, card)
    tofa.change_picture(uid(101), jpeg(72))
    owner.post("/api/sync")
    owner.post(f"/api/cards/{card}/versions", json={"doc": owner.get(f"/api/cards/{card}").json()["version"]["layers"]})
    owner.post(f"/api/cards/{card}/approve")
    with monkeypatch.context() as down:
        if state == "stale":
            from app.servers.base import ServerError
            from app.servers.tofa import TofaClient

            def no(*_a, **_k):
                raise ServerError("Can't reach Tofa", "unreachable")

            down.setattr(TofaClient, "upload_thumb", no)
        owner.post(f"/api/shows/{_show(owner)['id']}/apply", json={})
        _drain()
    assert _make_main(owner, "tofa").status_code == 200 and _status(owner, card) == state
    with session_scope() as db:
        db.execute(text("UPDATE card SET approved_version_id = NULL"))
        db.execute(text(importlib.import_module("app.migrations.versions.0030_approved_version").FILL))
    assert owner.post(f"/api/cards/{card}/apply").status_code == 200
    _drain()
    assert _status(owner, card) == "applied"


def _without_ids(plex, tofa):
    """Harbor Lights as a server has it that never matched it: only its title."""
    plex.shows = [{k: v for k, v in s.items() if s["title"] != "Harbor Lights" or k not in ("Guid", "year")} for s in plex.shows]
    for s in tofa.shows:
        if s["title"] == "Harbor Lights":
            s.update(tmdb_id=None, imdb_id=None, tvdb_id=None, release_date=None)


def _there(owner, plex, tofa):
    """A card sent from Plex, which has the show in TV and in 4K, and then Tofa made the main server. Returns the card."""
    owner.post("/api/plex/manual", json={"base_url": plex.url, "token": PLEX_TOKEN})
    libs = owner.get("/api/libraries").json()["libraries"]
    owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs]})
    owner.post("/api/sync")
    add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
    owner.post("/api/sync")
    tv = next(s for s in owner.get("/api/shows").json()["shows"] if (s["title"], s["library_title"]) == ("Harbor Lights", "TV Shows"))
    ep = owner.get(f"/api/shows/{tv['id']}").json()["seasons"][0]["episodes"][0]
    owner.post(f"/api/episodes/{ep['id']}/layout", json={})
    _drain()
    card = owner.get(f"/api/shows/{tv['id']}").json()["seasons"][0]["episodes"][0]["card_id"]
    _send(owner, card)
    assert _make_main(owner, "tofa").status_code == 200
    return card


def test_back_to_a_server_with_two_copies_known_only_by_title(owner):
    """Both of Plex's libraries were mapped to Tofa's one, so two shows there had the title, and the sent card was deleted."""
    with FakePlex(four_k=True) as plex, FakeTofa() as tofa:
        _without_ids(plex, tofa)
        plex.library_names["3"] = "The good ones"
        card = _there(owner, plex, tofa)
        main, back = _servers(owner)[0], _other(owner, "plex")
        libs = [{"id": x["id"], "source_id": main["libraries"][0]["id"]} for x in back["libraries"]]
        assert owner.put(f"/api/servers/{back['id']}", json={"libraries": libs, "checked": True}).status_code == 200
        assert _numbers(_preview(owner, "plex")) == {"kept": 1, "there": 0, "to_send": 1, "deleted": 0}
        assert _make_main(owner, "plex").status_code == 200
        assert _status(owner, card) == "applied" and _render(owner, card) == plex.uploads[plex.episode("101")["thumb"]]
        assert sum(s["title"] == "Harbor Lights" for s in owner.get("/api/shows").json()["shows"]) == 2


def test_back_to_a_server_where_the_show_has_another_name_now(owner):
    """Its card is there, so that's the episode, whatever the show is called."""
    with FakePlex() as plex, FakeTofa() as tofa:
        _without_ids(plex, tofa)
        card = _there(owner, plex, tofa)
        _looks_right(owner, "plex")
        for i, s in enumerate(plex.shows):
            if s["title"] == "Harbor Lights":
                plex.shows[i] = {**s, "title": "Havenlichten"}
        assert _numbers(_preview(owner, "plex")) == {"kept": 1, "there": 1, "to_send": 0, "deleted": 0}
        assert _make_main(owner, "plex").status_code == 200 and _status(owner, card) == "applied"


@pytest.mark.parametrize("case", ["no other card", "another waits", "mapped"])
def test_the_card_thats_there_is_kept(owner, case):
    """Tofa shows the TV card. The 4K library's isn't sent, so it doesn't take its place, whatever the mapping says by now."""
    with FakePlex(four_k=True) as plex, FakeTofa() as tofa:
        owner.post("/api/plex/manual", json={"base_url": plex.url, "token": PLEX_TOKEN})
        libs = owner.get("/api/libraries").json()["libraries"]
        owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs]})
        owner.post("/api/sync")
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
        owner.post("/api/sync")
        cards = {}
        for title in ["TV Shows"] + ["TV Shows 4K"] * (case != "no other card"):
            show = next(s for s in owner.get("/api/shows").json()["shows"] if (s["title"], s["library_title"]) == ("Harbor Lights", title))
            ep = owner.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"][0]
            owner.post(f"/api/episodes/{ep['id']}/layout", json={})
            _drain()
            cards[title] = owner.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"][0]["card_id"]
            if title == "TV Shows":
                _send(owner, cards[title])
        render = _render(owner, cards["TV Shows"])
        assert tofa.picture(uid(101)) == render
        if case != "another waits":
            four_k = next(x["id"] for x in libs if x["title"] == "TV Shows 4K")
            server = _other(owner, "tofa")
            assert owner.put(f"/api/servers/{server['id']}", json={"libraries": [{"id": server["libraries"][0]["id"], "source_id": four_k}]}).status_code == 200
        owner.post("/api/sync")
        assert _preview(owner, "tofa")["there"] == 1
        assert _make_main(owner, "tofa").status_code == 200
        assert _status(owner, cards["TV Shows"]) == "applied" and _render(owner, cards["TV Shows"]) == render
        owner.post(f"/api/cards/{cards['TV Shows']}/restore")
        _drain()
        assert tofa.episode(uid(101))["uploads"] == []


def test_a_copy_of_a_card_thats_queued_waits_for_nothing(owner, plex):
    from app.db import session_scope
    from app.models import Card, Job

    with FakeTofa(four_k=True) as tofa:
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
        owner.post("/api/sync")
        card = _card(owner, 1)
        with session_scope() as db:
            db.get(Card, card).status = "queued"
            db.add(Job(type="layout", status="queued", card_id=card))
        assert _make_main(owner, "tofa").status_code == 200
        with session_scope() as db:
            assert {c.id == card: c.status for c in db.query(Card)} == {True: "queued", False: "needs_review"}


def test_two_copies_here_and_one_there(owner):
    """Plex's TV and 4K copies each have a card, and Tofa has the show once: one card is left over."""
    with FakePlex(four_k=True) as plex, FakeTofa() as tofa:
        owner.post("/api/plex/manual", json={"base_url": plex.url, "token": PLEX_TOKEN})
        libs = owner.get("/api/libraries").json()["libraries"]
        owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs]})
        owner.post("/api/sync")
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
        for s in owner.get("/api/shows").json()["shows"]:
            if s["title"] == "Harbor Lights":
                ep = owner.get(f"/api/shows/{s['id']}").json()["seasons"][0]["episodes"][0]
                owner.post(f"/api/episodes/{ep['id']}/layout", json={})
        _drain()
        got = _preview(owner, "tofa")
        assert (got["kept"], got["deleted"], got["missing"], got["fewer"]) == (1, 1, [], ["Harbor Lights"])


def test_two_copies_on_both_sides_keep_both_cards(owner):
    """Nothing was mapped, so both of Tofa's copies got the TV card. The 4K card isn't thrown away: Tofa's 4K copy gets it."""
    with FakePlex(four_k=True) as plex, FakeTofa(four_k=True) as tofa:
        owner.post("/api/plex/manual", json={"base_url": plex.url, "token": PLEX_TOKEN})
        libs = owner.get("/api/libraries").json()["libraries"]
        owner.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs]})
        owner.post("/api/sync")
        add_server(owner, "/api/servers/tofa/api-key", {"base_url": tofa.url, "api_key": TOFA_TOKEN})
        owner.post("/api/sync")
        cards = {}
        for s in owner.get("/api/shows").json()["shows"]:
            if s["title"] == "Harbor Lights":
                ep = owner.get(f"/api/shows/{s['id']}").json()["seasons"][0]["episodes"][0]
                owner.post(f"/api/episodes/{ep['id']}/layout", json={})
                _drain()
                cards[s["library_title"]] = owner.get(f"/api/shows/{s['id']}").json()["seasons"][0]["episodes"][0]["card_id"]
        owner.post("/api/sync")
        for card in cards.values():
            _send(owner, card)
        assert _numbers(_preview(owner, "tofa")) == {"kept": 2, "there": 1, "to_send": 1, "deleted": 0}
        assert _make_main(owner, "tofa").status_code == 200
        assert _status(owner, cards["TV Shows"]) == "applied" and _status(owner, cards["TV Shows 4K"]) == "approved"
        _send(owner, cards["TV Shows 4K"])
        assert tofa.picture(uid(301)) == _render(owner, cards["TV Shows 4K"])
        owner.post(f"/api/cards/{cards['TV Shows 4K']}/restore")
        _drain()
        assert tofa.episode(uid(301))["uploads"] == [], "its own picture, not the card that was there in between"


# -- Finish switching ------------------------------------------------------------------------


def _finish(client):  # noqa: F811
    left = client.get("/api/servers").json()["finish"]
    assert client.get("/api/status").json()["finish_switching"] == (left is not None)
    return None if left is None else {i["id"]: i["done"] for i in left["items"]}


def _looks_right(client, kind):  # noqa: F811
    assert client.put(f"/api/servers/{_other(client, kind)['id']}", json={"checked": True}).status_code == 200


def test_mappings_are_left_until_every_server_was_checked(owner, plex, tofa):
    assert _finish(owner) is None
    with FakeJellyfin() as jellyfin:
        add_server(owner, "/api/servers/jellyfin/api-key", {"base_url": jellyfin.url, "api_key": JELLYFIN_TOKEN})
        owner.post("/api/sync")
        assert _make_main(owner, "tofa").status_code == 200
        assert _finish(owner) == {"mappings": False}, "no media folder and no webhook"
        left = owner.get("/api/servers").json()["finish"]
        assert (left["old"], sorted(left["to_check"]), left["others"]) == ("Fake Plex", ["Fake Jellyfin", "Fake Plex"], 2)
        _looks_right(owner, "plex")
        assert _finish(owner) == {"mappings": False}
        assert owner.delete(f"/api/servers/{_other(owner, 'jellyfin')['id']}").status_code == 200
        assert _finish(owner) is None

    # A mapping to check for another reason later isn't part of switching.
    from app import servers
    from app.db import session_scope
    from app.models import MediaServer

    with session_scope() as db:
        servers.hold_sending(db, db.query(MediaServer).filter(MediaServer.role == "extra").one())
    assert _finish(owner) is None


def test_webhook_is_left_until_the_new_main_server_calls(owner, plex, tofa):
    state = owner.put("/api/settings/plex-webhook", json={"on": True}).json()
    _make_main(owner, "tofa")
    assert _finish(owner) == {"webhook": False, "mappings": False}

    def call(server_id):
        body = {"data": {"sample": True}, "event": "episode.imported", "server": {"id": server_id, "name": "tofa"}, "version": 2}
        assert owner.post(f"/api/servers/webhook?code={state['code']}", json=body).status_code == 200

    old = {"event": "library.new", "Metadata": {"type": "episode", "title": "Riptide"}}
    owner.post(f"/api/plex/webhook?code={state['code']}", json=old)
    call("another-tofa")
    assert _finish(owner)["webhook"] is False
    call(TOFA_ID)
    assert _finish(owner) == {"webhook": True, "mappings": False}
    _looks_right(owner, "plex")
    assert _finish(owner) is None


def test_a_call_from_the_old_main_server_just_then_isnt_the_new_ones(owner, plex, tofa, monkeypatch):
    state = owner.put("/api/settings/plex-webhook", json={"on": True}).json()
    old = {"event": "library.new", "Metadata": {"type": "episode", "title": "Riptide"}}
    result = _during_the_swap(monkeypatch, lambda: owner.post(f"/api/plex/webhook?code={state['code']}", json=old).json()["action"])
    assert _make_main(owner, "tofa").status_code == 200
    assert result() == "other_server"
    assert _finish(owner)["webhook"] is False


def test_webhook_can_be_dismissed(owner, plex, tofa):
    owner.put("/api/settings/plex-webhook", json={"on": True})
    _make_main(owner, "tofa")
    _looks_right(owner, "plex")
    assert owner.post("/api/servers/finish/mappings/dismiss").status_code == 422
    assert owner.post("/api/servers/finish/webhook/dismiss").json() == {"finish": None}
    assert _finish(owner) is None


@pytest.fixture
def media_folder(owner, tmp_path, monkeypatch):
    from app.config import get_settings

    root = tmp_path / "videos"
    root.mkdir()
    monkeypatch.setenv("FRAMETXT_MEDIA", str(root))
    get_settings.cache_clear()
    yield root
    monkeypatch.undo()
    get_settings.cache_clear()


def _video(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")


def test_media_folder_is_found_by_itself(owner, plex, tofa, media_folder):
    for show in ("Harbor Lights", "The Quiet Year"):
        _video(media_folder / show / "Season 01" / f"{show} - S01E01.mkv")
    _make_main(owner, "tofa")
    assert _finish(owner) == {"media": True, "mappings": False}
    assert owner.get("/api/servers").json()["finish"]["media_path"] == _servers(owner)[0]["media_path"] == "/media/tv"


def test_media_folder_is_left_until_its_videos_are_there(owner, plex, tofa, media_folder):
    _video(media_folder / "other.mkv")
    _make_main(owner, "tofa")
    assert _finish(owner) == {"media": False, "mappings": False}
    owner.post("/api/sync")
    assert _finish(owner)["media"] is False
    for show in ("Harbor Lights", "The Quiet Year"):
        _video(media_folder / "Series" / show / "Season 01" / f"{show} - S01E01.mkv")
    main = _servers(owner)[0]
    assert owner.put(f"/api/servers/{main['id']}", json={"media_path": "/media/tv/nope"}).status_code == 200
    assert _finish(owner)["media"] is False
    assert owner.put("/api/settings/media", json={"plex_prefix": None}).status_code == 200
    owner.post("/api/sync")
    assert _finish(owner)["media"] is False, "the videos are in a folder the paths there don't have"
    shutil.move(media_folder / "Series" / "Harbor Lights", media_folder / "Harbor Lights")
    shutil.move(media_folder / "Series" / "The Quiet Year", media_folder / "The Quiet Year")
    owner.post("/api/sync")
    assert _finish(owner) == {"media": True, "mappings": False}


def test_whats_left_isnt_in_a_settings_file(owner, plex, tofa):
    _make_main(owner, "tofa")
    assert "finish_switching" not in owner.post("/api/data/export", json={}).text
