"""What's missing on the other servers, and the copies there (step 6 of docs/MediaServers-Plan.md): every copy of a
show on another server gets the card (Tofa's TV and 4K libraries), the TV library's card wins over the 4K one's,
shows not found are listed with why and can be matched by hand, and episodes that reach a server later get their
card at the next sync."""

import pytest
from adding import add_server
from faketofa import TOKEN as TOFA_TOKEN
from faketofa import FakeTofa, uid
from test_several_servers import _plex_laid_out, _send, _servers
from test_tofa import _drain


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app import sync

    real_start = sync.start_sync
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    with TestClient(main.app) as c:
        yield c


def _add_tofa(client, fake):
    added = add_server(client, "/api/servers/tofa/api-key", {"base_url": fake.url, "api_key": TOFA_TOKEN})
    assert added.status_code == 200, added.text
    client.post("/api/sync")
    return added.json()["server"]["id"]


def _row(client):
    return client.get("/api/servers").json()["extras"][0]


def test_every_copy_gets_the_card(client, fake_plex):
    """Tofa keeps Harbor Lights in its TV and 4K libraries as two shows: one Send reaches both, Restore puts
    both back, and the episode counts once in Settings."""
    eps = _plex_laid_out(client, fake_plex)
    with FakeTofa(four_k=True) as tofa:
        _add_tofa(client, tofa)
        card_id, n = eps[0]["card_id"], eps[0]["number"]
        _send(client, card_id)
        render = client.get(f"/api/cards/{card_id}/render").content
        assert tofa.picture(uid(100 + n)) == render
        assert tofa.picture(uid(300 + n)) == render
        there = _servers(client, card_id)["tofa"]
        assert there["state"] == "sent" and there["copies"] == 2
        assert _row(client)["counts"]["sent"] == 1

        assert client.post(f"/api/cards/{card_id}/restore").status_code == 200
        _drain()
        for item in (uid(100 + n), uid(300 + n)):
            ep = tofa.episode(item)
            assert ep["uploads"] == [] and ep["selected"] == ep["provider"]


def test_missing_list_and_match_by_hand(client, fake_plex):
    """A show Tofa has under another title and without ids is listed with why; matched by hand, its cards can be
    sent there. An episode Tofa doesn't have is listed by its number."""
    eps = _plex_laid_out(client, fake_plex)
    with FakeTofa() as tofa:
        show = tofa.show(uid(100))
        show.update(title="Harbour Lights (UK)", tmdb_id=None, imdb_id=None, tvdb_id=None)
        server_id = _add_tofa(client, tofa)
        row = _row(client)
        assert row["sync"]["missing"] == 1 and row["sync"]["of_shows"] == 1 and row["sync"]["shows"] == 0
        missing = client.get(f"/api/servers/{server_id}/missing").json()["shows"]
        assert [(m["title"], m["reason"], m["cards"]) for m in missing] == [("Harbor Lights", "no_match", len(eps))]
        card_id = eps[0]["card_id"]
        assert _servers(client, card_id)["tofa"]["found"] is False

        found = client.get(f"/api/servers/{server_id}/shows", params={"q": "harbour"}).json()["shows"]
        assert [s["id"] for s in found] == [uid(100)]
        matched = client.put(f"/api/servers/{server_id}/match", json={"show_id": missing[0]["show_id"], "remote_id": uid(100)})
        assert matched.status_code == 200 and matched.json()["matched"] is True
        assert client.get(f"/api/servers/{server_id}/missing").json()["shows"] == []
        _send(client, card_id)
        assert tofa.picture(uid(100 + eps[0]["number"])) == client.get(f"/api/cards/{card_id}/render").content

        # An episode with a card that Tofa doesn't have
        last = max(eps, key=lambda e: e["number"])
        tofa.episodes = [e for e in tofa.episodes if e["id"] != uid(100 + last["number"])]
        client.post("/api/sync")
        missing = client.get(f"/api/servers/{server_id}/missing").json()["shows"]
        assert [(m["reason"], m["episodes"]) for m in missing] == [("episodes", [f"S01E{last['number']:02d}"])]

        # Forgetting the match: missing again
        client.put(f"/api/servers/{server_id}/match", json={"show_id": missing[0]["show_id"], "remote_id": None})
        assert [m["reason"] for m in client.get(f"/api/servers/{server_id}/missing").json()["shows"]] == ["no_match"]


