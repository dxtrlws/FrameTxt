import { Circle, CircleCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { api, ApiError, type FinishSwitching as Left, type MediaServerRow } from "../api";
import { navigate } from "../router";
import { Button, cx } from "../ui";
import { listed } from "./SettingsServers";
import { Problem } from "./SettingsParts";

/** What's left to do after another server was made the main one. Goes away when it's all done. */
export function FinishSwitching({ left, main, onDismissed }: { left: Left; main: MediaServerRow; onDismissed: (now: Left | null) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dismiss = async (item: "media" | "webhook") => {
    setBusy(true);
    setError(null);
    try {
      await onDismissed((await api.post<{ finish: Left | null }>(`/api/servers/finish/${item}/dismiss`)).finish);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save that.");
    }
    setBusy(false);
  };

  const setUp = (item: "media" | "webhook", href: string) => (
    <>
      <Button variant="ghost" onClick={() => dismiss(item)} disabled={busy}>
        Dismiss
      </Button>
      <Button onClick={() => navigate(href)}>Set up</Button>
    </>
  );
  const checked = left.others - left.to_check.length;
  const rows: Record<Left["items"][number]["id"], { title: string; done: string; todo: string; action: ReactNode }> = {
    media: {
      title: "Media folder",
      done: `FrameTxt can read ${main.name}'s videos${left.media_path ? ` at ${left.media_path}` : ""}.`,
      todo: `FrameTxt can't find ${main.name}'s videos in your media folder yet.`,
      action: setUp("media", "/settings/tmdb#media-folder"),
    },
    webhook: {
      title: "New-episode webhook",
      done: `${main.name} tells FrameTxt about new episodes.`,
      todo: `${main.name} has to tell FrameTxt about new episodes. ${left.old} did it until now.`,
      action: setUp("webhook", "/settings/new-episodes#webhook"),
    },
    mappings: {
      title: "Library mappings",
      done: "Every other server gets cards again.",
      todo: `Check ${listed(left.to_check)}. ${left.to_check.length === 1 ? "It gets no" : left.to_check.length === 2 ? "Neither gets" : "None of them gets"} cards until you do.`,
      action: (
        <span className="text-[13px] font-semibold text-stale">
          {checked} of {left.others}
        </span>
      ),
    },
  };

  return (
    <section aria-label={`Finish switching to ${main.name}`} className="rounded-xl border border-stale/50 bg-surface">
      <div className="flex items-center gap-4 px-4 py-4 @lg:px-5">
        <h2 className="min-w-0 flex-1 text-base leading-[22px] font-semibold text-stale">Finish switching to {main.name}</h2>
        <span className="text-[13px] text-muted">
          {left.items.filter((i) => i.done).length} of {left.items.length} done
        </span>
      </div>
      <ul>
        {left.items.map(({ id, done }) => {
          const row = rows[id];
          return (
            <li key={id} className="flex flex-wrap items-center gap-x-3.5 gap-y-2.5 border-t border-line px-4 py-3.5 @lg:px-5">
              <Mark done={done} />
              <div className="flex min-w-0 flex-1 basis-52 flex-col gap-0.5">
                <span className={cx("text-sm font-semibold", done && "text-muted")}>
                  {row.title}
                  <span className="sr-only">{done ? " (done)" : " (to do)"}</span>
                </span>
                <span className="text-[13px] leading-[19px] text-muted">{done ? row.done : row.todo}</span>
              </div>
              {!done && <div className="flex items-center gap-2 max-md:pl-9">{row.action}</div>}
            </li>
          );
        })}
      </ul>
      <Problem text={error} />
    </section>
  );
}

function Mark({ done }: { done: boolean }) {
  const Icon = done ? CircleCheck : Circle;
  return <Icon aria-hidden className={cx("size-5 shrink-0", done ? "text-approved" : "text-stale")} />;
}
