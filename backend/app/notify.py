"""Settings → Notifications: messages to Discord, Telegram, ntfy and the rest, through Apprise.

The services are one secret setting (their links hold tokens). Each event can be switched off. Messages go out on a
background thread after the caller's transaction is committed, so a slow service never holds up a sync or a sign-in.
Something that stopped working is sent once, and once more when it works again (`problem` / `fixed`).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from email.utils import parseaddr
from typing import Any
from urllib.parse import quote, urlsplit

from sqlalchemy.orm import Session

from . import addresses, settings_store
from .db import session_scope
from .models import Card, Episode, Show, utcnow

log = logging.getLogger("frametxt.notify")


def _without_link(record: logging.LogRecord) -> bool:
    """Apprise logs the whole link when it can't use one, with the token or password in it."""
    record.msg, record.args = re.sub(r"://.*", "://…", record.getMessage(), flags=re.DOTALL), ()
    return True


logging.getLogger("apprise").addFilter(_without_link)

TARGETS_KEY = "notify.targets"  # secret JSON list: {id, kind, name, fields}
STATUS_KEY = "notify.status"  # JSON {target id: {at, ok, error, title}}: the last message to each
EVENTS_KEY = "notify.events"  # JSON {event: bool}
LINK_KEY = "notify.link"  # the FrameTxt address links in messages open
OPEN_KEY = "notify.open"  # JSON {problem key: when it was sent}: problems waiting for their "fixed" message
READY_KEY = "notify.ready"  # JSON [card id]: laid out by a sync, not yet in a "ready to review" message
UPDATE_KEY = "notify.update_sent"  # the newest version a message was sent about

EVENTS: dict[str, bool] = {"ready": True, "broke": True, "new_browser": True, "replaced": False, "update": False}
MAX_TARGETS = 20
TIMEOUT = 15

# Tests set this to False so messages go out on the calling thread.
BACKGROUND = True


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    secret: bool = False
    placeholder: str = ""
    default: str = ""
    optional: bool = False
    address: bool = False  # where the secrets are sent: they're only kept while it stays the same


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    help: str
    fields: tuple[Field, ...]
    build: Callable[[dict[str, str]], str]
    where: Callable[[dict[str, str]], str] = field(default=lambda f: "")


class BadService(ValueError):
    """The fields don't make a service FrameTxt can send to; the message says what to fix."""


def _server(value: str, what: str) -> tuple[bool, str]:
    """'https://ntfy.example.com/x' → (True, 'ntfy.example.com/x'). A bare host is taken as https."""
    value = value.strip().rstrip("/")
    if not value:
        raise BadService(f"Fill in the {what}.")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(addresses.kept(value, None))
    except addresses.BadAddress as exc:
        raise BadService(str(exc)) from exc
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise BadService(f"The {what} should look like https://example.com.")
    return parts.scheme == "https", parts.netloc + parts.path


def _need(f: dict[str, str], key: str, label: str) -> str:
    value = (f.get(key) or "").strip()
    if not value:
        raise BadService(f"Fill in the {label}.")
    return value


def _webhook(prefix: str, label: str, shown: str) -> Callable[[dict[str, str]], str]:
    def build(f: dict[str, str]) -> str:
        url = _need(f, "url", f"{label} link")
        if not url.startswith(prefix):
            raise BadService(f"The {label} link should start with {shown}")
        return url

    return build


def _tail(value: str, n: int = 4) -> str:
    return f"…{value[-n:]}" if len(value) > n else value


def _discord_where(f: dict[str, str]) -> str:
    parts = (f.get("url") or "").rstrip("/").split("/")
    return f"webhook {_tail(parts[-2])}" if len(parts) >= 2 else ""


def _telegram(f: dict[str, str]) -> str:
    return f"tgram://{quote(_need(f, 'token', 'bot token'), safe=':')}/{quote(_need(f, 'chat', 'chat ID'), safe='-@')}"


def _pushover(f: dict[str, str]) -> str:
    return f"pover://{quote(_need(f, 'user', 'user key'), safe='')}@{quote(_need(f, 'token', 'app token'), safe='')}"


