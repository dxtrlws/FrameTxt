import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, timeAgo, type ShowRow, type ShowsResponse, type Status } from "../api";
import { Link, navigate } from "../router";
import { Banner, Button, cx, Icons, PageHeader, Progress, Spinner } from "../ui";
import { SendAllButton } from "./ReadyToSend";

type Filter = "all" | "laid_out" | "not_laid_out" | "to_review" | "ready" | "failed";

/** What a show's cards add up to, for the filters. Stale cards (changed in Plex) are laid out and need a look. */
function tally(s: ShowRow) {
  const n = (k: string) => s.status_counts[k] ?? 0;
  return {
    laidOut: n("needs_review") + n("approved") + n("applied") + n("stale") + n("taken_over"),
    toReview: n("needs_review") + n("stale"),
    ready: n("approved"),
    failed: n("failed"),
  };
}

const FILTERS: { id: Filter; label: string; test: (s: ShowRow) => boolean }[] = [
  { id: "all", label: "All shows", test: () => true },
  { id: "laid_out", label: "Laid out", test: (s) => tally(s).laidOut > 0 },
  { id: "not_laid_out", label: "Not laid out", test: (s) => tally(s).laidOut === 0 },
  { id: "to_review", label: "To review", test: (s) => tally(s).toReview > 0 },
  { id: "ready", label: "Ready to send", test: (s) => tally(s).ready > 0 },
  { id: "failed", label: "Failed", test: (s) => tally(s).failed > 0 },
];
/** Shown only when something matches (or the filter is on). */
const OPTIONAL: Filter[] = ["ready", "failed"];

const NONE: Record<Filter, string> = {
  all: "",
  laid_out: "None of these shows has cards yet.",
  not_laid_out: "Every one of these shows has cards.",
  to_review: "Nothing in these shows is waiting for review.",
  ready: "Nothing in these shows is approved and waiting to be sent.",
  failed: "Nothing in these shows failed.",
};

function chipClass(on: boolean) {
  return cx(
    "flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs",
    on ? "bg-text font-semibold text-ground" : "border border-line text-text hover:bg-raised",
  );
}

