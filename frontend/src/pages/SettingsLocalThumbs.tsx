import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { confirm } from "../confirm";
import { Link } from "../router";
import { Button, Spinner, Toggle } from "../ui";
import { server } from "../server";
import { Block, Problem, Row, Section, State } from "./SettingsParts";

/** Settings → Media servers → Files next to the video: each card sent to Plex is also saved next to the video ("<video>-thumb.jpg"). */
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

export function LocalThumbsSection() {
  const [st, setSt] = useState<LocalThumbs | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () => api.get<LocalThumbs>("/api/settings/local-thumbs").then(setSt, () => setError("Couldn't load these settings."));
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

  const remove = async () => {
    if (!(await confirm({ title: "Remove the saved files?", text: "Every file FrameTxt saved next to a video is removed, and what was there before is put back.", action: "Remove them", danger: true }))) return;
    await run(() => api.post<LocalThumbs>("/api/settings/local-thumbs/remove"));
  };

  const them = server().label;
  const job = st?.job;
  const save = st?.on && st.missing > 0;
  return (
    <Section
      id="files"
      title="Files next to the video"
      note="For Kodi, or a server FrameTxt isn't connected to: they use a picture saved next to the episode's video as its thumbnail."
    >
      {!st ? (
        !error && (
          <Block>
            <Spinner className="text-muted" />
          </Block>
        )
      ) : (
        <>
          <Row
            title="Save cards next to the video"
            note={
              <>
                Each card sent to {them} is also saved there, and Restore takes it away again. If a thumbnail is already there, FrameTxt keeps a copy and Restore puts it back.
                {st.example && (
                  <span className="block pt-1 font-mono text-xs leading-[18px]">
                    {st.example.video} → {st.example.thumb}
                  </span>
                )}
              </>
            }
          >
            <Toggle label="Save cards next to the video" checked={st.on} onChange={(on) => void run(() => api.put<LocalThumbs>("/api/settings/local-thumbs", { on }))} />
          </Row>
          {!st.mounted ? (
            <State tone="bg-stale">
              Nothing is mounted at {st.media_root}. Mount your TV folders first: see{" "}
              <Link href="/settings/tmdb#media-folder" className="font-semibold hover:underline">
                Media folder
              </Link>
              .
            </State>
          ) : !st.writable ? (
            <State tone="bg-stale">
              FrameTxt can't write in your TV folders: {st.media_root} is mounted read-only. Remove <span className="font-mono text-[13px]">:ro</span> from the /media volume in
              docker-compose.yml (or set Access Mode to Read/Write in the Unraid template) and restart.
            </State>
          ) : (
            <State tone="bg-approved">FrameTxt can write in your TV folders at {st.media_root}</State>
          )}
          {(st.on || st.any_saved) && (
            <Row
              title={st.on_plex === 0 ? `No cards are on ${them} yet` : `${st.saved} of ${plural(st.on_plex, "card")} on ${them} saved`}
              note={
                st.problems > 0 && st.last_problem ? (
                  <span className="text-stale">
                    {plural(st.problems, "episode")} couldn't be saved. Last problem: {st.last_problem}
                  </span>
                ) : (
                  !job && st.last_job?.error && <span className="text-stale">{st.last_job.error}</span>
                )
              }
            >
              {job ? (
                <span role="status" className="flex items-center gap-2 text-[13px] text-muted">
                  <Spinner />
                  {job.mode === "remove" ? "Removing files" : "Saving files"}
                  {job.progress ? ` (${Math.round(job.progress * 100)}%)` : ""}
                </span>
              ) : (
                (save || st.any_saved) && (
                  <>
                    {st.any_saved && (
                      <Button type="button" variant="ghost" disabled={busy} onClick={() => void remove()}>
                        Remove saved files
                      </Button>
                    )}
                    {save && (
                      <Button type="button" busy={busy} disabled={!st.writable} onClick={() => void run(() => api.post<LocalThumbs>("/api/settings/local-thumbs/save"))}>
                        Save {plural(st.missing, "card")} now
                      </Button>
                    )}
                  </>
                )
              )}
            </Row>
          )}
        </>
      )}
      <Problem text={error} />
    </Section>
  );
}
