// Review: first a list of the shows with cards waiting, then one episode at a time within the
// show you pick, with the Plex thumbnail as a small inset. A approves and moves on, L lays the
// card out again, S tries the next still, E opens more settings, → skips. Approving never sends
// anything to Plex.
//
// URLs: /review (the show list), /review?show=ID&card=ID (reviewing one show). An old
// /review?card=ID link opens that card's show.

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, cardImage, epLabel, fmt, type ReviewItem } from "../api";
import { Link, navigate, useSearch } from "../router";
import { Banner, Button, PageHeader, Spinner } from "../ui";
import { CardWorkspace, type StripItem } from "./CardEditor";
import { Poster } from "./Library";
import { ReadyToSend, seasonsText } from "./ReadyToSend";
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

type ShowGroup = { show: ReviewItem["show"]; cards: ReviewItem[]; seasons: number[]; stale: number };

function groupByShow(items: ReviewItem[]): ShowGroup[] {
  const groups = new Map<number, ShowGroup>();
  for (const i of [...items].sort(order)) {
    let g = groups.get(i.show.id);
    if (!g) groups.set(i.show.id, (g = { show: i.show, cards: [], seasons: [], stale: 0 }));
    g.cards.push(i);
    if (!g.seasons.includes(i.episode.season)) g.seasons.push(i.episode.season);
    if (i.status === "stale") g.stale += 1;
  }
  for (const g of groups.values()) g.seasons.sort((a, b) => (a === 0 ? 1 : b === 0 ? -1 : a - b));
  return [...groups.values()];
}

export function ReviewPage({ onChanged }: { onChanged?: () => void }) {
  const search = useSearch();
  const showId = positive(search.get("show"));
  const cardParam = positive(search.get("card"));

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
    if (!items || showId == null || current != null) return;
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

  if (showId != null && current != null) {
    const strip: StripItem[] = inShow.map((i) => ({
      card_id: i.card_id,
      version_id: i.version_id,
      title: i.episode.title,
      season: i.episode.season,
      number: i.episode.number,
      status: done.some((d) => d.card_id === i.card_id) ? "approved" : i.status,
      show_title: i.show.title,
    }));
    return (
      <CardWorkspace
        cardId={current}
        strip={strip}
        stripTitle="To review"
        review
        onGo={(id) => navigate(reviewUrl(showId, id), true)}
        onApproved={async (id) => {
          const item = inShow.find((i) => i.card_id === id);
          if (item) setDone((d) => [...d.filter((x) => x.card_id !== id), item]);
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
        {group.stale > 0 && (
          <span className="text-xs text-muted">
            {fmt(group.stale)} changed in {server().label} since {group.stale === 1 ? "it was" : "they were"} sent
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
              src={cardImage(c.card_id, c.version_id, 112)}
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
