import { api, SIGNED_OUT_EVENT, type Status } from "./api";
import { Link } from "./router";
import { cx, Icons, Logo, Progress } from "./ui";

type NavItem = { href: string; label: string; icon: keyof typeof Icons; soon?: boolean };

const NAV: NavItem[] = [
  { href: "/", label: "Library", icon: "library" },
  { href: "/review", label: "Review", icon: "review" },
  { href: "/queue", label: "Queue", icon: "queue" },
  { href: "/history", label: "History", icon: "history" },
  { href: "/fonts", label: "Fonts", icon: "fonts" },
  { href: "/settings", label: "Settings", icon: "settings" },
];

function isActive(path: string, href: string) {
  if (href === "/") return path === "/" || path.startsWith("/shows/") || path.startsWith("/cards/");
  return path.startsWith(href);
}

async function signOut() {
  try {
    await api.post("/api/auth/logout");
  } finally {
    window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  }
}

export function Sidebar({ path, status }: { path: string; status: Status | null }) {
  const job = status?.sync;
  const running = job && (job.status === "running" || job.status === "queued");
  const failed = job?.status === "failed";
  const q = status?.queue;
  const laying = q && !running && q.running + q.queued > 0;

  return (
    <aside className="sticky top-0 flex h-screen w-[232px] shrink-0 flex-col justify-between border-r border-line bg-surface px-4 pt-6 pb-10">
      <div className="flex flex-col gap-7">
        <div className="px-2">
          <Logo size={20} />
        </div>
        <nav className="flex flex-col gap-1">
          {NAV.map((item) =>
            item.soon ? (
              <span
                key={item.href}
                title="Arrives in a later update"
                className="flex cursor-default items-center gap-3 rounded-lg px-2.5 py-2.5 text-sm text-muted/50"
              >
                {Icons[item.icon]}
                <span className="flex-1">{item.label}</span>
                <span className="font-mono text-[10px] tracking-wider uppercase">soon</span>
              </span>
            ) : (
              <Link
                key={item.href}
                href={item.href}
                className={cx(
                  "flex items-center gap-3 rounded-lg px-2.5 py-2.5 text-sm",
                  isActive(path, item.href) ? "bg-raised font-semibold text-text" : "text-muted hover:text-text",
                )}
              >
                {Icons[item.icon]}
                <span className="flex-1">{item.label}</span>
                {item.href === "/review" && !!status?.review_count && (
                  <span
                    title={`${status.review_count} ${status.review_count === 1 ? "card is" : "cards are"} waiting for you`}
                    className="rounded-full bg-review/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-review"
                  >
                    {status.review_count > 999 ? "999+" : status.review_count}
                  </span>
                )}
                {item.href === "/review" && !status?.review_count && !!status?.ready_to_send && (
                  <span
                    title={`${status.ready_to_send} approved ${status.ready_to_send === 1 ? "card is" : "cards are"} waiting to be sent to Plex`}
                    className="rounded-full bg-approved/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-approved"
                  >
                    {status.ready_to_send > 999 ? "999+" : status.ready_to_send}
                  </span>
                )}
              </Link>
            ),
          )}
        </nav>
      </div>

      <div className="absolute bottom-3 left-6 flex gap-4 text-[11px] text-muted/70">
        <Link href="/about" className="hover:text-text">
          About FrameTxt
        </Link>
        <button className="hover:text-text" onClick={signOut}>
          Sign out
        </button>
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
    </aside>
  );
}
