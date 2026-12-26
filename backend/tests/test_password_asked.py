"""Which routes ask for the FrameTxt password again. Someone let in by "Skip sign-in at home", or at a browser left
open, can use every other one.

A new route that changes something fails here until it's in one of the two lists below. It belongs in ASKS when it
changes the password, single sign-on, who skips sign-in or where a media server is, replaces the whole database, or gives out keys: call
`api_auth.confirm_password` in it. GET routes are in test_routes.py."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("argon2")

from fastapi.routing import iter_route_contexts  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

H = {"X-FrameTxt": "1"}
PASSWORD = "harbour-lights-42"

# Asks for the password. With what it needs to get that far, without the password.
ASKS = {
    "POST /api/auth/password": {"new": "another-harbour-43"},  # calls it `current`
    "PUT /api/auth/home": {"skip_at_home": False},
    "PUT /api/auth/oidc": {"name": "Pocket ID", "issuer": "https://id.example.com", "client_id": "k3Jx9vQ2",
                           "client_secret": "s", "address": "https://frametxt.example.com"},
    "POST /api/auth/oidc/disconnect": {},
    "POST /api/auth/oidc/link": {},
    "POST /api/data/backups/{name}/restore": {},
    "POST /api/data/start-over": {"confirm": "start over"},
    "POST /api/data/export": {},
    "PUT /api/servers/{server_id:int}/connection": {"base_url": "http://elsewhere.example"},
    "POST /api/servers/{server_id:int}/main": {"agreed": {"kept": 0, "there": 0, "to_send": 0, "deleted": 0, "left": 0, "added_at": "2026-01-01T00:00:00"}},
}

# Doesn't need to.
DOESNT = {line.strip() for line in """
    POST /api/auth/setup
    POST /api/auth/login
    POST /api/auth/logout
    DELETE /api/auth/sessions/{session_id}
    POST /api/auth/sessions/{session_id}/confirm
    POST /api/auth/sessions/sign-out-others
    POST /api/auth/oidc/start
    POST /api/auth/oidc/test

    POST /api/about/check-updates
    PUT /api/about/update-check
    POST /api/ai-models
    POST /api/ai-models/available
    POST /api/ai-models/test
    DELETE /api/ai-models/{model_id}
    PUT /api/ai-models/{model_id}
    POST /api/ai-models/{model_id}/default
    POST /api/ai-models/{model_id}/test
    PUT /api/aura
    POST /api/aura/check
    POST /api/aura/test
    POST /api/cards/{card_id}/apply
    POST /api/cards/{card_id}/approve
    POST /api/cards/{card_id}/check
    POST /api/cards/{card_id}/current
    POST /api/cards/{card_id}/draft
    POST /api/cards/{card_id}/pick
    POST /api/cards/{card_id}/restore
    POST /api/cards/{card_id}/style/promote
    POST /api/cards/{card_id}/unapprove
    POST /api/cards/{card_id}/versions
    POST /api/data/import
    POST /api/data/import/preview
    POST /api/data/restore-all
    POST /api/episodes/{episode_id}/layout
    POST /api/episodes/{episode_id}/stills/frame
    POST /api/episodes/{episode_id}/stills/frames
    POST /api/episodes/{episode_id}/stills/plex
    POST /api/episodes/{episode_id}/stills/tmdb
    POST /api/episodes/{episode_id}/stills/upload
    DELETE /api/fonts
    POST /api/fonts/upload
    POST /api/health/check
    PUT /api/kometa
    PUT /api/libraries
    POST /api/new-episodes/layout
    POST /api/plex/check
    POST /api/plex/manual
    POST /api/plex/pin
    POST /api/plex/servers/{machine_id}/connect
    POST /api/plex/webhook
    POST /api/queue/cancel
    POST /api/queue/clear
    POST /api/queue/pause
    POST /api/queue/resume
    POST /api/queue/retry
    POST /api/ready/send
    POST /api/servers/jellyfin/quick-connect
    POST /api/servers/jellyfin/quick-connect/finish
    POST /api/servers/webhook
    POST /api/servers/{kind}/api-key
    POST /api/servers/{kind}/check
    POST /api/servers/{kind}/password
    DELETE /api/servers/{server_id:int}
    POST /api/servers/{server_id:int}/keep
    PUT /api/servers/{server_id:int}
    POST /api/servers/adding/{adding}
    DELETE /api/servers/adding/{adding}
    PUT /api/servers/{server_id:int}/match
    POST /api/servers/{server_id:int}/test
    POST /api/servers/{server_id:int}/main/preview
    POST /api/servers/finish/{item}/dismiss
    POST /api/servers/{server_id:int}/send
    PUT /api/settings/display
    PUT /api/settings/local-thumbs
    POST /api/settings/local-thumbs/remove
    POST /api/settings/local-thumbs/save
    PUT /api/settings/media
    POST /api/settings/media/detect
    PUT /api/settings/notifications
    POST /api/settings/notifications/services
    DELETE /api/settings/notifications/services/{service_id}
    PUT /api/settings/notifications/services/{service_id}
    POST /api/settings/notifications/test
    PUT /api/settings/placement
    PUT /api/settings/plex-webhook
    POST /api/settings/plex-webhook/new-code
    PUT /api/settings/schedules
    PUT /api/settings/stills
    DELETE /api/settings/title-style
    PUT /api/settings/title-style
    POST /api/settings/title-style/cards
    POST /api/settings/title-style/sample
    DELETE /api/settings/tmdb
    PUT /api/settings/tmdb
    POST /api/shows/bulk
    POST /api/shows/bulk/count
    POST /api/shows/{show_id}/apply
    POST /api/shows/{show_id}/approve
    PUT /api/shows/{show_id}/aura
    POST /api/shows/{show_id}/layout
    POST /api/shows/{show_id}/restore
    PUT /api/shows/{show_id}/skip
    DELETE /api/shows/{show_id}/style
    PUT /api/shows/{show_id}/style
    POST /api/shows/{show_id}/style/label-icon
    POST /api/shows/{show_id}/style/match
    POST /api/shows/{show_id}/style/preview
    DELETE /api/stills/{still_id}
    POST /api/storage/backups
    POST /api/storage/free
    POST /api/sync
    POST /api/whats-new/seen
