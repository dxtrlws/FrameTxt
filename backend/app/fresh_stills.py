"""Fresh TMDB stills for a whole show: puts TMDB's stills on its cards.

A new still on TMDB is used, even if another source's scores higher. With nothing new, a card on a TMDB still is left
completely alone, and one on another source's still gets the best TMDB still there is. Cards changed by hand, artists' cards
and skipped seasons are left alone. A changed card waits in Review, also when the old one was sent.

The text keeps off faces, unless they fill every still. With a chosen spot it stays there, on a TMDB still with room; when
none has it, the card stays as it is, marked "Pick a still" (`PICK`, a flag on its version). Lay out, Lay out all again and
the editor don't come here.

Every card has a job of its own (`Job.run_id`), because only the job finds out whether the card changes. Until then the card
is "queued", and `Job.was` is the status it goes back to: whatever changes a card's status meanwhile goes through `status` and
`set_status`. A run is an event of the show, and its details count the jobs. When TMDB doesn't answer, the card is left alone
and its job fails: that isn't "nothing new", and what was found by then is still new the next time (`Still.tmdb_new`)."""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import replace
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import addresses, aura, events, follow_style, pipeline, stills, worker
from .db import session_scope, write_alone
from .imaging import zones
from .models import Card, CardVersion, Episode, Event, Job, Show, Still
from .servers.base import ServerError
from .titles import waiting_ids

log = logging.getLogger("frametxt.fresh_stills")

ACTION = "fresh_stills"  # the run's event
PICK = "pick_a_still"
# How a card's job went. "changed" and "made" (its first card) are new versions; "by_hand" and the like were skipped after all.
MADE = ("changed", "made")


# -- starting one ------------------------------------------------------------------


def _by_hand(db: Session, show_id: int) -> set[int]:
    """The episodes whose card is someone's own work: changed by hand, or on a still they uploaded (not one this put there,
    because TMDB has the same picture)."""
    put_here = Still.on_tmdb.is_(True) & (CardVersion.safe_zones["still_source"].as_string() == "tmdb")
    uploaded = (
        select(Card.episode_id).join(CardVersion, CardVersion.id == Card.current_version_id).join(Still, Still.id == CardVersion.still_id)
        .join(Episode, Episode.id == Card.episode_id).where(Episode.show_id == show_id, Still.source == "upload", ~func.coalesce(put_here, False))
    )
    return follow_style.changed_by_hand(db, [show_id]) | set(db.scalars(uploaded))


def _split(db: Session, show: Show, season: int | None) -> tuple[list[Episode], Counter]:
    """The episodes to look at, and how many are skipped, by reason (`worker._layout_skip`'s, or "by_hand")."""
    eps = [e for e in show.episodes if season is None or e.season == season]
    waiting, cover, by_hand = waiting_ids(db, eps), aura.Cover.of(db, eps), _by_hand(db, show.id)
    todo, skipped = [], Counter()
    for ep in eps:
        why = worker._layout_skip(ep, True, waiting, cover) or ("by_hand" if ep.id in by_hand else None)
        if why:
            skipped[why] += 1
        else:
            todo.append(ep)
    return todo, skipped


def count(db: Session, show: Show, season: int | None = None) -> tuple[int, int]:
    """How many episodes it would look at, and how many cards changed by hand it leaves alone."""
    todo, skipped = _split(db, show, season)
    return len(todo), skipped["by_hand"]


def start(db: Session, show: Show, season: int | None = None) -> dict[str, Any]:
    """Queue every episode it's for. Call `write_alone` first, so two requests at once don't queue them twice."""
    todo, skipped = _split(db, show, season)
    run = events.log(db, "show", ACTION, show.id, season=season, skipped_first=dict(skipped), left=len(todo))
    for ep in todo:
        card = ep.card
        if card is None:
            card = Card(episode_id=ep.id, status="none")
            db.add(card)
            db.flush()
        db.add(Job(type="layout", card_id=card.id, status="queued", run_id=run.id, was=card.status, details={}))
        card.status = "queued"
    db.flush()
    _tally(db, run)
    if todo:
        worker.wake()
    return {"queued": len(todo), "fresh_stills": _out(run.id, run.details)}


# -- counting ----------------------------------------------------------------------


