"""Several servers (step 4 of docs/MediaServers-Plan.md): Plex is the main server, Tofa and Jellyfin get every card too.
Their episodes are matched to Plex's on each sync; each keeps its own sent state, backup and change check."""

import pytest
from fakejellyfin import FakeJellyfin, gid
from fakeplex import jpeg
from faketofa import TOKEN as TOFA_TOKEN
from faketofa import FakeTofa, uid
from test_tofa import _drain, _status


@pytest.fixture
def fake_tofa():
    with FakeTofa() as fake:
        yield fake


@pytest.fixture
def fake_jellyfin():
    with FakeJellyfin() as fake:
        yield fake


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    with TestClient(main.app) as c:
        yield c


def _plex_laid_out(client, fake_plex):
    from fakeplex import TOKEN as PLEX_TOKEN

    assert client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN}).status_code == 200
    libs = client.get("/api/libraries").json()["libraries"]
    client.put("/api/libraries", json={"libraries": [{"id": libs[0]["id"], "enabled": True}]})
    client.post("/api/sync")
    show = next(s for s in client.get("/api/shows").json()["shows"] if s["title"] == "Harbor Lights")
    client.post(f"/api/shows/{show['id']}/layout", json={})
    _drain()
    eps = [e for e in client.get(f"/api/shows/{show['id']}").json()["seasons"][0]["episodes"] if e["card_id"]]
    assert len(eps) >= 2
    return eps


def _add_extras(client, fake_tofa, fake_jellyfin):
    tofa = client.post("/api/servers/tofa/api-key", json={"base_url": fake_tofa.url, "api_key": TOFA_TOKEN, "extra": True})
    assert tofa.status_code == 200, tofa.text
    assert tofa.json()["server"]["role"] == "extra"
    jf = client.post(
        "/api/servers/jellyfin/password",
        json={"base_url": fake_jellyfin.url, "username": "admin", "password": "secret", "extra": True},
    )
    assert jf.status_code == 200, jf.text
    client.post("/api/sync")
    return client.get("/api/servers").json()


def _send(client, card_id):
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()


def _servers(client, card_id):
    return {s["kind"]: s for s in client.get(f"/api/cards/{card_id}").json()["card"]["servers"]}


def test_one_send_goes_to_every_server(client, fake_plex, fake_tofa, fake_jellyfin):
    eps = _plex_laid_out(client, fake_plex)
    listed = _add_extras(client, fake_tofa, fake_jellyfin)
    assert listed["main"]["kind"] == "plex"
    assert [s["kind"] for s in listed["extras"]] == ["tofa", "jellyfin"]
    tofa_row = listed["extras"][0]
    assert tofa_row["counts"]["episodes"] >= 3 and tofa_row["sync"]["shows"] >= 1 and "error" not in tofa_row["sync"]
    status = client.get("/api/status").json()
    assert [e["kind"] for e in status["extras"]] == ["tofa", "jellyfin"] and status["server"]["kind"] == "plex"

    card_id, number = eps[0]["card_id"], eps[0]["number"]
    _send(client, card_id)
    render = client.get(f"/api/cards/{card_id}/render").content
    assert _status(client, card_id) == "applied"
    assert fake_tofa.picture(uid(100 + number)) == render
    assert fake_jellyfin.pictures[gid(100 + number)] == render
    assert {k: s["state"] for k, s in _servers(client, card_id).items()} == {"tofa": "sent", "jellyfin": "sent"}

    # A sync afterwards leaves everything sent.
    client.post("/api/sync")
    assert _status(client, card_id) == "applied"
    assert {k: s["state"] for k, s in _servers(client, card_id).items()} == {"tofa": "sent", "jellyfin": "sent"}

    # Restore puts the originals back everywhere: Tofa deletes the upload, Jellyfin gets its own picture back.
    assert client.post(f"/api/cards/{card_id}/restore").status_code == 200
    _drain()
    assert _status(client, card_id) == "approved"
    tofa_ep = fake_tofa.episode(uid(100 + number))
    assert tofa_ep["uploads"] == [] and tofa_ep["selected"] == tofa_ep["provider"]
    assert fake_jellyfin.pictures[gid(100 + number)] != render
    assert {k: s["state"] for k, s in _servers(client, card_id).items()} == {"tofa": "", "jellyfin": ""}


