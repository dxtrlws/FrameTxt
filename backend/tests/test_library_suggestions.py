"""Which of the main server's libraries goes with each library on another server, by the shows they share. When a server is
added they're filled in before it is; for a connected one they're only shown."""

import pytest
from adding import add_server
from fakejellyfin import FakeJellyfin
from fakeplex import TOKEN as PLEX_TOKEN
from fakeplex import FakePlex
from faketofa import LIBRARY_4K, LIBRARY_ID, SHOW_A_4K, FakeTofa
from faketofa import TOKEN as TOFA_TOKEN
from test_library_mapping import FOUR_K, TV, _extra, _main_libs, plex  # noqa: F401
from test_several_servers import client  # noqa: F401

TOFA = "/api/servers/tofa/api-key"


@pytest.fixture
def there():
    with FakeTofa(four_k=True) as fake:
        yield fake


def _look(client, fake):  # noqa: F811
    """Signs in to Tofa, as adding it starts."""
    r = client.post(TOFA, json={"base_url": fake.url, "api_key": TOFA_TOKEN, "extra": True})
    assert r.status_code == 200, r.text
    return r.json()


def _keep_shows(fake, wanted):
    """The server has only the shows `wanted` says yes to."""
    key, of = ("ratingKey", "grandparentRatingKey") if isinstance(fake, FakePlex) else ("id", "show")
    fake.shows = [s for s in fake.shows if wanted(s)]
    fake.episodes = [e for e in fake.episodes if e[of] in {s[key] for s in fake.shows}]


def _suggested(libraries):
    return {lib["title"]: lib["suggested_id"] for lib in libraries}


# -- which library ----------------------------------------------------------------------------------------


def test_the_shows_decide_not_the_names(client, plex, there):  # noqa: F811
    libs = _main_libs(client)
    there.library_names = {LIBRARY_ID: "TV Shows 4K", LIBRARY_4K: "TV Shows"}
    look = _look(client, there)
    assert _suggested(look["libraries"]) == {"TV Shows 4K": libs[TV], "TV Shows": libs[FOUR_K]}
    tv = next(lib for lib in look["libraries"] if lib["title"] == "TV Shows 4K")
    assert (tv["show_count"], tv["matches"][str(libs[TV])], tv["matches"][str(libs[FOUR_K])]) == (2, 2, 1)


@pytest.mark.parametrize(("names", "clear"), [(("Shows", "Shows UHD"), True), (("TV shows 4k", "4K, TV shows"), True), (("Series", "More series"), False)])
def test_names_only_break_ties(client, plex, there, names, clear):  # noqa: F811
    """Both libraries on both servers have only Harbor Lights."""
    libs = _main_libs(client)
    if not clear:
        plex.library_names = {"1": "Drama", "3": "Comedy"}
    for fake in (plex, there):
        _keep_shows(fake, lambda s: s["title"] == "Harbor Lights")
    there.library_names = dict(zip((LIBRARY_ID, LIBRARY_4K), names, strict=True))
    client.post("/api/sync")
    want = {name: libs[FOUR_K if "4K" in name.upper() or "UHD" in name else TV] if clear else None for name in names}
    got = _suggested(_look(client, there)["libraries"])
    assert got == want


def test_no_clear_match(client, plex, there):  # noqa: F811
    """One library there with what the main server keeps in two: choosing one of them would leave shows out."""
    libs = _main_libs(client)
    _keep_shows(plex, lambda s: s["ratingKey"] != "100")  # Harbor Lights only in 4K now
    _keep_shows(there, lambda s: s["id"] != SHOW_A_4K)
    client.post("/api/sync")
    lib = _look(client, there)["libraries"][0]
    assert lib["suggested_id"] is None
    assert lib["matches"] == {str(libs[TV]): 1, str(libs[FOUR_K]): 1}


def test_a_library_with_no_shows_in_common(client, plex, there):  # noqa: F811
    for s in there.shows:
        s.update(title="Another show", tmdb_id=1, imdb_id=None, tvdb_id=None)
    assert set(_suggested(_look(client, there)["libraries"]).values()) == {None}


def test_libraries_that_arent_included_arent_suggested(client, plex, there):  # noqa: F811
    libs = _main_libs(client)
    client.put("/api/libraries", json={"libraries": [{"id": libs[FOUR_K], "enabled": False}]})
    client.post("/api/sync")
    assert set(_suggested(_look(client, there)["libraries"]).values()) <= {libs[TV], None}


# -- adding a server --------------------------------------------------------------------------------------


def test_nothing_is_saved_until_its_added(client, plex, there):  # noqa: F811
    from app.db import session_scope
    from app.models import Event, Library, MediaServer, Setting

    def saved():
        with session_scope() as db:
            return [db.query(t).count() for t in (MediaServer, Library, Event)] + [sorted(s.key for s in db.query(Setting))]

    before = saved()
    look = _look(client, there)
    assert saved() == before and client.get("/api/servers").json()["extras"] == []
    assert TOFA_TOKEN not in str(look)
    assert client.delete(f"/api/servers/adding/{look['adding']}").status_code == 200
    assert saved() == before
    assert client.post(f"/api/servers/adding/{look['adding']}", json={}).status_code == 404, "cancelled"


