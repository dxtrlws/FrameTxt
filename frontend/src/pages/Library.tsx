import { ChevronLeft, ChevronRight, RefreshCw, Search, SlidersHorizontal, SquareCheck } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, type NewEpisode, type ShowRow, type ShowsResponse, type Status } from "../api";
import { CoverageBar, CoverageLegend, coverageText, showsArtist, waitingText } from "../artist";
import { Link, navigate, useSearch } from "../router";
import { motionOk } from "../a11y";
import { Popover, PopoverContent, PopoverTrigger } from "../components/ui/popover";
import { Select } from "../components/ui/select";
import { rememberLibrary } from "../libraryPlace";
import { save, saved } from "../saved";
import { openSearch } from "../search";
import { LastSync } from "../Sidebar";
import { Banner, Button, cx, Progress, Spinner, useMedia, windowOpen } from "../ui";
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
  { id: "all", label: "All", test: () => true },
  { id: "not_laid_out", label: "Not laid out", test: (s) => withCard(s) === 0 && !s.skipped },
  { id: "laid_out", label: "Laid out", test: (s) => withCard(s) > 0 },
  { id: "to_review", label: "To review", test: (s) => tally(s).toReview > 0 },
  { id: "new", label: "With new episodes", test: (s) => s.to_lay_out > 0 },
  { id: "ready", label: "Ready to send", test: (s) => tally(s).ready > 0 },
  { id: "failed", label: "Failed", test: (s) => tally(s).failed > 0 },
  { id: "missing", label: "With missing cards", test: (s) => (s.coverage?.missing ?? 0) > 0 },
  { id: "artist", label: "With artist's cards", test: (s) => (s.coverage?.artist ?? 0) > 0 },
  { id: "skipped", label: "Skipped", test: (s) => s.skipped },
];
/** Shown only when something matches (or the filter is on). */
const OPTIONAL: Filter[] = ["new", "ready", "failed", "missing", "artist", "skipped"];
const FILTER_DOT: Partial<Record<Filter, string>> = { to_review: "bg-review", ready: "bg-approved", failed: "bg-failed", missing: "bg-stale", artist: "bg-artist" };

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
  useEffect(rememberLibrary, [filter]);
  const setFilter = (f: Filter) => navigate(f === "all" ? "/" : `/?filter=${f}`, true);
  const [sent, setSent] = useState<string | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const [sort, setSortState] = useState<Sort>(() => {
    const last = saved(SORT_KEY) as Sort | null;
    return SORTS.some((s) => s.id === last) ? (last as Sort) : "az";
  });
  const setSort = (s: Sort) => {
    save(SORT_KEY, s);
    setSortState(s);
  };
  const [newHidden, setNewHiddenState] = useState(() => saved(NEW_HIDDEN_KEY) === "1");
  const setNewHidden = (h: boolean) => {
    save(NEW_HIDDEN_KEY, h ? "1" : "0");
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
      if (e.key === "Escape" && !windowOpen()) {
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
  const phone = !useMedia("(min-width: 768px)");
  const some = !!data && data.shows.length > 0;
  const togglePicking = () => (picking ? stopPicking() : setPicking(true));
  const field = (
    <label className="flex h-9 min-w-0 flex-1 items-center gap-2.5 rounded-lg border border-edge px-3 text-muted focus-within:border-text md:max-w-[300px] md:basis-[180px]">
      <Search className="size-4 shrink-0" aria-hidden />
      <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search shows" className="w-full bg-transparent text-sm text-text outline-none placeholder:text-subtle" />
    </label>
  );
  const which = libs.length > 1 && (
    <Select
      label="Library"
      value={libraryId ?? 0}
      onChange={(id) => setLibraryId(id || null)}
      options={[{ value: 0, label: "All libraries" }, ...libs.map((l) => ({ value: l.id, label: l.title }))]}
      className="md:max-w-[200px] md:min-w-[150px]"
    />
  );
  const sorting = <Select label="Sort shows" align="end" prefix="Sort" value={sortBy} onChange={setSort} options={SORTS.filter((s) => s.id !== "missing" || data?.aura).map((s) => ({ value: s.id, label: s.label }))} />;
  const pills = FILTERS.filter((f) => !OPTIONAL.includes(f.id) || counts[f.id] > 0 || filter === f.id).map((f) => (
    <button
      key={f.id}
      type="button"
      onClick={() => setFilter(filter === f.id ? "all" : f.id)}
      aria-pressed={filter === f.id}
      className={cx(
        "flex h-8 shrink-0 items-center gap-2 rounded-full border px-3 text-[13px] font-medium whitespace-nowrap",
        filter === f.id ? "border-text bg-raised text-text" : "border-edge text-soft hover:border-edge-strong hover:text-text",
      )}
    >
      {FILTER_DOT[f.id] && <span className={cx("size-2 rounded-full", FILTER_DOT[f.id])} />}
      {f.label}
      <span className="font-mono text-xs text-muted">{fmt(counts[f.id])}</span>
    </button>
  ));

  return (
    <div className="flex flex-col gap-6 px-4 pt-5 pb-12 md:px-8 md:pt-8">
      <div className="flex items-center justify-between gap-4">
        <h1 className="font-display text-[30px] leading-9 font-extrabold tracking-[-0.035em] md:text-[36px] md:leading-10">Library</h1>
        <div className="flex items-center gap-2 md:gap-3">
          {phone && !picking && (
            <Button type="button" variant="ghost" onClick={openSearch} aria-label="Search" className="h-9 px-2.5">
              <Search className="size-[18px]" aria-hidden />
            </Button>
          )}
          {some && (!phone || picking) && (
            <Button onClick={togglePicking} aria-pressed={picking} className="h-9">
              {picking ? "Done" : <><SquareCheck className="size-4" aria-hidden /> Pick shows</>}
            </Button>
          )}
          <Button variant={picking || phone || (filter === "ready" && !!status?.ready_to_send) ? "secondary" : "primary"} onClick={syncNow} busy={syncBusy || running} aria-label={phone ? `Sync with ${server().label}` : undefined} className="h-9 max-md:px-2.5">
            {!running && !syncBusy && <RefreshCw className="size-4" aria-hidden />}
            {!phone && (running ? "Syncing…" : `Sync with ${server().label}`)}
          </Button>
        </div>
      </div>

      <div className="-mt-4 flex text-[13px] text-muted empty:hidden xl:hidden">
        <LastSync status={status} />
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
          {phone ? (
            <div className="-mx-4 flex items-center gap-2 pl-4">
              <Popover>
                <PopoverTrigger aria-label="Search, library and sort" className="relative flex size-9 shrink-0 items-center justify-center rounded-lg border border-edge text-soft">
                  <SlidersHorizontal className="size-4" aria-hidden />
                  {(query.trim() || libraryId != null) && <span className="absolute -top-1 -right-1 size-2.5 rounded-full bg-text" title="Not every show is listed" />}
                </PopoverTrigger>
                <PopoverContent className="flex w-72 flex-col gap-3 p-4 [&_[role=combobox]]:w-full">
                  <div className="flex">{field}</div>
                  {which}
                  {sorting}
                  {some && !picking && (
                    <Button onClick={togglePicking}>
                      <SquareCheck className="size-4" aria-hidden /> Pick shows
                    </Button>
                  )}
                </PopoverContent>
              </Popover>
              <div className="no-scrollbar flex gap-2 overflow-x-auto pr-4" role="group" aria-label="Show which shows">
                {pills}
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-start gap-x-2.5 gap-y-3">
              {field}
              {which}
              <div className="flex min-w-0 flex-[1_1_540px] flex-wrap items-center gap-2 pt-0.5" role="group" aria-label="Show which shows">
                {pills}
              </div>
              {sorting}
            </div>
          )}
          {picking && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
              <span className="text-muted">Tick shows to act on them together.<span className="hidden md:inline"> Shift-click ticks a run.</span></span>
              {shows.length > 0 && (
                <button className="font-semibold text-text hover:underline" onClick={pickAll}>
                  {shows.every((s) => picked.has(s.id)) ? "Untick all" : `Tick all ${fmt(shows.length)} shown`}
                </button>
              )}
            </div>
          )}
          {filter === "ready" && !picking && !!status?.ready_to_send && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-surface px-5 py-3.5">
              <span className="text-sm text-muted">
                Approved cards wait here until you send them. Open a show to look them over, or send every show's at once.
              </span>
              <SendAllButton count={status.ready_to_send} onSent={(text) => setSent(text)} />
            </div>
          )}
          {sent && <Banner tone="info" title={sent} />}
          <div className="grid grid-cols-3 gap-x-3 gap-y-5 md:grid-cols-[repeat(auto-fill,minmax(160px,1fr))] md:gap-x-4 md:gap-y-6">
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

const NEW_BADGE: Record<string, { text: string; dot: string } | undefined> = {
  none: { text: "Not laid out", dot: "bg-queued" },
  needs_review: { text: "To review", dot: "bg-review" },
  stale: { text: "To review", dot: "bg-review" },
  approved: { text: "Approved", dot: "bg-approved/60" },
  applied: { text: "Sent", dot: "bg-approved" },
  queued: { text: "In the queue", dot: "bg-stale" },
  generating: { text: "Laying out", dot: "bg-stale" },
  failed: { text: "Failed", dot: "bg-failed" },
  artist: { text: "Artist card", dot: "bg-artist" },
};

/** What a picture is, on the picture: a dark label with a dot. */
export function StatusTag({ dot, children, className }: { dot: string; children: ReactNode; className?: string }) {
  return (
    <span className={cx("absolute flex items-center gap-1.5 rounded-full bg-label/85 px-2 py-1 text-[11px] leading-[14px] font-semibold whitespace-nowrap text-on-label", className)}>
      <span className={cx("size-1.5 rounded-full", dot)} />
      {children}
    </span>
  );
}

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
  // One row that scrolls sideways: with the arrows, a trackpad, or a finger.
  const row = useRef<HTMLDivElement>(null);
  const [ends, setEnds] = useState({ start: true, end: true });
  const look = useCallback(() => {
    const el = row.current;
    if (el) setEnds({ start: el.scrollLeft < 2, end: el.scrollLeft + el.clientWidth > el.scrollWidth - 2 });
  }, []);
  useEffect(() => {
    const el = row.current;
    if (!el) return;
    look();
    const ro = new ResizeObserver(look);
    ro.observe(el);
    return () => ro.disconnect();
  }, [hidden, episodes, look]);
  const turn = (way: 1 | -1) => row.current?.scrollBy({ left: way * row.current.clientWidth * 0.8, behavior: motionOk() ? "smooth" : "auto" });
  const arrow = "hidden size-8 items-center justify-center rounded-lg text-soft enabled:hover:bg-raised enabled:hover:text-text disabled:opacity-35 md:flex";
  return (
    <section className="flex flex-col gap-3" aria-label="New this week">
      <div className="flex items-center justify-between gap-3">
        <h2 className="flex flex-wrap items-baseline gap-x-2.5 text-base leading-6 font-semibold">
          New this week
          <span className="text-[13px] font-normal text-muted">
            {fmt(total)} {total === 1 ? "episode" : "episodes"} in {fmt(showCount)} {showCount === 1 ? "show" : "shows"}{total > episodes.length && `, the newest ${fmt(episodes.length)} here`}
          </span>
        </h2>
        <div className="flex items-center gap-1">
          <button type="button" className="rounded-lg px-2 py-1 text-[13px] font-medium text-muted hover:text-text" onClick={() => onHide(!hidden)} aria-expanded={!hidden}>
            {hidden ? "Show" : "Hide"}
          </button>
          {!hidden && !(ends.start && ends.end) && (
            <>
              <button type="button" className={arrow} onClick={() => turn(-1)} disabled={ends.start} aria-label="Newer episodes">
                <ChevronLeft className="size-4" aria-hidden />
              </button>
              <button type="button" className={arrow} onClick={() => turn(1)} disabled={ends.end} aria-label="Older episodes">
                <ChevronRight className="size-4" aria-hidden />
              </button>
            </>
          )}
        </div>
      </div>
      {!hidden && (
        <div ref={row} onScroll={look} className="no-scrollbar -mx-4 flex snap-x scroll-px-4 gap-4 overflow-x-auto px-4 pt-0.5 pb-1 md:-mx-1 md:scroll-px-1 md:px-1">
          {episodes.map((e) => (
            <NewTile key={e.id} ep={e} />
          ))}
        </div>
      )}
    </section>
  );
}

