import { useEffect, type ReactNode } from "react";
import { api, fmt, SIGNED_OUT_EVENT, type Status } from "./api";
import { Link, useSearch } from "./router";
import { cx, Icons, Logo, LogoMark, Progress } from "./ui";
import { server } from "./server";

type SubItem = { href: string; label: string };
type NavGroup = { href: string; label: string; icon: keyof typeof Icons; items: SubItem[] };

const GROUPS: NavGroup[] = [
  {
    href: "/",
    label: "Library",
    icon: "library",
    items: [
      { href: "/", label: "All shows" },
      { href: "/?filter=not_laid_out", label: "Not laid out" },
      { href: "/?filter=laid_out", label: "Laid out" },
      { href: "/?filter=new", label: "New episodes" },
    ],
  },
  {
    href: "/review",
    label: "Review",
    icon: "review",
    items: [
      { href: "/queue", label: "Queue" },
      { href: "/history", label: "History" },
    ],
  },
];

function inLibrary(path: string) {
  return path === "/" || path.startsWith("/shows/");
}

/** The group heading lights up only for its own page; a sub-item lights up for its page. */
function headActive(path: string, href: string) {
  if (href === "/") return false;
  return path.startsWith(href) || path.startsWith("/cards/");
}

function subActive(path: string, search: string, href: string) {
  const [p, q = ""] = href.split("?");
  if (p === "/") {
    if (!inLibrary(path)) return false;
    const want = new URLSearchParams(q).get("filter") ?? "all";
    const have = path === "/" ? (new URLSearchParams(search).get("filter") ?? "all") : "all";
    return want === have;
  }
  return path.startsWith(p);
}

export async function signOut() {
  try {
    await api.post("/api/auth/logout");
  } finally {
    window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  }
}

