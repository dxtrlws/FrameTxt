"""Settings → Notifications: services, events, and the messages FrameTxt sends (notify.py). Nothing leaves the test:
conftest's `notifications_stay_here` collects every message."""

import json

import pytest

from app import notify, settings_store
from app.db import session_scope
from app.models import Card, Episode, Job, Library, MediaServer, Show


@pytest.fixture
def db():
    from app.db import init_engine, run_migrations

    run_migrations()
    init_engine()
    with session_scope() as s:
        yield s


@pytest.fixture
def client():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    import app.main as main

    with TestClient(main.app) as c:
        yield c


def _ntfy(db, **events):
    notify.add_target(db, "ntfy", "Phone", {"topic": "frametxt-test"})
    if events:
        notify.set_events(db, events)
    settings_store.put(db, notify.LINK_KEY, "http://192.168.1.10:8789")
    db.commit()


def test_each_service_makes_an_apprise_link():
    cases = {
        "discord": ({"url": "https://discord.com/api/webhooks/1318/abcDEF"}, "https://discord.com/api/webhooks/1318/abcDEF"),
        "telegram": ({"token": "123456:ABC-def", "chat": "987654"}, "tgram://123456:ABC-def/987654"),
        "pushover": ({"user": "uQiRzpo4DXghDmr9QzzfQu27cmVRsG", "token": "azGDORePK8gMaC0QOYAMyEEuzJnyUi"},
                     "pover://uQiRzpo4DXghDmr9QzzfQu27cmVRsG@azGDORePK8gMaC0QOYAMyEEuzJnyUi"),
        "ntfy": ({"server": "https://ntfy.sh", "topic": "frametxt-den", "token": "tk_abc"}, "ntfys://ntfy.sh/frametxt-den?token=tk_abc"),
        "gotify": ({"server": "http://192.168.1.5:8070", "token": "AbCdEf123"}, "gotify://192.168.1.5:8070/AbCdEf123"),
        "homeassistant": ({"server": "ha.example.com", "token": "tok"}, "hassios://ha.example.com/tok"),
        "webhook": ({"url": "http://192.168.1.5:5678/webhook/abc"}, "json://192.168.1.5:5678/webhook/abc"),
        "slack": ({"url": "https://hooks.slack.com/services/T000/B000/XXXX"}, "https://hooks.slack.com/services/T000/B000/XXXX"),
        "apprise": ({"url": "tgram://123456:ABC-def/987654"}, "tgram://123456:ABC-def/987654"),
    }
    for kind, (fields, url) in cases.items():
        assert notify.apprise_url(kind, notify.merge_fields(kind, fields, None)) == url, kind
    email = notify.apprise_url("email", notify.merge_fields("email", {
        "smtp": "smtp.gmail.com", "user": "me@gmail.com", "password": "app pass", "to": "me@gmail.com"}, None))
    assert email.startswith("mailtos://me%40gmail.com:app%20pass@gmail.com?smtp=smtp.gmail.com&port=587")
    assert "mode=starttls" in email


def test_bad_services_say_what_to_fix():
    with pytest.raises(notify.BadService, match="Fill in the topic"):
        notify.apprise_url("ntfy", {"server": "https://ntfy.sh", "topic": ""})
    with pytest.raises(notify.BadService, match="should start with https://discord.com/api/webhooks/"):
        notify.apprise_url("discord", {"url": "https://example.com/hook"})
    with pytest.raises(notify.BadService, match="full email addresses"):
        notify.apprise_url("email", {"smtp": "smtp.x.com", "port": "587", "user": "me", "password": "p", "to": "me"})
    with pytest.raises(notify.BadService, match="Pick a service"):
        notify.apprise_url("carrier-pigeon", {})


def test_secrets_stay_hidden_and_blank_keeps_them(db):
    item = notify.add_target(db, "telegram", "Me", {"token": "123456:ABC-def", "chat": "987654"})
    shown = notify.public(item, None)
    assert shown["fields"] == {"token": "", "chat": "987654"}
    assert shown["has"] == {"token": True}
    assert shown["where"] == "chat 987654"
    # Saved encrypted, not as plain text.
    from app.models import Setting

    row = db.get(Setting, notify.TARGETS_KEY)
    assert row.encrypted and "ABC-def" not in row.value
    # Editing with the secret left blank keeps it.
    notify.update_target(db, item["id"], "Me", {"token": "", "chat": "111"})
    saved = notify.targets(db)[0]["fields"]
    assert saved == {"token": "123456:ABC-def", "chat": "111"}
    assert notify.remove_target(db, item["id"]) and notify.targets(db) == []


