// One season's cards as a grid, shared by Series review and Review's "Whole season" view. Each card waiting
// for review can be ticked; the bar under the grid approves the ticked ones. Clicking a picture opens the card.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, cardImage, checkFlags, epLabel, flagText, plexImage, type EpisodeRow } from "../api";
import { server } from "../server";
import { showsArtist } from "../artist";
import { Button, cx, Spinner } from "../ui";

export const BUSY = ["queued", "generating", "applying", "restoring"];
const DOT: Record<string, string> = {
  needs_review: "bg-review",
  stale: "bg-stale",
  taken_over: "bg-stale",
  approved: "bg-approved",
  applied: "bg-approved",
  failed: "bg-failed",
  artist: "bg-artist",
};
export const STATUS_TEXT: Record<string, string> = {
  needs_review: "Ready to review",
  get stale() { return `Changed in ${server().label}`; },
  taken_over: "Replaced by another app",
  approved: "Approved",
  get applied() { return `On ${server().label}`; },
  failed: "Failed",
  queued: "Queued",
  generating: "Laying out",
  get applying() { return `Sending to ${server().label}`; },
  restoring: "Restoring",
  artist: "Artist card",
};

/** Something to look at: a flag worth checking on a card not yet approved, a card changed in Plex, or a failure.
 *  Approving a card counts as having checked it. */
export function needsCheck(ep: EpisodeRow): boolean {
  if (ep.artist_pick || ep.status === "stale" || ep.status === "failed") return true;
  return ep.status === "needs_review" && checkFlags(ep.flags).length > 0;
}

/** A card that can be approved now, so it gets a tick box. */
export function canTick(ep: EpisodeRow): boolean {
  return !!ep.card_id && !!ep.version_id && !showsArtist(ep) && !ep.waiting_title && (ep.status === "needs_review" || ep.status === "stale");
}

