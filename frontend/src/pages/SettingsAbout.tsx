import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, timeAgo, type AboutConfig, type AboutInfo, type AboutTask, type UpdateState } from "../api";
import { Link } from "../router";
import { Banner, Button, cx, Spinner, Toggle } from "../ui";
import { ChangelogDialog } from "../WhatsNew";
import { formatBytes } from "./SettingsStorage";
import { server } from "../server";

/** TMDB asks every app that uses its API to show its logo and this notice. */
export const TMDB_NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB.";

function TmdbLogo() {
  // The Docker build downloads TMDB's logo to static/tmdb-logo.svg; if that failed (or in development), the name shows.
  const [failed, setFailed] = useState(false);
  return (
    <a href="https://www.themoviedb.org" target="_blank" rel="noreferrer" className="shrink-0 text-sm font-semibold text-review">
      {failed ? "The Movie Database (TMDB)" : <img src="/tmdb-logo.svg" alt="The Movie Database (TMDB)" className="h-5 w-auto" onError={() => setFailed(true)} />}
    </a>
  );
}

// -- times ---------------------------------------------------------------------------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Today, 14:02", "Yesterday, 21:14" or "Nov 28, 19:42" (the browser's time zone). */
function when(iso: string | null): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (day === today) return `Today, ${hm}`;
  if (day === today - 86_400_000) return `Yesterday, ${hm}`;
  return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${hm}`;
}

/** "in 3 h 12 m", "in 4 m", "any minute". */
function until(iso: string | null): string {
  if (!iso) return "—";
  const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60_000);
  if (mins <= 1) return "any minute";
  if (mins < 60) return `in ${mins} m`;
  const h = Math.floor(mins / 60);
  return `in ${h} h ${String(mins % 60).padStart(2, "0")} m`;
}

function every(t: AboutTask): string {
  if (t.every === "after_sync") return "after each sync";
  if (t.every === "webhook") return `when ${server().label} adds`;
  const hours = Number(t.every.split(":")[1]);
  if (!hours) return "off";
  return hours === 1 ? "hour" : `${hours} hours`;
}

function next(t: AboutTask): string {
  if (!t.on) return "off";
  if (t.state === "running") return "running now";
  if (t.every === "after_sync") return "with the sync";
  if (t.every === "webhook") return "listening";
  if (t.note) return t.note.toLowerCase();
  return until(t.next_at);
}

const DOT: Record<AboutTask["state"], string> = {
  ok: "bg-approved",
  running: "bg-accent",
  warning: "bg-stale",
  failed: "bg-failed",
  listening: "bg-review",
  off: "bg-raised",
};

// -- configuration rows ------------------------------------------------------------------

type Row = { label: string; value: string; detail?: string; warn?: boolean };

function plural(n: number, one: string, many = `${one}s`) {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

function rows(c: AboutConfig): Row[] {
  const db = c.database;
  const p = c.platform;
  return [
    {
      label: "Settings and database",
      value: db.path,
      detail: db.up_to_date
        ? `${formatBytes(db.bytes)} · up to date`
        : `${formatBytes(db.bytes)} · revision ${db.revision ?? "none"}, this version expects ${db.newest ?? "?"}`,
      warn: !db.up_to_date,
    },
    { label: "App log", value: c.log.path, detail: `${c.log.level} and above · 2 MB × 5` },
    {
      label: "Database backups",
      value: c.backups.path,
      detail: `${plural(c.backups.count, "copy", "copies")} · keeps ${c.backups.keep.update} before updates, ${c.backups.keep.daily} daily, ${c.backups.keep.manual} by hand`,
    },
    {
      label: "Pictures",
      value: c.assets.path,
      detail: c.assets.writable ? "stills, cards, original thumbnails" : "FrameTxt can't write here",
      warn: !c.assets.writable,
    },
    {
      label: "Media folder",
      value: c.media.path,
      detail: !c.media.found
        ? "not mounted · video frames are off"
        : c.media.writable
          ? "can write · cards can be saved for other media servers"
          : "read only",
    },
    { label: "Downloaded fonts", value: c.fonts.path, detail: plural(c.fonts.families, "family", "families") },
    { label: "Web address", value: `port ${c.port}`, detail: c.sign_in.skip_at_home ? "sign-in on · home network skips it" : "sign-in on everywhere" },
    { label: "Jobs at once", value: String(c.workers), detail: "FRAMETXT_WORKERS" },
    { label: `${server().label} sync`, value: c.sync_hours > 0 ? `every ${c.sync_hours} h` : "off", detail: "FRAMETXT_SYNC_HOURS" },
    { label: "Time zone", value: c.timezone.name || "not set", detail: c.timezone.offset },
    {
      label: "Running on",
      value: [p.docker ? "Docker" : null, p.system, `Python ${p.python}`, `SQLite ${p.sqlite}`].filter(Boolean).join(" · "),
      detail: [p.arch, p.user ? `user ${p.user}` : null].filter(Boolean).join(" · "),
    },
  ];
}

function reportText(info: AboutInfo): string {
  const lines = [`FrameTxt ${info.version}`, ""];
  for (const r of rows(info.config)) lines.push(`${r.label}: ${r.value}${r.detail ? ` (${r.detail})` : ""}`);
  lines.push("", "Scheduled tasks:");
  for (const t of info.tasks) {
    const last = t.last_at ? `${when(t.last_at)}${t.detail ? ` · ${t.detail}` : ""}` : "never";
    lines.push(`- ${t.name}: every ${every(t)} · last ${last} · next ${next(t)}${t.state === "failed" ? " · FAILED" : ""}`);
  }
  const u = info.update;
  lines.push("", `Update check: ${u.on ? "on" : "off"}${u.latest ? ` · latest ${u.latest}` : ""}${u.error ? ` · ${u.error}` : ""}`);
  return lines.join("\n");
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Over plain http (most home setups) the clipboard API isn't there; the old way still works.
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  }
}

// -- the page ------------------------------------------------------------------------------

function Panel({ label, action, children, className }: { label: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("flex flex-col rounded-2xl bg-surface p-5", className)}>
      <div className="flex min-h-9 items-center justify-between gap-4 pb-3">
        <span className="label-caps">{label}</span>
        {action}
      </div>
      {children}
    </section>
  );
}

function VersionPanel({ update, onUpdate }: { update: UpdateState; onUpdate: (u: UpdateState) => void }) {
  const [busy, setBusy] = useState(false);
  const [showLog, setShowLog] = useState(false);
  const check = async () => {
    setBusy(true);
    try {
      onUpdate(await api.post<UpdateState>("/api/about/check-updates"));
    } catch (e) {
      onUpdate({ ...update, error: e instanceof ApiError ? e.message : "Couldn't check." });
    }
    setBusy(false);
  };
  const toggle = async (on: boolean) => {
    try {
      onUpdate(await api.put<UpdateState>("/api/about/update-check", { on }));
    } catch {
      /* the switch stays as it was */
    }
  };

  let line: ReactNode;
  let dot = "bg-approved";
  if (update.newer) {
    dot = "bg-stale";
    line = (
      <>
        <strong className="font-bold">FrameTxt {update.latest}</strong> is out. You have {update.current}.
        {update.url && (
          <>
            {" "}
            <a href={update.url} target="_blank" rel="noreferrer" className="font-semibold text-review hover:underline">
              Release notes
            </a>
          </>
        )}
      </>
    );
  } else if (update.latest) {
    line = (
      <>
        <strong className="font-bold">FrameTxt {update.current}</strong> is the newest version.
      </>
    );
  } else {
    dot = "bg-raised";
    line = (
      <>
        This is <strong className="font-bold">FrameTxt {update.current}</strong>.
      </>
    );
  }

  return (
    <Panel
      label="Version and updates"
      action={
        <div className="flex gap-1">
          {!update.locked_off && (
            <Button onClick={check} busy={busy}>
              Check now
            </Button>
          )}
          <Button variant="ghost" onClick={() => setShowLog(true)}>
            What's new
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-3 text-[15px] leading-[22px]">
          <span className={cx("h-2 w-2 shrink-0 rounded-full", dot)} />
          <span>{line}</span>
        </div>
        {update.error && <span className="text-sm text-failed">{update.error}</span>}
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-4">
          <div className="flex flex-col gap-0.5">
            <span className="text-sm text-text">Check for updates once a day</span>
            <span className="text-xs text-muted">
              {update.locked_off
                ? "Turned off with FRAMETXT_UPDATE_CHECK=0."
                : update.checked_at
                  ? `Last asked GitHub ${timeAgo(update.checked_at)}. FrameTxt never updates itself: pull the new image when you're ready.`
                  : "Asks GitHub for the newest version number. FrameTxt never updates itself."}
            </span>
          </div>
          <Toggle checked={update.on} onChange={toggle} label="Check for updates once a day" />
        </div>
      </div>
      {showLog && <ChangelogDialog onClose={() => setShowLog(false)} />}
    </Panel>
  );
}

