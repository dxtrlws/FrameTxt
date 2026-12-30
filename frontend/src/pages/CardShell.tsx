// The frame around one card: a bar on top, the other episodes on the left, the card in the middle and its settings on the
// right, filling the window. With less room, the episodes are a row under the card, and on a card you edit the settings
// are a panel along the bottom. Designs: Paper, "28 shadcn rebuild", 04 and 11.

import { ArrowLeft, LayoutGrid } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { motionOk, useA11y, ZOOM } from "../a11y";
import { cardImage, epLabel, plexImage, type CardDetail } from "../api";
import { Select } from "../components/ui/select";
import { Link } from "../router";
import { cx, useMedia } from "../ui";

/** Whether there's room for the three columns; the sidebar gives up its place then. A bigger Text size needs more. */
export function useWideEditor(): boolean {
  const { textSize } = useA11y();
  return useMedia(`(min-width: ${1024 * ZOOM[textSize]}px)`);
}

export type StripItem = {
  card_id: number;
  version_id: number | null;
  title: string;
  season: number;
  number: number | null;
  status: string;
  /** The server's picture, where that's the artist's card. */
  thumb?: string | null;
};

/** `sheet`: the settings on a narrow screen. Without it (nothing to edit) the page just scrolls. */
export function CardShell({
  episode,
  backHref,
  backLabel,
  status,
  actions,
  strip,
  panel,
  sheet,
  lifted = false,
  onLift,
  children,
}: {
  episode: CardDetail["episode"];
  backHref: string;
  backLabel: string;
  status?: ReactNode;
  actions?: ReactNode;
  strip: ReactNode;
  panel?: ReactNode;
  sheet?: ReactNode;
  /** Whether the panel along the bottom covers the row of episodes. */
  lifted?: boolean;
  onLift?: (up: boolean) => void;
  children: ReactNode;
}) {
  const wide = useWideEditor();
  // A very short window (a phone on its side) scrolls instead of squeezing the panel.
  const { textSize } = useA11y();
  const tall = useMedia(`(min-height: ${620 * ZOOM[textSize]}px)`);
  const about = `${episode.show_title} · ${epLabel(episode.season, episode.number)}`;
  const back = (
    <Link href={backHref} aria-label={`Back to ${backLabel}`} title={`Back to ${backLabel}`} className="flex size-9 shrink-0 items-center justify-center rounded-lg text-soft hover:bg-raised">
      <ArrowLeft className="size-4" aria-hidden />
    </Link>
  );

  if (wide)
    return (
      <div className="flex h-view flex-col">
        <header className="flex shrink-0 items-center gap-2.5 border-b border-line px-5 py-3.5">
          {back}
          <div className="flex min-w-0 flex-1 items-baseline gap-2.5">
            <h1 className="min-w-0 truncate font-display text-[20px] leading-[26px] font-extrabold tracking-[-0.03em]" title={episode.title}>
              {episode.title}
            </h1>
            <span className="max-w-[45%] shrink-0 truncate font-mono text-xs text-muted">{about}</span>
          </div>
          {status}
          {actions}
        </header>
        <div className="flex min-h-0 flex-1">
          <aside aria-label="Episodes" className="flex w-[148px] shrink-0 xl:w-[176px] flex-col gap-3 border-r border-line pt-4">
            {strip}
          </aside>
          <div className="flex min-w-0 flex-1 flex-col gap-4 overflow-y-auto px-6 py-5">{children}</div>
          {panel && (
            <aside aria-label="Settings for this card" className="w-[336px] shrink-0 scroll-pb-48 overflow-y-auto border-l border-line">
              {panel}
            </aside>
          )}
        </div>
      </div>
    );

  return (
    <div className={cx("flex min-h-view flex-col", !!sheet && tall && "h-view")}>
      <header className="flex shrink-0 items-center gap-1.5 px-2 py-2.5 md:px-5">
        {back}
        <div className="flex min-w-0 flex-1 flex-col">
          <h1 className="truncate text-[15px] leading-[21px] font-semibold">{episode.title}</h1>
          <span className="truncate font-mono text-[11px] leading-[15px] text-muted">{about}</span>
        </div>
        {status}
        {actions}
      </header>
      {children}
      <div className={cx("grid shrink-0 transition-[grid-template-rows] duration-200", lifted && sheet ? "grid-rows-[0fr]" : "grid-rows-[1fr]")} inert={lifted && !!sheet}>
        <div className="flex min-h-0 flex-col gap-2 overflow-hidden">{strip}</div>
      </div>
      {sheet && <Sheet lifted={lifted} onLift={(up) => onLift?.(up)}>{sheet}</Sheet>}
    </div>
  );
}