def test_change_on_another_server(client, fake_plex, fake_tofa, fake_jellyfin):
    """Replaced on Jellyfin only: back to review; sending again skips Plex (already showing it). Replaced on
    Jellyfin again: taken over there only, and only sent there by hand."""
    eps = _plex_laid_out(client, fake_plex)
    _add_extras(client, fake_tofa, fake_jellyfin)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    _send(client, card_id)
    plex_uploads = len(fake_plex.uploads)

    fake_jellyfin.change_picture(gid(100 + number), jpeg(77))
    client.post("/api/sync")
    assert _status(client, card_id) == "stale"
    states = _servers(client, card_id)
    assert states["jellyfin"]["state"] == "stale" and states["tofa"]["state"] == "sent"

    tofa_uploads = list(fake_tofa.episode(uid(100 + number))["uploads"])
    _send(client, card_id)
    assert _status(client, card_id) == "applied"
    assert len(fake_plex.uploads) == plex_uploads, "Plex already showed this version"
    assert fake_tofa.episode(uid(100 + number))["uploads"] == tofa_uploads, "Tofa already showed it too"
    assert _servers(client, card_id)["jellyfin"]["state"] == "sent"

    fake_jellyfin.change_picture(gid(100 + number), jpeg(78))
    client.post("/api/sync")
    assert _status(client, card_id) == "applied", "taken over on Jellyfin only: the card stays out of Review"
    assert _servers(client, card_id)["jellyfin"]["state"] == "taken_over"
    # Not sent there in bulk...
    from app.db import session_scope
    from app.models import Card
    from app.worker import enqueue_apply

    with session_scope() as db:
        assert enqueue_apply(db, [db.get(Card, card_id)])["queued"] == 0
    # ...but one by one it is.
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()
    assert _servers(client, card_id)["jellyfin"]["state"] == "sent"
    assert fake_jellyfin.pictures[gid(100 + number)] == client.get(f"/api/cards/{card_id}/render").content


def test_keep_theirs(client, fake_plex, fake_tofa, fake_jellyfin):
    """"Keep theirs" on Jellyfin: the card leaves Review, Jellyfin's picture stays through syncs, sends and
    Restore; "Send ours again" puts the card back there."""
    eps = _plex_laid_out(client, fake_plex)
    servers_listed = _add_extras(client, fake_tofa, fake_jellyfin)
    jf_id = next(s["id"] for s in servers_listed["extras"] if s["kind"] == "jellyfin")
    tofa_id = next(s["id"] for s in servers_listed["extras"] if s["kind"] == "tofa")
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    episode_id = client.get(f"/api/cards/{card_id}").json()["episode"]["id"]
    _send(client, card_id)

    # Nothing replaced there yet: nothing to keep.
    assert client.post(f"/api/servers/{jf_id}/keep", json={"episode_id": episode_id}).status_code == 409

    theirs = jpeg(77)
    fake_jellyfin.change_picture(gid(100 + number), theirs)
    client.post("/api/sync")
    assert _status(client, card_id) == "stale"

    r = client.post(f"/api/servers/{jf_id}/keep", json={"episode_id": episode_id})
    assert r.status_code == 200, r.text
    assert r.json() == {"kept": True, "items": 1, "card_status": "applied"}
    assert _status(client, card_id) == "applied", "Jellyfin was the only reason it was in Review"
    assert _servers(client, card_id)["jellyfin"]["state"] == "kept"
    row = next(s for s in client.get("/api/servers").json()["extras"] if s["kind"] == "jellyfin")
    assert row["counts"]["kept"] == 1 and row["counts"]["to_send"] == 0
    assert client.post(f"/api/servers/{tofa_id}/keep", json={"episode_id": episode_id}).status_code == 409

    # A sync doesn't flag it again, and a send by hand leaves it alone.
    client.post("/api/sync")
    assert _servers(client, card_id)["jellyfin"]["state"] == "kept"
    client.post(f"/api/cards/{card_id}/apply")
    _drain()
    assert fake_jellyfin.pictures[gid(100 + number)] == theirs
    events = client.get("/api/events?kind=plex").json()["events"]
    assert any(e["action"] == "server_kept_theirs" for e in events)

    # Restore leaves Jellyfin's own picture too.
    assert client.post(f"/api/cards/{card_id}/restore").status_code == 200
    _drain()
    assert fake_jellyfin.pictures[gid(100 + number)] == theirs
    assert _servers(client, card_id)["jellyfin"]["state"] == "kept"

    # "Send ours again": no longer kept, and the next send puts the card back.
    _send(client, card_id)
    r = client.post(f"/api/servers/{jf_id}/keep", json={"episode_id": episode_id, "keep": False})
    assert r.status_code == 200 and r.json()["kept"] is False
    assert _servers(client, card_id)["jellyfin"]["state"] == "stale"
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()
    assert _servers(client, card_id)["jellyfin"]["state"] == "sent"
    assert fake_jellyfin.pictures[gid(100 + number)] == client.get(f"/api/cards/{card_id}/render").content
    assert client.post(f"/api/servers/{jf_id}/keep", json={"episode_id": episode_id, "keep": False}).status_code == 409


