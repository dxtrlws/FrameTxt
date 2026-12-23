// Review: first a list of the shows with cards waiting, then one episode at a time within the
// show you pick, with the Plex thumbnail as a small inset. A approves and moves on, L lays the
// card out again, S tries the next still, E opens more settings, → skips. Approving never sends
// anything to Plex.
//
// G (or the switch) shows the card's whole season instead, where cards can be ticked and approved together.
//
// URLs: /review (the show list), /review?show=ID&card=ID (reviewing one show), …&view=season (its season).
// An old /review?card=ID link opens that card's show.

import { NewEpisodesBar } from "./NewEpisodesBar";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, type EpisodeRow, type ReviewItem, type ShowDetailResponse } from "../api";
import { Link, navigate, useSearch } from "../router";
import { Banner, Button, PageHeader, Spinner } from "../ui";
import { CardWorkspace, type StripItem } from "./CardEditor";
import { Poster } from "./Library";
import { ReadyToSend, seasonsText } from "./ReadyToSend";
import { server } from "../server";
import { BUSY, canTick, Tile, TickAll, TickedBar, useTicks, ViewSwitch } from "./SeasonGrid";

function order(a: ReviewItem, b: ReviewItem): number {
  return (
    a.show.title.localeCompare(b.show.title) ||
    a.show.id - b.show.id ||
    (a.episode.season === 0 ? 1 : 0) - (b.episode.season === 0 ? 1 : 0) ||
    a.episode.season - b.episode.season ||
    (a.episode.number ?? 0) - (b.episode.number ?? 0)
  );
}

function positive(v: string | null): number | null {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : null;
}

const reviewUrl = (show: number, card: number, season = false) => `/review?show=${show}&card=${card}${season ? "&view=season" : ""}`;

type ShowGroup = { show: ReviewItem["show"]; cards: ReviewItem[]; seasons: number[] };

function groupByShow(items: ReviewItem[]): ShowGroup[] {
  const groups = new Map<number, ShowGroup>();
  for (const i of [...items].sort(order)) {
    let g = groups.get(i.show.id);
    if (!g) groups.set(i.show.id, (g = { show: i.show, cards: [], seasons: [] }));
    g.cards.push(i);
    if (!g.seasons.includes(i.episode.season)) g.seasons.push(i.episode.season);
  }
  for (const g of groups.values()) g.seasons.sort((a, b) => (a === 0 ? 1 : b === 0 ? -1 : a - b));
  return [...groups.values()];
}