def _ntfy(f: dict[str, str]) -> str:
    https, host = _server(f.get("server") or "https://ntfy.sh", "server")
    topic = _need(f, "topic", "topic").strip("/")
    url = f"{'ntfys' if https else 'ntfy'}://{host}/{quote(topic, safe='')}"
    token = (f.get("token") or "").strip()
    return url + (f"?token={quote(token, safe='')}" if token else "")


def _ntfy_where(f: dict[str, str]) -> str:
    try:
        _, host = _server(addresses.without_login(f.get("server") or "https://ntfy.sh"), "server")
    except BadService:
        host = ""
    return f"{host}/{(f.get('topic') or '').strip('/')}"


def _gotify(f: dict[str, str]) -> str:
    https, host = _server(_need(f, "server", "server address"), "server address")
    return f"{'gotifys' if https else 'gotify'}://{host}/{quote(_need(f, 'token', 'app token'), safe='')}"


def _email(f: dict[str, str]) -> str:
    host = _need(f, "smtp", "mail server")
    port = (f.get("port") or "587").strip()
    if not port.isdigit():
        raise BadService("The port should be a number, like 587.")
    user = _need(f, "user", "username")
    password = _need(f, "password", "password")
    sender = (f.get("from") or user).strip()
    to = _need(f, "to", "address to send to")
    address = parseaddr(sender)[1]  # "FrameTxt <me@example.com>" is fine too
    if "@" not in to or not re.fullmatch(r"[^@\s]+@\w[\w-]*(\.\w[\w-]*)*", address):
        raise BadService("Use full email addresses, like you@example.com.")
    mode = "ssl" if port == "465" else "starttls"
    domain = address.split("@", 1)[1]
    return (
        f"mailtos://{quote(user, safe='')}:{quote(password, safe='')}@{domain}"
        f"?smtp={quote(host, safe='')}&port={port}&from={quote(sender, safe='')}&to={quote(to, safe='')}&mode={mode}"
    )


def _home_assistant(f: dict[str, str]) -> str:
    https, host = _server(_need(f, "server", "Home Assistant address"), "Home Assistant address")
    return f"{'hassios' if https else 'hassio'}://{host}/{quote(_need(f, 'token', 'access token'), safe='')}"


def _webhook_json(f: dict[str, str]) -> str:
    https, host = _server(_need(f, "url", "address"), "address")
    return f"{'jsons' if https else 'json'}://{host}"


def _apprise(f: dict[str, str]) -> str:
    url = _need(f, "url", "Apprise link")
    if "://" not in url:
        raise BadService("An Apprise link starts with the service's name, like discord:// or tgram://.")
    return url


def _host_of(key: str) -> Callable[[dict[str, str]], str]:
    def where(f: dict[str, str]) -> str:
        try:
            return _server(addresses.without_login(f.get(key) or ""), "")[1]
        except BadService:
            return ""

    return where


