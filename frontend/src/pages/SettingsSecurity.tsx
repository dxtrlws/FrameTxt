// Settings → Sign-in and security: the password, single sign-on, who gets in without signing in, and who is and was signed in.
import { Monitor, Smartphone, Tablet } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, timeAgo, type SignedInBrowser, type SignedInWith } from "../api";
import { formatDate, formatWhen } from "../time";
import { Banner, Button, Dialog, PageHeader, Spinner, Toggle } from "../ui";
import { Block, Dot, FieldRow, monoInput, Problem, Row, Section } from "./SettingsParts";
import { SingleSignOnSection, useSingleSignOn } from "./SettingsSingleSignOn";
import { ConfirmPassword, PasswordInput, refusal, type Refusal } from "./SignIn";

type Account = {
  username: string;
  password_changed_at: string | null;
  sessions: SignedInBrowser[];
  keep_days: number;
  idle_hours: number;
};

type SignIn = {
  at: string;
  kind: "signed_in" | "wrong_password" | "made_to_wait" | "account_created" | "refused";
  tries: number;
  browser: string | null;
  ip: string | null;
  home: boolean;
  username: string | null;
  /** Only on `signed_in`; null for one from before single sign-on. */
  signed_in_with: SignedInWith | null;
  provider: string | null;
};

type Home = {
  skip_at_home: boolean;
  home_networks: string[];
  default_networks: string[];
  this_ip: string | null;
  this_is_home: boolean;
  via_untrusted_proxy: boolean;
};

type Message = { tone: "error" | "info"; text: string } | null;

export function SecuritySettings({ onChanged }: { onChanged?: () => Promise<void> | void }) {
  const [account, setAccount] = useState<Account | null>(null);
  const [home, setHome] = useState<Home | null>(null);
  const [signIns, setSignIns] = useState<SignIn[] | null>(null);
  const [message, setMessage] = useState<Message>(null);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const singleSignOn = useSingleSignOn();
  const [disconnecting, setDisconnecting] = useState<"asked" | "not me" | null>(null); // from its button, or from HeadsUp
  const linkedTo = singleSignOn.sso?.linked ? singleSignOn.sso.name : null;

  const load = () => {
    api.get<Account>("/api/auth/account").then(setAccount).catch(() => undefined);
    api.get<Home>("/api/auth/home").then(setHome).catch(() => undefined);
    api.get<{ sign_ins: SignIn[] }>("/api/auth/sign-ins").then((r) => setSignIns(r.sign_ins)).catch(() => setSignIns([]));
    void onChanged?.(); // the dot on Sign-in and security
  };
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  const header = <PageHeader title="Sign-in and security" subtitle="Who can open FrameTxt, and from where." />;
  if (!account || !home)
    return (
      <>
        {header}
        <Spinner className="text-muted" />
      </>
    );

  return (
    <>
      {header}
      {message && <Banner tone={message.tone} title={message.text} />}
      {account.sessions
        .filter((s) => s.new)
        .map((s) => (
          <HeadsUp
            key={s.id}
            browser={s}
            signIns={signIns ?? []}
            linkedTo={linkedTo}
            onDone={load}
            onChangePassword={() => setPasswordOpen(true)}
            onDisconnect={() => setDisconnecting("not me")}
            setMessage={setMessage}
          />
        ))}
      <AccountSection account={account} onChanged={load} setMessage={setMessage} open={passwordOpen} setOpen={setPasswordOpen} />
      <SingleSignOnSection
        state={singleSignOn}
        disconnecting={!!disconnecting}
        setDisconnecting={(open) => setDisconnecting(open ? "asked" : null)}
        onDisconnected={(name) => {
          if (disconnecting === "not me")
            setMessage({ tone: "info", text: `${name} was disconnected. Check your account there too: someone else may be using it.` });
          load();
        }}
      />
      <HomeSection home={home} setHome={setHome} setMessage={setMessage} />
      <SessionsSection account={account} onChanged={load} setMessage={setMessage} />
      <RecentSignIns signIns={signIns} />
    </>
  );
}

