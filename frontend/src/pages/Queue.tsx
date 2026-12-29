import { useCallback, useEffect, useState } from "react";
import { api, ApiError, cardImage, epLabel, plexImage, timeAgo, type QueueJob, type QueueResponse } from "../api";
import { confirm } from "../confirm";
import { Link, navigate } from "../router";
import { Banner, Button, PageHeader, Spinner } from "../ui";
import { server } from "../server";
import { ActivitySwitch } from "./ActivitySwitch";

const JOB_NAME: Record<string, string> = { layout: "Laying out", get apply() { return `Sending to ${server().label}`; }, restore: "Restoring the original" };

function JobThumb({ job }: { job: QueueJob }) {
  const src = job.card_id && job.version_id ? cardImage(job.card_id, job.version_id, 96) : plexImage(job.episode?.thumb ?? null, 96, 54);
  return src ? (
    <img src={src} alt="" className="h-[54px] w-[96px] shrink-0 rounded bg-raised object-cover" />
  ) : (
    <div className="h-[54px] w-[96px] shrink-0 rounded border border-dashed border-line" />
  );
}

function Who({ job }: { job: QueueJob }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1 md:w-[260px] md:flex-none md:shrink-0">
      {job.show ? (
        <Link href={`/shows/${job.show.id}`} className="truncate text-sm font-medium hover:text-accent">
          {job.show.title}
        </Link>
      ) : (
        <span className="text-sm text-muted">Removed episode</span>
      )}
      {job.episode && (
        <span className="truncate font-mono text-[11px] text-muted">
          {epLabel(job.episode.season, job.episode.number)} · {job.episode.title}
        </span>
      )}
    </div>
  );
}

/** "No usable still found (TMDB has no still yet · …)" -> headline + detail line. */
function ErrorText({ text }: { text: string | null }) {
  const m = text?.match(/^(.+?) \((.+)\)$/);
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-0.5">
      <span className="text-sm font-medium">{m ? m[1] : (text ?? "Failed")}</span>
      {m && <span className="truncate text-xs text-muted">{m[2]}</span>}
    </div>
  );
}

export function Queue({ onChanged }: { onChanged: () => void }) {
  const [q, setQ] = useState<QueueResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(
    () =>
      api
        .get<QueueResponse>("/api/queue")
        .then((r) => {
          setQ(r);
          setError(null);
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load the queue.")),
    [],
  );

  useEffect(() => {
    load();
  }, [load]);

  const active = q && (q.summary.running > 0 || q.summary.queued > 0);
  useEffect(() => {
    const t = window.setTimeout(load, active ? 2000 : 10000);
    return () => window.clearTimeout(t);
  }, [q, active, load]);

  const act = async (key: string, url: string, body: unknown = {}) => {
    setBusy(key);
    try {
      await api.post(url, body);
      await load();
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't work.");
    }
    setBusy(null);
  };

  if (!q)
    return (
      <div className="flex items-center gap-3 px-4 py-16 md:px-8 xl:px-10 text-sm text-muted">
        <Spinner /> Loading…
      </div>
    );
  const s = q.summary;
  const retryable = q.failed.filter((j) => !j.needs_fix).length;

  return (
    <div className="flex flex-col gap-7 px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9">
      <ActivitySwitch at="/queue" />
      <PageHeader
        title="Queue"
        subtitle={
          <>
            <span className={s.running ? "text-accent" : undefined}>{s.running} running</span> · {s.queued} waiting ·{" "}
            <span className={s.failed ? "text-failed" : undefined}>{s.failed} failed</span>
            {s.paused && <span className="text-stale"> · paused</span>}
          </>
        }
        actions={
          <>
            <Button busy={busy === "pause"} onClick={() => act("pause", s.paused ? "/api/queue/resume" : "/api/queue/pause")}>
              {s.paused ? "Resume queue" : "Pause queue"}
            </Button>
            <Button variant="primary" busy={busy === "retry"} disabled={!retryable} onClick={() => act("retry", "/api/queue/retry")}>
              Retry {retryable || ""} failed
            </Button>
          </>
        }
      />
      {error && <Banner tone="error" title={error} />}
      {s.paused && <Banner tone="info" title="The queue is paused. Nothing new starts until you resume it." />}

      <section className="flex flex-col">
        <span className="label-caps pb-3">Running</span>
        {q.running.length === 0 && <p className="border-t border-line py-4 text-sm text-muted">Nothing is running.</p>}
        {q.running.map((j) => (
          <div key={j.id} className="flex items-center gap-5 border-t border-line py-3.5 last:border-b">
            <JobThumb job={j} />
            <Who job={j} />
            <span className="flex items-center gap-2 text-sm">
              <Spinner className="text-accent" /> {j.message || JOB_NAME[j.type]} · started {timeAgo(j.started_at)}
            </span>
          </div>
        ))}
      </section>

      {q.failed.length > 0 && (
        <section className="flex flex-col">
          <div className="flex items-center justify-between pb-3">
            <span className="label-caps text-failed!">Failed · {s.failed}</span>
            <button
              className="flex items-center gap-2 text-xs text-muted hover:text-text disabled:opacity-50"
              disabled={!!busy}
              title="Take every failed job off this list. The cards stay as they are; lay them out again any time."
              onClick={async () => {
                const jobs = `${s.failed} failed ${s.failed === 1 ? "job" : "jobs"}`;
                if (await confirm({ title: `Clear ${jobs}?`, text: "They leave the queue, and nothing is laid out again.", action: `Clear ${jobs}`, loses: true }))
                  act("clear", "/api/queue/clear");
              }}
            >
              {busy === "clear" && <Spinner />}
              Clear all failed
            </button>
          </div>
          {q.failed.map((j) => (
            <div key={j.id} className="flex items-center gap-5 border-t border-line py-3.5 last:border-b">
              <JobThumb job={j} />
              <Who job={j} />
              <ErrorText text={j.error} />
              <div className="flex shrink-0 items-center gap-4">
                {j.needs_fix ? (
                  <button className="text-sm font-semibold underline" onClick={() => navigate("/settings")}>
                    Fix
                  </button>
                ) : (
                  <button className="text-sm font-semibold underline" onClick={() => act(`r${j.id}`, "/api/queue/retry", { job_ids: [j.id] })}>
                    Retry
                  </button>
                )}
                <button
                  className="text-sm text-muted hover:text-text"
                  title="Take this off the list"
                  onClick={() => act(`c${j.id}`, "/api/queue/clear", { job_ids: [j.id] })}
                >
                  Clear
                </button>
              </div>
            </div>
          ))}
        </section>
      )}

      {q.waiting.length > 0 && (
        <section className="flex flex-col">
          <div className="flex items-center justify-between pb-3">
            <span className="label-caps">Waiting · {s.queued}</span>
            <button className="text-xs text-muted hover:text-text" onClick={() => act("cancel", "/api/queue/cancel")}>
              Cancel all waiting
            </button>
          </div>
          {q.waiting.map((j) => (
            <div key={j.id} className="flex items-center gap-5 border-t border-line py-2.5 last:border-b">
              <Who job={j} />
              {j.type !== "layout" && <span className="text-xs text-muted">{JOB_NAME[j.type]}</span>}
            </div>
          ))}
          {s.queued > q.waiting.length && <p className="pt-3 text-xs text-muted">…and {s.queued - q.waiting.length} more</p>}
        </section>
      )}
    </div>
  );
}