KINDS: dict[str, Kind] = {
    k.key: k
    for k in (
        Kind("discord", "Discord", "In Discord: the channel's settings → Integrations → Webhooks → New webhook → Copy webhook URL.",
             (Field("url", "Webhook link", secret=True, placeholder="https://discord.com/api/webhooks/…"),),
             _webhook("https://discord", "webhook", "https://discord.com/api/webhooks/"), _discord_where),
        Kind("telegram", "Telegram", "Make a bot with @BotFather for its token. Message the bot once, then find your chat ID with @userinfobot.",
             (Field("token", "Bot token", secret=True, placeholder="123456:ABC-def…"), Field("chat", "Chat ID", placeholder="987654321")),
             _telegram, lambda f: f"chat {f.get('chat', '')}"),
        Kind("pushover", "Pushover", "Your user key is on pushover.net after you sign in. Make an application there for its token.",
             (Field("user", "User key", secret=True), Field("token", "App token", secret=True)), _pushover, lambda f: "your devices"),
        Kind("ntfy", "ntfy", "Pick a topic name that's hard to guess, and subscribe to it in the ntfy app.",
             (Field("server", "Server", default="https://ntfy.sh", placeholder="https://ntfy.sh", address=True),
              Field("topic", "Topic", placeholder="frametxt-something-unique"),
              Field("token", "Access token", secret=True, optional=True, placeholder="Only if your server needs one")),
             _ntfy, _ntfy_where),
        Kind("gotify", "Gotify", "In Gotify: Apps → Create application, then copy its token.",
             (Field("server", "Server address", placeholder="https://gotify.example.com", address=True), Field("token", "App token", secret=True)),
             _gotify, _host_of("server")),
        Kind("email", "Email", "Gmail and most others need an app password here, not your normal one.",
             (Field("smtp", "Mail server", placeholder="smtp.gmail.com", address=True), Field("port", "Port", default="587", address=True),
              Field("user", "Username", placeholder="you@gmail.com"), Field("password", "Password", secret=True),
              Field("to", "Send to", placeholder="you@gmail.com"), Field("from", "From", optional=True, placeholder="The username")),
             _email, lambda f: f.get("to", "")),
        Kind("slack", "Slack", "In Slack: make an app with an incoming webhook for the channel, then copy the webhook URL.",
             (Field("url", "Webhook link", secret=True, placeholder="https://hooks.slack.com/services/…"),),
             _webhook("https://hooks.slack.com/", "webhook", "https://hooks.slack.com/"), lambda f: "webhook"),
        Kind("homeassistant", "Home Assistant", "In Home Assistant: your profile → Security → Long-lived access tokens → Create token.",
             (Field("server", "Home Assistant address", placeholder="http://192.168.1.5:8123", address=True), Field("token", "Access token", secret=True)),
             _home_assistant, _host_of("server")),
        Kind("webhook", "Webhook", "FrameTxt posts JSON with title, message and type to this address.",
             (Field("url", "Address", secret=True, placeholder="https://example.com/hooks/frametxt"),), _webhook_json,
             lambda f: _host_of("url")(f).split("/")[0]),  # the rest of the address is often what keeps it private
        Kind("apprise", "Other (Apprise link)", "Any of the 100+ services Apprise knows. Their links are listed at github.com/caronc/apprise/wiki.",
             (Field("url", "Apprise link", secret=True, placeholder="matrixs://…  or  signal://…"),),
             _apprise, lambda f: (f.get("url") or "").split("://", 1)[0] + "://"),
    )
}


def apprise_url(kind: str, fields: dict[str, str]) -> str:
    k = KINDS.get(kind)
    if k is None:
        raise BadService("Pick a service.")
    url = k.build({key: str(v) for key, v in fields.items()})
    import apprise  # imported here so start-up doesn't load every plugin

    if not apprise.Apprise().add(url):
        raise BadService("That doesn't look right. Check each field again.")
    return url


# -- stored settings ---------------------------------------------------------------------


def targets(db: Session) -> list[dict[str, Any]]:
    raw = settings_store.get(db, TARGETS_KEY)
    try:
        value = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [t for t in value if isinstance(t, dict) and t.get("kind") in KINDS and isinstance(t.get("fields"), dict)]


def secrets(db: Session) -> set[str]:
    """Every token and password in the services, also as it's written in a link."""
    found: set[str] = set()
    for t in targets(db):
        for f in KINDS[t["kind"]].fields:
            value = str(t["fields"].get(f.key) or "")
            found |= {value} if f.secret else addresses.passwords(value) if f.address else set()
    return found | {quote(value, safe="") for value in found}


def _save_targets(db: Session, items: list[dict[str, Any]]) -> None:
    settings_store.put(db, TARGETS_KEY, json.dumps(items), secret=True)


def _json(db: Session, key: str, default: Any) -> Any:
    raw = settings_store.get(db, key)
    try:
        return json.loads(raw) if raw else default
    except ValueError:
        return default


def events_on(db: Session) -> dict[str, bool]:
    saved = _json(db, EVENTS_KEY, {})
    return {k: bool(saved.get(k, default)) for k, default in EVENTS.items()}


def set_events(db: Session, change: dict[str, bool]) -> dict[str, bool]:
    now = events_on(db)
    now.update({k: bool(v) for k, v in change.items() if k in EVENTS})
    settings_store.put(db, EVENTS_KEY, json.dumps(now))
    return now


