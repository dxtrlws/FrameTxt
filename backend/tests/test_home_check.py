"""testenv/home.py, the check on someone's own servers, against the fake ones. It changes a picture on a real server, so
what matters here is that the original is never lost: when the check is cut off, when Restore doesn't work, and when
something else changes the picture meanwhile. The real FrameTxt runs, inside the test instead of in its own process."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fakejellyfin import TOKEN as JELLYFIN_KEY  # noqa: E402
from fakejellyfin import FakeJellyfin  # noqa: E402
from fakeplex import TOKEN as PLEX_TOKEN  # noqa: E402
from fakeplex import FakePlex, jpeg  # noqa: E402
from faketofa import TOKEN as TOFA_KEY  # noqa: E402
from faketofa import FakeTofa  # noqa: E402

TESTENV = Path(__file__).resolve().parents[2] / "testenv"
if not TESTENV.is_dir():
    pytest.skip("testenv/ isn't in FrameTxt's image", allow_module_level=True)
sys.path.append(str(TESTENV))

import home  # noqa: E402
import testenv  # noqa: E402

SERVERS = {
    "plex": (FakePlex, PLEX_TOKEN),
    "jellyfin": (FakeJellyfin, JELLYFIN_KEY),
    "emby": (lambda: FakeJellyfin(emby=True), JELLYFIN_KEY),
    "tofa": (FakeTofa, TOFA_KEY),
}


class Killed(BaseException):
    """The check's container is gone. Not an Exception: nothing in home.py may tidy up after it."""


class InProcess(testenv.FrameTxt):
    """The FrameTxt a check starts, here in the test. Jobs run as soon as they're asked for."""

    runs_jobs = True

    def __init__(self, port: int, tmp: str) -> None:
        self.url = "/api"

    def start(self) -> None:
        from fastapi.testclient import TestClient

        import app.main as main

        self.session = TestClient(main.app)
        self.session.__enter__()

    def call(self, method: str, path: str, body=None, **kw):
        from app import worker

        resp = super().call(method, path, body, **kw)
        while self.runs_jobs and worker.process_one():
            pass
        return resp

    def sync(self, seconds: float = 90) -> None:
        self.post("/sync")

    def close(self) -> None:
        self.session.__exit__(None, None, None)


class Home:
    """One fake server set up as someone's own, and what happens to one episode's picture on it."""

    def __init__(self, kind: str, fake) -> None:
        self.kind, self.fake, self.saved = kind, fake, home.Saved(kind)
        self.server = home.client(kind)
        _lib, self.remote = home.find(self.server, "Harbor Lights", 1, 2)

    def picture(self) -> bytes | None:
        return home.shown(self.server, self.remote)

    def change_picture(self, image: bytes) -> None:
        self.server.upload_thumb(self.remote, image)

    def others(self) -> dict:
        return {ep.remote_id: ep.thumb_ref for lib in self.server.tv_libraries() for ep in self.server.episodes(lib.key)
                if ep.remote_id != self.remote}

    def check(self) -> str:
        return home.check(self.kind, 0, lambda what: None)

    def put_back(self) -> str:
        return home.put_back(self.kind, lambda what: None)


@pytest.fixture
def at_home(tmp_path, monkeypatch):
    """Makes a `Home` of a kind. `HOME_EPISODE` is Harbor Lights S01E02."""
    from app import sync

    real_start, real_until = sync.start_sync, testenv.until
    monkeypatch.setattr(sync, "start_sync", lambda reason="manual", **kw: real_start(reason, background=False, **kw))
    for module in (home, testenv):  # jobs are done at once here, so waiting longer never helps
        monkeypatch.setattr(module, "until", lambda what, fn, seconds=0, every=0: real_until(what, fn, 0.3, 0.02))
    monkeypatch.setattr(home, "SAVED", tmp_path / "home")
    monkeypatch.setattr(home, "FrameTxt", InProcess)
    monkeypatch.setattr(home, "keep_log", lambda app, name: None)
    for kind in home.KINDS:  # whoever runs the tests may have their own servers set
        monkeypatch.delenv(f"HOME_{kind.upper()}_URL", raising=False)
        monkeypatch.delenv(home.key_name(kind), raising=False)
    monkeypatch.setenv("HOME_EPISODE", "Harbor Lights S01E02")
    running = []

    def make(kind: str, fake=None) -> Home:
        new, key = SERVERS[kind]
        fake = fake or new()
        running.append(fake.__enter__())
        monkeypatch.setenv(f"HOME_{kind.upper()}_URL", fake.url)
        monkeypatch.setenv(home.key_name(kind), key)
        return Home(kind, fake)

    yield make
    for fake in running:
        fake.__exit__(None, None, None)


def cut_off(at: Home, monkeypatch) -> bytes:
    """A check that's killed with its card on the server. Returns the card."""
    with monkeypatch.context() as patch:
        def killed(self, card_id, *wanted):
            if "applied" in wanted:
                raise Killed
            return testenv.FrameTxt.wait_card(self, card_id, *wanted)

        patch.setattr(InProcess, "wait_card", killed)
        with pytest.raises(Killed):
            at.check()
    return at.picture()


