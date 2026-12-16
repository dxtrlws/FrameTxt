// Settings → Health: is everything FrameTxt needs working (backend: health.py)? Design: Paper, page
// "12 System pages", frame "Health · one thing needs a look".
import { useEffect, useState } from "react";
import { api, ApiError, timeAgo } from "../api";
import { Link } from "../router";
import { Banner, Button, cx, PageHeader, Spinner } from "../ui";

export type HealthState = "ok" | "warning" | "problem" | "off";
type Item = {
  key: string;
  group: "connections" | "server";
  name: string;
  state: HealthState;
  text: string;
  title: string | null;
  body: string | null;
  fix: { label: string; page: string } | null;
};
type Report = { checked_at: string; state: "ok" | "warning" | "problem"; issues: number; top: Item | null; items: Item[] };

export const HEALTH_COLOR: Record<HealthState, string> = {
  ok: "var(--color-approved)",
  warning: "var(--color-stale)",
  problem: "var(--color-failed)",
  off: "var(--color-subtle)",
};

const GROUPS: { key: Item["group"]; label: string }[] = [
  { key: "connections", label: "Connections" },
  { key: "server", label: "This server" },
];

export function HealthDot({ state, className }: { state: HealthState; className?: string }) {
  return <span aria-hidden className={cx("h-2 w-2 shrink-0 rounded-full", className)} style={{ background: HEALTH_COLOR[state] }} />;
}

function Problem({ item, more }: { item: Item; more: number }) {
  const color = HEALTH_COLOR[item.state];
  return (
    <section
      role="alert"
      className="flex gap-4 rounded-2xl p-5"
      style={{ background: `color-mix(in srgb, ${color} 9%, var(--color-surface))`, border: `1px solid color-mix(in srgb, ${color} 35%, transparent)` }}
    >
      <HealthDot state={item.state} className="mt-[9px] h-2.5! w-2.5!" />
      <div className="flex min-w-0 flex-col gap-1.5">
        <h2 className="text-[19px] leading-[26px] font-bold tracking-[-0.01em]">{item.title ?? item.text}</h2>
        {item.body && <p className="text-sm leading-[21px] text-[#c9c9ce]">{item.body}</p>}
        {(item.fix || more > 0) && (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-1 pt-1.5 text-[13px] font-semibold">
            {item.fix && (
              <Link href={`/settings/${item.fix.page}`} style={{ color }} className="hover:underline">
                {item.fix.label}
              </Link>
            )}
            {more > 0 && <span className="font-normal text-muted">{more === 1 ? "1 more thing needs a look below." : `${more} more things need a look below.`}</span>}
          </div>
        )}
      </div>
    </section>
  );
}

export function HealthSettings({ onChanged }: { onChanged: () => Promise<void> }) {
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [, tick] = useState(0);

  useEffect(() => {
    api.get<Report>("/api/health/report").then(
      (r) => {
        setReport(r);
        onChanged(); // the first check may have been made just now: the sidebar dot
      },
      (e) => setError(e instanceof ApiError ? e.message : "Couldn't check."),
    );
    const t = window.setInterval(() => tick((n) => n + 1), 30_000); // keep "Checked … ago" fresh
    return () => window.clearInterval(t);
  }, []);

  const again = async () => {
    setBusy(true);
    setError(null);
    try {
      setReport(await api.post<Report>("/api/health/check"));
      onChanged(); // the dot next to Health in the sidebar
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't check.");
    }
    setBusy(false);
  };

  return (
    <>
      <PageHeader
        title="Health"
        actions={
          <div className="flex items-center gap-4">
            {report && <span className="text-[13px] text-muted">Checked {timeAgo(report.checked_at)}</span>}
            <Button onClick={again} busy={busy} className="py-2! text-[13px]!">
              Check again
            </Button>
          </div>
        }
      />
      {error && <Banner tone="error" title={error} />}
      {!report ? (
        !error && (
          <div className="flex items-center gap-3 text-sm text-muted">
            <Spinner /> Checking your media server, TMDB and this server…
          </div>
        )
      ) : (
        <>
          {report.top ? (
            <Problem item={report.top} more={report.issues - 1} />
          ) : (
            <div className="flex items-center gap-3 px-1 text-[15px]">
              <HealthDot state="ok" className="h-2.5! w-2.5!" />
              Everything is working.
            </div>
          )}
          {GROUPS.map((g) => {
            const items = report.items.filter((i) => i.group === g.key);
            if (!items.length) return null;
            return (
              <section key={g.key} className="flex flex-col rounded-2xl bg-surface p-5">
                <span className="label-caps pb-3">{g.label}</span>
                {items.map((i) => (
                  <div key={i.key} className="flex flex-col gap-0.5 border-t border-line py-3 sm:flex-row sm:items-baseline sm:gap-4">
                    <span className="flex items-center gap-3 sm:w-[200px] sm:shrink-0">
                      <HealthDot state={i.state} />
                      <span className="text-[15px] font-semibold">{i.name}</span>
                    </span>
                    <span
                      className={cx("min-w-0 pl-5 text-sm sm:pl-0", i.state === "ok" || i.state === "off" ? "text-muted" : "")}
                      style={i.state === "warning" || i.state === "problem" ? { color: HEALTH_COLOR[i.state] } : undefined}
                    >
                      {i.text}
                      {i.fix && i.key !== report.top?.key && (i.state === "warning" || i.state === "problem") && (
                        <>
                          {" · "}
                          <Link href={`/settings/${i.fix.page}`} className="font-semibold text-text hover:underline">
                            {i.fix.label}
                          </Link>
                        </>
                      )}
                    </span>
                  </div>
                ))}
              </section>
            );
          })}
        </>
      )}
    </>
  );
}