def link(db: Session) -> str:
    """Goes out in messages, so never with a login in it."""
    saved = settings_store.get(db, LINK_KEY) or settings_store.get(db, settings_store.WEBHOOK_BASE_KEY) or ""
    return addresses.without_login(saved).rstrip("/")


def statuses(db: Session) -> dict[str, dict]:
    return _json(db, STATUS_KEY, {})


def merge_fields(kind: str, new: dict[str, str], old: dict[str, str] | None) -> dict[str, str]:
    """A secret left blank in the form keeps what was saved, unless it would go to another address; other fields take
    the form's value or their default."""
    fields = KINDS[kind].fields
    out = {f.key: str(new.get(f.key) or "").strip() or f.default for f in fields}
    for f in fields:
        if f.address:
            try:
                out[f.key] = addresses.kept(out[f.key], str((old or {}).get(f.key) or ""))
            except addresses.BadAddress as exc:
                raise BadService(str(exc)) from exc
    if old and all(out[f.key].rstrip("/") == str(old.get(f.key) or "").rstrip("/") for f in fields if f.address):
        for f in fields:
            if f.secret:
                out[f.key] = out[f.key] or old.get(f.key, "")
    return out


def add_target(db: Session, kind: str, name: str, fields: dict[str, str]) -> dict[str, Any]:
    items = targets(db)
    if len(items) >= MAX_TARGETS:
        raise BadService(f"FrameTxt sends to {MAX_TARGETS} services at most.")
    if kind not in KINDS:
        raise BadService("Pick a service.")
    clean = merge_fields(kind, fields, None)
    apprise_url(kind, clean)
    item = {"id": uuid.uuid4().hex[:12], "kind": kind, "name": name.strip()[:60], "fields": clean}
    items.append(item)
    _save_targets(db, items)
    return item


def update_target(db: Session, target_id: str, name: str, fields: dict[str, str]) -> dict[str, Any]:
    items = targets(db)
    item = next((t for t in items if t["id"] == target_id), None)
    if item is None:
        raise KeyError(target_id)
    clean = merge_fields(item["kind"], fields, item["fields"])
    apprise_url(item["kind"], clean)
    item.update(name=name.strip()[:60], fields=clean)
    _save_targets(db, items)
    return item


def remove_target(db: Session, target_id: str) -> bool:
    items = targets(db)
    kept = [t for t in items if t["id"] != target_id]
    if len(kept) == len(items):
        return False
    _save_targets(db, kept)
    status = statuses(db)
    status.pop(target_id, None)
    settings_store.put(db, STATUS_KEY, json.dumps(status))
    return True


def public(item: dict[str, Any], status: dict | None) -> dict[str, Any]:
    """A service for the page: secrets left out (only whether each is set), and a login in an address hidden."""
    kind = KINDS[item["kind"]]
    shown = {f.key: "" if f.secret else item["fields"].get(f.key, "") for f in kind.fields}
    shown |= {f.key: addresses.shown(shown[f.key]) for f in kind.fields if f.address}
    has = {f.key: bool(item["fields"].get(f.key)) for f in kind.fields if f.secret}
    try:
        where = kind.where(item["fields"])
    except Exception:  # noqa: BLE001
        where = ""
    return {"id": item["id"], "kind": item["kind"], "label": kind.label, "name": item.get("name") or "", "where": where,
            "fields": shown, "has": has, "last": status}


def kinds_public() -> list[dict[str, Any]]:
    return [
        {"key": k.key, "label": k.label, "help": k.help,
         "fields": [{"key": f.key, "label": f.label, "secret": f.secret, "placeholder": f.placeholder, "default": f.default,
                     "optional": f.optional, "address": f.address} for f in k.fields]}
        for k in KINDS.values()
    ]


# -- sending -------------------------------------------------------------------------------