function AccountSection({
  account,
  onChanged,
  setMessage,
  open,
  setOpen,
}: {
  account: Account;
  onChanged: () => void;
  setMessage: (m: Message) => void;
  open: boolean;
  setOpen: (open: boolean) => void;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (next !== again) return setError("The new passwords don't match.");
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ signed_out: number }>("/api/auth/password", { current, new: next });
      setOpen(false);
      setCurrent("");
      setNext("");
      setAgain("");
      setMessage({
        tone: "info",
        text: r.signed_out ? `Password changed. ${r.signed_out} other ${r.signed_out === 1 ? "browser was" : "browsers were"} signed out.` : "Password changed.",
      });
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't change the password.");
    }
    setBusy(false);
  };

  return (
    <Section title="Your account">
      <Row
        icon={
          <span aria-hidden className="flex size-9 shrink-0 items-center justify-center rounded-full bg-raised font-display text-[15px] font-extrabold">
            {account.username.slice(0, 1).toUpperCase()}
          </span>
        }
        title={account.username}
        note={`Password changed ${timeAgo(account.password_changed_at)}`}
      >
        {!open && (
          <Button type="button" onClick={() => setOpen(true)}>
            Change password
          </Button>
        )}
      </Row>
      {open && (
        <form onSubmit={save}>
          <FieldRow label="Current password" htmlFor="pw-current">
            <PasswordInput className={monoInput} id="pw-current" value={current} onChange={setCurrent} autoComplete="current-password" autoFocus />
          </FieldRow>
          <FieldRow label="New password" htmlFor="pw-new" hint="At least 10 characters. Every other browser is signed out.">
            <PasswordInput className={monoInput} id="pw-new" value={next} onChange={setNext} autoComplete="new-password" />
          </FieldRow>
          <FieldRow label="New one again" htmlFor="pw-again">
            <PasswordInput className={monoInput} id="pw-again" value={again} onChange={setAgain} autoComplete="new-password" invalid={again.length > 0 && again !== next} />
          </FieldRow>
          <Problem text={error} />
          <Block className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" busy={busy} disabled={!current || next.length < 10 || next !== again}>
              Change password
            </Button>
          </Block>
        </form>
      )}
    </Section>
  );
}

type HomeChange = { skip: boolean } | { networks: string[] };

/** Asks for the password before a change to who gets in without signing in. */
function HomeChangeDialog({ change, home, onDone, onClose }: { change: HomeChange; home: Home; onDone: (h: Home) => void; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Refusal | null>(null);
  const networks = "networks" in change ? change.networks : null;

  const go = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onDone(await api.put<Home>("/api/auth/home", "skip" in change ? { skip_at_home: change.skip, password } : { home_networks: change.networks, password }));
    } catch (err) {
      setError(refusal(err, "Couldn't save."));
      setBusy(false);
    }
  };

  let [title, text, action] = ["Stop skipping sign-in?", "Browsers on your home network will have to sign in too.", "Turn off"];
  if (networks) {
    title = "Change what counts as home?";
    text = home.skip_at_home ? "Anyone on these networks opens FrameTxt without signing in." : "These networks count as home. Everyone still signs in.";
    action = "Save";
  } else if ("skip" in change && change.skip) {
    title = "Skip sign-in at home?";
    text = "Anyone on your home network will open FrameTxt without signing in, and can change most settings.";
    action = "Turn on";
  }

  return (
    <Dialog
      title={title}
      onClose={onClose}
      busy={busy}
      buttons={
        <>
          <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" form="home-change" variant="primary" busy={busy} disabled={!password}>
            {action}
          </Button>
        </>
      }
    >
      <p className="text-[15px] leading-[22px] text-muted">{text}</p>
      {networks && <p className="font-mono text-xs [overflow-wrap:anywhere]">{networks.join(" · ")}</p>}
      <form id="home-change" onSubmit={go} className="flex">
        <ConfirmPassword id="home-password" value={password} onChange={setPassword} error={error} autoFocus />
      </form>
    </Dialog>
  );
}

