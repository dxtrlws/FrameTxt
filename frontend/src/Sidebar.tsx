// Getting around: the sidebar on a computer (it can shrink to icons), icons on a tablet, tabs along the bottom on a phone.
// In Settings on a wide screen the list of settings takes its place (SettingsNav in pages/Settings.tsx).
import { Activity, LayoutGrid, LogOut, PanelLeft, Search, Settings2, SquareCheck, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, fmt, SIGNED_OUT_EVENT, timeAgo, type Status } from "./api";
import { Link } from "./router";
import { libraryAddress } from "./libraryPlace";
import { save, saved } from "./saved";
import { openSearch, SEARCH_KEYS } from "./search";
import { cx, Logo, LogoMark, Progress, useMedia } from "./ui";
import { server } from "./server";

type Tab = { href: string; label: string; icon: LucideIcon; on: (path: string) => boolean };

const inActivity = (p: string) => p.startsWith("/queue") || p.startsWith("/history");
const TABS: Tab[] = [
  { href: "/", label: "Library", icon: LayoutGrid, on: (p) => p === "/" || p.startsWith("/shows/") },
  { href: "/review", label: "Review", icon: SquareCheck, on: (p) => p.startsWith("/review") || p.startsWith("/cards/") },
  { href: "/queue", label: "Activity", icon: Activity, on: inActivity },
  { href: "/settings", label: "Settings", icon: Settings2, on: (p) => p.startsWith("/settings") },
];
/** Library goes back to where you were in it; from the Library itself, to all of it. */
const linkTo = (t: Tab, path: string) => (t.href === "/" && path !== "/" ? libraryAddress() : t.href);
const SMALL_KEY = "frametxt.sidebar";

export async function signOut() {
  try {
    await api.post("/api/auth/logout");
  } finally {
    window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  }
}

/** The button that opens quick search, looking like a field. */
export function SearchButton({ label = "Search" }: { label?: string }) {
  return (
    <button type="button" onClick={openSearch} aria-label={label} aria-keyshortcuts="Meta+K Control+K" className="flex h-9 items-center gap-2.5 rounded-lg border border-edge pr-2 pl-2.5 text-sm text-muted hover:border-edge-strong hover:text-text">
      <Search className="size-4" aria-hidden />
      <span className="flex-1 text-left">{label}</span>
      <kbd className="rounded border border-edge bg-raised px-1.5 font-mono text-[11px] leading-[18px]">{SEARCH_KEYS}</kbd>
    </button>
  );
}

export function Sidebar({ path, status }: { path: string; status: Status | null }) {
  const wide = useMedia("(min-width: 1280px)");
  const [small, setSmallState] = useState(() => saved(SMALL_KEY) === "icons");
  const setSmall = (s: boolean) => {
    save(SMALL_KEY, s ? "icons" : "full");
    setSmallState(s);
  };
  if (!wide || small) return <Rail path={path} status={status} onGrow={wide ? () => setSmall(false) : undefined} />;
  return (
    <aside className="sticky top-0 hidden h-view w-[232px] shrink-0 flex-col gap-5 overflow-y-auto border-r border-line px-3 pt-5 pb-5 md:flex">
      <div className="flex items-center justify-between pl-2.5">
        <Link href="/" aria-label="FrameTxt">
          <Logo size={20} />
        </Link>
        <button type="button" onClick={() => setSmall(true)} aria-label="Shrink the sidebar to icons" title="Shrink to icons" className="rounded-lg p-2.5 text-muted hover:bg-raised hover:text-text">
          <PanelLeft className="size-4" aria-hidden />
        </button>
      </div>
      <SearchButton />
      <nav aria-label="Main" className="flex flex-1 flex-col gap-0.5">
        {TABS.map((t) => (
          <Link
            key={t.href}
            href={linkTo(t, path)}
            aria-current={t.on(path) ? "page" : undefined}
            className={cx("flex h-[38px] items-center gap-3 rounded-lg px-2.5 text-sm font-medium", t.on(path) ? "bg-raised text-text" : "text-soft hover:text-text")}
          >
            <t.icon className={cx("size-4", !t.on(path) && "text-muted")} aria-hidden />
            <span className="flex-1">{t.label}</span>
            <NavBadge tab={t} status={status} />
          </Link>
        ))}
      </nav>
      <NowRunning status={status} />
      <div className="flex flex-col items-start gap-2 px-2.5 text-[13px] text-muted">
        <LastSync status={status} />
        <button type="button" className="hover:text-text" onClick={signOut}>
          Sign out
        </button>
      </div>
    </aside>
  );
}