def _counted(db: Session, run: Event) -> dict[str, Any]:
    jobs = list(db.scalars(select(Job).where(Job.run_id == run.id)))
    how = Counter(j.details["outcome"] for j in jobs if j.details.get("outcome"))
    late = {k: n for k, n in how.items() if k not in (*MADE, "same", "failed", "cancelled")}  # skipped when their turn came
    return {
        "left": sum(j.status in ("queued", "running") for j in jobs),
        **{k: how[k] for k in (*MADE, "same", "failed", "cancelled")},
        "skipped": dict(Counter(run.details["skipped_first"]) + Counter(late)),
        "needs_still": sum(bool(j.details.get("needs_still")) for j in jobs),
        "unknown_show": any(j.details.get("unknown_show") for j in jobs),
        "retry": any(j.status == "failed" and (j.message or "") not in worker.NO_RETRY_KINDS for j in jobs),  # on the Queue page
        "why": next((j.details["why"] for j in jobs if j.details.get("why")), None),
    }


def _tally(db: Session, run: Event | None) -> None:
    """Bring the run's counts up to date. In a transaction nobody else can write in."""
    if run is not None:
        db.flush()
        run.details = {**run.details, **_counted(db, run)}


def recount(db: Session, runs: set[int | None]) -> None:
    """Failed jobs of these runs were taken off the Queue page. In a transaction nobody else can write in."""
    for run_id in runs - {None}:
        _tally(db, db.get(Event, run_id))


def _out(run_id: int, details: dict[str, Any]) -> dict[str, Any]:
    keys = ("left", *MADE, "same", "failed", "cancelled", "skipped", "needs_still", "unknown_show", "retry", "why")
    return {"id": run_id, **{k: details.get(k) for k in keys}}


def latest(db: Session, show: Show) -> dict[str, Any] | None:
    """The show's last run, for its page."""
    stmt = select(Event).where(Event.entity_type == "show", Event.entity_id == show.id, Event.action == ACTION)
    run = db.scalars(stmt.order_by(Event.id.desc()).limit(1)).first()
    if run is None:
        return None
    return _out(run.id, up_to_date(db, run))


def up_to_date(db: Session, run: Event) -> dict[str, Any]:
    """The run's details, counted again while it's busy: a card that was deleted takes its job along, and nobody says so."""
    return {**run.details, **_counted(db, run)} if run.details.get("left") else run.details


# -- the end of a job --------------------------------------------------------------


def _put_back(card: Card, job: Job) -> None:
    """The card as it was before the job, unless someone changed it at the very moment it was queued (`run` notes that too)."""
    if job.details.get("restyle"):
        card.redo_after = True  # the default title style changed meanwhile, and this job didn't bring it
    if card.status in ("queued", "generating"):
        card.status = job.was if card.current_version_id is not None else "none"


def _note(job: Job, outcome: str, **more: Any) -> None:
    job.details = {**job.details, "outcome": outcome, **more}


def _had_its_turn(db: Session, card: Card) -> None:
    db.execute(update(Still).where(Still.episode_id == card.episode_id, Still.tmdb_new.is_(True)).values(tmdb_new=False))


def _leave(job_id: int, outcome: str, *, mark: bool = False, unmark: bool = False, **more: Any) -> None:
    """The card stays as it is. `mark`: no TMDB still has room for its text, so someone should pick one.
    `unmark`: it has room after all, say since the show's spot changed."""
    with session_scope() as db:
        write_alone(db)
        job = db.get(Job, job_id)
        if job is None:
            return  # the episode was deleted meanwhile
        card = db.get(Card, job.card_id)
        version = db.get(CardVersion, card.current_version_id) if card.current_version_id else None
        if mark and version is not None and PICK not in version.flags:
            version.flags = sorted({*version.flags, PICK})
        if unmark and version is not None:
            version.flags = [f for f in version.flags if f != PICK]
        _put_back(card, job)
        if outcome == "same":
            _had_its_turn(db, card)
        _note(job, outcome, **more, needs_still=outcome == "same" and version is not None and PICK in version.flags)


def finished(db: Session, job: Job, error: str | None = None) -> bool:
    """The job is done, or failed. True when a failed one left the card as it was, False when there's no card yet to go
    back to. In a transaction nobody else can write in."""
    card = db.get(Card, job.card_id) if job.card_id else None
    kept = False
    if error:
        if not job.details.get("outcome"):
            _note(job, "failed", why=addresses.hide(error))
        if card is not None and card.current_version_id is not None:
            _put_back(card, job)
            kept = True
    _tally(db, db.get(Event, job.run_id))
    return kept