def test_keep_theirs_leaves_review_when_plex_changed_too(client, fake_plex, fake_tofa, fake_jellyfin):
    """Replaced on Plex as well: keeping Jellyfin's picture leaves the card in Review for Plex."""
    eps = _plex_laid_out(client, fake_plex)
    servers_listed = _add_extras(client, fake_tofa, fake_jellyfin)
    jf_id = next(s["id"] for s in servers_listed["extras"] if s["kind"] == "jellyfin")
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    episode_id = client.get(f"/api/cards/{card_id}").json()["episode"]["id"]
    _send(client, card_id)

    fake_jellyfin.change_picture(gid(100 + number), jpeg(77))
    fake_plex.change_thumb(f"10{number}", jpeg(55))  # Fake Plex: episode n is rating key 10n
    client.post("/api/sync")
    assert _status(client, card_id) == "stale"
    r = client.post(f"/api/servers/{jf_id}/keep", json={"episode_id": episode_id})
    assert r.status_code == 200 and r.json()["card_status"] == "stale"


def test_added_later_and_removed(client, fake_plex, fake_tofa):
    """A server added after cards were sent gets them with "Send": cards already on Plex aren't sent there again.
    Removing it leaves its cards there and stops sending."""
    eps = _plex_laid_out(client, fake_plex)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    _send(client, card_id)
    plex_uploads = len(fake_plex.uploads)

    tofa = client.post("/api/servers/tofa/api-key", json={"base_url": fake_tofa.url, "api_key": TOFA_TOKEN, "extra": True})
    server_id = tofa.json()["server"]["id"]
    client.post("/api/sync")
    row = client.get("/api/servers").json()["extras"][0]
    assert row["counts"]["to_send"] == 1
    assert client.post(f"/api/servers/{server_id}/send").json()["queued"] == 1
    _drain()
    assert fake_tofa.picture(uid(100 + number)) == client.get(f"/api/cards/{card_id}/render").content
    assert len(fake_plex.uploads) == plex_uploads
    assert client.get("/api/servers").json()["extras"][0]["counts"]["to_send"] == 0

    assert client.delete(f"/api/servers/{server_id}").json() == {"removed": True}
    assert client.get("/api/servers").json()["extras"] == []
    assert _servers(client, card_id) == {}
    assert fake_tofa.picture(uid(100 + number)) == client.get(f"/api/cards/{card_id}/render").content  # left there
    assert client.delete(f"/api/servers/{server_id}").status_code == 404


