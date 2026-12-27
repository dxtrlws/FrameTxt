import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, timeAgo, type NewEpisode, type ShowRow, type ShowsResponse, type Status } from "../api";
import { CoverageBar, CoverageLegend, coverageText, showsArtist, waitingText } from "../artist";
import { Link, navigate, useSearch } from "../router";
import { Banner, Button, cx, Icons, Progress, Spinner } from "../ui";
import { SendAllButton } from "./ReadyToSend";
import { ShowPickBar, usePicks } from "./ShowPicker";
import { server } from "../server";

type Filter = "all" | "laid_out" | "not_laid_out" | "new" | "to_review" | "ready" | "failed" | "missing" | "artist" | "skipped";

type Sort = "az" | "review" | "newest" | "least" | "missing";
const SORTS: { id: Sort; label: string }[] = [
  { id: "az", label: "A to Z" },
  { id: "review", label: "Most to review" },
  { id: "newest", label: "Newest episodes first" },
  { id: "least", label: "Least laid out first" },
  { id: "missing", label: "Most missing" }, // only with AURA on
];
const SORT_KEY = "frametxt.librarySort";
const NEW_HIDDEN_KEY = "frametxt.newHidden";

/** The shows in the order picked; the server's A to Z order breaks ties. */
function sorted(shows: ShowRow[], sort: Sort): ShowRow[] {
  const done = (s: ShowRow) => {
    const total = Math.max(1, s.episode_count - s.waiting_titles);
    return Math.min(1, withCard(s) / total);
  };
  const key: Record<Sort, ((s: ShowRow) => number) | null> = {
    az: null,
    review: (s) => -tally(s).toReview,
    newest: (s) => -(s.newest_at ? Date.parse(s.newest_at) : 0),
    least: (s) => (s.skipped ? 2 : done(s)), // skipped shows last: they're left out on purpose
    missing: (s) => -(s.coverage?.missing ?? 0),
  };
  const by = key[sort];
  return by ? [...shows].map((s, i) => [s, i] as const).sort((a, b) => by(a[0]) - by(b[0]) || a[1] - b[1]).map(([s]) => s) : shows;
}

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

/** Episodes with a card, FrameTxt's or an artist's: one is enough for a show to be laid out. */
function withCard(s: ShowRow) {
  return s.coverage?.artist ? s.coverage.artist + s.coverage.frametxt : tally(s).laidOut;
}

const FILTERS: { id: Filter; label: string; test: (s: ShowRow) => boolean }[] = [
  { id: "all", label: "All shows", test: () => true },
  { id: "laid_out", label: "Laid out", test: (s) => withCard(s) > 0 },
  { id: "not_laid_out", label: "Not laid out", test: (s) => withCard(s) === 0 && !s.skipped },
  { id: "new", label: "With new episodes", test: (s) => s.to_lay_out > 0 },
  { id: "to_review", label: "To review", test: (s) => tally(s).toReview > 0 },
  { id: "ready", label: "Ready to send", test: (s) => tally(s).ready > 0 },
  { id: "failed", label: "Failed", test: (s) => tally(s).failed > 0 },
  { id: "missing", label: "With missing cards", test: (s) => (s.coverage?.missing ?? 0) > 0 },
  { id: "artist", label: "With artist's cards", test: (s) => (s.coverage?.artist ?? 0) > 0 },
  { id: "skipped", label: "Skipped", test: (s) => s.skipped },
];
/** Shown only when something matches (or the filter is on). */
const OPTIONAL: Filter[] = ["new", "ready", "failed", "missing", "artist", "skipped"];

const NONE: Record<Filter, string> = {
  all: "",
  laid_out: "None of these shows has cards yet.",
  not_laid_out: "Every one of these shows has cards or is skipped.",
  new: "No new episodes are waiting to be laid out.",
  to_review: "Nothing in these shows is waiting for review.",
  ready: "Nothing in these shows is approved and waiting to be sent.",
  failed: "Nothing in these shows failed.",
  missing: "Every episode in these shows has a card.",
  artist: "None of these shows has an artist's card.",
  skipped: "No show is skipped.",
};

