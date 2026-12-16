// Settings → Schedules: when the sync and the daily backup run, and the daily update check.
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { Link } from "../router";
import { server } from "../server";
import { formatClock, formatWhen, zoneName } from "../time";
import { Banner, Button, cx, Toggle } from "../ui";
import { Card } from "./Settings";
import { Row, Segmented } from "./SettingsAppearance";

export type Schedules = {
  zone: string;
  zone_from_server: boolean;
  server: string | null;
  sync: {
    mode: "hours" | "daily" | "off";
    choice: string;
    hours: number;
    at: string;
    from_env: boolean;
    choices: string[];
    env_hours: number;
    next_at: string | null;
    last_at: string | null;
    detail: string | null;
    state: string;
    note: string | null;
  };
  webhook_on: boolean;
  backup: { at: string; next_at: string | null; last_at: string | null; keep: number };
  updates: { on: boolean; locked_off: boolean; checked_at: string | null };
};

type Change = { sync?: string; sync_at?: string; backup_at?: string };

const CHOICE_LABEL: Record<string, string> = {
  "1": "Every hour",
  "3": "3 hours",
  "6": "6 hours",
  "12": "12 hours",
  daily: "Once a day",
  off: "Off",
};

export function SchedulesSettings() {
  const [data, setData] = useState<Schedules | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await api.get<Schedules>("/api/settings/schedules"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't load the schedules.");
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 30_000); // keeps "next" and "last" current
    return () => window.clearInterval(t);
  }, [load]);

  const save = async (change: Change) => {
    setSaving(true);
    setError(null);
    try {
      setData(await api.put<Schedules>("/api/settings/schedules", change));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save that.");
    } finally {
      setSaving(false);
    }
  };

  if (!data) return error ? <Banner tone="error" title={error} /> : null;

  return (
    <>
      <p className="-mt-1 text-xs text-muted">
        Times are {zoneName(data.zone)} time ·{" "}
        <Link href="/settings/appearance" className="font-semibold text-text hover:underline">
          Change in Appearance
        </Link>
      </p>
      {error && <Banner tone="error" title={error} />}
      <SyncCard data={data} saving={saving} onSave={save} onSynced={load} />
      <Card label="Daily backup">
        <p className="-mt-2 text-xs text-muted">A copy of the database, once a day. The newest {data.backup.keep} are kept.</p>
        <Row first title="Back up at" note={nextAndLast(data.backup.next_at, data.backup.last_at)}>
          <TimePicker label="Back up at" value={data.backup.at} disabled={saving} onPick={(backup_at) => void save({ backup_at })} />
        </Row>
      </Card>
      <UpdatesCard data={data} onChanged={load} />
    </>
  );
}

function nextAndLast(next: string | null, last: string | null, detail?: string | null): string {
  const bits = [];
  if (next) bits.push(`Next ${lower(formatWhen(next))}`);
  bits.push(last ? `last ${lower(formatWhen(last))}` : "never run yet");
  if (detail) bits.push(detail);
  return bits.join(" · ");
}

/** "Today, 4:00 PM" → "today, 4:00 PM"; a plain date stays as it is. */
function lower(s: string): string {
  return /^(Today|Yesterday|Tomorrow)/.test(s) ? s[0].toLowerCase() + s.slice(1) : s;
}

