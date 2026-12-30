// Activity → History: everything FrameTxt has done, newest first.
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";
import { api, ApiError, epLabel, fmt, freshStillsText, REPLACED_BY, type EventRow, type FreshStills, type ShowRow } from "../api";
import { artistCard, artistName } from "../artist";
import { buttonVariants } from "../components/ui/button";
import { Select } from "../components/ui/select";
import { Link } from "../router";
import { server } from "../server";
import { formatDateTime, formatDay, formatTime } from "../time";
import { Banner, Button, Spinner } from "../ui";
import { RowPicture } from "./RowPicture";

const DOT: Record<string, string> = {
  sync_finished: "var(--color-approved)",
  sync_failed: "var(--color-failed)",
  sync_started: "var(--color-accent)",
  card_applied: "var(--color-approved)",
  card_restored: "var(--color-review)",
  kometa_redrawn: "var(--color-approved)",
  labels_failed: "var(--color-stale)",
  plex_changed: "var(--color-stale)",
  plex_taken_over: "var(--color-stale)",
  card_apply_failed: "var(--color-failed)",
  card_restore_failed: "var(--color-failed)",
  card_failed: "var(--color-failed)",
  artist_took_over: "var(--color-artist)",
  artist_on_server: "var(--color-artist)",
  artist_kept: "var(--color-artist)",
  artist_ask: "var(--color-artist)",
  own_card_picked: "var(--color-approved)",
  card_approved: "var(--color-approved)",
  show_approved: "var(--color-approved)",
};

const KINDS = [
  { value: "all", label: "Everything" },
  { value: "plex", label: "Sent and restored" },
  { value: "review", label: "Layouts, edits and approvals" },
  { value: "sync", label: "Syncs" },
];

/** "Overlay off, FrameTxt on": the labels a send or restore changed (Settings → Media servers → Kometa and labels). */
function labelsNote(d: Record<string, any>): string | null {
  const off = (d.labels_removed as string[] | undefined) ?? [];
  const on = (d.labels_added as string[] | undefined) ?? [];
  const parts = [off.length ? `${off.join(", ")} off` : null, on.length ? `${on.join(", ")} on` : null].filter(Boolean);
  return parts.length ? `labels: ${parts.join(", ")}` : null;
}