export function Library({ status, onSync }: { status: Status | null; onSync: () => Promise<void> }) {
  const [data, setData] = useState<ShowsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [libraryId, setLibraryId] = useState<number | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [sent, setSent] = useState<string | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);

  const job = status?.sync ?? null;
  const running = job?.status === "running" || job?.status === "queued";

  // Reload the list on first view and whenever a sync finishes.
  const q = status?.queue;
  const syncKey = `${job?.id ?? 0}:${job?.status ?? ""}:${q ? q.running + q.queued : 0}:${q?.failed ?? 0}`;
  useEffect(() => {
    api
      .get<ShowsResponse>("/api/shows")
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load the library."));
  }, [syncKey]);

  // Library and search first, so each filter's count matches what clicking it shows.
  const inView = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.shows.filter((s) => (libraryId == null || s.library_id === libraryId) && (!q || s.title.toLowerCase().includes(q)));
  }, [data, query, libraryId]);
  const active = FILTERS.find((f) => f.id === filter) ?? FILTERS[0];
  const shows = useMemo(() => inView.filter(active.test), [inView, active]);
  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f.id, inView.filter(f.test).length])) as Record<Filter, number>, [inView]);

  const syncNow = async () => {
    setSyncBusy(true);
    try {
      await api.post("/api/sync");
      await onSync();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't start a sync.");
    }
    setSyncBusy(false);
  };

  const totals = data?.totals;
  const subtitle = totals ? (
    <>
      {fmt(totals.shows)} shows · {fmt(totals.episodes)} episodes
      {totals.waiting_titles > 0 && <> · {fmt(totals.waiting_titles)} waiting for a title</>}
      {status?.server?.last_sync_at && <> · synced {timeAgo(status.server.last_sync_at)}</>}
      {!!status?.review_count && (
        <>
          {" · "}
          <Link href="/review" className="text-review hover:underline">
            {fmt(status.review_count)} to review
          </Link>
        </>
      )}
      {!!status?.ready_to_send && (
        <>
          {" · "}
          <button className="text-approved hover:underline" onClick={() => setFilter("ready")}>
            {fmt(status.ready_to_send)} ready to send
          </button>
        </>
      )}
    </>
  ) : null;

  return (
    <div className="flex flex-col gap-7 px-10 py-9">
      <PageHeader
        title="Library"
        subtitle={subtitle}
        actions={
          <>
            <label className="flex w-64 items-center gap-2 rounded-lg border border-line bg-surface px-3.5 py-2.5 text-muted focus-within:border-accent">
              {Icons.search}
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search shows"
                className="w-full bg-transparent text-sm text-text outline-none placeholder:text-muted"
              />
            </label>
            <Button variant="primary" onClick={syncNow} busy={syncBusy || running} disabled={running}>
              {!running && !syncBusy && Icons.sync}
              {running ? "Syncing…" : "Sync with Plex"}
            </Button>
          </>
        }
      />

      {status && <Capabilities status={status} />}
      <SyncBanner status={status} onRetry={syncNow} />
      {error && <Banner tone="error" title="Something went wrong" children={error} />}

      {data && data.shows.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <div className="flex flex-wrap gap-2" role="group" aria-label="Show which shows">
            {FILTERS.filter((f) => !OPTIONAL.includes(f.id) || counts[f.id] > 0 || filter === f.id).map((f) => (
              <button key={f.id} onClick={() => setFilter(f.id)} aria-pressed={filter === f.id} className={chipClass(filter === f.id)}>
                {f.label}
                <span className={cx("font-mono text-[11px]", filter === f.id ? "text-ground/70" : f.id === "failed" ? "text-failed" : f.id === "ready" ? "text-approved" : "text-muted")}>
                  {fmt(counts[f.id])}
                </span>
              </button>
            ))}
          </div>
          {data.libraries.length > 1 && (
            <div className="flex flex-wrap gap-2 border-l border-line pl-6" role="group" aria-label="Library">
              {[{ id: null as number | null, title: "All libraries" }, ...data.libraries].map((lib) => (
                <button key={lib.id ?? "all"} onClick={() => setLibraryId(lib.id)} aria-pressed={libraryId === lib.id} className={chipClass(libraryId === lib.id)}>
                  {lib.title}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {!data && !error ? (
        <div className="flex items-center gap-3 py-16 text-sm text-muted">
          <Spinner /> Loading your library…
        </div>
      ) : data && data.shows.length === 0 ? (
        <EmptyLibrary running={running} />
      ) : (
        <div className="flex flex-col">
          {filter === "ready" && !!status?.ready_to_send && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-approved/30 bg-approved/5 px-5 py-3.5">
              <span className="text-sm text-muted">
                Approved cards wait here until you send them. Open a show to look them over, or send every show's at once.
              </span>
              <SendAllButton count={status.ready_to_send} onSent={(text) => setSent(text)} />
            </div>
          )}
          {sent && <Banner tone="info" title={sent} />}
          {shows.map((s) => (
            <ShowRowView key={s.id} show={s} />
          ))}
          {shows.length === 0 && (
            <p className="py-10 text-sm text-muted">
              {inView.length === 0 ? (
                <>No shows match “{query}”.</>
              ) : (
                <>
                  {NONE[filter]}{" "}
                  <button className="text-text underline" onClick={() => setFilter("all")}>
                    Show all
                  </button>
                </>
              )}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** What FrameTxt will use for new cards, so it's clear whether the AI model is involved. */
function Capabilities({ status }: { status: Status }) {
  const c = status.capabilities;
  const item = (on: boolean, text: string, title?: string) => (
    <span title={title} className={cx("flex items-center gap-1.5", on ? "text-text" : "text-muted")}>
      <span className={cx("h-1.5 w-1.5 rounded-full", on ? "bg-approved" : "bg-queued")} />
      {text}
    </span>
  );
  return (
    <div className="-mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs">
      {item(true, c.placement === "ai" ? `Placement by AI model${c.ai_model ? ` (${c.ai_model})` : ""}` : "Placement by built-in rules")}
      {item(c.face_detection, c.face_detection ? "Face detection on" : "Face detection off")}
      {item(c.tmdb, c.tmdb ? "TMDB stills" : "No TMDB key")}
      {item(c.media_folder, c.media_folder ? "Frame grabs" : "No media folder")}
      <Link href="/settings/stills" className="text-muted underline-offset-4 hover:text-text hover:underline">
        Change
      </Link>
    </div>
  );
}

function SyncBanner({ status, onRetry }: { status: Status | null; onRetry: () => void }) {
  const job = status?.sync;
  if (!job) return null;
  if (job.status === "running" || job.status === "queued") {
    return (
      <div className="flex flex-col gap-2.5 rounded-lg border border-line bg-surface px-4 py-3.5">
        <div className="flex items-center justify-between text-sm">
          <span className="flex items-center gap-2.5 text-text">
            <span className="h-2 w-2 rounded-full bg-accent" />
            {job.message || "Syncing with Plex"}
          </span>
          <span className="font-mono text-xs text-muted">{Math.round(job.progress * 100)}%</span>
        </div>
        <Progress value={job.progress} />
      </div>
    );
  }
  if (job.status === "failed") {
    const kind = job.message;
    const signIn = kind === "unauthorized";
    return (
      <Banner
        tone="error"
        title={signIn ? "Plex refused FrameTxt's sign-in" : kind === "unreachable" ? `Can't reach ${status?.server?.name ?? "Plex"}` : "The last sync didn't finish"}
        action={
          signIn ? (
            <Button onClick={() => navigate("/setup?step=plex")}>Reconnect Plex</Button>
          ) : (
            <Button onClick={onRetry}>Try again</Button>
          )
        }
      >
        {job.error}
        {kind === "unreachable" && " · FrameTxt also tries again on its own every 15 minutes."}
      </Banner>
    );
  }
  return null;
}

function EmptyLibrary({ running }: { running: boolean }) {
  return (
    <div className="flex flex-col items-center gap-4 py-24 text-center">
      <div className="flex gap-2.5">
        {[0, 1, 2].map((i) => (
          <div
            key={i}
            className={cx("relative h-[68px] w-[120px] rounded-md", i === 1 ? "border-[1.5px] border-accent bg-accent/5" : "border border-dashed border-line")}
          >
            <span className={cx("absolute bottom-2.5 left-2.5 h-1.5 w-11 rounded-sm", i === 1 ? "bg-accent" : "bg-line")} />
          </div>
        ))}
      </div>
      <h2 className="font-display text-[32px] leading-9 font-extrabold tracking-[-0.03em]">
        {running ? "Reading your library…" : "No shows yet"}
      </h2>
      <p className="max-w-md text-sm leading-6 text-muted">
        {running
          ? "The first sync can take a minute on big libraries. Shows appear here as soon as it finishes."
          : "The libraries you picked have no shows, or the first sync hasn't run. Check your libraries in Settings."}
      </p>
    </div>
  );
}

function ShowRowView({ show }: { show: ShowRow }) {
  const more = show.episode_count - show.strip.length;
  return (
    <Link
      href={`/shows/${show.id}`}
      className="group flex items-center gap-6 border-t border-line py-4 last:border-b hover:bg-surface/60"
    >
      <Poster path={show.poster} title={show.title} />
      <div className="flex w-[260px] shrink-0 flex-col gap-1.5">
        <span className="truncate text-[15px] font-semibold text-text group-hover:text-accent">
          {show.title} {show.year && <span className="font-normal text-muted">({show.year})</span>}
        </span>
        <span className="font-mono text-[11px] text-muted">
          {show.season_count} {show.season_count === 1 ? "season" : "seasons"} · {fmt(show.episode_count)} episodes
          {show.specials > 0 && ` · ${show.specials} specials`}
        </span>
        <div className="flex flex-wrap gap-1.5 pt-0.5">
          <StatusPills counts={show.status_counts} />
          {show.waiting_titles > 0 && <Pill tone="muted">{show.waiting_titles} waiting for title</Pill>}
          {show.kometa_overlays > 0 && <Pill tone="stale">{show.kometa_overlays} Kometa overlay</Pill>}
        </div>
      </div>
      <div className="flex min-w-0 flex-1 items-center gap-1.5 overflow-hidden">
        {show.strip.map((ep) =>
          ep.card_id && ep.version_id ? (
            <img
              key={ep.id}
              src={cardImage(ep.card_id, ep.version_id, 112)}
              title={`${epLabel(ep.season, ep.number)} · ${ep.title}`}
              alt=""
              loading="lazy"
              className="h-[63px] w-[112px] shrink-0 rounded bg-raised object-cover"
            />
          ) : (
            <Thumb key={ep.id} path={ep.thumb} title={`${epLabel(ep.season, ep.number)} · ${ep.title}`} dim={ep.waiting_title} />
          ),
        )}
        {more > 0 && <span className="pl-2 font-mono text-[11px] whitespace-nowrap text-muted">+{fmt(more)}</span>}
      </div>
    </Link>
  );
}

function StatusPills({ counts }: { counts: Record<string, number> }) {
  const n = (k: string) => counts[k] ?? 0;
  const laidOut = n("needs_review") + n("approved") + n("applied") + n("stale") + n("taken_over");
  const busy = n("queued") + n("generating");
  if (!laidOut && !busy && !n("failed")) return <Pill tone="muted">Not started</Pill>;
  return (
    <>
      {laidOut > 0 && <Pill tone="review">{laidOut} laid out</Pill>}
      {n("needs_review") + n("stale") > 0 && <Pill tone="review">{n("needs_review") + n("stale")} to review</Pill>}
      {n("approved") > 0 && <Pill tone="approved">{n("approved")} ready to send</Pill>}
      {busy > 0 && <Pill tone="stale">{busy} in the queue</Pill>}
      {n("failed") > 0 && <Pill tone="stale">{n("failed")} failed</Pill>}
    </>
  );
}

/** `onImage`: a solid dark backing so the pill stays readable over a busy still. */
export function Pill({
  tone,
  onImage = false,
  children,
}: {
  tone: "muted" | "stale" | "review" | "approved";
  onImage?: boolean;
  children: ReactNode;
}) {
  const color = { muted: "var(--color-queued)", stale: "var(--color-stale)", review: "var(--color-review)", approved: "var(--color-approved)" }[tone];
  return (
    <span
      className={cx(
        "rounded-full px-2 py-0.5 text-[11px] whitespace-nowrap",
        onImage && "bg-ground/85 font-medium shadow-sm backdrop-blur-sm",
      )}
      style={{ color, border: `1px solid color-mix(in srgb, ${color} ${onImage ? 70 : 45}%, transparent)` }}
    >
      {children}
    </span>
  );
}

export function Poster({ path, title, w = 44, h = 64 }: { path: string | null; title: string; w?: number; h?: number }) {
  const [failed, setFailed] = useState(false);
  const src = plexImage(path, w, h);
  return (
    <div className="shrink-0 overflow-hidden rounded bg-raised" style={{ width: w, height: h }}>
      {src && !failed ? (
        <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" />
      ) : (
        <span className="flex h-full items-center justify-center font-display text-lg font-extrabold text-muted">{title.slice(0, 1)}</span>
      )}
    </div>
  );
}

export function Thumb({
  path,
  title,
  dim,
  w = 112,
  h = 63,
  fluid,
}: {
  path: string | null;
  title: string;
  dim?: boolean;
  w?: number;
  h?: number;
  fluid?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const src = plexImage(path, w, h);
  return (
    <div
      title={title}
      className={cx(
        "relative shrink-0 overflow-hidden rounded bg-raised",
        fluid && "aspect-video w-full",
        dim && "outline outline-1 -outline-offset-1 outline-dashed outline-line",
      )}
      style={fluid ? undefined : { width: w, height: h }}
    >
      {src && !failed && <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className={cx("h-full w-full object-cover", dim && "opacity-35")} />}
      {dim && <span className="absolute inset-x-0 bottom-1 text-center font-mono text-[9px] tracking-wider text-muted uppercase">no title yet</span>}
    </div>
  );
}
