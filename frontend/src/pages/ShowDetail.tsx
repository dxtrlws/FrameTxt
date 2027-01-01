import { ArrowLeft, Ban, Check, ChevronDown, CircleCheck, Image, LayoutGrid, Palette, RefreshCw, Send, Type, Undo2 } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { aiCostText, api, ApiError, byHandText, freshStillsNext, freshStillsText, kometaText, oneCardCost, plexImage, type EpisodeRow, type FreshStills, type LayoutCount, type ShowDetailResponse, type Status } from "../api";
import { confirm } from "../confirm";
import { artistName, showsArtist } from "../artist";
import { BlurFade } from "../components/magicui/blur-fade";
import { NumberTicker } from "../components/magicui/number-ticker";
import { Checkbox } from "../components/ui/checkbox";
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "../components/ui/menu";
import { Segmented } from "../components/ui/segmented";
import { Select } from "../components/ui/select";
import { Slider } from "../components/ui/slider";
import { Link, navigate, useSearch } from "../router";
import { Banner, Button, cx, Dialog, Spinner, useMedia, windowOpen } from "../ui";
import { TitleStyleDialog } from "./TitleStyle";
import { usePosterColor } from "../posterColor";
import { useTheme } from "../theme";
import type { CSSProperties, ReactNode } from "react";
import { Poster } from "./Library";
import { libraryAddress } from "../libraryPlace";
import { save, saved } from "../saved";
import { server, sendNote } from "../server";
import { BUSY, canTick, EpisodeCard, MissingTile, needsCheck, onlyTheirs, TickAll, TickedBar, useTicks } from "./SeasonGrid";
import { everywhereText, ServerBoxes, ServerPills } from "./ServerPills";

/** The artist's card is on the server and there's nothing to pick. */
const theirs = (ep: EpisodeRow) => showsArtist(ep) && !ep.artist_pick;

const WIDTH_KEY = "frametxt.cardWidth";
const NARROWEST = 180;
const WIDEST = 520;

/** What quick search can start here (`?do=`), once the page knows what there is. */
type Todo = "approve" | "send" | "layout" | "style";

