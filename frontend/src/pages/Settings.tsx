// Settings: twelve pages, and the list of them. Designs: Paper, page "28 shadcn rebuild", frames "05" to "05g", "14" and "15".
import { ArrowLeft, Bell, ChevronRight, Clock, Database, Image, Info, Palette, ScrollText, Server, Shield, Sparkles, Sun, Type, type LucideIcon } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { type Status } from "../api";
import { Link, navigate, usePath, useShowPart } from "../router";
import { libraryAddress } from "../libraryPlace";
import { LastSync, NowRunning, SearchButton, signOut } from "../Sidebar";
import { cx, PageHeader, useMedia } from "../ui";
import { AboutSettings } from "./SettingsAbout";
import { AiSettings } from "./SettingsAi";
import { AuraSettingsPage } from "./SettingsAura";
import { AppearanceSettings } from "./SettingsAppearance";
import { NewEpisodesSettings } from "./SettingsNewEpisodes";
import { NotificationsSettings } from "./SettingsNotifications";
import { HealthDot, HealthAndLogs } from "./SettingsHealth";
import { PlexSettings } from "./SettingsPlex";
import { SecuritySettings } from "./SettingsSecurity";
import { SETUP_PAGE, SingleSignOnSetup } from "./SettingsSingleSignOn";
import { StillsSettings } from "./SettingsStills";
import { StorageAndBackups } from "./SettingsStorage";
import { TitleStyleAndFonts } from "./SettingsTitleStyle";

type Props = { status: Status | null; onChanged: () => Promise<void> };

type Page = {
  slug: string;
  label: string;
  icon: LucideIcon;
  /** What's on the page, for quick search, with where on it: "#its part", or "/its tab". */
  find: (string | [string, string])[];
  page: (p: Props) => ReactNode;
  /** A coloured dot after the label (e.g. Health when something needs a look). */
  dot?: (status: Status | null) => { state: "ok" | "warning" | "problem"; label: string } | null;
};