def cancelled(db: Session, job: Job) -> None:
    card = db.get(Card, job.card_id) if job.card_id else None
    if card is not None and card.status == "queued":
        _put_back(card, job)
        card.redo_after = False  # as for any layout that's cancelled
    if not job.details.get("outcome"):  # else it was done right before a restart
        _note(job, "cancelled")
    _tally(db, db.get(Event, job.run_id))


def again(db: Session, job: Job) -> bool:
    """Retry on the Queue page: the job starts over. False when the card is busy with something else."""
    card = db.get(Card, job.card_id) if job.card_id else None
    if card is None or card.status in worker.BUSY_STATUSES:
        return False
    job.details, job.was, job.then_lay_out = {}, card.status, False
    job.status, job.error, job.message, job.finished_at = "queued", None, None, None
    card.status = "queued"
    _tally(db, db.get(Event, job.run_id))
    return True


def was(db: Session) -> dict[int, str]:
    """What the cards in the queue for this were before, and go back to when nothing changes."""
    return {j.card_id: j.was for j in db.scalars(_waiting()) if j.card_id is not None}


def _waiting(card: Card | None = None):
    stmt = select(Job).where(Job.run_id.is_not(None), Job.status.in_(("queued", "running")))
    return stmt if card is None else stmt.where(Job.card_id == card.id)


def status(db: Session, card: Card) -> str:
    """The card's status, or the one it goes back to while it waits for this."""
    job = db.scalars(_waiting(card)).first() if card.status in ("queued", "generating") else None
    return job.was if job is not None else card.status


def set_status(db: Session, card: Card, value: str) -> None:
    job = db.scalars(_waiting(card)).first() if card.status in ("queued", "generating") else None
    if job is not None:
        job.was = value
    else:
        card.status = value


def lay_out_after(db: Session, card: Card) -> bool:
    """An ordinary layout is asked for while the card waits: it's done after this. False when the card doesn't wait."""
    waiting = _waiting(card).with_only_columns(Job.id)  # looked at as it's written, or the job could end in between
    return db.execute(update(Job).where(Job.id.in_(waiting)).values(then_lay_out=True)).rowcount > 0


def follow_up(db: Session, job: Job) -> None:
    """That layout, once the job is done. One asked for before the card's turn isn't needed when it was made anew by it.
    In the transaction that ends the job, so a restart can't lose it."""
    card = db.get(Card, job.card_id) if job.card_id else None
    if card is None or not (job.then_lay_out or (job.details.get("lay_out") and job.details.get("outcome") not in MADE)):
        return
    job.then_lay_out = False
    db.flush()
    if worker.enqueue_layout(db, [card.episode], force=True)["queued"]:
        job.details = {**job.details, "followed": True}


def replaced(db: Session, card_id: int) -> None:
    """The layout that followed a run worked: the card it marked is replaced, and its mark with it."""
    for job in db.scalars(select(Job).where(Job.run_id.is_not(None), Job.card_id == card_id, Job.status == "succeeded")):
        if job.details.get("followed"):
            job.details = {**job.details, "followed": False, "needs_still": False}
            _tally(db, db.get(Event, job.run_id))


# -- one card ----------------------------------------------------------------------


def _from_tmdb(found: list) -> list:
    """These candidates are TMDB's, also where the picture was here from another source first."""
    return [(replace(c, source="tmdb"), asset) for c, asset in found]


