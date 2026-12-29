import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  api,
  ApiError,
  timeAgo,
  type AboutConfig,
  type AboutInfo,
  type AboutTask,
  type ChangelogEntry,
  type ChangelogSection,
  type UpdateState,
} from "../api";
import { Link } from "../router";
import { buttonVariants } from "../components/ui/button";
import { Segmented } from "../components/ui/segmented";
import { Banner, Button, copyText, cx, PageHeader, Spinner, Toggle } from "../ui";
import { ChangelogDialog, headline, Inline, sectionColor, YouHaveThis } from "../WhatsNew";
import { ShortcutsDialog } from "../Shortcuts";
import { Block, Dot, Problem, Row as SettingRow, Section, textButton } from "./SettingsParts";
import { formatBytes } from "./SettingsStorage";
import { server } from "../server";
import { formatClock, formatDate, formatWhen } from "../time";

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

/** "Today, 4:02 PM", "Yesterday, 9:14 PM" or "Nov 28, 7:42 PM" (as Settings → Appearance says). */
function when(iso: string | null): string {
  return iso ? formatWhen(iso) : "Never";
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
  if (t.every.startsWith("daily:")) return `daily at ${formatClock(t.every.slice(6))}`;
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
    {
      label: `${server().label} sync`,
      value: c.sync.mode === "off" ? "off" : c.sync.mode === "daily" ? `daily at ${formatClock(c.sync.at)}` : `every ${c.sync.hours} h`,
      detail: c.sync.from_env ? "FRAMETXT_SYNC_HOURS" : "Settings → New episodes and schedules",
    },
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
    lines.push(`- ${t.name}: ${t.every.startsWith("daily:") ? "" : "every "}${every(t)} · last ${last} · next ${next(t)}${t.state === "failed" ? " · FAILED" : ""}`);
  }
  const u = info.update;
  lines.push("", `Update check: ${u.on ? "on" : "off"}${u.latest ? ` · latest ${u.latest}` : ""}${u.error ? ` · ${u.error}` : ""}`);
  return lines.join("\n");
}

// -- the page ------------------------------------------------------------------------------

function VersionPanel({ update, onUpdate }: { update: UpdateState; onUpdate: (u: UpdateState) => void }) {
  const [busy, setBusy] = useState(false);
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
    <Section
      title="Version and updates"
      action={
        !update.locked_off && (
          <Button type="button" onClick={check} busy={busy}>
            Check now
          </Button>
        )
      }
    >
      <Block className="flex items-center gap-4 text-sm leading-5">
        <Dot tone={dot} />
        <span>{line}</span>
      </Block>
      <Problem text={update.error} />
      <SettingRow
        title="Check for updates once a day"
        note={
          update.locked_off
            ? "Turned off with FRAMETXT_UPDATE_CHECK=0."
            : update.checked_at
              ? `Last asked GitHub ${timeAgo(update.checked_at)}. FrameTxt never updates itself: pull the new image when you're ready.`
              : "Asks GitHub for the newest version number. FrameTxt never updates itself."
        }
      >
        {!update.locked_off && <Toggle checked={update.on} onChange={toggle} label="Check for updates once a day" />}
      </SettingRow>
    </Section>
  );
}

// -- releases --------------------------------------------------------------------------------

/** "Dec 15, 2026" → "Dec 15" this year; other years keep theirs. */
function shortDate(date: string | null): string {
  if (!date) return "";
  const m = /^(.*?),\s*(\d{4})$/.exec(date.trim());
  return m && Number(m[2]) === new Date().getFullYear() ? m[1] : date;
}

/** A GitHub time ("2026-12-16T10:00:00Z") as "Dec 16" (with the year when it isn't this year). */
function isoDate(iso: string | null): string {
  return formatDate(iso, true);
}

type Release = {
  version: string;
  date: string;
  sections: ChangelogSection[];
  /** available: out on GitHub, not installed; installed: the version you have; older: before it. */
  kind: "available" | "installed" | "older";
  url?: string | null;
};

const VERSION_COLOR: Record<Release["kind"], string> = { available: "text-stale", installed: "text-text", older: "text-soft" };
const DOT_STYLE: Record<Release["kind"], string> = {
  available: "border-2 border-stale",
  installed: "bg-text",
  older: "border-2 border-edge-strong",
};

