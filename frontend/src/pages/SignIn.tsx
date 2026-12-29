import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type AuthStatus } from "../api";
import { isElsewhere, navigate, useSearch, useShownAgain } from "../router";
import { Button, Logo } from "../ui";

export const RESET_COMMAND = "frametxt reset-password";

export function PasswordInput({
  id,
  value,
  onChange,
  autoComplete,
  autoFocus,
  invalid,
  className = "w-full rounded-lg border border-line bg-raised px-3 py-2.5 font-mono text-sm tracking-wide text-text outline-none focus:border-accent",
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  autoComplete: string;
  autoFocus?: boolean;
  invalid?: boolean;
  /** The look of the field, where the ones beside it have another. */
  className?: string;
}) {
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <input
        id={id}
        type={shown ? "text" : "password"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        autoComplete={autoComplete}
        autoFocus={autoFocus}
        aria-invalid={invalid || undefined}
        className={`${className} pr-16`}
      />
      <button
        type="button"
        onClick={() => setShown(!shown)}
        className="absolute top-1/2 right-3 -translate-y-1/2 text-xs text-muted hover:text-text"
        aria-label={shown ? "Hide password" : "Show password"}
      >
        {shown ? "Hide" : "Show"}
      </button>
    </div>
  );
}

/** Why something that asks for the password again didn't work: the password, or anything else. */
export type Refusal = { text: string; wrongPassword: boolean };
export const refusal = (err: unknown, otherwise: string): Refusal =>
  err instanceof ApiError ? { text: err.message, wrongPassword: err.status === 403 } : { text: otherwise, wrongPassword: false };

/** "Your FrameTxt password", for what needs it typed again, and why it didn't work. */
export function ConfirmPassword({ id, value, onChange, error, autoFocus }: { id: string; value: string; onChange: (v: string) => void; error: Refusal | null; autoFocus?: boolean }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2 text-xs text-muted">
      <label htmlFor={id}>Your FrameTxt password</label>
      <PasswordInput id={id} value={value} onChange={onChange} autoComplete="current-password" autoFocus={autoFocus} invalid={error?.wrongPassword} />
      {error && (
        <p role="alert" className="text-sm text-failed">
          {error.text}
        </p>
      )}
    </div>
  );
}

const alertClass = "rounded-lg border border-failed/40 bg-failed/10 px-3.5 py-2.5 text-sm text-text";
export const inputClass = "w-full rounded-lg border border-line bg-raised px-3 py-2.5 text-sm text-text outline-none focus:border-accent";

/** Why signing in at the provider didn't work, by the short code the server gives (`Problem` in oidc.py). */
const PROBLEMS = new Map<string, (name: string) => string>([
  ["unreachable", (name) => `Couldn't reach ${name}. Use your password instead.`],
  ["cancelled", (name) => `You didn't finish signing in at ${name}.`],
  ["expired", () => "That sign-in took too long or was already used. Try again."],
  ["refused", (name) => `That ${name} account can't open FrameTxt.`],
  ["busy", () => "Too many sign-ins at once. Try again in a moment."],
  ["provider", (name) => `Signing in with ${name} didn't work. Use your password instead.`],
]);

function providerProblem(code: string | undefined, name: string): string {
  return (PROBLEMS.get(code ?? "") ?? PROBLEMS.get("provider")!)(name);
}

// `/?sign-in=start` signs in with the provider right away: where the button goes from another address. With
// `&keep=no`, "Keep me signed in" was off there. Any other `sign-in` is a code from PROBLEMS. Another website can link
// to it too; all that does is what the button does, and only the owner's account there gets in.
const START = "start";

/** "Keep me signed in" as it was in this tab when it left for the provider, for coming back without getting in. */
const KEEP = "frametxt:keep";
function keptChoice(): boolean {
  try {
    return sessionStorage.getItem(KEEP) !== "no";
  } catch {
    return true;
  }
}
function rememberChoice(keep: boolean) {
  try {
    sessionStorage.setItem(KEEP, keep ? "yes" : "no");
  } catch {
    // storage is blocked: the box is ticked again after a problem
  }
}

/** The host is enough to know it by, unless only http:// or https:// is different. */
function shortAddress(address: string): string {
  const { host } = new URL(address);
  return host === window.location.host ? address : host;
}

