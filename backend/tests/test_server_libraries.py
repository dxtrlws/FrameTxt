"""The libraries of the other servers (Settings → Media servers): listed for each server, and kept apart from the main one's."""

from adding import add_server
from faketofa import TOKEN as TOFA_TOKEN
from faketofa import FakeTofa
from test_several_servers import _plex_laid_out, client  # noqa: F401


def _add_tofa(client, fake):  # noqa: F811
    added = add_server(client, "/api/servers/tofa/api-key", {"base_url": fake.url, "api_key": TOFA_TOKEN})
    assert added.status_code == 200, added.text
    return added.json()["server"]


def test_each_server_lists_its_own_libraries(client, fake_plex):  # noqa: F811
    _plex_laid_out(client, fake_plex)
    main_before = client.get("/api/libraries").json()["libraries"]
    status_before = client.get("/api/status").json()
    with FakeTofa(four_k=True) as tofa:
        added = _add_tofa(client, tofa)
        assert len(added["libraries"]) == 2, "known as soon as it's added"
        client.post("/api/sync")
        got = client.get("/api/servers").json()
        theirs = {lib["title"]: lib for lib in got["extras"][0]["libraries"]}
        assert len(theirs) == 2
        assert all(lib["enabled"] for lib in theirs.values())
        assert all(lib["show_count"] >= 1 for lib in theirs.values())
        assert [lib["title"] for lib in got["main"]["libraries"]] == [lib["title"] for lib in main_before]

        # The main server's own list, and what's counted from it, stay as they were
        assert client.get("/api/libraries").json()["libraries"] == main_before
        status = client.get("/api/status").json()
        assert status["libraries_total"] == status_before["libraries_total"]
        assert status["libraries_enabled"] == status_before["libraries_enabled"]

        # They can't be changed as if they were the main server's
        lib = next(iter(theirs.values()))
        assert client.put("/api/libraries", json={"libraries": [{"id": lib["id"], "enabled": False}]}).status_code == 404


def test_a_library_that_goes_away_there(client, fake_plex):  # noqa: F811
    _plex_laid_out(client, fake_plex)
    with FakeTofa(four_k=True) as tofa:
        _add_tofa(client, tofa)
        client.post("/api/sync")
        gone = tofa.shows.pop()  # the 4K library is only listed while it has a show
        tofa.episodes = [e for e in tofa.episodes if e["show"] != gone["id"]]
        client.post("/api/sync")
        assert len(client.get("/api/servers").json()["extras"][0]["libraries"]) == 1