def test_adding_it_with_whats_chosen(client, plex, there):  # noqa: F811
    libs = _main_libs(client)
    look = _look(client, there)
    ids = {lib["title"]: lib["id"] for lib in look["libraries"]}
    choices = [{"id": ids["TV Shows"], "source_id": libs[TV]}, {"id": ids["4K TV Shows"], "enabled": False}]
    r = client.post(f"/api/servers/adding/{look['adding']}", json={"libraries": choices})
    assert r.status_code == 200, r.text
    got = {lib["title"]: lib for lib in r.json()["server"]["libraries"]}
    assert (got["TV Shows"]["enabled"], got["TV Shows"]["source_id"]) == (True, libs[TV])
    assert (got["4K TV Shows"]["enabled"], got["4K TV Shows"]["source_id"]) == (False, None)
    assert got["4K TV Shows"]["suggested_id"] == libs[FOUR_K] and got["TV Shows"]["show_count"] == 2
    assert client.post(f"/api/servers/adding/{look['adding']}", json={}).status_code == 404, "only once"


def test_a_choice_that_cant_be_saved_adds_nothing(client, plex, there):  # noqa: F811
    look = _look(client, there)
    bad = [{"id": look["libraries"][0]["id"], "source_id": 9999}]
    assert client.post(f"/api/servers/adding/{look['adding']}", json={"libraries": bad}).status_code == 404
    assert client.get("/api/servers").json()["extras"] == []
    assert client.post(f"/api/servers/adding/{look['adding']}", json={}).status_code == 200, "it can still be put right"


def test_cancelling_signs_out_of_jellyfin(client, plex):  # noqa: F811
    with FakeJellyfin() as fake:
        body = {"base_url": fake.url, "username": "admin", "password": "secret", "extra": True}
        look = client.post("/api/servers/jellyfin/password", json=body).json()
        client.delete(f"/api/servers/adding/{look['adding']}")
        assert any("/Sessions/Logout" in r for r in fake.requests)


def test_waiting_too_long_signs_out_of_jellyfin_too(client, plex, monkeypatch):  # noqa: F811
    from app import api_servers

    monkeypatch.setattr(api_servers, "SIGN_IN_LASTS", -1)
    with FakeJellyfin() as fake:
        body = {"base_url": fake.url, "username": "admin", "password": "secret", "extra": True}
        look = client.post("/api/servers/jellyfin/password", json=body).json()
        assert client.post(f"/api/servers/adding/{look['adding']}", json={}).status_code == 404
        assert any("/Sessions/Logout" in r for r in fake.requests)


def test_a_connected_server_isnt_added_again(client, plex, there):  # noqa: F811
    """That would change its sign-in without the FrameTxt password. Edit does it."""
    assert add_server(client, TOFA, {"base_url": there.url, "api_key": TOFA_TOKEN}).status_code == 200
    again = client.post(TOFA, json={"base_url": there.url, "api_key": TOFA_TOKEN, "extra": True})
    assert again.status_code == 409 and "already" in again.json()["detail"]
    with FakeJellyfin() as fake:
        body = {"base_url": fake.url, "username": "admin", "password": "secret"}
        assert add_server(client, "/api/servers/jellyfin/password", body).status_code == 200
        signed_in = sum("AuthenticateByName" in r for r in fake.requests)
        assert client.post("/api/servers/jellyfin/password", json={**body, "extra": True}).status_code == 409
        assert sum("AuthenticateByName" in r for r in fake.requests) == signed_in, "a new sign-in would end the one in use"
    assert client.post("/api/plex/manual", json={"base_url": plex.url, "token": PLEX_TOKEN, "extra": True}).status_code == 409


# -- a connected server -----------------------------------------------------------------------------------


def test_a_connected_server_only_shows_them(client, plex, there):  # noqa: F811
    libs = _main_libs(client)
    add_server(client, TOFA, {"base_url": there.url, "api_key": TOFA_TOKEN})
    client.post("/api/sync")
    rows = _extra(client)["libraries"]
    assert _suggested(rows) == {"TV Shows": libs[TV], "4K TV Shows": libs[FOUR_K]}
    assert {lib["source_id"] for lib in rows} == {None}


def test_a_suggestion_goes_with_its_library(client, plex, there):  # noqa: F811
    libs = _main_libs(client)
    add_server(client, TOFA, {"base_url": there.url, "api_key": TOFA_TOKEN})
    client.post("/api/sync")
    plex.drop_4k()
    client.get("/api/libraries?refresh=true")
    four_k = next(lib for lib in _extra(client)["libraries"] if lib["title"] == "4K TV Shows")
    assert four_k["suggested_id"] is None and str(libs[FOUR_K]) not in four_k["matches"]
