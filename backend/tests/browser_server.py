"""FrameTxt for the browser tests (`npm run test:browser` in frontend/).

    python tests/browser_server.py DATA_DIR STATIC_DIR

The real app with the built web UI, on a free port of this machine, with its data in DATA_DIR and the sign-in guard on.
Next to it runs a fake sign-in provider (fakeoidc.py); a GET of its /stop takes it down. And a fake Plex and Tofa, for a journey
that connects them. Prints "READY <FrameTxt's address> <the provider's> <Plex's> <Tofa's>" once they answer, and stops when its standard input closes, so it never outlives the tests.

Its Python code can't reach anything but this machine (a program it starts, like ffmpeg, isn't stopped). A media server
and a library are already there (no account yet), because the pages with Sign out only open once both are."""

from __future__ import annotations

import os
import socket
import sys
import threading
from pathlib import Path

from quiet import QUIET

HERE = ("127.0.0.1", "::1", "localhost")


def _stay_here(event: str, args: tuple) -> None:
    if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        host = args[0]
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        host = args[1][0] if isinstance(args[1], tuple) else None  # else a socket file, or already connected
    else:
        return
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host and host not in HERE:
        raise OSError(f"The browser tests don't contact {host}")


def _settings(data: Path, static: Path) -> None:
    for name in list(os.environ):
        if name.startswith("FRAMETXT_") or name.lower().endswith("_proxy"):
            del os.environ[name]
    os.environ.update({
        "FRAMETXT_CONFIG": str(data / "config"), "FRAMETXT_ASSETS": str(data / "assets"), "FRAMETXT_MEDIA": str(data / "media"),
        "FRAMETXT_STATIC": str(static), **QUIET, "FRAMETXT_WORKERS": "1",
    })


def _past_setup() -> None:
    from app import changelog, crypto
    from app.db import init_engine, run_migrations, session_scope
    from app.models import Library, MediaServer

    run_migrations()
    init_engine()
    with session_scope() as db:
        changelog.note_fresh_install(db)  # before there's a server, or "What's new" opens over the page
        server = MediaServer(name="Test server", base_url="http://127.0.0.1:9", token=crypto.encrypt("token"))
        server.libraries.append(Library(remote_key="1", title="TV", enabled=True))
        db.add(server)


def main(data: Path, static: Path) -> None:
    _settings(data, static)
    sys.addaudithook(_stay_here)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    _past_setup()

    import uvicorn
    from fakeoidc import FakeProvider
    from fakeplex import FakePlex
    from faketofa import FakeTofa

    from app.main import app

    provider = FakeProvider("localhost")  # to a browser another site than 127.0.0.1, as a real one is
    provider.http.routes["GET", "/stop"] = lambda _req: threading.Thread(target=provider.http.__exit__).start() or (200, {})
    provider.http.__enter__()
    plex, tofa = FakePlex().__enter__(), FakeTofa(four_k=True).__enter__()

    sock = socket.create_server(("127.0.0.1", 0))

    class Server(uvicorn.Server):
        async def startup(self, sockets=None) -> None:
            await super().startup(sockets)
            print(f"READY http://127.0.0.1:{sock.getsockname()[1]} {provider.issuer} {plex.url} {tofa.url}", flush=True)

    # asyncio's own loop: uvloop opens connections without telling `_stay_here`
    server = Server(uvicorn.Config(app, access_log=False, proxy_headers=False, loop="asyncio"))

    def stop_with_the_tests() -> None:
        while os.read(0, 4096):  # not sys.stdin: Python can't shut down while a thread waits in it
            pass
        server.should_exit = True

    threading.Thread(target=stop_with_the_tests, daemon=True).start()
    server.run(sockets=[sock])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