@pytest.mark.parametrize("kind", SERVERS)
def test_a_check_puts_the_original_back(at_home, monkeypatch, kind):
    at = at_home(kind)
    original, others, sent = at.picture(), at.others(), []
    real = InProcess.wait_card

    def looked_at(self, card_id, *wanted):
        got = real(self, card_id, *wanted)
        if "applied" in wanted:
            sent.append(at.picture())
        return got

    monkeypatch.setattr(InProcess, "wait_card", looked_at)
    assert "original back" in at.check()
    assert len(sent) == 1 and not home.same(sent[0], original)  # a card really was there
    assert at.picture() == original and not home.locked(at.server, at.remote)
    assert at.others() == others and not at.saved.dir.exists()


@pytest.mark.parametrize("kind", SERVERS)
def test_put_back_after_a_check_was_cut_off(at_home, monkeypatch, kind):
    at = at_home(kind)
    original, others = at.picture(), at.others()
    card = cut_off(at, monkeypatch)
    assert not home.same(card, original) and at.saved.original.read_bytes() == original

    with pytest.raises(home.Failed, match="put-back"):  # a new check would take the card for the original
        at.check()
    assert at.saved.original.read_bytes() == original

    at.put_back()
    assert at.picture() == original and not home.locked(at.server, at.remote)
    if kind == "tofa":  # the only one that can delete a picture: the card isn't left in its list
        assert not home.uploads(at.server, at.remote)
    assert at.others() == others and not at.saved.dir.exists()
    with pytest.raises(home.Skip):
        at.put_back()


def test_cut_off_between_saving_and_sending(at_home, monkeypatch):
    at = at_home("plex")
    original = at.picture()
    real = InProcess.call

    def killed(self, method, path, body=None, **kw):
        if path.endswith("/apply"):
            raise Killed
        return real(self, method, path, body, **kw)

    monkeypatch.setattr(InProcess, "call", killed)
    with pytest.raises(Killed):
        at.check()
    at.put_back()
    assert at.picture() == original and not at.fake.uploads and not at.saved.dir.exists()


@pytest.mark.parametrize("kind", SERVERS)
def test_the_original_is_kept_when_restore_does_not_work(at_home, monkeypatch, kind):
    """FrameTxt says it restored, and the card is still there. Then put-back can't change it either."""
    at = at_home(kind)
    original = at.picture()
    monkeypatch.setattr(InProcess, "restore", lambda self, card_id, seconds=60: None)
    with pytest.raises(home.Failed, match="put-back"):
        at.check()
    assert not home.same(at.picture(), original) and at.saved.original.read_bytes() == original

    with monkeypatch.context() as patch:
        patch.setattr(type(at.server), "upload_thumb", lambda self, remote_id, image: None)
        patch.setattr(type(at.server), "remove_upload", lambda self, remote_id, ref: None, raising=False)
        with pytest.raises(home.Failed, match="to be back"):
            at.put_back()
    assert at.saved.original.read_bytes() == original

    at.put_back()
    assert at.picture() == original and not at.saved.dir.exists()


def test_put_back_on_tofa_when_the_original_was_an_upload(at_home, monkeypatch):
    """Tofa goes back to its own picture when the card's upload is deleted, not to an earlier upload."""
    at = at_home("tofa")
    at.change_picture(jpeg(77))
    cut_off(at, monkeypatch)
    at.put_back()
    assert at.picture() == jpeg(77)


def test_put_back_leaves_a_newer_picture_alone(at_home, monkeypatch):
    at = at_home("plex")
    original = at.picture()
    cut_off(at, monkeypatch)
    at.change_picture(jpeg(77))
    with pytest.raises(home.Failed, match="left alone"):
        at.put_back()
    assert at.picture() == jpeg(77) and at.saved.original.read_bytes() == original


def test_put_back_needs_the_same_server(at_home, monkeypatch):
    at = at_home("plex")
    cut_off(at, monkeypatch)
    at.fake.machine_id = "another-plex"
    with pytest.raises(home.Failed, match="another Plex"):
        at.put_back()
    monkeypatch.delenv("HOME_PLEX_URL")  # not a skip: the card is still there
    with pytest.raises(home.Failed, match="may still be there"):
        at.put_back()
    assert at.saved.about.exists()


@pytest.mark.parametrize("kind", SERVERS)
def test_another_check_starting_during_the_sync(at_home, monkeypatch, kind):
    """Both looked for a saved original before either had one. The second must not save the first one's card over it."""
    at = at_home(kind)

    real = InProcess.sync

    def other_check_saves(self, seconds=90):
        real(self, seconds)
        at.saved.keep(b"the real original", {})

    monkeypatch.setattr(InProcess, "sync", other_check_saves)
    before = at.picture()
    with pytest.raises(home.Failed, match="another check"):
        at.check()
    assert at.saved.original.read_bytes() == b"the real original" and at.picture() == before