/** Cards to review on Review, failed jobs on Activity. */
function NavBadge({ tab, status, small }: { tab: Tab; status: Status | null; small?: boolean }) {
  const failed = tab.href === "/queue";
  const n = failed ? (status?.queue.failed ?? 0) : tab.href === "/review" ? (status?.review_count ?? 0) : 0;
  if (!n) return null;
  const what = failed ? `${fmt(n)} failed` : `${fmt(n)} ${n === 1 ? "card is" : "cards are"} waiting for you`;
  return (
    <span
      title={what}
      className={cx("rounded-full text-center font-bold", small ? "min-w-[18px] px-1.5 text-[10px] leading-[18px]" : "min-w-5 px-1.5 text-xs leading-5", failed ? "bg-failed text-white" : "bg-text text-ground")}
    >
      <span aria-hidden>{n > 999 ? "999+" : n}</span>
      <span className="sr-only">{what}</span>
    </span>
  );
}

type Running = { text: string; detail: string; dot: string; href: string; progress?: number };

/** What runs in the background: a sync, or cards being laid out and sent. */
function running(status: Status | null): Running | null {
  const job = status?.sync;
  const q = status?.queue;
  if (job && (job.status === "running" || job.status === "queued"))
    return { text: `Syncing with ${server().label}`, detail: `${Math.round(job.progress * 100)}%`, dot: "bg-accent", href: "/", progress: job.progress };
  if (q && q.running + q.queued > 0)
    return { text: q.paused ? "Queue paused" : "Working on cards", detail: `${fmt(q.running + q.queued)} left`, dot: q.paused ? "bg-stale" : "bg-accent", href: "/queue" };
  return null;
}

export function NowRunning({ status }: { status: Status | null }) {
  const now = running(status);
  if (!now) return null;
  return (
    <Link href={now.href} className="flex flex-col gap-2.5 rounded-lg border border-line bg-ground/60 p-3 text-xs hover:border-edge-strong">
      <span className="flex items-center gap-2 font-medium">
        <span className={cx("size-1.5 shrink-0 rounded-full", now.dot)} />
        <span className="flex-1 truncate">{now.text}</span>
        <span className="font-mono text-muted">{now.detail}</span>
      </span>
      {now.progress !== undefined && <Progress value={now.progress} />}
    </Link>
  );
}

/** "Plex synced 2 h ago": when the library was last read, or that it couldn't be. */
function lastSync(status: Status | null): { text: string; dot: string; more?: string } | null {
  const at = status?.server?.last_sync_at;
  const looking = status?.aura?.progress; // a long look at the other servers' pictures
  if (looking) return { text: `${looking}…`, dot: "bg-text" };
  if (status?.sync?.status === "failed") return { text: "Last sync failed", dot: "bg-failed", more: "See Library for details" };
  if (!at) return null;
  // Each sync checks AURA too; when that didn't work, only the sync is said.
  const both = !!status?.aura?.ok && !!status.aura.checked_at && Date.parse(status.aura.checked_at) >= Date.parse(at) - 60_000;
  return { text: `${server().label} synced ${timeAgo(at)}`, dot: "bg-approved", more: both ? "AURA was checked too" : undefined };
}

/** Hidden while a sync runs: that's in `NowRunning`. */
export function LastSync({ status }: { status: Status | null }) {
  const last = lastSync(status);
  if (!last || running(status)?.progress !== undefined) return null;
  return (
    <Link href="/" title={last.more} className="flex max-w-full items-center gap-2 hover:text-text">
      <span className={cx("size-2 shrink-0 rounded-full", last.dot)} />
      <span className="truncate">{last.text}</span>
    </Link>
  );
}

// -- Icons only, and the phone ------------------------------------------------------------

