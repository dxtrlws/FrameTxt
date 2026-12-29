// Settings → New episodes and schedules: what happens to an episode that's just arrived, when the sync, the daily backup and
// the update check run, and the webhook a server tells FrameTxt about new episodes with.
import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { api, timeAgo, type PlacementSettings } from "../api";
import { Checkbox } from "../components/ui/checkbox";
import { Select } from "../components/ui/select";
import { confirm } from "../confirm";
import { Link } from "../router";
import { server } from "../server";
import { formatClock, formatWhen, zoneName } from "../time";
import { Banner, Button, copyText, cx, PageHeader, Spinner, Toggle } from "../ui";
import { Block, ChoiceRow, FieldRow, monoInput, Problem, Row, Section, Shown, textButton, Choices, message } from "./SettingsParts";

type Schedules = {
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

type Mode = "off" | "review" | "send";
type Webhook = {
  kind: string; // the connected server's kind: whose steps to show
  label: string;
  path: string; // where that kind of server sends its calls
  on: boolean;
  code: string;
  base_url: string | null;
  last: { at: string; kind?: string; event: string; about: string; action: "sync" | "ignored" | "off" | "other_server" } | null;
  auto_layout: boolean;
  /** When a new episode arrives: no card, a card for review, or (libraries ticked) straight to the server. */
  mode: Mode;
  libraries: { id: number; title: string; send: boolean }[];
};
type WebhookChange = Partial<{ on: boolean; base_url: string; mode: Mode; send_libraries: number[] }>;

export function NewEpisodesSettings() {
  const [times, setTimes] = useState<Schedules | null>(null);
  const [hook, setHook] = useState<Webhook | null>(null);
  const [timesError, setTimesError] = useState<string | null>(null);
  const [hookError, setHookError] = useState<string | null>(null);
  const missingHook = useRef(true); // the timer asks for it again until it's here

  const loadTimes = useCallback(async () => {
    try {
      setTimes(await api.get<Schedules>("/api/settings/schedules"));
      setTimesError(null);
    } catch (e) {
      setTimesError(message(e, "Couldn't load the schedules."));
    }
  }, []);
  const loadHook = useCallback(async () => {
    try {
      setHook(await api.get<Webhook>("/api/settings/plex-webhook"));
      missingHook.current = false;
      setHookError(null);
    } catch (e) {
      setHookError(message(e, "Couldn't load what happens when a new episode arrives."));
    }
  }, []);
  useEffect(() => {
    void loadTimes();
    void loadHook();
    const t = window.setInterval(() => {
      void loadTimes(); // keeps "next" and "last" current
      if (missingHook.current) void loadHook();
    }, 30_000);
    return () => window.clearInterval(t);
  }, [loadTimes, loadHook]);

  /** Answers why it wasn't saved, or null when it was. */
  const saveHook = async (change: WebhookChange): Promise<string | null> => {
    const before = hook;
    const { mode } = change;
    if (mode) setHook((h) => h && { ...h, mode }); // shown at once, so a quick change of mind counts
    try {
      setHook(await api.put<Webhook>("/api/settings/plex-webhook", change));
      setHookError(null);
      void loadTimes(); // the sync says whether the webhook is on
      return null;
    } catch (e) {
      if (mode) setHook(before);
      return message(e, "Couldn't save that.");
    }
  };

  return (
    <>
      <PageHeader
        title="New episodes and schedules"
        subtitle={
          <>
            What happens by itself, and when.
            {times && (
              <>
                {" "}
                Times are {zoneName(times.zone)} time.{" "}
                <Link href="/settings/appearance#dates" className="font-semibold text-text hover:underline">
                  Change it in Appearance
                </Link>
              </>
            )}
          </>
        }
      />
      {hookError && <Banner tone="error" title={hookError} />}
      {timesError && timesError !== hookError && <Banner tone="error" title={timesError} />}
      {((!times && !timesError) || (!hook && !hookError)) && <Spinner className="text-muted" />}
      {hook && (times || timesError) && <Arrival hook={hook} onSave={saveHook} />}
      {times && (hook || hookError) && (
        <>
          <Sync data={times} onChanged={setTimes} onSynced={loadTimes}>
            {hook && <WebhookRows hook={hook} onSave={saveHook} onChanged={setHook} onLoad={loadHook} />}
          </Sync>
          <EveryDay data={times} onChanged={setTimes} onLoad={loadTimes} />
        </>
      )}
    </>
  );
}

// -- when a new episode arrives -------------------------------------------------------------

/** Of a show you've already laid out: one choice for the sync's layouts and for the libraries that send without review.
 *  Layouts you start yourself always go to Review. */
function Arrival({ hook, onSave }: { hook: Webhook; onSave: (c: WebhookChange) => Promise<string | null> }) {
  const [placement, setPlacement] = useState<PlacementSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<PlacementSettings>("/api/settings/placement").then(setPlacement, () => undefined);
  }, []);
  const them = hook.label;
  const save = async (change: WebhookChange) => setError(await onSave(change));
  const send = async () => {
    if (await confirm({ title: "Send new cards without review?", text: `Each new episode's card goes straight to ${them}. Originals are still backed up.`, action: "Send without review" })) await save({ mode: "send" });
  };
  const sending = hook.libraries.filter((l) => l.send).map((l) => l.id);
  const ai = placement?.shows_using_ai ?? 0;
  return (
    <Section
      title="When a new episode arrives"
      note="Of a show you've already laid out. Episodes without a real title yet wait for it. Layouts you start yourself (Lay out again, Lay out all again, Ask AI) always go to Review."
    >
      <Choices label="When a new episode arrives">
        <ChoiceRow picked={hook.mode === "off"} onPick={() => save({ mode: "off" })} title="Do nothing">
          New episodes get no card until you lay them out. Review lists them under New episodes.
        </ChoiceRow>
        <ChoiceRow picked={hook.mode === "review"} onPick={() => save({ mode: "review" })} title="Lay out and wait for review">
          Each new episode gets a card in its show's style, and waits in Review.
        </ChoiceRow>
        <ChoiceRow picked={hook.mode === "send"} onPick={send} title={`Lay out and send to ${them}`}>
          Each new episode gets a card that goes straight to {them}, without review. Originals are still backed up.
        </ChoiceRow>
      </Choices>
      {hook.mode === "send" && hook.libraries.length > 1 && (
        <Block className="flex flex-col gap-3">
          <span className="text-[13px] text-muted">Send without review for these libraries. The others wait in Review.</span>
          <div className="flex flex-wrap gap-x-6 gap-y-3">
            {hook.libraries.map((l) => (
              <label key={l.id} className="flex cursor-pointer items-center gap-2.5 text-sm">
                <Checkbox checked={l.send} onCheckedChange={(on) => save({ send_libraries: on ? [...sending, l.id] : sending.filter((x) => x !== l.id) })} />
                {l.title}
              </label>
            ))}
          </div>
        </Block>
      )}
      {hook.mode !== "off" && ai > 0 && (
        <Block className="text-[13px] text-stale">
          {ai} {ai === 1 ? "show uses" : "shows use"} AI placement: each new episode of {ai === 1 ? "it" : "them"} sends one request to your AI model
          {placement?.model ? ` (${placement.model})` : ""}.
        </Block>
      )}
      <Problem text={error} />
    </Section>
  );
}

