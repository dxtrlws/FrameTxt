import { ArrowLeft, Bell, Bot, Clock, Database, FileImage, HardDrive, HeartPulse, Image, Info, Palette, ScrollText, Server, Shield, Sun, Tv, Type, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { type Status } from "../api";
import { Link, navigate, usePath } from "../router";
import { AiModelList, MediaForm, NewEpisodesForm, PlacementForm, StillsForm, TmdbForm } from "../SettingsForms";
import { libraryAddress } from "../libraryPlace";
import { LastSync, NowRunning, SearchButton, signOut } from "../Sidebar";
import { cx, PageHeader, useMedia } from "../ui";
import { Fonts } from "./Fonts";
import { Logs } from "./Logs";
import { AboutSettings } from "./SettingsAbout";
import { AuraSettingsPage } from "./SettingsAura";
import { AppearanceSettings } from "./SettingsAppearance";
import { SchedulesSettings } from "./SettingsSchedules";
import { NotificationsSettings } from "./SettingsNotifications";
import { BackupsSettings } from "./SettingsBackups";
import { HealthDot, HealthSettings } from "./SettingsHealth";
import { LocalThumbsSettings } from "./SettingsLocalThumbs";
import { PlexSettings } from "./SettingsPlex";
import { SecuritySettings } from "./SettingsSecurity";
import { SETUP_PAGE, SingleSignOnSetup } from "./SettingsSingleSignOn";
import { StorageSettings } from "./SettingsStorage";
import { DefaultTitleStyle } from "./SettingsTitleStyle";

type Props = { status: Status | null; onChanged: () => Promise<void> };

type Section = {
  slug: string;
  label: string;
  title: string;
  subtitle: string;
  icon: LucideIcon;
  /** What's on the page, for quick search. */
  find: string[];
  page: (p: Props) => ReactNode;
  /** Shown indented under another section (its slug), with a branch line. */
  parent?: string;
  /** A small tag after the label in the list (e.g. "Plex"). */
  tag?: string;
  /** A coloured dot after the label (e.g. Health when something needs a look). */
  dot?: (status: Status | null) => { state: "ok" | "warning" | "problem"; label: string } | null;
  /** Only listed (and opened) when this says so. */
  when?: (status: Status | null) => boolean;
};

const GROUPS: { name: string; sections: Section[] }[] = [
  {
    name: "Connections",
    sections: [
      {
        slug: "server",
        icon: Server,
        find: ["Libraries", "Make another server the main one", "Kometa and labels", "Webhook", "Connect a server"],
        label: "Media servers",
        title: "Media servers",
        subtitle: "FrameTxt reads its library from your main server and sends cards to all of them.",
        page: (p) => <PlexSettings {...p} />,
        dot: (status) => {
          const held = status?.extras.filter((s) => s.held).map((s) => s.name) ?? [];
          if (held.length) return { state: "warning", label: `Check the library mapping of ${held.join(" and ")}` };
          return status?.finish_switching ? { state: "warning", label: `Finish switching to ${status.server?.name}` } : null;
        },
      },
      {
        slug: "media-servers",
        icon: FileImage,
        find: ["Kodi", "Save cards next to the video"],
        label: "Files next to the video",
        title: "Files next to the video",
        subtitle: "Save each card next to the video too, for Kodi, or a server FrameTxt isn't connected to.",
        page: () => (
          <Card>
            <LocalThumbsSettings />
          </Card>
        ),
      },
      {
        slug: "tmdb",
        icon: Image,
        find: ["TMDB key"],
        label: "TMDB",
        title: "TMDB",
        subtitle: "Episode stills and show details from The Movie Database.",
        page: ({ onChanged }) => (
          <Card>
            <TmdbForm onSaved={onChanged} />
          </Card>
        ),
      },
      {
        slug: "ai",
        icon: Bot,
        find: ["AI placement", "Where the text goes", "AI model"],
        label: "AI models",
        title: "AI models",
        subtitle: "Optional. Used for title styles and, if you turn it on, where the text goes.",
        page: () => (
          <>
            <Card label="AI model">
              <p className="text-xs text-muted">
                Used to look at images: it reads the title lettering off a show's poster (Title style) and, if you turn it on
                below, picks where the text goes. A small, cheap vision model is enough. Claude, GPT, Gemini and Ollama vision
                models all work.
              </p>
              <AiModelList />
            </Card>
            <Card label="Where the text goes">
              <PlacementForm />
            </Card>
          </>
        ),
      },
      {
        slug: "aura",
        icon: Palette,
        find: ["Artists' cards"],
        label: "AURA",
        title: "AURA",
        subtitle: "",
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
    sections: [
      {
        slug: "title-style",
        icon: Type,
        find: ["Title font and color", "Default style for new shows"],
        label: "Default title style",
        title: "Default title style",
        subtitle: "What a new show's title style starts with, so there's less to change per show.",
        page: () => <DefaultTitleStyle />,
      },
      {
        slug: "new-episodes",
        icon: Tv,
        find: ["Send new episodes by themselves", "Lay out new episodes"],
        label: "New episodes",
        title: "New episodes",
        subtitle: "What happens when your media server adds an episode to a show that has cards.",
        page: () => (
          <Card>
            <NewEpisodesForm />
          </Card>
        ),
      },
      {
        slug: "stills",
        icon: FileImage,
        find: ["Media folder", "Frame grabs", "Still sources"],
        label: "Stills",
        title: "Stills",
        subtitle: "Where the pictures behind the text come from.",
        page: (p) => <StillsPage {...p} />,
      },
      {
        slug: "fonts",
        icon: Type,
        find: ["Face detection", "Upload a font"],
        label: "Fonts and placement",
        title: "Fonts and placement",
        subtitle: "The title fonts FrameTxt can use, and what the built-in layout rules can see.",
        page: ({ status }) => (
          <>
            <Card label="Face detection">
              <div className="flex flex-col gap-1.5 text-sm">
                <span className={status?.capabilities.face_detection ? "text-approved" : "text-stale"}>
                  {status?.capabilities.face_detection ? "✓ Face detection is on" : "Face detection is off: the model file is missing from the image"}
                </span>
                <span className="text-xs text-muted">The layout rules never put text over a face.</span>
              </div>
            </Card>
            <Card label="Fonts">
              <Fonts embedded />
            </Card>
          </>
        ),
      },
    ],
  },
  {
    name: "System",
    sections: [
      {
        slug: "health",
        icon: HeartPulse,
        find: ["What needs a look"],
        label: "Health",
        title: "Health",
        subtitle: "",
        page: ({ onChanged }) => <HealthSettings onChanged={onChanged} />,
        dot: (status) => {
          const h = status?.health;
          if (!h) return null;
          return { state: h.state, label: h.state === "ok" ? "Everything is working" : `${h.issues} ${h.issues === 1 ? "thing needs" : "things need"} a look` };
        },
      },
      {
        slug: "notifications",
        icon: Bell,
        find: ["Messages to your phone"],
        label: "Notifications",
        title: "Notifications",
        subtitle: "Messages to your phone or chat when cards are ready or something stops working.",
        page: () => <NotificationsSettings />,
      },
      {
        slug: "appearance",
        icon: Sun,
        find: ["Dark or light", "Text size", "Motion", "Stronger contrast", "Dates and times", "Accessibility"],
        label: "Appearance",
        title: "Appearance",
        subtitle: "Dark or light, and how dates and times are shown.",
        page: (p) => <AppearanceSettings {...p} />,
      },
      {
        slug: "schedules",
        icon: Clock,
        find: ["When FrameTxt syncs", "Last sync", "Check for updates"],
        label: "Schedules",
        title: "Schedules",
        subtitle: "When FrameTxt syncs, backs up and checks for updates.",
        page: () => <SchedulesSettings />,
      },
      {
        slug: "security",
        icon: Shield,
        find: ["Password", "Skip sign-in at home", "Sign in with your provider", "Signed-in browsers"],
        label: "Sign-in and security",
        title: "Sign-in and security",
        subtitle: "Who can open FrameTxt, and from where.",
        page: ({ onChanged }) => <SecuritySettings onChanged={onChanged} />,
        dot: (status) =>
          status?.new_browsers
            ? { state: "warning", label: `${status.new_browsers} new ${status.new_browsers === 1 ? "browser" : "browsers"} signed in from outside your home network` }
            : null,
      },
      {
        slug: "storage",
        icon: HardDrive,
        find: ["Disk space", "Stats"],
        label: "Storage and stats",
        title: "Storage and stats",
        subtitle: "",
        page: () => <StorageSettings />,
      },
      {
        slug: "backups",
        icon: Database,
        find: ["Last backup", "Export settings", "Import settings", "Start over"],
        label: "Backups and data",
        title: "Backups and data",
        subtitle: "",
        page: () => <BackupsSettings />,
      },
      {
        slug: "logs",
        icon: ScrollText,
        find: ["App log"],
        label: "Logs",
        title: "Logs",
        subtitle: "",
        page: () => <Logs embedded />,
      },
      {
        slug: "about",
        icon: Info,
        find: ["Version", "What's new", "Keyboard shortcuts"],
        label: "About",
        title: "About",
        subtitle: "",
        page: () => <AboutSettings />,
      },
    ],
  },
];

/** These pages bring their own heading. */
const OWN_HEADER = new Set(["aura", "health", "storage", "backups", "about", "logs"]);

const ALL = GROUPS.flatMap((g) => g.sections);

/** Every page, for quick search. */
export const SETTINGS = GROUPS.flatMap((g) => g.sections.map(({ slug, label, icon, find }) => ({ slug, label, icon, find, group: g.name })));

/** Listed only once the status says so (a section with `when` stays out of the list until then). */
const listed = (s: Section, status: Status | null) => !s.when || (status !== null && s.when(status));

/** The dot a section asks for (`Section.dot`), with its meaning for screen readers and on hover. */
function navDot(s: Section, status: Status | null) {
  const d = s.dot?.(status);
  if (!d) return null;
  return (
    <span title={d.label} className="flex items-center">
      <HealthDot state={d.state} />
      <span className="sr-only">{d.label}</span>
    </span>
  );
}

/** The branch line from a parent item down to its indented child. */
function Branch({ className }: { className: string }) {
  return (
    <svg width="12" height="26" viewBox="0 0 12 26" aria-hidden className={cx("absolute", className)}>
      <path d="M1 0v17a4 4 0 0 0 4 4h6" fill="none" stroke="var(--color-edge-strong)" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function Tag({ children }: { children: ReactNode }) {
  return <span className="shrink-0 rounded-full border border-edge px-[7px] py-px text-[11px] leading-[15px] font-semibold text-muted">{children}</span>;
}
/** Old Settings addresses that moved: "Placement and fonts" became "Fonts and placement"; Kometa is on Media servers. */
const MOVED: Record<string, string> = { placement: "fonts", plex: "server", kometa: "server" };

/** Still sources and the media folder change each other ("Video frames" first turns frame grabs on, and back). */
function StillsPage({ status, onChanged }: Props) {
  const [stillsRev, setStillsRev] = useState(0);
  const [mediaRev, setMediaRev] = useState(0);
  return (
    <>
      {status && <UsedForCards status={status} />}
      <Card label="Still sources">
        <StillsForm rev={stillsRev} onSaved={() => setMediaRev((n) => n + 1)} />
      </Card>
      <Card label="Media folder">
        <MediaForm
          rev={mediaRev}
          onSaved={() => {
            setStillsRev((n) => n + 1);
            void onChanged();
          }}
        />
      </Card>
    </>
  );
}

/** What FrameTxt uses for new cards, so it's clear whether the AI model is involved. */
function UsedForCards({ status }: { status: Status }) {
  const c = status.capabilities;
  const items: [boolean, string, string][] = [
    [true, c.placement === "ai" ? `Placement by AI model${c.ai_model ? ` (${c.ai_model})` : ""}` : "Placement by built-in rules", "ai"],
    [c.face_detection, c.face_detection ? "Face detection on" : "Face detection off", "fonts"],
    [c.tmdb, c.tmdb ? "TMDB stills" : "No TMDB key", "tmdb"],
    [c.media_folder, c.media_folder ? "Frame grabs" : "No media folder", "stills"],
  ];
  return (
    <Card label="Used for new cards">
      <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
        {items.map(([on, text, slug]) => (
          <Link key={slug} href={`/settings/${slug}`} className={cx("flex items-center gap-2 hover:underline", on ? "text-text" : "text-muted")}>
            <span className={cx("size-1.5 rounded-full", on ? "bg-approved" : "bg-queued")} />
            {text}
          </Link>
        ))}
      </div>
    </Card>
  );
}

export function Card({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 rounded-2xl bg-surface p-4 md:p-6">
      {label && <span className="label-caps">{label}</span>}
      {children}
    </section>
  );
}

/** The page an address means: `/settings` alone is the first one where the list is beside it (`split`), and the list otherwise. */
function pageAt(path: string, split: boolean): { asked: string; section: Section | null } {
  const asked = path.split("/")[2] || (split ? "server" : "");
  return { asked, section: ALL.find((s) => s.slug === (MOVED[asked] ?? asked)) ?? (split ? ALL[0] : null) };
}

/** Wide screens: the list of settings, in the sidebar's place, with the way back to the Library. */
export function SettingsNav({ status }: { status: Status | null }) {
  const { section } = pageAt(usePath(), true);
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
            {g.sections
              .filter((s) => listed(s, status))
              .map((s) => (
                <Link
                  key={s.slug}
                  href={`/settings/${s.slug}`}
                  aria-current={s === section ? "page" : undefined}
                  className={cx("flex h-9 items-center gap-3 rounded-lg px-2.5 text-sm font-medium whitespace-nowrap", s === section ? "bg-raised text-text" : "text-soft hover:text-text")}
                >
                  <s.icon className={cx("size-4 shrink-0", s !== section && "text-muted")} aria-hidden />
                  <span className="flex-1">{s.label}</span>
                  {s.tag && <Tag>{s.tag}</Tag>}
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
  const { asked, section } = pageAt(path, split);
  useEffect(() => {
    if (MOVED[asked]) navigate(`/settings/${MOVED[asked]}`, true);
  }, [asked]);
  // A page that doesn't apply (its `when` says no) goes to its parent once the status is known.
  const away = section?.when && props.status !== null && !section.when(props.status) ? (section.parent ?? "server") : null;
  useEffect(() => {
    if (away) navigate(`/settings/${away}`, true);
  }, [away]);

  if (!section) return <SettingsIndex status={props.status} />;

  return (
    <div className="flex min-w-0 max-w-[920px] flex-col gap-6 px-4 py-5 md:gap-7 md:px-8 md:py-8 xl:px-12 xl:py-9">
      {!split && path !== SETUP_PAGE && (
        <Link href="/settings" className="-mb-2 self-start text-sm font-semibold text-muted hover:text-text">
          ‹ Settings
        </Link>
      )}
      {away ? null : path === SETUP_PAGE ? (
        <SingleSignOnSetup />
      ) : OWN_HEADER.has(section.slug) ? (
        section.page(props)
      ) : (
        <>
          <PageHeader title={section.title} subtitle={section.subtitle || undefined} />
          {section.page(props)}
        </>
      )}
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
      {GROUPS.map((g) => (
        <div key={g.name} className="flex flex-col gap-2">
          <span className="label-caps px-1">{g.name}</span>
          <div className="flex flex-col overflow-hidden rounded-xl bg-surface">
            {g.sections
              .filter((s) => listed(s, status))
              .map((s) => (
              <Link
                key={s.slug}
                href={`/settings/${s.slug}`}
                className={cx(
                  "flex min-h-[52px] items-center gap-3 px-4 py-3 active:bg-raised",
                  // A child sits right under its parent, indented, with no line between them.
                  s.parent ? "relative pt-1.5 pl-[34px]" : "border-t border-line first:border-t-0",
                )}
              >
                {s.parent && <Branch className="top-[-4px] left-[18px]" />}
                <s.icon className="size-[18px] shrink-0 text-muted" aria-hidden />
                <span className="flex flex-1 flex-col">
                  <span className="text-[15px] font-semibold">{s.label}</span>
                  {note[s.slug] && <span className="text-xs text-muted">{note[s.slug]}</span>}
                </span>
                {navDot(s, status)}
                <span aria-hidden className="text-lg text-muted">›</span>
              </Link>
            ))}
          </div>
        </div>
      ))}
      <button onClick={signOut} className="flex min-h-[52px] items-center justify-center rounded-2xl bg-surface text-[15px] font-semibold text-failed">
        Sign out
      </button>
    </div>
  );
}