function SyncCard({ data, saving, onSave, onSynced }: { data: Schedules; saving: boolean; onSave: (c: Change) => void; onSynced: () => Promise<void> }) {
  const s = data.sync;
  const who = data.server ?? server().label;
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);

  const options = useMemo(() => {
    const list = s.choices.map((value) => ({ value, label: CHOICE_LABEL[value] ?? value }));
    // FRAMETXT_SYNC_HOURS can be any number of hours: show it as picked until something else is.
    if (!s.choices.includes(s.choice)) list.unshift({ value: s.choice, label: `Every ${s.choice} hours` });
    return list;
  }, [s.choices, s.choice]);

  const syncNow = async () => {
    setSyncing(true);
    setSyncError(null);
    try {
      await api.post("/api/sync");
      await new Promise((r) => window.setTimeout(r, 1500)); // long enough for it to show as running
      await onSynced();
    } catch (e) {
      setSyncError(e instanceof ApiError ? e.message : "Couldn't start a sync.");
    } finally {
      setSyncing(false);
    }
  };

  const status =
    s.state === "running"
      ? "Syncing now"
      : s.note
        ? s.note
        : s.mode === "off"
          ? `Only when you sync${data.webhook_on ? ` or ${who} sends the webhook` : ""}. Last ${s.last_at ? lower(formatWhen(s.last_at)) : "never"}.`
          : nextAndLast(s.next_at, s.last_at, s.state === "failed" ? s.detail ?? "Failed" : s.detail);

  return (
    <Card label={`Sync with ${who}`}>
      <p className="-mt-2 text-xs text-muted">Brings in new episodes, lays them out, and checks the cards you sent.</p>
      {syncError && <Banner tone="error" title={syncError} />}
      <Row first title="How often" note={s.from_env && s.mode !== "off" ? "Set by FRAMETXT_SYNC_HOURS until you pick here." : undefined}>
        <Segmented sans wrap label="How often" options={options} value={s.choice} disabled={saving} onPick={(sync) => void onSave({ sync })} />
      </Row>
      <div className="flex flex-col gap-2.5 border-t border-line pt-3.5 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
        <div className="flex flex-col gap-0.5">
          <span className="text-sm font-semibold">{s.mode === "daily" ? "Sync at" : s.mode === "off" ? "Scheduled sync is off" : `Every ${s.hours === 1 ? "hour" : `${s.hours} hours`}`}</span>
          <span className={cx("text-xs", s.state === "failed" ? "text-failed" : "text-muted")}>{status}</span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button onClick={() => void syncNow()} busy={syncing} disabled={s.state === "running"}>
            Sync now
          </Button>
          {s.mode === "daily" && <TimePicker label="Sync at" value={s.at} disabled={saving} onPick={(sync_at) => void onSave({ sync_at })} />}
        </div>
      </div>
      <p className="flex items-start gap-2.5 border-t border-line pt-3.5 text-xs text-muted">
        <span className={cx("mt-[5px] h-[7px] w-[7px] shrink-0 rounded-full", data.webhook_on ? "bg-approved" : "bg-queued")} />
        {data.webhook_on ? (
          <span>The {who} webhook is on, so new episodes also come in as soon as {who} adds them.</span>
        ) : (
          <span>
            The {who} webhook is off.{" "}
            <Link href="/settings/new-episodes" className="font-semibold text-text hover:underline">
              Turn it on in New episodes
            </Link>{" "}
            to bring them in as soon as {who} adds them.
          </span>
        )}
      </p>
    </Card>
  );
}

/** Every half hour of the day, plus the saved time if it's another one. */
function TimePicker({ label, value, onPick, disabled }: { label: string; value: string; onPick: (v: string) => void; disabled?: boolean }) {
  const times = useMemo(() => {
    const list: string[] = [];
    for (let h = 0; h < 24; h++) for (const m of ["00", "30"]) list.push(`${String(h).padStart(2, "0")}:${m}`);
    if (!list.includes(value)) list.push(value);
    return list.sort();
  }, [value]);
  return (
    <select
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onPick(e.target.value)}
      className="w-36 shrink-0 rounded-full border border-line bg-raised px-3.5 py-2 text-sm text-text outline-none focus:border-edge-strong"
    >
      {times.map((t) => (
        <option key={t} value={t}>
          {formatClock(t)}
        </option>
      ))}
    </select>
  );
}

function UpdatesCard({ data, onChanged }: { data: Schedules; onChanged: () => Promise<void> }) {
  const u = data.updates;
  const toggle = async (on: boolean) => {
    try {
      await api.put("/api/about/update-check", { on });
      await onChanged();
    } catch {
      /* the switch stays as it was */
    }
  };
  const note = u.locked_off
    ? "Turned off by FRAMETXT_UPDATE_CHECK=0."
    : `Once a day. FrameTxt never updates itself.${u.checked_at ? ` Last checked ${lower(formatWhen(u.checked_at))}.` : ""}`;
  return (
    <Card label="Updates">
      <Row first title="Check for a new version" note={note}>
        {!u.locked_off && <Toggle checked={u.on} onChange={(on) => void toggle(on)} label="Check for a new version" />}
      </Row>
    </Card>
  );
}