const GROUPS: { name: string; pages: Page[] }[] = [
  {
    name: "Connections",
    pages: [
      {
        slug: "server",
        icon: Server,
        label: "Media servers",
        find: [
          "Connect a server",
          "Libraries",
          "Spoiler-safe stills",
          ["Add a server", "#other"],
          ["Make another server the main one", "#other"],
          ["Library mapping", "#other"],
          ["Kometa and labels", "#kometa"],
          ["Files next to the video", "#files"],
          ["Save cards next to the video", "#files"],
          ["Kodi", "#files"],
        ],
        page: (p) => <PlexSettings {...p} />,
        dot: (status) => {
          const held = status?.extras.filter((s) => s.held).map((s) => s.name) ?? [];
          if (held.length) return { state: "warning", label: `Check the library mapping of ${held.join(" and ")}` };
          return status?.finish_switching ? { state: "warning", label: `Finish switching to ${status.server?.name}` } : null;
        },
      },
      {
        slug: "tmdb",
        icon: Image,
        label: "TMDB and stills",
        find: [
          "TMDB key",
          ["Stills", "#stills"],
          ["Still sources", "#stills"],
          ["Which stills to use", "#stills"],
          ["Use your server's current thumbnails", "#stills"],
          ["Media folder", "#media-folder"],
          ["Frame grabs", "#media-folder"],
          ["Grab frames from video files", "#media-folder"],
        ],
        page: (p) => <StillsSettings {...p} />,
      },
      {
        slug: "ai",
        icon: Sparkles,
        label: "AI models",
        find: ["Add an AI model", ["AI placement", "#placement"], ["What decides where the text goes", "#placement"], ["Built-in rules", "#placement"]],
        page: () => <AiSettings />,
      },
      {
        slug: "aura",
        icon: Palette,
        label: "AURA",
        find: ["Artists' cards", "When an artist has made a card", "Give the artist time first", "Suggest the artist's style"],
        page: ({ onChanged }) => <AuraSettingsPage onChanged={onChanged} />,
        dot: (status) =>
          status?.aura
            ? status.aura.ok || status.aura.checking || !status.aura.checked_at
              ? { state: "ok", label: "Connected" }
              : { state: "warning", label: "FrameTxt can't read AURA" }
            : null,
      },
    ],
  },
  {
    name: "Cards",
    pages: [
      {
        slug: "title-style",
        icon: Type,
        label: "Title style and fonts",
        find: [
          "Default title style",
          "Default style for new shows",
          "Where the text goes",
          "Face detection",
          "Title size",
          "Title font and color",
          "Shadow behind the text",
          "Season and episode line",
          ["Fonts", "/fonts"],
          ["Upload a font", "/fonts"],
        ],
        page: (p) => <TitleStyleAndFonts {...p} />,
      },
      {
        slug: "new-episodes",
        icon: Clock,
        label: "New episodes and schedules",
        find: [
          "When a new episode arrives",
          "Send new episodes by themselves",
          "Lay out new episodes",
          ["Schedules", "#sync"],
          ["How often FrameTxt syncs", "#sync"],
          ["When FrameTxt syncs", "#sync"],
          ["Last sync", "#sync"],
          ["Webhook", "#webhook"],
          ["When the daily backup is made", "#every-day"],
          ["Check for updates", "#every-day"],
        ],
        page: () => <NewEpisodesSettings />,
      },
    ],
  },
  {
    name: "System",
    pages: [
      { slug: "notifications", icon: Bell, label: "Notifications", find: ["Messages to your phone", "When to send a message"], page: () => <NotificationsSettings /> },
      {
        slug: "appearance",
        icon: Sun,
        label: "Appearance",
        find: ["Theme", "Dark or light", ["Dates and times", "#dates"], ["Time zone", "#dates"], ["Clock", "#dates"], ["Accessibility", "#accessibility"], ["Text size", "#accessibility"], ["Motion", "#accessibility"], ["Stronger contrast", "#accessibility"]],
        page: (p) => <AppearanceSettings {...p} />,
      },
      {
        slug: "security",
        icon: Shield,
        label: "Sign-in and security",
        find: [
          "Password",
          ["Single sign-on", "#single-sign-on"],
          ["Sign in with your provider", "#single-sign-on"],
          ["Skip sign-in at home", "#home"],
          ["Home network", "#home"],
          ["Signed-in browsers", "#browsers"],
          ["Recent sign-ins", "#recent"],
        ],
        page: ({ onChanged }) => <SecuritySettings onChanged={onChanged} />,
        dot: (status) =>
          status?.new_browsers
            ? { state: "warning", label: `${status.new_browsers} new ${status.new_browsers === 1 ? "browser" : "browsers"} signed in from outside your home network` }
            : null,
      },
      {
        slug: "storage",
        icon: Database,
        label: "Storage and backups",
        find: [
          "Disk space",
          ["Stats", "#stats"],
          ["Backups and data", "#backups"],
          ["Back up now", "#backups"],
          ["Last backup", "#backups"],
          ["Restore a backup", "#backups"],
          ["Export settings", "#settings-file"],
          ["Import settings", "#settings-file"],
          ["Start over", "#start-over"],
          ["Put every original picture back", "#start-over"],
        ],
        page: () => <StorageAndBackups />,
      },
      {
        slug: "health",
        icon: ScrollText,
        label: "Health and logs",
        find: ["What needs a look", ["Logs", "/logs"], ["App log", "/logs"], ["Download the log", "/logs"]],
        page: ({ onChanged }) => <HealthAndLogs onChanged={onChanged} />,
        dot: (status) => {
          const h = status?.health;
          if (!h) return null;
          return { state: h.state, label: h.state === "ok" ? "Everything is working" : `${h.issues} ${h.issues === 1 ? "thing needs" : "things need"} a look` };
        },
      },
      {
        slug: "about",
        icon: Info,
        label: "About",
        find: ["Version", "Releases and what's new", "Configuration", "Scheduled tasks", "Report a bug", "Diagnostics file", "Keyboard shortcuts", "What leaves this server"],
        page: () => <AboutSettings />,
      },
    ],
  },
];

const ALL = GROUPS.flatMap((g) => g.pages);

/** Every page and what's on it, for quick search. */
export const SETTINGS = GROUPS.flatMap((g) =>
  g.pages.map(({ slug, label, icon, find }) => ({
    slug,
    label,
    icon,
    group: g.name,
    find: find.map((f) => (typeof f === "string" ? { label: f, href: `/settings/${slug}` } : { label: f[0], href: `/settings/${slug}${f[1]}` })),
  })),
);

/** Settings addresses from before pages were joined, and where what was there is now. Messages already sent to a phone
 *  have them too. */
const MOVED: Record<string, string> = {
  plex: "server",
  kometa: "server#kometa",
  "media-servers": "server#files",
  stills: "tmdb#stills",
  fonts: "title-style/fonts",
  placement: "title-style/fonts",
  schedules: "new-episodes#sync",
  backups: "storage#backups",
  logs: "health/logs",
};

/** The dot a page asks for (`Page.dot`), with its meaning for screen readers and on hover. */
function navDot(s: Page, status: Status | null) {
  const d = s.dot?.(status);
  if (!d) return null;
  return (
    <span title={d.label} className="flex items-center">
      <HealthDot state={d.state} />
      <span className="sr-only">{d.label}</span>
    </span>
  );
}