""".splitlines() if line.strip()}


def changing_routes():
    """Every route that isn't only for reading, as "POST /api/sync"."""
    import app.main as main

    return {f"{method} {route.path}" for route in iter_route_contexts(main.app.routes)
            for method in (route.methods or ()) if method not in main.SAFE}


def test_every_route_that_changes_something_says_whether_it_asks_for_the_password():
    listed, routes = ASKS.keys() | DOESNT, changing_routes()
    assert sorted(routes - listed) == [], "New: put these in ASKS or DOESNT in this file"
    assert sorted(listed - routes) == [], "Gone: take these out of ASKS or DOESNT"
    assert not ASKS.keys() & DOESNT


@pytest.mark.parametrize("route", ASKS)
def test_the_ones_that_ask_refuse_a_wrong_password(route):
    import app.main as main
    from app import auth

    auth.reset_limits()
    with TestClient(main.app, headers=H) as c:
        c.post("/api/auth/setup", json={"username": "dexter", "password": PASSWORD})
        backup = c.post("/api/storage/backups").json()["made"]["name"]
        method, path = route.replace("{name}", backup).replace("{server_id:int}", "1").split(" ")
        field = "current" if path == "/api/auth/password" else "password"

        missing = c.request(method, path, json=ASKS[route])
        assert missing.status_code == 422 and [e["loc"][-1] for e in missing.json()["detail"]] == [field]
        wrong = c.request(method, path, json={**ASKS[route], field: "not-my-password"})
        assert wrong.status_code == 403 and wrong.json()["detail"] == "Your current password isn't right."
    auth.reset_limits()
