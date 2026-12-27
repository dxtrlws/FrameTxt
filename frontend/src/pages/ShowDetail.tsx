import { useCallback, useEffect, useState } from "react";
import { aiCostText, api, ApiError, byHandText, cardImage, epLabel, flagText, freshStillsNext, freshStillsText, plexImage, type EpisodeRow, type FreshStills, type LayoutCount, type ShowDetailResponse, type Status } from "../api";
import { artistName, showsArtist, waitingText } from "../artist";
import { Link, navigate } from "../router";
import { Banner, Button, cx, Spinner, useMedia } from "../ui";
import { TitleStyleDialog } from "./TitleStyle";
import { usePosterColor } from "../posterColor";
import { useTheme } from "../theme";
import type { CSSProperties, ReactNode } from "react";
import { Poster, Thumb } from "./Library";
import { server, sendNote } from "../server";
import { ServerBoxes, ServerPills } from "./ServerPills";

const STATUS: Record<string, { text: string; tone: "muted" | "stale" | "review" | "approved" }> = {
  queued: { text: "Queued", tone: "muted" },
  generating: { text: "Laying out", tone: "stale" },
  needs_review: { text: "Ready to review", tone: "review" },
  approved: { text: "Approved", tone: "approved" },
  get applied() { return { text: `On ${server().label}`, tone: "approved" as const }; },
  get applying() { return { text: `Sending to ${server().label}`, tone: "muted" as const }; },
  restoring: { text: "Restoring", tone: "muted" },
  get stale() { return { text: `Changed in ${server().label}`, tone: "stale" as const }; },
  taken_over: { text: "Replaced by another app", tone: "stale" },
  failed: { text: "Failed", tone: "stale" },
};

/** The artist's card is on the server and there's nothing to pick. */
const theirs = (ep: EpisodeRow) => showsArtist(ep) && !ep.artist_pick;

/** Statuses about the main server: the server pills say these, so the picture doesn't repeat them. */
const ON_SERVER = new Set(["applied", "stale", "taken_over"]);

const BUSY_TEXT: Record<string, string> = {
  queued: "Queued",
  generating: "Laying out…",
  get applying() { return `Sending to ${server().label}…`; },
  restoring: "Restoring…",
};

/** Who chose where the text went: your AI model, or FrameTxt's built-in rules. */
export function SourceChip({ source }: { source: string }) {
  const ai = source === "vision_model";
  return (
    <span
      title={ai ? "Your AI model chose the spot" : "FrameTxt's built-in rules chose the spot"}
      className={cx(
        "absolute top-2.5 right-2.5 rounded-full px-2 py-0.5 text-[10px] font-bold tracking-wider uppercase",
        ai ? "bg-poster text-on-poster" : "bg-ground/80 text-muted",
      )}
    >
      {ai ? "AI" : "Rules"}
    </span>
  );
}

const DOT: Record<string, string> = {
  muted: "bg-queued",
  stale: "bg-stale",
  review: "bg-text",
  approved: "bg-approved",
};