function describe(e: EventRow): { title: string; note?: string } {
  const d = e.details as Record<string, any>;
  switch (e.action) {
    case "sync_started":
      return { title: "Sync started", note: (d.libraries as string[] | undefined)?.join(", ") };
    case "sync_finished":
      return {
        title: `Synced ${fmt(d.shows ?? 0)} shows and ${fmt(d.episodes ?? 0)} episodes`,
        note: [
          d.new_episodes ? `${fmt(d.new_episodes)} new episodes` : null,
          d.waiting_titles ? `${fmt(d.waiting_titles)} waiting for a title` : null,
          d.removed_episodes ? `${fmt(d.removed_episodes)} removed from ${server().label}` : null,
          d.seconds != null ? `${d.seconds} s` : null,
        ]
          .filter(Boolean)
          .join(" · "),
      };
    case "sync_failed":
      return { title: "Sync failed", note: d.error };
    case "server_connected":
      return { title: `Connected to ${d.name}`, note: d.url };
    case "server_updated":
      return { title: `Updated connection to ${d.name}`, note: d.url };
    case "server_replaced":
      return { title: `Switched server from ${d.old} to ${d.new}` };
    case "main_server_changed":
      return {
        title: `Made ${d.new} the main server instead of ${d.old}`,
        note: [`${fmt(d.kept_cards)} ${d.kept_cards === 1 ? "card" : "cards"} kept`, d.to_send ? `${d.to_send} to send` : null, d.lost_cards ? `${d.lost_cards} deleted${d.lost_shows?.length ? ` (${d.lost_shows.join(", ")})` : ""}` : null]
          .filter(Boolean)
          .join(" · "),
      };
    case "signed_in":
      if (e.entity_type === "plex_account") return { title: "Signed in with Plex" };
      return { title: d.new ? "Signed in from a new browser" : "Signed in", note: [d.browser, d.ip].filter(Boolean).join(" · ") || undefined };
    case "sign_in_failed":
      return { title: "Wrong password", note: [d.browser, d.ip].filter(Boolean).join(" · ") || undefined };
    case "sign_in_refused":
      return { title: `Refused ${d.username || "an account"} from ${d.provider || "your sign-in provider"}`, note: [d.browser, d.ip].filter(Boolean).join(" · ") || undefined };
    case "sign_in_blocked":
      return { title: "Made to wait after too many wrong tries", note: [d.browser, d.ip].filter(Boolean).join(" · ") || undefined };
    case "confirmed_browser":
      return { title: "Said a new browser was you", note: [d.browser, d.ip].filter(Boolean).join(" · ") || undefined };
    case "signed_out_browser":
      return { title: "Signed a browser out", note: [d.browser, d.ip].filter(Boolean).join(" · ") || undefined };
    case "single_sign_on_saved":
      return { title: `Saved ${d.name} as your sign-in provider`, note: d.issuer };
    case "password_reset":
      return { title: "Password reset from the command line", note: d.unlinked ? "Every browser was signed out, and the link with your sign-in provider ended" : "Every browser was signed out" };
    case "single_sign_on_unlinked":
      return {
        title: `Ended the link with your account at ${d.name}`,
        note: d.signed_out ? `${d.signed_out} ${d.signed_out === 1 ? "browser" : "browsers"} signed out` : undefined,
      };
    case "single_sign_on_disconnected":
      return { title: `Disconnected ${d.name}`, note: d.issuer };
    case "single_sign_on_linked":
      return { title: `Linked your account at ${d.name}`, note: d.issuer };
    case "library_settings_changed":
      return {
        title: `Changed ${d.title}`,
        note: d.enabled === true ? "Switched on" : d.enabled === false ? "Switched off" : undefined,
      };
    case "library_mapping_changed":
      return {
        title: `Changed ${d.title} on ${d.server}`,
        note: d.enabled === false ? "Gets no cards" : `Gets cards from ${d.source ?? "any library"}`,
      };
    case "server_mapping_needs_check":
      return { title: `Check ${d.name}'s library mapping`, note: "Nothing is sent there until you do." };
    case "server_mapping_checked":
      return { title: `Checked ${d.name}'s library mapping` };
    case "library_removed_in_plex":
      return { title: `${d.title} no longer exists in ${server().label}` };
    case "card_laid_out":
      return { title: "Card laid out", note: d.source === "vision_model" ? "by your AI model" : "by the built-in rules" };
    case "card_edited":
      return { title: `Edited by hand (version ${d.version})` };
    case "card_version_restored":
      return { title: `Went back to version ${d.version}` };
    case "card_approved":
      return { title: d.bulk ? "Approved (several at once)" : "Approved" };
    case "card_unapproved":
      return { title: "Approval taken back" };
    case "style_defaults_saved":
    case "style_defaults_reset":
      return {
        title: e.action === "style_defaults_saved" ? "Changed the default title style" : "Default title style back to the built-in one",
        note: Number(d.cards) > 0 ? `${Number(d.cards).toLocaleString()} ${d.cards === 1 ? "card" : "cards"} laid out again` : undefined,
      };
    case "card_auto_approved":
      return { title: "Approved automatically", note: d.again ? "sent before, redone for the new default title style" : `auto-apply is on for ${d.library}` };
    case "show_approved":
      return { title: `Approved ${d.cards} cards`, note: d.ticked ? "ticked ones" : d.season != null ? `season ${d.season}` : "whole show" };
    case "show_skipped":
      return { title: d.season != null ? `${d.season === 0 ? "Specials" : `Season ${d.season}`} skipped` : "Show skipped", note: d.cancelled ? `left out of layouts · ${d.cancelled} waiting cancelled` : "left out of layouts" };
    case "show_unskipped":
      return { title: d.season != null ? `${d.season === 0 ? "Specials" : `Season ${d.season}`} not skipped any more` : "Show not skipped any more" };
    case "original_backed_up":
      return { title: "Original thumbnail backed up" };
    case "card_applied":
      return {
        title: `Sent to ${server().label} (version ${d.version})`,
        note: [server().canLock ? "thumbnail locked" : null, labelsNote(d)].filter(Boolean).join(" · ") || undefined,
      };
    case "card_restored":
      return {
        title: `Original put back in ${server().label}`,
        note: [d.had_backup ? "thumbnail unlocked" : "no original to put back; thumbnail unlocked", labelsNote(d)].filter(Boolean).join(" · "),
      };
    case "kometa_redrawn":
      return { title: `Kometa added its overlays${d.server ? ` on ${d.server}` : ""}`, note: "on top of the card, so it still counts as sent" };
    case "labels_failed":
      return {
        title: `Labels not changed${d.server ? ` on ${d.server}` : ""}`,
        note: [d.when === "restore" ? "the original was put back" : "the card was sent", d.error].filter(Boolean).join(" · "),
      };
    case "kometa_saved":
      return { title: "Changed Kometa and labels", note: d.on ? "on" : "off" };
    case "plex_changed":
      return { title: `Changed in ${server().label} by something else`, note: [d.source ? REPLACED_BY[d.source] : null, "back in review"].filter(Boolean).join(" · ") };
    case "plex_taken_over":
      return {
        title: `Replaced on ${server().label} again (${d.times} times)`,
        note: [d.source ? REPLACED_BY[d.source] : null, "no longer sent back to review"].filter(Boolean).join(" · "),
      };
    case "server_kept_theirs":
      return { title: `Kept the picture ${d.server} shows`, note: "this card isn't sent there any more" };
    case "server_keep_undone":
      return { title: `Stopped keeping ${d.server}'s picture`, note: "this card goes there again" };
    case "card_apply_failed":
      return { title: `Couldn't send to ${server().label}`, note: d.error };
    case "card_restore_failed":
      return { title: "Couldn't put the original back", note: d.error };
    case "card_failed":
      return { title: "Layout failed", note: d.error };
    case "fresh_stills":
      return { title: "Fresh TMDB stills", note: d.left ? `${d.left} to go` : freshStillsText(d as FreshStills) };
    case "stills_fetched":
      return { title: `Fresh TMDB stills: ${d.added} new` };
    case "still_deleted":
      return { title: "Still deleted" };
    case "plex_check":
      return { title: `Checked the cards on ${server().label}: ${d.changed} changed` };
    case "artist_took_over":
      return { title: `${artistCard(d.creator)} took over`, note: "FrameTxt's card is kept in case you want it back" };
    case "artist_on_server":
      return { title: `${artistCard(d.creator)} is on ${d.server}`, note: "FrameTxt leaves it alone" };
    case "artist_kept":
      return { title: "Kept the artist's card", note: d.creator ? `by ${d.creator}` : undefined };
    case "artist_ask":
      return { title: `${artistCard(d.creator)} arrived`, note: "waiting in review for you to pick one" };
    case "artist_gone":
      return { title: `The artist's card isn't on ${server().label} any more`, note: "FrameTxt's card is back in review" };
    case "artist_waited":
      return { title: `Waited ${d.days} days for an artist card`, note: "FrameTxt fills it in" };
    case "own_card_picked":
      return { title: "Picked FrameTxt's card over the artist's" };
    case "aura_saved":
      return { title: "Changed AURA settings", note: d.on ? "on" : "off" };
    case "aura_show_off":
      return { title: "Ignoring AURA for this show" };
    case "aura_show_on":
      return { title: "Using AURA for this show again" };
    case "style_matched":
      return { title: `Matched the title style to ${artistName(d.creator)}'s cards`, note: d.font };
    case "card_send_failed":
      return { title: `Couldn't send to ${d.server}`, note: d.error };
    case "server_sync_failed":
      return { title: `Couldn't read ${d.name}`, note: d.error };
    case "queue_paused":
      return { title: "Paused", note: "nothing new starts until it's resumed" };
    case "queue_resumed":
      return { title: "Resumed" };
    case "queue_cleared":
      return { title: `Cleared ${fmt(d.cleared)} failed ${d.cleared === 1 ? "job" : "jobs"}` };
    default: {
      const words = e.action.replace(/_/g, " ");
      return { title: words[0].toUpperCase() + words.slice(1), note: typeof d.error === "string" ? d.error : undefined };
    }
  }
}

