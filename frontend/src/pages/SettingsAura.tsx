import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, fmt, timeAgo, type AuraSettings, type AuraTest } from "../api";
import { InfoIcon } from "../artist";
import { server } from "../server";
import { Banner, Button, cx, PageHeader, Spinner, Toggle } from "../ui";
import { ModeRow } from "./SettingsKometa";

/** Settings → AURA: artists' title cards come first and FrameTxt fills the gaps. Designs: Paper, "25 AURA artist cards", A. */

const box = "rounded-[14px] bg-surface";
const input = "min-w-0 w-full rounded-[10px] bg-ground px-3 py-2.5 font-mono text-[13px] text-text outline-none placeholder:text-subtle focus:ring-1 focus:ring-text";
const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export function AuraSettingsPage({ onChanged }: { onChanged: () => Promise<void> }) {
  const [st, setSt] = useState<AuraSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [settingUp, setSettingUp] = useState(false); // turned on with no connection saved yet
  const [url, setUrl] = useState("");
  const [key, setKey] = useState<string | null>(null); // null: keep the saved one
  const [busy, setBusy] = useState<"" | "test" | "save" | "check">("");
  const [test, setTest] = useState<AuraTest | null>(null);
  const [how, setHow] = useState(false);
  const alive = useRef(true);

  const take = useCallback((s: AuraSettings) => {
    setSt(s);
    setUrl(s.url);
    setKey(s.has_key ? null : "");
  }, []);

  useEffect(() => {
    alive.current = true;
    api.get<AuraSettings>("/api/aura").then(take, (e) => setError(message(e, "Couldn't load these settings.")));
    return () => {
      alive.current = false;
    };
  }, [take]);

  // While AURA is being read, or a sync looks at the other servers, look again until the numbers are in.
  const checking = !!st?.checking;
  const looking = checking || !!st?.progress;
  useEffect(() => {
    if (!looking) return;
    const t = window.setInterval(() => {
      api.get<AuraSettings>("/api/aura").then(
        (s) => {
          if (!alive.current) return;
          setSt(s);
          if (!s.checking && !s.progress) void onChanged();
        },
        () => undefined,
      );
    }, 1500);
    return () => window.clearInterval(t);
  }, [looking, onChanged]);

  const put = async (patch: Partial<AuraSettings>, connection?: { url: string; key: string | null }) => {
    if (!st) return false;
    const before = st;
    const next = { ...st, ...patch };
    if (!connection) setSt(next); // shown at once; a refused change is put back
    setError(null);
    try {
      const saved = await api.put<AuraSettings>("/api/aura", {
        on: next.on,
        url: connection?.url ?? st.url,
        key: connection?.key ?? null,
        mode: next.mode,
        wait_days: next.wait_days,
        suggest_style: next.suggest_style,
      });
      if (connection) take(saved);
      else setSt(saved);
      setTest(null);
      void onChanged();
      return true;
    } catch (e) {
      setSt(before);
      setError(message(e, "Couldn't save that."));
      return false;
    }
  };

  const toggle = async (on: boolean) => {
    if (!st) return;
    if (!on) {
      setSettingUp(false);
      if (st.on) await put({ on: false });
    } else if (st.url && st.has_key) {
      if (!(await put({ on: true }))) setSettingUp(true); // it didn't answer: the address and key can be changed
    } else setSettingUp(true);
  };

  // The saved key only goes to the address it was saved for: another one needs it typed again.
  const sameUrl = (typed: string) => typed.trim().replace(/\/+$/, "") === st?.url;
  const typeUrl = (typed: string) => {
    setUrl(typed);
    setTest(null);
    if (st?.has_key && !key) setKey(sameUrl(typed) ? null : "");
  };

  const connect = async () => {
    setBusy("save");
    if (await put({ on: true }, { url, key })) setSettingUp(false);
    setBusy("");
  };

  const tryIt = async () => {
    setBusy("test");
    setError(null);
    try {
      setTest(await api.post<AuraTest>("/api/aura/test", { url, key }));
    } catch (e) {
      setTest(null);
      setError(message(e, "Couldn't test the connection."));
    }
    setBusy("");
  };

  const check = async () => {
    setBusy("check");
    setError(null);
    try {
      setSt(await api.post<AuraSettings>("/api/aura/check"));
    } catch (e) {
      setError(message(e, "Couldn't check AURA."));
    }
    setBusy("");
  };

  const header = (
    <div className="flex flex-col items-start gap-2.5">
      <PageHeader title="AURA" subtitle="Artists' title cards from AURA come first. FrameTxt fills in the episodes they haven't made yet." />
      <button type="button" onClick={() => setHow(true)} className="flex items-center gap-1.5 text-[13px] font-bold text-text hover:underline">
        <InfoIcon /> How it works
      </button>
      {how && <HowItWorks onClose={() => setHow(false)} />}
    </div>
  );

  if (!st)
    return (
      <>
        {header}
        {error ? <Banner tone="error" title={error} /> : <Spinner className="text-muted" />}
      </>
    );

  const on = st.on || settingUp;
  const changed = url.trim() !== st.url || (key !== null && key.trim() !== "");
  const connecting = settingUp || changed;
  const problem = test ? (test.ok ? null : test.error) : (st.last?.error ?? null);
  const version = test?.ok ? test.version : st.last?.version;

  return (
    <>
      {header}
      {error && <Banner tone="error" title={error} />}
      <div className="flex flex-col gap-2.5">
        <div className={cx(box, "flex items-center gap-4 p-[18px]")}>
          <Words title="Use artist cards from AURA">Off: FrameTxt ignores AURA and lays out every episode, as it does today.</Words>
          <Toggle checked={on} onChange={(v) => void toggle(v)} label="Use artist cards from AURA" />
        </div>

        {on && (
          <form
            className={cx(box, "flex flex-col gap-3.5 p-[18px]")}
            onSubmit={(e) => {
              e.preventDefault();
              if (connecting) void connect();
            }}
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className={cx("h-[7px] w-[7px] shrink-0 rounded-full", problem ? "bg-failed" : settingUp && !test?.ok ? "bg-queued" : "bg-approved")} />
              <span className="text-[15px] font-bold">
                {problem ? "Can't read AURA" : test?.ok ? "It works" : settingUp ? "Not connected yet" : "Connected"}
              </span>
              <span className="text-[13px] text-muted">
                {[version ? `aura ${version}` : null, !settingUp && st.last?.ok_at ? `checked ${timeAgo(st.last.ok_at)}` : null].filter(Boolean).join(" · ")}
              </span>
              <button type="button" onClick={tryIt} disabled={!!busy} className="ml-auto flex items-center gap-2 text-[13px] font-bold hover:underline disabled:opacity-60">
                {busy === "test" && <Spinner />} Test connection
              </button>
            </div>
            {problem && <p className="text-[13px] text-failed">{problem}</p>}
            <div className="grid gap-3 md:grid-cols-2">
              <label className="flex flex-col gap-1.5">
                <span className="text-[13px] text-muted">Address</span>
                <input value={url} onChange={(e) => typeUrl(e.target.value)} placeholder="http://192.168.1.20:3000" className={input} spellCheck={false} inputMode="url" />
              </label>
              <label className="flex flex-col gap-1.5">
                <span className="text-[13px] text-muted">API key</span>
                {key === null ? (
                  <span className="flex items-center gap-3 rounded-[10px] bg-ground px-3 py-2.5 font-mono text-[13px]">
                    <span className="flex-1" aria-label="Saved">••••••••••••</span>
                    <button type="button" onClick={() => setKey("")} className="font-sans font-bold hover:underline">
                      Change
                    </button>
                  </span>
                ) : (
                  <input
                    type="password"
                    autoComplete="off"
                    value={key}
                    onChange={(e) => (setKey(e.target.value), setTest(null))}
                    placeholder={st.has_key ? (sameUrl(url) ? "New key" : "Type the key again for this address") : "From AURA's settings"}
                    className={input}
                  />
                )}
              </label>
            </div>
            <p className="text-[13px] leading-[18px] text-muted">
              Already use a key for Sonarr? Use the same one. AURA has one key, and making a new one stops the old one working.
            </p>
            {connecting && (
              <div className="flex gap-2">
                <Button type="submit" variant="primary" busy={busy === "save"} disabled={!url.trim() || key?.trim() === ""}>
                  {settingUp ? "Connect" : "Save"}
                </Button>
                {!settingUp && (
                  <Button type="button" variant="ghost" onClick={() => (take(st), setTest(null))}>
                    Cancel
                  </Button>
                )}
              </div>
            )}
          </form>
        )}

        {st.on && (
          <div className={cx(box, "flex flex-col gap-3 p-[18px]")}>
            <div className="flex items-center justify-between gap-3">
              <span className="label-caps">In your library now</span>
              <button type="button" onClick={check} disabled={checking || !!busy} className="flex items-center gap-2 text-[13px] font-bold hover:underline disabled:opacity-60">
                {(checking || busy === "check") && <Spinner />} {checking ? "Checking AURA…" : "Check AURA now"}
              </button>
            </div>
            {st.progress && <p className="text-[13px] text-muted">{st.progress}</p>}
            <div className="grid grid-cols-3 gap-3">
              <Stat n={st.counts?.artist} color="text-artist" label="episodes with an artist card" />
              <Stat n={st.counts?.frametxt} color="text-approved" label="gaps filled by FrameTxt" />
              <Stat n={st.counts?.missing} color="text-stale" label="still missing a card" />
            </div>
          </div>
        )}
      </div>

      {st.on && (
        <>
          <div className={cx(box, "flex flex-col px-1.5 pb-1.5")} role="radiogroup" aria-label="When an artist has made a card">
            <span className="label-caps px-3 pt-3.5 pb-2.5">When an artist has made a card</span>
            <ModeRow selected={st.mode === "wins"} onPick={() => st.mode !== "wins" && void put({ mode: "wins" })} title="The artist's card wins" tag="Recommended">
              FrameTxt leaves the episode alone. If the artist makes a card later, it takes over from FrameTxt's and stays out of Review.
            </ModeRow>
            <ModeRow selected={st.mode === "ask"} onPick={() => st.mode !== "ask" && void put({ mode: "ask" })} title="Ask me each time">
              When a new artist card replaces FrameTxt's, the episode goes to Review so you can pick one.
            </ModeRow>
          </div>

          <div className={cx(box, "flex flex-col")}>
            <span className="label-caps px-[18px] pt-3.5">When an episode has no artist card</span>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b border-line px-[18px] py-3.5">
              <Words title="Give the artist time first">Only for shows with an AURA set. Others are laid out straight away.</Words>
              <div className="flex rounded-full bg-ground p-1" role="radiogroup" aria-label="Give the artist time first">
                {st.waits.map((d) => (
                  <button
                    key={d}
                    type="button"
                    role="radio"
                    aria-checked={st.wait_days === d}
                    onClick={() => st.wait_days !== d && void put({ wait_days: d })}
                    className={cx("rounded-full px-3 py-1.5 text-[13px] whitespace-nowrap", st.wait_days === d ? "bg-text font-bold text-ground" : "font-medium text-soft hover:text-text")}
                  >
                    {d === 0 ? "No wait" : `${d} days`}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-4 px-[18px] py-3.5">
              <Words title="Suggest the artist's style">Offer a title style close to the artist's cards, so filled-in episodes blend in.</Words>
              <Toggle checked={st.suggest_style} onChange={(v) => void put({ suggest_style: v })} label="Suggest the artist's style" />
            </div>
          </div>

          <div className="flex items-start gap-3 rounded-[14px] border border-line px-4 py-3.5 text-muted">
            <InfoIcon className="mt-0.5" />
            <p className="flex-1 text-[13px] leading-[19px] text-soft">
              FrameTxt only reads from AURA and never changes anything there. For new artist cards to arrive by themselves, turn on Auto
              Download for the set in AURA.
            </p>
          </div>
        </>
      )}
    </>
  );
}

function Words({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex min-w-[200px] flex-1 flex-col gap-0.5">
      <span className="text-[15px] leading-5 font-bold">{title}</span>
      <span className="text-[13px] leading-[18px] text-muted">{children}</span>
    </div>
  );
}

function Stat({ n, color, label }: { n: number | undefined; color: string; label: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className={cx("text-[26px] leading-[30px] font-extrabold tracking-tight", color)}>{n == null ? "–" : fmt(n)}</span>
      <span className="text-xs text-muted">{label}</span>
    </div>
  );
}

function HowItWorks({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const s = server().label;
  const steps = [
    ["AURA puts artists' cards on your server", `You pick a set in AURA, and it sends the title cards to ${s}. FrameTxt has no part in that.`],
    ["FrameTxt sees which episodes have one", `After each sync it reads AURA's list and checks that ${s} really shows the card. Those episodes are left alone.`],
    ["FrameTxt fills the gaps", "Episodes the artist hasn't made are laid out by FrameTxt, after the wait you pick here."],
    ["The artist catches up", "When their card arrives it takes over. FrameTxt's card is kept, and you can go back to it from the episode's page."],
  ];
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/75 md:items-center md:p-6" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="aura-how-title"
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-view-92 w-full flex-col gap-5 overflow-y-auto rounded-t-[20px] bg-surface px-5 pt-6 pb-[calc(1.5rem+env(safe-area-inset-bottom))] md:max-w-[560px] md:rounded-[20px] md:px-8 md:py-8"
      >
        <h2 id="aura-how-title" className="font-display text-2xl leading-7 font-extrabold tracking-tight">
          How FrameTxt and AURA share the work
        </h2>
        <ol className="flex flex-col gap-4">
          {steps.map(([title, text], i) => (
            <li key={title} className="flex gap-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-raised text-xs font-bold">{i + 1}</span>
              <span className="flex flex-col gap-0.5">
                <span className="text-[15px] font-bold">{title}</span>
                <span className="text-[13px] leading-[18px] text-muted">{text}</span>
              </span>
            </li>
          ))}
        </ol>
        <p className="text-[13px] leading-[18px] text-muted">If a show's episodes are numbered differently in AURA (some anime and specials), turn AURA off for it on the show's page.</p>
        <Button variant="primary" onClick={onClose} className="self-end" autoFocus>
          Got it
        </Button>
      </div>
    </div>
  );
}