export function SignIn({ provider, onSignedIn }: { provider: AuthStatus["provider"]; onSignedIn: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const search = useSearch();
  const asked = search.get("sign-in");
  const starting = asked === START;
  // The provider only sends browsers back to FrameTxt's own address, so signing in with it has to start there.
  const elsewhere = !!provider && isElsewhere(provider.address);
  const [remember, setRemember] = useState(starting ? search.get("keep") !== "no" : !asked || keptChoice());
  const [busy, setBusy] = useState<"password" | "provider" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(starting ? null : asked);
  const started = useRef(false);

  useEffect(() => {
    if (!asked) return;
    navigate(window.location.pathname, true); // so it isn't said, or done, again later
    if (!starting || !provider || started.current) return;
    started.current = true;
    if (elsewhere) setError(`${shortAddress(provider.address)} sent you back here. Use your password, then correct FrameTxt's address in Settings.`);
    else void withProvider();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked]);
  useShownAgain(() => setBusy(null)); // Back from the provider's page

  const withProvider = async () => {
    setError(null);
    setProblem(null);
    if (provider && elsewhere) {
      // Not busy: if nothing answers there, the password has to work here.
      window.location.assign(`${provider.address}/?sign-in=${START}${remember ? "" : "&keep=no"}`);
      return;
    }
    setBusy("provider");
    rememberChoice(remember);
    try {
      const { url } = await api.post<{ url: string }>("/api/auth/oidc/start", { remember });
      window.location.assign(url);
    } catch (err) {
      if (err instanceof ApiError && err.kind === "offline") setError(err.message); // FrameTxt itself, not the provider
      else setProblem((err instanceof ApiError && err.kind) || "provider");
      setBusy(null);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!username || !password) return;
    setBusy("password");
    setError(null);
    setProblem(null);
    try {
      await api.post("/api/auth/login", { username, password, remember });
      onSignedIn();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't sign in.");
      setPassword("");
    }
    setBusy(null);
  };

  const keep = (
    <label className="flex items-center gap-2.5 text-sm text-text">
      <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="h-4 w-4 accent-[var(--color-accent)]" />
      Keep me signed in for 30 days
    </label>
  );
  // The usual way in stands out; after a problem there, the one that always works.
  const providerFirst = !!provider && !problem && !error;

  return (
    <div
      className="flex min-h-view flex-col items-center justify-center gap-7 px-4 py-16"
      style={{ background: "radial-gradient(ellipse 60% 50% at 50% 0%, rgba(242,162,58,0.08), transparent 70%), var(--color-ground)" }}
    >
      <Logo size={30} />
      <form
        onSubmit={submit}
        className="flex w-full max-w-[400px] flex-col gap-5 rounded-2xl border border-line bg-surface p-9 shadow-[0_30px_80px_rgba(0,0,0,0.45)]"
      >
        <h1 className="font-display text-2xl leading-7 font-extrabold tracking-[-0.03em]">Sign in</h1>
        {problem && (
          <p role="alert" className={alertClass}>
            {providerProblem(problem, provider?.name ?? "your provider")}
          </p>
        )}
        {provider && (
          <>
            <div className="flex flex-col gap-3">
              <Button type="button" variant={providerFirst ? "primary" : "secondary"} busy={busy === "provider"} disabled={!!busy} onClick={() => void withProvider()} className="min-w-0">
                <span className="truncate">Sign in with {provider.name}</span>
              </Button>
              {elsewhere && (
                <p className="text-center text-xs text-muted">
                  Continues at <span className="font-mono break-all text-text">{shortAddress(provider.address)}</span>
                </p>
              )}
            </div>
            <div className="flex items-center gap-3 text-xs text-muted">
              <span className="h-px flex-1 bg-line" />
              or use your password
              <span className="h-px flex-1 bg-line" />
            </div>
          </>
        )}
        <div className="flex flex-col gap-3.5">
          <label className="flex flex-col gap-2 text-xs text-muted" htmlFor="signin-user">
            Username
            <input
              id="signin-user"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              autoFocus={!providerFirst} // on a phone the keyboard would cover the button
              className={inputClass}
            />
          </label>
          <div className="flex flex-col gap-2 text-xs text-muted">
            <label htmlFor="signin-password">Password</label>
            <PasswordInput id="signin-password" value={password} onChange={setPassword} autoComplete="current-password" invalid={!!error} />
          </div>
          {!provider && keep}
        </div>
        {error && (
          <p role="alert" className={alertClass}>
            {error}
          </p>
        )}
        <Button type="submit" variant={providerFirst ? "secondary" : "primary"} busy={busy === "password"} disabled={!!busy || !username || !password}>
          Sign in
        </Button>
        {provider && <div className="border-t border-line pt-5">{keep}</div>}
      </form>
      <p className="max-w-[400px] text-center text-xs leading-[18px] text-muted">
        Forgot your password? Run <code className="font-mono text-text">{RESET_COMMAND}</code> in the container.
      </p>
    </div>
  );
}
