// Activity → Now: what needs a look, what's running and what's waiting.
import { TriangleAlert, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, type QueueJob, type QueueResponse } from "../api";
import { confirm } from "../confirm";
import { Link, navigate } from "../router";
import { say } from "../say";
import { server } from "../server";
import { Banner, Button, cx, Spinner } from "../ui";
import { RowPicture } from "./RowPicture";

const DOING = (job: QueueJob) => ({ layout: "Laying out", apply: `Sending to ${server().label}`, restore: "Putting the original back" })[job.type];
const WAITS_TO = (job: QueueJob) => ({ layout: "Lay out", apply: `Send to ${server().label}`, restore: "Put the original back" })[job.type];

/** What to do about a failure, by its kind (a failed job's `message`), when its own text doesn't say. */
function whatToDo(job: QueueJob): { text: string; link?: { text: string; href: string } } | null {
  const kind = job.message ?? "";
  if (job.needs_fix) {
    if (job.fresh) return { text: "Fix that in Settings, then press Fresh TMDB stills again on the show's page." };
    const again = { layout: "lay it out", apply: "send it", restore: "restore it" }[job.type];
    return { text: `Fix that in Settings, then ${again} again from the show's page.` };
  }
  if (kind === "no_still")
    return job.version_id
      ? { text: "Use a picture of your own, or try again later.", link: { text: "Open the card", href: `/cards/${job.card_id}` } }
      : { text: "Try again later, or let FrameTxt look in more places.", link: { text: "Still sources", href: "/settings/tmdb#stills" } };
  if (kind.endsWith("rate_limited")) return { text: "Wait a few minutes, then try again." };
  if (kind === "tmdb_unreachable") return { text: "Check FrameTxt's internet connection, then try again." };
  if (kind.endsWith("unreachable")) return { text: "Check that it's running, then try again." };
  return null;
}

/** "Harbor Lights S01 · E02", for screen readers: every row has the same buttons. */
const name = (j: QueueJob) => (j.show && j.episode ? `${j.show.title} ${epLabel(j.episode.season, j.episode.number)}` : "this");

/** Narrow (a phone, or large text on a tablet): the picture, the names and the button on one line, what's going on under
 *  them. With room for it: four columns. */
function Row({ job, note, children, action }: { job: QueueJob; note?: string; children?: ReactNode; action?: ReactNode }) {
  const { show, episode } = job;
  return (
    <li className="grid grid-cols-[80px_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2.5 border-t border-line py-3 @3xl:grid-cols-[80px_minmax(0,300px)_minmax(0,1fr)_auto] @3xl:gap-x-4">
      <RowPicture card={job.card_id} name={name(job)} src={job.card_id && job.version_id ? cardImage(job.card_id, job.version_id, 80) : plexImage(episode?.thumb ?? null, 80, 45)} />
      <div className="flex min-w-0 flex-col gap-px">
        {show ? (
          <Link href={`/shows/${show.id}${episode ? `?season=${episode.season}` : ""}`} className="line-clamp-2 text-sm leading-5 font-semibold hover:underline @3xl:line-clamp-1">
            {show.title}
          </Link>
        ) : (
          <span className="text-sm leading-5 text-muted">Removed episode</span>
        )}
        {episode && (
          <span className="line-clamp-2 font-mono text-xs leading-[17px] text-muted @3xl:line-clamp-1" title={episode.title}>
            {epLabel(episode.season, episode.number)} · {episode.title}
          </span>
        )}
        {note && <span className="text-[13px] leading-[18px] text-muted @3xl:hidden">{note}</span>}
      </div>
      {children ? <div className="col-span-full row-start-2 min-w-0 @3xl:col-span-1 @3xl:row-start-auto">{children}</div> : <span className="hidden text-sm text-muted @3xl:block">{note}</span>}
      {action && <div className="flex items-center gap-1">{action}</div>}
    </li>
  );
}

function Section({ title, count, failed, actions, children }: { title: string; count: number; failed?: boolean; actions?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col">
      <div className="flex min-h-[30px] flex-wrap items-center gap-x-2.5 gap-y-1 pb-3">
        <h2 className={cx("text-base leading-[22px] font-semibold", failed && "text-failed")}>{title}</h2>
        <span className="font-mono text-[13px] text-muted">{fmt(count)}</span>
        {actions && <div className="-mr-2.5 ml-auto flex">{actions}</div>}
      </div>
      <ul className="@container">{children}</ul>
    </section>
  );
}