def deliver(url: str, title: str, body: str, tone: str = "info") -> str | None:
    """Send one message. Returns None when it went, or why it didn't. `tone`: info, success, warning or failure
    (services that can show it as a colour or icon do)."""
    import apprise

    a = apprise.Apprise(asset=apprise.AppriseAsset(app_id="FrameTxt", app_desc="FrameTxt"))
    if not a.add(url):
        return "The service's settings aren't valid any more."
    with apprise.LogCapture(level=apprise.logging.WARNING) as output:
        ok = a.notify(title=title, body=body, body_format=apprise.NotifyFormat.TEXT,
                      notify_type=tone if tone in ("info", "success", "warning", "failure") else "info")
    if ok:
        return None
    lines = [ln.strip() for ln in output.getvalue().splitlines() if ln.strip()]
    return _plain_error(lines[-1] if lines else "")


def _plain_error(line: str) -> str:
    low = line.lower()
    if "timed out" in low or "timeout" in low:
        return "The service didn't answer in time."
    if "401" in low or "403" in low or "unauthorized" in low or "forbidden" in low:
        return "The service turned the message down: check the token or link."
    if "404" in low:
        return "The service couldn't find that address, channel or topic."
    if "connection" in low or "resolve" in low or "unreachable" in low:
        return "Couldn't reach the service."
    return line[:200] or "The service didn't take the message."


def _record(target_id: str, title: str, error: str | None) -> None:
    with session_scope() as db:
        status = statuses(db)
        status[target_id] = {"at": utcnow().isoformat(timespec="seconds") + "Z", "ok": error is None, "error": error, "title": title}
        settings_store.put(db, STATUS_KEY, json.dumps(status))


def _send_all(items: list[tuple[str, str]], title: str, body: str, tone: str = "info") -> None:
    for target_id, url in items:
        try:
            error = deliver(url, title, body, tone)
        except Exception as exc:  # noqa: BLE001 - a broken service never breaks FrameTxt
            log.exception("Notification to %s crashed", target_id)
            error = f"{exc.__class__.__name__}: {exc}"
        if error:
            log.warning("Notification \"%s\" to %s didn't send: %s", title, target_id, error)
        else:
            log.info("Notification \"%s\" sent to %s", title, target_id)
        try:
            _record(target_id, title, error)
        except Exception:  # noqa: BLE001
            log.exception("Couldn't record the notification result")


def _compose(db: Session, body: str, page: str | None, link_label: str | None) -> str:
    base = link(db)
    if page is not None and base:
        return f"{body}\n\n{link_label or 'Open FrameTxt'}: {base}{page}"
    return body


def send(event: str, title: str, body: str, *, page: str | None = None, link_label: str | None = None,
         tone: str = "info", db: Session | None = None) -> int:
    """Send to every service when `event` is on. Returns how many services it went to."""
    def work(s: Session) -> tuple[list[tuple[str, str]], str]:
        if not events_on(s).get(event, False):
            return [], ""
        urls = []
        for t in targets(s):
            try:
                urls.append((t["id"], apprise_url(t["kind"], t["fields"])))
            except BadService as exc:
                log.warning("Notification service %s can't be used: %s", t["id"], exc)
        return urls, _compose(s, body, page, link_label)

    try:
        if db is not None:
            urls, text = work(db)
        else:
            with session_scope() as s:
                urls, text = work(s)
    except Exception:  # noqa: BLE001 - e.g. secret.key changed: never break the caller
        log.exception("Couldn't prepare the \"%s\" notification", event)
        return 0
    if not urls:
        return 0
    if BACKGROUND:
        threading.Thread(target=_send_all, args=(urls, title, text, tone), name="notify", daemon=True).start()
    else:
        _send_all(urls, title, text, tone)
    return len(urls)


def test(kind: str, fields: dict[str, str], db: Session) -> str | None:
    """Send a test message now (the caller has no transaction open while it waits). None when it went."""
    url = apprise_url(kind, fields)
    body = _compose(db, "This is a test from FrameTxt. Messages like this will come here.", "/settings/notifications",
                    "Open Notifications")
    db.commit()
    return deliver(url, "FrameTxt test", body)


# -- problems and their fixes ----------------------------------------------------------------

_open_lock = threading.Lock()


def problem(key: str, title: str, body: str, *, page: str = "/settings/health", link_label: str = "Open Health") -> bool:
    """Something stopped working. Sent once until `fixed(key)`. Returns True when a message was sent."""
    with _open_lock, session_scope() as db:
        open_ = _json(db, OPEN_KEY, {})
        if key in open_:
            return False
        if not events_on(db)["broke"] or not targets(db):
            return False
        open_[key] = utcnow().isoformat(timespec="seconds") + "Z"
        settings_store.put(db, OPEN_KEY, json.dumps(open_))
    send("broke", title, body, page=page, link_label=link_label, tone="failure")
    return True