def test_refusals(client, fake_plex, fake_tofa):
    from fakeplex import TOKEN as PLEX_TOKEN

    # No main server yet
    first = client.post("/api/servers/tofa/api-key", json={"base_url": fake_tofa.url, "api_key": TOFA_TOKEN, "extra": True})
    assert first.status_code == 409 and "main media server first" in first.json()["detail"]
    _plex_laid_out(client, fake_plex)
    # The main server can't be added again as another one
    again = client.post("/api/plex/manual", json={"base_url": fake_plex.url, "token": PLEX_TOKEN, "extra": True})
    assert again.status_code == 409 and "main server" in again.json()["detail"]
    # Another server can't then be connected as the main one (that would replace Plex with it)
    client.post("/api/servers/tofa/api-key", json={"base_url": fake_tofa.url, "api_key": TOFA_TOKEN, "extra": True})
    swap = client.post("/api/servers/tofa/api-key", json={"base_url": fake_tofa.url, "api_key": TOFA_TOKEN, "replace": True})
    assert swap.status_code == 409 and "Remove it" in swap.json()["detail"]
    # The main server can't be removed here
    main_id = client.get("/api/servers").json()["main"]["id"]
    assert client.delete(f"/api/servers/{main_id}").status_code == 404


def test_no_picture_there_before(client, fake_plex, fake_tofa, fake_jellyfin):
    """The episode had no picture on Jellyfin: nothing to back up. Another app's picture that arrives later isn't
    taken for the original when the card is sent again, so Restore takes the card off and leaves no picture."""
    eps = _plex_laid_out(client, fake_plex)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    bare = fake_jellyfin.item(gid(100 + number))
    bare["ImageTags"] = {}
    fake_jellyfin.agent_tags[bare["Id"]] = None
    _add_extras(client, fake_tofa, fake_jellyfin)
    _send(client, card_id)
    fake_jellyfin.change_picture(bare["Id"], jpeg(77))
    client.post("/api/sync")
    assert _servers(client, card_id)["jellyfin"]["state"] == "stale"
    _send(client, card_id)
    assert _servers(client, card_id)["jellyfin"]["state"] == "sent"

    assert client.post(f"/api/cards/{card_id}/restore").status_code == 200
    _drain()
    assert bare["ImageTags"] == {} and bare["Id"] not in fake_jellyfin.pictures


def test_second_plex_lists_a_picture_it_doesnt_have(client, fake_plex):
    """The same 404 on another server: the card goes there too, and Restore leaves no picture, as before."""
    from fakeplex import TOKEN as PLEX_TOKEN
    from fakeplex import FakePlex

    eps = _plex_laid_out(client, fake_plex)
    card_id, rk = eps[0]["card_id"], f"10{eps[0]['number']}"
    with FakePlex(machine_id="second") as other:
        other.missing.add(other.episode(rk)["thumb"])
        assert client.post("/api/plex/manual", json={"base_url": other.url, "token": PLEX_TOKEN, "extra": True}).status_code == 200
        client.post("/api/sync")
        _send(client, card_id)
        assert _servers(client, card_id)["plex"]["state"] == "sent"
        assert other.episode(rk)["thumb"] in other.uploads
        client.post(f"/api/cards/{card_id}/restore")
        _drain()
        assert "thumb" not in other.episode(rk) and fake_plex.episode(rk)["thumb"] in fake_plex.uploads


def test_added_again_starts_afresh(client, fake_plex, fake_tofa):
    """Changes seen on a server before it was removed don't count once it's added again (its id can repeat)."""
    eps = _plex_laid_out(client, fake_plex)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    body = {"base_url": fake_tofa.url, "api_key": TOFA_TOKEN, "extra": True}
    server_id = client.post("/api/servers/tofa/api-key", json=body).json()["server"]["id"]
    client.post("/api/sync")
    _send(client, card_id)
    fake_tofa.change_picture(uid(100 + number), jpeg(77))
    client.post("/api/sync")
    assert _servers(client, card_id)["tofa"]["state"] == "stale"

    client.delete(f"/api/servers/{server_id}")
    client.post("/api/servers/tofa/api-key", json=body)
    client.post("/api/sync")
    _send(client, card_id)
    assert _servers(client, card_id)["tofa"]["state"] == "sent"
    fake_tofa.change_picture(uid(100 + number), jpeg(78))
    client.post("/api/sync")
    assert _servers(client, card_id)["tofa"]["state"] == "stale"