/** Rows under the day they happened on, in the time zone picked in Settings. */
function byDay(events: EventRow[]): { day: string; events: EventRow[] }[] {
  const days: { day: string; events: EventRow[] }[] = [];
  for (const e of events) {
    const day = formatDay(e.ts);
    if (days.at(-1)?.day === day) days.at(-1)!.events.push(e);
    else days.push({ day, events: [e] });
  }
  return days;
}

function EventLine({ e }: { e: EventRow }) {
  const { title, note } = describe(e);
  const version = (e.details as Record<string, unknown>)?.version;
  const time = formatTime(e.ts);
  return (
    <li className="flex gap-3 border-t border-line py-3 md:min-h-[70px] md:items-center md:gap-4">
      <time dateTime={e.ts} title={formatDateTime(e.ts, { full: true })} className="w-16 shrink-0 font-mono text-xs text-muted max-md:hidden">
        {time}
      </time>
      <span className="size-[7px] shrink-0 rounded-full max-md:mt-[7px]" style={{ background: DOT[e.action] ?? (e.action.endsWith("_failed") ? "var(--color-failed)" : "var(--color-queued)") }} />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 [overflow-wrap:anywhere] md:gap-px">
        <div className="flex flex-col gap-0.5 text-sm leading-5 md:block">
          <span className="font-semibold">{title}</span>
          {note && <span className="text-muted max-md:text-[13px] max-md:leading-[18px] md:ml-2">{note}</span>}
        </div>
        <span className="font-mono text-xs leading-[17px] text-muted empty:hidden">
          <span className="md:hidden">
            {time}
            {e.show && " · "}
          </span>
          {e.show && (
            <Link href={`/shows/${e.show.id}${e.episode ? `?season=${e.episode.season}` : ""}`} className="hover:text-text hover:underline">
              {e.show.title}
            </Link>
          )}
          {e.episode && ` · ${epLabel(e.episode.season, e.episode.number)} ${e.episode.title}`}
          {typeof version === "number" && !title.includes("version") && ` · version ${version}`}
        </span>
      </div>
      {e.card_id && <RowPicture card={e.card_id} name={e.show && e.episode ? `${e.show.title} ${epLabel(e.episode.season, e.episode.number)}` : "this"} />}
    </li>
  );
}

