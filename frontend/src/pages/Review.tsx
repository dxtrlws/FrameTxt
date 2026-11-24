// Review: one episode at a time across every show, with the Plex thumbnail as a small inset.
// A approves and moves on, L lays the card out again, S tries the next still, E opens more
// settings, → skips. Approving never sends anything to Plex.

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, type ReviewItem } from "../api";
import { navigate } from "../router";
import { Banner, Button, PageHeader, Spinner } from "../ui";
import { CardWorkspace, type StripItem } from "./CardEditor";
import { ReadyToSend } from "./ReadyToSend";

function order(a: ReviewItem, b: ReviewItem): number {
  return (
    a.show.title.localeCompare(b.show.title) ||
    a.show.id - b.show.id ||
    (a.episode.season === 0 ? 1 : 0) - (b.episode.season === 0 ? 1 : 0) ||
    a.episode.season - b.episode.season ||
    (a.episode.number ?? 0) - (b.episode.number ?? 0)
  );
}

export function ReviewPage({ onChanged }: { onChanged?: () => void }) {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState<number | null>(() => {
    const id = Number(new URLSearchParams(window.location.search).get("card"));
    return Number.isFinite(id) && id > 0 ? id : null;
  });
  // Cards approved here stay in the strip until you leave, so ← still reaches them.
  const [done, setDone] = useState<ReviewItem[]>([]);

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

  useEffect(() => {
    load().then((list) => {
      if (list && list.length) setCurrent((cur) => (cur != null && list.some((i) => i.card_id === cur) ? cur : list[0].card_id));
    });
  }, [load]);

  useEffect(() => {
    if (current != null) navigate(`/review?card=${current}`, true);
  }, [current]);

  const all = useMemo(() => {
    const byId = new Map<number, ReviewItem>();
    for (const i of [...done, ...(items ?? [])]) byId.set(i.card_id, i);
    return [...byId.values()].sort(order);
  }, [items, done]);

  const strip: StripItem[] = all.map((i) => ({
    card_id: i.card_id,
    version_id: i.version_id,
    title: i.episode.title,
    season: i.episode.season,
    number: i.episode.number,
    status: done.some((d) => d.card_id === i.card_id) ? "approved" : i.status,
    show_title: i.show.title,
  }));

  if (!items) {
    return (
      <div className="flex flex-col gap-6 px-10 py-8">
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

  // Nothing left: also after approving the last card here (the approved ones stay in `done`).
  if (!items.length || current == null) {
    return (
      <div className="flex flex-col gap-7 px-10 py-8">
        <PageHeader title="Review" subtitle="Cards wait here after they're laid out, until you approve them." />
        <div className="flex flex-col items-start gap-4 rounded-xl border border-line bg-surface px-6 py-6">
          <div className="flex flex-col gap-1">
            <span className="text-[15px] font-semibold">
              {done.length ? `All done: you approved ${done.length} ${done.length === 1 ? "card" : "cards"}` : "Nothing to review"}
            </span>
            <span className="text-sm text-muted">
              New cards show up here, from any show, as soon as they're laid out.
            </span>
          </div>
          <Button onClick={() => navigate("/")}>Go to the Library</Button>
        </div>
        <ReadyToSend onChanged={onChanged} />
      </div>
    );
  }

  return (
    <CardWorkspace
      cardId={current}
      strip={strip}
      stripTitle="To review"
      review
      onGo={setCurrent}
      onApproved={async (id) => {
        const item = all.find((i) => i.card_id === id);
        if (item) setDone((d) => [...d.filter((x) => x.card_id !== id), item]);
        const left = (await load()) ?? [];
        const idx = all.findIndex((i) => i.card_id === id);
        const next = all.slice(idx + 1).find((i) => left.some((l) => l.card_id === i.card_id)) ?? left.find((l) => l.card_id !== id);
        if (next) setCurrent(next.card_id);
        onChanged?.();
      }}
      onChanged={onChanged}
      backHref="/"
      backLabel="Library"
    />
  );
}