// -- the sync -------------------------------------------------------------------------------

const CHOICE_LABEL: Record<string, string> = {
  "1": "Every hour",
  "3": "Every 3 hours",
  "6": "Every 6 hours",
  "12": "Every 12 hours",
  daily: "Once a day",
  off: "Off",
};

/** "Today, 4:00 PM" → "today, 4:00 PM"; a plain date stays as it is. */
function when(at: string): string {
  const s = formatWhen(at);
  return /^(Today|Yesterday|Tomorrow)/.test(s) ? s[0].toLowerCase() + s.slice(1) : s;
}

function nextAndLast(next: string | null, last: string | null, detail?: string | null): string {
  return [next && `Next ${when(next)}`, last ? `last ${when(last)}` : "never run yet", detail].filter(Boolean).join(" · ");
}

/** Saves a time, and why it didn't when it didn't. */
function useTimes(onChanged: (s: Schedules) => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (change: Change) => {
    setSaving(true);
    setError(null);
    try {
      onChanged(await api.put<Schedules>("/api/settings/schedules", change));
    } catch (e) {
      setError(message(e, "Couldn't save that."));
    }
    setSaving(false);
  };
  return { save, saving, error, setError };
}

function Sync({ data, onChanged, onSynced, children }: { data: Schedules; onChanged: (s: Schedules) => void; onSynced: () => Promise<void>; children: ReactNode }) {
  const s = data.sync;
  const who = data.server ?? server().label;
  const { save, saving, error, setError } = useTimes(onChanged);
  const [syncing, setSyncing] = useState(false);

  const options = useMemo(() => {
    const list = s.choices.map((value) => ({ value, label: CHOICE_LABEL[value] ?? value }));
    // FRAMETXT_SYNC_HOURS can be any number of hours: show it as picked until something else is.
    if (!s.choices.includes(s.choice)) list.unshift({ value: s.choice, label: `Every ${s.choice} hours` });
    return list;
  }, [s.choices, s.choice]);

  const syncNow = async () => {
    setSyncing(true);
    setError(null);
    try {
      await api.post("/api/sync");
      await new Promise((r) => window.setTimeout(r, 1500)); // long enough for it to show as running
      await onSynced();
    } catch (e) {
      setError(message(e, "Couldn't start a sync."));
    }
    setSyncing(false);
  };

  const status =
    s.state === "running"
      ? "Syncing now"
      : s.note
        ? s.note
        : s.mode === "off"
          ? `Only when you sync${data.webhook_on ? ` or ${who} sends the webhook` : ""}. Last ${s.last_at ? when(s.last_at) : "never"}.`
          : nextAndLast(s.next_at, s.last_at, s.state === "failed" ? (s.detail ?? "Failed") : s.detail);

  return (
    <Section id="sync" title={`Sync with ${who}`} note="Brings in new episodes, lays them out, and checks the cards you sent.">
      <Row
        title="How often"
        note={
          <>
            <span className={s.state === "failed" ? "text-failed" : undefined}>{status}</span>
            {s.from_env && s.mode !== "off" && <span className="block">Set by FRAMETXT_SYNC_HOURS until you pick here.</span>}
          </>
        }
      >
        <Select label="How often" value={s.choice} options={options} disabled={saving} onChange={(sync) => sync !== s.choice && void save({ sync })} className="w-40" />
        <Button type="button" onClick={() => void syncNow()} busy={syncing} disabled={s.state === "running"}>
          Sync now
        </Button>
      </Row>
      {s.mode === "daily" && (
        <Row title="Sync at">
          <TimePicker label="Sync at" value={s.at} disabled={saving} onPick={(sync_at) => void save({ sync_at })} />
        </Row>
      )}
      <Problem text={error} />
      {children}
    </Section>
  );
}

