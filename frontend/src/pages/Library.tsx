import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, timeAgo, type ShowRow, type ShowsResponse, type Status } from "../api";
import { Link, navigate } from "../router";
import { Banner, Button, cx, Icons, PageHeader, Progress, Spinner } from "../ui";

export function Library({ status, onSync }: { status: Status | null; onSync: () => Promise<void> }) {
  const [data, setData] = useState<ShowsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [libraryId, setLibraryId] = useState<number | null>(null);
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

  const shows = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.shows.filter((s) => (libraryId == null || s.library_id === libraryId) && (!q || s.title.toLowerCase().includes(q)));
  }, [data, query, libraryId]);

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

      {data && data.libraries.length > 1 && (
        <div className="flex gap-2">
          {[{ id: null as number | null, title: "All libraries" }, ...data.libraries].map((lib) => (
            <button
              key={lib.id ?? "all"}
              onClick={() => setLibraryId(lib.id)}
              className={cx(
                "rounded-full px-3.5 py-1.5 text-xs",
                libraryId === lib.id ? "bg-text font-semibold text-ground" : "border border-line text-text hover:bg-raised",
              )}
            >
              {lib.title}
            </button>
          ))}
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
          {shows.map((s) => (
            <ShowRowView key={s.id} show={s} />
          ))}
          {shows.length === 0 && <p className="py-10 text-sm text-muted">No shows match “{query}”.</p>}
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
      {item(!!c.ai_model, c.ai_model ? `Placement by ${c.ai_model}` : "Placement by built-in rules", c.ai_model_problem ?? undefined)}
      {item(c.face_detection, c.face_detection ? "Face detection on" : "Face detection off")}
      {item(c.tmdb, c.tmdb ? "TMDB stills" : "No TMDB key")}
      {item(c.media_folder, c.media_folder ? "Frame grabs" : "No media folder")}
      <Link href="/settings" className="text-muted underline-offset-4 hover:text-text hover:underline">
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
  const laidOut = n("needs_review") + n("approved") + n("applied");
  const busy = n("queued") + n("generating");
  if (!laidOut && !busy && !n("failed")) return <Pill tone="muted">Not started</Pill>;
  return (
    <>
      {laidOut > 0 && <Pill tone="review">{laidOut} laid out</Pill>}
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