/** "No usable still found (TMDB has no still yet)", with what's in the brackets and what to do under it. */
function Problem({ job }: { job: QueueJob }) {
  const m = job.error?.match(/^(.+?) \((.+)\)$/);
  const todo = whatToDo(job);
  return (
    <div className="flex gap-2.5 text-sm leading-5">
      <TriangleAlert className="mt-0.5 size-4 shrink-0 text-failed" aria-hidden />
      <div className="flex min-w-0 flex-col [overflow-wrap:anywhere]">
        <span className="text-soft">{m ? m[1] : (job.error ?? "It didn't work.")}</span>
        {m && <span className="text-[13px] leading-[18px] text-muted">{m[2]}</span>}
        {todo && (
          <span className="text-[13px] leading-[18px] text-muted">
            {todo.text}
            {todo.link && (
              <>
                {" "}
                <Link href={todo.link.href} className="font-semibold text-text hover:underline">
                  {todo.link.text}
                </Link>
              </>
            )}
          </span>
        )}
      </div>
    </div>
  );
}

/** "12 s", "3 min 5 s": how long it's been going, counting. */
function Elapsed({ since }: { since: string | null }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);
  if (!since) return null;
  const s = Math.max(0, Math.floor((now - Date.parse(since)) / 1000));
  return <span className="font-mono text-xs text-muted">{s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`}</span>;
}

const quiet = "px-2.5 py-[5px] text-[13px] leading-[18px]";

export function Queue({ corner, onChanged }: { corner: HTMLElement | null; onChanged: () => void }) {
  const [q, setQ] = useState<QueueResponse | null>(null);
  const [lost, setLost] = useState<string | null>(null); // the list couldn't be read; it's asked for again
  const [error, setError] = useState<{ text: string; offline: boolean } | null>(null); // a button didn't work
  const [busy, setBusy] = useState<string | null>(null);
  const [asked, setAsked] = useState(0); // counts the answers, good or bad: each one sets the next question
  const newest = useRef(0);
  const page = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    const mine = ++newest.current;
    let got: QueueResponse | null = null;
    try {
      got = await api.get<QueueResponse>("/api/queue");
      if (mine !== newest.current) return null; // asked before a button was pressed: it would bring the old list back
      setQ(got);
      setLost(null);
      setError((e) => (e?.offline ? null : e)); // it answers again
    } catch (e) {
      if (mine !== newest.current) return null;
      setLost(e instanceof ApiError ? e.message : "Couldn't load what's going on.");
    }
    setAsked((n) => n + 1);
    return got;
  }, []);

  useEffect(() => {
    void load();
    return () => {
      newest.current++;
    };
  }, [load]);

  const active = !!q && (q.summary.running > 0 || q.summary.queued > 0);
  useEffect(() => {
    if (!asked || busy) return; // a button asks for the list itself
    const t = window.setTimeout(load, active ? 2000 : 10000);
    return () => window.clearTimeout(t);
  }, [asked, active, busy, load]);

  // Greyed out while it works, the button may have lost the keyboard: it goes back there or, when its row is gone, to the
  // top of the list, not of the page.
  const pressed = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const was = pressed.current;
    if (busy || !was) return;
    pressed.current = null;
    if (document.activeElement && document.activeElement !== document.body) return;
    (was.isConnected && was !== document.body ? was : page.current)?.focus({ preventScroll: true });
  }, [busy]);

  const act = async <T,>(key: string, url: string, body: unknown = {}, button = document.activeElement): Promise<{ answer: T; now: QueueResponse | null } | null> => {
    if (busy) return null;
    pressed.current = button as HTMLElement | null;
    setBusy(key);
    setError(null);
    try {
      const answer = await api.post<T>(url, body);
      const now = await load();
      onChanged();
      return { answer, now };
    } catch (e) {
      setError(e instanceof ApiError ? { text: e.message, offline: e.kind === "offline" } : { text: "That didn't work.", offline: false });
      return null;
    } finally {
      setBusy(null);
    }
  };

  const retry = async (key: string, jobs: QueueJob[]) => {
    const all = key === "retry";
    const done = await act<{ retried: number; skipped_artist: number; skipped_needs_fix: number }>(key, "/api/queue/retry", all ? {} : { job_ids: jobs.map((j) => j.id) });
    if (!done || done.answer.retried) return;
    if (done.answer.skipped_artist) say("Not sent: there's an artist's card now.");
    else if (done.answer.skipped_needs_fix && !done.now?.failed.some((j) => !j.needs_fix)) say("Nothing was tried again: fix the problem in Settings first.");
    else if (!done.now) say("Nothing was tried again.");
    else if (done.now.failed.some((j) => all || jobs.some((k) => k.id === j.id))) say(`FrameTxt is still busy with ${jobs.length === 1 ? "that card" : "those cards"}. Try again when it's done.`);
    else say(`Nothing to do: the ${jobs.length === 1 ? "card has" : "cards have"} changed since.`);
  };

  if (!q)
    return lost ? (
      <Banner tone="error" title={lost} />
    ) : (
      <div className="flex items-center gap-3 py-10 text-sm text-muted">
        <Spinner /> Loading…
      </div>
    );

  const s = q.summary;
  const retryable = q.failed.filter((j) => !j.needs_fix);
  const clearAll = async () => {
    const button = document.activeElement; // the question takes the keyboard
    const jobs = `${fmt(s.failed)} failed ${s.failed === 1 ? "job" : "jobs"}`;
    if (await confirm({ title: `Clear ${jobs}?`, text: "They leave this list, and nothing is laid out or sent again.", action: `Clear ${jobs}`, loses: true })) void act("clear", "/api/queue/clear", {}, button);
  };

  return (
    <div ref={page} tabIndex={-1} className="flex flex-col gap-7 outline-none">
      {corner &&
        createPortal(
          <Button type="button" variant={s.paused ? "primary" : "secondary"} busy={busy === "pause"} disabled={!!busy} onClick={() => act("pause", s.paused ? "/api/queue/resume" : "/api/queue/pause")} className="h-9">
            {s.paused ? "Resume" : "Pause"}
          </Button>,
          corner,
        )}
      {error && !(lost && error.offline) && <Banner tone="error" title={error.text} />}
      {lost && <Banner tone="error" title={lost} children="This list may be out of date." />}
      {s.paused && <Banner tone="info" title="Paused" children="Nothing new starts until you press Resume." />}

      {q.failed.length > 0 && (
        <Section
          title="Needs a look"
          count={s.failed}
          failed
          actions={
            <>
              {(retryable.length > 1 || s.failed > q.failed.length) && (
                <Button type="button" variant="ghost" className={cx(quiet, "text-soft")} busy={busy === "retry"} disabled={!!busy} onClick={() => retry("retry", retryable)}>
                  {s.failed > q.failed.length ? "Try all again" : `Try ${retryable.length} again`}
                </Button>
              )}
              {s.failed > 1 && (
                <Button type="button" variant="ghost" className={cx(quiet, "text-soft")} busy={busy === "clear"} disabled={!!busy} title="Take them all off this list. The cards stay as they are." onClick={clearAll}>
                  Clear all
                </Button>
              )}
            </>
          }
        >
          {q.failed.map((j) => (
            <Row
              key={j.id}
              job={j}
              action={
                <>
                  {j.needs_fix ? (
                    <Button type="button" className={quiet} aria-label={`Fix ${name(j)} in Settings`} onClick={() => navigate(j.message === "tmdb_unauthorized" ? "/settings/tmdb" : "/settings/server")}>
                      Fix
                    </Button>
                  ) : (
                    <Button type="button" className={quiet} aria-label={`Try ${name(j)} again`} busy={busy === `r${j.id}`} disabled={!!busy} onClick={() => retry(`r${j.id}`, [j])}>
                      Try again
                    </Button>
                  )}
                  <Button type="button" variant="ghost" className="size-[30px] p-0" aria-label={`Take ${name(j)} off this list`} title="Take this off the list" disabled={!!busy} onClick={() => act(`c${j.id}`, "/api/queue/clear", { job_ids: [j.id] })}>
                    {busy === `c${j.id}` ? <Spinner /> : <X className="size-4" aria-hidden />}
                  </Button>
                </>
              }
            >
              <Problem job={j} />
            </Row>
          ))}
          {s.failed > q.failed.length && <More n={s.failed - q.failed.length} />}
        </Section>
      )}

      {q.running.length > 0 && (
        <Section title="Running" count={s.running}>
          {q.running.map((j) => (
            <Row key={j.id} job={j} action={<Elapsed since={j.started_at} />}>
              <span className="flex items-center gap-2.5 text-sm leading-5 text-soft">
                <Spinner className="text-text" /> {j.message && j.message !== "Starting" ? j.message : DOING(j)}
              </span>
            </Row>
          ))}
        </Section>
      )}

      {q.waiting.length > 0 && (
        <Section
          title="Waiting"
          count={s.queued}
          actions={
            <Button type="button" variant="ghost" className={cx(quiet, "text-soft")} busy={busy === "cancel"} disabled={!!busy} onClick={() => act("cancel", "/api/queue/cancel")}>
              Cancel all waiting
            </Button>
          }
        >
          {q.waiting.map((j) => (
            <Row key={j.id} job={j} note={WAITS_TO(j)} />
          ))}
          {s.queued > q.waiting.length && <More n={s.queued - q.waiting.length} />}
        </Section>
      )}

      {!q.failed.length && !q.running.length && !q.waiting.length && (
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line py-5">
          <div className="flex flex-col gap-1">
            <span className="text-[15px] font-semibold">Nothing going on</span>
            <span className="text-sm text-muted">Cards show up here while they're laid out, sent or restored.</span>
          </div>
          <Button type="button" onClick={() => navigate("/")}>
            Go to the Library
          </Button>
        </div>
      )}
    </div>
  );
}

function More({ n }: { n: number }) {
  return <li className="border-t border-line pt-3 text-[13px] text-muted">and {fmt(n)} more</li>;
}