def test_added_again_with_the_card_still_there(client, fake_plex, fake_jellyfin):
    """Removed while a card was on it, then added again: the card there isn't backed up as the original,
    so Restore takes it off instead of putting it back."""
    eps = _plex_laid_out(client, fake_plex)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    body = {"base_url": fake_jellyfin.url, "username": "admin", "password": "secret", "extra": True}
    server_id = client.post("/api/servers/jellyfin/password", json=body).json()["server"]["id"]
    client.post("/api/sync")
    _send(client, card_id)
    render = client.get(f"/api/cards/{card_id}/render").content
    client.delete(f"/api/servers/{server_id}")

    server_id = client.post("/api/servers/jellyfin/password", json=body).json()["server"]["id"]
    client.post("/api/sync")
    assert client.post(f"/api/servers/{server_id}/send").json()["queued"] == 1
    _drain()
    assert _servers(client, card_id)["jellyfin"]["state"] == "sent"
    assert client.post(f"/api/cards/{card_id}/restore").status_code == 200
    _drain()
    assert fake_jellyfin.pictures.get(gid(100 + number)) != render


def test_series_split_up_by_the_server(client, fake_plex, fake_tofa, fake_jellyfin):
    """Jellyfin can list one series as several shows with the same ids (one per season folder, say). They count
    as one show: the episodes of every part are found, and the card reaches Jellyfin."""
    from fakejellyfin import SHOW_A, SHOWS

    eps = _plex_laid_out(client, fake_plex)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    part = {**next(s for s in SHOWS if s["Id"] == SHOW_A), "Id": gid(150)}
    fake_jellyfin.shows.append(part)
    fake_jellyfin.item(gid(100 + number))["SeriesId"] = part["Id"]  # this episode sits in the second part

    listed = _add_extras(client, fake_tofa, fake_jellyfin)
    jf = next(s for s in listed["extras"] if s["kind"] == "jellyfin")
    # shows with cards found (only Harbor Lights has cards); every episode of both shows linked
    assert jf["sync"]["shows"] == jf["sync"]["of_shows"] == 1 and jf["sync"]["missing"] == 0 and jf["counts"]["episodes"] == 9
    _send(client, card_id)
    assert fake_jellyfin.pictures[gid(100 + number)] == client.get(f"/api/cards/{card_id}/render").content


def test_refused_there_says_why(client, fake_plex, fake_tofa):
    """Emby that can't replace a picture file next to the video refuses the card: the card is still sent to
    Plex, and the reason is on the card and in the server's row in Settings."""
    eps = _plex_laid_out(client, fake_plex)
    from fakejellyfin import FakeJellyfin

    with FakeJellyfin(emby=True) as emby:
        emby.read_only_media = True
        added = client.post(
            "/api/servers/emby/password", json={"base_url": emby.url, "username": "admin", "password": "secret", "extra": True}
        )
        assert added.status_code == 200, added.text
        client.post("/api/sync")
        card_id = eps[0]["card_id"]
        _send(client, card_id)
        assert _status(client, card_id) == "applied"
        there = _servers(client, card_id)["emby"]
        assert there["state"] == "failed" and there["error"]
        row = client.get("/api/servers").json()["extras"][0]
        assert row["counts"]["failed"] == 1 and row["counts"]["failed_why"] == there["error"]


def _show_eps(client, show_id):
    data = client.get(f"/api/shows/{show_id}").json()
    return data, {e["card_id"]: e for s in data["seasons"] for e in s["episodes"] if e["card_id"]}