function ConfigPanel({ info }: { info: AboutInfo }) {
  const [copied, setCopied] = useState<"" | "yes" | "no">("");
  const copy = async () => {
    setCopied((await copyText(reportText(info))) ? "yes" : "no");
    window.setTimeout(() => setCopied(""), 2500);
  };
  return (
    <Panel
      label="Configuration"
      action={<Button onClick={copy}>{copied === "yes" ? "Copied" : copied === "no" ? "Couldn't copy" : "Copy for a bug report"}</Button>}
    >
      <div className="flex flex-col">
        {rows(info.config).map((r) => (
          <div key={r.label} className="flex flex-col gap-0.5 py-[7px] md:flex-row md:items-baseline md:gap-4">
            <span className="shrink-0 text-sm text-muted md:w-[190px]">{r.label}</span>
            <span className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5">
              <span className="font-mono text-[13px] break-all text-text">{r.value}</span>
              {r.detail && <span className={cx("text-[13px]", r.warn ? "text-stale" : "text-subtle")}>{r.detail}</span>}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  );
}

const SETTING_FOR: Partial<Record<AboutTask["key"], string>> = {
  auto_layout: "/settings/new-episodes",
  webhook: "/settings/new-episodes",
  backup: "/settings/storage",
};

function TasksPanel({ tasks }: { tasks: AboutTask[] }) {
  const head = "text-xs font-semibold text-subtle";
  return (
    <Panel label="Scheduled tasks">
      <div className="hidden items-center gap-4 border-b border-line pb-2.5 md:flex">
        <span className={cx("w-[230px] shrink-0", head)}>Task</span>
        <span className={cx("w-[130px] shrink-0", head)}>Every</span>
        <span className={cx("min-w-0 flex-1", head)}>Last run</span>
        <span className={cx("w-[130px] shrink-0 text-right", head)}>Next run</span>
      </div>
      {tasks.map((t, i) => {
        const link = SETTING_FOR[t.key];
        const name = <span className="text-sm font-semibold text-text">{t.name}</span>;
        return (
          <div key={t.key} className={cx("flex flex-wrap items-center gap-x-4 gap-y-1 py-3 md:flex-nowrap", i < tasks.length - 1 && "border-b border-line")}>
            <div className="flex w-full shrink-0 items-center gap-2.5 md:w-[230px]">
              <span className={cx("h-[7px] w-[7px] shrink-0 rounded-full", DOT[t.state])} />
              {link ? (
                <Link href={link} className="hover:underline">
                  {name}
                </Link>
              ) : (
                name
              )}
            </div>
            <span className={cx("shrink-0 text-sm md:w-[130px]", t.on ? "text-muted" : "text-subtle")}>{t.on ? every(t) : "off"}</span>
            <span className={cx("min-w-0 flex-1 truncate text-sm", t.state === "failed" ? "text-failed" : "text-muted")} title={t.detail ?? undefined}>
              {t.last_at ? when(t.last_at) : "Never"}
              {t.detail && <span className={t.state === "failed" ? "" : "text-subtle"}> · {t.detail}</span>}
            </span>
            <span
              className={cx(
                "shrink-0 text-right text-sm md:w-[130px]",
                t.on && t.next_at && t.every.startsWith("hours") && !t.note ? "font-mono text-[13px] text-text" : "text-muted",
              )}
            >
              {next(t)}
            </span>
          </div>
        );
      })}
    </Panel>
  );
}

function Credits() {
  return (
    <Panel label="Credits">
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-5">
          <TmdbLogo />
          <span className="text-sm text-muted">{TMDB_NOTICE}</span>
        </div>
        <div className="flex flex-col gap-1.5 border-t border-line pt-4 text-sm text-muted">
          <span>The bundled title fonts are open-licence fonts from Google Fonts (SIL Open Font License).</span>
          <span>Face detection uses the YuNet model from OpenCV Zoo (MIT licence).</span>
          <span>FrameTxt is not affiliated with Plex Inc.</span>
        </div>
      </div>
    </Panel>
  );
}

export function AboutSettings() {
  const [info, setInfo] = useState<AboutInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setInfo(await api.get<AboutInfo>("/api/about"));
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load About.");
    }
  }, []);
  useEffect(() => {
    void load();
    const t = window.setInterval(load, 60_000); // keep "next run" fresh
    return () => window.clearInterval(t);
  }, [load]);

  return (
    <>
      <div className="flex items-end justify-between gap-4">
        <h1 className="font-display text-[44px] leading-[44px] font-extrabold tracking-[-0.035em]">About</h1>
        {info && (
          <div className="flex flex-col items-end">
            <span className="font-display text-[28px] leading-8 font-extrabold tracking-[-0.02em]">{info.version}</span>
            <span className={cx("text-[13px]", info.update.newer ? "text-stale" : "text-muted")}>
              {info.update.newer
                ? `${info.update.latest} is out`
                : info.update.latest
                  ? "Up to date"
                  : info.update.on
                    ? "Not checked yet"
                    : "Update check off"}
            </span>
          </div>
        )}
      </div>
      {error && <Banner tone="error" title={error} action={<Button onClick={load}>Retry</Button>} />}
      {!info && !error && <Spinner className="text-muted" />}
      {info && (
        <>
          <VersionPanel update={info.update} onUpdate={(update) => {
              setInfo({ ...info, update });
              void load();
            }} />
          <ConfigPanel info={info} />
          <TasksPanel tasks={info.tasks} />
        </>
      )}
      <Credits />
    </>
  );
}