def run(job_id: int, say=None) -> None:
    """Look for a TMDB still for the job's card, and put it on. Raises like `pipeline.run_card`, and TMDBError."""
    with session_scope() as db:
        write_alone(db)
        job = db.get(Job, job_id)
        card = db.get(Card, job.card_id) if job is not None else None
        if card is None:
            raise pipeline.PipelineError("Card no longer exists", "not_found")
        if job.details.get("outcome"):
            return  # done right before a restart
        if card.status not in ("queued", "generating"):
            job.was = card.status  # changed at the very moment it was queued
        if card.redo_after:
            card.redo_after = False
            job.details = {**job.details, "restyle": True}
        if job.then_lay_out:
            job.then_lay_out = False
            job.details = {**job.details, "lay_out": True}
        ep, card_id = card.episode, card.id
        cover = aura.Cover(db, [ep.show_id])
        sending = card.status in ("applying", "restoring")  # changed at the very moment it was queued, and approved since
        why = (
            "busy" if sending else "skipped" if ep.show.skips(ep.season) else "artist" if cover.covered(ep)
            else "by_hand" if ep.id in _by_hand(db, ep.show_id) else None
        )
        has_card = card.current_version_id is not None
    if why:
        return _leave(job_id, why)

    def saved(db: Session, version: CardVersion) -> None:
        card = db.get(Card, card_id)
        if {"position_moved", "faces_everywhere"} & set(version.flags):
            version.flags = sorted({*version.flags, PICK})
        _had_its_turn(db, card)
        card.send_again = False  # the whole picture is another one: that's reviewed
        _note(db.get(Job, job_id), "changed" if has_card else "made", needs_still=PICK in version.flags, **unknown)

    with session_scope() as db:
        plan = pipeline.prepare(db, card_id, say=say)
        ep = db.get(Card, card_id).episode
        if plan.src.tmdb is None:
            raise pipeline.PipelineError("Add a TMDB key in Settings first", "tmdb_unauthorized")
        plan.say("Looking for stills on TMDB")
        found = stills.look_on_tmdb(db, ep, ep.show, plan.src)
        now = _Now.of(db, card_id, found)
        unknown = {} if found.known_show or found.have else {"unknown_show": True}
        if has_card and (not (found.have or found.rest) or (now.on_tmdb and not found.new)):
            tiers = None  # TMDB has no still, or nothing new for a card that's on one
        else:
            new = {s.id for s in found.new}
            tiers = [_from_tmdb(pipeline.candidates(db, f)) for f in (found.new, [s for s in found.have if s.id not in new])]
    if tiers is None:
        return _leave(job_id, "same", unmark=now.marked and now.has_room(plan), **unknown)

    plan.say("Finding faces and open space")
    choice = _Choice(plan)
    picked = choice.first(tiers[0])
    if picked is None and now.stands(plan):
        return _leave(job_id, "same", unmark=now.marked)  # no room on the new ones, and the card's own is fine
    picked = picked or choice.first(tiers[1])
    for listed in found.rest if picked is None else ():
        plan.say("Trying TMDB's other stills")
        with session_scope() as db:
            still = stills.fetch_listed(db, db.get(Card, card_id).episode, plan.src, listed)
            more = _from_tmdb(pipeline.candidates(db, [still])) if still else []
            now.pictures |= {still.id: still.original_sha256} if still else {}
        if picked := choice.first(more):
            break
    if not choice.seen:
        if has_card:
            return _leave(job_id, "same", unmark=now.marked and now.has_room(plan))  # none of TMDB's can be used
        pipeline.run_card(card_id, progress=say, also=saved)  # the other sources
        return

    if picked is None:
        if plan.position == "auto":
            picked = choice.least_covered()
        elif has_card:
            return _leave(job_id, "same", mark=True)
        else:
            picked = _other_sources(plan, card_id, choice)
    if now.same_picture(picked):
        everywhere = "faces_everywhere" in plan.flags
        return _leave(job_id, "same", mark=everywhere, unmark=not everywhere)
    pipeline.save(plan, picked, ai_reason=choice.ai_reason, notes=choice.notes, also=saved)


class _Now:
    """The card as it is: its picture, whether that's TMDB's, and where its text is."""

    def __init__(self) -> None:
        self.on_tmdb, self.sha, self.zone, self.found, self.marked = False, None, None, [], False
        self.pictures: dict[int, str | None] = {}

    @classmethod
    def of(cls, db: Session, card_id: int, look: stills.TmdbLook) -> _Now:
        out = cls()
        out.pictures = {s.id: s.original_sha256 for s in look.have}
        card = db.get(Card, card_id)
        version = db.get(CardVersion, card.current_version_id) if card.current_version_id else None
        if version is None:
            return out
        out.zone, out.marked = (version.layers or {}).get("zone"), PICK in version.flags
        still = db.get(Still, version.still_id) if version.still_id else None
        if still is None:  # its still is gone
            out.on_tmdb = (version.safe_zones or {}).get("still_source") == "tmdb"
            return out
        out.sha = still.original_sha256
        out.on_tmdb = still.source == "tmdb" or still.on_tmdb or (out.sha is not None and out.sha in out.pictures.values())
        out.found = [(c, a) for c, a in pipeline.candidates(db, [still]) if stills.has_file(a)]
        return out

    def stands(self, plan: pipeline.Plan) -> bool:
        """It's on a TMDB still with room for its text."""
        return self.on_tmdb and self.has_room(plan)

    def has_room(self, plan: pipeline.Plan) -> bool:
        """Its text is clear of faces, and where the show wants it."""
        if not self.found or self.zone is None or plan.position not in ("auto", self.zone):
            return False
        mine = plan.analyse(self.found)[0]
        return zones.analyse(mine.img, mine.faces, allowed=(self.zone,), block=plan.block)[self.zone].eligible

    def same_picture(self, picked: pipeline.Pick) -> bool:
        """The pick is the picture the card has (a trimmed copy of it too), with the text in the same spot."""
        return self.sha is not None and self.pictures.get(picked[0].cand.still_id) == self.sha and picked[1] == self.zone