def test_messages_only_for_events_that_are_on(db, notifications_stay_here):
    sent = notifications_stay_here
    assert notify.send("ready", "x", "y") == 0  # no services yet
    _ntfy(db, update=False)
    assert notify.send("update", "FrameTxt 2.0 is out", "…") == 0
    assert notify.send("ready", "6 new cards to review", "Severance S02 E07 is laid out.", page="/review",
                       link_label="Open Review") == 1
    url, title, body = sent[-1]
    assert url == "ntfys://ntfy.sh/frametxt-test"
    assert title == "6 new cards to review"
    assert body == "Severance S02 E07 is laid out.\n\nOpen Review: http://192.168.1.10:8789/review"
    status = notify.statuses(db)
    assert next(iter(status.values()))["ok"] is True


def test_a_failed_send_is_kept_for_the_page(db, monkeypatch):
    _ntfy(db)
    monkeypatch.setattr(notify, "deliver", lambda *a: "Couldn't reach the service.")
    notify.send("ready", "x", "y")
    with session_scope() as s:
        last = next(iter(notify.statuses(s).values()))
    assert last["ok"] is False and last["error"] == "Couldn't reach the service." and last["title"] == "x"


def test_a_problem_is_sent_once_then_once_more_when_fixed(db, notifications_stay_here):
    sent = notifications_stay_here
    assert not notify.fixed("sync", "works", "…")  # nothing was broken
    _ntfy(db)
    assert notify.problem("sync", "The sync didn't finish", "Couldn't reach Plex.")
    assert not notify.problem("sync", "The sync didn't finish", "Couldn't reach Plex.")
    assert notify.fixed("sync", "The sync works again", "…")
    assert not notify.fixed("sync", "The sync works again", "…")
    assert [t for _, t, _ in sent] == ["The sync didn't finish", "The sync works again"]
    assert "Open Health: http://192.168.1.10:8789/settings/health" in sent[0][2]


def test_health_problems_and_their_fixes(db, notifications_stay_here):
    sent = notifications_stay_here
    _ntfy(db)
    disk = {"key": "disk", "name": "Disk space", "state": "problem", "text": "0.6 GB free", "title": "The disk is almost full",
            "body": "Only 0.6 GB is left.", "fix": {"label": "Open Storage and backups", "page": "storage"}}
    notify.health_changed([disk, {"key": "tmdb", "name": "TMDB", "state": "ok", "text": "Answering"}])
    notify.health_changed([disk])
    notify.health_changed([{**disk, "state": "ok", "text": "40 GB free"}])
    assert [t for _, t, _ in sent] == ["The disk is almost full", "Fixed: Disk space"]
    assert "Open Storage and backups: http://192.168.1.10:8789/settings/storage" in sent[0][2]


def test_sync_failure_and_recovery_send_messages(db, notifications_stay_here):
    from app import sync

    sent = notifications_stay_here
    _ntfy(db)
    job = Job(type="sync", status="running")
    db.add(job)
    db.commit()
    sync._fail(job.id, "Couldn't reach Plex at 192.168.1.20:32400", "unreachable")
    assert sent[-1][1] == "The sync didn't finish"
    assert sent[-1][2].startswith("Couldn't reach Plex at 192.168.1.20:32400. FrameTxt tries again at the next sync.")


def test_describe_episodes():
    eps = [("Severance", 2, 7), ("Severance", 2, 8), ("Severance", 2, 9), ("Severance", 2, 10), ("The Bear", 4, 1), ("The Bear", 4, 2)]
    assert notify.describe_episodes(eps) == "Severance S02 E07–E10 and The Bear S04 E01–E02"
    assert notify.describe_episodes([("Andor", 1, 3), ("Andor", 1, 5)]) == "Andor S01 E03, S01 E05"
    many = [(f"Show {i}", 1, 1) for i in range(5)]
    assert notify.describe_episodes(many) == "Show 0 S01 E01, Show 1 S01 E01, Show 2 S01 E01 and 2 more shows"


def _episodes(db, n):
    server = MediaServer(server_uid="n", name="Plex", base_url="http://plex:32400", token="t")
    db.add(server)
    db.flush()
    lib = Library(server_id=server.id, remote_key="1", title="TV")
    db.add(lib)
    db.flush()
    show = Show(library_id=lib.id, remote_id="s1", title="Severance")
    db.add(show)
    db.flush()
    cards = []
    for i in range(n):
        ep = Episode(show_id=show.id, remote_id=f"e{i}", season=2, number=7 + i, title=f"Episode {i}")
        db.add(ep)
        db.flush()
        card = Card(episode_id=ep.id, status="needs_review")
        db.add(card)
        db.flush()
        cards.append(card.id)
    db.commit()
    return cards


