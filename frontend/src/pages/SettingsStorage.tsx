import { useEffect, useState } from "react";
import { api, ApiError, timeAgo } from "../api";
import { Banner, Button, cx, PageHeader, Spinner } from "../ui";
import { server } from "../server";
import { formatDateTime } from "../time";

type Row = {
  key: string;
  name: string;
  bytes: number;
  files: number | null;
  detail: Record<string, any>;
  free: { bytes: number; files: number } | null;
};

type Stats = {
  days: number;
  laid_out: number;
  sent_to_plex: number;
  avg_layout_seconds: number | null;
  ai_requests: number;
  ai_placement_requests: number;
  failed_layouts: number;
  all_time: { cards: number; versions: number; title_art: number };
};

type Storage = {
  total: number;
  disk: { total: number; free: number } | null;
  rows: Row[];
  stats: Stats;
  measured_at: string;
};

const COLOURS: Record<string, string> = {
  stills: "var(--color-muted)",
  renders: "var(--color-review)",
  originals: "var(--color-gold)",
  title_art: "var(--color-stale)",
  database: "var(--color-approved)",
  backups: "var(--color-soft)",
  fonts: "var(--color-subtle)",
  cache: "var(--color-edge-strong)",
  other: "var(--color-raised)",
};

const SOURCES: Record<string, string> = { tmdb: "from TMDB", get plex() { return `from ${server().label}`; }, frame: "frame grabs", upload: "uploaded" };

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

const num = (n: number) => n.toLocaleString();
const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;

function describe(row: Row): string {
  const d = row.detail;
  switch (row.key) {
    case "stills": {
      const parts = Object.entries(d.by_source as Record<string, number>).map(([k, n]) => `${num(n)} ${SOURCES[k] ?? k}`);
      if (row.free?.files) parts.push(`${plural(row.free.files, "deleted one")} still on disk`);
      return parts.join(" · ") || "None yet";
    }
    case "renders":
      return row.free?.files
        ? `${plural(row.files ?? 0, "picture")} · ${formatBytes(row.free.bytes)} is older versions, drawn again if you open one`
        : `${plural(row.files ?? 0, "picture")}, all current`;
    case "originals":
      return `Backups of ${plural(row.files ?? 0, "thumbnail")} from ${server().label}, kept so a card can be taken off again`;
    case "title_art":
      return row.free?.files ? `${plural(row.files ?? 0, "drawing")} · ${num(row.free.files)} no longer used` : plural(row.files ?? 0, "drawing");
    case "database":
      return `frametxt.db: ${plural(d.versions, "card version")}, ${plural(d.history, "history entry", "history entries")}`;
    case "backups":
      return d.newest
        ? `${plural(row.files ?? 0, "copy", "copies")} of the database · newest ${timeAgo(d.newest.made_at)}`
        : "None yet: one is made before each update and once a day";
    case "fonts":
      return `Google Fonts ${formatBytes(d.google_bytes)} · yours ${formatBytes(d.upload_bytes)}`;
    case "cache":
      return "Title style previews and small copies for these pages; safe to clear at any time";
    default:
      return plural(row.files ?? 0, "file");
  }
}

function action(row: Row): string | null {
  if (row.key === "database") return "Compact";
  if (row.key === "backups") return "Back up now";
  if (row.key === "cache") return row.bytes > 0 ? "Clear" : null;
  if (row.free && row.free.bytes > 0) return `Free ${formatBytes(row.free.bytes)}`;
  return null;
}

export function StorageSettings() {
  const [data, setData] = useState<Storage | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "error" | "info"; text: string } | null>(null);
  const [backupsRev, setBackupsRev] = useState(0);

  const load = async () => {
    setLoading(true);
    try {
      setData(await api.get<Storage>("/api/storage"));
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't measure." });
    }
    setLoading(false);
  };

  useEffect(() => {
    load();
  }, []);

  const backUp = async () => {
    setBusy("backups");
    try {
      const r = await api.post<{ made: Backup }>("/api/storage/backups");
      setMessage({ tone: "info", text: `Backed up the database (${formatBytes(r.made.bytes)}).` });
      setBackupsRev((n) => n + 1);
      setData(await api.get<Storage>("/api/storage"));
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't back up the database." });
    }
    setBusy(null);
  };

  const free = async (row: Row) => {
    setBusy(row.key);
    try {
      const r = await api.post<Storage & { freed: { bytes: number; files: number } }>("/api/storage/free", { what: row.key });
      setData(r);
      setMessage({
        tone: "info",
        text: r.freed.bytes > 0 ? `Freed ${formatBytes(r.freed.bytes)}.` : row.key === "database" ? "The database is already compact." : "Nothing to free.",
      });
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't free that." });
    }
    setBusy(null);
  };

  const total = data?.total ?? 0;
  const pct = (b: number) => (total > 0 ? (b / total) * 100 : 0);

  return (
    <>
      <PageHeader
        title="Storage and stats"
        subtitle={`What FrameTxt keeps on disk, and what it has done.${data ? ` Measured ${timeAgo(data.measured_at)}.` : ""}`}
        actions={
          <Button onClick={load} busy={loading} disabled={!!busy}>
            Measure again
          </Button>
        }
      />
      {message && <Banner tone={message.tone} title={message.text} />}

      {!data ? (
        <div className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Measuring…
        </div>
      ) : (
        <>
          <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
              <span className="font-display text-[64px] leading-none font-extrabold tracking-[-0.04em]">{formatBytes(total)}</span>
              <span className="text-[15px] text-muted">
                used by FrameTxt{data.disk && ` · ${formatBytes(data.disk.free)} free on the disk`}
              </span>
            </div>
            <div className="flex h-3 gap-0.5 overflow-hidden rounded-full bg-raised" role="img" aria-label="Space used by each kind of file">
              {data.rows
                .filter((r) => r.bytes > 0)
                .map((r) => (
                  <span key={r.key} title={`${r.name}: ${formatBytes(r.bytes)}`} style={{ width: `${pct(r.bytes)}%`, minWidth: 4, background: COLOURS[r.key] }} />
                ))}
            </div>
          </div>

          <div className="flex flex-col border-t border-line">
            {data.rows.map((r) => {
              const label = action(r);
              return (
                <div key={r.key} className="flex items-center gap-4 border-b border-line py-3.5">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-[3px]" style={{ background: COLOURS[r.key] }} />
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="text-sm font-semibold">{r.name}</span>
                    <span className="text-xs text-muted">{describe(r)}</span>
                  </div>
                  <span className="w-24 shrink-0 text-right font-mono text-sm">{formatBytes(r.bytes)}</span>
                  <span className="w-12 shrink-0 text-right font-mono text-xs text-muted">{Math.round(pct(r.bytes))}%</span>
                  <span className="flex w-28 shrink-0 justify-end">
                    {label && (
                      <button
                        onClick={() => (r.key === "backups" ? backUp() : free(r))}
                        disabled={!!busy}
                        className="flex items-center gap-2 text-sm font-semibold text-accent hover:brightness-110 disabled:opacity-50"
                      >
                        {busy === r.key && <Spinner />}
                        {label}
                      </button>
                    )}
                  </span>
                </div>
              );
            })}
          </div>

          <BackupList rev={backupsRev} />

          <StatsRow stats={data.stats} />
        </>
      )}
    </>
  );
}