function ReleaseRow({ release: r, everything }: { release: Release; everything: boolean }) {
  const lines = r.sections.flatMap((s) => s.items.map((item, i) => ({ key: `${s.title}-${i}`, title: s.title, item })));
  return (
    <div className="flex flex-col gap-2 @2xl:flex-row @2xl:gap-4">
      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 @2xl:w-32 @2xl:flex-col @2xl:items-start @2xl:gap-0.5">
        <span className={cx("font-display text-2xl leading-7 font-extrabold tracking-[-0.02em]", VERSION_COLOR[r.kind])}>{r.version}</span>
        <span className={cx("text-xs", r.kind === "available" ? "font-semibold text-stale" : "text-subtle")}>
          {r.kind === "available" ? ["Available", r.date].filter(Boolean).join(" · ") : r.date}
        </span>
        {r.kind === "installed" && (
          <span className="@2xl:pt-1.5">
            <YouHaveThis />
          </span>
        )}
      </div>
      <div aria-hidden className="hidden w-3 shrink-0 flex-col items-center pt-[9px] @2xl:flex">
        <span className={cx("h-[11px] w-[11px] shrink-0 rounded-full", DOT_STYLE[r.kind])} />
        <span className={cx("w-px flex-1", r.kind === "available" ? "bg-stale/35" : "bg-raised")} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-2 pb-7 @2xl:pt-1">
        {lines.map((l) => (
          <div key={l.key} className="flex gap-3">
            <span className={cx("w-[68px] shrink-0 text-[13px] leading-5 font-semibold", sectionColor(l.title))}>
              {l.title}
            </span>
            <span
              className={cx(
                "min-w-0 flex-1 text-sm",
                everything ? "leading-[22px] text-muted" : "leading-5",
                !everything && (r.kind === "older" ? "text-soft" : "font-medium text-text"),
              )}
            >
              <Inline text={everything ? l.item : headline(l.item)} />
            </span>
          </div>
        ))}
        {r.kind === "available" && r.url && (
          <a
            href={r.url}
            target="_blank"
            rel="noreferrer"
            className={cx("self-start text-[13px] font-bold text-stale hover:underline", lines.length > 0 && "ml-[80px]")}
          >
            Release notes on GitHub ↗
          </a>
        )}
      </div>
    </div>
  );
}

/** The newest releases as a timeline: one that's out but not installed (from GitHub), the one you have, and the
 * one before (three in all); every release is in the What's new window. */