def test_new_cards_wait_for_the_whole_sync_then_one_message(db, notifications_stay_here):
    sent = notifications_stay_here
    _ntfy(db)
    cards = _episodes(db, 3)
    for c in cards:
        notify.note_ready(c)
    assert notify.flush_ready(lambda s: True) == 0  # layouts still running
    assert sent == []
    assert notify.flush_ready(lambda s: False) == 3
    assert sent[-1][1] == "3 new cards to review"
    assert sent[-1][2].startswith("Severance S02 E07–E09 are laid out and waiting.")
    assert notify.flush_ready(lambda s: False) == 0  # sent once
    with session_scope() as s:
        assert settings_store.get(s, notify.READY_KEY) is None


def test_the_worker_sends_the_message_after_the_last_sync_layout(db, notifications_stay_here, monkeypatch):
    from app import worker

    sent = notifications_stay_here
    _ntfy(db)
    cards = _episodes(db, 2)
    monkeypatch.setattr(worker, "run_card", lambda card_id, **kw: None)
    for c in cards:
        db.add(Job(type="layout", card_id=c, status="queued", message=worker._options(False, None, auto=True)))
    db.commit()
    assert worker.process_one()
    assert sent == []  # one layout is still queued
    assert worker.process_one()
    assert [t for _, t, _ in sent] == ["2 new cards to review"]


def test_the_api(client, notifications_stay_here):
    sent = notifications_stay_here
    page = client.get("/api/settings/notifications").json()
    assert page["services"] == [] and page["events"]["ready"] is True and page["events"]["update"] is False
    assert {k["key"] for k in page["kinds"]} >= {"discord", "telegram", "ntfy", "email", "apprise"}

    bad = client.post("/api/settings/notifications/services", json={"kind": "ntfy", "fields": {"topic": ""}})
    assert bad.status_code == 400 and "topic" in bad.json()["detail"]

    test = client.post("/api/settings/notifications/test", json={"kind": "ntfy", "fields": {"topic": "frametxt-x"}})
    assert test.json() == {"ok": True, "error": None}
    assert sent[-1][1] == "FrameTxt test"

    page = client.post("/api/settings/notifications/services",
                       json={"kind": "telegram", "name": "Me", "fields": {"token": "123456:ABC-def", "chat": "987654"}}).json()
    (svc,) = page["services"]
    assert page["link"] == "http://testserver"  # the first service saves the page's address for links
    assert svc["label"] == "Telegram" and svc["fields"]["token"] == "" and svc["has"]["token"]

    # A test for the saved one, with the secret left blank, uses the saved token and is shown on the page.
    client.post("/api/settings/notifications/test", json={"kind": "telegram", "id": svc["id"], "fields": {"token": "", "chat": "987654"}})
    assert sent[-1][0] == "tgram://123456:ABC-def/987654"
    page = client.get("/api/settings/notifications").json()
    assert page["services"][0]["last"]["title"] == "FrameTxt test"

    page = client.put("/api/settings/notifications", json={"events": {"update": True, "nope": True}, "link": "http://frametxt.lan:8789/"}).json()
    assert page["events"]["update"] is True and "nope" not in page["events"]
    assert page["link"] == "http://frametxt.lan:8789"
    assert client.put("/api/settings/notifications", json={"link": "frametxt.lan"}).status_code == 400

    page = client.delete(f"/api/settings/notifications/services/{svc['id']}").json()
    assert page["services"] == []
    assert client.delete(f"/api/settings/notifications/services/{svc['id']}").status_code == 404


def test_the_update_message_goes_once_per_version(db, notifications_stay_here, monkeypatch):
    from app import updates

    sent = notifications_stay_here
    _ntfy(db, update=True)
    found = {"latest": "99.0.0", "url": "https://github.com/x", "notes": [
        {"title": "New", "items": ["**Notifications.** Messages to your phone.", "**Faster sync.** Much."]}]}
    monkeypatch.setattr(updates, "fetch_latest", lambda: dict(found))
    updates.check_now()
    updates.check_now()
    assert [t for _, t, _ in sent] == ["FrameTxt 99.0.0 is out"]
    assert "New: Notifications; Faster sync." in sent[0][2]
    with session_scope() as s:
        assert json.loads(settings_store.get(s, updates.LAST_KEY))["latest"] == "99.0.0"
