import type { Status } from "./api";
import { Link } from "./router";
import { cx, Icons, Logo, Progress } from "./ui";

type NavItem = { href: string; label: string; icon: keyof typeof Icons; soon?: boolean };

const NAV: NavItem[] = [
  { href: "/", label: "Library", icon: "library" },
  { href: "/review", label: "Review", icon: "review", soon: true },
  { href: "/queue", label: "Queue", icon: "queue", soon: true },
  { href: "/history", label: "History", icon: "history" },
  { href: "/settings", label: "Settings", icon: "settings" },
];

function isActive(path: string, href: string) {
  if (href === "/") return path === "/" || path.startsWith("/shows/");
  return path.startsWith(href);
}

export function Sidebar({ path, status }: { path: string; status: Status | null }) {
  const job = status?.sync;
  const running = job && (job.status === "running" || job.status === "queued");
  const failed = job?.status === "failed";

  return (
    <aside className="sticky top-0 flex h-screen w-[232px] shrink-0 flex-col justify-between border-r border-line bg-surface px-4 py-6">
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
                {item.label}
              </Link>
            ),
          )}
        </nav>
      </div>

      {(running || failed) && job && (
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
