import { useEffect, useState } from "react";
import { api, ApiError, fmt, type EventRow } from "../api";
import { Banner, Button, PageHeader, Spinner } from "../ui";

const DOT: Record<string, string> = {
  sync_finished: "var(--color-approved)",
  sync_failed: "var(--color-failed)",
  sync_started: "var(--color-accent)",
};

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
          d.removed_episodes ? `${fmt(d.removed_episodes)} removed from Plex` : null,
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
    case "signed_in":
      return { title: "Signed in with Plex" };
    case "library_settings_changed":
      return {
        title: `Changed ${d.title}`,
        note: d.enabled === true ? "Switched on" : d.enabled === false ? "Switched off" : undefined,
      };
    case "library_removed_in_plex":
      return { title: `${d.title} no longer exists in Plex` };
    default:
      return { title: e.action.replace(/_/g, " ") };
  }
}

export function History() {
  const [events, setEvents] = useState<EventRow[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = (before?: number) =>
    api
      .get<{ events: EventRow[]; next_before_id: number | null }>(`/api/events?limit=100${before ? `&before_id=${before}` : ""}`)
      .then((r) => {
        setEvents((prev) => (before && prev ? [...prev, ...r.events] : r.events));
        setNext(r.next_before_id);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load history."));

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="flex flex-col gap-7 px-10 py-9">
      <PageHeader title="History" subtitle="Everything FrameTxt has done, newest first. Thumbnail changes will be listed here too." />
      {error && <Banner tone="error" title={error} />}
      {!events ? (
        <div className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Loading…
        </div>
      ) : events.length === 0 ? (
        <p className="py-10 text-sm text-muted">Nothing has happened yet.</p>
      ) : (
        <div className="flex flex-col">
          {events.map((e) => {
            const { title, note } = describe(e);
            return (
              <div key={e.id} className="flex items-center gap-5 border-t border-line py-3.5 last:border-b">
                <span className="w-40 shrink-0 font-mono text-xs text-muted">
                  {new Date(e.ts).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
                </span>
                <span className="h-[7px] w-[7px] shrink-0 rounded-full" style={{ background: DOT[e.action] ?? "var(--color-queued)" }} />
                <span className="text-sm whitespace-nowrap text-text">{title}</span>
                {note && <span className="truncate text-xs text-muted">· {note}</span>}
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