@pytest.mark.parametrize("kind", SERVERS)
def test_another_check_finishing_just_before_the_save(at_home, monkeypatch, kind):
    """Its card was read as the original, and then it put the real one back. That card must not be kept or sent over it."""
    at = at_home(kind)
    real_sync, real_keep = InProcess.sync, home.Saved.keep

    def other_card_shows(self, seconds=90):
        real_sync(self, seconds)
        at.change_picture(jpeg(77))

    def other_check_restores(self, original, about):
        assert original == jpeg(77)
        at.change_picture(jpeg(78))
        real_keep(self, original, about)

    monkeypatch.setattr(InProcess, "sync", other_card_shows)
    monkeypatch.setattr(home.Saved, "keep", other_check_restores)
    with pytest.raises(home.Failed, match="changed just before"):
        at.check()
    assert at.picture() == jpeg(78) and not at.saved.dir.exists()


@pytest.mark.parametrize("kind", SERVERS)
def test_a_picture_changed_during_the_sync_is_the_original(at_home, monkeypatch, kind):
    at = at_home(kind)
    real = InProcess.sync

    def changed(self, seconds=90):
        real(self, seconds)
        at.change_picture(jpeg(77))

    monkeypatch.setattr(InProcess, "sync", changed)
    cut_off(at, monkeypatch)
    assert at.saved.original.read_bytes() == jpeg(77)
    at.put_back()
    assert at.picture() == jpeg(77)


@pytest.mark.parametrize("when", ["before", "during the sync"])
def test_a_locked_picture_is_refused(at_home, monkeypatch, when):
    """It may be one of FrameTxt's cards, and Restore would unlock it."""
    at = at_home("plex")
    real = InProcess.sync

    def synced_and_locked(self, seconds=90):
        real(self, seconds)
        at.fake.locked.add(at.remote)

    if when == "before":
        at.fake.locked.add(at.remote)
    else:
        monkeypatch.setattr(InProcess, "sync", synced_and_locked)
    before = at.picture()
    with pytest.raises(home.Failed, match="locked"):
        at.check()
    assert at.picture() == before and at.remote in at.fake.locked and not at.saved.dir.exists()


def test_the_original_is_kept_while_a_send_may_still_land(at_home, monkeypatch):
    """A slow server: the original still shows, but the send hasn't ended."""
    at = at_home("jellyfin")
    original = at.picture()
    real = InProcess.call

    def asked_for_only(self, method, path, body=None, **kw):
        self.runs_jobs = self.runs_jobs and not path.endswith("/apply")
        return real(self, method, path, body, **kw)

    monkeypatch.setattr(InProcess, "call", asked_for_only)
    with pytest.raises(home.Failed, match="put-back"):
        at.check()
    assert at.picture() == original and at.saved.original.read_bytes() == original


def test_an_episode_in_two_libraries_is_refused(at_home, monkeypatch):
    with FakeTofa() as one:  # where there's one, it's found
        monkeypatch.setenv("HOME_TOFA_URL", one.url)
        monkeypatch.setenv("HOME_TOFA_API_KEY", TOFA_KEY)
        assert home.find(home.client("tofa"), "harbor lights", 1, 2)
    with FakeTofa(four_k=True) as two:
        monkeypatch.setenv("HOME_TOFA_URL", two.url)
        with pytest.raises(home.Failed, match="2 episodes"):
            home.check("tofa", 0, lambda what: None)
        assert not [r for r in two.requests if not r.startswith("GET")]


@pytest.mark.parametrize("episode", ["", "Harbor Lights", "Harbor Lights S01E99", "No Such Show S01E01"])
def test_nothing_is_sent_without_one_episode(at_home, monkeypatch, episode):
    at = at_home("plex")
    monkeypatch.setenv("HOME_EPISODE", episode)
    with pytest.raises(home.Failed):
        at.check()
    assert not at.fake.uploads


def test_what_it_prints_hides_a_login_in_the_address(at_home, monkeypatch, capsys):
    """Jellyfin's and Tofa's clients name the whole address when it answers 404."""
    from app.servers.base import ServerError

    def not_found(kind):
        raise ServerError(f"Jellyfin returned 404 for {home.address(kind)[0]}/System/Info")

    monkeypatch.setattr(home, "client", not_found)
    monkeypatch.setenv("HOME_JELLYFIN_URL", "http://me:pw@nas.test/wrong")
    monkeypatch.setenv("HOME_JELLYFIN_API_KEY", JELLYFIN_KEY)
    monkeypatch.setattr(sys, "argv", ["home.py", "check", "jellyfin"])
    assert home.main() == 1
    out = capsys.readouterr().out
    assert "FAILED" in out and "nas.test/wrong" in out and ":pw@" not in out


def test_a_server_that_is_not_filled_in(at_home, monkeypatch, capsys):
    """Skipped with the rest, but a failure when it's asked for by name. Checking nothing is never a pass."""
    monkeypatch.setattr(sys, "argv", ["home.py", "check"])
    assert home.main() == 1 and capsys.readouterr().out.count("SKIPPED") == 4
    monkeypatch.setattr(sys, "argv", ["home.py", "check", "plex"])
    assert home.main() == 1 and "FAILED" in capsys.readouterr().out