/** The sidebar as icons: always on a tablet, and on a computer when it's been shrunk (`onGrow` puts it back). */
function Rail({ path, status, onGrow }: { path: string; status: Status | null; onGrow?: () => void }) {
  const now = running(status);
  const last = lastSync(status);
  const item = "relative flex size-11 items-center justify-center rounded-lg";
  const quiet = "text-muted hover:bg-raised hover:text-text";
  return (
    <aside className="sticky top-0 hidden h-view w-[68px] shrink-0 flex-col items-center gap-1.5 overflow-y-auto border-r border-line pt-5 pb-4 md:flex">
      <Link href="/" aria-label="FrameTxt" className="flex h-9 items-center pb-1">
        <LogoMark size={26} />
      </Link>
      {onGrow && (
        <button type="button" onClick={onGrow} aria-label="Show the whole sidebar" title="Show the whole sidebar" className={cx(item, quiet)}>
          <PanelLeft className="size-[18px]" aria-hidden />
        </button>
      )}
      <button type="button" onClick={openSearch} aria-label="Search" aria-keyshortcuts="Meta+K Control+K" title={`Search (${SEARCH_KEYS})`} className={cx(item, quiet)}>
        <Search className="size-[18px]" aria-hidden />
      </button>
      <nav aria-label="Main" className="flex flex-1 flex-col gap-1.5">
        {TABS.map((t) => (
          <Link key={t.href} href={linkTo(t, path)} title={t.label} aria-current={t.on(path) ? "page" : undefined} className={cx(item, t.on(path) ? "bg-raised text-text" : quiet)}>
            <t.icon className="size-[18px]" aria-hidden />
            <span className="sr-only">{t.label}</span>
            <Corner>
              <NavBadge tab={t} status={status} small />
            </Corner>
          </Link>
        ))}
      </nav>
      {(now || last) && (
        <Link href={now?.href ?? "/"} title={now ? `${now.text} · ${now.detail}` : last!.text} className="flex w-full flex-col items-center gap-1.5 px-1 py-2 text-center text-[10px] leading-3 text-muted hover:text-text">
          <span className={cx("size-2 rounded-full", now?.dot ?? last!.dot)} />
          {now ? now.detail : <span className="sr-only">{last!.text}</span>}
        </Link>
      )}
      <button type="button" onClick={signOut} aria-label="Sign out" title="Sign out" className={cx(item, quiet)}>
        <LogOut className="size-[18px]" aria-hidden />
      </button>
    </aside>
  );
}

function Corner({ children }: { children: ReactNode }) {
  return <span className="absolute top-0 left-1/2 ml-1 flex">{children}</span>;
}

/** Phone: tabs along the bottom, with what runs in the background just above them. */
export function TabBar({ path, status }: { path: string; status: Status | null }) {
  const failed = status?.sync?.status === "failed";
  const now = running(status) ?? (failed ? { text: "Last sync failed", detail: "See Library", dot: "bg-failed", href: "/" } : null);
  // Its height, for bars that sit just above it (the card editor's Approve) and the page's bottom padding.
  const busy = !!now;
  useEffect(() => {
    document.documentElement.style.setProperty("--tabbar", busy ? "93px" : "61px");
  }, [busy]);
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-ground/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden">
      {now && (
        <Link href={now.href} className="flex h-8 items-center gap-2 border-b border-line px-4 text-xs">
          <span className={cx("size-1.5 rounded-full", now.dot)} />
          <span className="font-medium text-text">{now.text}</span>
          <span className="ml-auto font-mono text-muted">{now.detail}</span>
        </Link>
      )}
      <div className="flex h-[60px]">
        {TABS.map((t) => {
          const on = t.on(path);
          return (
            <Link key={t.href} href={linkTo(t, path)} aria-current={on ? "page" : undefined} className={cx("relative flex flex-1 flex-col items-center justify-center gap-1", on ? "text-text" : "text-muted")}>
              <t.icon className="size-5" aria-hidden />
              <span className={cx("text-[11px]", on ? "font-bold" : "font-medium")}>{t.label}</span>
              <span className="absolute top-1 left-1/2 ml-1.5 flex">
                <NavBadge tab={t} status={status} small />
              </span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
