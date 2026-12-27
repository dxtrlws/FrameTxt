"""Which of the main server's libraries each library on another server gets its cards from."""

import pytest
from fakeplex import TOKEN as PLEX_TOKEN
from fakeplex import FakePlex, jpeg
from faketofa import FakeTofa, uid
from test_server_libraries import _add_tofa
from test_several_servers import client  # noqa: F401
from test_tofa import _drain

TV, FOUR_K = "TV Shows", "TV Shows 4K"


@pytest.fixture
def plex(client):  # noqa: F811
    """The main server, with Harbor Lights in TV and in 4K, both included."""
    with FakePlex(four_k=True) as fake:
        assert client.post("/api/plex/manual", json={"base_url": fake.url, "token": PLEX_TOKEN}).status_code == 200
        libs = client.get("/api/libraries").json()["libraries"]
        client.put("/api/libraries", json={"libraries": [{"id": x["id"], "enabled": True} for x in libs]})
        client.post("/api/sync")
        yield fake


@pytest.fixture
def tofa(client, plex):  # noqa: F811
    with FakeTofa(four_k=True) as fake:
        _add_tofa(client, fake)
        client.post("/api/sync")
        yield fake


def _main_libs(client):  # noqa: F811
    return {x["title"]: x["id"] for x in client.get("/api/libraries").json()["libraries"]}


def _extra(client):  # noqa: F811
    return client.get("/api/servers").json()["extras"][0]


def _map(client, tv=None, four_k=None, **body):  # noqa: F811
    """Saves a choice for Tofa's two libraries: {"source_id": …} and/or {"enabled": …}."""
    row = _extra(client)
    ids = {lib["title"]: lib["id"] for lib in row["libraries"]}
    choices = [{"id": ids[title], **choice} for title, choice in (("TV Shows", tv), ("4K TV Shows", four_k)) if choice is not None]
    return client.put(f"/api/servers/{row['id']}", json={"libraries": choices, **body})


def _card(client, library, number=1):  # noqa: F811
    """The card of Harbor Lights S01E0<number> in that library, laid out."""
    for s in client.get("/api/shows").json()["shows"]:
        if (s["title"], s["library_title"]) != ("Harbor Lights", library):
            continue
        ep = next(e for e in client.get(f"/api/shows/{s['id']}").json()["seasons"][0]["episodes"] if e["number"] == number)
        if ep["card_id"] is None:
            client.post(f"/api/episodes/{ep['id']}/layout", json={})
            _drain()
            return _card(client, library, number)
        return ep["card_id"]
    raise AssertionError(library)


def _send(client, card_id):  # noqa: F811
    client.post(f"/api/cards/{card_id}/approve")
    assert client.post(f"/api/cards/{card_id}/apply").status_code == 200
    _drain()


def _render(client, card_id):  # noqa: F811
    return client.get(f"/api/cards/{card_id}/render").content


def _shows(tofa, library, number=1):
    return tofa.picture(uid((100 if library == TV else 300) + number))


def _own(tofa, library, number=1):
    ep = tofa.episode(uid((100 if library == TV else 300) + number))
    return ep["uploads"] == [] and ep["selected"] == ep["provider"]


# -- which card a library gets ----------------------------------------------------------------------------


