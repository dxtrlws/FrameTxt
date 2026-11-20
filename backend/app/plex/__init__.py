"""Talking to Plex: plex.tv sign-in (account.py), the media server API (client.py),
and turning Plex's JSON into plain records (parse.py).

FrameTxt calls Plex's HTTP API directly with `requests` instead of python-plexapi:
one paged request per library returns every show or every episode, which keeps a
full sync to a handful of calls even for very large libraries.
"""

from .. import __version__

PRODUCT = "FrameTxt"


def base_headers(client_id: str, token: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "X-Plex-Product": PRODUCT,
        "X-Plex-Version": __version__,
        "X-Plex-Client-Identifier": client_id,
        "X-Plex-Device-Name": PRODUCT,
        "X-Plex-Platform": "Docker",
    }
    if token:
        headers["X-Plex-Token"] = token
    return headers
