import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api, timeAgo, type AuraSettings, type AuraTest } from "../api";
import { Segmented } from "../components/ui/segmented";
import { server } from "../server";
import { Banner, Button, cx, InfoDialog, PageHeader, Spinner, Toggle } from "../ui";
import { Block, ChoiceRow, Dot, FieldRow, monoInput, Problem, Row, Section, Shown, Stats, textButton, Choices, message } from "./SettingsParts";

/** Settings → AURA: artists' title cards come first and FrameTxt fills the gaps. */

export function AuraSettingsPage({ onChanged }: { onChanged: () => Promise<void> }) {
  const id = useId();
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
    <>
      <PageHeader
        title="AURA"
        subtitle="Artists' title cards from AURA come first. FrameTxt fills in the episodes they haven't made yet."
        actions={
          <Button type="button" onClick={() => setHow(true)}>
            How it works
          </Button>
        }
      />
      {how && <HowItWorks onClose={() => setHow(false)} />}
    </>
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
      <section aria-label="Connection" className="rounded-xl bg-surface [&>:first-child]:border-t-0">
        <Row title="Use artist cards from AURA" note="Off: FrameTxt ignores AURA and lays out every episode.">
          <Toggle checked={on} onChange={(v) => void toggle(v)} label="Use artist cards from AURA" />
        </Row>
        {on && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (connecting) void connect();
            }}
          >
            <Row
              icon={<Dot tone={problem ? "bg-failed" : settingUp && !test?.ok ? "bg-queued" : "bg-approved"} />}
              title={problem ? "Can't read AURA" : test?.ok ? "It works" : settingUp ? "Not connected yet" : "Connected"}
              note={[version ? `aura ${version}` : null, !settingUp && st.last?.ok_at ? `checked ${timeAgo(st.last.ok_at)}` : null].filter(Boolean).join(" · ")}
            >
              <Button type="button" onClick={tryIt} busy={busy === "test"} disabled={!!busy}>
                Test connection
              </Button>
            </Row>
            <Problem text={problem} />
            <FieldRow label="Address" htmlFor={`${id}-url`}>
              <input id={`${id}-url`} value={url} onChange={(e) => typeUrl(e.target.value)} placeholder="http://192.168.1.20:3000" className={monoInput} spellCheck={false} inputMode="url" />
            </FieldRow>
            <FieldRow
              label="API key"
              htmlFor={key === null ? undefined : `${id}-key`}
              hint="Already use a key for Sonarr? Use the same one. AURA has one key, and making a new one stops the old one working."
            >
              {key === null ? (
                <Shown
                  action={
                    <button type="button" onClick={() => setKey("")} className={cx(textButton, "font-sans")}>
                      Replace
                    </button>
                  }
                >
                  <span role="img" aria-label="Saved">
                    ••••••••••••
                  </span>
                </Shown>
              ) : (
                <input
                  id={`${id}-key`}
                  type="password"
                  autoComplete="off"
                  value={key}
                  onChange={(e) => (setKey(e.target.value), setTest(null))}
                  placeholder={st.has_key ? (sameUrl(url) ? "New key" : "Type the key again for this address") : "From AURA's settings"}
                  className={monoInput}
                />
              )}
            </FieldRow>
            {connecting && (
              <Block className="flex justify-end gap-2">
                {!settingUp && (
                  <Button type="button" variant="ghost" onClick={() => (take(st), setTest(null))}>
                    Cancel
                  </Button>
                )}
                <Button type="submit" variant="primary" busy={busy === "save"} disabled={!url.trim() || key?.trim() === ""}>
                  {settingUp ? "Connect" : "Save"}
                </Button>
              </Block>
            )}
          </form>
        )}
      </section>

      {st.on && (
        <>
          <Section
            title="In your library now"
            note={st.progress ?? undefined}
            action={
              <Button type="button" onClick={check} disabled={checking || !!busy} busy={checking || busy === "check"}>
                {checking ? "Checking AURA…" : "Check AURA now"}
              </Button>
            }
          >
            <Stats
              stats={[
                { n: st.counts?.artist, label: "episodes with an artist card", tone: "text-artist" },
                { n: st.counts?.frametxt, label: "gaps filled by FrameTxt", tone: "text-approved" },
                { n: st.counts?.missing, label: "still missing a card", tone: "text-stale" },
              ]}
            />
          </Section>

          <Section title="When an artist has made a card">
            <Choices label="When an artist has made a card">
              <ChoiceRow picked={st.mode === "wins"} onPick={() => void put({ mode: "wins" })} title="The artist's card wins" tag="Recommended">
                FrameTxt leaves the episode alone. If the artist makes a card later, it takes over from FrameTxt's and stays out of Review.
              </ChoiceRow>
              <ChoiceRow picked={st.mode === "ask"} onPick={() => void put({ mode: "ask" })} title="Ask me each time">
                When a new artist card replaces FrameTxt's, the episode goes to Review so you can pick one.
              </ChoiceRow>
            </Choices>
          </Section>

          <Section title="When an episode has no artist card">
            <Row title="Give the artist time first" note="Only for shows with an AURA set. Others are laid out straight away.">
              <Segmented
                label="Give the artist time first"
                value={String(st.wait_days)}
                options={st.waits.map((d) => ({ value: String(d), label: d === 0 ? "No wait" : `${d} days` }))}
                onChange={(d) => void put({ wait_days: Number(d) as AuraSettings["wait_days"] })}
              />
            </Row>
            <Row title="Suggest the artist's style" note="Offer a title style close to the artist's cards, so filled-in episodes blend in.">
              <Toggle checked={st.suggest_style} onChange={(v) => void put({ suggest_style: v })} label="Suggest the artist's style" />
            </Row>
          </Section>

          <p className="px-0.5 text-[13px] leading-[19px] text-muted">
            FrameTxt only reads from AURA and never changes anything there. For new artist cards to arrive by themselves, turn on Auto Download for the set in AURA.
          </p>
        </>
      )}
    </>
  );
}

function HowItWorks({ onClose }: { onClose: () => void }) {
  const s = server().label;
  const steps = [
    ["AURA puts artists' cards on your server", `You pick a set in AURA, and it sends the title cards to ${s}. FrameTxt has no part in that.`],
    ["FrameTxt sees which episodes have one", `After each sync it reads AURA's list and checks that ${s} really shows the card. Those episodes are left alone.`],
    ["FrameTxt fills the gaps", "Episodes the artist hasn't made are laid out by FrameTxt, after the wait you pick here."],
    ["The artist catches up", "When their card arrives it takes over. FrameTxt's card is kept, and you can go back to it from the episode's page."],
  ];
  return (
    <InfoDialog title="How FrameTxt and AURA share the work" onClose={onClose} className="w-[560px]">
      <ol className="flex flex-col gap-4 pb-5">
        {steps.map(([title, text], i) => (
          <li key={title} className="flex gap-3">
            <span aria-hidden className="flex size-6 shrink-0 items-center justify-center rounded-full bg-raised text-xs font-semibold">
              {i + 1}
            </span>
            <span className="flex flex-col gap-0.5">
              <span className="text-sm leading-6 font-semibold">{title}</span>
              <span className="text-[13px] leading-[19px] text-muted">{text}</span>
            </span>
          </li>
        ))}
      </ol>
      <p className="text-[13px] leading-[19px] text-muted">
        If a show's episodes are numbered differently in AURA (some anime and specials), turn AURA off for it on the show's page.
      </p>
    </InfoDialog>
  );
}