export function Tile({
  ep,
  width,
  view,
  onOpen,
  ticked,
  onTick,
  here,
}: {
  ep: EpisodeRow;
  width: number;
  view: "new" | "plex";
  onOpen: (ep: EpisodeRow) => void;
  ticked?: boolean;
  /** Given for cards that can be ticked; `range` is a Shift-click. */
  onTick?: (range: boolean) => void;
  /** Review: the card you came from (outlined, with a line under it). */
  here?: boolean;
}) {
  const busy = BUSY.includes(ep.status);
  const theirs = showsArtist(ep); // the artist's card is the one on the server
  const pick = !!ep.artist_pick;
  const src =
    view === "new" && theirs
      ? plexImage(ep.thumb, width, Math.round((width * 9) / 16))
      : view === "new" && ep.card_id && ep.version_id
      ? cardImage(ep.card_id, ep.version_id, width)
      : ep.has_original
        ? `/api/episodes/${ep.id}/original?w=${Math.min(1920, width * 2)}`
        : plexImage(ep.thumb, width, Math.round((width * 9) / 16));
  const flags = checkFlags(ep.flags);
  const done = ep.status === "approved" || ep.status === "applied" || (theirs && !pick);
  const name = `${epLabel(ep.season, ep.number)} ${ep.title}`;
  return (
    <div className="group flex shrink-0 flex-col gap-1" style={{ width }}>
      <div className={cx("relative overflow-hidden rounded", ticked ? "outline-2 outline-text" : here && "outline-2 outline-dashed outline-text/70")}>
        <button
          onClick={() => ep.card_id && onOpen(ep)}
          disabled={!ep.card_id}
          title={[name, pick ? "Pick a card" : STATUS_TEXT[ep.status], ...flags.map(flagText)].filter(Boolean).join("\n")}
          className="block w-full text-left disabled:cursor-default"
        >
          {src ? (
            <img src={src} alt={name} loading="lazy" className="aspect-video w-full bg-raised object-cover group-hover:brightness-110" />
          ) : (
            <div className="flex aspect-video w-full items-center justify-center bg-raised text-[10px] text-muted">No picture</div>
          )}
        </button>
        {busy && (
          <span className="pointer-events-none absolute inset-0 flex items-center justify-center bg-ground/55">
            <Spinner />
          </span>
        )}
        <span className={cx("pointer-events-none absolute top-1.5 left-1.5 h-2 w-2 rounded-full ring-1 ring-ground/60", theirs ? DOT.artist : (DOT[ep.status] ?? "bg-queued"))} />
        {onTick ? (
          <button
            role="checkbox"
            aria-checked={!!ticked}
            aria-label={`Tick ${name}`}
            onClick={(e) => onTick(e.shiftKey)}
            className={cx(
              "absolute top-1.5 right-1.5 flex h-[18px] w-[18px] items-center justify-center rounded-[5px] transition-opacity",
              ticked ? "bg-text" : "border-[1.5px] border-text/75 bg-ground/45 opacity-70 group-hover:opacity-100 focus-visible:opacity-100",
            )}
          >
            {ticked && (
              <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
                <path d="M2.5 6.2l2.3 2.3 4.7-5" fill="none" stroke="var(--color-ground)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            )}
          </button>
        ) : (
          flags.length > 0 &&
          !done &&
          !pick && <span className="pointer-events-none absolute top-1 right-1 rounded bg-stale px-1 font-mono text-[9px] font-semibold text-ground">!</span>
        )}
      </div>
      <span className="w-full truncate font-mono text-[10px] text-muted">
        {epLabel(ep.season, ep.number)} · {ep.title}
      </span>
      {theirs && <span className="w-full truncate text-[11px] font-semibold text-artist">{pick ? "Pick a card" : "Artist card"}</span>}
      {here && <span className="w-full text-[11px] font-semibold text-text">You were here</span>}
      {!done && !pick && (flags.length > 0 || ep.status === "stale" || ep.status === "failed") && (
        <span className={cx("w-full truncate text-[11px]", ep.status === "failed" ? "text-failed" : "text-stale")}>
          {ep.status === "stale" ? `Changed in ${server().label}` : ep.status === "failed" ? "Layout failed" : flags.map(flagText).join(" · ")}
        </span>
      )}
    </div>
  );
}

/** The ticked cards of a page. `order` is every card on the page in the order shown, for Shift-click runs. */
export function useTicks(order: EpisodeRow[]) {
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const last = useRef<number | null>(null);

  // A card that was approved (or laid out again) since it was ticked drops off.
  const tickable = order.filter(canTick).map((e) => e.card_id as number);
  const key = tickable.join(",");
  useEffect(() => {
    const ok = new Set(key ? key.split(",").map(Number) : []);
    setTicked((t) => {
      const kept = [...t].filter((id) => ok.has(id));
      return kept.length === t.size ? t : new Set(kept);
    });
  }, [key]);

  const tick = useCallback(
    (cardId: number, range: boolean) => {
      setTicked((t) => {
        const next = new Set(t);
        const on = !t.has(cardId);
        if (range && last.current != null && tickable.includes(last.current)) {
          const a = tickable.indexOf(last.current);
          const b = tickable.indexOf(cardId);
          for (const id of tickable.slice(Math.min(a, b), Math.max(a, b) + 1)) next.add(id);
        } else if (on) next.add(cardId);
        else next.delete(cardId);
        return next;
      });
      last.current = cardId;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key],
  );

  const tickAll = useCallback((eps: EpisodeRow[]) => {
    setTicked((t) => {
      const ids = eps.filter(canTick).map((e) => e.card_id as number);
      const allOn = ids.every((id) => t.has(id));
      const next = new Set(t);
      for (const id of ids) {
        if (allOn) next.delete(id);
        else next.add(id);
      }
      return next;
    });
  }, []);

  const clear = useCallback(() => setTicked(new Set()), []);

  useEffect(() => {
    if (!ticked.size) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && clear();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ticked.size, clear]);

  return { ticked, tick, tickAll, clear };
}

/** "Tick all N to review" for one season, or "Untick all" once they all are. */
export function TickAll({ eps, ticked, onClick }: { eps: EpisodeRow[]; ticked: Set<number>; onClick: () => void }) {
  const ids = eps.filter(canTick).map((e) => e.card_id as number);
  if (!ids.length) return null;
  const allOn = ids.every((id) => ticked.has(id));
  return (
    <Button variant="ghost" onClick={onClick} className="px-2.5 py-1 text-xs">
      {allOn ? "Untick all" : `Tick all ${ids.length} to review`}
    </Button>
  );
}

/** The bar under the grid while cards are ticked. Approving sends nothing to the server. */
export function TickedBar({
  showId,
  ticked,
  onClear,
  onDone,
}: {
  showId: number;
  ticked: Set<number>;
  onClear: () => void;
  onDone: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  if (!ticked.size) return null;
  const approve = async () => {
    setBusy(true);
    try {
      const r = await api.post<{ approved: number }>(`/api/shows/${showId}/approve`, { card_ids: [...ticked] });
      onClear();
      onDone(`${r.approved} ${r.approved === 1 ? "card" : "cards"} approved.`);
    } catch (e) {
      onDone(e instanceof ApiError ? e.message : "Couldn't approve the cards.");
    }
    setBusy(false);
  };
  return (
    <div className="sticky bottom-[calc(var(--tabbar,60px)+env(safe-area-inset-bottom)+16px)] z-30 flex justify-center md:bottom-6">
      <div role="status" className="flex items-center gap-4 rounded-full bg-raised py-2 pr-2 pl-5 shadow-[0_16px_40px_rgba(0,0,0,0.45)]">
        <span className="text-sm font-semibold whitespace-nowrap">{ticked.size} ticked</span>
        <span className="hidden text-[13px] text-muted md:inline">Shift-click ticks a run</span>
        <div className="flex items-center gap-1">
          <Button variant="ghost" onClick={onClear} disabled={busy} className="px-3.5 py-2">
            Clear
          </Button>
          <Button variant="primary" onClick={approve} busy={busy} className="px-4 py-2">
            Approve {ticked.size}
          </Button>
        </div>
      </div>
    </div>
  );
}

/** Review: one card at a time, or the card's whole season (G). */
export function ViewSwitch({ season, onPick }: { season: boolean; onPick: () => void }) {
  const opt = (on: boolean, label: string) => (
    <button
      role="radio"
      aria-checked={on}
      onClick={() => !on && onPick()}
      className={cx("rounded-full px-3.5 py-1.5 text-[13px] whitespace-nowrap", on ? "bg-text font-bold text-ground" : "font-semibold text-muted hover:text-text")}
    >
      {label}
    </button>
  );
  return (
    <div className="flex items-center gap-2.5" title="Switch with G">
      <div role="radiogroup" aria-label="Review" className="flex rounded-full border border-line bg-surface p-[3px]">
        {opt(!season, "One card")}
        {opt(season, "Whole season")}
      </div>
      <kbd className="hidden rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-muted md:inline">G</kbd>
    </div>
  );
}