export function History({ corner }: { corner: HTMLElement | null }) {
  const [events, setEvents] = useState<EventRow[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [older, setOlder] = useState(false);
  const [shows, setShows] = useState<ShowRow[]>([]);
  const [show, setShow] = useState("all");
  const [kind, setKind] = useState("all");
  const newest = useRef(0);

  const filters = { ...(show !== "all" ? { show_id: show } : {}), ...(kind !== "all" ? { kind } : {}) };
  const query = new URLSearchParams(filters).toString();

  const load = useCallback(
    async (before?: number) => {
      const mine = ++newest.current; // a filter picked meanwhile asks again: this answer is for the old one
      setOlder(!!before);
      setError(null);
      try {
        const r = await api.get<{ events: EventRow[]; next_before_id: number | null }>(`/api/events?${[query, "limit=100", before ? `before_id=${before}` : ""].filter(Boolean).join("&")}`);
        if (mine !== newest.current) return;
        setEvents((prev) => (before && prev ? [...prev, ...r.events] : r.events));
        setNext(r.next_before_id);
      } catch (e) {
        if (mine !== newest.current) return;
        setError(e instanceof ApiError ? e.message : "Couldn't load history.");
      }
      setOlder(false);
    },
    [query],
  );

  useEffect(() => {
    setEvents(null);
    void load();
    return () => {
      newest.current++;
    };
  }, [load]);

  useEffect(() => {
    api
      .get<{ shows: ShowRow[] }>("/api/shows?strip=0")
      .then((r) => setShows(r.shows))
      .catch(() => undefined);
  }, []);

  const filtered = !!query;
  return (
    <>
      {corner &&
        createPortal(
          <a href={`/api/events.csv?${query}`} className={cn(buttonVariants(), "h-9")}>
            Export CSV
          </a>,
          corner,
        )}
      <div className="flex gap-2">
        <Select label="Show" value={show} onChange={setShow} options={[{ value: "all", label: "All shows" }, ...shows.map((s) => ({ value: String(s.id), label: s.title }))]} className="min-w-0 max-md:flex-1 md:max-w-[320px]" />
        <Select label="What happened" value={kind} onChange={setKind} options={KINDS} className="min-w-0 max-md:flex-1" />
      </div>
      {error && (
        <Banner tone="error" title={error} action={<Button type="button" onClick={() => load(events && next ? next : undefined)}>Try again</Button>} />
      )}
      {!events ? (
        !error && (
          <div className="flex items-center gap-3 text-sm text-muted">
            <Spinner /> Loading…
          </div>
        )
      ) : events.length === 0 ? (
        <p className="border-t border-line py-5 text-sm text-muted">{filtered ? "Nothing like that yet." : "Nothing here yet."}</p>
      ) : (
        byDay(events).map(({ day, events }) => (
          <section key={day} aria-label={day} className="flex flex-col">
            <h2 className="pb-3 text-base leading-[22px] font-semibold">{day}</h2>
            <ul>
              {events.map((e) => (
                <EventLine key={e.id} e={e} />
              ))}
            </ul>
          </section>
        ))
      )}
      {events && next && (
        <Button type="button" className="self-start" busy={older} onClick={() => load(next)}>
          Show older
        </Button>
      )}
    </>
  );
}
