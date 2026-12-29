import { useState } from "react";
import { api, ApiError, cardImage, plexImage, type CardDetail } from "../api";
import { confirm } from "../confirm";
import { artistCard, artistName, daysText, whenText } from "../artist";
import { Link } from "../router";
import { server, sendNote } from "../server";
import { formatDate, formatWhen } from "../time";
import { Banner, Button, cx } from "../ui";

/** /cards/:id when an artist's card from AURA is on the server: theirs, FrameTxt's kept beside it, and what happened.
 *  Designs: Paper, "25 AURA artist cards", D. */
export function ArtistCardPage({ detail, onPicked }: { detail: CardDetail; onPicked: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { card, episode: ep, artist } = detail;
  const name = artist?.creator;
  const label = server().label;
  const took = artist?.history.find((h) => h.action === "artist_took_over");
  const at = took?.at ?? artist?.at;
  const filled = took?.filled_days;
  const theirs = plexImage(ep.thumb, 960, 540);

  const useOurs = async () => {
    if (!(await confirm({
      title: `Use FrameTxt's card on ${label}?`,
      text: `It's sent in place of the artist's.${sendNote(false)}`,
      action: "Send FrameTxt's card",
    }))) return;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/api/cards/${card.id}/pick`, { use: "frametxt" });
      onPicked();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't send FrameTxt's card.");
    }
    setBusy(false);
  };

  return (
    <div className="flex flex-col gap-6 px-4 py-5 md:px-8 md:py-8 xl:px-11">
      <div className="flex min-w-0 flex-col gap-1">
        <Link href={`/shows/${ep.show_id}?season=${ep.season}`} className="self-start text-sm font-medium text-muted hover:text-text">
          {ep.show_title} · {ep.season === 0 ? "Specials" : `Season ${ep.season}`}
          {ep.number != null && ` · Episode ${ep.number}`}
        </Link>
        <h1 className="font-display text-[34px] leading-[38px] font-extrabold tracking-[-0.04em] md:text-[44px] md:leading-[48px]">{ep.title}</h1>
      </div>

      <div className="flex items-center gap-3.5 rounded-xl bg-surface px-4 py-3">
        <span className="h-2 w-2 shrink-0 rounded-full bg-artist" />
        <div className="flex flex-col gap-0.5">
          <span className="text-[15px] font-bold">{artistName(name, true)} made a card for this episode</span>
          <span className="text-[13px] text-muted">
            {at ? `AURA put it on ${label} ${whenText(at)}.` : `It's on ${label} now.`} There's nothing to review.
          </span>
        </div>
      </div>
      {error && <Banner tone="error" title={error} />}

      <div className="flex flex-col gap-6 md:flex-row md:gap-8">
        <div className="flex min-w-0 flex-col gap-3.5 md:flex-[3]">
          {theirs ? (
            <img src={theirs} alt={artistCard(name)} className="aspect-video w-full rounded-xl bg-raised object-cover" />
          ) : (
            <div className="aspect-video w-full rounded-xl bg-raised" />
          )}
          <div className="flex flex-col gap-0.5">
            <span className="text-[15px] font-bold">{artistCard(name)}</span>
            <span className="text-[13px] font-semibold text-artist">On {label} now</span>
          </div>
        </div>
        <div className="flex min-w-0 flex-col items-start gap-3.5 md:flex-[2]">
          {card.current_version_id && (
            <img src={cardImage(card.id, card.current_version_id, 640)} alt="FrameTxt's card" className="aspect-video w-full rounded-xl bg-raised object-cover opacity-[0.72]" />
          )}
          <div className="flex flex-col gap-0.5">
            <span className="text-[15px] font-bold">FrameTxt's card</span>
            <span className="text-[13px] text-muted">
              {filled ? `Filled the gap for ${daysText(filled)}. ` : ""}Kept in case you want it back.
            </span>
          </div>
          <Button onClick={useOurs} busy={busy} disabled={!card.current_version_id} className="border border-edge-strong bg-transparent font-bold hover:bg-raised">
            Use FrameTxt's card instead
          </Button>
          <span className="text-xs text-muted">AURA can put the artist's card back later, such as when the set is updated.</span>
        </div>
      </div>

      {!!artist?.history.length && (
        <section className="flex flex-col">
          <h2 className="label-caps pb-2">History</h2>
          {artist.history.map((h) => {
            const row = historyRow(h, label);
            return (
              <div key={h.id} className="flex items-center gap-3 border-t border-line py-3">
                <span className={cx("h-[7px] w-[7px] shrink-0 rounded-full", row.dot)} />
                <span className="flex-1 text-sm font-semibold">{row.text}</span>
                <span className="shrink-0 text-[13px] text-muted">{row.when}</span>
              </div>
            );
          })}
        </section>
      )}
    </div>
  );
}

type Row = NonNullable<CardDetail["artist"]>["history"][number];

/** Today and yesterday with the time, older ones by the day. */
function shortWhen(at: string): string {
  const w = formatWhen(at);
  return /^(Today|Yesterday)/.test(w) ? w : formatDate(at, true);
}

function historyRow(h: Row, label: string): { text: string; dot: string; when: string } {
  const when = shortWhen(h.at ?? h.ts);
  switch (h.action) {
    case "artist_took_over":
      return { text: `${artistCard(h.creator)} took over`, dot: "bg-artist", when };
    case "artist_kept":
      return { text: "You kept the artist's card", dot: "bg-artist", when };
    case "artist_ask":
      return { text: `${artistCard(h.creator)} arrived`, dot: "bg-artist", when };
    case "artist_gone":
      return { text: "The artist's card was taken away", dot: "bg-queued", when };
    case "own_card_picked":
      return { text: "You picked FrameTxt's card", dot: "bg-approved", when };
    case "card_applied":
      return { text: `FrameTxt's card sent to ${label}`, dot: "bg-approved", when };
    case "card_restored":
      return { text: "The picture from before was put back", dot: "bg-queued", when };
    default: {
      const from = h.since ? formatDate(h.since, true) : "";
      const to = formatDate(h.ts, true);
      const sameMonth = /^[A-Z][a-z]{2} \d+$/.test(from) && from.slice(0, 4) === to.slice(0, 4) && !to.includes(",");
      return {
        text: `Waited ${h.days ? `${daysText(h.days)} ` : ""}for an artist card`,
        dot: "bg-queued",
        when: from && from !== to ? `${from} to ${sameMonth ? to.slice(4) : to}` : to,
      };
    }
  }
}
