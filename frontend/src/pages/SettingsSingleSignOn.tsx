// Settings → Sign-in and security → Single sign-on (OIDC): the section on that page, and its setup page.
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type SignedInBrowser } from "../api";
import { isElsewhere, Link, navigate, useSearch, useShownAgain } from "../router";
import { formatDate } from "../time";
import { Banner, Button, caps, copyText, cx, Dialog, PageHeader, Spinner } from "../ui";
import { inputClass, PasswordInput } from "./SignIn";

type SingleSignOn = {
  saved: boolean;
  name: string;
  issuer: string;
  client_id: string;
  has_secret: boolean;
  address: string;
  return_path: string;
  /** The issuer is http:// (only allowed on a private address). */
  insecure: boolean;
  /** The owner's account at the provider; the label is an email or username there, when it has one. */
  linked: { label: string | null; since: string } | null;
};

const ROUTE = "/api/auth/oidc";
const SECURITY_PAGE = "/settings/security";
export const SETUP_PAGE = `${SECURITY_PAGE}/single-sign-on`;
const INSECURE = "This address isn't encrypted (http://). Only use it on a network you trust.";

/** What went wrong at the provider: it sends the browser back with only a short code (`come_back` in api_oidc.py). */
const PROBLEMS = new Map<string, (name: string) => string>([
  ["cancelled", (name) => `You didn't finish signing in at ${name}.`],
  ["expired", () => "That sign-in took too long, was already used, or came back to another browser or address."],
  ["signed_out", () => "You were signed out of FrameTxt, or your password changed, before it finished."],
  ["details", (name) => `${name} didn't accept the client ID or client secret.`],
  ["secret", () => "FrameTxt can't read the saved client secret, so type it again."],
  ["untrusted", (name) => `FrameTxt couldn't check the answer from ${name}, so it didn't use it.`],
  ["unreachable", (name) => `FrameTxt couldn't reach ${name}.`],
  ["provider", (name) => `Signing in at ${name} didn't work, and the log says why.`],
]);

export function useSingleSignOn() {
  const [sso, setSso] = useState<SingleSignOn | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  useEffect(() => {
    api
      .get<SingleSignOn>(ROUTE)
      .then(setSso)
      .catch((err) => setLoadError(err instanceof ApiError ? err.message : "Couldn't load this."));
  }, []);
  return { sso, setSso, loadError };
}

/** The address as the server keeps it (lower case, no usual port), so the return address is right to copy. */
function tidy(address: string): string {
  const typed = address.trim().replace(/\/+$/, "");
  try {
    const url = new URL(typed);
    return url.pathname === "/" && /^https?:$/.test(url.protocol) ? url.origin : typed;
  } catch {
    return typed;
  }
}

/** Saving goes on at FrameTxt's address when it's another one, with `?moved=yes` if it took the place of
 *  a saved one, else `?moved=no`. Still elsewhere on arrival means that address sent the browser back. */
const MOVED_PARAM = "moved";

/** What's left to do after FrameTxt's address changed. */
function MovedNote({ name, sentBackBy }: { name: string; sentBackBy: string | null }) {
  return (
    <span className="text-xs leading-[17px] text-stale">
      {sentBackBy
        ? `${sentBackBy} sent you back here. Set FrameTxt's address to the one your browser shows.`
        : `Add this new return address at ${name || "your provider"} too. Single sign-on won't work without it.`}
    </span>
  );
}

/** "Safari on iPhone, Chrome on Mac (2) and Firefox on Linux" */
function listed(names: string[]): string {
  const counts = new Map<string, number>();
  for (const n of names) counts.set(n, (counts.get(n) ?? 0) + 1);
  const all = [...counts].map(([n, times]) => (times > 1 ? `${n} (${times})` : n));
  return all.length > 1 ? `${all.slice(0, -1).join(", ")} and ${all.at(-1)}` : (all[0] ?? "");
}

