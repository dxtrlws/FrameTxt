"""testenv/testenv.py's setup: `up` may only say OK when a server lists every made-up episode. The media folder has other
shows too, so how many episodes there are says nothing."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PIL")

from app.servers.base import LibraryInfo, ServerError  # noqa: E402

TESTENV = Path(__file__).resolve().parents[2] / "testenv"
if not TESTENV.is_dir():
    pytest.skip("testenv/ isn't in FrameTxt's image", allow_module_level=True)
sys.path.append(str(TESTENV))

import requests  # noqa: E402
import testenv  # noqa: E402

HARBOR = [("Harbor Lights", 1, 1), ("Harbor Lights", 1, 2), ("Harbor Lights", 2, 1)]
COPPER = [("Copper Canyon", 1, 1), ("Copper Canyon", 1, 2)]
OWN = [("Someone's Own Show", 1, n) for n in range(1, 61)]  # far more than the samples


class Server:
    """A media server as setup sees it. What's in `on_disk` is only listed after a scan."""

    label = "Fake"

    def __init__(self, listed: dict[str, list], on_disk: dict[str, list] | None = None, scan_status: int = 200) -> None:
        self.listed, self.on_disk, self.scan_status = listed, on_disk, scan_status
        self.scans, self.down = 0, False
        self.scanning_for = 0  # how many times it says it's scanning already
        self.after_scan = None  # what that scan leaves in the list
        self.busy = 0  # how many times it answers a scan with an error first
        self.session = self
        self.plex = SimpleNamespace(session=self)

    def tv_libraries(self) -> list:
        if self.down:
            raise ServerError("Can't reach it", kind="unreachable")
        return [LibraryInfo(title, title) for title in self.listed]

    def shows(self, key: str):
        return [SimpleNamespace(remote_id=f"id of {show}", title=show) for show in {show for show, _, _ in self.listed[key]}]

    def episodes(self, key: str):
        return [SimpleNamespace(remote_id=f"{key} {show} {season} {number}", show_remote_id=f"id of {show}", season=season, number=number,
                                thumb_ref=None)
                for show, season, number in self.listed[key]]

    # its HTTP session: only what's asked about scans
    def get(self, url: str, **kw):
        if url.endswith("/refresh"):
            return self._scan("GET", url)
        if url.endswith("/ScheduledTasks"):
            return self._answer("GET", url, [{"Key": "RefreshLibrary", "State": "Running" if self._scanning() else "Idle"}])
        if url.endswith("/scan/status"):
            return self._answer("GET", url, {"phase": "scanning" if self._scanning() else "completed", "queued": False})
        assert url.endswith("/library/sections")
        return self._answer("GET", url, {"MediaContainer": {"Directory": [{"key": "9", "refreshing": self._scanning()}]}})

    def post(self, url: str, **kw):
        assert url.endswith(("/Library/Refresh", "/scan"))
        return self._scan("POST", url)

    def _scanning(self) -> bool:
        self.scanning_for -= 1
        if self.scanning_for == 0 and self.after_scan:
            self.listed = self.after_scan
        return self.scanning_for >= 0

    def identity(self):
        return SimpleNamespace(version="1.0")

    def _scan(self, method: str, url: str):
        self.scans += 1
        if self.busy:
            self.busy -= 1
            return self._answer(method, url, {}, 503)
        if self.scan_status == 200 and self.on_disk:
            self.listed = self.on_disk
        return self._answer(method, url, {}, self.scan_status)

    def _answer(self, method: str, url: str, body, status: int = 200):
        resp = requests.Response()
        resp.status_code, resp.url, resp._content = status, url, json.dumps(body).encode()
        resp.request = requests.Request(method, url).prepare()
        return resp


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """Time only passes in `sleep`, so a slow computer doesn't change what happens."""
    now = [0.0]
    monkeypatch.setattr(testenv, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)))


BOTH = [testenv.TV, testenv.TV_4K]


def test_all_listed_starts_no_scan():
    server = Server({"TV": [*OWN, *HARBOR, *COPPER], "TV 4K": COPPER})
    testenv.wait_for_samples("plex", server, BOTH)
    assert server.scans == 0


@pytest.mark.parametrize("kind", ["plex", "jellyfin", "emby"])
def test_a_missing_sample_is_scanned_for(kind):
    """However many other episodes there are."""
    server = Server({"TV": [*OWN, *COPPER], "TV 4K": COPPER}, on_disk={"TV": [*OWN, *HARBOR, *COPPER], "TV 4K": COPPER})
    testenv.wait_for_samples(kind, server, BOTH)
    assert server.scans


def test_a_scan_the_server_is_too_busy_for_is_asked_again():
    server = Server({"TV": COPPER}, on_disk={"TV": [*HARBOR, *COPPER]})
    server.busy = 2
    testenv.wait_for_samples("plex", server, [testenv.TV])
    assert server.scans == 3


@pytest.mark.parametrize("kind", ["plex", "jellyfin", "emby"])
def test_one_that_stays_away_is_named(kind):
    server = Server({"TV": [*OWN, HARBOR[0], HARBOR[2], *COPPER], "TV 4K": COPPER})
    with pytest.raises(testenv.Failed) as failed:
        testenv.wait_for_samples(kind, server, BOTH)
    assert "Harbor Lights S01E02 in TV" in str(failed.value)
    assert "S01E01" not in str(failed.value) and "Copper" not in str(failed.value)
    assert server.scans