/** Every half hour of the day, plus the saved time if it's another one. */
function TimePicker({ label, value, onPick, disabled }: { label: string; value: string; onPick: (v: string) => void; disabled?: boolean }) {
  const times = useMemo(() => {
    const list: string[] = [];
    for (let h = 0; h < 24; h++) for (const m of ["00", "30"]) list.push(`${String(h).padStart(2, "0")}:${m}`);
    if (!list.includes(value)) list.push(value);
    return list.sort().map((t) => ({ value: t, label: formatClock(t) }));
  }, [value]);
  return <Select label={label} value={value} options={times} disabled={disabled} onChange={(t) => t !== value && onPick(t)} align="end" className="w-40" />;
}

// -- the webhook ----------------------------------------------------------------------------

const NEEDS: Record<string, string> = { jellyfin: "Needs the Webhook plugin.", emby: "Uses Emby's Notifications.", tofa: "Uses Tofa's Notifications.", plex: "Needs Plex Pass." };

const LAST_ACTION: Record<string, string> = {
  sync: "sync started; new episodes of laid-out shows get cards",
  ignored: "not about something added, so nothing to do",
  off: "the webhook is off, so nothing happened",
  other_server: "from a server FrameTxt isn't connected to, so nothing to do",
};

/** The address without a login in it only works on this computer. */
const isLocal = (url: string) => /^https?:\/\/(localhost|127\.|\[::1\]|0\.0\.0\.0)/i.test(url);