/** With AURA in play for the show: an episode nobody has made a card for, with the button that lays it out. */
function MissingTile({ ep, onLayOut, pills }: { ep: EpisodeRow; onLayOut: () => void; pills?: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const wait = ep.artist_days_left;
  return (
    <div className="flex min-w-0 flex-col gap-2.5">
      <button
        onClick={() => {
          setBusy(true);
          onLayOut();
        }}
        disabled={busy}
        className={cx(
          "flex aspect-video w-full items-center justify-center gap-2 rounded-xl border border-dashed border-edge-strong text-sm font-semibold hover:bg-surface",
          wait ? "text-muted hover:text-text" : "text-text",
        )}
      >
        {busy && <Spinner />} {wait ? "Lay out now" : "Lay out"}
      </button>
      <div className="flex min-w-0 flex-col">
        <span className="truncate text-[15px] leading-5 font-bold text-text">{ep.title}</span>
        <span className="text-[13px] leading-[18px] text-muted">{epLabel(ep.season, ep.number)}</span>
        <span className={cx("text-xs leading-[18px] font-semibold", wait ? "text-muted" : "text-stale")}>{wait ? waitingText(wait) : "Missing"}</span>
        {pills}
      </div>
    </div>
  );
}

function EpisodeTile({ ep, onOpen, pills }: { ep: EpisodeRow; onOpen: () => void; pills?: ReactNode }) {
  const artist = showsArtist(ep);
  const status = STATUS[ep.status];
  const busy = ep.status in BUSY_TEXT;
  return (
    <div className="flex min-w-0 flex-col">
    <button
      onClick={onOpen}
      disabled={!ep.card_id && (!ep.waiting_title || artist)}
      title={ep.waiting_title && !artist ? "Lay it out with this title anyway" : undefined}
      className="group flex min-w-0 flex-col gap-2.5 text-left disabled:cursor-default">
      <div className="relative overflow-hidden rounded-xl ring-poster/0 transition group-enabled:group-hover:ring-2 group-enabled:group-hover:ring-poster">
        {!artist && ep.card_id && ep.version_id ? (
          <img src={cardImage(ep.card_id, ep.version_id, 400)} alt="" loading="lazy" className="aspect-video w-full bg-raised object-cover" />
        ) : (
          <Thumb path={ep.thumb} title={ep.title} dim={ep.waiting_title && !artist} w={400} h={225} fluid />
        )}
        {busy && (
          <span className="absolute inset-0 flex items-center justify-center gap-2 bg-ground/55 text-xs text-text">
            <Spinner /> {BUSY_TEXT[ep.status]}
          </span>
        )}
        {/* The season and episode are under the picture; with other servers, the pills say where the card is */}
        {status && !busy && !artist && !(pills && ON_SERVER.has(ep.status)) && (
          <span className="absolute right-2.5 bottom-2.5 flex items-center gap-1.5 rounded-full bg-ground/85 px-2 py-0.5 text-[11px] font-semibold text-text backdrop-blur-sm">
            <span className={cx("h-1.5 w-1.5 rounded-full", DOT[status.tone])} />
            {status.text}
          </span>
        )}
        {ep.layout_source && !busy && !artist && <SourceChip source={ep.layout_source} />}
      </div>
      <div className="flex min-w-0 flex-col">
        <span className={cx("truncate text-[15px] leading-5 font-bold", ep.waiting_title ? "text-muted italic" : "text-text")}>
          {ep.waiting_title ? `${ep.title || "Untitled"} · waiting for the real title` : ep.title}
        </span>
        <span className="text-[13px] leading-[18px] text-muted">{epLabel(ep.season, ep.number)}</span>
        {artist && <span className="text-xs leading-[18px] font-semibold text-artist">{ep.artist_pick ? "Pick a card" : "Artist card"}</span>}
        {!artist && !busy && ep.flags?.includes("pick_a_still") && <span className="text-xs leading-[18px] font-semibold text-stale">{flagText("pick_a_still")}</span>}
        {ep.kometa_overlay && <span className="text-[11px] text-stale">Has a Kometa overlay label</span>}
      </div>
    </button>
    {pills}
    </div>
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
  const [skipping, setSkipping] = useState(false);
  const [freshRun, setFreshRun] = useState<number | null>(null); // the Fresh TMDB stills this page has seen going
  const [askPutBack, setAskPutBack] = useState(false); // "Use AURA again" with FrameTxt's cards still over the artist's

  const posterSrc = plexImage(data?.show.poster ?? null, 300, 450);
  const color = usePosterColor(posterSrc);
  const light = useTheme() === "light";
  usePageGlow((light ? color?.glowLight : color?.glow) ?? null);
  const phone = !useMedia("(min-width: 768px)");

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
  const working = all.filter((e) => e.status in BUSY_TEXT).length || (data?.fresh_stills?.left ?? 0);
  useEffect(() => {
    if (data?.fresh_stills?.left) setFreshRun(data.fresh_stills.id);
    if (!working) return;
    const t = window.setTimeout(load, 2500);
    return () => window.clearTimeout(t);
  }, [data, working, load]);

  if (error) return <div className="px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9"><Banner tone="error" title={error} /></div>;
  if (!data)
    return (
      <div className="flex items-center gap-3 px-4 py-16 md:px-8 xl:px-10 text-sm text-muted">
        <Spinner /> Loading…
      </div>
    );

  const { show, seasons } = data;
  const fresh = data.fresh_stills?.id === freshRun ? data.fresh_stills : null;
  // Artists' cards from AURA (null: AURA is off or has nothing for this show)
  const aura = data.aura && !data.aura.off ? data.aura : null;
  const current = seasons.find((s) => s.season === season) ?? seasons[0];
  const seasonName = (n: number) => (n === 0 ? "Specials" : `Season ${n}`);
  const skippedSeasons = seasons.filter((s) => s.skipped);
  // Skipped: left out of laying out the show and of new episodes (laying out one by hand still works).
  const skips = (n: number) => show.skipped || seasons.some((s) => s.season === n && s.skipped);
  const waiting = all.filter((e) => e.waiting_title).length;
  const done = all.filter((e) => ["needs_review", "approved", "applied"].includes(e.status)).length;
  // Nobody has made a card: left out by the bulk buttons while the artist has time (`artist_days_left`).
  const noCard = (e: EpisodeRow) => !e.waiting_title && !theirs(e) && !skips(e.season) && ["none", "failed"].includes(e.status);
  const pills = (ep: EpisodeRow) =>
    data.servers.length > 0 && (
      <ServerPills
        ep={ep}
        servers={data.servers}
        onDone={(m) => {
          setNotice(m);
          load();
        }}
      />
    );
  const todo = all.filter((e) => noCard(e) && !e.artist_days_left).length;
  const covered = all.filter(theirs).length;
  const allArtists = all.length > 0 && all.every((e) => e.artist_covers); // also the ones waiting for a pick
  const missing = all.filter(noCard).length;
  const ready = all.filter((e) => !e.waiting_title && !showsArtist(e) && e.version_id && ["needs_review", "stale"].includes(e.status)).length;

  const approved = all.filter((e) => e.status === "approved");
  const onPlex = all.filter((e) => !e.artist_pick && ["applied", "stale", "taken_over"].includes(e.status)).length;
  const picks = all.filter((e) => e.artist_pick).length;
  const restorable = data.restorable; // on any server
  const everywhere = [server().label, ...data.servers.filter((s) => s.show_found).map((s) => s.name)];
  const places = everywhere.length > 1 ? `${everywhere.slice(0, -1).join(", ")} and ${everywhere[everywhere.length - 1]}` : everywhere[0];
  const takenOver = all.filter((e) => e.status === "taken_over").length;

  const sendAll = async () => {
    const kometa = approved.filter((e) => e.kometa_overlay).length;
    const warn = kometa
      ? `\n\n${kometa} of them carry Kometa's "Overlay" label. Kometa may replace them on its next run.`
      : "";
    if (!window.confirm(`Send ${approved.length} approved cards to ${server().label}?${sendNote(true)}${warn}`)) return;
    setSending(true);
    try {
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/apply`, {});
      setNotice(`${r.queued} cards are being sent to ${server().label}.`);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't send the cards.");
    }
    setSending(false);
  };

  const restoreAll = async () => {
    const keep = picks ? `\n\n${picks} waiting for you to pick a card ${picks === 1 ? "keeps" : "keep"} the artist's.` : "";
    if (!window.confirm(`Put the original thumbnails back on ${places} for ${restorable} ${restorable === 1 ? "episode" : "episodes"} of ${show.title}?${server().canLock ? " Their thumbnails are unlocked again." : ""}${keep}`)) return;
    setSending(true);
    try {
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/restore`, {});
      setNotice(`The originals are being put back (${r.queued} ${r.queued === 1 ? "episode" : "episodes"}).`);
      if (!fresh?.left) setFreshRun(null); // the old cards don't stay there
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't restore the originals.");
    }
    setSending(false);
  };

  const approveAll = async () => {
    if (!window.confirm(`Approve all ${ready} cards that are ready to review in ${show.title}? Nothing is sent to ${server().label} yet.`)) return;
    setApproving(true);
    try {
      const r = await api.post<{ approved: number }>(`/api/shows/${show.id}/approve`, {});
      setNotice(`${r.approved} cards approved.`);
      if (!fresh?.left) setFreshRun(null); // its cards don't wait in Review any more
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't approve the cards.");
    }
    setApproving(false);
  };

  const setSkip = async (skipped: boolean, seasonNo: number | null = null) => {
    setSkipping(true);
    try {
      const r = await api.put<{ cancelled: number }>(`/api/shows/${show.id}/skip`, { skipped, season: seasonNo });
      if (r.cancelled) setNotice(`${r.cancelled} ${r.cancelled === 1 ? "layout" : "layouts"} waiting in the queue cancelled.`);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't change that.");
    }
    setSkipping(false);
  };

  const byAi = all.filter((e) => e.layout_source === "vision_model").length;
  const caps = status?.capabilities;

  const placement = data.placement;
  const layout = async (force: boolean) => {
    setBusy(true);
    setFreshRun(null);
    try {
      if (placement.ai || force) {
        // Say first what it costs (one AI request per card) and which work of yours it replaces.
        const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?force=${force}`);
        const cost = aiCostText(n.ai_requests, n.model);
        const warnings = [byHandText(n.by_hand), cost].filter(Boolean).join(" ");
        const what = force ? "Lay out all again" : "Lay out";
        if (warnings && !window.confirm(`${what}: ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} of ${show.title}. ${warnings} Continue?`)) {
          setBusy(false);
          return;
        }
      }
      const r = await api.post<{ queued: number; skipped_waiting_title: number; skipped_show: number }>(`/api/shows/${show.id}/layout`, {
        force,
      });
      setNotice(
        r.queued
          ? `${r.queued} episodes queued.${r.skipped_waiting_title ? ` ${r.skipped_waiting_title} skipped until they have a real title.` : ""}`
          : r.skipped_show
            ? "Nothing to lay out. Skipped seasons are left out."
            : "Nothing to lay out.",
      );
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
    setBusy(false);
  };

  /** Fill this season's gaps (the ones not waiting for the artist). */
  const layOutMissing = async (seasonNo: number) => {
    setBusy(true);
    try {
      if (placement.ai) {
        const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?season=${seasonNo}`);
        const cost = aiCostText(n.ai_requests, n.model);
        if (cost && !window.confirm(`This lays out ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"}. ${cost} Continue?`)) {
          setBusy(false);
          return;
        }
      }
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/layout`, { season: seasonNo });
      setNotice(r.queued ? `${r.queued} ${r.queued === 1 ? "episode" : "episodes"} queued.` : "Nothing to lay out.");
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
    setBusy(false);
  };

  const layOutOne = async (ep: EpisodeRow) => {
    const cost = placement.ai ? aiCostText(1, placement.model) : null;
    if (!cost || window.confirm(`Lay out "${ep.title}"? ${cost}`)) {
      try {
        await api.post(`/api/episodes/${ep.id}/layout`, {});
      } catch (e) {
        setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
      }
    }
    await load();
  };

  /** Stop (or start again) going by AURA for this show. */
  const ignoreAura = async (off: boolean, putBack = false) => {
    if (off && !window.confirm(`Ignore AURA for ${show.title}? FrameTxt then treats its episodes as if no artist had made cards. Use this when the show's episodes are numbered differently in AURA.`)) return;
    try {
      const r = await api.put<{ queued: number }>(`/api/shows/${show.id}/aura`, { off, put_back: putBack });
      setAskPutBack(false);
      if (r.queued) setNotice(`The artist's cards are being put back (${r.queued} ${r.queued === 1 ? "episode" : "episodes"}).`);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't change that.");
    }
  };

  // An episode waiting for its real title: lay it out by hand with the title it has now.
  const layOutAnyway = async (ep: EpisodeRow) => {
    const cost = placement.ai ? aiCostText(1, placement.model) : null;
    const ask = `"${ep.title || "Untitled"}" looks like a placeholder title. Lay this episode out with it anyway?${cost ? ` ${cost}` : ""}`;
    if (!window.confirm(ask)) return;
    try {
      const r = await api.post<{ card_id: number | null }>(`/api/episodes/${ep.id}/layout`, {});
      if (r.card_id) navigate(`/cards/${r.card_id}`);
      else await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
  };

  /** Put TMDB's stills on the show's cards. The result comes with the page once every card had its turn. */
  const freshStills = async () => {
    setBusy(true);
    try {
      if (placement.ai) {
        const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?fresh=true`);
        const cost = aiCostText(n.ai_requests, n.model, true);
        if (cost && !window.confirm(`Fresh TMDB stills: ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} of ${show.title}. ${cost} Cards that stay the same don't use one. Continue?`)) {
          setBusy(false);
          return;
        }
      }
      const r = await api.post<{ fresh_stills: FreshStills }>(`/api/shows/${show.id}/layout`, { refresh_tmdb: true });
      setNotice(null);
      setFreshRun(r.fresh_stills.id);
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't look for TMDB stills.");
    }
    setBusy(false);
  };

  const pageStyle = {
    "--color-poster": (light ? color?.accentLight : color?.accent) ?? "var(--color-text)",
  } as CSSProperties;
  const notLaidOut = all.filter((e) => !e.waiting_title && !theirs(e) && ["none", "failed"].includes(e.status)).length;
  const toReview = all.filter((e) => ["needs_review", "stale"].includes(e.status)).length;
  // The show's actions: plain text buttons with an icon, split by thin lines (no pill box around them)
  const tool =
    "flex items-center gap-2.5 px-3 py-1.5 text-[15px] font-medium md:px-5 text-soft first:pl-0 hover:text-text disabled:cursor-not-allowed disabled:opacity-50 [&_svg]:text-muted [&:hover_svg]:text-text";
  const main = "flex items-center gap-2.5 px-3 py-1.5 text-[15px] font-bold md:px-5 text-text first:pl-0 enabled:hover:brightness-110 disabled:cursor-default";

  return (
    <div className="flex min-h-view flex-col gap-6 px-4 pt-5 pb-14 md:gap-9 md:px-8 md:pt-8 xl:px-10" style={pageStyle}>
      <Link href="/" className="self-start text-sm font-medium text-soft hover:text-text">
        ← Library
      </Link>
      <div className="flex flex-wrap items-start gap-6 md:gap-10">
        <div className="relative shrink-0">
          <Poster path={show.poster} title={show.title} w={phone ? 150 : 260} h={phone ? 225 : 390} className="rounded-2xl shadow-2xl shadow-black/40" />
          <span className="absolute -bottom-3 left-1/2 -translate-x-1/2 rounded-full bg-text px-3 py-1 text-[11px] font-extrabold whitespace-nowrap text-ground">
            IN {server().label.toUpperCase()}{show.library_title ? ` · ${show.library_title.toUpperCase()}` : ""}
          </span>
        </div>
        <div className="flex min-w-0 flex-1 basis-full flex-col gap-4 pt-1 md:min-w-[420px] md:basis-auto">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="font-display text-[40px] leading-[44px] font-extrabold tracking-[-0.04em] md:text-[64px] md:leading-[66px]">{show.title}</h1>
            {show.skipped && <span className="rounded-full border border-line px-2.5 py-0.5 text-xs font-semibold text-soft">Skipped</span>}
          </div>
          <p className="text-lg text-soft">
            {[show.year, `${seasons.length} ${seasons.length === 1 ? "season" : "seasons"}`, show.genres.slice(0, 3).join(", ")].filter(Boolean).join(" · ")}
            {" · "}
            {show.tmdb_id ? <span className="text-poster">TMDB {show.tmdb_id}</span> : <span className="text-stale">No TMDB match yet</span>}
          </p>
          {show.skipped && (
            <SkippedBar
              title="This show is skipped"
              text={`FrameTxt won't lay out its episodes, new or old. Cards already made stay as they are, in ${server().label} too.`}
              onUndo={() => setSkip(false)}
              busy={skipping}
            />
          )}
          <div className="flex flex-wrap gap-x-5 gap-y-2 text-[17px] font-bold">
            {covered > 0 && <span className="text-artist">{covered} artist {covered === 1 ? "card" : "cards"}</span>}
            {aura && missing > 0 && <span className="text-stale">{missing} missing</span>}
            {onPlex > 0 && <Count dot="bg-approved">{onPlex} sent to {server().label}</Count>}
            {approved.length > 0 && <Count dot="bg-approved/50">{approved.length} approved</Count>}
            {toReview > 0 && <Count dot="bg-text">{toReview} to review</Count>}
            {notLaidOut > 0 && !aura && <Count dot="bg-queued">{notLaidOut} not laid out</Count>}
            {working > 0 && <Count dot="bg-stale">{working} in the queue</Count>}
            {takenOver > 0 && <Count dot="bg-stale">{takenOver} replaced by another app</Count>}
            {waiting > 0 && <Count dot="bg-queued">{waiting} waiting for a title</Count>}
          </div>
          {data.aura && (
            <p className="text-[13px] leading-[18px] text-muted">
              {data.aura.off ? (
                "FrameTxt ignores AURA for this show."
              ) : all.some(showsArtist) ? (
                <>
                  Artist cards{data.aura.creator && ` by ${data.aura.creator}`}, from AURA. FrameTxt leaves those episodes alone.
                </>
              ) : (
                <>
                  AURA has a set{data.aura.creator && ` by ${data.aura.creator}`} for this show, but no title cards on {server().label} yet.
                </>
              )}{" "}
              <button onClick={() => (data.aura!.off && data.aura!.put_back > 0 ? setAskPutBack(true) : ignoreAura(!data.aura!.off))} className="font-semibold text-soft hover:text-text hover:underline">
                {data.aura.off ? "Use AURA again" : "Ignore AURA for this show"}
              </button>
            </p>
          )}
          {askPutBack && data.aura?.off && (
            <div role="group" aria-label="Use AURA again" className="flex flex-col gap-2.5 rounded-xl bg-raised px-4 py-3 text-sm">
              <span className="text-text">
                FrameTxt's cards went over the artist's for {data.aura.put_back} {data.aura.put_back === 1 ? "episode" : "episodes"}. Put the artist's{" "}
                {data.aura.put_back === 1 ? "card" : "cards"} back on {places}?
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" onClick={() => ignoreAura(false, true)} disabled={!!working} className="px-3.5 py-1.5 text-[13px]">
                  Put {data.aura.put_back === 1 ? "it" : "them"} back
                </Button>
                <Button variant="secondary" onClick={() => ignoreAura(false)} className="px-3.5 py-1.5 text-[13px]">
                  Leave FrameTxt's
                </Button>
                <Button variant="ghost" onClick={() => setAskPutBack(false)} className="px-3 py-1.5 text-[13px]">
                  Cancel
                </Button>
              </div>
            </div>
          )}
          {data.servers.length > 0 && (
            <ServerBoxes
              episodes={all}
              servers={data.servers}
              showId={show.id}
              showTitle={show.title}
              onDone={(m) => {
                setNotice(m);
                load();
              }}
            />
          )}
          <p className="max-w-[640px] text-[15px] leading-[26px] text-soft">
            Text goes where{" "}
            {placement.fixed
              ? "the show's fixed spot puts it"
              : placement.ai
                ? `your AI model${placement.model ? ` (${placement.model})` : ""} picks, one request per card`
                : "the built-in rules place it"}
            {placement.mode === "default" && !placement.fixed && ", using the default from Settings"}.
            {!show.skipped && skippedSeasons.length > 0 && <> Lay out all and new episodes leave out {skippedSeasons.map((s) => seasonName(s.season)).join(", ")} (skipped).</>}
            {!placement.ai && byAi > 0 && <> {byAi} cards were placed by AI (Lay out all again to use the rules).</>}
          </p>
          <div className="flex flex-wrap items-center self-start pt-1 [&>*+*]:border-l [&>*+*]:border-line">
            {ready > 0 ? (
              <button
                onClick={approveAll}
                disabled={approving || !!working}
                title={`Mark every card that's ready to review as approved (nothing is sent to ${server().label} yet)`}
                className={main}
              >
                <span className="text-poster">{approving ? <Spinner /> : <Check />}</span> Approve {ready}
              </button>
            ) : (
              <button onClick={() => layout(false)} disabled={busy || !todo} className={cx(main, todo > 0 && busy && "opacity-60")}>
                <span className="text-poster">{busy ? <Spinner /> : ToolIcon.grid}</span>
                {todo ? `Lay out ${todo} episodes` : show.skipped || notLaidOut > 0 ? "Nothing to lay out" : "All laid out"}
              </button>
            )}
            {ready > 0 && todo > 0 && (
              <button className={tool} onClick={() => layout(false)} disabled={busy}>
                {ToolIcon.grid} Lay out {todo}
              </button>
            )}
            <button className={tool} onClick={() => setStyling(true)} title="Font, colour and label for this show's titles, designed by your AI model or by hand">
              {ToolIcon.type} Title style
            </button>
            {aura?.suggest_style && (
              <button className={tool} onClick={() => navigate(`/shows/${show.id}/match`)} title="Find a title style close to the artist's cards, so filled-in episodes blend in">
                {ToolIcon.match} Match the artist's cards
              </button>
            )}
            <button
              className={tool}
              onClick={freshStills}
              disabled={busy || !!working || !caps?.tmdb || allArtists}
              title={
                !caps?.tmdb
                  ? "Add a TMDB key in Settings first"
                  : allArtists
                    ? "Every episode has an artist's card, and those are left alone"
                    : "Put TMDB's stills on this show's cards. Cards you changed by hand stay as they are."
              }
            >
              {ToolIcon.stills} Fresh TMDB stills
            </button>
            {done > 0 && (
              <button className={tool} onClick={() => layout(true)} disabled={busy || !!working}>
                {ToolIcon.redo} Lay out all again
              </button>
            )}
            {!show.skipped && (
              <button
                className={tool}
                onClick={() => setSkip(true)}
                disabled={skipping}
                title="Leave this show out of layouts: no new cards, and nothing is laid out again. Cards already made stay."
              >
                {ToolIcon.skip} Skip show
              </button>
            )}
          </div>
          {(done > 0 || restorable > 0) && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Link href={`/shows/${show.id}/series`} className="rounded-full px-3 py-1.5 font-semibold text-text hover:bg-raised">
                Series review
              </Link>
              {approved.length > 0 && (
                <Button onClick={sendAll} busy={sending} disabled={!!working} title={`Back up each original and upload the card${server().canLock ? " and lock it" : ""}`} className="px-3.5 py-1.5 text-[13px]">
                  Send {approved.length} to {server().label}
                </Button>
              )}
              {restorable > 0 && (
                <Button variant="ghost" onClick={restoreAll} busy={sending} disabled={!!working} className="px-3 py-1.5 text-[13px]">
                  Restore originals
                </Button>
              )}
            </div>
          )}
        </div>
      </div>

      {notice && <Banner tone="info" title={notice} />}
      {fresh && (
        <Banner tone="info" title={fresh.left ? `Looking for stills on TMDB: ${fresh.left} to go` : `Fresh TMDB stills: ${freshStillsText(fresh)}`}>
          {!fresh.left && freshStillsNext(fresh, server().label)}
        </Banner>
      )}

      {/* Seasons: plain tabs on a thin line; the open one is underlined in the poster's colour, with its episode count */}
      {/* On a phone they scroll sideways. Nothing may hang below the row there: it would scroll up and down too. */}
      <div className="-mb-3 flex gap-x-7 overflow-x-auto overflow-y-hidden border-b border-line md:flex-wrap md:overflow-visible">
        {seasons.map((s) => {
          const on = current?.season === s.season;
          return (
            <button
              key={s.season}
              onClick={() => setSeason(s.season)}
              title={`${s.episodes.length} ${s.episodes.length === 1 ? "episode" : "episodes"}`}
              className={cx(
                "relative flex shrink-0 items-baseline md:-mb-px gap-2 border-b-2 pt-1 pb-3 text-[18px] font-semibold tracking-[-0.01em]",
                on ? "border-poster text-text" : "border-transparent text-subtle hover:text-text",
              )}
            >
              {seasonName(s.season)}
              {on && <span className="text-[15px] font-medium text-subtle tabular-nums">{aura && s.episodes.some(theirs) ? `${s.episodes.filter(theirs).length} of ${s.episodes.length}` : s.episodes.length}</span>}
              {s.skipped && <span className="text-[13px] font-semibold text-subtle">Skipped</span>}
            </button>
          );
        })}
        {current && !show.skipped && !current.skipped && (
          <button
            onClick={() => setSkip(true, current.season)}
            disabled={skipping}
            title={`Leave ${seasonName(current.season)} out when the show is laid out, and when new episodes arrive`}
            className="ml-auto flex shrink-0 items-center gap-1.5 self-center rounded-full px-2.5 py-1 text-[13px] font-semibold text-muted hover:text-text disabled:opacity-50 [&_svg]:h-3.5 [&_svg]:w-3.5"
          >
            {ToolIcon.skip} Skip {seasonName(current.season)}
          </button>
        )}
      </div>

      {current && current.skipped && !show.skipped && (
        <SkippedBar
          title={`${seasonName(current.season)} is skipped`}
          text="New episodes aren't laid out, and laying out the show leaves it alone. You can still lay out one episode by hand."
          onUndo={() => setSkip(false, current.season)}
          busy={skipping}
        />
      )}

      {aura && current && covered > 0 && (
        <MissingBar episodes={current.episodes.filter(noCard)} creator={aura.creator} onLayOut={() => layOutMissing(current.season)} busy={busy} />
      )}

      {current && (
        <div className={cx("grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-x-[18px] gap-y-6", skips(current.season) && "opacity-60")}>
          {current.episodes.map((ep) =>
            aura && ep.status === "none" && noCard(ep) ? (
              <MissingTile key={ep.id} ep={ep} onLayOut={() => layOutOne(ep)} pills={pills(ep)} />
            ) : (
            <EpisodeTile
              key={ep.id}
              ep={ep}
              onOpen={() => (ep.waiting_title ? layOutAnyway(ep) : ep.card_id && navigate(`/cards/${ep.card_id}`))}
              pills={pills(ep)}
            />
            ),
          )}
        </div>
      )}

      {styling && (
        <TitleStyleDialog
          showId={show.id}
          showTitle={show.title}
          aiModel={caps?.ai_model ?? null}
          artist={aura?.suggest_style ? aura.creator : null}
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

function Count({ dot, children }: { dot: string; children: ReactNode }) {
  return (
    <span className="flex items-center gap-2">
      <span className={cx("h-2 w-2 rounded-full", dot)} />
      {children}
    </span>
  );
}

function Check() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden>
      <path d="m4 13 5 5L20 6" fill="none" stroke="currentColor" strokeWidth="2.6" />
    </svg>
  );
}

const svg = { width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", strokeWidth: 1.6, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;

/** Icons for the show's actions. */
const ToolIcon = {
  grid: (
    <svg {...svg}>
      <rect x="3" y="3" width="5.5" height="5.5" rx="1" />
      <rect x="11.5" y="3" width="5.5" height="5.5" rx="1" />
      <rect x="3" y="11.5" width="5.5" height="5.5" rx="1" />
      <rect x="11.5" y="11.5" width="5.5" height="5.5" rx="1" />
    </svg>
  ),
  type: (
    <svg {...svg}>
      <path d="M4 4.5h12M10 4.5v11.5M7.5 16h5" />
    </svg>
  ),
  stills: (
    <svg {...svg}>
      <path d="M15.5 8A6 6 0 0 0 4.7 5.3L3.5 6.5M3.5 3.5v3h3M4.5 12a6 6 0 0 0 10.8 2.7l1.2-1.2M16.5 16.5v-3h-3" />
    </svg>
  ),
  match: (
    <svg {...svg}>
      <rect x="3" y="3" width="9" height="7" rx="1.2" />
      <path d="M8 13v2.8A1.2 1.2 0 0 0 9.2 17h6.6a1.2 1.2 0 0 0 1.2-1.2v-4.6a1.2 1.2 0 0 0-1.2-1.2H15" />
    </svg>
  ),
  redo: (
    <svg {...svg}>
      <path d="M16 10a6 6 0 1 1-1.8-4.3M16 3.5v3h-3" />
    </svg>
  ),
  skip: (
    <svg {...svg}>
      <circle cx="10" cy="10" r="7" />
      <path d="M5 15 15 5" />
    </svg>
  ),
};

/** Says a show or season is skipped, with the button that stops skipping it. */
function SkippedBar({ title, text, onUndo, busy }: { title: string; text: string; onUndo: () => void; busy: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2 rounded-xl bg-surface px-4 py-3">
      <span className="text-muted">{ToolIcon.skip}</span>
      <div className="flex min-w-[220px] flex-1 flex-col gap-0.5">
        <span className="text-sm font-semibold text-text">{title}</span>
        <span className="text-[13px] leading-[18px] text-muted">{text}</span>
      </div>
      <Button variant="ghost" onClick={onUndo} busy={busy} className="px-3.5 py-1.5 text-[13px]">
        Don't skip
      </Button>
    </div>
  );
}

/** This season's episodes without an artist's card, with the button that fills them in. */
function MissingBar({ episodes, creator, onLayOut, busy }: { episodes: EpisodeRow[]; creator: string; onLayOut: () => void; busy: boolean }) {
  if (!episodes.length) return null;
  const waits = episodes.filter((e) => e.artist_days_left);
  const ready = episodes.length - waits.length;
  const days = Math.max(0, ...waits.map((e) => e.artist_days_left ?? 0));
  const number = (n: number, start = false) => {
    const w = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"][n] ?? String(n);
    return start ? w[0].toUpperCase() + w.slice(1) : w;
  };
  const waiting = `${number(waits.length, true)} arrived lately, so FrameTxt is giving ${artistName(creator)} ${waits.length > 1 ? "up to " : ""}${days} more ${days === 1 ? "day" : "days"}.`;
  const text = !waits.length
    ? `${episodes.length === 1 ? "It's" : "They're"} ready to fill in.`
    : ready
      ? `${waiting} The other ${ready === 1 ? "one is" : `${number(ready)} are`} ready to fill in.`
      : waiting;
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-3 rounded-lg bg-surface px-4 py-3.5">
      <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" className="shrink-0 text-stale" aria-hidden>
        <rect x="2" y="4.5" width="16" height="11" rx="2" strokeDasharray="3 2" />
        <path d="M10 7.5v5M7.5 10h5" strokeLinecap="round" />
      </svg>
      <div className="flex min-w-[220px] flex-1 flex-col gap-0.5">
        <span className="text-[15px] font-bold text-text">
          {episodes.length} {episodes.length === 1 ? "episode has" : "episodes have"} no artist card
        </span>
        <span className="text-[13px] leading-[18px] text-muted">{text}</span>
      </div>
      {ready > 0 && (
        <Button variant="primary" onClick={onLayOut} busy={busy} className="max-md:w-full">
          Lay out {ready} missing
        </Button>
      )}
    </div>
  );
}

/** Light the window-wide glow (see body::before in index.css) while this page is open. */
function usePageGlow(glow: string | null) {
  useEffect(() => {
    const root = document.documentElement.style;
    if (!glow) {
      root.setProperty("--page-glow-on", "0");
      return;
    }
    root.setProperty(
      "--page-glow",
      `radial-gradient(1500px 1150px at 0% 0%, ${glow}b3 0%, ${glow}73 30%, ${glow}26 58%, transparent 80%)`,
    );
    root.setProperty("--page-glow-on", "1");
    return () => root.setProperty("--page-glow-on", "0");
  }, [glow]);
}
