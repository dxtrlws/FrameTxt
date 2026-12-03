import { useEffect, useState, type ReactNode } from "react";
import { api, ApiError } from "../api";
import { Button, cx, Spinner, Toggle } from "../ui";
import { server } from "../server";

/** Settings → Files next to the video: each card sent to Plex is also saved next to the video ("<video>-thumb.jpg"). */
type LocalThumbs = {
  on: boolean;
  media_root: string;
  mounted: boolean;
  writable: boolean;
  example: { video: string; thumb: string } | null;
  on_plex: number;
  saved: number;
  missing: number;
  any_saved: boolean;
  problems: number;
  last_problem: string | null;
  job: { id: number; mode: "save" | "remove" | null; progress: number | null } | null;
  last_job: { error: string | null; finished_at: string | null } | null;
};

const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

export function LocalThumbsSettings() {
  const [st, setSt] = useState<LocalThumbs | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const load = () => api.get<LocalThumbs>("/api/settings/local-thumbs").then(setSt);
  useEffect(() => {
    void load();
  }, []);
  // While "Save now" or "Remove" runs, check back every couple of seconds.
  useEffect(() => {
    if (!st?.job) return;
    const t = setTimeout(() => void load(), 2000);
    return () => clearTimeout(t);
  }, [st]);

  const run = async (call: () => Promise<LocalThumbs>) => {
    setBusy(true);
    setError(null);
    try {
      setSt(await call());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't do that.");
    }
    setBusy(false);
  };

  if (!st) return <Spinner className="text-muted" />;
  const running = st.job !== null;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-xs leading-5 text-muted">
        Jellyfin, Emby and Kodi use a picture saved next to the episode's video as its thumbnail. With this on, every card
        sent to {server().label} is also saved there, and Restore takes it away again.
        {st.example && (
          <>
            {" "}
            <span className="font-mono">{st.example.video}</span> gets <span className="font-mono">{st.example.thumb}</span>.
          </>
        )}{" "}
        If a thumbnail is already there, FrameTxt keeps a copy and Restore puts it back.
      </p>

      {!st.mounted ? (
        <Note warn>Nothing is mounted at {st.media_root}. Mount your TV folders first (Settings → Stills → Media folder).</Note>
      ) : !st.writable ? (
        <Note warn>
          FrameTxt can't write in your TV folders: {st.media_root} is mounted read-only. Remove <span className="font-mono">:ro</span> from
          the /media volume in docker-compose.yml (or set Access Mode to Read/Write in the Unraid template) and restart.
        </Note>
      ) : (
        <Note>✓ FrameTxt can write in your TV folders at {st.media_root}</Note>
      )}

      <div className="flex items-center justify-between gap-4">
        <div className="flex flex-col gap-0.5">
          <span className="text-sm">Save cards next to the video</span>
          <span className="text-xs text-muted">When a card is sent to {server().label}.</span>
        </div>
        <Toggle
          label="Save cards next to the video"
          checked={st.on}
          onChange={(on) => void run(() => api.put<LocalThumbs>("/api/settings/local-thumbs", { on }))}
        />
      </div>

      {(st.on || st.any_saved) && (
        <div className="flex flex-col gap-3 border-t border-line pt-4">
          <span className="text-sm">
            {st.on_plex === 0
              ? `No cards are on ${server().label} yet.`
              : `${st.saved} of ${plural(st.on_plex, "card")} on ${server().label} saved next to the video.`}
          </span>
          {st.problems > 0 && st.last_problem && (
            <span className="text-xs leading-5 text-stale">
              {plural(st.problems, "episode")} couldn't be saved. Last problem: {st.last_problem}
            </span>
          )}
          {running ? (
            <span className="flex items-center gap-2 text-xs text-muted">
              <Spinner />
              {st.job?.mode === "remove" ? "Removing files" : "Saving files"}
              {st.job?.progress ? ` (${Math.round(st.job.progress * 100)}%)` : ""}
            </span>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              {st.on && st.missing > 0 && (
                <Button busy={busy} disabled={!st.writable} onClick={() => void run(() => api.post<LocalThumbs>("/api/settings/local-thumbs/save"))}>
                  Save {plural(st.missing, "card")} now
                </Button>
              )}
              {st.any_saved &&
                (confirmRemove ? (
                  <>
                    <span className="text-xs text-muted">Remove every file FrameTxt saved, putting back what was there before?</span>
                    <Button
                      busy={busy}
                      onClick={() => {
                        setConfirmRemove(false);
                        void run(() => api.post<LocalThumbs>("/api/settings/local-thumbs/remove"));
                      }}
                    >
                      Remove them
                    </Button>
                    <Button variant="ghost" onClick={() => setConfirmRemove(false)}>
                      Cancel
                    </Button>
                  </>
                ) : (
                  <Button variant="ghost" disabled={busy} onClick={() => setConfirmRemove(true)}>
                    Remove saved files
                  </Button>
                ))}
            </div>
          )}
          {!running && st.last_job?.error && st.problems === 0 && <span className="text-xs text-stale">{st.last_job.error}</span>}
        </div>
      )}

      {error && (
        <p role="alert" className="rounded-lg border border-failed/40 bg-failed/10 px-3.5 py-2.5 text-sm text-text">
          {error}
        </p>
      )}
    </div>
  );
}

function Note({ warn, children }: { warn?: boolean; children: ReactNode }) {
  return (
    <div className={cx("rounded-lg border px-3.5 py-2.5 text-sm", warn ? "border-stale/40 bg-stale/5 text-stale" : "border-approved/30 bg-approved/5 text-approved")}>
      {children}
    </div>
  );
}