function WebhookRows({ hook, onSave, onChanged, onLoad }: { hook: Webhook; onSave: (c: WebhookChange) => Promise<string | null>; onChanged: (h: Webhook) => void; onLoad: () => Promise<void> }) {
  const id = useId();
  const saved = hook.base_url ?? window.location.origin;
  const [base, setBase] = useState(saved);
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setBase(saved), [saved]);

  const them = hook.label;
  const address = `${(base || window.location.origin).replace(/\/+$/, "")}${hook.path}?code=${hook.code}`;
  const save = async (change: WebhookChange) => setError(await onSave(change));

  const copy = async () => {
    setCopied((await copyText(address)) ? "yes" : "no");
    window.setTimeout(() => setCopied(null), 2000);
  };
  const newCode = async () => {
    setBusy(true);
    setError(null);
    try {
      onChanged(await api.post<Webhook>("/api/settings/plex-webhook/new-code"));
    } catch (e) {
      setError(message(e, "Couldn't make a new code."));
    }
    setBusy(false);
  };

  return (
    <div id="webhook" className="scroll-mt-6">
      <Row title={`${them} webhook`} note={`${them} tells FrameTxt the moment something is added, so new episodes are here in about a minute instead of at the next sync. ${NEEDS[hook.kind] ?? ""}`}>
        <Toggle label={`${them} webhook`} checked={hook.on} onChange={(on) => save({ on })} />
      </Row>
      <Problem text={error} />
      {hook.on && (
        <>
          <FieldRow
            label="FrameTxt's address"
            htmlFor={`${id}-base`}
            hint={
              isLocal(base || window.location.origin) ? (
                <span className="text-stale">This address only works on this computer. Use the address of the machine FrameTxt runs on, e.g. http://192.168.1.20:8789.</span>
              ) : (
                `One the ${them} server can reach. Usually the address you use to open FrameTxt.`
              )
            }
          >
            <input
              id={`${id}-base`}
              className={monoInput}
              value={base}
              onChange={(e) => setBase(e.target.value)}
              onBlur={() => base !== saved && save({ base_url: base })}
              onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
              placeholder="http://192.168.1.20:8789"
              spellCheck={false}
            />
          </FieldRow>
          <FieldRow
            label="Webhook address"
            hint={address.includes("•••@") ? <span className="text-stale">After pasting, type the login of this address in place of •••.</span> : `Paste this into ${them}.`}
          >
            <Shown
              action={
                <button type="button" onClick={copy} className={cx(textButton, "font-sans")}>
                  <span aria-live="polite">{copied === "yes" ? "Copied" : copied === "no" ? "Couldn't copy" : "Copy"}</span>
                </button>
              }
            >
              {address}
            </Shown>
            <details open={!hook.last} className="text-[13px] leading-[19px] text-muted">
              <summary className="cursor-pointer font-semibold text-text">How to add it in {them}</summary>
              <ol className="flex list-decimal flex-col gap-1 pt-2 pl-5">
                <Steps kind={hook.kind} />
              </ol>
            </details>
          </FieldRow>
          <Row
            title={`Last heard from ${them}`}
            note={
              hook.last
                ? `${timeAgo(hook.last.at)}: ${hook.last.event} · ${hook.last.about || "—"} (${
                    hook.last.action === "sync" && hook.mode === "off"
                      ? "sync started; new episodes aren't laid out, because of the choice above"
                      : (LAST_ACTION[hook.last.action] ?? hook.last.action)
                  })`
                : "Nothing received yet"
            }
          >
            <Button type="button" onClick={onLoad}>
              Check again
            </Button>
          </Row>
          <Row title="Make a new code" note={`If the address got out. The old address stops working, so paste the new one into ${them}.`}>
            <Button type="button" busy={busy} onClick={newCode}>
              New code
            </Button>
          </Row>
        </>
      )}
    </div>
  );
}