export function ReviewPage({ onChanged }: { onChanged?: () => void }) {
  const search = useSearch();
  const showId = positive(search.get("show"));
  const cardParam = positive(search.get("card"));
  const seasonView = search.get("view") === "season";

  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Cards approved here stay in the strip until you leave, so ← still reaches them.
  const [done, setDone] = useState<ReviewItem[]>([]);
  const [finished, setFinished] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api.get<{ items: ReviewItem[] }>("/api/review");
      setItems(r.items);
      setError(null);
      return r.items;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load the review list.");
      return null;
    }
  }, []);

  // Load on arrival and whenever you switch show; back on the show list, forget the strip you left.
  useEffect(() => {
    if (showId == null) setDone([]);
    else setFinished(null);
    load();
  }, [showId, load]);

  const all = useMemo(() => {
    const byId = new Map<number, ReviewItem>();
    for (const i of [...done, ...(items ?? [])]) byId.set(i.card_id, i);
    return [...byId.values()].sort(order);
  }, [items, done]);

  // An old /review?card=ID link: open that card's show.
  useEffect(() => {
    if (!items || showId != null || cardParam == null) return;
    const item = items.find((i) => i.card_id === cardParam);
    navigate(item ? reviewUrl(item.show.id, item.card_id) : "/review", true);
  }, [items, showId, cardParam]);

  const inShow = useMemo(() => (showId == null ? [] : all.filter((i) => i.show.id === showId)), [all, showId]);
  const current = cardParam != null && inShow.some((i) => i.card_id === cardParam) ? cardParam : null;

  // In a show without a (valid) card picked: start at its first card waiting, or go back to the list.
  useEffect(() => {
    if (!items || showId == null || current != null || seasonView) return;
    const first = items.filter((i) => i.show.id === showId).sort(order)[0];
    navigate(first ? reviewUrl(showId, first.card_id) : "/review", true);
  }, [items, showId, current]);

  if (!items) {
    return (
      <div className="flex flex-col gap-6 px-4 py-5 md:px-8 md:py-8 xl:px-10">
        <PageHeader title="Review" />
        {error ? (
          <Banner tone="error" title={error} />
        ) : (
          <span className="flex items-center gap-3 text-sm text-muted">
            <Spinner /> Loading…
          </span>
        )}
      </div>
    );
  }

  if (showId != null && cardParam != null && seasonView) {
    return (
      <ReviewSeason
        showId={showId}
        cardId={cardParam}
        onChanged={async () => {
          await load();
          onChanged?.();
        }}
      />
    );
  }

  if (showId != null && current != null) {
    const strip: StripItem[] = inShow.map((i) => ({
      card_id: i.card_id,
      version_id: i.version_id,
      title: i.episode.title,
      season: i.episode.season,
      number: i.episode.number,
      status: done.some((d) => d.card_id === i.card_id) ? (i.status === "artist" ? "artist" : "approved") : i.status,
      thumb: i.artist_pick || i.status === "artist" ? i.episode.thumb : null,
      show_title: i.show.title,
    }));
    return (
      <CardWorkspace
        cardId={current}
        strip={strip}
        stripTitle="To review"
        review
        onGo={(id) => navigate(reviewUrl(showId, id), true)}
        onApproved={async (id, use) => {
          const item = inShow.find((i) => i.card_id === id);
          if (item) setDone((d) => [...d.filter((x) => x.card_id !== id), { ...item, artist_pick: false, status: use === "artist" ? "artist" : "approved" }]);
          const left = ((await load()) ?? []).filter((l) => l.show.id === showId);
          const idx = inShow.findIndex((i) => i.card_id === id);
          const next =
            inShow.slice(idx + 1).find((i) => left.some((l) => l.card_id === i.card_id)) ?? left.find((l) => l.card_id !== id);
          onChanged?.();
          if (next) navigate(reviewUrl(showId, next.card_id), true);
          else {
            setFinished(`${item?.show.title ?? "That show"} is all reviewed.`);
            navigate("/review");
          }
        }}
        onChanged={onChanged}
        backHref="/review"
        backLabel="All shows"
        onSeason={() => navigate(reviewUrl(showId, current, true), true)}
      />
    );
  }

  if (showId != null || cardParam != null) {
    // Waiting for the redirect above.
    return (
      <div className="flex flex-col gap-6 px-4 py-5 md:px-8 md:py-8 xl:px-10">
        <PageHeader title="Review" />
        <span className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Loading…
        </span>
      </div>
    );
  }

  const groups = groupByShow(items);
  return (
    <div className="flex flex-col gap-7 px-4 py-5 md:px-8 md:py-8 xl:px-10">
      <PageHeader
        title="Review"
        subtitle="Cards wait here after they're laid out, until you approve them. Pick a show to start."
        actions={
          // The sidebar links the Queue on desktop; the rail and tab bar don't.
          <Link href="/queue" className="rounded-full bg-raised px-4 py-2.5 text-sm font-semibold xl:hidden">
            Queue
          </Link>
        }
      />
      {finished && groups.length > 0 && <Banner tone="info" title={finished} />}
      <NewEpisodesBar onQueued={onChanged} />
      {groups.length ? (
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-0.5">
            <span className="label-caps">Waiting for review</span>
            <span className="text-sm text-muted">
              {fmt(items.length)} {items.length === 1 ? "card" : "cards"} in {groups.length} {groups.length === 1 ? "show" : "shows"}.
            </span>
          </div>
          <div className="flex flex-col rounded-2xl bg-surface">
            {groups.map((g) => (
              <ShowRow key={g.show.id} group={g} />
            ))}
          </div>
        </div>
      ) : (
        <div className="flex flex-col items-start gap-4 rounded-2xl bg-surface px-6 py-6">
          <div className="flex flex-col gap-1">
            <span className="text-[15px] font-semibold">{finished ? "All done: nothing left to review" : "Nothing to review"}</span>
            <span className="text-sm text-muted">New cards show up here, from any show, as soon as they're laid out.</span>
          </div>
          <Button onClick={() => navigate("/")}>Go to the Library</Button>
        </div>
      )}
      <ReadyToSend onChanged={onChanged} />
    </div>
  );
}

