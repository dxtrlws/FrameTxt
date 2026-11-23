import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { Button, Logo } from "../ui";

export const RESET_COMMAND = "frametxt reset-password";

export function PasswordInput({
  id,
  value,
  onChange,
  autoComplete,
  autoFocus,
  invalid,
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  autoComplete: string;
  autoFocus?: boolean;
  invalid?: boolean;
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
        className="w-full rounded-lg border border-line bg-raised px-3 py-2.5 pr-16 font-mono text-sm tracking-wide text-text outline-none focus:border-accent"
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

export const inputClass = "w-full rounded-lg border border-line bg-raised px-3 py-2.5 text-sm text-text outline-none focus:border-accent";

export function SignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!username || !password) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/auth/login", { username, password, remember });
      onSignedIn();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't sign in.");
      setPassword("");
    }
    setBusy(false);
  };

  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center gap-7 px-4 py-16"
      style={{ background: "radial-gradient(ellipse 60% 50% at 50% 0%, rgba(242,162,58,0.08), transparent 70%), var(--color-ground)" }}
    >
      <Logo size={30} />
      <form
        onSubmit={submit}
        className="flex w-full max-w-[400px] flex-col gap-5 rounded-2xl border border-line bg-surface p-9 shadow-[0_30px_80px_rgba(0,0,0,0.45)]"
      >
        <h1 className="font-display text-2xl leading-7 font-extrabold tracking-[-0.03em]">Sign in</h1>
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
              autoFocus
              className={inputClass}
            />
          </label>
          <div className="flex flex-col gap-2 text-xs text-muted">
            <label htmlFor="signin-password">Password</label>
            <PasswordInput id="signin-password" value={password} onChange={setPassword} autoComplete="current-password" invalid={!!error} />
          </div>
          <label className="flex items-center gap-2.5 text-sm text-text">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="h-4 w-4 accent-[var(--color-accent)]" />
            Keep me signed in for 30 days
          </label>
        </div>
        {error && (
          <p role="alert" className="rounded-lg border border-failed/40 bg-failed/10 px-3.5 py-2.5 text-sm text-text">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy} disabled={!username || !password}>
          Sign in
        </Button>
      </form>
      <p className="max-w-[400px] text-center text-xs leading-[18px] text-muted">
        Forgot it? Run <code className="font-mono text-text">{RESET_COMMAND}</code> in the container.
      </p>
    </div>
  );
}
