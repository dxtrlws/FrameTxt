import { type ReactNode } from "react";
import { cardImage, epLabel, plexImage, type CardDetail } from "../api";
import { artistCard, artistName } from "../artist";
import { Link } from "../router";
import { server } from "../server";
import { Banner, Button, Key } from "../ui";

type Props = {
  detail: CardDetail;
  busy: boolean;
  /** The choice being saved. */
  picking: "artist" | "frametxt" | null;
  error: string | null;
  onKeep: () => void;
  onUse: () => void;
  onEdit: () => void;
  onPrev?: () => void;
  onNext?: () => void;
  backHref: string;
  backLabel: string;
  /** Review's One card / Whole season switch. */
  view?: ReactNode;
  /** What the other servers show, as "Tofa · artist's card". */
  others: { id: number; name: string; text: string }[];
  /** The other cards, under everything. */
  strip: ReactNode;
};

/** A card in Review while the server shows an artist's card: what's there now, large, and FrameTxt's beside it, with the
 *  two choices in place of Approve and Send. FrameTxt's card is only edited after asking for it. */
export function PickCard({ detail, busy, picking, error, onKeep, onUse, onEdit, onPrev, onNext, backHref, backLabel, view, others, strip }: Props) {
  const { card, episode: ep, artist } = detail;
  const label = server().label;
  const theirs = plexImage(ep.thumb, 1280, 720);
  const ours = card.current_version_id;
  const keep = (className: string) => (
    <Button onClick={onKeep} busy={picking === "artist"} disabled={busy} className={className}>
      Keep the artist's card
    </Button>
  );
  const use = (className: string) => (
    <Button onClick={onUse} busy={picking === "frametxt"} disabled={busy || !ours} className={className}>
      Use FrameTxt's card
    </Button>
  );
  return (
    <div className="flex flex-col gap-5 px-4 py-5 md:px-8 md:py-8 xl:px-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Link href={backHref} className="text-xs text-muted hover:text-text">
            ← {backLabel}
          </Link>
          <span className="font-mono text-xs text-muted">
            {ep.show_title} · {epLabel(ep.season, ep.number)}
          </span>
          <h1 className="font-display truncate text-[32px] leading-9 font-extrabold tracking-[-0.03em]">{ep.title}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {view}
          <span className="rounded-full border border-line px-3 py-1 text-xs">Pick a card</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-surface px-4 py-3">
        <span className="h-2 w-2 shrink-0 rounded-full bg-artist" />
        <div className="flex min-w-[220px] flex-1 flex-col gap-0.5">
          <span className="text-[15px] font-bold">{artistName(artist?.creator, true)} made a card for this episode</span>
          <span className="text-[13px] text-muted">It's on {label} now. Which one do you want there?</span>
        </div>
        <div className="hidden flex-wrap gap-2 md:flex">
          {keep("")}
          {use("")}
        </div>
      </div>
      {error && <Banner tone="error" title={error} />}
      {!error && detail.last_error && (
        <Banner tone="error" title="The last try didn't work">
          {detail.last_error}
        </Banner>
      )}

      {others.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
          <span>Also on</span>
          {others.map((o) => (
            <span key={o.id}>
              <b className="font-semibold text-text">{o.name}</b> · {o.text}
            </span>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-3">
          {theirs ? (
            <img src={theirs} alt={artistCard(artist?.creator)} className="aspect-video w-full rounded-xl bg-raised object-cover" />
          ) : (
            <div className="aspect-video w-full rounded-xl bg-raised" />
          )}
          <div className="flex flex-col gap-0.5">
            <span className="text-[15px] font-bold">{artistCard(artist?.creator)}</span>
            <span className="text-[13px] font-semibold text-artist">On {label} now</span>
          </div>
        </div>
        <div className="flex min-w-0 flex-col items-start gap-3">
          {ours && <img src={cardImage(card.id, ours, 640)} alt="FrameTxt's card" className="aspect-video w-full rounded-xl bg-raised object-cover" />}
          <div className="flex flex-col gap-0.5">
            <span className="text-[15px] font-bold">FrameTxt's card</span>
            <span className="text-[13px] text-muted">Not on {label} now. Using it sends it right away.</span>
          </div>
          <Button variant="ghost" onClick={onEdit} disabled={busy} className="border border-line">
            Edit FrameTxt's card
          </Button>
        </div>
      </div>

      {/* Phone: the choice in reach of a thumb, where Approve is on other cards */}
      <div className="sticky bottom-[calc(var(--tabbar,60px)+env(safe-area-inset-bottom)+10px)] z-30 order-last flex items-stretch gap-2 md:hidden">
        <Button onClick={onPrev} disabled={!onPrev} aria-label="Previous episode" className="h-12 w-10 shrink-0 px-0 text-lg shadow-lg">
          ‹
        </Button>
        {keep("h-12 min-w-0 flex-1 px-2! text-[13px] leading-4 whitespace-normal! shadow-lg")}
        {use("h-12 min-w-0 flex-1 px-2! text-[13px] leading-4 whitespace-normal! shadow-lg")}
        <Button onClick={onNext} disabled={!onNext} aria-label="Next episode" className="h-12 w-10 shrink-0 px-0 text-lg shadow-lg">
          ›
        </Button>
      </div>

      <div className="flex flex-col gap-2.5">
        <span className="hidden items-center gap-2 self-end text-[11px] text-muted lg:flex">
          <Key>←</Key>
          <Key>→</Key> back / skip{view && <> <Key>G</Key> whole season</>}
        </span>
        {strip}
      </div>
    </div>
  );
}
