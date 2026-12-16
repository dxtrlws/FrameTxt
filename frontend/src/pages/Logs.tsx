import { useCallback, useEffect, useState } from "react";
import { api, ApiError, fmt } from "../api";
import { Banner, Button, cx, PageHeader, Spinner, Toggle } from "../ui";
import { formatDateTime } from "../time";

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
  info: "var(--color-accent)",
  warning: "var(--color-stale)",
  error: "var(--color-failed)",
  critical: "var(--color-failed)",
};

// "frametxt.plex_apply" -> "plex apply"
const area = (logger: string) => logger.replace(/^frametxt\.?/, "").replace(/_/g, " ") || "app";

/** Settings → Logs (`embedded`: Settings gives the page its padding). */
export function Logs({ embedded = false }: { embedded?: boolean }) {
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
    <div className={cx("flex flex-col gap-6 md:gap-7", !embedded && "px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9")}>
      <PageHeader
        title="Logs"
        subtitle="What FrameTxt is doing, step by step, newest first. History has the short version."
        actions={
          <a href="/api/logs/download" className="rounded-lg border border-line px-4 py-2.5 text-sm hover:bg-raised">
            Download log
          </a>
        }
      />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select value={level} onChange={(e) => setLevel(e.target.value)} className="rounded-md border border-line bg-raised px-3 py-2 text-sm">
          {LEVELS.map((l) => (
            <option key={l.value} value={l.value}>
              {l.label}
            </option>
          ))}
        </select>
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search, e.g. card 31 or plex check"
          className="w-full rounded-md border border-line bg-raised px-3 py-2 text-sm md:w-72"
        />
        <label className="ml-auto flex items-center gap-2.5 text-muted">
          <Toggle checked={live} onChange={setLive} label="Keep up to date" />
          Keep up to date
        </label>
      </div>
      {error && <Banner tone="error" title={error} />}
      {!page ? (
        <div className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Loading…
        </div>
      ) : page.entries.length === 0 ? (
        <p className="py-10 text-sm text-muted">{q ? "Nothing matches." : "Nothing logged yet."}</p>
      ) : (
        <div className="flex flex-col">
          <p className="pb-3 text-xs text-muted">
            {page.more ? `Newest ${fmt(page.entries.length)} of ${fmt(page.total)}` : `${fmt(page.total)} lines`}
          </p>
          {page.entries.map((e, i) => {
            const [first, ...rest] = e.message.split("\n");
            const expanded = open.has(i);
            return (
              <div key={`${e.ts}-${i}`} className="flex flex-wrap items-start gap-x-4 gap-y-1 border-t border-line py-2 font-mono text-xs last:border-b md:flex-nowrap">
                <span className="shrink-0 whitespace-nowrap text-muted md:w-[150px]">{formatDateTime(e.ts, { seconds: true })}</span>
                <span className="w-16 shrink-0 font-semibold uppercase" style={{ color: TONE[e.level] }}>
                  {e.level}
                </span>
                <span className="shrink-0 truncate text-muted md:w-28" title={e.logger}>
                  {area(e.logger)}
                </span>
                <div className="flex min-w-0 flex-1 basis-full flex-col gap-1 md:basis-auto">
                  <span className="break-words whitespace-pre-wrap text-text">{first}</span>
                  {rest.length > 0 && (
                    <>
                      <button type="button" onClick={() => toggle(i)} className="self-start text-muted hover:text-text">
                        {expanded ? "Hide details" : `Show details (${rest.length} lines)`}
                      </button>
                      {expanded && <pre className="overflow-x-auto rounded bg-raised p-3 text-[11px] text-muted">{rest.join("\n")}</pre>}
                    </>
                  )}
                </div>
              </div>
            );
          })}
          {page.more && (
            <Button className="mt-5 self-start" onClick={() => setLimit((n) => Math.min(n + 1000, 5000))}>
              Show older
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
