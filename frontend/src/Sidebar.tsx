import { api, SIGNED_OUT_EVENT, type Status } from "./api";
import { Link, useSearch } from "./router";
import { cx, Icons, Logo, Progress } from "./ui";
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
    ],
  },
  {
    href: "/review",
    label: "Review",
    icon: "review",
    items: [
      { href: "/queue", label: "Queue" },
      { href: "/history", label: "History" },
      { href: "/logs", label: "Logs" },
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

async function signOut() {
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
    <aside className="sticky top-0 flex h-screen w-[232px] shrink-0 flex-col gap-5 px-4 pt-6 pb-6">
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
              </Link>
              {g.items.map((it) => {
                const on = subActive(path, search, it.href);
                return (
                  <Link
                    key={it.href}
                    href={it.href}
                    className={cx("relative py-1.5 pr-2 pl-[44px] text-sm", on ? "font-semibold text-text" : "text-[#a8a8ae] hover:text-text")}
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

function ReviewBadge({ status }: { status: Status | null }) {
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
      className={cx("rounded-full px-2 py-0.5 text-[12px] leading-4 font-bold text-ground", review ? "bg-text" : "bg-approved")}
    >
      {n > 999 ? "999+" : n}
    </span>
  );
}