function NewTile({ ep }: { ep: NewEpisode }) {
  const theirs = showsArtist(ep); // the artist's card is on the server
  const waits = !theirs && !ep.waiting_title ? ep.artist_days_left : null;
  const badge = ep.artist_pick ? { text: "Pick a card", dot: "bg-artist" } : theirs ? NEW_BADGE.artist : ep.waiting_title ? { text: "No title yet", dot: "bg-queued" } : waits ? undefined : NEW_BADGE[ep.status];
  const href = ep.card_id && ep.version_id ? `/cards/${ep.card_id}` : `/shows/${ep.show_id}?season=${ep.season}`;
  return (
    <Link href={href} className="group flex w-[170px] shrink-0 snap-start flex-col gap-1.5 md:w-[214px]">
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
          <StatusTag dot={badge.dot} className="top-1.5 left-1.5">
            {badge.text}
          </StatusTag>
        )}
      </div>
      <span className="truncate text-[13px] leading-[18px] font-semibold text-text">{ep.show_title}</span>
      <span className="truncate font-mono text-[11px] leading-[14px] text-muted" title={ep.title}>
        {epLabel(ep.season, ep.number)} · {dayFound(ep.first_seen_at)}
      </span>
    </Link>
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
          "@container relative aspect-[2/3] overflow-hidden rounded-lg bg-raised transition",
          picked ? "ring-2 ring-text" : "ring-text/0 group-hover:ring-2 group-hover:ring-text",
          show.skipped && !picked && "opacity-40 group-hover:opacity-100",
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
        {busy > 0 ? (
          <span className="absolute top-2 right-2 flex items-center gap-1.5 rounded-full bg-label/85 px-2 py-1 text-[11px] leading-[14px] font-semibold text-on-label" title="In the queue">
            <Spinner className="size-2.5" /> {fmt(busy)}
          </span>
        ) : (
          t.toReview > 0 && (
            <StatusTag dot="bg-review" className="top-2 right-2">
              {fmt(t.toReview)} <span className="@max-[110px]:sr-only">to review</span>
            </StatusTag>
          )
        )}
        {cover ? (
          <div className="absolute inset-x-0 bottom-0 bg-black/60 p-[3px]">
            <CoverageBar of={cover} />
          </div>
        ) : (
          <div className="absolute inset-x-0 bottom-0 h-[5px] bg-black/45">
            {done > 0 && <div className={cx("h-full", complete ? "bg-approved" : "bg-white")} style={{ width: `${(done / Math.max(1, total)) * 100}%` }} />}
          </div>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate text-sm leading-5 font-semibold text-text max-md:text-[13px]">{show.title}</span>
        <span className="truncate text-[13px] leading-[18px] text-muted max-md:text-xs">
          {show.skipped ? "Skipped" : cover ? coverageText(cover) : complete ? `All ${fmt(total)} laid out` : `${fmt(done)} of ${fmt(total)} laid out`}
          {!show.skipped && !!cover?.missing && ` · ${fmt(cover.missing)} missing`}
          {show.to_lay_out > 0 && <span className="text-text"> · {fmt(show.to_lay_out)} new</span>}
          {t.failed > 0 && <span className="text-failed"> · {fmt(t.failed)} failed</span>}
        </span>
      </div>
    </Link>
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
  w = 112,
  h = 63,
  fluid,
}: {
  path: string | null;
  title: string;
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
      )}
      style={fluid ? undefined : { width: w, height: h }}
    >
      {src && !failed && <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" />}
    </div>
  );
}
