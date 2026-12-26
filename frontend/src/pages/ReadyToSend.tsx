// Approved cards that haven't gone to Plex yet, show by show, with Send buttons.
// Shown on the Review page once nothing is left to review.

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, cardImage, epLabel, fmt, type ReadyResponse, type ReadyShow } from "../api";
import { Link } from "../router";
import { Banner, Button, Spinner } from "../ui";
import { Poster } from "./Library";
import { server, sendNote } from "../server";

function confirmText(count: number, kometa: number, where: string) {
  const warn = kometa
    ? `\n\n${kometa} of them ${kometa === 1 ? "carries" : "carry"} Kometa's "Overlay" label. Kometa may replace ${kometa === 1 ? "it" : "them"} on its next run. Settings → Media servers → Kometa and labels takes the label off when a card is sent.`
    : "";
  return `Send ${count} approved ${count === 1 ? "card" : "cards"} ${where} to ${server().label}?${sendNote(true)}${warn}`;
}

export function seasonsText(seasons: number[]) {
  const named = seasons.map((s) => (s === 0 ? "Specials" : String(s)));
  const regular = seasons.filter((s) => s > 0);
  if (!regular.length) return "Specials";
  const prefix = regular.length === 1 ? "Season" : "Seasons";
  return `${prefix} ${named.filter((n) => n !== "Specials").join(", ")}${seasons.includes(0) ? " and specials" : ""}`;
}

export function ReadyToSend({ onChanged }: { onChanged?: () => void }) {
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

  const send = async (key: string, url: string, text: string) => {
    if (!window.confirm(text)) return;
    setBusy(key);
    try {
      const r = await api.post<{ queued: number }>(url, {});
      setMessage({ tone: "info", text: `${r.queued} ${r.queued === 1 ? "card is" : "cards are"} being sent to ${server().label}. Follow them in the Queue.` });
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
  return (
    <div className="flex flex-col gap-4">
      {message && <Banner tone={message.tone} title={message.text} />}
      {data.count > 0 && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-col gap-0.5">
              <span className="label-caps">Approved, not on {server().label} yet</span>
              <span className="text-sm text-muted">
                {fmt(data.count)} {data.count === 1 ? "card" : "cards"} in {data.shows.length} {data.shows.length === 1 ? "show" : "shows"}.
                Nothing goes to {server().label} until you send it.
              </span>
            </div>
            {data.shows.length > 1 && (
              <Button variant="primary" busy={busy === "all"} disabled={!!busy} onClick={() => send("all", "/api/ready/send", confirmText(data.count, kometa, "in every show"))}>
                Send all {fmt(data.count)} to {server().label}
              </Button>
            )}
          </div>
          <div className="flex flex-col rounded-2xl bg-surface">
            {data.shows.map((row) => (
              <ShowRow key={row.show.id} row={row} busy={busy} onSend={() => send(`s${row.show.id}`, `/api/shows/${row.show.id}/apply`, confirmText(row.count, row.kometa, `in ${row.show.title}`))} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function ShowRow({ row, busy, onSend }: { row: ReadyShow; busy: string | null; onSend: () => void }) {
  const more = row.count - row.cards.length;
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-line px-4 py-4 first:border-t-0 md:flex-nowrap md:px-5">
      <Poster path={row.show.poster} title={row.show.title} />
      <div className="flex min-w-0 flex-1 flex-col gap-1 md:w-[220px] md:flex-none md:shrink-0">
        <Link href={`/shows/${row.show.id}`} className="truncate text-[15px] font-semibold hover:text-accent">
          {row.show.title} {row.show.year && <span className="font-normal text-muted">({row.show.year})</span>}
        </Link>
        <span className="font-mono text-[11px] text-muted">
          {fmt(row.count)} {row.count === 1 ? "card" : "cards"} · {seasonsText(row.seasons)}
        </span>
        <Link href={`/shows/${row.show.id}/series`} className="text-xs text-muted underline-offset-4 hover:text-text hover:underline">
          Look them over in Series review
        </Link>
      </div>
      <div className="hidden min-w-0 flex-1 items-center gap-1.5 overflow-hidden md:flex">
        {row.cards.map((c) => (
          <Link key={c.card_id} href={`/cards/${c.card_id}`} className="shrink-0">
            <img
              src={cardImage(c.card_id, c.version_id, 112)}
              title={`${epLabel(c.season, c.number)} · ${c.title}`}
              alt=""
              loading="lazy"
              className="h-[63px] w-[112px] rounded bg-raised object-cover hover:outline-2 hover:outline-accent"
            />
          </Link>
        ))}
        {more > 0 && <span className="pl-2 font-mono text-[11px] whitespace-nowrap text-muted">+{fmt(more)}</span>}
      </div>
      <Button variant="primary" busy={busy === `s${row.show.id}`} disabled={!!busy} onClick={onSend} className="w-full shrink-0 md:w-auto">
        Send {fmt(row.count)} to {server().label}
      </Button>
    </div>
  );
}

/** "Send all N to Plex" on its own, for the Library's Ready to send filter. */
export function SendAllButton({ count, onSent }: { count: number; onSent: (text: string) => void }) {
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true);
    try {
      const ready = await api.get<ReadyResponse>("/api/ready");
      const kometa = ready.shows.reduce((n, s) => n + s.kometa, 0);
      if (!window.confirm(confirmText(ready.count || count, kometa, "in every show"))) {
        setBusy(false);
        return;
      }
      const r = await api.post<{ queued: number }>("/api/ready/send", {});
      onSent(`${r.queued} ${r.queued === 1 ? "card is" : "cards are"} being sent to ${server().label}. Follow them in the Queue.`);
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