def test_show_page_pills(client, fake_plex, fake_tofa, fake_jellyfin):
    """The show page says where each card is: the main server, then each other server (none with Plex alone)."""
    eps = _plex_laid_out(client, fake_plex)
    show_id = client.get(f"/api/cards/{eps[0]['card_id']}").json()["episode"]["show_id"]
    data, _ = _show_eps(client, show_id)
    assert data["servers"] == [] and "others" not in data["seasons"][0]["episodes"][0]

    _add_extras(client, fake_tofa, fake_jellyfin)
    sent, waiting = eps[0]["card_id"], eps[1]["card_id"]
    _send(client, sent)
    data, by_card = _show_eps(client, show_id)
    assert [(s["kind"], s["show_found"]) for s in data["servers"]] == [("tofa", True), ("jellyfin", True)]
    assert by_card[sent]["main"] == {"state": "sent", "error": None}
    assert {o["kind"]: o["state"] for o in by_card[sent]["others"]} == {"tofa": "sent", "jellyfin": "sent"}
    assert by_card[waiting]["main"]["state"] == "unsent"
    assert all(o["found"] and o["state"] == "" for o in by_card[waiting]["others"])

    # Replaced on Jellyfin only: Plex's pill stays sent. On Plex too: its pill says so.
    fake_jellyfin.change_picture(gid(100 + eps[0]["number"]), jpeg(77))
    client.post("/api/sync")
    _, by_card = _show_eps(client, show_id)
    assert by_card[sent]["main"]["state"] == "sent"
    assert {o["kind"]: o["state"] for o in by_card[sent]["others"]} == {"tofa": "sent", "jellyfin": "stale"}
    _send(client, sent)
    fake_jellyfin.change_picture(gid(100 + eps[0]["number"]), jpeg(78))
    fake_plex.change_thumb(f"10{eps[0]['number']}", jpeg(55))  # Fake Plex: episode n is rating key 10n
    client.post("/api/sync")
    _, by_card = _show_eps(client, show_id)
    assert by_card[sent]["main"]["state"] == "stale"


def test_send_to_one_server(client, fake_plex, fake_tofa, fake_jellyfin):
    """A pill's "Send to Jellyfin" sends to Jellyfin only, never to Plex or another server; the show's box sends the
    show's cards that one server still needs."""
    eps = _plex_laid_out(client, fake_plex)
    card_id, number = eps[0]["card_id"], eps[0]["number"]
    other = eps[1]["card_id"]
    episode_id = client.get(f"/api/cards/{card_id}").json()["episode"]["id"]
    show_id = client.get(f"/api/cards/{card_id}").json()["episode"]["show_id"]
    _send(client, card_id)  # Plex only: no other server yet
    listed = _add_extras(client, fake_tofa, fake_jellyfin)
    jf_id = next(s["id"] for s in listed["extras"] if s["kind"] == "jellyfin")
    tofa_id = next(s["id"] for s in listed["extras"] if s["kind"] == "tofa")
    plex_uploads = len(fake_plex.uploads)

    # Not on Plex yet: nothing to send to one server.
    other_ep = client.get(f"/api/cards/{other}").json()["episode"]["id"]
    assert client.post(f"/api/servers/{jf_id}/send", json={"episode_id": other_ep}).status_code == 409

    r = client.post(f"/api/servers/{jf_id}/send", json={"episode_id": episode_id})
    assert r.status_code == 200 and r.json()["queued"] == 1, r.text
    _drain()
    render = client.get(f"/api/cards/{card_id}/render").content
    assert fake_jellyfin.pictures[gid(100 + number)] == render
    assert {k: s["state"] for k, s in _servers(client, card_id).items()} == {"tofa": "", "jellyfin": "sent"}
    assert len(fake_plex.uploads) == plex_uploads and _status(client, card_id) == "applied"
    # Already there: nothing more to send.
    assert client.post(f"/api/servers/{jf_id}/send", json={"episode_id": episode_id}).status_code == 409

    # The show's box: Tofa gets the show's cards that are on Plex (only this one), Jellyfin nothing new.
    r = client.post(f"/api/servers/{tofa_id}/send", json={"show_id": show_id})
    assert r.status_code == 200 and r.json()["queued"] == 1, r.text
    _drain()
    assert {k: s["state"] for k, s in _servers(client, card_id).items()} == {"tofa": "sent", "jellyfin": "sent"}
    assert _servers(client, other)["tofa"]["state"] == ""

    # Replaced on Plex and Jellyfin: sending to Jellyfin leaves the card in review for Plex.
    fake_jellyfin.change_picture(gid(100 + number), jpeg(77))
    fake_plex.change_thumb(f"10{number}", jpeg(55))
    client.post("/api/sync")
    assert _status(client, card_id) == "stale"
    plex_uploads = len(fake_plex.uploads)
    assert client.post(f"/api/servers/{jf_id}/send", json={"episode_id": episode_id}).status_code == 200
    _drain()
    assert _servers(client, card_id)["jellyfin"]["state"] == "sent"
    assert _status(client, card_id) == "stale" and len(fake_plex.uploads) == plex_uploads
