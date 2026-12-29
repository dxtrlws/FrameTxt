// Settings → Storage and backups: what FrameTxt keeps on disk, its counts, and (SettingsBackups.tsx) copies of the database,
// the settings file and Start over.
import { useEffect, useState } from "react";
import { api, ApiError, timeAgo } from "../api";
import { Banner, Button, cx, PageHeader, Spinner } from "../ui";
import { server } from "../server";
import { BackupsAndData } from "./SettingsBackups";
import { Block, Section, Stats, textButton } from "./SettingsParts";

type Row = {
  key: string;
  name: string;
  bytes: number;
  files: number | null;
  detail: Record<string, any>;
  free: { bytes: number; files: number } | null;
};

type Counts = {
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
  stats: Counts;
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
      if (row.free?.files) parts.push(`${plural(row.free.files, "deleted or replaced one")} still on disk`);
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
  if (row.key === "cache") return row.bytes > 0 ? "Clear" : null;
  if (row.free && row.free.bytes > 0) return `Free ${formatBytes(row.free.bytes)}`;
  return null;
}

export function StorageAndBackups() {
  const [data, setData] = useState<Storage | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "error" | "info"; text: string } | null>(null);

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
        title="Storage and backups"
        subtitle={`What FrameTxt keeps on disk, and copies of it.${data ? ` Measured ${timeAgo(data.measured_at)}.` : ""}`}
        actions={
          <Button type="button" onClick={load} busy={loading} disabled={!!busy}>
            Measure again
          </Button>
        }
      />
      {message && <Banner tone={message.tone} title={message.text} />}

      {!data ? (
        loading && (
          <div className="flex items-center gap-3 text-sm text-muted">
            <Spinner /> Measuring…
          </div>
        )
      ) : (
        <>
          <section aria-label="Disk space" className="rounded-xl bg-surface">
            <div className="flex flex-col gap-3 px-4 pt-5 pb-5 @lg:px-5">
              <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
                <span className="font-display text-[34px] leading-10 font-extrabold tracking-[-0.03em]">{formatBytes(total)}</span>
                <span className="text-sm text-muted">used by FrameTxt{data.disk && ` · ${formatBytes(data.disk.free)} free on the disk`}</span>
              </div>
              <div className="flex h-2 gap-0.5 overflow-hidden rounded-[3px] bg-raised" role="img" aria-label="Space used by each kind of file">
                {data.rows
                  .filter((r) => r.bytes > 0)
                  .map((r) => (
                    <span key={r.key} title={`${r.name}: ${formatBytes(r.bytes)}`} style={{ width: `${pct(r.bytes)}%`, minWidth: 4, background: COLOURS[r.key] }} />
                  ))}
              </div>
            </div>
            {data.rows.map((r) => {
              const label = action(r);
              return (
                <Block key={r.key} className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span aria-hidden className="size-2 shrink-0 rounded-[2px]" style={{ background: COLOURS[r.key] }} />
                  <div className="flex min-w-0 flex-1 basis-40 flex-col gap-0.5">
                    <span className="text-sm leading-5 font-semibold">{r.name}</span>
                    <span className="text-[13px] leading-[19px] text-muted [overflow-wrap:anywhere]">{describe(r)}</span>
                  </div>
                  <span className="shrink-0 text-right font-mono text-[13px]">
                    {formatBytes(r.bytes)} <span className="inline-block w-10 text-xs text-muted">{Math.round(pct(r.bytes))}%</span>
                  </span>
                  <span className={cx("flex shrink-0 justify-end @lg:w-24", !label && "hidden @lg:flex")}>
                    {label && (
                      <button type="button" onClick={() => free(r)} disabled={!!busy} aria-label={`${label}: ${r.name}`} className={textButton}>
                        {busy === r.key && <Spinner />}
                        {label}
                      </button>
                    )}
                  </span>
                </Block>
              );
            })}
          </section>
          <StatsSection stats={data.stats} />
        </>
      )}
      <BackupsAndData onBackedUp={load} />
    </>
  );
}

function StatsSection({ stats }: { stats: Counts }) {
  const a = stats.all_time;
  return (
    <Section
      id="stats"
      title={`Last ${stats.days} days`}
      note={`All time: ${plural(a.cards, "card")} · ${plural(a.versions, "version")}${a.title_art > 0 ? ` · ${plural(a.title_art, "title art drawing")}` : ""}`}
    >
      <Stats
        stats={[
          { n: stats.laid_out, label: "cards laid out" },
          { n: stats.sent_to_plex, label: `sent to ${server().label}` },
          { text: stats.avg_layout_seconds == null ? "–" : `${stats.avg_layout_seconds} s`, label: "average layout" },
          { n: stats.ai_requests, label: stats.ai_placement_requests ? `AI requests (${num(stats.ai_placement_requests)} for placement)` : "AI requests" },
          { n: stats.failed_layouts, label: stats.failed_layouts === 1 ? "failed layout" : "failed layouts", tone: stats.failed_layouts > 0 ? "text-failed" : undefined },
        ]}
      />
    </Section>
  );
}
