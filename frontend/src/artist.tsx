// Small pieces about artists' title cards from AURA, shared by the pages. Violet always means "made by an artist",
// green "made by FrameTxt", amber "missing". Designs: Paper, page "25 AURA artist cards".

import { fmt, type Coverage, type EpisodeRow } from "./api";
import { formatDate, formatWhen } from "./time";
import { cx } from "./ui";

/** "NorthPier", or "the artist" when AURA doesn't name one; `start` for the start of a sentence. */
export const artistName = (name: string | null | undefined, start = false) => name || (start ? "The artist" : "the artist");
/** "Artist card by NorthPier" / "Artist card". */
export const artistCard = (name: string | null | undefined) => (name ? `Artist card by ${name}` : "Artist card");

/** The server shows the artist's card for this episode, whether or not there's still one to pick. */
export const showsArtist = (ep: Pick<EpisodeRow, "artist_covers" | "artist_pick">) => !!(ep.artist_covers || ep.artist_pick);

export const daysText = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;
export const waitingText = (days: number) => `Waiting for the artist · ${daysText(days)} left`;

/** "today at 3:12 AM", "yesterday at 9:14 PM" or "on Dec 11": when something happened, inside a sentence. */
export function whenText(at: string): string {
  const w = formatWhen(at);
  const m = /^(Today|Yesterday), (.+)$/.exec(w);
  return m ? `${m[1].toLowerCase()} at ${m[2]}` : `on ${formatDate(at, true)}`;
}

export function InfoIcon({ className }: { className?: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden className={cx("shrink-0", className)}>
      <circle cx="8" cy="8" r="6.5" />
      <path d="M8 7.2V11" strokeLinecap="round" />
      <circle cx="8" cy="5" r="0.9" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** Whose cards a show's episodes have, as one thin bar. */
export function CoverageBar({ of }: { of: Coverage }) {
  const parts = [
    { n: of.artist, color: "bg-artist" },
    { n: of.frametxt, color: "bg-approved" },
    { n: of.missing, color: "bg-edge-strong" },
  ].filter((p) => p.n > 0);
  return (
    <div className="flex h-1 gap-0.5" aria-hidden>
      {(parts.length ? parts : [{ n: 1, color: "bg-raised" }]).map((p) => (
        <span key={p.color} className={cx("h-1 min-w-1 basis-0 rounded-full", p.color)} style={{ flexGrow: p.n }} />
      ))}
    </div>
  );
}

/** "14 artist · 8 FrameTxt", or "No cards yet". */
export function coverageText(c: Coverage): string {
  return [c.artist > 0 ? `${fmt(c.artist)} artist` : null, c.frametxt > 0 ? `${fmt(c.frametxt)} FrameTxt` : null].filter(Boolean).join(" · ") || "No cards yet";
}

export function CoverageLegend() {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted">
      {[
        ["bg-artist", "Artist card from AURA"],
        ["bg-approved", "Filled in by FrameTxt"],
        ["bg-edge-strong", "Missing"],
      ].map(([color, text]) => (
        <span key={text} className="flex items-center gap-2">
          <span className={cx("h-1 w-4 rounded-full", color)} aria-hidden />
          {text}
        </span>
      ))}
    </div>
  );
}
