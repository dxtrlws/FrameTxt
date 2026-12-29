// One season's cards as a grid, for the show's page. Each card waiting for review can be ticked; the bar under the grid
// approves the ticked ones. Clicking a picture opens the card.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, cardImage, checkFlags, epLabel, flagText, plexImage, type EpisodeRow } from "../api";
import { server } from "../server";
import { showsArtist, waitingText } from "../artist";
import { Checkbox } from "../components/ui/checkbox";
import { Segmented } from "../components/ui/segmented";
import { Button, cx, Spinner, windowOpen } from "../ui";
import { StatusTag } from "./Library";

export const BUSY = ["queued", "generating", "applying", "restoring"];
const BUSY_TEXT: Record<string, string> = {
  queued: "Queued",
  generating: "Laying out…",
  get applying() { return `Sending to ${server().label}…`; },
  restoring: "Restoring…",
};
const STATUS: Record<string, { text: string; dot: string }> = {
  needs_review: { text: "To review", dot: "bg-review" },
  approved: { text: "Approved", dot: "bg-approved/60" },
  applied: { text: "Sent", dot: "bg-approved" },
  get stale() { return { text: `Changed in ${server().label}`, dot: "bg-stale" }; },
  taken_over: { text: "Replaced by another app", dot: "bg-stale" },
  failed: { text: "Failed", dot: "bg-failed" },
};
const PICK = { text: "Pick a card", dot: "bg-artist" };
const ARTIST = { text: "Artist card", dot: "bg-artist" };
/** About the main server: when the server pills are there they say these, so the picture doesn't repeat them. */
const ON_SERVER = new Set(["applied", "stale", "taken_over"]);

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

/** The picture an episode has: FrameTxt's card, the artist's, or (`view` "original") the one the server had before. */
function pictureOf(ep: EpisodeRow, view: "new" | "original", width: number): string | null {
  const plain = plexImage(ep.thumb, width, Math.round((width * 9) / 16)) ?? null;
  if (view === "original") return ep.has_original ? `/api/episodes/${ep.id}/original?w=${Math.min(1920, width * 2)}` : plain;
  return !showsArtist(ep) && ep.card_id && ep.version_id ? cardImage(ep.card_id, ep.version_id, width) : plain;
}