export function ShowDetail({ id, status, onChanged }: { id: number; status: Status | null; onChanged: () => void }) {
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

  const [view, setView] = useState<"new" | "original">("new");
  const [checkOnly, setCheckOnly] = useState(false);
  const [width, setWidthState] = useState(() => Math.min(WIDEST, Math.max(NARROWEST, Number(saved(WIDTH_KEY)) || 250)));
  const setWidth = (w: number) => {
    save(WIDTH_KEY, String(w));
    setWidthState(w);
  };
  const search = useSearch();
  const from = Number(search.get("card")) || null; // the card you were on in Review, which the way back goes to

  const posterSrc = plexImage(data?.show.poster ?? null, 300, 450);
  const color = usePosterColor(posterSrc);
  const light = useTheme() === "light";
  usePageGlow((light ? color?.glowLight : color?.glow) ?? null);
  const phone = !useMedia("(min-width: 768px)");

  const asking = useRef(false); // an untitled episode's question is on its way, or open
  const here = useRef(true); // false once the page is left: nothing is asked then
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  const loads = useRef(0);
  /** False when it couldn't be loaded, or a newer load has started: only the last one counts. What was there stays, unless
   * the show is gone. */
  const load = useCallback(
    (): Promise<boolean> => {
      const mine = ++loads.current;
      return api
        .get<ShowDetailResponse>(`/api/shows/${id}`)
        .then((d) => {
          if (loads.current !== mine) return false;
          setData(d);
          setError(null);
          const asked = Number(new URLSearchParams(window.location.search).get("season"));
          const fromUrl = d.seasons.some((s) => s.season === asked) && window.location.search.includes("season=") ? asked : null;
          const card = Number(new URLSearchParams(window.location.search).get("card"));
          const ofCard = card ? d.seasons.find((s) => s.episodes.some((e) => e.card_id === card))?.season : undefined;
          setSeason((cur) => cur ?? fromUrl ?? ofCard ?? d.seasons[0]?.season ?? null);
          return true;
        })
        .catch((e) => {
          if (loads.current !== mine) return false;
          if (e instanceof ApiError && e.status === 404) setData(null);
          setError(e instanceof ApiError ? e.message : "Couldn't load this show.");
          return false;
        });
    },
    [id],
  );

  useEffect(() => {
    load();
  }, [load]);
  /** After doing something here: the page, and the counts in the sidebar. */
  const reload = async () => {
    await load();
    onChanged();
  };

  const all = data?.seasons.flatMap((s) => s.episodes) ?? [];
  const working = all.filter((e) => BUSY.includes(e.status)).length || (data?.fresh_stills?.left ?? 0);
  useEffect(() => {
    if (data?.fresh_stills?.left) setFreshRun(data.fresh_stills.id);
    if (!working) return;
    let t = 0;
    const again = () => {
      t = window.setTimeout(async () => {
        if (!(await load()) && t) again(); // until it works
      }, 2500);
    };
    again();
    return () => {
      window.clearTimeout(t);
      t = 0;
    };
  }, [data, working, load]);

  const { ticked, tick, tickAll, clear } = useTicks(
    all.filter((e) => !checkOnly || needsCheck(e)),
    (data?.seasons.find((s) => s.season === season)?.episodes ?? []).filter((e) => !checkOnly || needsCheck(e)),
  );

  // From Review: G goes back to the one card.
  const back = from ? `/review?show=${id}&card=${from}` : null;
  useEffect(() => {
    if (!back) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "g" || e.ctrlKey || e.metaKey || e.altKey || windowOpen() || (e.target as HTMLElement | null)?.closest("input, textarea, select, [contenteditable]")) return;
      e.preventDefault();
      navigate(back, true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [back]);

  // What quick search asked for, once: the address loses it, so going back or loading again doesn't ask again.
  const start = useRef<(what: Todo) => void>(() => undefined);
  const wanted = search.get("do") as Todo | null;
  const loaded = data?.show.id === id;
  useEffect(() => {
    if (!wanted || !loaded) return;
    navigate(window.location.pathname, true);
    start.current(wanted);
  }, [wanted, loaded]);

  if (error && !data) return <div className="px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9"><Banner tone="error" title={error} /></div>;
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
  // Skipped: left out of laying out the show and of new episodes (laying out one by hand still works).
  const skips = (n: number) => show.skipped || seasons.some((s) => s.season === n && s.skipped);
  const waiting = all.filter((e) => e.waiting_title).length;
  const done = all.filter((e) => ["needs_review", "approved", "applied"].includes(e.status)).length;
  // Nobody has made a card: left out by the bulk buttons while the artist has time (`artist_days_left`).
  const noCard = (e: EpisodeRow) => !e.waiting_title && !theirs(e) && !skips(e.season) && ["none", "failed"].includes(e.status);
  const pills = (ep: EpisodeRow) =>
    data.servers.length > 0 && everywhereText(ep) === null ? (
      <ServerPills
        ep={ep}
        servers={data.servers}
        onDone={(m) => {
          setNotice(m);
          void reload();
        }}
      />
    ) : undefined;
  const todo = all.filter((e) => noCard(e) && !e.artist_days_left).length;
  const covered = all.filter(theirs).length;
  const allArtists = all.length > 0 && all.every((e) => e.artist_covers); // also the ones waiting for a pick
  const missing = all.filter(noCard).length;
  const ready = all.filter(canTick).length;

  const approved = all.filter((e) => e.status === "approved");
  const sent = all.filter((e) => !e.artist_pick && ["applied", "stale", "taken_over"].includes(e.status));
  const picks = all.filter((e) => e.artist_pick).length;
  const restorable = data.restorable; // on any server
  const everywhere = [server().label, ...data.servers.filter((s) => s.show_found).map((s) => s.name)];
  const and = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0]);
  const places = and(everywhere);
  // The servers that have every card that was sent
  const upToDate = data.servers.filter((s) => sent.every((e) => e.others?.some((o) => o.server_id === s.server_id && o.found && o.state === "sent" && o.sent_version_id === e.version_id)));
  const takenOver = all.filter((e) => e.status === "taken_over").length;

  /** Send the approved cards, of one season or the whole show. */
  const sendApproved = async (seasonNo: number | null = null) => {
    const cards = approved.filter((e) => seasonNo == null || e.season === seasonNo);
    const n = `${cards.length} ${cards.length === 1 ? "card" : "cards"}`;
    if (!(await confirm({
      title: `Send ${cards.length} approved ${cards.length === 1 ? "card" : "cards"} to ${server().label}?`,
      text: `Every approved card in ${seasonNo == null ? show.title : seasonName(seasonNo)}.${sendNote(true)}`,
      warning: kometaText(cards.filter((e) => e.kometa_overlay).length),
      action: `Send ${n}`,
    }))) return;
    setSending(true);
    try {
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/apply`, seasonNo == null ? {} : { season: seasonNo });
      setNotice(`${r.queued} ${r.queued === 1 ? "card is" : "cards are"} being sent to ${server().label}.`);
      await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't send the cards.");
    }
    setSending(false);
  };

  const restoreAll = async () => {
    const keep = picks ? ` ${picks} waiting for you to pick a card ${picks === 1 ? "keeps" : "keep"} the artist's.` : "";
    if (!(await confirm({
      title: "Put the originals back?",
      text: `${restorable} ${restorable === 1 ? "episode" : "episodes"} of ${show.title} on ${places} ${restorable === 1 ? "gets its original thumbnail" : "get their original thumbnails"} back.${server().canLock ? ` ${restorable === 1 ? "Its thumbnail is" : "Their thumbnails are"} unlocked again.` : ""}${keep}`,
      action: `Put back ${restorable} ${restorable === 1 ? "original" : "originals"}`,
      danger: true,
    }))) return;
    setSending(true);
    try {
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/restore`, {});
      setNotice(`The originals are being put back (${r.queued} ${r.queued === 1 ? "episode" : "episodes"}).`);
      if (!fresh?.left) setFreshRun(null); // the old cards don't stay there
      await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't restore the originals.");
    }
    setSending(false);
  };

  /** Approve the cards ready to review, of one season or the whole show. */
  const approveReady = async (seasonNo: number | null = null) => {
    const n = all.filter((e) => canTick(e) && (seasonNo == null || e.season === seasonNo)).length;
    const cards = `${n} ${n === 1 ? "card" : "cards"}`;
    if (!(await confirm({
      title: `Approve ${cards}?`,
      text: `Every card that's ready to review in ${seasonNo == null ? show.title : seasonName(seasonNo)}. Nothing is sent to ${server().label} yet.`,
      action: `Approve ${cards}`,
    }))) return;
    setApproving(true);
    try {
      const r = await api.post<{ approved: number }>(`/api/shows/${show.id}/approve`, seasonNo == null ? {} : { season: seasonNo });
      setNotice(`${r.approved} ${r.approved === 1 ? "card" : "cards"} approved.`);
      if (!fresh?.left) setFreshRun(null); // its cards don't wait in Review any more
      await reload();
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
      await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't change that.");
    }
    setSkipping(false);
  };

  const caps = status?.capabilities;

  // What a layout costs is asked just before it, not read off this page: AI placement can be on since.
  /** `ask`: from quick search, which always asks first. */
  const layout = async (force: boolean, ask = false) => {
    setBusy(true);
    setFreshRun(null);
    try {
      // Say first what it costs (one AI request per card) and which work of yours it replaces.
      const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?force=${force}`);
      const cost = aiCostText(n.ai_requests, n.model);
      const warning = byHandText(n.by_hand);
      const question = {
        title: `Lay out ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"}${force ? " again" : ""}?`,
        text: `In ${show.title}.`,
        warning,
        cost,
        action: `Lay out ${n.episodes}${force ? " again" : ""}`,
        loses: !!warning,
      };
      if ((warning || cost || (ask && n.episodes > 0)) && !(await confirm(question))) {
        setBusy(false);
        return;
      }
      const r = await api.post<{ queued: number; skipped_waiting_title: number; skipped_show: number }>(`/api/shows/${show.id}/layout`, {
        force,
      });
      setNotice(
        r.queued
          ? `${r.queued} ${r.queued === 1 ? "episode" : "episodes"} queued.${r.skipped_waiting_title ? ` ${r.skipped_waiting_title} skipped until they have a real title.` : ""}`
          : r.skipped_show
            ? "Nothing to lay out. Skipped seasons are left out."
            : "Nothing to lay out.",
      );
      await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
    setBusy(false);
  };

  /** Fill this season's gaps (the ones not waiting for the artist). */
  const layOutMissing = async (seasonNo: number) => {
    setBusy(true);
    try {
      const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?season=${seasonNo}`);
      const cost = aiCostText(n.ai_requests, n.model);
      if (cost && !(await confirm({ title: `Lay out ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"}?`, cost, action: `Lay out ${n.episodes}` }))) {
        setBusy(false);
        return;
      }
      const r = await api.post<{ queued: number }>(`/api/shows/${show.id}/layout`, { season: seasonNo });
      setNotice(r.queued ? `${r.queued} ${r.queued === 1 ? "episode" : "episodes"} queued.` : "Nothing to lay out.");
      await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
    setBusy(false);
  };

  const layOutOne = async (ep: EpisodeRow) => {
    try {
      const cost = await oneCardCost(show.id);
      if (cost && !here.current) return;
      if (!cost || (await confirm({ title: `Lay out "${ep.title}"?`, cost, action: "Lay out" }))) await api.post(`/api/episodes/${ep.id}/layout`, {});
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    }
    await reload();
  };

  /** Stop (or start again) going by AURA for this show. */
  const ignoreAura = async (off: boolean, putBack = false) => {
    if (off && !(await confirm({
      title: `Ignore AURA for ${show.title}?`,
      text: "FrameTxt then treats its episodes as if no artist had made cards. Use this when the show's episodes are numbered differently in AURA.",
      action: "Ignore AURA",
    }))) return;
    try {
      const r = await api.put<{ queued: number }>(`/api/shows/${show.id}/aura`, { off, put_back: putBack });
      setAskPutBack(false);
      if (r.queued) setNotice(`The artist's cards are being put back (${r.queued} ${r.queued === 1 ? "episode" : "episodes"}).`);
      await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't change that.");
    }
  };

  /** Lay one episode out by hand after asking, and go to its card. */
  const askAndLayOut = async (ep: EpisodeRow, question: { title: string; text: string; action: string }) => {
    if (asking.current) return; // a double-click
    asking.current = true;
    try {
      const cost = await oneCardCost(show.id);
      if (!here.current) return;
      if (!(await confirm({ ...question, cost }))) return;
      const r = await api.post<{ card_id: number | null }>(`/api/episodes/${ep.id}/layout`, {});
      if (r.card_id) navigate(`/cards/${r.card_id}`);
      else await reload();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't queue the layout.");
    } finally {
      asking.current = false;
    }
  };

  /** Put TMDB's stills on the show's cards. The result comes with the page once every card had its turn. */
  const freshStills = async () => {
    setBusy(true);
    try {
      const n = await api.get<LayoutCount>(`/api/shows/${show.id}/layout/count?fresh=true`);
      const cost = aiCostText(n.ai_requests, n.model, true);
      if (cost && !(await confirm({ title: "Look for fresh TMDB stills?", text: `For ${n.episodes} ${n.episodes === 1 ? "episode" : "episodes"} of ${show.title}.`, cost: `${cost} Cards that stay the same don't use one.`, action: "Look for stills" }))) {
        setBusy(false);
        return;
      }
      const r = await api.post<{ fresh_stills: FreshStills }>(`/api/shows/${show.id}/layout`, { refresh_tmdb: true });
      setNotice(null);
      setFreshRun(r.fresh_stills.id);
      await reload();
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
  const label = server().label;

  start.current = (what) => {
    if (what === "style") setStyling(true);
    else if (working && what !== "layout") setNotice("Wait until the queue is done, then try again.");
    else if (what === "approve") ready ? void approveReady() : setNotice("Nothing in this show can be approved now.");
    else if (what === "send") approved.length ? void sendApproved() : setNotice("Nothing in this show is waiting to be sent.");
    else if (what === "layout") void layout(false, true);
  };

  // The next step is the one white button; what else can be done is in More.
  const next = ready > 0 ? "approve" : approved.length > 0 ? "send" : todo > 0 ? "layout" : null;
  const nextButton = next === "approve" ? (
    <Button variant={ticked.size ? "secondary" : "primary"} onClick={() => approveReady()} busy={approving} disabled={!!working} title={`Nothing is sent to ${label} yet`}>
      {!approving && <Check className="size-4" aria-hidden />} Approve {ready}
    </Button>
  ) : next === "send" ? (
    <Button variant="primary" onClick={() => sendApproved()} busy={sending} disabled={!!working} title={`Backs up each original and uploads the card${server().canLock ? ", and locks it" : ""}`}>
      {!sending && <Send className="size-4" aria-hidden />} Send {approved.length} to {label}
    </Button>
  ) : next === "layout" ? (
    <Button variant="primary" onClick={() => layout(false)} busy={busy}>
      {!busy && <LayoutGrid className="size-4" aria-hidden />} Lay out {todo}
    </Button>
  ) : null;
  const queueNote = working ? "Wait until the queue is done" : undefined;
  const stillsOff = !caps?.tmdb ? "Add a TMDB key in Settings first" : allArtists ? "Every episode has an artist's card, and those are left alone" : queueNote;

  const eps = current?.episodes ?? [];
  const shown = eps.filter((e) => !checkOnly || needsCheck(e));
  const checks = all.filter(needsCheck).length;
  const cardsHere = eps.filter((e) => e.card_id && !theirs(e));
  const approvedHere = cardsHere.filter((e) => ["approved", "applied"].includes(e.status)).length;
  const readyHere = eps.filter(canTick).length;
  const sendHere = eps.filter((e) => e.status === "approved").length;
  const elsewhere = [...ticked].filter((c) => !eps.some((e) => e.card_id === c)).length;
  const open = (ep: EpisodeRow) => {
    const placeholder = ep.waiting_title ? `"${ep.title || "Untitled"}" looks like a placeholder title.` : "";
    if (onlyTheirs(ep))
      void askAndLayOut(ep, {
        title: `Make a FrameTxt card for "${ep.title || "Untitled"}"?`,
        text: `The artist's card stays on ${label} until you choose FrameTxt's. ${placeholder}`.trim(),
        action: "Make a card",
      });
    else if (ep.waiting_title && !showsArtist(ep)) void askAndLayOut(ep, { title: "Lay out with this title?", text: placeholder, action: "Lay out anyway" });
    else if (!ep.card_id) return;
    // From Review, a card still waiting opens there again.
    else if (from && (canTick(ep) || ep.artist_pick)) navigate(`/review?show=${show.id}&card=${ep.card_id}`);
    else navigate(`/cards/${ep.card_id}`);
  };
  const quietAction = "font-semibold text-muted hover:text-text disabled:opacity-50";
  const drawn = width * 1.4 > 480 ? 640 : 480; // sharp at any width the grid stretches it to

  return (
    <div className="flex min-h-view flex-col gap-6 px-4 pt-5 pb-14 md:px-8 md:pt-8" style={pageStyle}>
      <Link href={back ?? libraryAddress()} className="flex items-center gap-2.5 self-start text-[13px] font-medium text-soft hover:text-text">
        <ArrowLeft className="size-4" aria-hidden /> {back ? "Back to the card" : "Library"}
        {back && <kbd className="rounded border border-edge px-1.5 font-mono text-[10px] leading-4 text-muted max-md:hidden">G</kbd>}
      </Link>
      <BlurFade key={show.id} className="flex items-end gap-4 md:gap-7">
        <Poster path={show.poster} title={show.title} w={phone ? 92 : 138} h={phone ? 138 : 200} className="rounded-lg shadow-xl shadow-black/30" />
        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="font-display text-[28px] leading-8 font-extrabold tracking-[-0.04em] [overflow-wrap:anywhere] md:text-[48px] md:leading-[52px]">{show.title}</h1>
            {show.skipped && <span className="rounded-full border border-edge px-2.5 py-0.5 text-xs font-semibold text-soft">Skipped</span>}
          </div>
          <p className="text-sm leading-5 text-soft md:text-[15px]">
            {[show.year, `${seasons.length} ${seasons.length === 1 ? "season" : "seasons"}`, show.genres.slice(0, 2).join(", "), (status?.libraries_enabled ?? 1) > 1 && show.library_title, data.placement.ai && "Text placed by AI"].filter(Boolean).join(" · ")}
            {!show.tmdb_id && <span className="text-stale"> · No TMDB match yet</span>}
          </p>
          {!phone && counts()}
          {!phone && actions()}
        </div>
      </BlurFade>
      {phone && (
        <div className="flex flex-col gap-4">
          {counts()}
          {actions()}
        </div>
      )}

      {data.aura && (
        <p className="-mt-2 text-[13px] leading-[18px] text-muted">
          {data.aura.off
            ? "FrameTxt ignores AURA for this show."
            : all.some(showsArtist)
              ? `Artist cards${data.aura.creator && ` by ${data.aura.creator}`}, from AURA. FrameTxt leaves those episodes alone.`
              : `AURA has a set${data.aura.creator && ` by ${data.aura.creator}`} for this show, but no title cards on ${label} yet.`}
        </p>
      )}
      {show.skipped && (
        <SkippedBar
          title="This show is skipped"
          text={`FrameTxt won't lay out its episodes, new or old. Cards already made stay as they are, in ${label} too.`}
          onUndo={() => setSkip(false)}
          busy={skipping}
        />
      )}
      {data.servers.length > 0 && (
        <ServerBoxes
          episodes={all}
          servers={data.servers}
          showId={show.id}
          showTitle={show.title}
          onDone={(m) => {
            setNotice(m);
            void reload();
          }}
        />
      )}
      {error && !working && (
        <Banner tone="error" title="This page couldn't be refreshed" action={<Button onClick={reload}>Try again</Button>}>
          {error}
        </Banner>
      )}
      {notice && <Banner tone="info" title={notice} />}
      {fresh && (
        <Banner tone="info" title={fresh.left ? `Looking for stills on TMDB: ${fresh.left} to go` : `Fresh TMDB stills: ${freshStillsText(fresh)}`}>
          {!fresh.left && freshStillsNext(fresh, label)}
        </Banner>
      )}

      {current && (
        <Seasons
          seasons={seasons.map((s) => ({
            season: s.season,
            name: seasonName(s.season),
            count: aura && s.episodes.some(theirs) ? `${s.episodes.filter(theirs).length} of ${s.episodes.length}` : String(s.episodes.length),
            skipped: s.skipped,
          }))}
          open={current.season}
          onOpen={setSeason}
        />
      )}

      {current && current.skipped && !show.skipped && (
        <SkippedBar
          title={`${seasonName(current.season)} is skipped`}
          text="New episodes aren't laid out, and laying out the show leaves it alone. You can still lay out one episode by hand."
          onUndo={() => setSkip(false, current.season)}
          busy={skipping}
        />
      )}

      {aura && current && covered > 0 && <MissingBar episodes={eps.filter(noCard)} creator={aura.creator} onLayOut={() => layOutMissing(current.season)} busy={busy} />}

      {current && all.some((e) => e.card_id) && (
        <div className="-mt-2 flex flex-wrap items-center gap-x-5 gap-y-3 text-[13px] text-muted">
          {cardsHere.length > 0 && (
            <span>
              {approvedHere} of {cardsHere.length} approved
            </span>
          )}
          <TickAll eps={shown} ticked={ticked} onClick={() => tickAll(shown)} />
          {readyHere > 0 && readyHere < ready && (
            <button type="button" className={quietAction} disabled={!!working || approving} onClick={() => approveReady(current.season)}>
              Approve {seasonName(current.season)}
            </button>
          )}
          {sendHere > 0 && (sendHere < approved.length || next !== "send") && (
            <button type="button" className={quietAction} disabled={!!working || sending} onClick={() => sendApproved(current.season)}>
              Send {seasonName(current.season)}
            </button>
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-3 md:ml-auto md:gap-x-5">
            <Segmented
              label="Pictures"
              value={view}
              onChange={setView}
              options={[
                { value: "new", label: "New cards" },
                { value: "original", label: "Original" },
              ]}
            />
            <span className="hidden items-center gap-2.5 md:flex">
              Size <Slider label="Card size" min={NARROWEST} max={WIDEST} step={10} value={width} onChange={setWidth} />
            </span>
            <label className="flex cursor-pointer items-center gap-2.5 font-medium text-soft">
              <Checkbox checked={checkOnly} onCheckedChange={setCheckOnly} /> Only cards to check
              {checks > 0 && <span className="font-mono text-xs text-muted">{checks}</span>}
            </label>
          </div>
        </div>
      )}

      {current && (
        <div
          className={cx("grid grid-cols-2 gap-x-3 gap-y-5 md:grid-cols-[repeat(auto-fill,minmax(var(--card),1fr))] md:gap-x-4 md:gap-y-6", skips(current.season) && "opacity-60")}
          style={{ "--card": `${width}px` } as CSSProperties}
        >
          {shown.map((ep) =>
            aura && ep.status === "none" && noCard(ep) ? (
              <MissingTile key={ep.id} ep={ep} onLayOut={() => layOutOne(ep)} pills={pills(ep)} />
            ) : (
              <EpisodeCard
                key={ep.id}
                ep={ep}
                width={drawn}
                view={view}
                onOpen={() => open(ep)}
                ticked={!!ep.card_id && ticked.has(ep.card_id)}
                onTick={canTick(ep) ? (range) => tick(ep.card_id as number, range) : undefined}
                here={!!from && ep.card_id === from}
                where={data.servers.length > 0 ? everywhereText(ep) : null}
                pills={pills(ep)}
              />
            ),
          )}
        </div>
      )}
      {checkOnly && current && !shown.length && (
        <p className="text-sm text-muted">
          Nothing to check in {seasonName(current.season)}{checks > 0 ? `, but ${checks} in other seasons` : ""}. Cards you've approved or sent to {label} count as checked.
        </p>
      )}

      <TickedBar
        showId={show.id}
        ticked={ticked}
        elsewhere={elsewhere}
        onClear={clear}
        onDone={(m) => {
          setNotice(m);
          void reload();
        }}
      />

      {askPutBack && data.aura?.off && (
        <Dialog
          title="Use AURA again?"
          onClose={() => setAskPutBack(false)}
          buttons={
            <>
              <Button variant="ghost" onClick={() => setAskPutBack(false)}>
                Cancel
              </Button>
              <Button onClick={() => ignoreAura(false)}>Leave FrameTxt's</Button>
              <Button variant="primary" onClick={() => ignoreAura(false, true)} disabled={!!working}>
                Put {data.aura.put_back === 1 ? "it" : "them"} back
              </Button>
            </>
          }
        >
          <p className="text-sm leading-[21px] text-dim">
            FrameTxt's cards went over the artist's for {data.aura.put_back} {data.aura.put_back === 1 ? "episode" : "episodes"}. Put the artist's {data.aura.put_back === 1 ? "card" : "cards"} back on {places}?
          </p>
        </Dialog>
      )}

      {styling && (
        <TitleStyleDialog
          showId={show.id}
          showTitle={show.title}
          poster={show.poster}
          aiModel={caps?.ai_model ?? null}
          artist={aura?.suggest_style ? aura.creator : null}
          onClose={() => setStyling(false)}
          onApplied={(m) => {
            setNotice(m);
            void reload();
          }}
        />
      )}
    </div>
  );

  function counts() {
    return (
      <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-[13px] leading-5 font-semibold">
        <Count dot="bg-review" n={toReview}>to review</Count>
        <Count dot="bg-approved" n={sent.length}>sent to {and([label, ...upToDate.map((s) => s.name)])}</Count>
        <Count dot="bg-approved/60" n={approved.length}>approved</Count>
        <Count dot="bg-artist" n={covered}>artist {covered === 1 ? "card" : "cards"}</Count>
        {aura ? <Count dot="bg-stale" n={missing}>missing</Count> : <Count dot="bg-queued" n={notLaidOut}>not laid out</Count>}
        <Count dot="bg-accent" n={working}>in the queue</Count>
        <Count dot="bg-stale" n={takenOver}>replaced by another app</Count>
        <Count dot="bg-queued" n={waiting}>waiting for a title</Count>
      </div>
    );
  }

  function actions() {
    return (
      <div className="flex flex-wrap items-center gap-2 pt-1 max-md:[&>button]:px-3">
        {nextButton}
        <Button onClick={() => setStyling(true)} title="Font, color and label for this show's titles, designed by your AI model or by hand">
          <Type className="size-4" aria-hidden /> Title style
        </Button>
        <Menu>
          <MenuTrigger render={<Button type="button" />}>
            {busy && next !== "layout" && <Spinner />} More <ChevronDown className="size-4" aria-hidden />
          </MenuTrigger>
          <MenuContent>
            {approved.length > 0 && next !== "send" && (
              <MenuItem icon={<Send aria-hidden />} onClick={() => sendApproved()} disabled={!!working || sending} note={queueNote}>
                Send {approved.length} to {label}
              </MenuItem>
            )}
            {todo > 0 && next !== "layout" && (
              <MenuItem icon={<LayoutGrid aria-hidden />} onClick={() => layout(false)} disabled={busy}>
                Lay out {todo} {todo === 1 ? "episode" : "episodes"}
              </MenuItem>
            )}
            {aura?.suggest_style && (
              <MenuItem icon={<Palette aria-hidden />} onClick={() => navigate(`/shows/${show.id}/match`)} note="So filled-in episodes blend in">
                Match the artist's cards
              </MenuItem>
            )}
            <MenuItem icon={<Image aria-hidden />} onClick={freshStills} disabled={busy || !!stillsOff} note={stillsOff ?? "Cards you changed by hand stay as they are"}>
              Fresh TMDB stills
            </MenuItem>
            {done > 0 && (
              <MenuItem icon={<RefreshCw aria-hidden />} onClick={() => layout(true)} disabled={busy || !!working} note={queueNote}>
                Lay out all again
              </MenuItem>
            )}
            {restorable > 0 && (
              <MenuItem icon={<Undo2 aria-hidden />} onClick={restoreAll} disabled={!!working || sending} note={queueNote}>
                Restore originals
              </MenuItem>
            )}
            <MenuSeparator />
            {data!.aura && (
              <MenuItem icon={<CircleCheck aria-hidden />} onClick={() => (data!.aura!.off && data!.aura!.put_back > 0 ? setAskPutBack(true) : ignoreAura(!data!.aura!.off))}>
                {data!.aura.off ? "Use AURA again" : "Ignore AURA for this show"}
              </MenuItem>
            )}
            {current && !show.skipped && (
              <MenuItem icon={<Ban aria-hidden />} onClick={() => setSkip(!current.skipped, current.season)} disabled={skipping} note={current.skipped ? undefined : "Left out when the show is laid out"}>
                {current.skipped ? `Don't skip ${seasonName(current.season)}` : `Skip ${seasonName(current.season)}`}
              </MenuItem>
            )}
            <MenuItem icon={<Ban aria-hidden />} onClick={() => setSkip(!show.skipped)} disabled={skipping} note={show.skipped ? undefined : "No new cards. The ones already made stay"}>
              {show.skipped ? "Don't skip this show" : "Skip show"}
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
    );
  }
}

function Count({ dot, n, children }: { dot: string; n: number; children: ReactNode }) {
  if (!n) return null;
  return (
    <span className="flex items-center gap-2">
      <span className={cx("size-2 shrink-0 rounded-full", dot)} />
      <span>
        <NumberTicker value={n} /> {children}
      </span>
    </span>
  );
}

/** The seasons as tabs, or as a menu when they don't fit on one line. The open one is underlined in the poster's colour. */
function Seasons({ seasons, open, onOpen }: { seasons: { season: number; name: string; count: string; skipped: boolean }[]; open: number; onOpen: (season: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const row = useRef<HTMLDivElement>(null);
  const [fits, setFits] = useState(true);
  const names = seasons.map((s) => `${s.name}${s.count}${s.skipped}`).join();
  useLayoutEffect(() => {
    const measure = () => box.current && row.current && setFits(row.current.offsetWidth <= box.current.clientWidth);
    measure();
    const ro = new ResizeObserver(measure);
    if (box.current) ro.observe(box.current);
    if (row.current) ro.observe(row.current); // the font can arrive later
    return () => ro.disconnect();
  }, [names]);
  return (
    <div ref={box} className={cx("relative min-w-0", fits && "border-b border-line")}>
      {!fits && (
        <Select
          label="Season"
          value={open}
          onChange={onOpen}
          options={seasons.map((s) => ({ value: s.season, label: s.name, note: s.skipped ? "Skipped" : s.count }))}
          className="min-w-44"
        />
      )}
      {/* Still there when it doesn't fit, unseen, to know when it does again */}
      <div className={cx("flex", !fits && "invisible absolute inset-x-0 top-0 h-0 overflow-hidden")} aria-hidden={!fits || undefined}>
        <div ref={row} role="group" aria-label="Season" className="flex gap-6">
          {seasons.map((s) => {
            const on = s.season === open;
            return (
              <button
                key={s.season}
                type="button"
                onClick={() => onOpen(s.season)}
                aria-pressed={on}
                className={cx("-mb-px flex items-baseline gap-2 border-b-2 pt-1 pb-2.5 text-[15px] font-semibold whitespace-nowrap", on ? "border-poster text-text" : "border-transparent text-muted hover:text-text")}
              >
                {s.name}
                <span className="font-mono text-xs font-normal text-muted">{s.count}</span>
                {s.skipped && <span className="text-xs font-medium text-muted">Skipped</span>}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** Says a show or season is skipped, with the button that stops skipping it. */
function SkippedBar({ title, text, onUndo, busy }: { title: string; text: string; onUndo: () => void; busy: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2 rounded-lg bg-surface px-4 py-3">
      <Ban className="size-[18px] text-muted" aria-hidden />
      <div className="flex min-w-[220px] flex-1 flex-col gap-0.5">
        <span className="text-sm font-semibold text-text">{title}</span>
        <span className="text-[13px] leading-[18px] text-muted">{text}</span>
      </div>
      <Button onClick={onUndo} busy={busy} className="py-1.5 text-[13px]">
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
    return start ? w.charAt(0).toUpperCase() + w.slice(1) : w;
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
        <Button onClick={onLayOut} busy={busy} className="max-md:w-full">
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
    root.setProperty("--page-glow-height", "1400px");
    return () => {
      root.setProperty("--page-glow-on", "0");
      root.removeProperty("--page-glow-height");
    };
  }, [glow]);
}