/** Ends the link and forgets the provider. Without a link there are only details to remove. */
function DisconnectDialog({ name, linked, onClose, onDone }: { name: string; linked: boolean; onClose: () => void; onDone: (now: SingleSignOn) => void }) {
  const [others, setOthers] = useState<string[] | "unknown" | null>(null); // the browsers that will be signed out
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<{ sessions: SignedInBrowser[] }>("/api/auth/account")
      .then((r) => setOthers(r.sessions.filter((s) => s.signed_in_with === "provider" && !s.current).map((s) => s.browser)))
      .catch(() => setOthers("unknown"));
  }, []);

  const go = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onDone(await api.post<SingleSignOn>(`${ROUTE}/disconnect`, { password }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't disconnect it.");
      setBusy(false);
    }
  };

  let signedOut = "No other browser is signed in with it.";
  if (!others) signedOut = "Looking up which browsers signed in with it…";
  else if (others === "unknown") signedOut = "Any other browser that signed in with it will be signed out. FrameTxt couldn't look up which ones.";
  else if (others.length) signedOut = `${listed(others)} signed in with it and will be signed out.`;
  const action = linked ? "Disconnect" : "Remove";

  return (
    <Dialog
      title={`${action} ${name}?`}
      onClose={onClose}
      busy={busy}
      buttons={
        <>
          <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" form="sso-disconnect" busy={busy} disabled={!password || !others} className="bg-failed! font-bold text-ground! hover:brightness-110">
            {action}
          </Button>
        </>
      }
    >
      <p className="text-[15px] leading-[22px] text-muted">
        {signedOut} This browser stays signed in, and your password keeps working. To use {name} again, you'll type its details in again.
      </p>
      <form id="sso-disconnect" onSubmit={go} className="flex">
        <Field id="sso-disconnect-password" label="Your FrameTxt password">
          <PasswordInput id="sso-disconnect-password" value={password} onChange={setPassword} autoComplete="current-password" autoFocus invalid={!!error} />
        </Field>
      </form>
      {error && (
        <p role="alert" className="text-sm text-failed">
          {error}
        </p>
      )}
    </Dialog>
  );
}

export function SingleSignOnSection({
  state: { sso, setSso, loadError },
  disconnecting,
  setDisconnecting,
  onDisconnected,
}: {
  state: ReturnType<typeof useSingleSignOn>;
  disconnecting: boolean;
  setDisconnecting: (open: boolean) => void;
  onDisconnected: (name: string) => void;
}) {
  const movedParam = useSearch().get(MOVED_PARAM);
  const sentBack = !!movedParam && !!sso && isElsewhere(sso.address);

  return (
    <div className="flex flex-col gap-3">
      <span className={caps}>Single sign-on (OIDC)</span>
      <div className="flex flex-col rounded-2xl bg-surface">
        <div className="flex flex-wrap items-center gap-4 px-4 py-4 md:flex-nowrap md:px-5">
          <span className="hidden h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-raised text-soft sm:flex" aria-hidden>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="8" cy="15" r="4" />
              <path d="M11 12l8-8M16 7l3 3" />
            </svg>
          </span>
          {loadError ? (
            <p role="alert" className="flex-1 text-sm text-failed">
              {loadError}
            </p>
          ) : !sso ? (
            <Spinner className="text-muted" />
          ) : (
            <>
              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="text-[15px] font-semibold break-words">
                  {sso.linked ? `${sso.name} · connected` : sso.saved ? sso.name : "Sign in with your own provider"}
                </span>
                <span className="text-xs leading-[18px] break-words text-muted">
                  {sso.linked
                    ? `Only ${sso.linked.label ?? "your account there"} can sign in with it. Linked ${formatDate(sso.linked.since)}.`
                    : sso.saved
                    ? "Its details are saved, but your account there isn't linked yet. You still sign in with your password."
                    : "Works with Pocket ID, Authentik, Authelia, Keycloak, Google and others. Your password keeps working."}
                </span>
                {sso.saved && sso.insecure && <span className="text-xs leading-[18px] text-stale">{INSECURE}</span>}
              </div>
              <Button onClick={() => navigate(SETUP_PAGE)}>{sso.linked ? "Change" : sso.saved ? "Finish setup" : "Set up"}</Button>
              {sso.saved && <Button onClick={() => setDisconnecting(true)}>{sso.linked ? "Disconnect" : "Remove"}</Button>}
            </>
          )}
        </div>
        {disconnecting && sso && (
          <DisconnectDialog
            name={sso.name}
            linked={!!sso.linked}
            onClose={() => setDisconnecting(false)}
            onDone={(now) => {
              setSso(now);
              setDisconnecting(false);
              onDisconnected(sso.name);
            }}
          />
        )}
        {sso?.linked && (movedParam === "yes" || sentBack) && (
          <div className="flex flex-col gap-1.5 border-t border-line px-4 py-3.5 md:px-5">
            <MovedNote name={sso.name} sentBackBy={sentBack ? sso.address : null} />
            <span className="font-mono text-xs break-all">{sso.address + sso.return_path}</span>
          </div>
        )}
        {sso?.linked &&
          [
            ["Issuer address", sso.issuer],
            ["FrameTxt's address", sso.address],
          ].map(([label, address]) => (
            <div key={label} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-4 py-3.5 md:px-5">
              <span className="w-[120px] shrink-0 text-xs text-muted">{label}</span>
              <span className="min-w-0 font-mono text-xs break-all">{address}</span>
            </div>
          ))}
      </div>
    </div>
  );
}