def test_each_copy_gets_its_own_librarys_card(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    r = _map(client, tv={"source_id": libs[TV]}, four_k={"source_id": libs[FOUR_K]})
    assert r.status_code == 200, r.text
    assert {x["title"]: x["source_id"] for x in r.json()["server"]["libraries"]} == {"TV Shows": libs[TV], "4K TV Shows": libs[FOUR_K]}
    client.post("/api/sync")
    tv, four_k = _card(client, TV), _card(client, FOUR_K)
    _send(client, tv)
    assert _shows(tofa, TV) == _render(client, tv) and _own(tofa, FOUR_K)
    _send(client, four_k)
    assert _shows(tofa, FOUR_K) == _render(client, four_k) and _shows(tofa, TV) == _render(client, tv)


def test_the_names_dont_matter(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    _map(client, tv={"source_id": libs[FOUR_K]}, four_k={"source_id": libs[TV]})
    client.post("/api/sync")
    four_k = _card(client, FOUR_K)
    _send(client, four_k)
    assert _shows(tofa, TV) == _render(client, four_k) and _own(tofa, FOUR_K)


@pytest.mark.parametrize("names", [("TV Shows", "TV Shows 4K"), ("Shows in 4K", "Everything else")])
def test_any_library_goes_by_the_shows(client, plex, tofa, names):  # noqa: F811
    """Both copies there get the card of the library with the most of the same shows, or the first one. Names say nothing."""
    TV, FOUR_K = names
    plex.library_names = {"1": TV, "3": FOUR_K}
    client.get("/api/libraries?refresh=true")
    assert [(x["enabled"], x["source_id"]) for x in _extra(client)["libraries"]] == [(True, None)] * 2
    tv, four_k = _card(client, TV), _card(client, FOUR_K)
    client.post("/api/sync")
    _send(client, four_k)
    assert tofa.episode(uid(101))["uploads"] == tofa.episode(uid(301))["uploads"] == []
    _send(client, tv)
    assert tofa.picture(uid(101)) == tofa.picture(uid(301)) == _render(client, tv)


def test_shows_coming_and_going_replace_nothing(client, plex, tofa):  # noqa: F811
    """Which library shares the most shows can change with any sync. The card that's there stays."""
    tv, four_k = _card(client, TV), _card(client, FOUR_K)
    client.post("/api/sync")
    _send(client, four_k)
    _send(client, tv)
    render = _render(client, tv)
    assert tofa.picture(uid(101)) == render
    uploads = len(tofa.files)
    plex.section["200"] = "3"  # The Quiet Year goes to the 4K library, so that one has more of Tofa's shows
    for _ in range(2):
        client.post("/api/sync")
        _drain()
    got = next(x for x in _extra(client)["libraries"] if x["title"] == "TV Shows")["matches"]
    libs = _main_libs(client)
    assert got[str(libs[FOUR_K])] > got[str(libs[TV])]
    assert tofa.picture(uid(101)) == render and len(tofa.files) == uploads


def test_a_sync_that_only_reads(client, plex, tofa):  # noqa: F811
    """Right after an update, or a mapping that was checked: an item that goes with another card now waits for Send."""
    from app.db import session_scope
    from app.models import EpisodeLink, MediaServer

    tv, four_k = _card(client, TV), _card(client, FOUR_K)
    client.post("/api/sync")
    _send(client, tv), _send(client, four_k)
    uploads = len(tofa.files)
    ep = client.get(f"/api/cards/{four_k}").json()["episode"]["id"]
    with session_scope() as db:
        for link in db.query(EpisodeLink):  # what they went with before, with nothing sent yet
            link.state, link.sent_version_id, link.sent_thumb = "", None, None
            link.episode_id = ep if link.remote_id.endswith(uid(101)) else link.episode_id
        db.query(MediaServer).filter_by(role="extra").one().mapping_check = "done"
    for _ in range(2):
        client.post("/api/sync")
        _drain()
    assert len(tofa.files) == uploads and _extra(client)["counts"]["to_send"] > 0


def test_two_libraries_can_use_the_same_one(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    _map(client, tv={"source_id": libs[TV]}, four_k={"source_id": libs[TV]})
    client.post("/api/sync")
    tv = _card(client, TV)
    _send(client, tv)
    assert _shows(tofa, TV) == _shows(tofa, FOUR_K) == _render(client, tv)


def test_a_show_thats_only_in_a_library_nobody_uses_isnt_missing(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    _card(client, TV), _card(client, FOUR_K)
    _map(client, tv={"source_id": libs[TV]}, four_k={"source_id": libs[TV]})
    client.post("/api/sync")
    row = _extra(client)
    assert client.get(f"/api/servers/{row['id']}/missing").json()["shows"] == []
    assert (row["sync"]["shows"], row["sync"]["of_shows"]) == (1, 1)


def test_only_the_main_servers_libraries_can_be_chosen(client, plex, tofa):  # noqa: F811
    own = _extra(client)["libraries"][0]["id"]
    assert _map(client, tv={"source_id": own}).status_code == 404
    assert _map(client, tv={"source_id": 9999}).status_code == 404
    assert [x["source_id"] for x in _extra(client)["libraries"]] == [None, None]


# -- turned off -------------------------------------------------------------------------------------------


def test_a_library_thats_off_keeps_its_cards(client, plex, tofa):  # noqa: F811
    tv, second = _card(client, TV), _card(client, TV, 2)
    client.post("/api/sync")
    _send(client, tv)
    assert _map(client, four_k={"enabled": False}).status_code == 200
    assert _shows(tofa, FOUR_K) == _render(client, tv)
    _send(client, second)
    assert _own(tofa, FOUR_K, 2) and _shows(tofa, TV, 2) == _render(client, second), "not sent there any more"

    client.post("/api/sync")
    assert _extra(client)["counts"]["to_send"] == 0
    assert client.post(f"/api/cards/{tv}/restore").status_code == 200
    _drain()
    assert _own(tofa, TV) and _own(tofa, FOUR_K)


def test_a_library_thats_off_isnt_checked(client, plex, tofa):  # noqa: F811
    tv = _card(client, TV)
    client.post("/api/sync")
    _send(client, tv)
    tofa.change_picture(uid(301), jpeg(77))
    client.post("/api/sync")
    assert client.get(f"/api/cards/{tv}").json()["card"]["status"] == "stale"
    _map(client, four_k={"enabled": False})
    assert client.get(f"/api/cards/{tv}").json()["card"]["status"] == "applied", "that was the only reason to look at it"
    client.post("/api/sync")
    assert client.get(f"/api/cards/{tv}").json()["card"]["status"] == "applied"
    assert _extra(client)["counts"]["stale"] == 0


def test_a_library_turned_on_again_gets_what_it_missed(client, plex, tofa):  # noqa: F811
    _map(client, four_k={"enabled": False})
    client.post("/api/sync")
    tv = _card(client, TV)
    _send(client, tv)
    assert _own(tofa, FOUR_K)
    _map(client, four_k={"enabled": True})
    client.post("/api/sync")
    _drain()
    assert _shows(tofa, FOUR_K) == _render(client, tv)


# -- changing a mapping -----------------------------------------------------------------------------------


def test_save_asks_before_replacing_cards(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    tv, four_k = _card(client, TV), _card(client, FOUR_K)
    client.post("/api/sync")
    _send(client, four_k)
    _send(client, tv)
    want = {"source_id": libs[FOUR_K]}

    asked = _map(client, four_k=want, name="Attic")
    assert asked.status_code == 409 and asked.json()["detail"]["replaces"] == 1
    assert _map(client, four_k=want, replace=2).status_code == 409, "it changed since: asks again"
    assert _extra(client)["name"] != "Attic" and _shows(tofa, FOUR_K) == _render(client, tv)

    assert _map(client, four_k=want, replace=1).status_code == 200
    _drain()
    assert _shows(tofa, FOUR_K) == _render(client, four_k) and _shows(tofa, TV) == _render(client, tv)

    # Restore brings back the server's own picture, not the card that was there in between
    client.post(f"/api/cards/{four_k}/restore")
    _drain()
    assert _own(tofa, FOUR_K) and _shows(tofa, TV) == _render(client, tv)


def test_a_card_without_a_replacement_stays(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    tv = _card(client, TV)
    client.post("/api/sync")
    _send(client, tv)
    first = _shows(tofa, FOUR_K)
    assert _map(client, four_k={"source_id": libs[FOUR_K]}).status_code == 200, "nothing to replace it with, so nothing to ask"
    client.post("/api/sync")
    _drain()
    assert _shows(tofa, FOUR_K) == first == _render(client, tv)

    four_k = _card(client, FOUR_K)  # laid out, not sent yet
    client.post("/api/sync")
    _drain()
    assert _shows(tofa, FOUR_K) == first
    _send(client, four_k)
    client.post("/api/sync")
    _drain()
    assert _shows(tofa, FOUR_K) == _render(client, four_k)
    client.post(f"/api/cards/{four_k}/restore")
    _drain()
    assert _own(tofa, FOUR_K)


def test_restoring_a_card_that_stayed(client, plex, tofa):  # noqa: F811
    libs = _main_libs(client)
    tv = _card(client, TV)
    client.post("/api/sync")
    _send(client, tv)
    _map(client, four_k={"source_id": libs[FOUR_K]})
    client.post("/api/sync")
    client.post(f"/api/cards/{tv}/restore")
    _drain()
    assert _own(tofa, TV) and _own(tofa, FOUR_K)


def test_a_main_library_that_goes_away(client, plex, tofa):  # noqa: F811
    """What it was mapped to isn't swapped for Any library: it gets nothing until it's chosen again."""
    libs = _main_libs(client)
    _map(client, four_k={"source_id": libs[FOUR_K]})
    plex.drop_4k()
    client.get("/api/libraries?refresh=true")
    client.post("/api/sync")
    lib = next(x for x in _extra(client)["libraries"] if x["title"] == "4K TV Shows")
    assert lib["source_id"] is None and lib["source_lost"]
    tv = _card(client, TV)
    _send(client, tv)
    assert _own(tofa, FOUR_K)

    _map(client, four_k={"source_id": None})
    client.post("/api/sync")
    client.post(f"/api/servers/{_extra(client)['id']}/send")
    _drain()
    assert _shows(tofa, FOUR_K) == _render(client, tv)
    assert not any(x["source_lost"] for x in _extra(client)["libraries"])


def test_a_kept_picture_stays_when_the_mapping_opens_up(client, plex, tofa):  # noqa: F811
    """Tofa's 4K library got the 4K cards, one of which was replaced there and kept. Any library gives it the TV card."""
    from fakeplex import jpeg as picture

    libs = _main_libs(client)
    _map(client, tv={"source_id": libs[TV]}, four_k={"source_id": libs[FOUR_K]})
    client.post("/api/sync")
    for library in (TV, FOUR_K):
        _send(client, _card(client, library))
    tofa.change_picture(uid(301), picture(77))
    client.post("/api/sync")
    episode = client.get(f"/api/cards/{_card(client, FOUR_K)}").json()["episode"]["id"]
    server = _extra(client)["id"]
    assert client.post(f"/api/servers/{server}/keep", json={"episode_id": episode}).status_code == 200
    theirs = _shows(tofa, FOUR_K)
    assert _map(client, four_k={"source_id": None}).status_code == 200
    for _ in range(2):
        client.post("/api/sync")
        _drain()
    assert _shows(tofa, FOUR_K) == theirs


@pytest.mark.parametrize("libraries, ids, mapped, found", [
    (("1", "2"), {}, {"1", "2"}, True),
    (("1", "2"), {}, {"1"}, False),  # nobody said the second goes with it
    (("1", "2"), {"tmdb_id": 9}, {"1", "2"}, False),
    (("1", "1"), {}, {"1"}, False),
])
def test_copies_known_only_by_title(libraries, ids, mapped, found):
    """One in each library that's mapped to the show's is the same show. Whatever the libraries are called."""
    from collections import defaultdict

    from app.models import Show
    from app.servers import contents
    from app.servers.base import LibraryInfo, ShowInfo
    from app.servers.links import _Catalog

    shows = defaultdict(list)
    for key, show_id, more in zip(libraries, "ab", ({"tmdb_id": 5} if ids else {}, ids), strict=True):
        shows[key].append(ShowInfo(remote_id=show_id, title="Copper Canyon", sort_title=None, year=None, **more))
    there = _Catalog(contents.Catalog([LibraryInfo("1", "Series"), LibraryInfo("2", "The good ones")], shows, {}))
    copies, why = there.find(Show(title="Copper Canyon"), None, lambda _key: True, mapped)
    assert ({c[1].remote_id for c in copies}, why) == (({"a", "b"}, "") if found else (set(), "title_shared"))