function HomeSection({ home, setHome, setMessage }: { home: Home; setHome: (h: Home) => void; setMessage: (m: Message) => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(home.home_networks.join(", "));
  const [change, setChange] = useState<HomeChange | null>(null);
  const typed = () => text.split(/[\s,]+/).filter(Boolean);

  const done = (h: Home) => {
    setHome(h);
    if (change && "networks" in change) setEditing(false);
    if (!editing || (change && "networks" in change)) setText(h.home_networks.join(", "));
    setMessage(null);
    setChange(null);
  };

  return (
    <Section
      id="home"
      title="Home network"
      note="Behind a reverse proxy? Add its address to FRAMETXT_TRUSTED_PROXIES so FrameTxt sees where each browser really is. Until then, nobody coming through it skips signing in."
    >
      <Row title="Skip sign-in at home" note="Browsers on your home network open FrameTxt without signing in. Everyone else still signs in.">
        <Toggle label="Skip sign-in at home" checked={home.skip_at_home} onChange={(on) => setChange({ skip: on })} />
      </Row>
      {editing ? (
        <Block className="flex flex-col gap-3">
          <label htmlFor="home-networks" className="text-sm font-semibold">
            Counts as home
          </label>
          <input id="home-networks" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} autoFocus className={monoInput} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="ghost" className="mr-auto" onClick={() => setText(home.default_networks.join(", "))}>
              Defaults
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setEditing(false);
                setText(home.home_networks.join(", "));
              }}
            >
              Cancel
            </Button>
            <Button type="button" onClick={() => setChange({ networks: typed().length ? typed() : home.default_networks })}>
              Save
            </Button>
          </div>
        </Block>
      ) : (
        <Row title="Counts as home" note={<span className="font-mono text-xs">{home.home_networks.join(" · ")}</span>}>
          <Button type="button" onClick={() => setEditing(true)}>
            Change
          </Button>
        </Row>
      )}
      <Row
        title="This browser"
        note={
          <>
            <span className="font-mono text-xs">{home.this_ip ?? "unknown"}</span>
            <span className={home.this_is_home ? "text-approved" : undefined}>
              {" "}
              · {home.via_untrusted_proxy ? "through a proxy FrameTxt doesn't trust" : home.this_is_home ? "at home" : "not at home"}
            </span>
          </>
        }
      />
      {change && <HomeChangeDialog change={change} home={home} onDone={done} onClose={() => setChange(null)} />}
    </Section>
  );
}