function Step({ number, title, hint, children }: { number: number; title: string; hint: string; children: ReactNode }) {
  return (
    <section className="flex items-start gap-4 rounded-2xl bg-surface p-4 md:p-5">
      <span aria-hidden className="hidden h-[26px] w-[26px] shrink-0 items-center justify-center rounded-full border-[1.5px] border-edge-strong font-mono text-xs sm:flex">
        {number}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-4">
        <div className="flex flex-col gap-0.5">
          <h2 className="text-[15px] leading-6 font-semibold">{title}</h2>
          <p className="text-[13px] text-muted">{hint}</p>
        </div>
        {children}
      </div>
    </section>
  );
}

function Field({ id, label, help, children }: { id: string; label: string; help?: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2 text-xs text-muted">
      <label htmlFor={id}>{label}</label>
      {children}
      {help && <span className="leading-[17px]">{help}</span>}
    </div>
  );
}

const mono = cx(inputClass, "font-mono text-[13px]");

export function SingleSignOnSetup() {
  const { sso, setSso, loadError } = useSingleSignOn();
  const [form, setForm] = useState({ address: "", name: "", issuer: "", client_id: "", client_secret: "", password: "" });
  const [busy, setBusy] = useState<"test" | "connect" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const [justMoved, setJustMoved] = useState(false); // another address was saved, and nothing has worked there yet
  const search = useSearch();
  const problem = search.get("problem");

  useShownAgain(() => setBusy(null)); // Back from the provider's page

  useEffect(() => {
    if (sso) setForm((f) => ({ ...f, address: sso.address || window.location.origin, name: sso.name, issuer: sso.issuer, client_id: sso.client_id }));
  }, [sso]);

  const set = (key: keyof typeof form) => (value: string) => setForm((f) => ({ ...f, [key]: value }));
  const address = tidy(form.address);
  const returnAddress = address + (sso?.return_path ?? "");
  const elsewhere = isElsewhere(address); // the provider sends the browser back there
  const addressChanged = justMoved || (!!address && !!sso?.saved && address !== sso.address);
  const sentBack = search.has(MOVED_PARAM) && !!sso?.saved && !addressChanged && elsewhere;
  const showMovedNote = addressChanged || sentBack || (!!sso?.saved && search.get(MOVED_PARAM) === "yes");
  const staysLinked = !!sso?.linked && form.issuer.trim() === sso.issuer && form.client_id.trim() === sso.client_id;
  const goesThere = elsewhere && (addressChanged || !staysLinked); // else there's nothing to do there

  const copy = async () => {
    setCopied((await copyText(returnAddress)) ? "yes" : "no");
    window.setTimeout(() => setCopied(null), 2000);
  };

  const runTest = async () => {
    setBusy("test");
    setTest(null);
    try {
      const r = await api.post<{ host: string }>(`${ROUTE}/test`, { issuer: form.issuer });
      setTest({ ok: true, text: `Found the provider at ${r.host}. Your client ID and secret are checked when you connect.` });
    } catch (err) {
      setTest({ ok: false, text: err instanceof ApiError ? err.message : "Couldn't test it." });
    }
    setBusy(null);
  };

  const connect = async (e: FormEvent) => {
    e.preventDefault();
    setBusy("connect");
    setError(null);
    navigate(SETUP_PAGE, true, true); // the problem from last time is over
    try {
      const saved = await api.put<SingleSignOn>(ROUTE, form);
      setSso(saved); // whatever happens next, the old link may be gone
      setJustMoved(addressChanged);
      const movedParam = `?${MOVED_PARAM}=${addressChanged ? "yes" : "no"}`;
      if (goesThere) {
        window.location.assign(saved.address + (saved.linked ? SECURITY_PAGE : SETUP_PAGE) + movedParam);
        setBusy(null); // if nothing answers there, the address can be corrected here
        return;
      }
      if (saved.linked) return navigate(SECURITY_PAGE + (addressChanged ? movedParam : ""));
      const { url } = await api.post<{ url: string }>(`${ROUTE}/link`, { password: form.password });
      window.location.assign(url); // the provider sends the browser back to Settings
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't connect.");
      setBusy(null);
    }
  };

  const ready = form.address.trim() && form.name.trim() && form.issuer.trim() && form.client_id.trim() && (form.client_secret.trim() || sso?.has_secret) && form.password;

  return (
    <>
      <Link href={SECURITY_PAGE} className="-mb-2 self-start text-sm font-semibold text-muted hover:text-text">
        ‹ Sign-in and security
      </Link>
      <PageHeader title="Single sign-on" subtitle="Sign in to FrameTxt with your own provider. Your password keeps working." />
      {!sso ? (
        loadError ? (
          <Banner tone="error" title={loadError} />
        ) : (
          <Spinner className="text-muted" />
        )
      ) : (
        <form onSubmit={connect} className="flex flex-col gap-5">
          {problem && <Banner tone="error" title={(PROBLEMS.get(problem) ?? PROBLEMS.get("provider")!)(sso.name || "your provider")} />}
          <Step number={1} title="Add FrameTxt to your provider" hint="Make a new OIDC app there and give it this return address.">
            <Field id="sso-address" label="FrameTxt's address" help="The address you open FrameTxt at. Single sign-on only works there.">
              <input id="sso-address" value={form.address} onChange={(e) => set("address")(e.target.value)} inputMode="url" autoComplete="off" autoCapitalize="none" spellCheck={false} className={mono} />
            </Field>
            <div className="flex flex-col gap-2 text-xs text-muted">
              <span id="sso-return">Return address</span>
              <div className="flex items-center justify-between gap-3 rounded-lg border border-edge bg-ground px-3 py-2.5">
                <span aria-labelledby="sso-return" className="min-w-0 font-mono text-[13px] break-all text-text">
                  {returnAddress}
                </span>
                <button type="button" onClick={() => void copy()} className="shrink-0 text-sm font-semibold text-text hover:brightness-110">
                  <span aria-live="polite">{copied === "yes" ? "Copied" : copied === "no" ? "Couldn't copy" : "Copy"}</span>
                </button>
              </div>
              {showMovedNote && <MovedNote name={form.name.trim()} sentBackBy={sentBack ? address : null} />}
            </div>
          </Step>

          <Step number={2} title="Copy its details here" hint="Your provider shows these after you add FrameTxt.">
            <Field id="sso-name" label="Name on the button">
              <input id="sso-name" value={form.name} onChange={(e) => set("name")(e.target.value)} placeholder="Pocket ID" maxLength={40} autoComplete="off" className={inputClass} />
            </Field>
            <Field id="sso-issuer" label="Issuer address">
              <input
                id="sso-issuer"
                value={form.issuer}
                onChange={(e) => {
                  set("issuer")(e.target.value);
                  setTest(null);
                }}
                placeholder="https://id.example.com"
                inputMode="url"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                className={mono}
              />
            </Field>
            <div className="flex flex-col gap-4 sm:flex-row">
              <Field id="sso-client" label="Client ID">
                <input id="sso-client" value={form.client_id} onChange={(e) => set("client_id")(e.target.value)} autoComplete="off" autoCapitalize="none" spellCheck={false} className={mono} />
              </Field>
              <Field id="sso-secret" label="Client secret" help={sso.has_secret ? "Saved. Leave it empty to keep it." : undefined}>
                <PasswordInput id="sso-secret" value={form.client_secret} onChange={set("client_secret")} autoComplete="off" />
              </Field>
            </div>
            <div className="flex items-center justify-between gap-4">
              <div role="status" className="flex min-w-0 flex-col gap-1 text-[13px]">
                {test && (
                  <span className="flex items-baseline gap-2">
                    <span aria-hidden className={cx("h-[7px] w-[7px] shrink-0 rounded-full", test.ok ? "bg-approved" : "bg-failed")} />
                    <span className="min-w-0 break-words">{test.text}</span>
                  </span>
                )}
                {/^\s*http:\/\//i.test(form.issuer) && <span className="text-stale">{INSECURE}</span>}
              </div>
              <Button type="button" onClick={() => void runTest()} busy={busy === "test"} disabled={!!busy || !form.issuer.trim()}>
                Test
              </Button>
            </div>
          </Step>

          <Step
            number={3}
            title={staysLinked ? "Save your changes" : "Connect your account"}
            hint={
              staysLinked
                ? `Your account stays connected.${goesThere ? ` Signing in with it goes on at ${address}.` : ""}`
                : elsewhere
                ? `Connecting has to be finished at ${address}. You'll type your password again there.`
                : `You'll sign in at ${form.name.trim() || "your provider"} once. No other account there will be able to open FrameTxt.`
            }
          >
            {sso.linked && !staysLinked && (
              <p role="status" className="text-[13px] leading-[19px] text-stale">
                This ends the link with {sso.linked.label ?? "your account there"} and signs out every other browser that signed in with it, because the issuer
                address or client ID is different.
              </p>
            )}
            <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
              <Field id="sso-password" label="Your FrameTxt password">
                <PasswordInput id="sso-password" value={form.password} onChange={set("password")} autoComplete="current-password" />
              </Field>
              <Button type="submit" variant="primary" busy={busy === "connect"} disabled={!!busy || !ready}>
                {goesThere ? "Save and continue there" : staysLinked ? "Save" : "Save and connect"}
              </Button>
            </div>
            {error && (
              <p role="alert" className="text-sm text-failed">
                {error}
              </p>
            )}
          </Step>
        </form>
      )}
    </>
  );
}
