import { useCallback, useEffect, useState } from "react";
import { aiCostText, api, ApiError, cardImage, epLabel, type EpisodeRow, type LayoutCount, type ShowDetailResponse, type Status } from "../api";
import { Link, navigate } from "../router";
import { Banner, Button, cx, Spinner } from "../ui";
import { TitleStyleDialog } from "./TitleStyle";
import { Pill, Poster, Thumb } from "./Library";

const STATUS: Record<string, { text: string; tone: "muted" | "stale" | "review" | "approved" }> = {
  queued: { text: "Queued", tone: "muted" },
  generating: { text: "Laying out", tone: "stale" },
  needs_review: { text: "Ready to review", tone: "review" },
  approved: { text: "Approved", tone: "approved" },
  applied: { text: "On Plex", tone: "approved" },
  applying: { text: "Sending to Plex", tone: "muted" },
  restoring: { text: "Restoring", tone: "muted" },
  stale: { text: "Changed in Plex", tone: "stale" },
  taken_over: { text: "Replaced by another app", tone: "stale" },
  failed: { text: "Failed", tone: "stale" },
};

const BUSY_TEXT: Record<string, string> = {
  queued: "Queued",
  generating: "Laying out…",
  applying: "Sending to Plex…",
  restoring: "Restoring…",
};

/** Who chose where the text went: your AI model, or FrameTxt's built-in rules. */
export function SourceChip({ source }: { source: string }) {
  const ai = source === "vision_model";
  return (
    <span
      title={ai ? "Your AI model chose the spot" : "FrameTxt's built-in rules chose the spot"}
      className={cx(
        "absolute right-2 bottom-2 rounded px-1.5 py-0.5 font-mono text-[10px] tracking-wider uppercase",
        ai ? "bg-accent text-on-accent" : "bg-ground/80 text-muted",
      )}
    >
      {ai ? "AI" : "Rules"}
    </span>
  );
}

function EpisodeTile({ ep, onOpen }: { ep: EpisodeRow; onOpen: () => void }) {
  const status = STATUS[ep.status];
  const busy = ep.status in BUSY_TEXT;
  return (
    <button onClick={onOpen} disabled={!ep.card_id} className="group flex flex-col gap-2 text-left disabled:cursor-default">
      <div className="relative">
        {ep.card_id && ep.version_id ? (
          <img
            src={cardImage(ep.card_id, ep.version_id, 400)}
            alt=""
            loading="lazy"
            className="aspect-video w-full rounded bg-raised object-cover group-hover:outline group-hover:outline-2 group-hover:outline-accent"
          />
        ) : (
          <Thumb path={ep.thumb} title={ep.title} dim={ep.waiting_title} w={400} h={225} fluid />
        )}
        {busy && (
          <span className="absolute inset-0 flex items-center justify-center gap-2 rounded bg-ground/55 text-xs text-text">
            <Spinner /> {BUSY_TEXT[ep.status]}
          </span>
        )}
        {status && !busy && (
          <span className="absolute top-2 left-2">
            <Pill tone={status.tone} onImage>
              {status.text}
            </Pill>
          </span>
        )}
        {ep.layout_source && !busy && <SourceChip source={ep.layout_source} />}
      </div>
      <div className="flex flex-col gap-0.5">
        <span className="font-mono text-[11px] text-muted">{epLabel(ep.season, ep.number)}</span>
        <span className={cx("truncate text-sm", ep.waiting_title ? "text-muted italic" : "text-text")}>
          {ep.waiting_title ? `${ep.title || "Untitled"} · waiting for the real title` : ep.title}
        </span>
        {ep.kometa_overlay && <span className="text-[11px] text-stale">Has a Kometa overlay label</span>}
      </div>
    </button>
  );
}

