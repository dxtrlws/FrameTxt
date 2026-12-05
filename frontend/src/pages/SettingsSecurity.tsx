import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, timeAgo } from "../api";
import { Banner, Button, cx, Spinner, Toggle } from "../ui";
import { PasswordInput } from "./SignIn";

type Account = {
  username: string;
  password_changed_at: string | null;
  sessions: { id: number; browser: string; ip: string | null; created_at: string; last_seen_at: string; current: boolean }[];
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

const caps = "font-sans text-[11px] font-semibold tracking-[0.12em] uppercase text-muted";

export function SecuritySettings() {
  const [account, setAccount] = useState<Account | null>(null);
  const [home, setHome] = useState<Home | null>(null);
  const [message, setMessage] = useState<Message>(null);

  const load = () => {
    api.get<Account>("/api/auth/account").then(setAccount).catch(() => undefined);
    api.get<Home>("/api/auth/home").then(setHome).catch(() => undefined);
  };
  useEffect(load, []);

  if (!account || !home) {
    return (
      <div className="flex items-center gap-3 text-sm text-muted">
        <Spinner /> Loading…
      </div>
    );
  }

  return (
    <>
      {message && <Banner tone={message.tone} title={message.text} />}
      <AccountSection account={account} onChanged={load} setMessage={setMessage} />
      <HomeSection home={home} setHome={setHome} setMessage={setMessage} />
      <SessionsSection account={account} onChanged={load} setMessage={setMessage} />
    </>
  );
}

function AccountSection({ account, onChanged, setMessage }: { account: Account; onChanged: () => void; setMessage: (m: Message) => void }) {
  const [open, setOpen] = useState(false);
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
    <div className="flex flex-col gap-3">
      <span className={caps}>Your account</span>
      <div className="flex flex-col rounded-2xl bg-surface">
        <div className="flex items-center gap-4 px-5 py-4">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-raised font-display text-[15px] font-extrabold text-accent">
            {account.username.slice(0, 1).toUpperCase()}
          </span>
          <div className="flex flex-1 flex-col gap-0.5">
            <span className="text-[15px] font-semibold">{account.username}</span>
            <span className="text-xs text-muted">Password changed {timeAgo(account.password_changed_at)}</span>
          </div>
          {!open && <Button onClick={() => setOpen(true)}>Change password</Button>}
        </div>
        {open && (
          <form onSubmit={save} className="flex flex-col gap-4 border-t border-line px-5 py-5">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="flex flex-col gap-2 text-xs text-muted">
                <label htmlFor="pw-current">Current password</label>
                <PasswordInput id="pw-current" value={current} onChange={setCurrent} autoComplete="current-password" autoFocus />
              </div>
              <div className="flex flex-col gap-2 text-xs text-muted">
                <label htmlFor="pw-new">New password</label>
                <PasswordInput id="pw-new" value={next} onChange={setNext} autoComplete="new-password" />
              </div>
              <div className="flex flex-col gap-2 text-xs text-muted">
                <label htmlFor="pw-again">New password again</label>
                <PasswordInput id="pw-again" value={again} onChange={setAgain} autoComplete="new-password" invalid={again.length > 0 && again !== next} />
              </div>
            </div>
            {error && <p role="alert" className="text-sm text-failed">{error}</p>}
            <div className="flex items-center justify-between gap-4">
              <span className="text-xs text-muted">At least 10 characters. Every other browser is signed out.</span>
              <div className="flex gap-2.5">
                <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" busy={busy} disabled={!current || next.length < 10 || next !== again}>
                  Change password
                </Button>
              </div>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

function HomeSection({ home, setHome, setMessage }: { home: Home; setHome: (h: Home) => void; setMessage: (m: Message) => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(home.home_networks.join(", "));
  const [busy, setBusy] = useState(false);

  const save = async (skip: boolean, networks: string[]) => {
    if (skip && !home.skip_at_home && !window.confirm("Browsers on your home network will open FrameTxt without signing in. Turn this on?")) return;
    setBusy(true);
    try {
      const r = await api.put<Home>("/api/auth/home", { skip_at_home: skip, home_networks: networks });
      setHome(r);
      setText(r.home_networks.join(", "));
      setEditing(false);
      setMessage(null);
    } catch (err) {
      setMessage({ tone: "error", text: err instanceof ApiError ? err.message : "Couldn't save." });
    }
    setBusy(false);
  };
  const typed = () => text.split(/[\s,]+/).filter(Boolean);

  return (
    <div className="flex flex-col gap-3">
      <span className={caps}>Home network</span>
      <div className="flex flex-col rounded-2xl bg-surface">
        <div className="flex items-center gap-4 px-5 py-4">
          <div className="flex flex-1 flex-col gap-1">
            <span className="text-sm font-semibold">Skip sign-in at home</span>
            <span className="text-xs leading-[18px] text-muted">
              Browsers on your home network open FrameTxt without signing in. Everyone else still signs in.
            </span>
          </div>
          {busy && <Spinner className="text-muted" />}
          <Toggle label="Skip sign-in at home" checked={home.skip_at_home} onChange={(on) => save(on, home.home_networks)} />
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-4 py-3.5 md:flex-nowrap md:px-5">
          <span className="w-[120px] shrink-0 text-xs text-muted">Counts as home</span>
          {editing ? (
            <>
              <input
                value={text}
                onChange={(e) => setText(e.target.value)}
                aria-label="Home networks"
                spellCheck={false}
                className="flex-1 rounded-lg border border-line bg-raised px-3 py-2 font-mono text-xs text-text outline-none focus:border-accent"
              />
              <button className="text-sm text-muted hover:text-text" onClick={() => setText(home.default_networks.join(", "))}>
                Defaults
              </button>
              <button className="text-sm font-semibold text-accent" onClick={() => save(home.skip_at_home, typed())}>
                Save
              </button>
            </>
          ) : (
            <>
              <span className="flex-1 font-mono text-xs">{home.home_networks.join(" · ")}</span>
              <button className="text-sm font-semibold text-accent hover:brightness-110" onClick={() => setEditing(true)}>
                Change
              </button>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-4 py-3.5 md:flex-nowrap md:px-5">
          <span className="w-[120px] shrink-0 text-xs text-muted">This browser</span>
          <span className="flex-1 font-mono text-xs">
            {home.this_ip ?? "unknown"}{" "}
            <span className={cx("font-sans", home.this_is_home ? "text-approved" : "text-muted")}>
              · {home.via_untrusted_proxy ? "through a proxy FrameTxt doesn't trust" : home.this_is_home ? "at home" : "not at home"}
            </span>
          </span>
        </div>
      </div>
      <p className="text-xs leading-[18px] text-muted">
        Behind a reverse proxy? Add its address to FRAMETXT_TRUSTED_PROXIES so FrameTxt sees where each browser really is.
        Until then, nobody coming through it skips signing in.
      </p>
    </div>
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

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <span className={caps}>Signed in</span>
        {others > 0 && (
          <button
            className="flex items-center gap-2 text-sm font-semibold text-accent hover:brightness-110 disabled:opacity-50"
            disabled={!!busy}
            onClick={() => act("others", () => api.post("/api/auth/sessions/sign-out-others"), "Every other browser was signed out.")}
          >
            {busy === "others" && <Spinner />}
            Sign out everywhere else
          </button>
        )}
      </div>
      <div className="flex flex-col rounded-2xl bg-surface">
        {account.sessions.length === 0 && <p className="px-5 py-4 text-sm text-muted">No browsers are signed in (you're in through your home network).</p>}
        {account.sessions.map((s) => (
          <div key={s.id} className="flex items-center gap-4 border-t border-line px-5 py-3.5 first:border-t-0">
            <div className="flex flex-1 flex-col gap-0.5">
              <span className="text-sm font-semibold">
                {s.browser}
                {s.current && <span className="font-normal text-approved"> · this browser</span>}
              </span>
              <span className="font-mono text-[11px] text-muted">
                {s.ip ?? "unknown"} · {s.current ? `signed in ${timeAgo(s.created_at)}` : `last used ${timeAgo(s.last_seen_at)}`}
              </span>
            </div>
            <span className="flex w-16 shrink-0 justify-end">
              {!s.current && (
                <button
                  className="text-sm text-muted hover:text-text disabled:opacity-50"
                  disabled={!!busy}
                  onClick={() => act(`s${s.id}`, () => api.del(`/api/auth/sessions/${s.id}`), `${s.browser} was signed out.`)}
                >
                  Sign out
                </button>
              )}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