const THUMBS = 8;

function ShowRow({ group }: { group: ShowGroup }) {
  const { show, cards } = group;
  const more = cards.length - THUMBS;
  const theirs = cards.filter((c) => c.artist_pick).length;
  const changed = cards.filter((c) => c.status === "stale" && !c.artist_pick).length;
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-line px-4 py-4 first:border-t-0 md:flex-nowrap md:px-5">
      <Poster path={show.poster ?? null} title={show.title} />
      <div className="flex min-w-0 flex-1 flex-col gap-1 md:w-[220px] md:flex-none md:shrink-0">
        <Link href={`/shows/${show.id}`} className="truncate text-[15px] font-semibold hover:text-accent">
          {show.title} {show.year && <span className="font-normal text-muted">({show.year})</span>}
        </Link>
        <span className="font-mono text-[11px] text-muted">
          {fmt(cards.length)} {cards.length === 1 ? "card" : "cards"} · {seasonsText(group.seasons)}
        </span>
        {theirs > 0 && (
          <span className="text-xs font-semibold text-artist">
            {fmt(theirs)} {theirs === 1 ? "has" : "have"} an artist's card: pick one
          </span>
        )}
        {changed > 0 && (
          <span className="text-xs text-muted">
            {fmt(changed)} changed in {server().label} since {changed === 1 ? "it was" : "they were"} sent
          </span>
        )}
        <Link href={`/shows/${show.id}/series`} className="text-xs text-muted underline-offset-4 hover:text-text hover:underline">
          Look them over in Series review
        </Link>
      </div>
      <div className="hidden min-w-0 flex-1 items-center gap-1.5 overflow-hidden md:flex">
        {cards.slice(0, THUMBS).map((c) => (
          <Link key={c.card_id} href={reviewUrl(show.id, c.card_id)} className="shrink-0">
            <img
              src={(c.artist_pick && plexImage(c.episode.thumb, 224, 126)) || cardImage(c.card_id, c.version_id, 112)}
              title={`${epLabel(c.episode.season, c.episode.number)} · ${c.episode.title}`}
              alt=""
              loading="lazy"
              className="h-[63px] w-[112px] rounded bg-raised object-cover hover:outline-2 hover:outline-accent"
            />
          </Link>
        ))}
        {more > 0 && <span className="pl-2 font-mono text-[11px] whitespace-nowrap text-muted">+{fmt(more)}</span>}
      </div>
      <Button variant="primary" onClick={() => navigate(reviewUrl(show.id, cards[0].card_id))} className="w-full shrink-0 md:w-auto">
        Review {fmt(cards.length)}
      </Button>
    </div>
  );
}