function StatsRow({ stats }: { stats: Stats }) {
  const tiles: { value: string; label: string; bad?: boolean }[] = [
    { value: num(stats.laid_out), label: "cards laid out" },
    { value: num(stats.sent_to_plex), label: `sent to ${server().label}` },
    { value: stats.avg_layout_seconds == null ? "–" : `${stats.avg_layout_seconds}s`, label: "average layout time" },
    {
      value: num(stats.ai_requests),
      label: stats.ai_placement_requests ? `AI requests (${num(stats.ai_placement_requests)} for placement)` : "AI requests",
    },
    { value: num(stats.failed_layouts), label: "failed layouts", bad: stats.failed_layouts > 0 },
  ];
  const a = stats.all_time;
  return (
    <div className="flex flex-col gap-4 pt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="label-caps">Last {stats.days} days</span>
        <span className="text-xs text-muted">
          All time: {plural(a.cards, "card")} · {plural(a.versions, "version")}
          {a.title_art > 0 && ` · ${plural(a.title_art, "title art drawing")}`}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-y-4 sm:grid-cols-5">
        {tiles.map((t, i) => (
          <div key={t.label} className={cx("flex flex-col gap-1", i > 0 && "sm:border-l sm:border-line sm:pl-5")}>
            <span className={cx("font-display text-[30px] leading-none font-extrabold tracking-[-0.03em]", t.bad && "text-failed")}>{t.value}</span>
            <span className="text-xs text-muted">{t.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

type Backup = { name: string; kind: "update" | "daily" | "manual"; made_at: string; revision: string | null; bytes: number };
type Backups = { folder: string; backups: Backup[]; keep: Record<Backup["kind"], number> };

const KIND: Record<Backup["kind"], string> = { update: "Before an update", daily: "Daily", manual: "Made by hand" };

/** Copies of the database, and how to put one back (by hand: FrameTxt can't replace its own database while running). */
function BackupList({ rev }: { rev: number }) {
  const [list, setList] = useState<Backups | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    api.get<Backups>("/api/storage/backups").then(setList, () => setList(null));
  }, [rev]);
  if (!list) return null;
  return (
    <div className="flex flex-col gap-3 pt-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="label-caps">Database backups</span>
        <span className="text-xs text-muted">
          Kept: the last {list.keep.update} before updates, {list.keep.daily} daily, {list.keep.manual} made by hand
        </span>
      </div>
      {list.backups.length === 0 ? (
        <span className="text-xs text-muted">None yet. FrameTxt makes one before each update and once a day.</span>
      ) : (
        <div className="flex flex-col rounded-lg border border-line">
          {list.backups.map((b) => (
            <div key={b.name} className="flex items-center gap-4 border-t border-line px-3.5 py-2 text-sm first:border-t-0">
              <span className="w-36 shrink-0">{KIND[b.kind]}</span>
              <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-muted" title={b.name}>
                {b.name}
              </span>
              <span className="shrink-0 text-xs text-muted" title={formatDateTime(b.made_at, { full: true })}>
                {timeAgo(b.made_at)}
              </span>
              <span className="w-20 shrink-0 text-right font-mono text-xs">{formatBytes(b.bytes)}</span>
            </div>
          ))}
        </div>
      )}
      <button onClick={() => setOpen(!open)} className="self-start text-xs font-semibold text-accent hover:brightness-110">
        {open ? "Hide" : "How to put a backup back"}
      </button>
      {open && (
        <ol className="flex list-decimal flex-col gap-1 pl-5 text-xs leading-5 text-muted">
          <li>Stop the FrameTxt container.</li>
          <li>
            In your config folder, copy the backup from <span className="font-mono">backups/</span> over{" "}
            <span className="font-mono">frametxt.db</span>, and delete <span className="font-mono">frametxt.db-wal</span> and{" "}
            <span className="font-mono">frametxt.db-shm</span> if they're there.
          </li>
          <li>Start the container. Keep secret.key as it is: the backup needs it for your media server sign-in and API keys.</li>
        </ol>
      )}
    </div>
  );
}