class _Choice:
    """Goes through TMDB's stills until one has room for the text."""

    def __init__(self, plan: pipeline.Plan) -> None:
        self.plan = plan
        self.seen: list[pipeline.Analysed] = []
        self.ai_reason: str | None = None
        self.notes: list[str] = []

    def first(self, found: list) -> pipeline.Pick | None:
        """The best of these with room for the text, or None."""
        plan, analysed = self.plan, self.plan.analyse(found)
        self.seen += analysed
        if plan.position != "auto" and not plan.use_ai:
            fit, face_free = pipeline.fit_position(analysed, plan.position, plan.build_at)
            best = fit or face_free  # hard to read there: the letters get a shadow, as on any spot
            return (best[0], plan.position, best[1]) if best else None
        clear = _clear(analysed)
        options = pipeline.ai_options(analysed, plan.build_at) if plan.use_ai else []
        if options:
            picked = self._ask(analysed)
            if picked is not None or not clear:
                return picked or options[0]
        elif clear and plan.use_ai:
            self._ask(analysed)  # nothing to ask, but the card says so
        return pipeline.pick_by_rules(plan, clear) if clear else None

    def _ask(self, analysed: list[pipeline.Analysed]) -> pipeline.Pick | None:
        picked, self.ai_reason, note = self.plan.ask_ai(analysed)
        self.notes += [note] if note else []
        return picked

    def least_covered(self, among: list[pipeline.Analysed] | None = None) -> pipeline.Pick:
        """Faces fill every still: the spot, on any of them, where the text covers the least."""
        if self.plan.use_ai:
            self._ask(self.seen)
        spots = [(a, z, sc) for a in among or self.seen for z, sc in pipeline.auto_scores(a.scores).items()]
        a, z, _ = min(spots, key=lambda s: (s[2].face_overlap, -s[2].score))
        self.plan.flags.append("faces_everywhere")
        return a, z, self.plan.build_at(a, z)


def _clear(analysed: list[pipeline.Analysed]) -> list[pipeline.Analysed]:
    return [a for a in analysed if any(sc.eligible for sc in pipeline.auto_scores(a.scores).values())]


def _other_sources(plan: pipeline.Plan, card_id: int, choice: _Choice) -> pipeline.Pick:
    """An episode with no card, and no TMDB still with room at the chosen spot: another source's still. When none has room
    either, the text moves off the face, so there's a card to open and fix. So too when the video can't be read: trying again
    rarely helps that, and the card is marked."""
    plan.say(f"Looking for a still with room at {pipeline.zone_name(plan.position)}")
    tmdb = list(choice.seen)
    with session_scope() as db:
        ep = db.get(Card, card_id).episode
        gathered = stills.gather(db, ep, ep.show, plan.src, refresh={"plex", "frame"})
        silent, got = gathered.silent, gathered.stills
        try:
            got = got + pipeline.server_stills(db, ep, plan.src, silent)
        except ServerError as exc:
            silent += [exc] if exc.kind != "not_found" else []
        looked_at = {a.cand.still_id for a in tmdb}
        found = pipeline.candidates(db, list({s.id: s for s in got if s.id not in looked_at}.values()))
    if picked := choice.first(found):
        return picked
    if silent:  # it may well have one with room, so this isn't settled
        raise pipeline.PipelineError(f"{plan.who} couldn't be asked for a still with room for the text: {silent[0]}", "error")
    clear = _clear(tmdb) or _clear(choice.seen)
    picked = pipeline.pick_by_rules(plan, clear) if clear else choice.least_covered()
    note = f"The text would cover a face at {pipeline.zone_name(plan.position)} on every still"
    if picked[1] != plan.position:
        plan.flags.append("position_moved")
        note += ", so the rules picked another spot"
    choice.notes.append(f"{note}.")
    return picked
