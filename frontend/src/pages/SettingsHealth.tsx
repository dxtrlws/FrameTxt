// Settings → Health and logs, as two tabs: is everything FrameTxt needs working (backend: health.py), and the app log
// (Logs.tsx, at /settings/health/logs).
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, timeAgo } from "../api";
import { buttonVariants } from "../components/ui/button";
import { Link, navigate, usePath } from "../router";
import { Banner, Button, cx, Spinner, TabHeader } from "../ui";
import { Logs } from "./Logs";
import { Block, Section } from "./SettingsParts";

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

type Tab = "health" | "logs";

export function HealthAndLogs({ onChanged }: { onChanged: () => Promise<void> }) {
  const [corner, setCorner] = useState<HTMLElement | null>(null);
  const tab: Tab = usePath().split("/")[3] === "logs" ? "logs" : "health";
  return (
    <>
      <TabHeader<Tab>
        title="Health and logs"
        tab={tab}
        tabs={[
          { value: "health", label: "Health" },
          { value: "logs", label: "Logs" },
        ]}
        onTab={(to) => navigate(to === "logs" ? "/settings/health/logs" : "/settings/health")}
        setCorner={setCorner}
      />
      {tab === "logs" ? <Logs corner={corner} /> : <Health corner={corner} onChanged={onChanged} />}
    </>
  );
}

function TopProblem({ item, more }: { item: Item; more: number }) {
  const color = HEALTH_COLOR[item.state];
  return (
    <section
      role="alert"
      className="flex flex-wrap items-start gap-x-4 gap-y-3 rounded-xl border px-4 py-4.5 @lg:px-5"
      style={{ background: `color-mix(in srgb, ${color} 9%, var(--color-surface))`, borderColor: `color-mix(in srgb, ${color} 45%, transparent)` }}
    >
      <HealthDot state={item.state} className="mt-[7px]" />
      <div className="flex min-w-0 flex-1 basis-60 flex-col gap-1">
        <h2 className="text-base leading-[22px] font-semibold">{item.title ?? item.text}</h2>
        {item.body && <p className="text-sm leading-[21px] text-soft">{item.body}</p>}
        {more > 0 && <span className="text-[13px] text-muted">{more === 1 ? "1 more thing needs a look below." : `${more} more things need a look below.`}</span>}
      </div>
      {item.fix && (
        <Link href={`/settings/${item.fix.page}`} className={buttonVariants()}>
          {item.fix.label}
        </Link>
      )}
    </section>
  );
}

function Health({ corner, onChanged }: { corner: HTMLElement | null; onChanged: () => Promise<void> }) {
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
      {corner &&
        createPortal(
          <div className="flex items-center gap-4">
            {report && <span className="text-[13px] text-muted">Checked {timeAgo(report.checked_at)}</span>}
            <Button type="button" onClick={again} busy={busy}>
              Check again
            </Button>
          </div>,
          corner,
        )}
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
            <TopProblem item={report.top} more={report.issues - 1} />
          ) : (
            <div className="flex items-center gap-3 px-0.5 text-sm">
              <HealthDot state="ok" />
              Everything is working.
            </div>
          )}
          {GROUPS.map((g) => {
            const items = report.items.filter((i) => i.group === g.key);
            if (!items.length) return null;
            return (
              <Section key={g.key} title={g.label}>
                {items.map((i) => {
                  const bad = i.state === "warning" || i.state === "problem";
                  return (
                    <Block key={i.key} className="flex flex-col gap-0.5 text-sm leading-5 @lg:flex-row @lg:items-baseline @lg:gap-4">
                      <span className="flex items-center gap-4 @lg:w-[204px] @lg:shrink-0">
                        <HealthDot state={i.state} />
                        <span className="font-semibold">{i.name}</span>
                      </span>
                      <span className={cx("min-w-0 pl-6 [overflow-wrap:anywhere] @lg:pl-0", !bad && "text-muted")} style={bad ? { color: HEALTH_COLOR[i.state] } : undefined}>
                        {i.text}
                        {bad && i.fix && i.key !== report.top?.key && (
                          <>
                            {" · "}
                            <Link href={`/settings/${i.fix.page}`} className="font-semibold text-text hover:underline">
                              {i.fix.label}
                            </Link>
                          </>
                        )}
                      </span>
                    </Block>
                  );
                })}
              </Section>
            );
          })}
        </>
      )}
    </>
  );
}