/** Review's "Whole season": the season of the card you were on, every episode, with ticks. */
function ReviewSeason({ showId, cardId, onChanged }: { showId: number; cardId: number; onChanged: () => Promise<void> }) {
  const [data, setData] = useState<ShowDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () =>
      api
        .get<ShowDetailResponse>(`/api/shows/${showId}`)
        .then(setData)
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load this show.")),
    [showId],
  );
  useEffect(() => {
    load();
  }, [load]);

  const season =
    data?.seasons.find((s) => s.episodes.some((e) => e.card_id === cardId)) ?? data?.seasons.find((s) => s.episodes.some((e) => canTick(e) || e.artist_pick));
  const eps = season?.episodes ?? [];
  const { ticked, tick, tickAll, clear } = useTicks(eps);
  const working = eps.some((e) => BUSY.includes(e.status));
  useEffect(() => {
    if (!working) return;
    const t = window.setTimeout(load, 2500);
    return () => window.clearTimeout(t);
  }, [data, working, load]);

  const back = useCallback(() => navigate(reviewUrl(showId, cardId), true), [showId, cardId]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || t?.closest("input, textarea, select, [contenteditable]")) return;
      if (e.key.toLowerCase() === "g") {
        e.preventDefault();
        back();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [back]);

  const changed = async (message: string) => {
    setNotice(message);
    await Promise.all([load(), onChanged()]);
  };

  const waits = (e: EpisodeRow) => canTick(e) || !!e.artist_pick; // to approve, or to pick
  // A card still waiting opens one by one in Review; any other opens in the card editor.
  const open = (ep: EpisodeRow) =>
    navigate(waits(ep) ? reviewUrl(showId, ep.card_id as number) : `/cards/${ep.card_id}`, waits(ep));

  if (error) return <div className="px-4 py-5 md:px-8 md:py-8 xl:px-10"><Banner tone="error" title={error} /></div>;
  if (!data) {
    return (
      <div className="flex items-center gap-3 px-4 py-16 text-sm text-muted md:px-8 xl:px-10">
        <Spinner /> Loading…
      </div>
    );
  }
  const name = !season ? "" : season.season === 0 ? "Specials" : `Season ${season.season}`;
  const waiting = eps.filter(waits).length;
  const approved = eps.filter((e) => e.status === "approved" || e.status === "applied").length;

  const approveSeason = async () => {
    if (!season) return;
    setBusy(true);
    try {
      const r = await api.post<{ approved: number }>(`/api/shows/${showId}/approve`, { season: season.season });
      await changed(`${r.approved} ${r.approved === 1 ? "card" : "cards"} in ${name} approved.`);
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't approve the cards.");
    }
    setBusy(false);
  };

  return (
    <div className="flex flex-col gap-6 px-4 py-5 md:px-8 md:py-8 xl:px-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Link href="/review" className="text-xs text-muted hover:text-text">
            ← All shows
          </Link>
          <h1 className="font-display truncate text-[30px] leading-9 font-extrabold tracking-[-0.03em] md:text-[36px] md:leading-10">
            {data.show.title}
          </h1>
          <span className="text-sm text-muted">
            {name} · {waiting ? `${fmt(waiting)} to review` : "nothing left to review"}
          </span>
        </div>
        <ViewSwitch season onPick={back} />
      </div>

      {notice && <Banner tone="info" title={notice} />}

      {season ? (
        <section className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <span className="label-caps">{name}</span>
            <span className="text-xs text-muted">
              {approved} of {eps.filter((e) => e.card_id).length} approved
            </span>
            <span className="flex-1" />
            <TickAll eps={eps} ticked={ticked} onClick={() => tickAll(eps)} />
            <Button variant="ghost" onClick={approveSeason} busy={busy} disabled={!eps.some(canTick) || working} className="px-2.5 py-1 text-xs">
              Approve {name.toLowerCase()}
            </Button>
            <Link href={`/shows/${showId}/series`} className="px-2.5 py-1 text-xs font-semibold text-muted hover:text-text">
              Every season
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-5">
            {eps.map((ep) => (
              <SeasonTile key={ep.id} ep={ep} here={ep.card_id === cardId} ticked={ticked} tick={tick} open={open} />
            ))}
          </div>
        </section>
      ) : (
        <p className="text-sm text-muted">This show has no cards yet.</p>
      )}

      <TickedBar showId={showId} ticked={ticked} onClear={clear} onDone={changed} />
    </div>
  );
}

function SeasonTile({
  ep,
  here,
  ticked,
  tick,
  open,
}: {
  ep: EpisodeRow;
  here: boolean;
  ticked: Set<number>;
  tick: (id: number, range: boolean) => void;
  open: (ep: EpisodeRow) => void;
}) {
  // The grid sizes the tile; the picture is drawn at a width that's sharp at any of its columns.
  return (
    <div className="min-w-0 [&>div]:!w-full">
      <Tile
        ep={ep}
        width={480}
        view="new"
        onOpen={open}
        here={here}
        ticked={!!ep.card_id && ticked.has(ep.card_id)}
        onTick={canTick(ep) ? (range) => tick(ep.card_id as number, range) : undefined}
      />
    </div>
  );
}