export function Sidebar({ path, status }: { path: string; status: Status | null }) {
  const search = useSearch().toString();
  const job = status?.sync;
  const running = job && (job.status === "running" || job.status === "queued");
  const failed = job?.status === "failed";
  const q = status?.queue;
  const laying = q && !running && q.running + q.queued > 0;

  return (
    <aside className="sticky top-0 hidden h-view w-[232px] shrink-0 flex-col gap-5 px-4 pt-6 pb-6 xl:flex">
      <div className="flex flex-1 flex-col gap-7">
        <div className="px-2">
          <Logo size={20} />
        </div>
        <nav className="flex flex-col gap-6">
          {GROUPS.map((g) => (
            <div key={g.href} className="flex flex-col gap-1">
              <Link
                href={g.href}
                className={cx(
                  "flex h-10 items-center gap-3 rounded-lg px-2 text-[15px] font-semibold",
                  headActive(path, g.href) ? "text-text" : "text-text/85 hover:text-text",
                )}
              >
                <span className={cx("flex h-6 w-6 items-center justify-center", headActive(path, g.href) ? "text-text" : "text-muted")}>
                  {Icons[g.icon]}
                </span>
                <span className="flex-1">{g.label}</span>
                {g.href === "/review" && <ReviewBadge status={status} />}
                {g.href === "/" && <NewBadge status={status} />}
              </Link>
              {g.items.map((it) => {
                const on = subActive(path, search, it.href);
                return (
                  <Link
                    key={it.href}
                    href={it.href}
                    className={cx("relative py-1.5 pr-2 pl-[44px] text-sm", on ? "font-semibold text-text" : "text-dim hover:text-text")}
                  >
                    {/* The selected item: a short bar on the left, not a filled pill */}
                    {on && <span className="absolute top-1/2 left-[18px] h-4 w-[3px] -translate-y-1/2 rounded-full bg-text" />}
                    {it.label}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>
      </div>

      {laying && q && (
        <Link href="/queue" className="flex flex-col gap-2 rounded-xl border border-line bg-ground/60 p-3.5">
          <div className="flex items-center justify-between">
            <span className={cx("flex items-center gap-2 text-xs font-medium", q.paused ? "text-stale" : "text-accent")}>
              <span className={cx("h-1.5 w-1.5 rounded-full", q.paused ? "bg-stale" : "bg-accent")} />
              {q.paused ? "Queue paused" : "Laying out"}
            </span>
            <span className="font-mono text-xs text-text">{q.running + q.queued} left</span>
          </div>
          {q.failed > 0 && <span className="text-[11px] text-failed">{q.failed} failed</span>}
        </Link>
      )}

      {!laying && (running || failed) && job && (
        <div className="flex flex-col gap-2.5 rounded-xl border border-line bg-ground/60 p-3.5">
          <div className="flex items-center justify-between">
            <span className={cx("flex items-center gap-2 text-xs font-medium", failed ? "text-failed" : "text-accent")}>
              <span className={cx("h-1.5 w-1.5 rounded-full", failed ? "bg-failed" : "bg-accent")} />
              {failed ? "Sync failed" : "Syncing"}
            </span>
            {running && <span className="font-mono text-xs text-text">{Math.round(job.progress * 100)}%</span>}
          </div>
          {running && <Progress value={job.progress} />}
          <span className="truncate text-[11px] text-muted">{failed ? "See Library for details" : job.message}</span>
        </div>
      )}

      <div className="flex flex-col gap-3">
        <Link
          href="/settings"
          className={cx(
            "flex h-10 items-center gap-3 rounded-lg px-2 text-[15px] font-semibold",
            path.startsWith("/settings") ? "text-text" : "text-text/85 hover:text-text",
          )}
        >
          <span className={cx("flex h-6 w-6 items-center justify-center", path.startsWith("/settings") ? "text-text" : "text-muted")}>
            {Icons.settings}
          </span>
          Settings
        </Link>
        <div className="flex gap-4 px-2 text-[11px] text-subtle">
          <Link href="/settings/about" className="hover:text-text">
            About FrameTxt
          </Link>
          <button className="hover:text-text" onClick={signOut}>
            Sign out
          </button>
        </div>
      </div>
    </aside>
  );
}

/** Library: episodes of laid-out shows waiting for a card, and new shows (Review's New episodes bar). */
function NewBadge({ status, small }: { status: Status | null; small?: boolean }) {
  const ne = status?.new_episodes;
  const n = (ne?.episodes ?? 0) + (ne?.new_shows ?? 0);
  if (!ne || !n) return null;
  const parts = [
    ne.episodes ? `${ne.episodes} new ${ne.episodes === 1 ? "episode" : "episodes"} to lay out` : "",
    ne.new_shows ? `${ne.new_shows} new ${ne.new_shows === 1 ? "show" : "shows"}` : "",
  ].filter(Boolean);
  return (
    <span
      title={parts.join(", ")}
      className={cx(
        "rounded-full font-bold text-text ring-1 ring-text/70 ring-inset",
        small ? "min-w-[18px] bg-ground px-1.5 text-center text-[10px] leading-[16px]" : "px-2 py-0.5 text-[12px] leading-4",
      )}
    >
      {n > 999 ? "999+" : n}
    </span>
  );
}

function ReviewBadge({ status, small }: { status: Status | null; small?: boolean }) {
  const review = status?.review_count ?? 0;
  const ready = status?.ready_to_send ?? 0;
  const n = review || ready;
  if (!n) return null;
  return (
    <span
      title={
        review
          ? `${review} ${review === 1 ? "card is" : "cards are"} waiting for you`
          : `${ready} approved ${ready === 1 ? "card is" : "cards are"} waiting to be sent to ${server().label}`
      }
      className={cx(
        "rounded-full font-bold text-ground",
        small ? "min-w-[18px] px-1.5 text-center text-[10px] leading-[16px]" : "px-2 py-0.5 text-[12px] leading-4",
        review ? "bg-text" : "bg-approved",
      )}
    >
      {n > 999 ? "999+" : n}
    </span>
  );
}

// -- Tablet and phone ---------------------------------------------------------------------

type Tab = { href: string; label: string; icon: keyof typeof Icons; on: (path: string) => boolean };

const TABS: Tab[] = [
  { href: "/", label: "Library", icon: "library", on: inLibrary },
  { href: "/review", label: "Review", icon: "review", on: (p) => p.startsWith("/review") || p.startsWith("/queue") || p.startsWith("/cards/") },
  { href: "/history", label: "History", icon: "history", on: (p) => p.startsWith("/history") },
  { href: "/settings", label: "Settings", icon: "settings", on: (p) => p.startsWith("/settings") },
];

/** What runs in the background (a sync, or cards being laid out), short enough for the rail and the tab bar. */
function activity(status: Status | null): { text: string; detail: string; tone: string; href: string } | null {
  const job = status?.sync;
  const q = status?.queue;
  const syncing = job && (job.status === "running" || job.status === "queued");
  if (q && !syncing && q.running + q.queued > 0) {
    return {
      text: q.paused ? "Queue paused" : "Laying out",
      detail: `${fmt(q.running + q.queued)} left${q.failed ? ` · ${fmt(q.failed)} failed` : ""}`,
      tone: q.paused ? "var(--color-stale)" : "var(--color-accent)",
      href: "/queue",
    };
  }
  if (syncing && job) return { text: "Syncing", detail: `${Math.round(job.progress * 100)}%`, tone: "var(--color-accent)", href: "/" };
  if (job?.status === "failed") return { text: "Sync failed", detail: "See Library", tone: "var(--color-failed)", href: "/" };
  return null;
}

/** Tablet: a narrow rail of icons in place of the sidebar. */
export function Rail({ path, status }: { path: string; status: Status | null }) {
  const act = activity(status);
  return (
    <aside className="sticky top-0 hidden h-view w-[76px] shrink-0 flex-col items-center gap-6 border-r border-line pt-6 pb-5 md:flex xl:hidden">
      <Link href="/" aria-label="FrameTxt" className="pb-2">
        <LogoMark size={26} />
      </Link>
      <nav className="flex flex-1 flex-col items-center gap-2">
        {TABS.slice(0, 3).map((t) => (
          <RailItem key={t.href} tab={t} on={t.on(path)} badge={t.href === "/review" ? <ReviewBadge status={status} small /> : t.href === "/" ? <NewBadge status={status} small /> : null} />
        ))}
      </nav>
      {act && (
        <Link href={act.href} title={`${act.text} · ${act.detail}`} className="flex flex-col items-center gap-1 px-1 text-center">
          <span className="h-2 w-2 rounded-full" style={{ background: act.tone }} />
          <span className="text-[10px] leading-3 text-muted">{act.text}</span>
        </Link>
      )}
      <RailItem tab={TABS[3]} on={TABS[3].on(path)} />
    </aside>
  );
}

function RailItem({ tab, on, badge }: { tab: Tab; on: boolean; badge?: ReactNode }) {
  return (
    <Link
      href={tab.href}
      className={cx("relative flex w-[62px] flex-col items-center gap-1 rounded-xl py-2", on ? "bg-raised text-text" : "text-muted hover:text-text")}
    >
      <span className="flex h-6 w-6 items-center justify-center [&>svg]:h-5 [&>svg]:w-5">{Icons[tab.icon]}</span>
      <span className="text-[11px] font-semibold">{tab.label}</span>
      {badge && <span className="absolute top-0.5 right-1">{badge}</span>}
    </Link>
  );
}

/** Phone: tabs along the bottom, with what runs in the background just above them. */
export function TabBar({ path, status }: { path: string; status: Status | null }) {
  const act = activity(status);
  // Its height, for bars that sit just above it (the card editor's Approve) and the page's bottom padding.
  const busy = !!act;
  useEffect(() => {
    document.documentElement.style.setProperty("--tabbar", busy ? "93px" : "61px");
  }, [busy]);
  return (
    <nav className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-ground/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden">
      {act && (
        <Link href={act.href} className="flex h-8 items-center gap-2 border-b border-line px-4 text-xs">
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: act.tone }} />
          <span className="font-medium text-text">{act.text}</span>
          <span className="ml-auto font-mono text-muted">{act.detail}</span>
        </Link>
      )}
      <div className="flex h-[60px]">
        {TABS.map((t) => {
          const on = t.on(path);
          return (
            <Link key={t.href} href={t.href} className={cx("relative flex flex-1 flex-col items-center justify-center gap-1", on ? "text-text" : "text-muted")}>
              <span className="flex h-6 w-6 items-center justify-center [&>svg]:h-5 [&>svg]:w-5">{Icons[t.icon]}</span>
              <span className={cx("text-[11px]", on ? "font-bold" : "font-medium")}>{t.label}</span>
              {t.href === "/review" && (
                <span className="absolute top-1.5 left-1/2 ml-2">
                  <ReviewBadge status={status} small />
                </span>
              )}
              {t.href === "/" && (
                <span className="absolute top-1.5 left-1/2 ml-2">
                  <NewBadge status={status} small />
                </span>
              )}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