/** One episode: its picture, what state it's in, and which servers have it (`where`: a few words; `pills`: when there's more to say). */
export function EpisodeCard({
  ep,
  width,
  view,
  onOpen,
  ticked,
  onTick,
  here,
  where,
  pills,
}: {
  ep: EpisodeRow;
  /** How wide the picture is drawn. The grid sizes the tile. */
  width: number;
  view: "new" | "original";
  onOpen: () => void;
  ticked?: boolean;
  /** Given for cards that can be ticked; `range` is a Shift-click. */
  onTick?: (range: boolean) => void;
  /** The card you came from in Review. */
  here?: boolean;
  where?: string | null;
  pills?: ReactNode;
}) {
  const [broken, setBroken] = useState<string | null>(null);
  const artist = showsArtist(ep); // the artist's card is the one on the server
  const waits = ep.waiting_title && !artist;
  const busy = BUSY.includes(ep.status);
  const src = pictureOf(ep, view, width);
  const status = ep.artist_pick ? PICK : artist ? ARTIST : pills && ON_SERVER.has(ep.status) ? null : STATUS[ep.status];
  // Approving counts as having looked, but a still nobody picked is still missing then
  const flags = artist || busy ? [] : (ep.status === "needs_review" ? checkFlags(ep.flags) : (ep.flags ?? []).filter((f) => f === "pick_a_still")).map(flagText);
  const placed = ep.layout_source === "vision_model" ? "Your AI model chose the spot" : ep.layout_source === "rules" ? "FrameTxt's built-in rules chose the spot" : null;
  return (
    <div className="group flex min-w-0 flex-col gap-2">
      <div className="relative">
        <button
          type="button"
          onClick={onOpen}
          disabled={!ep.card_id && !waits}
          title={waits ? "Lay it out with this title anyway" : (!artist && placed) || undefined}
          className={cx(
            "relative block w-full overflow-hidden rounded-lg bg-raised text-left ring-poster/0 transition enabled:hover:ring-2 enabled:hover:ring-poster disabled:cursor-default",
            ticked && "outline-2 outline-offset-2 outline-text",
            !ticked && here && "outline-2 outline-offset-2 outline-dashed outline-text/70",
          )}
        >
          {src && broken !== src ? (
            <img src={src} alt={`${epLabel(ep.season, ep.number)} ${ep.title}`} loading="lazy" onError={() => setBroken(src)} className={cx("aspect-video w-full object-cover", waits && "opacity-35")} />
          ) : (
            <span className="flex aspect-video w-full items-center justify-center text-xs text-muted">No picture</span>
          )}
          {busy && (
            <span className="absolute inset-0 flex items-center justify-center gap-2 bg-label/60 text-xs font-medium text-on-label">
              <Spinner /> {BUSY_TEXT[ep.status]}
            </span>
          )}
        </button>
        {!busy && status && (
          <StatusTag dot={status.dot} className="pointer-events-none top-2 right-2">
            {status.text}
          </StatusTag>
        )}
        {onTick && (
          <Checkbox
            checked={!!ticked}
            onClick={(e) => {
              e.preventDefault(); // `onTick` decides: a Shift-click ticks a run
              onTick(e.shiftKey);
            }}
            aria-label={`Tick ${epLabel(ep.season, ep.number)} ${ep.title}`}
            className="absolute top-2 left-2 size-5 border-on-label/80 bg-label/60 data-checked:border-on-label data-checked:bg-on-label data-checked:text-label"
          />
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className={cx("truncate text-sm leading-5 font-semibold", waits ? "text-muted italic" : "text-text")} title={ep.title}>
          {waits ? `${ep.title || "Untitled"} · waiting for the real title` : ep.title}
        </span>
        <span className="flex justify-between gap-3 text-xs leading-[18px] text-muted">
          <span className="font-mono whitespace-nowrap">
            {epLabel(ep.season, ep.number)}
            {!artist && placed && <span title={placed}> · {ep.layout_source === "vision_model" ? "AI" : "Rules"}</span>}
          </span>
          {where && <span className="truncate">{where}</span>}
        </span>
        {here && <span className="text-xs leading-[18px] font-semibold">You were here</span>}
        {flags.length > 0 && <span className="text-xs leading-[18px] font-semibold text-stale">{flags.join(" · ")}</span>}
        {ep.kometa_overlay && <span className="text-xs leading-[18px] text-stale">Has a Kometa overlay label</span>}
        {pills}
      </div>
    </div>
  );
}

/** With AURA in play for the show: an episode nobody has made a card for, with the button that lays it out. */
export function MissingTile({ ep, onLayOut, pills }: { ep: EpisodeRow; onLayOut: () => Promise<void>; pills?: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const wait = ep.artist_days_left;
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <button
        type="button"
        onClick={async () => {
          setBusy(true);
          await onLayOut();
          setBusy(false);
        }}
        disabled={busy}
        className={cx("flex aspect-video w-full items-center justify-center gap-2 rounded-lg border border-dashed border-edge-strong text-sm font-semibold hover:bg-surface", !!wait && "text-muted hover:text-text")}
      >
        {busy && <Spinner />} {wait ? "Lay out now" : "Lay out"}
      </button>
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate text-sm leading-5 font-semibold">{ep.title}</span>
        <span className="font-mono text-xs leading-[18px] text-muted">{epLabel(ep.season, ep.number)}</span>
        <span className={cx("text-xs leading-[18px] font-semibold", wait ? "text-muted" : "text-stale")}>{wait ? waitingText(wait) : "Missing"}</span>
        {pills}
      </div>
    </div>
  );
}

/** The ticked cards of a show. `order` is every card that can stay ticked; `shown` the ones on screen, for Shift-click runs. */
export function useTicks(order: EpisodeRow[], shown: EpisodeRow[]) {
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const last = useRef<number | null>(null);

  // A card that was approved (or laid out again) since it was ticked drops off.
  const tickable = order.filter(canTick).map((e) => e.card_id as number);
  const key = tickable.join(",");
  const run = shown.filter(canTick).map((e) => e.card_id as number);
  const runKey = run.join(",");
  useEffect(() => {
    const ok = new Set(key ? key.split(",").map(Number) : []);
    setTicked((t) => {
      const kept = [...t].filter((id) => ok.has(id));
      return kept.length === t.size ? t : new Set(kept);
    });
  }, [key]);

  const tick = useCallback(
    (cardId: number, range: boolean) => {
      const from = last.current; // read now: React may run the function below after it has changed
      setTicked((t) => {
        const next = new Set(t);
        const on = !t.has(cardId);
        if (range && from != null && run.includes(from)) {
          const a = run.indexOf(from);
          const b = run.indexOf(cardId);
          for (const id of run.slice(Math.min(a, b), Math.max(a, b) + 1)) next.add(id);
        } else if (on) next.add(cardId);
        else next.delete(cardId);
        return next;
      });
      last.current = cardId;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [runKey],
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
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !windowOpen() && clear();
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
    <button type="button" onClick={onClick} className="font-semibold text-text hover:underline">
      {allOn ? "Untick all" : `Tick all ${ids.length} to review`}
    </button>
  );
}

/** The bar under the grid while cards are ticked. Approving sends nothing to the server. */
export function TickedBar({
  showId,
  ticked,
  elsewhere,
  onClear,
  onDone,
}: {
  showId: number;
  ticked: Set<number>;
  /** How many of them are in seasons that aren't open. */
  elsewhere: number;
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
      <div role="status" className="flex items-center gap-4 rounded-xl border border-edge bg-popover py-2 pr-2 pl-5 shadow-[0_16px_40px_rgba(0,0,0,0.45)]">
        <span className="text-sm font-semibold whitespace-nowrap">{ticked.size} ticked{elsewhere > 0 && <span className="font-normal text-muted">, {elsewhere} in other seasons</span>}</span>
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

/** Review: one card at a time, or the card's whole season on the show's page (G). */
export function ViewSwitch({ onSeason }: { onSeason: () => void }) {
  return (
    <div className="flex items-center gap-2.5" title="Switch with G">
      <Segmented
        label="Review"
        value="card"
        onChange={onSeason}
        options={[
          { value: "card", label: "One card" },
          { value: "season", label: "Whole season" },
        ]}
      />
      <kbd className="hidden rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-muted md:inline">G</kbd>
    </div>
  );
}