function SessionsSection({ account, onChanged, setMessage }: { account: Account; onChanged: () => void; setMessage: (m: Message) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const others = account.sessions.filter((s) => !s.current).length;

  const act = async (key: string, run: () => Promise<unknown>, done: string) => {
    setBusy(key);
    try {
      await run();
      setMessage({ tone: "info", text: done });
      onChanged();
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Couldn't sign that browser out." });
    }
    setBusy(null);
  };

  const n = account.sessions.length;
  return (
    <Section
      id="browsers"
      title={`Signed in${n > 1 ? ` · ${n} browsers` : ""}`}
      action={
        others > 0 && (
          <Button
            type="button"
            disabled={!!busy}
            busy={busy === "others"}
            onClick={() => act("others", () => api.post("/api/auth/sessions/sign-out-others"), "Every other browser was signed out.")}
          >
            Sign out everywhere else
          </Button>
        )
      }
    >
      {n === 0 && <Block className="text-sm text-muted">No browsers are signed in (you're in through your home network).</Block>}
      {account.sessions.map((s) => (
        <Row
          key={s.id}
          icon={<DeviceIcon kind={s.device} />}
          title={
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span>
                {s.browser}
                {s.current && <span className="font-medium text-approved"> · this browser</span>}
              </span>
              {s.new && <span className="rounded-full border border-stale/60 px-2 py-px text-xs font-medium text-stale">New</span>}
            </span>
          }
          note={
            <span className="flex flex-col gap-0.5">
              <Place home={s.home} ip={s.ip} />
              <span>
                Signed in {formatWhenLower(s.created_at)} {withWhat(s.signed_in_with, s.provider)}
                {!s.current && !s.new && ` · last used ${formatWhenLower(s.last_seen_at)}`}
                {" · "}
                {s.persistent ? `stays signed in until ${formatDate(s.expires_at, true)}` : `signs out after ${account.idle_hours} hours without use`}
              </span>
            </span>
          }
        >
          {!s.current && (
            <Button
              type="button"
              disabled={!!busy}
              busy={busy === `s${s.id}`}
              aria-label={`Sign out ${s.browser}`}
              onClick={() => act(`s${s.id}`, () => api.del(`/api/auth/sessions/${s.id}`), `${s.browser} was signed out.`)}
            >
              Sign out
            </Button>
          )}
        </Row>
      ))}
    </Section>
  );
}

/** The name the provider had then: it can be renamed or gone by now. */
function providerName(name: string | null): string {
  return name || "your sign-in provider";
}

/** How a browser got in. */
function withWhat(way: SignedInWith, provider: string | null): string {
  return way === "password" ? "with your password" : `with ${providerName(provider)}`;
}

/** "today, 2:14 AM" in the middle of a sentence; a plain date stays as it is. */
function formatWhenLower(value: string): string {
  const s = formatWhen(value);
  return /^(Today|Yesterday|Tomorrow)/.test(s) ? s[0].toLowerCase() + s.slice(1) : s;
}

function Place({ home, ip }: { home: boolean; ip: string | null }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-soft">
      <Dot tone={home ? "bg-approved" : "bg-queued"} />
      {home ? "Home network" : "Outside your network"}
      {ip && <span className="font-mono text-xs text-muted">{ip}</span>}
    </span>
  );
}

function DeviceIcon({ kind }: { kind: SignedInBrowser["device"] }) {
  const Icon = kind === "computer" ? Monitor : kind === "tablet" ? Tablet : Smartphone;
  return (
    <span aria-hidden className="hidden size-9 shrink-0 items-center justify-center rounded-lg bg-raised text-soft @lg:flex">
      <Icon className="size-4.5" />
    </span>
  );
}

/** A browser that signed in from outside the home network: was it you? */
function HeadsUp({
  browser: b,
  signIns,
  linkedTo,
  onDone,
  onChangePassword,
  onDisconnect,
  setMessage,
}: {
  browser: SignedInBrowser;
  signIns: SignIn[];
  /** The provider's name while an account there can open FrameTxt. */
  linkedTo: string | null;
  onDone: () => void;
  onChangePassword: () => void;
  onDisconnect: () => void;
  setMessage: (m: Message) => void;
}) {
  const [busy, setBusy] = useState<"yes" | "no" | null>(null);
  // Wrong passwords from the same address just before it got in (the list is newest first).
  const at = signIns.findIndex((r) => r.kind === "signed_in" && r.ip === b.ip && Math.abs(Date.parse(r.at) - Date.parse(b.created_at)) < 5_000);
  const before = at >= 0 ? signIns.slice(at + 1).find((r) => r.kind !== "refused") : undefined;
  const tries = before && before.kind === "wrong_password" && before.ip === b.ip ? before.tries : 0;

  // How to close the way it came in. A new password wouldn't stop the provider, which may be disconnected already.
  const [thenWhat, advice, goOn] =
    b.signed_in_with === "password"
      ? [" and change my password", " Change your password so it can't sign in again.", onChangePassword]
      : linkedTo
      ? [` and disconnect ${linkedTo}`, ` Disconnect ${linkedTo} so it can't sign in again.`, onDisconnect]
      : ["", "", () => undefined];

  const yes = async () => {
    setBusy("yes");
    try {
      await api.post(`/api/auth/sessions/${b.id}/confirm`);
      setMessage(null);
      onDone();
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Couldn't save that." });
    }
    setBusy(null);
  };
  const no = async () => {
    setBusy("no");
    try {
      await api.del(`/api/auth/sessions/${b.id}`);
      setMessage({ tone: "info", text: `${b.browser} was signed out.${advice}` });
      goOn();
      onDone();
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Couldn't sign that browser out." });
    }
    setBusy(null);
  };

  return (
    <section className="flex flex-col gap-3.5 rounded-xl border border-stale/45 bg-stale/10 px-4 py-4 @lg:px-5">
      <div className="flex flex-col gap-1">
        <span className="text-base leading-[22px] font-semibold">A new browser signed in from outside your home network</span>
        <span className="text-[13px] leading-5 text-soft">
          {b.browser}, {formatWhenLower(b.created_at)} {withWhat(b.signed_in_with, b.provider)}
          {b.ip && (
            <>
              {" "}from <span className="font-mono text-xs">{b.ip}</span>
            </>
          )}
          {tries > 0 && `, after ${tries} ${tries === 1 ? "try" : "tries"} with the wrong password`}. Was this you?
        </span>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => void yes()} busy={busy === "yes"} disabled={!!busy}>
          Yes, it was me
        </Button>
        <Button type="button" variant="danger" onClick={() => void no()} busy={busy === "no"} disabled={!!busy}>
          No: sign it out{thenWhat}
        </Button>
      </div>
    </section>
  );
}

function signInWords(r: SignIn): string {
  switch (r.kind) {
    case "signed_in":
      return r.signed_in_with ? `Signed in ${withWhat(r.signed_in_with, r.provider)}` : "Signed in";
    case "wrong_password":
      return "Wrong password";
    case "made_to_wait":
      return "Too many wrong tries, made to wait";
    case "account_created":
      return "Made the account";
    case "refused":
      return `Refused ${r.username || "an account"}`;
  }
}

function RecentSignIns({ signIns }: { signIns: SignIn[] | null }) {
  if (signIns === null) return null;
  return (
    <Section id="recent" title="Recent sign-ins" note="The last 30 days, including wrong passwords and accounts that were refused. Kept on this server only.">
      {signIns.length === 0 && <Block className="text-sm text-muted">No sign-ins in the last 30 days.</Block>}
      {signIns.length > 0 && (
        <ul className="flex flex-col border-t border-line py-2 text-[13px] leading-[19px]">
          {signIns.map((r, i) => {
            const bad = r.kind !== "signed_in" && r.kind !== "account_created";
            return (
              <li key={i} className="flex flex-col gap-0.5 px-4 py-1.5 @2xl:flex-row @2xl:items-baseline @2xl:gap-4 @lg:px-5">
                <span className="shrink-0 text-muted @2xl:w-[140px]">{formatWhen(r.at)}</span>
                <span className="flex min-w-0 flex-1 items-start gap-2.5">
                  <Dot tone={bad ? "bg-failed" : "bg-approved"} className="mt-[6px]" />
                  <span className="min-w-0 [overflow-wrap:anywhere]">
                    <span className="font-medium">
                      {signInWords(r)}
                      {r.tries > 1 && `, ${r.tries} tries`}
                    </span>
                    <span className="text-muted">
                      {r.kind === "refused" ? (
                        ` · through ${providerName(r.provider)}`
                      ) : (
                        <>
                          {r.browser && ` · ${r.browser}`}
                          {r.username && ` · as “${r.username}”`}
                        </>
                      )}
                    </span>
                  </span>
                </span>
                <span className="shrink-0 pl-[18px] text-muted @2xl:pl-0 @2xl:text-right">
                  {r.home ? "Home" : "Outside"}
                  {r.ip && (
                    <>
                      {" · "}
                      <span className="font-mono text-xs">{r.ip}</span>
                    </>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}