/** The page an address means: `/settings` alone is the first one where the list is beside it (`split`), and the list otherwise. */
function pageAt(path: string, split: boolean): Page | null {
  const asked = path.split("/")[2] ?? "";
  const slug = MOVED[asked]?.split(/[/#]/)[0] ?? asked;
  return ALL.find((s) => s.slug === slug) ?? (split ? ALL[0] : null);
}

/** Wide screens: the list of settings, in the sidebar's place, with the way back to the Library. */
export function SettingsNav({ status }: { status: Status | null }) {
  const open = pageAt(usePath(), true);
  return (
    <aside className="sticky top-0 flex h-view w-[264px] shrink-0 flex-col gap-4 overflow-y-auto border-r border-line px-3 pt-5 pb-6">
      <Link href={libraryAddress()} className="flex h-8 items-center gap-3 self-start px-2.5 text-sm font-medium text-soft hover:text-text">
        <ArrowLeft className="size-4" aria-hidden /> Back to Library
      </Link>
      <span className="px-2.5 font-display text-[24px] leading-7 font-extrabold tracking-[-0.03em]">Settings</span>
      <SearchButton label="Find a setting" />
      <nav aria-label="Settings" className="flex flex-col gap-4">
        {GROUPS.map((g) => (
          <div key={g.name} className="flex flex-col gap-0.5">
            <span className="px-2.5 pb-1.5 text-[13px] text-muted">{g.name}</span>
            {g.pages.map((s) => (
              <Link
                key={s.slug}
                href={`/settings/${s.slug}`}
                aria-current={s === open ? "page" : undefined}
                className={cx("flex h-9 items-center gap-3 rounded-lg px-2.5 text-sm font-medium whitespace-nowrap", s === open ? "bg-raised text-text" : "text-soft hover:text-text")}
              >
                <s.icon className={cx("size-4 shrink-0", s !== open && "text-muted")} aria-hidden />
                <span className="flex-1">{s.label}</span>
                {navDot(s, status)}
              </Link>
            ))}
          </div>
        ))}
      </nav>
      <div className="mt-auto flex flex-col gap-4 pt-2">
        <NowRunning status={status} />
        <div className="flex flex-col items-start gap-2 px-2.5 text-[13px] text-muted">
          <LastSync status={status} />
          <button type="button" onClick={signOut} className="hover:text-text">
            Sign out
          </button>
        </div>
      </div>
    </aside>
  );
}

export function Settings(props: Props) {
  const path = usePath();
  // Wide screens have the list beside the page (SettingsNav); narrower ones show the list first, then one page.
  const split = useMedia("(min-width: 1024px)");
  const open = pageAt(path, split);
  const moved = MOVED[path.split("/")[2] ?? ""];
  useEffect(() => {
    if (!moved) return;
    const [to, part] = moved.split("#");
    navigate(`/settings/${to}${window.location.search}${part ? `#${part}` : ""}`, true);
  }, [moved]);
  useShowPart();

  if (!open) return <SettingsIndex status={props.status} />;

  return (
    <div className="min-w-0 max-w-[960px] px-4 pt-5 pb-10 md:px-8 md:pt-8 md:pb-12 xl:px-12">
      <div className="@container flex flex-col gap-6">
        {!split && path !== SETUP_PAGE && (
          <Link href="/settings" className="-mb-2 self-start text-sm font-semibold text-muted hover:text-text">
            ‹ Settings
          </Link>
        )}
        {moved ? null : path === SETUP_PAGE ? <SingleSignOnSetup /> : open.page(props)}
      </div>
    </div>
  );
}

/** Phone and tablet: every Settings page in grouped lists, like the phone's own Settings. */
function SettingsIndex({ status }: { status: Status | null }) {
  const note: Record<string, string | undefined> = {
    server: status?.server ? `${status.server.name} · ${status.server.label}` : undefined,
  };
  return (
    <div className="flex max-w-[640px] flex-col gap-6 px-4 py-5 md:px-8 md:py-8">
      <PageHeader title="Settings" />
      <SearchButton label="Find a setting" />
      <nav aria-label="Settings" className="flex flex-col gap-6">
        {GROUPS.map((g) => (
          <div key={g.name} className="flex flex-col gap-2">
            <span className="px-1 text-[13px] text-muted">{g.name}</span>
            <div className="flex flex-col overflow-hidden rounded-xl bg-surface">
              {g.pages.map((s) => (
                <Link key={s.slug} href={`/settings/${s.slug}`} className="flex min-h-[52px] items-center gap-3 border-t border-line px-4 py-3 outline-offset-[-2px] first:border-t-0 active:bg-raised">
                  <s.icon className="size-[18px] shrink-0 text-muted" aria-hidden />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="text-[15px] font-semibold">{s.label}</span>
                    {note[s.slug] && <span className="text-xs text-muted">{note[s.slug]}</span>}
                  </span>
                  {navDot(s, status)}
                  <ChevronRight className="size-4 shrink-0 text-muted" aria-hidden />
                </Link>
              ))}
            </div>
          </div>
        ))}
      </nav>
      <button type="button" onClick={signOut} className="flex min-h-[52px] items-center justify-center rounded-xl bg-surface text-[15px] font-semibold text-failed">
        Sign out
      </button>
    </div>
  );
}
