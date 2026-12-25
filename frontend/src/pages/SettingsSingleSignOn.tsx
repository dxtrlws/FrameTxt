// Settings → Sign-in and security → Single sign-on (OIDC): the section on that page, and its setup page.
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError } from "../api";
import { Link, navigate } from "../router";
import { Banner, Button, caps, copyText, cx, PageHeader, Spinner } from "../ui";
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
};

const ROUTE = "/api/auth/oidc";
const SECURITY_PAGE = "/settings/security";
export const SETUP_PAGE = `${SECURITY_PAGE}/single-sign-on`;
const INSECURE = "This address isn't encrypted (http://). Only use it on a network you trust.";

function useSingleSignOn() {
  const [sso, setSso] = useState<SingleSignOn | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  useEffect(() => {
    api
      .get<SingleSignOn>(ROUTE)
      .then(setSso)
      .catch((err) => setLoadError(err instanceof ApiError ? err.message : "Couldn't load this."));
  }, []);
  return { sso, loadError };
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

export function SingleSignOnSection() {
  const { sso, loadError } = useSingleSignOn();

  return (
    <div className="flex flex-col gap-3">
      <span className={caps}>Single sign-on (OIDC)</span>
      <div className="flex flex-wrap items-center gap-4 rounded-2xl bg-surface px-4 py-4 md:flex-nowrap md:px-5">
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
              <span className="text-[15px] font-semibold">{sso.saved ? sso.name : "Sign in with your own provider"}</span>
              <span className="text-xs leading-[18px] break-words text-muted">
                {sso.saved
                  ? "Its details are saved, but your account there isn't linked yet. You still sign in with your password."
                  : "Works with Pocket ID, Authentik, Authelia, Keycloak, Google and others. Your password keeps working."}
              </span>
              {sso.saved && sso.insecure && <span className="text-xs leading-[18px] text-stale">{INSECURE}</span>}
            </div>
            <Button onClick={() => navigate(SETUP_PAGE)}>{sso.saved ? "Change" : "Set up"}</Button>
          </>
        )}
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
  const { sso, loadError } = useSingleSignOn();
  const [form, setForm] = useState({ address: "", name: "", issuer: "", client_id: "", client_secret: "", password: "" });
  const [busy, setBusy] = useState<"test" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);

  useEffect(() => {
    if (sso) setForm((f) => ({ ...f, address: sso.address || window.location.origin, name: sso.name, issuer: sso.issuer, client_id: sso.client_id }));
  }, [sso]);

  const set = (key: keyof typeof form) => (value: string) => setForm((f) => ({ ...f, [key]: value }));
  const returnAddress = tidy(form.address) + (sso?.return_path ?? "");

  const copy = async () => {
    setCopied((await copyText(returnAddress)) ? "yes" : "no");
    window.setTimeout(() => setCopied(null), 2000);
  };

  const runTest = async () => {
    setBusy("test");
    setTest(null);
    try {
      const r = await api.post<{ host: string }>(`${ROUTE}/test`, { issuer: form.issuer });
      setTest({ ok: true, text: `Found the provider at ${r.host}` });
    } catch (err) {
      setTest({ ok: false, text: err instanceof ApiError ? err.message : "Couldn't test it." });
    }
    setBusy(null);
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy("save");
    setError(null);
    try {
      await api.put<SingleSignOn>(ROUTE, form);
      navigate(SECURITY_PAGE);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save.");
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
        <form onSubmit={save} className="flex flex-col gap-5">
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

          <Step number={3} title="Save" hint="This only saves the details. The sign-in page doesn't change yet.">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
              <Field id="sso-password" label="Your FrameTxt password">
                <PasswordInput id="sso-password" value={form.password} onChange={set("password")} autoComplete="current-password" />
              </Field>
              <Button type="submit" variant="primary" busy={busy === "save"} disabled={!!busy || !ready}>
                Save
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
