"""plex.tv: PIN sign-in and finding the user's servers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import requests

from . import PRODUCT, base_headers
from .client import PlexClient, PlexError

PLEX_TV = "https://plex.tv"
AUTH_APP = "https://app.plex.tv/auth#?"


@dataclass(frozen=True)
class Pin:
    id: int
    code: str
    auth_url: str


@dataclass(frozen=True)
class Connection:
    uri: str
    local: bool
    relay: bool


@dataclass(frozen=True)
class ServerResource:
    name: str
    machine_id: str
    access_token: str | None
    owned: bool
    version: str | None
    connections: list[Connection] = field(default_factory=list)


class PlexAccount:
    def __init__(self, client_id: str, timeout: float = 15.0, base: str = PLEX_TV) -> None:
        self.client_id = client_id
        self.timeout = timeout
        self.base = base.rstrip("/")

    def _request(self, method: str, path: str, token: str | None = None, **kwargs) -> Any:
        try:
            resp = requests.request(
                method, f"{self.base}{path}", headers=base_headers(self.client_id, token), timeout=self.timeout, **kwargs
            )
        except requests.RequestException as exc:
            raise PlexError(f"Can't reach plex.tv: {exc.__class__.__name__}", kind="unreachable") from exc
        if resp.status_code == 401:
            raise PlexError("plex.tv refused the sign-in (401)", status=401, kind="unauthorized")
        if resp.status_code == 404:
            raise PlexError("plex.tv doesn't know that sign-in code (it may have expired)", status=404, kind="not_found")
        if resp.status_code >= 400:
            raise PlexError(f"plex.tv returned {resp.status_code}", status=resp.status_code)
        return resp.json()

    # -- PIN sign-in ---------------------------------------------------------

    def create_pin(self) -> Pin:
        data = self._request("POST", "/api/v2/pins", params={"strong": "true"})
        query = urlencode({"clientID": self.client_id, "code": data["code"], "context[device][product]": PRODUCT})
        return Pin(id=int(data["id"]), code=data["code"], auth_url=AUTH_APP + query)

    def check_pin(self, pin_id: int) -> str | None:
        """The account token once the user has approved the sign-in, else None."""
        data = self._request("GET", f"/api/v2/pins/{pin_id}")
        return data.get("authToken") or None

    # -- servers -------------------------------------------------------------

    def servers(self, account_token: str) -> list[ServerResource]:
        data = self._request(
            "GET", "/api/v2/resources", token=account_token, params={"includeHttps": 1, "includeRelay": 1}
        )
        out: list[ServerResource] = []
        for r in data or []:
            if "server" not in (r.get("provides") or "").split(","):
                continue
            conns = [
                Connection(uri=c["uri"], local=bool(c.get("local")), relay=bool(c.get("relay")))
                for c in r.get("connections") or []
                if c.get("uri")
            ]
            # Plain-HTTP twins of local connections: plex.direct names can fail on
            # routers that block DNS rebinding, but the LAN address still works.
            for c in r.get("connections") or []:
                if c.get("local") and not c.get("relay") and c.get("address") and c.get("port"):
                    plain = f"http://{c['address']}:{c['port']}"
                    if all(x.uri != plain for x in conns):
                        conns.append(Connection(uri=plain, local=True, relay=False))
            out.append(
                ServerResource(
                    name=r.get("name") or "Plex",
                    machine_id=r.get("clientIdentifier") or "",
                    access_token=r.get("accessToken"),
                    owned=bool(r.get("owned")),
                    version=r.get("productVersion"),
                    connections=conns,
                )
            )
        return out


def ordered_connections(server: ServerResource) -> list[Connection]:
    """Local first, then remote, relay last (relay is slow and size-limited)."""
    return sorted(server.connections, key=lambda c: (c.relay, not c.local, c.uri.startswith("http://")))


def find_working_connection(
    server: ServerResource, token: str, client_id: str, timeout: float = 4.0
) -> tuple[str, str | None] | None:
    """Try each connection and return (uri, version) for the first that answers as this server."""
    for conn in ordered_connections(server):
        client = PlexClient(conn.uri, token, client_id, timeout=timeout)
        try:
            ident = client.identity(timeout=timeout)
        except PlexError:
            continue
        if not server.machine_id or ident.machine_id == server.machine_id:
            return conn.uri, ident.version
    return None
