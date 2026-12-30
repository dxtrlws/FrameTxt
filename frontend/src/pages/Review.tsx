// Review: first a list of the shows with cards waiting, then one episode at a time within the
// show you pick, with the Plex thumbnail as a small inset. A approves and moves on, L lays the
// card out again, S tries the next still, E opens the episode's own style, → skips. Approving never sends
// anything to Plex.
//
// G (or the button by the strip) goes to the card's whole season on the show's page, where cards can be ticked and approved together.
//
// URLs: /review (the show list), /review?show=ID&card=ID (reviewing one show). Old links still work: /review?card=ID
// opens that card's show, and …&view=season its season on the show's page.

import { NewEpisodesBar } from "./NewEpisodesBar";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, cardImage, epLabel, fmt, plexImage, type ReviewItem } from "../api";
import { NumberTicker } from "../components/magicui/number-ticker";
import { navigate, useSearch } from "../router";
import { Banner, Button, PageHeader, Spinner } from "../ui";
import { CardWorkspace } from "./CardEditor";
import type { StripItem } from "./CardShell";
import { ReadyToSend, ReviewRow, seasonsText } from "./ReadyToSend";
import { server } from "../server";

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

const reviewUrl = (show: number, card: number) => `/review?show=${show}&card=${card}`;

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

  // The whole season is on the show's page. It finds the season of a card that isn't waiting any more by itself.
  const toSeason = useCallback(
    (show: number, card: number) => {
      const season = all.find((i) => i.card_id === card)?.episode.season;
      navigate(`/shows/${show}?${season === undefined ? "" : `season=${season}&`}card=${card}`, true);
    },
    [all],
  );
  useEffect(() => {
    if (items && seasonView && showId != null && cardParam != null) toSeason(showId, cardParam);
  }, [items, seasonView, showId, cardParam, toSeason]);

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

  if (showId != null && current != null && !seasonView) {
    const strip: StripItem[] = inShow.map((i) => ({
      card_id: i.card_id,
      version_id: i.version_id,
      title: i.episode.title,
      season: i.episode.season,
      number: i.episode.number,
      status: done.some((d) => d.card_id === i.card_id) ? (i.status === "artist" ? "artist" : "approved") : i.status,
      thumb: i.artist_pick || i.status === "artist" ? i.episode.thumb : null,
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
          if (window.location.pathname !== "/review" || positive(new URLSearchParams(window.location.search).get("card")) !== id) return; // gone somewhere else meanwhile
          if (next) navigate(reviewUrl(showId, next.card_id), true);
          else {
            setFinished(`${item?.show.title ?? "That show"} is all reviewed.`);
            navigate("/review");
          }
        }}
        onChanged={onChanged}
        backHref="/review"
        backLabel="All shows"
        onSeason={() => toSeason(showId, current)}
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
    <div className="flex flex-col gap-8 px-4 py-5 md:px-8 md:py-8">
      <h1 className="flex flex-wrap items-baseline gap-x-3 gap-y-1 font-display text-[30px] leading-9 font-extrabold tracking-[-0.035em] md:text-[36px] md:leading-10">
        Review
        {items.length > 0 && (
          <span className="font-sans text-sm font-normal tracking-normal text-muted">
            <NumberTicker value={items.length} /> {items.length === 1 ? "card" : "cards"} in {fmt(groups.length)} {groups.length === 1 ? "show" : "shows"}
          </span>
        )}
      </h1>
      {finished && groups.length > 0 && <Banner tone="info" title={finished} />}
      <NewEpisodesBar onQueued={onChanged} />
      <section className="flex flex-col" aria-label="Waiting for you">
        <h2 className="border-b border-line pb-3 text-base leading-6 font-semibold">Waiting for you</h2>
        {groups.length ? (
          groups.map((g, i) => <ShowRow key={g.show.id} group={g} first={i === 0} />)
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-4 py-5">
            <div className="flex flex-col gap-1">
              <span className="text-[15px] font-semibold">{finished ? "All done: nothing left to review" : "Nothing to review"}</span>
              <span className="text-sm text-muted">New cards show up here, from any show, as soon as they're laid out.</span>
            </div>
            <Button onClick={() => navigate("/")}>Go to the Library</Button>
          </div>
        )}
      </section>
      <ReadyToSend onChanged={onChanged} main={!groups.length} />
    </div>
  );
}

const THUMBS = 8;

function ShowRow({ group, first }: { group: ShowGroup; first: boolean }) {
  const { show, cards } = group;
  const more = cards.length - THUMBS;
  const theirs = cards.filter((c) => c.artist_pick).length;
  const changed = cards.filter((c) => c.status === "stale" && !c.artist_pick).length;
  return (
    <ReviewRow
      show={show}
      season={group.seasons[0]}
      about={
        <>
          <span>{seasonsText(group.seasons)}</span>
          {theirs > 0 && (
            <span className="text-artist">
              {fmt(theirs)} {theirs === 1 ? "has" : "have"} an artist's card
            </span>
          )}
          {changed > 0 && (
            <span>
              {fmt(changed)} changed in {server().label} since {changed === 1 ? "it was" : "they were"} sent
            </span>
          )}
        </>
      }
      cards={cards.slice(0, THUMBS).map((c) => ({
        id: c.card_id,
        href: reviewUrl(show.id, c.card_id),
        src: (c.artist_pick && plexImage(c.episode.thumb, 256, 144)) || cardImage(c.card_id, c.version_id, 128),
        title: `${epLabel(c.episode.season, c.episode.number)} · ${c.episode.title}`,
      }))}
      more={more}
    >
      <Button variant={first ? "primary" : "secondary"} onClick={() => navigate(reviewUrl(show.id, cards[0].card_id))} className="w-full shrink-0 md:w-auto">
        Review {fmt(cards.length)}
      </Button>
    </ReviewRow>
  );
}
