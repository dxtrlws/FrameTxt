import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, fmt } from "../api";
import { buttonVariants } from "../components/ui/button";
import { Select } from "../components/ui/select";
import { Banner, Button, cx, Spinner, Toggle } from "../ui";
import { formatDateTime } from "../time";
import { input, textButton } from "./SettingsParts";

type LogEntry = { ts: string; level: "debug" | "info" | "warning" | "error" | "critical"; logger: string; message: string };
type LogPage = { entries: LogEntry[]; total: number; more: boolean };

const LEVELS = [
  { value: "info", label: "Normal" },
  { value: "warning", label: "Warnings and errors" },
  { value: "error", label: "Errors only" },
  { value: "debug", label: "Everything (debug)" },
];

const TONE: Record<string, string> = {
  debug: "var(--color-queued)",
  info: "var(--color-soft)",
  warning: "var(--color-stale)",
  error: "var(--color-failed)",
  critical: "var(--color-failed)",
};

// "frametxt.plex_apply" -> "plex apply"
const area = (logger: string) => logger.replace(/^frametxt\.?/, "").replace(/_/g, " ") || "app";

/** Settings → Health and logs → Logs. `corner`: where in the header its button goes. */
export function Logs({ corner }: { corner: HTMLElement | null }) {
  const [page, setPage] = useState<LogPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [level, setLevel] = useState("info");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(500);
  const [live, setLive] = useState(true);
  const [open, setOpen] = useState<Set<number>>(new Set());

  useEffect(() => {
    const t = setTimeout(() => setQ(search), 300);
    return () => clearTimeout(t);
  }, [search]);

  const load = useCallback(
    () =>
      api
        .get<LogPage>(`/api/logs?${new URLSearchParams({ level, q, limit: String(limit) })}`)
        .then((r) => {
          setPage(r);
          setError(null);
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load the log.")),
    [level, q, limit],
  );

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!live) return;
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [live, load]);

  const toggle = (i: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });

  return (
    <>
      {corner &&
        createPortal(
          <a href="/api/logs/download" className={buttonVariants()}>
            Download log
          </a>,
          corner,
        )}
      <p className="-mt-2 text-sm text-muted">What FrameTxt is doing, step by step, newest first. History has the short version.</p>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-3 text-sm">
        <Select label="Which lines" value={level} options={LEVELS} onChange={setLevel} className="w-[200px] max-w-full" />
        <input type="search" aria-label="Search the log" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search, e.g. card 31 or plex check" className={cx(input, "flex-1 basis-52 @2xl:max-w-[300px]")} />
        <label className="ml-auto flex cursor-pointer items-center gap-2.5 text-muted">
          Keep up to date
          <Toggle checked={live} onChange={setLive} label="Keep up to date" />
        </label>
      </div>
      {error && <Banner tone="error" title={error} />}
      {!page ? (
        !error && (
          <div className="flex items-center gap-3 text-sm text-muted">
            <Spinner /> Loading…
          </div>
        )
      ) : page.entries.length === 0 ? (
        <p className="py-6 text-sm text-muted">{q ? "Nothing matches." : "Nothing logged yet."}</p>
      ) : (
        <div className="flex flex-col gap-3">
          <ol className="flex flex-col rounded-xl bg-surface font-mono text-xs leading-[18px]">
            {page.entries.map((e, i) => {
              const [first, ...rest] = e.message.split("\n");
              const expanded = open.has(i);
              return (
                <li key={`${e.ts}-${i}`} className="flex flex-wrap items-start gap-x-4 gap-y-1 border-t border-line px-4 py-2.5 first:border-t-0 @2xl:flex-nowrap @2xl:px-5">
                  <span className="shrink-0 whitespace-nowrap text-muted @2xl:w-[148px]">{formatDateTime(e.ts, { seconds: true })}</span>
                  <span className="shrink-0 font-semibold uppercase @2xl:w-16" style={{ color: TONE[e.level] }}>
                    {e.level}
                  </span>
                  <span className="shrink-0 truncate text-muted @2xl:w-24" title={e.logger}>
                    {area(e.logger)}
                  </span>
                  <div className="flex min-w-0 flex-1 basis-full flex-col gap-1 @2xl:basis-auto">
                    <span className="[overflow-wrap:anywhere] whitespace-pre-wrap text-text">{first}</span>
                    {rest.length > 0 && (
                      <>
                        <button type="button" aria-expanded={expanded} onClick={() => toggle(i)} className={cx(textButton, "self-start font-sans")}>
                          {expanded ? "Hide details" : `Show details (${rest.length} lines)`}
                        </button>
                        {expanded && <pre className="overflow-x-auto rounded-lg bg-ground/60 p-3 text-[11px] text-muted">{rest.join("\n")}</pre>}
                      </>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
          <div className="flex flex-wrap items-center gap-4">
            <p className="text-[13px] text-muted">{page.more ? `Newest ${fmt(page.entries.length)} of ${fmt(page.total)} lines` : `${fmt(page.total)} ${page.total === 1 ? "line" : "lines"}`}</p>
            {page.more && (
              <Button type="button" onClick={() => setLimit((n) => Math.min(n + 1000, 5000))}>
                Show older
              </Button>
            )}
          </div>
        </div>
      )}
    </>
  );
}
