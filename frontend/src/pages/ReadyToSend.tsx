// Approved cards that haven't gone to Plex yet, show by show, with Send buttons.
// Shown on the Review page, under what still waits for review.

import { Send } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, cardImage, epLabel, fmt, kometaText, type ReadyResponse, type ReadyShow } from "../api";
import { confirm, type Question } from "../confirm";
import { Link } from "../router";
import { Banner, Button, Spinner } from "../ui";
import { Poster } from "./Library";
import { server, sendNote } from "../server";

function sendQuestion(count: number, kometa: number, where: string): Question {
  const cards = `${fmt(count)} approved ${count === 1 ? "card" : "cards"}`;
  const warning = kometa
    ? `${kometaText(kometa)} Settings → Media servers → Kometa and labels takes the label off when a card is sent.`
    : null;
  return { title: `Send ${cards} to ${server().label}?`, text: `Every approved card ${where}.${sendNote(true)}`, warning, action: `Send ${fmt(count)} ${count === 1 ? "card" : "cards"}` };
}

const sentText = (n: number) => `${fmt(n)} ${n === 1 ? "card is" : "cards are"} being sent to ${server().label}. Follow them in Activity.`;

export function seasonsText(seasons: number[]) {
  const named = seasons.map((s) => (s === 0 ? "Specials" : String(s)));
  const regular = seasons.filter((s) => s > 0);
  if (!regular.length) return "Specials";
  const prefix = regular.length === 1 ? "Season" : "Seasons";
  return `${prefix} ${named.filter((n) => n !== "Specials").join(", ")}${seasons.includes(0) ? " and specials" : ""}`;
}

/** `main`: sending is the page's next step, so its button is the white one. */
export function ReadyToSend({ onChanged, main }: { onChanged?: () => void; main: boolean }) {
  const [data, setData] = useState<ReadyResponse | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  const load = useCallback(
    () =>
      api
        .get<ReadyResponse>("/api/ready")
        .then(setData)
        .catch((e) => setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't load the cards waiting to be sent." })),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);

  const send = async (key: string, url: string, question: Question) => {
    if (!(await confirm(question))) return;
    setBusy(key);
    try {
      const r = await api.post<{ queued: number }>(url, {});
      setMessage({ tone: "info", text: sentText(r.queued) });
      await load();
      onChanged?.();
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't send the cards." });
    }
    setBusy(null);
  };

  if (!data)
    return message ? (
      <Banner tone="error" title={message.text} />
    ) : (
      <span className="flex items-center gap-3 text-sm text-muted">
        <Spinner /> Loading…
      </span>
    );

  const kometa = data.shows.reduce((n, s) => n + s.kometa, 0);
  const one = data.shows.length === 1;
  return (
    <div className="flex flex-col gap-4">
      {message && <Banner tone={message.tone} title={message.text} />}
      {data.count > 0 && (
        <section className="flex flex-col" aria-label="Ready to send">
          <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b border-line pb-3">
            <h2 className="flex flex-wrap items-baseline gap-x-2.5 text-base leading-6 font-semibold">
              Ready to send
              <span className="font-mono text-[13px] font-normal text-muted">{fmt(data.count)}</span>
              <span className="text-[13px] font-normal text-muted">Nothing goes to {server().label} until you send it</span>
            </h2>
            {!one && (
              <Button variant={main ? "primary" : "secondary"} busy={busy === "all"} disabled={!!busy} onClick={() => send("all", "/api/ready/send", sendQuestion(data.count, kometa, "in every show"))}>
                {busy !== "all" && <Send className="size-4" aria-hidden />} Send all {fmt(data.count)}
              </Button>
            )}
          </div>
          {data.shows.map((row) => (
            <ShowRow
              key={row.show.id}
              row={row}
              main={main && one}
              busy={busy}
              onSend={() => send(`s${row.show.id}`, `/api/shows/${row.show.id}/apply`, sendQuestion(row.count, row.kometa, `in ${row.show.title}`))}
            />
          ))}
        </section>
      )}
    </div>
  );
}

function ShowRow({ row, main, busy, onSend }: { row: ReadyShow; main: boolean; busy: string | null; onSend: () => void }) {
  return (
    <ReviewRow
      show={row.show}
      season={row.seasons[0]}
      about={<span>{seasonsText(row.seasons)}</span>}
      cards={row.cards.map((c) => ({ id: c.card_id, href: `/cards/${c.card_id}`, src: cardImage(c.card_id, c.version_id, 128), title: `${epLabel(c.season, c.number)} · ${c.title}` }))}
      more={row.count - row.cards.length}
    >
      <Button variant={main ? "primary" : "secondary"} busy={busy === `s${row.show.id}`} disabled={!!busy} onClick={onSend} className="w-full shrink-0 md:w-auto">
        Send {fmt(row.count)}
      </Button>
    </ReviewRow>
  );
}

/** One show on the Review page: its poster and name, some of its cards, and the button (`children`). */
export function ReviewRow({
  show,
  season,
  about,
  cards,
  more,
  children,
}: {
  show: { id: number; title: string; poster?: string | null };
  /** The season its page opens at. */
  season: number;
  about: ReactNode;
  cards: { id: number; href: string; src: string; title: string }[];
  more: number;
  children: ReactNode;
}) {
  const href = `/shows/${show.id}?season=${season}`;
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-3 border-b border-line py-4 md:flex-nowrap">
      <Link href={href} aria-hidden tabIndex={-1}>
        <Poster path={show.poster ?? null} title={show.title} w={52} h={78} className="rounded-md" />
      </Link>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 text-[13px] leading-5 text-muted md:w-[210px] md:flex-none md:shrink-0">
        <Link href={href} className="truncate text-[15px] font-semibold text-text hover:underline">
          {show.title}
        </Link>
        {about}
      </div>
      <div className="hidden min-w-0 flex-1 items-center gap-2.5 overflow-hidden md:flex">
        {cards.map((c) => (
          <Link key={c.id} href={c.href} title={c.title} className="shrink-0 rounded-md outline-offset-0 hover:brightness-110">
            <img src={c.src} alt={c.title} loading="lazy" className="h-[72px] w-[128px] rounded-md bg-raised object-cover" />
          </Link>
        ))}
      </div>
      {more > 0 && <span className="hidden font-mono text-xs whitespace-nowrap text-muted md:inline">+{fmt(more)}</span>}
      {children}
    </div>
  );
}

/** Sends every approved card, asking first; what happened, or null when the answer was no. */
export async function sendAllReady(): Promise<string | null> {
  const ready = await api.get<ReadyResponse>("/api/ready");
  if (!ready.count) return "Nothing is waiting to be sent.";
  if (!(await confirm(sendQuestion(ready.count, ready.shows.reduce((n, s) => n + s.kometa, 0), "in every show")))) return null;
  const r = await api.post<{ queued: number }>("/api/ready/send", {});
  return sentText(r.queued);
}

/** "Send all N to Plex" on its own, for the Library's Ready to send filter. */
export function SendAllButton({ count, onSent }: { count: number; onSent: (text: string) => void }) {
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true);
    try {
      const done = await sendAllReady();
      if (done) onSent(done);
    } catch (e) {
      onSent(e instanceof ApiError ? e.message : "Couldn't send the cards.");
    }
    setBusy(false);
  };
  return (
    <Button variant="primary" busy={busy} onClick={send}>
      Send all {fmt(count)} to {server().label}
    </Button>
  );
}