def fixed(key: str, title: str, body: str, *, page: str = "/", link_label: str = "Open FrameTxt") -> bool:
    """It works again: sent only when a message about the problem was."""
    with _open_lock, session_scope() as db:
        open_ = _json(db, OPEN_KEY, {})
        if key not in open_:
            return False
        open_.pop(key)
        settings_store.put(db, OPEN_KEY, json.dumps(open_))
    send("broke", title, body, page=page, link_label=link_label, tone="success")
    return True


def health_changed(items: list[dict[str, Any]]) -> None:
    """After a Health check: a message for each new problem, and for each one that cleared."""
    for item in items:
        key = f"health.{item['key']}"
        if item["state"] == "problem":
            fix = item.get("fix") or {}
            page = f"/settings/{fix['page']}" if fix.get("page") else "/settings/health"
            problem(key, item.get("title") or f"{item['name']}: {item['text']}", item.get("body") or item["text"],
                    page=page, link_label=fix.get("label") or "Open Health")
        else:
            fixed(key, f"Fixed: {item['name']}", f"{item['name']} is working again: {item['text']}.",
                  page="/settings/health", link_label="Open Health")


# -- new cards ready to review ------------------------------------------------------------------

_ready_lock = threading.Lock()


def note_ready(card_id: int) -> None:
    """A card a sync queued has been laid out and waits in Review."""
    with _ready_lock, session_scope() as db:
        pending = _json(db, READY_KEY, [])
        if card_id not in pending:
            pending.append(card_id)
            settings_store.put(db, READY_KEY, json.dumps(pending[-2000:]))


def flush_ready(still_busy: Callable[[Session], bool]) -> int:
    """When the sync's layouts are all done: one message for the cards that are waiting. Returns how many."""
    with _ready_lock, session_scope() as db:
        if still_busy(db):
            return 0
        pending = _json(db, READY_KEY, [])
        if not pending:
            return 0
        settings_store.delete(db, READY_KEY)
        rows = db.query(Card, Episode, Show).join(Episode, Card.episode_id == Episode.id).join(Show, Episode.show_id == Show.id) \
            .filter(Card.id.in_(pending), Card.status == "needs_review").all()
        episodes = [(show.title, ep.season, ep.number) for _, ep, show in rows]
    if not episodes:
        return 0
    n = len(episodes)
    title = f"{n} new card{'s' if n != 1 else ''} to review"
    send("ready", title, f"{describe_episodes(episodes)} {'is' if n == 1 else 'are'} laid out and waiting.",
         page="/review", link_label="Open Review")
    return n


def describe_episodes(episodes: list[tuple[str, int | None, int | None]], most: int = 3) -> str:
    """[('Severance', 2, 7), ('Severance', 2, 8)] → 'Severance S02 E07–E08'. More than `most` shows are counted."""
    by_show: dict[str, list[tuple[int, int]]] = {}
    for show, season, number in episodes:
        by_show.setdefault(show, []).append((season or 0, number or 0))
    parts = []
    for show in sorted(by_show, key=lambda s: (-len(by_show[s]), s))[:most]:
        parts.append(f"{show} {_runs(sorted(set(by_show[show])))}")
    rest = len(by_show) - most
    if rest > 0:
        parts.append(f"{rest} more show{'s' if rest != 1 else ''}")
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _runs(eps: list[tuple[int, int]]) -> str:
    runs: list[list[tuple[int, int]]] = []
    for ep in eps:
        if runs and runs[-1][-1][0] == ep[0] and runs[-1][-1][1] + 1 == ep[1]:
            runs[-1].append(ep)
        else:
            runs.append([ep])
    out = []
    for run in runs:
        s, a, b = run[0][0], run[0][1], run[-1][1]
        out.append(f"S{s:02d} E{a:02d}" + (f"–E{b:02d}" if b != a else ""))
    return ", ".join(out)