def test_late_arrival_gets_its_card(client, fake_plex):
    """A card sent while Tofa didn't have the episode yet goes there at the sync after Tofa gets it, without
    the main server getting it again. The first sync of a server added later sends nothing by itself."""
    eps = _plex_laid_out(client, fake_plex)
    first, later = eps[0], eps[1]
    _send(client, first["card_id"])  # before Tofa is added
    with FakeTofa() as tofa:
        held = tofa.episode(uid(100 + later["number"]))
        tofa.episodes.remove(held)
        _add_tofa(client, tofa)
        assert tofa.episode(uid(100 + first["number"]))["uploads"] == [], "the first sync of a new server sends nothing"
        assert _row(client)["counts"]["to_send"] == 1

        _send(client, later["card_id"])  # Tofa hasn't got this episode yet
        assert _servers(client, later["card_id"])["tofa"]["found"] is False
        plex_uploads = len(fake_plex.uploads)

        tofa.episodes.append(held)
        client.post("/api/sync")
        assert _row(client)["sync"]["late"] == 1
        _drain()
        assert tofa.picture(held["id"]) == client.get(f"/api/cards/{later['card_id']}/render").content
        assert _servers(client, later["card_id"])["tofa"]["state"] == "sent"
        assert len(fake_plex.uploads) == plex_uploads, "Plex already showed it"
        assert tofa.episode(uid(100 + first["number"]))["uploads"] == [], "cards already waiting stay for Send in Settings"


def test_tv_library_card_wins_over_4k(client, fake_plex):
    """FrameTxt has the series twice (Plex's TV and TV 4K libraries): Tofa's episode gets the TV library's card,
    and the 4K copy's card says so. With no card on the TV copy, the 4K copy's card goes there instead."""
    from app.db import session_scope
    from app.models import Card, Episode, Library, MediaServer, Show
    from app.servers import client_for, contents, links

    eps = _plex_laid_out(client, fake_plex)
    with FakeTofa() as tofa:
        server_id = _add_tofa(client, tofa)
        with session_scope() as db:
            tv_show = db.get(Episode, eps[0]["id"]).show
            tv_lib = db.get(Library, tv_show.library_id)
            lib_4k = Library(server_id=tv_lib.server_id, remote_key="4k", title="TV Shows 4K", enabled=True)
            db.add(lib_4k)
            db.flush()
            copy = Show(library_id=lib_4k.id, remote_id="4k-show", title=tv_show.title, year=tv_show.year, tmdb_id=tv_show.tmdb_id,
                        tvdb_id=tv_show.tvdb_id, imdb_id=tv_show.imdb_id)
            db.add(copy)
            db.flush()
            copies = {}
            for ep in list(tv_show.episodes):
                e4 = Episode(show_id=copy.id, remote_id=f"4k-{ep.remote_id}", season=ep.season, number=ep.number, title=ep.title)
                db.add(e4)
                db.flush()
                db.add(Card(episode_id=e4.id, status="approved"))
                copies[ep.id] = e4.id

        def relink():
            catalog = contents.read_catalog(_client())
            with session_scope() as db:
                return links.update_links(db, db.get(MediaServer, server_id), catalog)

        def _client():
            with session_scope() as db:
                return client_for(db, db.get(MediaServer, server_id))

        relink()
        tv_ep, ep_4k = eps[0]["id"], copies[eps[0]["id"]]
        with session_scope() as db:
            assert {s["server_id"]: s["found"] for s in links.card_states(db, tv_ep)} == {server_id: True}
            state_4k = links.card_states(db, ep_4k)[0]
            assert state_4k["found"] is False and state_4k["covered_by"] == tv_lib.title
            # No card on the TV copy: the 4K copy's card goes there
            db.delete(db.get(Card, eps[0]["card_id"]))
        note = relink()
        assert ep_4k in note["fresh"]
        with session_scope() as db:
            assert links.card_states(db, ep_4k)[0]["found"] is True
            assert links.card_states(db, tv_ep)[0]["found"] is False