/** The panel along the bottom. Its handle lifts it over the row of episodes, for more room. */
function Sheet({ lifted, onLift, children }: { lifted: boolean; onLift: (up: boolean) => void; children: ReactNode }) {
  const from = useRef<number | null>(null);
  const dragged = useRef(false);
  return (
    <section aria-label="Settings for this card" className="flex min-h-[240px] flex-1 animate-slide-up flex-col rounded-t-2xl border-t border-edge-strong bg-surface">
      <button
        type="button"
        aria-label="More room for the settings"
        aria-pressed={lifted}
        className="flex h-6 shrink-0 touch-none items-center justify-center"
        onPointerDown={(e) => {
          from.current = e.clientY;
          dragged.current = false;
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerUp={(e) => {
          const by = e.clientY - (from.current ?? e.clientY);
          if (Math.abs(by) < 20) return;
          dragged.current = true;
          onLift(by < 0);
        }}
        onClick={() => {
          if (!dragged.current) onLift(!lifted);
          dragged.current = false;
        }}
      >
        <span className="h-1 w-9 rounded-full bg-edge-strong" />
      </button>
      {children}
    </section>
  );
}

const STATES: Record<string, { dot: string; text: string }> = {
  approved: { dot: "bg-approved", text: "approved" },
  applied: { dot: "bg-approved", text: "sent" },
  needs_review: { dot: "bg-review", text: "to review" },
  artist: { dot: "bg-artist", text: "artist's card" },
  failed: { dot: "bg-failed", text: "failed" },
  stale: { dot: "bg-stale", text: "changed since it was sent" },
  taken_over: { dot: "bg-stale", text: "replaced by another app" },
};

export type SeasonChoice = { season: number; label: string; card_id: number };

/** The season's cards, or in Review the ones waiting. */
export function CardStrip({
  items,
  current,
  title,
  seasons,
  onGo,
  onSeason,
}: {
  items: StripItem[];
  current: number;
  title: string;
  /** Seasons to go to, each by its first card. */
  seasons?: SeasonChoice[];
  onGo: (cardId: number) => void;
  /** Review: the card's whole season, on the show's page. */
  onSeason?: () => void;
}) {
  const wide = useWideEditor();
  const box = useRef<HTMLDivElement>(null);
  const index = items.findIndex((i) => i.card_id === current);
  const season = items[index]?.season;
  const mixed = new Set(items.map((i) => i.season)).size > 1;
  useEffect(() => {
    // Only the strip scrolls (scrollIntoView would also move the page).
    const el = box.current?.querySelector<HTMLElement>(`[data-card="${current}"]`);
    if (!box.current || !el) return;
    const behavior = motionOk() ? "smooth" : "auto";
    if (wide) box.current.scrollTo({ top: el.offsetTop - box.current.clientHeight / 2 + el.clientHeight / 2, behavior });
    else box.current.scrollTo({ left: el.offsetLeft - box.current.clientWidth / 2 + el.clientWidth / 2, behavior });
  }, [current, wide, items.length]);

  return (
    <>
      <div className={cx("flex shrink-0 items-center gap-2", wide ? "pr-4 pl-5" : "px-4 pt-3 md:px-7")}>
        {seasons && seasons.length > 1 && season !== undefined ? (
          <Select
            label="Season"
            value={season}
            options={seasons.map((s) => ({ value: s.season, label: s.label }))}
            onChange={(n) => n !== season && onGo(seasons.find((s) => s.season === n)!.card_id)}
            className="h-8 w-full max-md:max-w-40 md:max-lg:max-w-40"
          />
        ) : (
          <span className={cx("flex min-w-0 flex-1 text-[13px] leading-[18px] font-semibold whitespace-nowrap", wide ? "min-h-8 flex-col justify-center" : "items-baseline gap-2 py-1.5")}>
            {title}
            {index >= 0 && (
              <span className="font-mono text-[11px] font-normal text-muted">
                {index + 1} of {items.length}
              </span>
            )}
          </span>
        )}
        {!wide && seasons && seasons.length > 1 && index >= 0 && (
          <span className="font-mono text-[11px] text-muted">
            {index + 1} of {items.length}
          </span>
        )}
        {onSeason && (
          <button type="button" onClick={onSeason} aria-label="Whole season" title="See the whole season on the show's page (G)" className="flex size-8 shrink-0 items-center justify-center rounded-lg text-soft hover:bg-raised">
            <LayoutGrid className="size-4" aria-hidden />
          </button>
        )}
      </div>
      <div ref={box} className={cx("relative flex", wide ? "min-h-0 flex-1 flex-col gap-3 overflow-y-auto pt-1 pr-4 pb-4 pl-5 [scrollbar-width:thin]" : "no-scrollbar gap-2.5 overflow-x-auto px-4 pt-1 pb-3 md:px-7")}>
        {items.map((it) => {
          const on = it.card_id === current;
          const label = epLabel(it.season, it.number);
          const state = STATES[it.thumb ? "artist" : it.status];
          const name = `${label} ${it.title}${state ? `, ${state.text}` : ""}`;
          return (
            <button
              key={it.card_id}
              type="button"
              data-card={it.card_id}
              onClick={() => onGo(it.card_id)}
              aria-current={on || undefined}
              aria-label={name}
              title={name}
              className={cx("group flex shrink-0 flex-col gap-1 text-left", wide ? "w-full" : "w-24 md:w-32")}
            >
              <span className={cx("block w-full overflow-hidden rounded-md", on ? "outline-2 outline-offset-2 outline-text" : "group-hover:outline-2 group-hover:outline-offset-2 group-hover:outline-edge-strong")}>
                {it.thumb || it.version_id ? (
                  <img src={(it.thumb && plexImage(it.thumb, 336, 189)) || cardImage(it.card_id, it.version_id!, 168)} alt="" loading="lazy" className="aspect-video w-full bg-raised object-cover" />
                ) : (
                  <span className="block aspect-video w-full bg-raised" />
                )}
              </span>
              <span className={cx("flex w-full items-center gap-1.5 font-mono text-xs leading-[17px]", on ? "text-text" : "text-muted")}>
                <span className="min-w-0 flex-1 truncate">{mixed || it.number == null ? label : `E${String(it.number).padStart(2, "0")}`}</span>
                <span className={cx("size-[7px] shrink-0 rounded-full", state?.dot ?? "bg-queued")} />
              </span>
            </button>
          );
        })}
      </div>
    </>
  );
}