def test_it_has_to_be_in_the_right_library():
    server = Server({"TV": [*OWN, *HARBOR], "TV 4K": [*COPPER, *HARBOR]})
    with pytest.raises(testenv.Failed, match="Copper Canyon S01E01 in TV, Copper Canyon S01E02 in TV:"):
        testenv.wait_for_samples("plex", server, BOTH)


def test_a_library_that_could_not_be_added_is_not_waited_for():
    testenv.wait_for_samples("tofa", Server({"TV": [*HARBOR, *COPPER]}), [testenv.TV])


def test_the_title_may_have_the_year_but_be_no_other_show():
    listed = [(f"{show} (2021)" if show == "Harbor Lights" else show, *rest) for show, *rest in [*HARBOR, *COPPER]]
    testenv.wait_for_samples("plex", Server({"TV": listed}), [testenv.TV])
    others = [("Harbor Lights Revisited", 1, 1), *HARBOR[1:], *COPPER]
    with pytest.raises(testenv.Failed, match="Harbor Lights S01E01 in TV:"):
        testenv.wait_for_samples("plex", Server({"TV": others}), [testenv.TV])


def test_a_key_that_may_not_scan_says_what_to_do():
    """The test Tofa's key can't start one. Tofa also watches the folder, so it's still waited for."""
    server = Server({"TV": [*OWN, *COPPER]}, scan_status=403)
    with pytest.raises(testenv.Failed, match="Harbor Lights S01E01 in TV.*Scan now"):
        testenv.wait_for_samples("tofa", server, [testenv.TV])
    assert server.scans == 1


def test_a_server_that_cannot_be_read_is_not_missing_anything():
    server = Server({"TV": []})
    server.down = True
    with pytest.raises(testenv.Failed) as failed:
        testenv.wait_for_samples("plex", server, [testenv.TV])
    assert "Can't reach it" in str(failed.value) and "missing" not in str(failed.value)
    assert server.scans == 0


@pytest.mark.parametrize("kind", ["plex", "jellyfin", "emby", "tofa"])
def test_a_scan_that_is_running_is_waited_for(kind):
    server = Server({"TV": COPPER}, on_disk={"TV": [*HARBOR, *COPPER]})
    server.scanning_for = 3
    asked = []
    real = server._scan
    server._scan = lambda *a: (asked.append(server.scanning_for), real(*a))[1]
    testenv.wait_for_samples(kind, server, [testenv.TV])
    assert asked == [-1]  # only once it said it had stopped


@pytest.mark.parametrize("kind", ["plex", "jellyfin", "emby", "tofa"])
def test_what_is_listed_during_a_scan_does_not_count_yet(kind):
    """The scan began before the files were made again, so it takes them out of the list."""
    all_of_them = {"TV": [*HARBOR, *COPPER]}
    server = Server(all_of_them, on_disk=all_of_them)
    server.scanning_for, server.after_scan = 3, {"TV": OWN}
    testenv.wait_for_samples(kind, server, [testenv.TV])
    assert server.scans and server.listed == all_of_them


def test_a_scan_that_does_not_end_is_not_missing_anything():
    server = Server({"TV": [*HARBOR, *COPPER]})
    server.scanning_for = 1000
    with pytest.raises(testenv.Failed) as failed:
        testenv.wait_for_samples("plex", server, [testenv.TV])
    assert "the scan" in str(failed.value) and "missing" not in str(failed.value)


@pytest.mark.parametrize("state", [{"phase": "fetching_metadata"}, {"phase": "completed", "queued": True}])
def test_tofa_is_still_busy_after_reading_the_folder(state):
    server = Server({"TV": []})
    server.get = lambda url, **kw: server._answer("GET", url, state)
    assert testenv.scanning("tofa", server)


def test_ok_is_only_said_about_the_libraries_there_are(monkeypatch):
    """The test Tofa's key can't add TV 4K."""
    server = Server({"TV": [*HARBOR, *COPPER]})
    monkeypatch.setattr(testenv, "_signed_in", lambda kind: server)
    monkeypatch.setattr(testenv, "add_library", lambda kind, server, name: False)
    monkeypatch.setattr(testenv.requests, "get", lambda url, **kw: SimpleNamespace(status_code=200))
    said = testenv.setup_one("tofa")
    assert "every sample episode in TV is there" in said and 'name "TV 4K"' in said


def test_a_check_finds_the_sample_and_no_show_like_it():
    server = Server({"TV": [("Harbor Lights Revisited", 1, 2), *HARBOR]})
    assert testenv.find(server, "Harbor Lights", 1, 2) == "TV Harbor Lights 1 2"


def test_a_check_wants_every_sample_in_frametxt_too():
    def app(listed: list) -> SimpleNamespace:
        return SimpleNamespace(episodes=lambda: [{"show": show, "season": s, "number": n, "library": lib} for lib, show, s, n in listed])

    synced = [("TV", *e) for e in [*OWN, *HARBOR, *COPPER]]
    assert testenv.pick(app(synced), "Harbor Lights", 1, 2)["number"] == 2
    both = app([*synced, ("TV", "Copper Canyon Revisited", 1, 1), *[("TV 4K", *e) for e in COPPER]])
    for library in (testenv.TV, testenv.TV_4K):  # what `swap` makes its two cards for
        ep = testenv.in_frametxt(both, library)["Copper Canyon", 1, 1]
        assert (ep["library"], ep["show"]) == (library, "Copper Canyon")
    with pytest.raises(testenv.Failed, match="Copper Canyon S01E02 in TV"):
        testenv.pick(app([*synced[:-1], ("TV 4K", *COPPER[1])]), "Harbor Lights", 1, 2)
