// Review: "New episodes". Episodes of shows that already have cards but no card of their own (a sync didn't
// lay them out), with Lay out N; and new shows, never laid out, to open and start.
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, fmt, type NewEpisodesSummary } from "../api";
import { Link } from "../router";
import { Button } from "../ui";

const LIST = 6;

export function NewEpisodesBar({ onQueued }: { onQueued?: () => void }) {
  const [data, setData] = useState<NewEpisodesSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .get<NewEpisodesSummary>("/api/new-episodes")
      .then(setData)
      .catch(() => undefined); // the bar is extra: say nothing if it can't load
  }, []);
  useEffect(load, [load]);

  if (!data) return null;
  const n = data.episodes;
  if (!n && !data.new_shows.length && !note) return null;

  const layOut = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ queued: number }>("/api/new-episodes/layout");
      setNote(
        r.queued
          ? `${fmt(r.queued)} ${r.queued === 1 ? "layout" : "layouts"} queued. The cards show up here for review as they finish.`
          : "Nothing to lay out now.",
      );
      onQueued?.();
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't queue those layouts.");
    }
    setBusy(false);
  };

  const shows = data.shows;
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-line bg-surface px-5 py-4" aria-label="New episodes">
      {n > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <div className="flex min-w-0 flex-col gap-1">
            <span className="text-[15px] font-semibold">
              {fmt(n)} new {n === 1 ? "episode" : "episodes"} {shows.length > 1 ? `in ${shows.length} shows ` : ""}
              {n === 1 ? "isn't" : "aren't"} laid out yet
            </span>
            <span className="text-sm text-muted">
              {shows.slice(0, LIST).map((s, i) => (
                <span key={s.id}>
                  {i > 0 && ", "}
                  <Link href={`/shows/${s.id}`} className="text-soft hover:text-text hover:underline">
                    {s.title}
                  </Link>{" "}
                  <span className="text-subtle">{fmt(s.episodes)}</span>
                </span>
              ))}
              {shows.length > LIST && <span> and {shows.length - LIST} more</span>}
            </span>
          </div>
          <div className="flex flex-col items-start gap-1 sm:items-end">
            <Button variant="primary" onClick={layOut} busy={busy} disabled={busy}>
              Lay out {fmt(n)}
            </Button>
            {data.ai_requests > 0 && (
              <span className="text-xs text-subtle">
                Sends {fmt(data.ai_requests)} AI placement {data.ai_requests === 1 ? "request" : "requests"}.
              </span>
            )}
          </div>
        </div>
      )}
      {note && <span className="text-sm text-soft">{note}</span>}
      {error && <span className="text-sm text-failed">{error}</span>}
      {data.new_shows.length > 0 && (
        <div className={n > 0 ? "flex flex-col gap-1 border-t border-line pt-3" : "flex flex-col gap-1"}>
          <span className="text-[15px] font-semibold">
            {data.new_shows.length === 1 ? "A new show" : `${data.new_shows.length} new shows`} this week
          </span>
          <span className="text-sm text-muted">
            New shows aren't laid out by themselves: open one to pick its title style and lay it out.{" "}
            {data.new_shows.slice(0, LIST).map((s, i) => (
              <span key={s.id}>
                {i > 0 && ", "}
                <Link href={`/shows/${s.id}`} className="text-soft hover:text-text hover:underline">
                  {s.title}
                </Link>
              </span>
            ))}
            {data.new_shows.length > LIST && <span> and {data.new_shows.length - LIST} more</span>}
          </span>
        </div>
      )}
    </section>
  );
}