function chipClass(on: boolean) {
  return cx(
    "flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[13px]",
    on ? "bg-text text-ground" : "bg-surface text-soft hover:text-text",
  );
}

// Kept while the app is open, so coming back from a show draws the Library at once (and the browser's Back
// can put you where you were) while the list loads again quietly; with where you were scrolled, by filter.
const kept: { data: ShowsResponse | null; query: string; libraryId: number | null; scroll: Record<string, number> } = {
  data: null,
  query: "",
  libraryId: null,
  scroll: {},
};

export function Library({ status, onSync }: { status: Status | null; onSync: () => Promise<void> }) {
  const [data, setDataState] = useState<ShowsResponse | null>(kept.data);
  const setData = (d: ShowsResponse) => {
    kept.data = d;
    setDataState(d);
  };
  const [error, setError] = useState<string | null>(null);
  const [query, setQueryState] = useState(kept.query);
  const setQuery = (v: string) => {
    kept.query = v;
    setQueryState(v);
  };
  const [libraryId, setLibraryIdState] = useState<number | null>(kept.libraryId);
  const setLibraryId = (id: number | null) => {
    kept.libraryId = id;
    setLibraryIdState(id);
  };
  useKeepScroll(!!data);
  const asked = useSearch().get("filter") as Filter | null;
  const filter: Filter = FILTERS.some((f) => f.id === asked) ? (asked as Filter) : "all";
  const setFilter = (f: Filter) => navigate(f === "all" ? "/" : `/?filter=${f}`, true);
  const [sent, setSent] = useState<string | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const [sort, setSortState] = useState<Sort>(() => {
    const saved = localStorage.getItem(SORT_KEY) as Sort | null;
    return SORTS.some((s) => s.id === saved) ? (saved as Sort) : "az";
  });
  const setSort = (s: Sort) => {
    localStorage.setItem(SORT_KEY, s);
    setSortState(s);
  };
  const [newHidden, setNewHiddenState] = useState(() => localStorage.getItem(NEW_HIDDEN_KEY) === "1");
  const setNewHidden = (h: boolean) => {
    localStorage.setItem(NEW_HIDDEN_KEY, h ? "1" : "0");
    setNewHiddenState(h);
  };

  const job = status?.sync ?? null;
  const running = job?.status === "running" || job?.status === "queued";

  // Reload the list on first view and whenever a sync finishes.
  const q = status?.queue;
  const [reloads, setReloads] = useState(0); // after acting on ticked shows
  const syncKey = `${reloads}:${job?.id ?? 0}:${job?.status ?? ""}:${q ? q.running + q.queued : 0}:${q?.failed ?? 0}`;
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
  // "Most missing" is only offered with AURA on; saved from then, it reads as A to Z once it's off.
  const sortBy = sort === "missing" && data && !data.aura ? "az" : sort;
  const shows = useMemo(() => sorted(inView.filter(active.test), sortBy), [inView, active, sortBy]);
  // New this week, in the library picked (search and filters don't apply: it's what just arrived).
  const fresh = useMemo(() => {
    if (!data) return [];
    const inLib = new Set(data.shows.filter((s) => libraryId == null || s.library_id === libraryId).map((s) => s.id));
    return data.new_episodes.episodes.filter((e) => inLib.has(e.show_id));
  }, [data, libraryId]);
  const order = useMemo(() => shows.map((s) => s.id), [shows]);
  const [picking, setPicking] = useState(false);
  const { picked, pick, pickAll, clear } = usePicks(order);
  const stopPicking = () => {
    setPicking(false);
    clear();
  };
  useEffect(() => {
    if (!picking) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector("[role=alertdialog]")) {
        setPicking(false);
        clear();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [picking, clear]);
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

  const libs = data?.libraries ?? [];
  const heading = filter === "all" ? "All shows" : FILTERS.find((f) => f.id === filter)?.label ?? "All shows";

  return (
    <div className="flex flex-col gap-6 px-4 pt-5 pb-12 md:gap-7 md:px-8 md:pt-6">
      <div className="flex flex-col gap-3 lg:grid lg:grid-cols-[1fr_auto_1fr] lg:items-center lg:gap-4">
        <div className="order-3 flex min-w-0 items-center gap-3 lg:order-none">
          <SyncPill status={status} />
        </div>
        {libs.length > 1 ? (
          <div className="order-2 flex max-w-full gap-1 self-start overflow-x-auto rounded-full bg-surface p-1.5 lg:order-none lg:self-auto" role="group" aria-label="Library">
            {[{ id: null as number | null, title: "All" }, ...libs].map((lib) => (
              <button
                key={lib.id ?? "all"}
                onClick={() => setLibraryId(lib.id)}
                aria-pressed={libraryId === lib.id}
                className={cx(
                  "shrink-0 rounded-full px-4 py-2 text-sm font-semibold",
                  libraryId === lib.id ? "bg-raised text-text ring-1 ring-text" : "text-muted hover:text-text",
                )}
              >
                {lib.title}
              </button>
            ))}
          </div>
        ) : (
          <span />
        )}
        <div className="order-1 flex items-center justify-end gap-2.5 lg:order-none">
          <label className="flex min-w-0 flex-1 items-center gap-2 rounded-full lg:w-56 lg:flex-none bg-surface px-4 py-2.5 text-muted focus-within:ring-1 focus-within:ring-text">
            {Icons.search}
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search shows"
              className="w-full bg-transparent text-sm text-text outline-none placeholder:text-subtle"
            />
          </label>
          {data && data.shows.length > 0 && (
            <Button variant={picking ? "primary" : "secondary"} onClick={() => (picking ? stopPicking() : setPicking(true))} aria-pressed={picking}>
              {picking ? "Done" : <><span className="md:hidden">Pick</span><span className="hidden md:inline">Pick shows</span></>}
            </Button>
          )}
          <Button variant={picking ? "secondary" : "primary"} onClick={syncNow} busy={syncBusy || running} disabled={running}>
            {!running && !syncBusy && Icons.sync}
            {running ? "Syncing…" : <><span className="md:hidden">Sync</span><span className="hidden md:inline">Sync with {server().label}</span></>}
          </Button>
        </div>
      </div>

      <SyncBanner status={status} onRetry={syncNow} />
      {error && <Banner tone="error" title="Something went wrong" children={error} />}

      {!data && !error ? (
        <div className="flex items-center gap-3 py-16 text-sm text-muted">
          <Spinner /> Loading your library…
        </div>
      ) : data && data.shows.length === 0 ? (
        <EmptyLibrary running={running} />
      ) : (
        <div className="flex flex-col gap-5">
          {filter === "all" && !query.trim() && data && fresh.length > 0 && (
            <NewThisWeek
              episodes={fresh}
              total={libraryId == null ? data.new_episodes.total : fresh.length}
              showCount={new Set(fresh.map((e) => e.show_id)).size}
              hidden={newHidden}
              onHide={setNewHidden}
            />
          )}
          <div className="flex flex-wrap items-center justify-between gap-4">
            <h1 className="flex items-baseline gap-3 font-display text-[28px] leading-8 font-extrabold tracking-[-0.03em]">
              {heading}
              <span className="font-sans text-[26px] font-medium tracking-normal text-subtle">{fmt(shows.length)}</span>
            </h1>
            <div className="flex flex-wrap gap-2" role="group" aria-label="Show which shows">
              {FILTERS.filter((f) => f.id !== "all" && (!OPTIONAL.includes(f.id) || counts[f.id] > 0 || filter === f.id)).map((f) => (
                <button
                  key={f.id}
                  onClick={() => setFilter(filter === f.id ? "all" : f.id)}
                  aria-pressed={filter === f.id}
                  className={chipClass(filter === f.id)}
                >
                  <span className={cx("font-semibold", filter !== f.id && f.id === "failed" && "text-failed", filter !== f.id && f.id === "ready" && "text-approved")}>
                    {fmt(counts[f.id])}
                  </span>
                  {f.label.toLowerCase()}
                </button>
              ))}
              <SortMenu sort={sortBy} onSort={setSort} missing={!!data?.aura} />
            </div>
          </div>
          {picking ? (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
              <span className="text-muted">Tick shows to act on them together.<span className="hidden md:inline"> Shift-click ticks a run.</span></span>
              {shows.length > 0 && (
                <button className="font-semibold text-text hover:underline" onClick={pickAll}>
                  {shows.every((s) => picked.has(s.id)) ? "Untick all" : `Tick all ${fmt(shows.length)} shown`}
                </button>
              )}
            </div>
          ) : (
            status && <Capabilities status={status} />
          )}
          {filter === "ready" && !!status?.ready_to_send && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-surface px-5 py-3.5">
              <span className="text-sm text-muted">
                Approved cards wait here until you send them. Open a show to look them over, or send every show's at once.
              </span>
              <SendAllButton count={status.ready_to_send} onSent={(text) => setSent(text)} />
            </div>
          )}
          {sent && <Banner tone="info" title={sent} />}
          <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-x-3 gap-y-5 md:grid-cols-[repeat(auto-fill,minmax(168px,1fr))] md:gap-x-[18px] md:gap-y-6">
            {shows.map((s) => (
              <PosterCard key={s.id} show={s} picking={picking} picked={picked.has(s.id)} onPick={(range) => pick(s.id, range)} />
            ))}
          </div>
          {picking && <ShowPickBar picked={picked} onClear={clear} onDone={(text) => {
                setSent(text);
                setReloads((n) => n + 1);
                void onSync();
              }} />}
          {data?.aura && shows.length > 0 && <CoverageLegend />}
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

/** Remember how far down Library is scrolled (for each filter), and go back there when it opens again with
 *  its list drawn: after the "← Library" link (which would start at the top) and after the browser's Back. */
function useKeepScroll(ready: boolean) {
  useEffect(() => {
    const onScroll = () => {
      // Leaving: the URL changes before the router scrolls the new page to the top, so that isn't kept.
      if (window.location.pathname === "/") kept.scroll[window.location.search] = window.scrollY;
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  const restored = useRef(false);
  useLayoutEffect(() => {
    if (!ready || restored.current) return;
    restored.current = true;
    const y = kept.scroll[window.location.search];
    if (y) window.scrollTo(0, y);
  }, [ready]);
}

function SortMenu({ sort, onSort, missing }: { sort: Sort; onSort: (s: Sort) => void; missing: boolean }) {
  return (
    <label className="flex items-center gap-1.5 rounded-full border border-line py-1 pr-2 pl-3.5 text-[13px] focus-within:ring-1 focus-within:ring-text">
      <span className="text-subtle">Sort</span>
      <select
        value={sort}
        onChange={(e) => onSort(e.target.value as Sort)}
        className="cursor-pointer bg-transparent py-0.5 text-text outline-none"
        aria-label="Sort shows"
      >
        {SORTS.filter((s) => s.id !== "missing" || missing).map((s) => (
          <option key={s.id} value={s.id}>
            {s.label}
          </option>
        ))}
      </select>
    </label>
  );
}

const NEW_BADGE: Record<string, { text: string; tone: string } | undefined> = {
  none: { text: "Not laid out", tone: "text-soft" },
  needs_review: { text: "To review", tone: "text-text" },
  stale: { text: "To review", tone: "text-text" },
  approved: { text: "Approved", tone: "text-approved" },
  applied: { text: "Sent", tone: "text-approved" },
  queued: { text: "In the queue", tone: "text-stale" },
  generating: { text: "Laying out", tone: "text-stale" },
  failed: { text: "Failed", tone: "text-failed" },
  artist: { text: "Artist card", tone: "text-artist" },
};

/** "Today", "Yesterday", or the weekday a sync found it. */
function dayFound(at: string): string {
  const d = new Date(at);
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "short" });
}

function NewThisWeek({
  episodes,
  total,
  showCount,
  hidden,
  onHide,
}: {
  episodes: NewEpisode[];
  total: number;
  showCount: number;
  hidden: boolean;
  onHide: (hidden: boolean) => void;
}) {
  // From md up: a grid that fills the width (no card cut off), two rows until "Show all". On a phone: a row
  // you swipe, the next card peeking in.
  const grid = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(0);
  const [all, setAll] = useState(false);
  useEffect(() => {
    const el = grid.current;
    if (!el) return;
    const measure = () => {
      const style = getComputedStyle(el);
      setCols(style.display === "grid" ? style.gridTemplateColumns.split(" ").filter(Boolean).length : 0);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [hidden]);
  const limit = cols ? cols * 2 : episodes.length;
  const more = episodes.length - limit;
  return (
    <section className="flex flex-col gap-3" aria-label="New this week">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="flex flex-wrap items-baseline gap-x-2.5 font-display text-[22px] leading-7 font-extrabold tracking-[-0.02em]">
          New this week
          <span className="font-sans text-sm font-normal tracking-normal text-subtle">
            {fmt(total)} {total === 1 ? "episode" : "episodes"} · {fmt(showCount)} {showCount === 1 ? "show" : "shows"}
          </span>
        </h2>
        <button className="text-[13px] font-semibold text-muted hover:text-text" onClick={() => onHide(!hidden)} aria-expanded={!hidden}>
          {hidden ? "Show" : "Hide"}
        </button>
      </div>
      {!hidden && (
        <>
          <div
            ref={grid}
            className="-mx-4 flex snap-x scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 md:mx-0 md:grid md:grid-cols-[repeat(auto-fill,minmax(210px,1fr))] md:gap-x-[18px] md:gap-y-5 md:overflow-visible md:px-0 md:pb-0"
          >
            {episodes.map((e, i) => (
              <NewTile key={e.id} ep={e} hidden={!all && cols > 0 && i >= limit} />
            ))}
          </div>
          {cols > 0 && more > 0 && (
            <button className="self-start text-[13px] font-semibold text-muted hover:text-text" onClick={() => setAll((a) => !a)} aria-expanded={all}>
              {all ? "Show fewer" : total > episodes.length ? `Show the newest ${fmt(episodes.length)}` : `Show all ${fmt(episodes.length)}`}
            </button>
          )}
        </>
      )}
    </section>
  );
}

function NewTile({ ep, hidden }: { ep: NewEpisode; hidden?: boolean }) {
  const theirs = showsArtist(ep); // the artist's card is on the server
  const waits = !theirs && !ep.waiting_title ? ep.artist_days_left : null;
  const badge = ep.artist_pick ? { text: "Pick a card", tone: "text-artist" } : theirs ? NEW_BADGE.artist : ep.waiting_title ? { text: "No title yet", tone: "text-muted" } : waits ? undefined : NEW_BADGE[ep.status];
  const href = ep.card_id && ep.version_id ? `/cards/${ep.card_id}` : `/shows/${ep.show_id}?season=${ep.season}`;
  return (
    <Link href={href} className={cx("group flex w-[62vw] max-w-[240px] shrink-0 snap-start flex-col gap-1.5 md:w-auto md:max-w-none", hidden && "md:hidden")}>
      <div className="relative aspect-video overflow-hidden rounded-lg bg-raised ring-text/0 transition group-hover:ring-2 group-hover:ring-text">
        {theirs ? (
          <Thumb path={ep.thumb} title={ep.title} w={320} h={180} fluid />
        ) : waits ? (
          <span className="flex h-full items-center justify-center px-3 text-center text-xs text-subtle">{waitingText(waits)}</span>
        ) : ep.card_id && ep.version_id ? (
          <img src={cardImage(ep.card_id, ep.version_id, 320)} alt="" loading="lazy" className="h-full w-full object-cover" />
        ) : (
          <>
            <Thumb path={ep.thumb} title={ep.title} fluid />
            <span className="absolute inset-0 bg-ground/40" aria-hidden />
          </>
        )}
        {badge && (
          <span className={cx("absolute top-1.5 left-1.5 rounded-full bg-ground/85 px-2 py-0.5 text-[11px] font-bold backdrop-blur-sm", badge.tone)}>
            {badge.text}
          </span>
        )}
      </div>
      <span className="truncate text-[13px] leading-[18px] font-semibold text-text">{ep.show_title}</span>
      <span className="truncate font-mono text-[11px] leading-[14px] text-muted">
        {epLabel(ep.season, ep.number)} · {ep.title} · {dayFound(ep.first_seen_at)}
      </span>
    </Link>
  );
}

function SyncPill({ status }: { status: Status | null }) {
  const job = status?.sync;
  const running = job?.status === "running" || job?.status === "queued";
  const failed = job?.status === "failed";
  const at = status?.server?.last_sync_at;
  // Each sync checks AURA too; when that didn't work, only the sync is said.
  const both = !!status?.aura?.ok && !!at && !!status.aura.checked_at && Date.parse(status.aura.checked_at) >= Date.parse(at) - 60_000;
  const looking = !running && !failed ? status?.aura?.progress : null;
  if (!running && !failed && !at) return null;
  return (
    <span className="flex items-center gap-2 truncate rounded-full bg-surface px-3.5 py-1.5 text-[13px] text-soft">
      <span className={cx("h-2 w-2 shrink-0 rounded-full", failed ? "bg-failed" : running || looking ? "bg-text" : "bg-approved")} />
      {looking ? `${looking}…` : running ? `Syncing with ${server().label}…` : failed ? "Last sync failed" : `${server().label} synced ${both ? "and AURA checked " : ""}${timeAgo(at!)}`}
    </span>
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
    <div className="-mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs">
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
            {job.message || `Syncing with ${server().label}`}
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
        title={signIn ? `${status?.server?.label ?? "Plex"} refused FrameTxt's sign-in` : kind === "unreachable" ? `Can't reach ${status?.server?.name ?? "Plex"}` : "The last sync didn't finish"}
        action={
          signIn ? (
            <Button onClick={() => navigate("/settings/server?edit=main")}>
              Reconnect {status?.server?.label ?? "Plex"}
            </Button>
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

/** One show on the poster wall: the poster, how far its cards have got, and a check once every episode has one. */
function PosterCard({ show, picking, picked, onPick }: { show: ShowRow; picking?: boolean; picked?: boolean; onPick?: (range: boolean) => void }) {
  const [failed, setFailed] = useState(false);
  const src = plexImage(show.poster, 240, 360);
  const t = tally(show);
  const total = Math.max(0, show.episode_count - show.waiting_titles);
  const done = Math.min(t.laidOut, total);
  const complete = total > 0 && done >= total;
  const busy = (show.status_counts.queued ?? 0) + (show.status_counts.generating ?? 0);
  const cover = show.coverage; // with AURA on: whose cards the episodes have
  return (
    <Link
      href={`/shows/${show.id}`}
      className="group flex min-w-0 flex-col gap-2"
      role={picking ? "checkbox" : undefined}
      aria-checked={picking ? !!picked : undefined}
      onClick={(e) => {
        if (!picking) return;
        e.preventDefault();
        e.stopPropagation();
        onPick?.(e.shiftKey);
      }}
    >
      <div
        className={cx(
          "relative aspect-[2/3] overflow-hidden rounded-xl bg-raised transition",
          picked ? "ring-2 ring-text" : "ring-text/0 group-hover:ring-2 group-hover:ring-text",
          show.skipped && !picked && "opacity-55 group-hover:opacity-100",
          picking && !picked && "opacity-80",
        )}
      >
        {src && !failed ? (
          <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" />
        ) : (
          <span className="absolute inset-x-3 bottom-7 font-display text-lg leading-5 font-extrabold text-text">{show.title}</span>
        )}
        {picking && (
          <span
            aria-hidden
            className={cx(
              "absolute top-2 left-2 z-10 flex h-6 w-6 items-center justify-center rounded-md",
              picked ? "bg-text text-ground" : "border-[1.5px] border-text bg-ground/55",
            )}
          >
            {picked && (
              <svg width="15" height="15" viewBox="0 0 14 14">
                <path d="M3 7.5l2.5 2.5L11 4.5" stroke="currentColor" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            )}
          </span>
        )}
        {(t.toReview > 0 || show.to_lay_out > 0 || !!cover?.missing) && (
          <span className={cx("absolute left-2 flex flex-col items-start gap-1", picking ? "top-10" : "top-2")}>
            {t.toReview > 0 && (
              <span className="rounded-full bg-ground/85 px-2 py-0.5 text-[11px] font-bold text-text backdrop-blur-sm">{fmt(t.toReview)} to review</span>
            )}
            {!!cover?.missing && (
              <span className="rounded-full bg-ground/85 px-2 py-0.5 text-[11px] font-bold text-stale backdrop-blur-sm">{fmt(cover.missing)} missing</span>
            )}
            {show.to_lay_out > 0 && (
              <span className="rounded-full bg-text px-2 py-0.5 text-[11px] font-bold text-ground">{fmt(show.to_lay_out)} new</span>
            )}
          </span>
        )}
        {busy > 0 && (
          <span className="absolute top-2 right-2 flex items-center gap-1.5 rounded-full bg-ground/85 px-2 py-0.5 text-[11px] text-text backdrop-blur-sm">
            <Spinner className="h-2.5 w-2.5" /> {fmt(busy)}
          </span>
        )}
        {!cover && (
          <div className="absolute inset-x-0 bottom-0 h-[5px] bg-black/45">
            {done > 0 && <div className={cx("h-full", complete ? "bg-approved" : "bg-text")} style={{ width: `${(done / Math.max(1, total)) * 100}%` }} />}
          </div>
        )}
      </div>
      {cover && <CoverageBar of={cover} />}
      <div className="flex items-start gap-1.5">
        <div className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-[15px] leading-5 font-bold text-text">{show.title}</span>
          <span className="truncate text-[13px] leading-[18px] text-muted">
            {show.skipped && "Skipped · "}
            {cover ? coverageText(cover) : `${fmt(done)}/${fmt(total)} episodes`}
            {t.failed > 0 && <span className="text-failed"> · {fmt(t.failed)} failed</span>}
          </span>
        </div>
        {complete && !cover && (
          <svg width="20" height="20" viewBox="0 0 24 24" className="mt-0.5 shrink-0" aria-label="Every episode has a card">
            <path d="m4 13 5 5L20 6" fill="none" stroke="currentColor" strokeWidth="2.4" />
          </svg>
        )}
      </div>
    </Link>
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

export function Poster({ path, title, w = 44, h = 64, className }: { path: string | null; title: string; w?: number; h?: number; className?: string }) {
  const [failed, setFailed] = useState(false);
  const src = plexImage(path, w, h);
  return (
    <div className={cx("shrink-0 overflow-hidden rounded bg-raised", className)} style={{ width: w, height: h }}>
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
