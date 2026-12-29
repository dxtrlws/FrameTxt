import { useCallback, useEffect, useState } from "react";
import { api, ApiError, cardImage, epLabel, fmt, freshStillsText, REPLACED_BY, type EventRow, type FreshStills, type ShowRow } from "../api";
import { artistCard, artistName } from "../artist";
import { Link } from "../router";
import { Banner, Button, PageHeader, Spinner } from "../ui";
import { server } from "../server";
import { ActivitySwitch } from "./ActivitySwitch";
import { formatDateTime } from "../time";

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
  { value: "", label: "Everything" },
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
    default:
      return { title: e.action.replace(/_/g, " ") };
  }
}

export function History() {
  const [events, setEvents] = useState<EventRow[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shows, setShows] = useState<ShowRow[]>([]);
  const [show, setShow] = useState("");
  const [kind, setKind] = useState("");

  const query = (extra: Record<string, string> = {}) =>
    new URLSearchParams({ ...(show ? { show_id: show } : {}), ...(kind ? { kind } : {}), ...extra }).toString();

  const load = useCallback(
    (before?: number) =>
      api
        .get<{ events: EventRow[]; next_before_id: number | null }>(`/api/events?${query({ limit: "100", ...(before ? { before_id: String(before) } : {}) })}`)
        .then((r) => {
          setEvents((prev) => (before && prev ? [...prev, ...r.events] : r.events));
          setNext(r.next_before_id);
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load history.")),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [show, kind],
  );

  useEffect(() => {
    setEvents(null);
    load();
  }, [load]);

  useEffect(() => {
    api
      .get<{ shows: ShowRow[] }>("/api/shows?strip=0")
      .then((r) => setShows(r.shows))
      .catch(() => undefined);
  }, []);

  return (
    <div className="flex flex-col gap-7 px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9">
      <ActivitySwitch at="/history" />
      <PageHeader
        title="History"
        subtitle="Everything FrameTxt has done, newest first."
        actions={
          <a href={`/api/events.csv?${query()}`} className="rounded-lg border border-line px-4 py-2.5 text-sm hover:bg-raised">
            Export CSV
          </a>
        }
      />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select value={show} onChange={(e) => setShow(e.target.value)} className="rounded-md border border-line bg-raised px-3 py-2 text-sm">
          <option value="">All shows</option>
          {shows.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </select>
        <select value={kind} onChange={(e) => setKind(e.target.value)} className="rounded-md border border-line bg-raised px-3 py-2 text-sm">
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </div>
      {error && <Banner tone="error" title={error} />}
      {!events ? (
        <div className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Loading…
        </div>
      ) : events.length === 0 ? (
        <p className="py-10 text-sm text-muted">Nothing here yet.</p>
      ) : (
        <div className="flex flex-col">
          {events.map((e) => {
            const { title, note } = describe(e);
            const version = (e.details as Record<string, unknown>)?.version;
            return (
              <div key={e.id} className="flex items-center gap-5 border-t border-line py-3 last:border-b">
                <span className="w-36 shrink-0 font-mono text-xs text-muted">
                  {formatDateTime(e.ts)}
                </span>
                <span className="h-[7px] w-[7px] shrink-0 rounded-full" style={{ background: DOT[e.action] ?? "var(--color-queued)" }} />
                {e.card_id ? (
                  <Link href={`/cards/${e.card_id}`} className="shrink-0">
                    <img src={cardImage(e.card_id, null, 80)} alt="" loading="lazy" className="h-[45px] w-[80px] rounded bg-raised object-cover" />
                  </Link>
                ) : (
                  <span className="w-[80px] shrink-0" />
                )}
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate text-sm text-text">
                    {title}
                    {note && <span className="text-xs text-muted"> · {note}</span>}
                  </span>
                  {(e.show || e.episode) && (
                    <span className="truncate font-mono text-[11px] text-muted">
                      {e.show && (
                        <Link href={`/shows/${e.show.id}`} className="hover:text-text">
                          {e.show.title}
                        </Link>
                      )}
                      {e.episode && ` · ${epLabel(e.episode.season, e.episode.number)} ${e.episode.title}`}
                      {typeof version === "number" && ` · version ${version}`}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
          {next && (
            <Button className="mt-5 self-start" onClick={() => load(next)}>
              Show older
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