function ReleasesPanel({ update }: { update: UpdateState }) {
  const [entries, setEntries] = useState<ChangelogEntry[] | null>(null);
  const [error, setError] = useState(false);
  const [everything, setEverything] = useState(false);
  const [showAll, setShowAll] = useState(false);
  useEffect(() => {
    api
      .get<{ entries: ChangelogEntry[] }>("/api/changelog")
      .then((r) => setEntries(r.entries))
      .catch(() => setError(true));
  }, []);

  const shown: Release[] = [];
  if (update.newer && update.latest) {
    shown.push({ version: update.latest, date: isoDate(update.published_at), sections: update.notes ?? [], kind: "available", url: update.url });
  }
  const all = entries ?? [];
  for (const e of all.slice(0, 3 - shown.length)) {
    shown.push({ version: e.version, date: shortDate(e.date), sections: e.sections, kind: e.version === update.current ? "installed" : "older" });
  }
  const rest = all.slice(shown.filter((r) => r.kind !== "available").length);
  const oldest = rest[rest.length - 1];

  return (
    <Section
      title="Releases"
      action={
        <Segmented
          label="How much of each release to show"
          value={everything ? "everything" : "headlines"}
          options={[
            { value: "headlines", label: "Headlines" },
            { value: "everything", label: "Everything" },
          ]}
          onChange={(v) => setEverything(v === "everything")}
        />
      }
    >
      <Block className="pt-4 pb-0">
        {shown.map((r) => (
          <ReleaseRow key={r.version} release={r} everything={everything} />
        ))}
        {error && <p className="pb-5 text-sm text-muted">Couldn't load the list of changes.</p>}
        {!entries && !error && <Spinner className="mb-5 text-muted" />}
      </Block>
      <Block className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {all.length > 0 && (
          <button type="button" onClick={() => setShowAll(true)} className={textButton}>
            See all {all.length} releases
          </button>
        )}
        {oldest && (
          <span className="hidden min-w-0 flex-1 text-[13px] text-muted @2xl:block">
            {rest.length === 1 ? rest[0].version : `${rest[0].version} back to ${oldest.version}`}
            {oldest.date ? ` · ${shortDate(oldest.date)}` : ""}
          </span>
        )}
        <a href={update.releases_url} target="_blank" rel="noreferrer" className={cx(textButton, "ml-auto")}>
          Releases on GitHub ↗
        </a>
      </Block>
      {showAll && <ChangelogDialog update={update} onClose={() => setShowAll(false)} />}
    </Section>
  );
}

function ConfigPanel({ info }: { info: AboutInfo }) {
  const [copied, setCopied] = useState<"" | "yes" | "no">("");
  const copy = async () => {
    setCopied((await copyText(reportText(info))) ? "yes" : "no");
    window.setTimeout(() => setCopied(""), 2500);
  };
  return (
    <Section
      title="Configuration"
      action={
        <Button type="button" onClick={copy}>
          <span aria-live="polite">{copied === "yes" ? "Copied" : copied === "no" ? "Couldn't copy" : "Copy for a bug report"}</span>
        </Button>
      }
    >
      <Block className="flex flex-col gap-3 py-4">
        {rows(info.config).map((r) => (
          <div key={r.label} className="flex flex-col gap-0.5 text-sm leading-5 @2xl:flex-row @2xl:items-baseline @2xl:gap-4">
            <span className="shrink-0 text-soft @2xl:w-[180px]">{r.label}</span>
            <span className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5">
              <span className="font-mono text-[13px] break-all">{r.value}</span>
              {r.detail && <span className={cx("text-[13px]", r.warn ? "text-stale" : "text-muted")}>{r.detail}</span>}
            </span>
          </div>
        ))}
      </Block>
    </Section>
  );
}

const SETTING_FOR: Partial<Record<AboutTask["key"], string>> = {
  auto_layout: "/settings/new-episodes",
  webhook: "/settings/new-episodes#webhook",
  sync: "/settings/new-episodes#sync",
  backup: "/settings/storage#backups",
  updates: "/settings/new-episodes#every-day",
};

function TasksPanel({ tasks }: { tasks: AboutTask[] }) {
  return (
    <Section title="Scheduled tasks">
      <div aria-hidden className="hidden items-center gap-4 px-5 pb-2.5 text-xs text-muted @2xl:flex">
        <span className="w-[220px] shrink-0">Task</span>
        <span className="w-[120px] shrink-0">Every</span>
        <span className="min-w-0 flex-1">Last run</span>
        <span className="w-[110px] shrink-0 text-right">Next run</span>
      </div>
      {tasks.map((t) => {
        const link = SETTING_FOR[t.key];
        return (
          <Block key={t.key} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[13px] leading-5 @2xl:flex-nowrap">
            <div className="flex w-full shrink-0 items-center gap-2.5 text-sm font-semibold @2xl:w-[220px]">
              <Dot tone={DOT[t.state]} />
              {link ? (
                <Link href={link} className="hover:underline">
                  {t.name}
                </Link>
              ) : (
                t.name
              )}
            </div>
            <span className="shrink-0 text-muted @2xl:w-[120px]">{t.on ? every(t) : "off"}</span>
            <span className={cx("min-w-0 flex-1 truncate", t.state === "failed" ? "text-failed" : "text-muted")} title={t.detail ?? undefined}>
              {t.last_at ? when(t.last_at) : "Never"}
              {t.detail && ` · ${t.detail}`}
            </span>
            <span className={cx("shrink-0 text-right @2xl:w-[110px]", t.on && t.next_at && t.every.startsWith("hours") && !t.note ? "font-mono" : "text-muted")}>{next(t)}</span>
          </Block>
        );
      })}
    </Section>
  );
}

const REPO = "https://github.com/dxtrlws/FrameTxt";
const ISSUE_LIMIT = 6000; // GitHub refuses very long new-issue addresses

/** A new GitHub issue with this install's setup filled in. Nothing is sent until the person submits it there. */
function issueUrl(info: AboutInfo): string {
  let setup = reportText(info);
  if (setup.length > ISSUE_LIMIT) setup = setup.slice(0, ISSUE_LIMIT) + "\n…";
  const body = [
    "**What happened?**",
    "",
    "",
    "**What did you expect?**",
    "",
    "",
    "**How can it be tried?**",
    "",
    "",
    "<details><summary>FrameTxt setup (from Settings → About)</summary>",
    "",
    "```",
    setup,
    "```",
    "</details>",
  ].join("\n");
  return `${REPO}/issues/new?body=${encodeURIComponent(body)}`;
}

function HelpPanel({ info }: { info: AboutInfo }) {
  const [keys, setKeys] = useState(false);
  return (
    <Section title="Help">
      <SettingRow title="Something not working?" note="Opens an issue on GitHub with your version and setup filled in. You see it all before you send it.">
        <a href={issueUrl(info)} target="_blank" rel="noreferrer" className={buttonVariants({ variant: "primary" })}>
          Report a bug ↗
        </a>
      </SettingRow>
      <SettingRow title="Diagnostics file" note="The app log, settings and setup in one zip, with keys, tokens and passwords taken out. Attach it to a bug report.">
        <a href="/api/about/diagnostics" download className={buttonVariants()}>
          Download
        </a>
      </SettingRow>
      <Block className="flex flex-wrap gap-x-6 gap-y-2">
        <a href={`${REPO}#readme`} target="_blank" rel="noreferrer" className={textButton}>
          Guide ↗
        </a>
        <a href={REPO} target="_blank" rel="noreferrer" className={textButton}>
          Source code ↗
        </a>
        <button type="button" onClick={() => setKeys(true)} className={textButton}>
          Keyboard shortcuts
        </button>
      </Block>
      {keys && <ShortcutsDialog onClose={() => setKeys(false)} />}
    </Section>
  );
}

function PrivacyPanel() {
  const media = server().label === "the server" ? "Your media server" : `Your ${server().label} server`;
  const places: { who: string; gets: string; when: string }[] = [
    { who: media, gets: "The cards you send, and labels if Kometa and labels is on.", when: "When you send" },
    { who: "plex.tv", gets: "Your Plex sign-in, to find your servers.", when: "When you connect Plex" },
    { who: "TMDB", gets: "Show and episode numbers, to find stills and posters.", when: "When it lays out a card" },
    {
      who: "Your AI model",
      gets: "A sheet of stills for AI placement, or a show's poster when you ask it to read the lettering.",
      when: "Only if you set one up",
    },
    {
      who: "Your notification services",
      gets: "Short messages that name a show and episode, with a link back to FrameTxt.",
      when: "Only if you add one",
    },
    { who: "Google Fonts", gets: "The name of a font, to download it once.", when: "When you pick one" },
    { who: "GitHub", gets: "Nothing about you. It only asks for the newest version number.", when: "Once a day, if on" },
  ];
  return (
    <Section title="What leaves this server" note="FrameTxt has no account and sends nothing about you. These are the only places it talks to.">
      {places.map((p) => (
        <Block key={p.who} className="flex flex-col gap-0.5 text-sm leading-5 @2xl:flex-row @2xl:items-baseline @2xl:gap-4">
          <span className="shrink-0 font-semibold @2xl:w-[180px]">{p.who}</span>
          <span className="min-w-0 flex-1 text-soft">{p.gets}</span>
          <span className="shrink-0 text-[13px] text-muted @2xl:w-[180px] @2xl:text-right">{p.when}</span>
        </Block>
      ))}
    </Section>
  );
}

function Credits() {
  return (
    <Section
      title="Credits and licence"
      note="FrameTxt is free and open source under the MIT licence."
      action={
        <a href={`${REPO}/blob/main/LICENSE`} target="_blank" rel="noreferrer" className={textButton}>
          Read the licence ↗
        </a>
      }
    >
      <Block className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <TmdbLogo />
        <span className="text-[13px] leading-[19px] text-muted">{TMDB_NOTICE}</span>
      </Block>
      <Block className="flex flex-col gap-1.5 text-[13px] leading-[19px] text-muted">
        <span>The bundled title fonts are open-licence fonts from Google Fonts (SIL Open Font License).</span>
        <span>Face detection uses the YuNet model from OpenCV Zoo (MIT licence).</span>
        <span>Notifications are sent with Apprise (BSD licence).</span>
        <span>FrameTxt is not affiliated with Plex Inc.</span>
      </Block>
    </Section>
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
      <PageHeader
        title="About"
        subtitle={
          info && (
            <>
              FrameTxt {info.version} ·{" "}
              <span className={info.update.newer ? "text-stale" : undefined}>
                {info.update.newer ? `${info.update.latest} is out` : info.update.latest ? "up to date" : info.update.on ? "not checked yet" : "update check off"}
              </span>
            </>
          )
        }
      />
      {error && <Banner tone="error" title={error} action={<Button type="button" onClick={load}>Retry</Button>} />}
      {!info && !error && <Spinner className="text-muted" />}
      {info && (
        <>
          <VersionPanel update={info.update} onUpdate={(update) => {
              setInfo({ ...info, update });
              void load();
            }} />
          <ReleasesPanel update={info.update} />
          <ConfigPanel info={info} />
          <TasksPanel tasks={info.tasks} />
          <HelpPanel info={info} />
        </>
      )}
      <PrivacyPanel />
      <Credits />
    </>
  );
}