const B = ({ children }: { children: ReactNode }) => <span className="text-text">{children}</span>;

function Steps({ kind }: { kind: string }) {
  if (kind === "tofa")
    return (
      <>
        <li>
          In Tofa, open <B>Settings → Notifications</B>, click <B>Add destination</B> and pick <B>Any URL</B>.
        </li>
        <li>
          Paste the address above as the <B>URL</B>.
        </li>
        <li>
          Tick <B>New episodes</B> only, then <B>Save</B>.
        </li>
        <li>Add an episode to Tofa (or wait for one): it shows up below. Tofa may wait a minute or two before calling.</li>
      </>
    );
  if (kind === "emby")
    return (
      <>
        <li>
          In Emby, open <B>Settings → Notifications</B>, click <B>Add Notification</B> and pick <B>Webhooks</B>.
        </li>
        <li>
          Paste the address above as the <B>Url</B>, and leave the request type on <B>application/json</B>.
        </li>
        <li>
          Under Library tick <B>New Media Added</B>, then <B>Save</B>.
        </li>
        <li>Add an episode to Emby (or wait for one): it shows up below.</li>
      </>
    );
  if (kind === "jellyfin")
    return (
      <>
        <li>
          In Jellyfin, open <B>Dashboard → Plugins</B>, install <B>Webhook</B> from the catalog, and restart Jellyfin.
        </li>
        <li>
          Open the Webhook plugin's settings and click <B>Add Generic Destination</B>. Paste the address above as the <B>Webhook Url</B>.
        </li>
        <li>
          Under Notification Type tick <B>Item Added</B>; under Item Type tick <B>Episodes</B>, <B>Season</B> and <B>Series</B>; and tick{" "}
          <B>Send All Properties (ignores template)</B>. Then <B>Save</B>.
        </li>
        <li>Add an episode to Jellyfin (or wait for one): it shows up below.</li>
      </>
    );
  return (
    <>
      <li>
        Open Plex Web, then <B>Settings → Webhooks</B> (under your account).
      </li>
      <li>
        Click <B>Add Webhook</B>, paste the address above, and click <B>Save Changes</B>.
      </li>
      <li>Add an episode to Plex (or wait for one): it shows up below.</li>
    </>
  );
}

// -- every day ------------------------------------------------------------------------------

function EveryDay({ data, onChanged, onLoad }: { data: Schedules; onChanged: (s: Schedules) => void; onLoad: () => Promise<void> }) {
  const { save, saving, error, setError } = useTimes(onChanged);
  const u = data.updates;
  const check = async (on: boolean) => {
    setError(null);
    try {
      await api.put("/api/about/update-check", { on });
      await onLoad();
    } catch (e) {
      setError(message(e, "Couldn't save that."));
    }
  };
  return (
    <Section id="every-day" title="Every day">
      <Row title="Back up the database" note={`The newest ${data.backup.keep} are kept. ${nextAndLast(data.backup.next_at, data.backup.last_at)}`}>
        <TimePicker label="Back up at" value={data.backup.at} disabled={saving} onPick={(backup_at) => void save({ backup_at })} />
      </Row>
      <Row
        title="Check for a new version"
        note={u.locked_off ? "Turned off by FRAMETXT_UPDATE_CHECK=0." : `FrameTxt only looks. It never updates itself.${u.checked_at ? ` Last checked ${when(u.checked_at)}.` : ""}`}
      >
        {!u.locked_off && <Toggle checked={u.on} onChange={(on) => void check(on)} label="Check for a new version" />}
      </Row>
      <Problem text={error} />
    </Section>
  );
}