export function ShowDetail({ id, status }: { id: number; status: Status | null }) {
  const [data, setData] = useState<ShowDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [season, setSeason] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [styling, setStyling] = useState(false);
  const [approving, setApproving] = useState(false);
  const [sending, setSending] = useState(false);

  const load = useCallback(
    () =>
      api
        .get<ShowDetailResponse>(`/api/shows/${id}`)
        .then((d) => {
          setData(d);
          const asked = Number(new URLSearchParams(window.location.search).get("season"));
          const fromUrl = d.seasons.some((s) => s.season === asked) && window.location.search.includes("season=") ? asked : null;
          setSeason((cur) => cur ?? fromUrl ?? d.seasons[0]?.season ?? null);
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load this show.")),
    [id],
  );

  useEffect(() => {
    setData(null);
    setSeason(null);
    load();
  }, [load]);

  const all = data?.seasons.flatMap((s) => s.episodes) ?? [];
  const working = all.filter((e) => e.status in BUSY_TEXT).length;
  useEffect(() => {
    if (!working) return;
    const t = window.setTimeout(load, 2500);
    return () => window.clearTimeout(t);
  }, [data, working, load]);

  if (error) return <div className="px-10 py-9"><Banner tone="error" title={error} /></div>;
  if (!data)
    return (
      <div className="flex items-center gap-3 px-10 py-16 text-sm text-muted">
        <Spinner /> Loading…
      </div>
    );

  const { show, seasons } = data;
  const current = seasons.find((s) => s.season === season) ?? seasons[0];
  const waiting = all.filter((e) => e.waiting_title).length;
  const done = all.filter((e) => ["needs_review", "approved", "applied"].includes(e.status)).length;
  const todo = all.filter((e) => !e.waiting_title && ["none", "failed"].includes(e.status)).length;
  const ready = all.filter((e) => !e.waiting_title && e.version_id && ["needs_review", "stale"].includes(e.status)).length;

  const approved = all.filter((e) => e.status === "approved");
  const onPlex = all.filter((e) => ["applied", "stale", "taken_over"].includes(e.status)).length;
  const takenOver = all.filter((e) => e.status === "taken_over").length;

  const sendAll = async () => {
    const kometa = approved.filter((e) => e.kometa_overlay).length;
    const warn = kometa
      ? `\n\n${kometa} of them carry Kometa's "Overlay" label. Kometa may replace them on its next run.`
      : "";
    if (!window.confirm(`Send ${approved.length} approved cards to Plex? Each original is backed up first and each thumbnail is locked.${warn}`)) return;
    setSending(true);
    try {
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/apply`, {});
      setNotice(`${r.queued} cards are being sent to Plex.`);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't send the cards.");
    }
    setSending(false);
  };

  const restoreAll = async () => {
    if (!window.confirm(`Put the original Plex thumbnails back for ${onPlex} episodes of ${show.title}? Their thumbnails are unlocked again.`)) return;
    setSending(true);
    try {
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/restore`, {});
      setNotice(`${r.queued} originals are being put back.`);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't restore the originals.");
    }
    setSending(false);
  };

  const approveAll = async () => {
    if (!window.confirm(`Approve all ${ready} cards that are ready to review in ${show.title}? Nothing is sent to Plex yet.`)) return;
    setApproving(true);
    try {
      const r = await api.post<{ approved: number }>(`/api/shows/${show.id}/approve`, {});
      setNotice(`${r.approved} cards approved.`);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't approve the cards.");
    }
    setApproving(false);
  };

  const byAi = all.filter((e) => e.layout_source === "vision_model").length;
  const caps = status?.capabilities;

  const placement = data.placement;
  const layout = async (force: boolean, refreshTmdb = false) => {
    setBusy(true);
    try {
      if (placement.ai) {
        // Say what it costs before sending AI requests (one per card).
        const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?force=${force || refreshTmdb}`);
        const cost = aiCostText(n.ai_requests, n.model);
        const what = refreshTmdb ? "Laying out with fresh TMDB stills" : force ? "Redo all" : "Laying out";
        if (cost && !window.confirm(`${what} lays out ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} of ${show.title}. ${cost} Continue?`)) {
          setBusy(false);
          return;
        }
      }
      const r = await api.post<{ queued: number; skipped_waiting_title: number }>(`/api/shows/${show.id}/layout`, {
        force,
        refresh_tmdb: refreshTmdb,
      });
      setNotice(
        r.queued
          ? `${r.queued} episodes queued.${r.skipped_waiting_title ? ` ${r.skipped_waiting_title} skipped until they have a real title.` : ""}`
          : "Nothing to lay out.",
      );
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
    setBusy(false);
  };

  return (
    <div className="flex flex-col gap-7 px-10 py-9">
      <Link href="/" className="self-start text-sm text-muted hover:text-text">
        ← Library
      </Link>
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="flex items-end gap-6">
          <Poster path={show.poster} title={show.title} w={96} h={140} />
          <div className="flex flex-col gap-2.5">
            <h1 className="font-display text-[40px] leading-[42px] font-extrabold tracking-[-0.035em]">{show.title}</h1>
            <p className="text-sm text-muted">{[show.year, show.library_title, show.genres.slice(0, 3).join(", ")].filter(Boolean).join(" · ")}</p>
            <div className="flex flex-wrap gap-1.5">
              <Pill tone="muted">{all.length} episodes</Pill>
              {done > 0 && <Pill tone="review">{done} laid out</Pill>}
              {working > 0 && <Pill tone="stale">{working} in the queue</Pill>}
              {takenOver > 0 && <Pill tone="stale">{takenOver} replaced by another app</Pill>}
              {waiting > 0 && <Pill tone="muted">{waiting} waiting for title</Pill>}
              {show.tmdb_id ? <Pill tone="review">TMDB {show.tmdb_id}</Pill> : <Pill tone="stale">No TMDB match yet</Pill>}
            </div>
            <p className="text-xs text-muted">
              Where the text goes:{" "}
              <span className="text-text">
                {placement.fixed
                  ? "the show's fixed spot"
                  : placement.ai
                    ? `AI model${placement.model ? ` (${placement.model})` : ""}, one request per card`
                    : "built-in rules"}
              </span>
              {placement.mode === "default" && !placement.fixed && <> · the default from Settings</>}
              {!placement.ai && byAi > 0 && <> · {byAi} cards placed by AI (Redo to use the rules)</>}
            </p>
          </div>
        </div>
        <div className="flex gap-2.5">
          <Button onClick={() => setStyling(true)} title="Font, colour and label for this show's titles, designed by your AI model or by hand">
            Title style
          </Button>
          <Button
            onClick={() => layout(true, true)}
            busy={busy}
            disabled={!!working || !caps?.tmdb}
            title={
              !caps?.tmdb
                ? "Add a TMDB key in Settings first"
                : done > 0
                  ? "Download new stills from TMDB, then lay out every episode again"
                  : "Download new stills from TMDB, then lay out every episode"
            }
          >
            {done > 0 ? "Redo with fresh TMDB stills" : "Lay out with fresh TMDB stills"}
          </Button>
          {done > 0 && (
            <Button onClick={() => layout(true)} busy={busy} disabled={!!working}>
              Redo all
            </Button>
          )}
          {ready > 0 && (
            <Button
              onClick={approveAll}
              busy={approving}
              disabled={!!working}
              title="Mark every card that's ready to review as approved (nothing is sent to Plex yet)"
              className="border-approved/60 text-approved hover:bg-approved/10"
            >
              Approve all {ready}
            </Button>
          )}
          <Button variant="primary" onClick={() => layout(false)} busy={busy} disabled={!todo}>
            {todo ? `Lay out ${todo} episodes` : "All laid out"}
          </Button>
        </div>
      </div>

      {(done > 0 || onPlex > 0) && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-sm">
          <span className="text-muted">
            {approved.length} approved · {onPlex} on Plex
          </span>
          <Link href={`/shows/${show.id}/series`} className="text-text underline-offset-4 hover:underline">
            Series review
          </Link>
          <span className="flex-1" />
          {onPlex > 0 && (
            <Button variant="ghost" onClick={restoreAll} busy={sending} disabled={!!working} className="px-3 py-1.5 text-xs">
              Restore originals
            </Button>
          )}
          <Button
            variant="primary"
            onClick={sendAll}
            busy={sending}
            disabled={!approved.length || !!working}
            title="Back up each Plex thumbnail, upload the card and lock it"
            className="px-3.5 py-1.5 text-xs"
          >
            {approved.length ? `Send ${approved.length} to Plex` : "Nothing approved to send"}
          </Button>
        </div>
      )}

      {notice && <Banner tone="info" title={notice} />}

      <div className="flex flex-wrap gap-1 border-b border-line">
        {seasons.map((s) => (
          <button
            key={s.season}
            onClick={() => setSeason(s.season)}
            className={cx(
              "-mb-px border-b-2 px-3.5 py-2.5 text-sm",
              current?.season === s.season ? "border-accent font-semibold text-text" : "border-transparent text-muted hover:text-text",
            )}
          >
            {s.season === 0 ? "Specials" : `Season ${s.season}`}
            <span className="ml-1.5 font-mono text-[11px] text-muted">{s.episodes.length}</span>
          </button>
        ))}
      </div>

      {current && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-5">
          {current.episodes.map((ep) => (
            <EpisodeTile key={ep.id} ep={ep} onOpen={() => ep.card_id && navigate(`/cards/${ep.card_id}`)} />
          ))}
        </div>
      )}

      {styling && (
        <TitleStyleDialog
          showId={show.id}
          showTitle={show.title}
          aiModel={caps?.ai_model ?? null}
          onClose={() => setStyling(false)}
          onApplied={(m) => {
            setNotice(m);
            load();
          }}
        />
      )}
    </div>
  );
}
