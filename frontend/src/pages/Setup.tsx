import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type Connected, type LibraryInfo, type PlexServerResource, type Replacing, type Status } from "../api";
import { navigate } from "../router";
import { inputClass, PasswordInput, RESET_COMMAND } from "./SignIn";
import { AiModelForm, MediaForm, TmdbForm } from "../SettingsForms";
import { lostList, ReplaceServerDialog } from "../ReplaceServerDialog";
import { JellyfinConnect } from "./SetupJellyfin";
import { ServerLogo } from "../ServerLogo";
import { Banner, Button, cx, Logo, Spinner, Toggle } from "../ui";

type Step = "account" | "server" | "plex" | "servers" | "manual" | "jellyfin" | "emby" | "tofa" | "libraries" | "tmdb" | "ai" | "media";

const ORDER = ["account", "server", "libraries", "tmdb", "ai", "media"];
const CONNECTING: Step[] = ["server", "plex", "servers", "manual", "jellyfin", "emby", "tofa"];
const railIndex = (s: Step) => (CONNECTING.includes(s) ? 1 : ORDER.indexOf(s));

/** Connect to a server, asking first when that replaces the connected one (the route says so with a 409). */
export type ConnectWith = (label: string, call: (replace: boolean) => Promise<Connected>) => Promise<void>;
/** Ask whether to replace the connected server; true when the user says yes. */
export type AskReplace = (replacing: Replacing, newLabel: string) => Promise<boolean>;

const RAIL: { id: string; label: string; optional?: boolean }[] = [
  { id: "account", label: "Your account" },
  { id: "server", label: "Connect your media server" },
  { id: "libraries", label: "TV libraries" },
  { id: "tmdb", label: "TMDB key", optional: true },
  { id: "ai", label: "Your AI model", optional: true },
  { id: "media", label: "Media folder", optional: true },
];

export function Setup({
  status,
  onChanged,
  accountOnly,
  onAccountMade,
}: {
  status: Status | null;
  onChanged: () => Promise<void>;
  /** No account yet: show only the first step (the rest needs signing in). */
  accountOnly?: boolean;
  onAccountMade?: () => void;
}) {
  const [step, setStep] = useState<Step>(() => {
    if (accountOnly) return "account";
    const asked = new URLSearchParams(window.location.search).get("step") as Step | null;
    const connecting: Step[] = ["server", "plex", "jellyfin", "emby", "tofa"];
    if (asked && connecting.includes(asked)) return asked;
    if (asked && ["tmdb", "ai", "media", "libraries"].includes(asked)) return status?.server ? asked : "server";
    return status?.server ? "libraries" : "server";
  });
  const [error, setError] = useState<string | null>(null);
  const [libraries, setLibraries] = useState<LibraryInfo[] | null>(null);
  const [switched, setSwitched] = useState<Connected["switched"]>(null);
  const [servers, setServers] = useState<PlexServerResource[]>([]);
  const [ask, setAsk] = useState<{ replacing: Replacing; label: string; answer: (yes: boolean) => void } | null>(null);
  const label = status?.server?.label ?? "your server";

  // A "yes" holds for that server while this page is open, so a mistyped password doesn't ask again.
  const replaceOk = useRef<string | null>(null);
  const askReplace: AskReplace = (replacing, newLabel) => {
    const key = `${replacing.kind}:${replacing.name}:${newLabel}`;
    if (replaceOk.current === key) return Promise.resolve(true);
    return new Promise((resolve) =>
      setAsk({
        replacing,
        label: newLabel,
        answer: (yes) => {
          setAsk(null);
          if (yes) replaceOk.current = key;
          resolve(yes);
        },
      }),
    );
  };

  const connectWith: ConnectWith = async (newLabel, call) => {
    let res: Connected;
    try {
      res = await call(false);
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 409 && e.replacing)) throw e;
      if (!(await askReplace(e.replacing, newLabel))) return;
      res = await call(true);
    }
    await connected(res.libraries, res.switched);
  };

  const railState = (id: string) => {
    const i = ORDER.indexOf(id);
    const cur = railIndex(step);
    return i < cur ? "done" : i === cur ? "current" : "todo";
  };
  const current = RAIL.findIndex((item) => railState(item.id) === "current");
  const finish = async () => {
    await onChanged();
    navigate("/", true);
  };

  const connected = async (libs: LibraryInfo[], switched?: Connected["switched"]) => {
    setLibraries(libs);
    setSwitched(switched ?? null);
    setError(null);
    setStep("libraries");
    await onChanged();
  };

  return (
    <div
      className="flex min-h-view flex-col gap-6 px-4 pt-6 pb-[calc(32px+env(safe-area-inset-bottom))] md:px-8 md:pt-10 lg:flex-row lg:items-center lg:justify-center lg:gap-[72px] lg:px-10 lg:py-16"
      style={{ background: "radial-gradient(ellipse 70% 60% at 30% 20%, rgba(242,162,58,0.08), transparent 70%), var(--color-ground)" }}
    >
      {/* Phone and tablet: the steps as a bar across the top */}
      <div className="flex w-full max-w-[640px] flex-col gap-4 self-center lg:hidden">
        <Logo size={22} />
        <div className="flex gap-1.5">
          {RAIL.map((item) => {
            const state = railState(item.id);
            return (
              <span
                key={item.id}
                className={cx("h-1 flex-1 rounded-full", state === "done" ? "bg-approved" : state === "current" ? "bg-accent" : "bg-raised")}
              />
            );
          })}
        </div>
        {current >= 0 && (
          <span className="label-caps">
            Step {current + 1} of {RAIL.length} · {RAIL[current].label}
            {RAIL[current].optional && <span className="text-subtle/70"> · optional</span>}
          </span>
        )}
      </div>

      <div className="hidden w-[300px] flex-col gap-9 lg:flex">
        <div className="flex flex-col gap-3">
          <Logo size={30} />
          <p className="text-sm leading-[21px] text-muted">
            Six quick steps. Only the first three are required; the rest make the cards better.
          </p>
        </div>
        <ol className="flex flex-col gap-0.5">
          {RAIL.map((item, i) => {
            const state = railState(item.id);
            return (
              <li key={item.id} className="flex items-center gap-3.5 py-2.5">
                <span
                  className={cx(
                    "flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-full font-mono text-[11px]",
                    state === "done" && "bg-approved text-ground",
                    state === "current" && "border-2 border-accent font-semibold text-accent",
                    state === "todo" && "border border-line text-muted",
                  )}
                >
                  {state === "done" ? "✓" : i + 1}
                </span>
                <span className={cx("text-sm", state === "current" ? "font-semibold text-text" : state === "done" ? "text-text" : "text-muted")}>
                  {item.label}
                </span>
                {item.optional && state === "todo" && <span className="ml-auto font-mono text-[10px] tracking-wider text-muted/60 uppercase">optional</span>}
              </li>
            );
          })}
        </ol>
      </div>

      <div className="flex w-full max-w-[640px] flex-col gap-6 self-center md:rounded-2xl md:border md:border-line md:bg-surface md:p-10 md:shadow-[0_30px_80px_rgba(0,0,0,0.45)] lg:w-[640px]">
        {step === "account" && <AccountStep onMade={() => onAccountMade?.()} />}
        {step === "server" && (
          <ChooseServer
            onPick={(kind) => {
              setError(null);
              setStep(kind);
            }}
          />
        )}
        {step === "plex" && (
          <PlexSignIn
            onServers={(list) => {
              setServers(list);
              setStep("servers");
            }}
            onManual={() => setStep("manual")}
            onBack={() => setStep("server")}
            setError={setError}
          />
        )}
        {step === "servers" && (
          <ServerPick servers={servers} connectWith={connectWith} onManual={() => setStep("manual")} setError={setError} />
        )}
        {step === "manual" && <ManualConnect connectWith={connectWith} onBack={() => setStep("plex")} setError={setError} />}
        {(step === "jellyfin" || step === "emby" || step === "tofa") && (
          <JellyfinConnect
            key={step}
            kind={step}
            connectWith={connectWith}
            askReplace={askReplace}
            onConnected={connected}
            onBack={() => {
              setError(null);
              setStep("server");
            }}
            setError={setError}
          />
        )}
        {step === "libraries" && (
          <LibraryPick
            initial={libraries}
            switched={switched}
            serverLabel={label}
            onChangeServer={() => setStep("server")}
            onDone={async () => {
              await onChanged();
              setStep("tmdb");
            }}
            setError={setError}
          />
        )}
        {step === "tmdb" && (
          <OptionalStep n={4} title="Add a TMDB key" onBack={() => setStep("libraries")} onNext={() => setStep("ai")}>
            <p className="text-sm leading-[21px] text-muted">
              {status?.server?.kind === "plex"
                ? "The Movie Database has official episode stills, often sharper than Plex's thumbnails. Skip this and FrameTxt uses Plex's thumbnails and frames from your video files."
                : "The Movie Database has official episode stills. Skip this and FrameTxt uses frames from your video files."}
            </p>
            <TmdbForm />
          </OptionalStep>
        )}
        {step === "ai" && (
          <OptionalStep n={5} title="Bring your own AI model" onBack={() => setStep("tmdb")} onNext={() => setStep("media")}>
            <p className="text-sm leading-[21px] text-muted">
              FrameTxt uses it to read the title lettering off a show's poster. Any model that can
              read images works. Where the text goes is decided by the built-in rules unless you turn on AI placement later in
              Settings.
            </p>
            <AiModelForm primary={false} onSaved={() => setStep("media")} />
          </OptionalStep>
        )}
        {step === "media" && (
          <OptionalStep n={6} title="Your media folder" onBack={() => setStep("ai")} onNext={finish} last>
            <p className="text-sm leading-[21px] text-muted">
              With your TV folders mounted read-only, FrameTxt can grab frames from the video files when no good still
              exists. Your first sync is running in the background, so Detect works once it has read a few episodes.
            </p>
            <MediaForm />
          </OptionalStep>
        )}
        {error && (
          <p role="alert" className="rounded-lg border border-failed/40 bg-failed/10 px-4 py-3 text-sm text-text">
            {error}
          </p>
        )}
      </div>
      {ask && (
        <ReplaceServerDialog replacing={ask.replacing} newLabel={ask.label} onKeep={() => ask.answer(false)} onReplace={() => ask.answer(true)} />
      )}
    </div>
  );
}

const CHEVRON = (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden className="shrink-0 text-muted">
    <path d="M6 3.5 10.5 8 6 12.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

type ServerChoice = "plex" | "jellyfin" | "emby" | "tofa";

const SERVER_KINDS: { kind: ServerChoice; name: string; hint: string }[] = [
  { kind: "plex", name: "Plex", hint: "Sign in with your Plex account, or enter the address and a token." },
  { kind: "jellyfin", name: "Jellyfin", hint: "Sign in as an admin with Quick Connect, a password or an API key." },
  { kind: "emby", name: "Emby", hint: "Sign in as an admin with a password or an API key." },
  { kind: "tofa", name: "Tofa", hint: "Connect with an API key that can change artwork." },
];

function ChooseServer({ onPick }: { onPick: (kind: ServerChoice) => void }) {
  return (
    <>
      <StepHead n={2} title="Connect your media server">
        FrameTxt reads your episodes from it and sends finished cards back.
      </StepHead>
      <div className="flex flex-col gap-2">
        {SERVER_KINDS.map((s) => (
          <button
            key={s.name}
            onClick={() => onPick(s.kind)}
            className="flex items-center gap-4 rounded-lg border border-line px-4 py-3.5 text-left transition-colors hover:border-accent/60 hover:bg-raised/50"
          >
            <ServerLogo kind={s.kind} />
            <span className="flex flex-1 flex-col gap-1">
              <span className="text-sm font-semibold">{s.name}</span>
              <span className="text-xs text-muted">{s.hint}</span>
            </span>
            {CHEVRON}
          </button>
        ))}
      </div>
    </>
  );
}

export function StepHead({ n, title, children }: { n: number; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-2.5">
      <span className="label-caps text-accent!">Step {n} of 6</span>
      <h1 className="font-display text-[30px] leading-8 font-extrabold tracking-[-0.03em]">{title}</h1>
      {children && <p className="text-sm leading-[21px] text-muted">{children}</p>}
    </div>
  );
}

function OptionalStep({
  n,
  title,
  onBack,
  onNext,
  last,
  children,
}: {
  n: number;
  title: string;
  onBack: () => void;
  onNext: () => void;
  last?: boolean;
  children: ReactNode;
}) {
  return (
    <>
      <StepHead n={n} title={title} />
      {children}
      <div className="flex items-center justify-between border-t border-line pt-5">
        <button className="text-sm text-muted hover:text-text" onClick={onBack}>
          ← Back
        </button>
        <div className="flex items-center gap-4">
          <button className="text-sm text-muted hover:text-text" onClick={onNext}>
            Skip for now
          </button>
          <Button variant="primary" onClick={onNext}>
            {last ? "Finish" : "Continue"}
          </Button>
        </div>
      </div>
    </>
  );
}

function PlexSignIn({
  onServers,
  onManual,
  onBack,
  setError,
}: {
  onServers: (s: PlexServerResource[]) => void;
  onManual: () => void;
  onBack: () => void;
  setError: (e: string | null) => void;
}) {
  const [waiting, setWaiting] = useState(false);
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const cancelled = useRef(false);

  useEffect(() => () => void (cancelled.current = true), []);

  const signIn = async () => {
    setError(null);
    // Open the window straight away so pop-up blockers allow it, then point it at Plex.
    const popup = window.open("", "frametxt-plex", "width=620,height=760");
    setWaiting(true);
    try {
      const pin = await api.post<{ id: number; auth_url: string }>("/api/plex/pin");
      setAuthUrl(pin.auth_url);
      if (popup) popup.location.href = pin.auth_url;
      const deadline = Date.now() + 5 * 60_000;
      while (!cancelled.current && Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2000));
        const res = await api.get<{ authorized: boolean }>(`/api/plex/pin/${pin.id}`);
        if (res.authorized) {
          popup?.close();
          const { servers } = await api.get<{ servers: PlexServerResource[] }>("/api/plex/servers");
          if (!servers.length) {
            setError("Your Plex account doesn't have any servers FrameTxt can see. You can enter the address by hand instead.");
            setWaiting(false);
            return;
          }
          onServers(servers);
          return;
        }
      }
      if (!cancelled.current) setError("The Plex sign-in timed out. Try again.");
    } catch (e) {
      popup?.close();
      setError(e instanceof ApiError ? e.message : "Sign-in failed.");
    }
    setWaiting(false);
  };

  return (
    <>
      <StepHead n={2} title="Connect Plex">
        Sign in with your Plex account and FrameTxt finds your server. It reads your TV libraries and, later, uploads the
        episode thumbnails you approve.
      </StepHead>
      <div className="flex flex-col items-start gap-4">
        <Button variant="primary" onClick={signIn} busy={waiting}>
          {waiting ? "Waiting for Plex…" : "Sign in with Plex"}
        </Button>
        {waiting && authUrl && (
          <p className="text-xs text-muted">
            Plex sign-in didn't open?{" "}
            <a className="text-text underline" href={authUrl} target="_blank" rel="noreferrer">
              Open it here
            </a>
            .
          </p>
        )}
      </div>
      <div className="flex items-center justify-between border-t border-line pt-5">
        <button className="text-sm text-muted hover:text-text" onClick={onBack}>
          ← Choose another server
        </button>
        <button className="text-sm text-muted underline-offset-4 hover:text-text hover:underline" onClick={onManual}>
          Enter the address and token by hand
        </button>
      </div>
    </>
  );
}

function ServerPick({
  servers,
  connectWith,
  onManual,
  setError,
}: {
  servers: PlexServerResource[];
  connectWith: ConnectWith;
  onManual: () => void;
  setError: (e: string | null) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);

  const connect = async (s: PlexServerResource) => {
    setBusy(s.machine_id);
    setError(null);
    try {
      await connectWith("Plex", (replace) =>
        api.post<Connected>(`/api/plex/servers/${encodeURIComponent(s.machine_id)}/connect${replace ? "?replace=true" : ""}`),
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't connect to that server.");
    }
    setBusy(null);
  };

  return (
    <>
      <StepHead n={2} title="Pick your server">
        These servers are on your Plex account. FrameTxt tries the local address first.
      </StepHead>
      <div className="flex flex-col gap-2">
        {servers.map((s) => (
          <div key={s.machine_id} className="flex items-center gap-4 rounded-lg border border-line px-4 py-3.5">
            <div className="flex flex-1 flex-col gap-1">
              <span className="text-sm font-semibold">{s.name}</span>
              <span className="font-mono text-[11px] text-muted">
                {s.owned ? "Your server" : "Shared with you"}
                {s.version ? ` · ${s.version}` : ""} · {s.connections.filter((c) => !c.relay).length} addresses
              </span>
            </div>
            <Button variant={servers.length === 1 ? "primary" : "secondary"} busy={busy === s.machine_id} disabled={!!busy} onClick={() => connect(s)}>
              Connect
            </Button>
          </div>
        ))}
      </div>
      <button className="self-start text-sm text-muted underline-offset-4 hover:text-text hover:underline" onClick={onManual}>
        Enter the server address by hand instead
      </button>
    </>
  );
}

function ManualConnect({
  connectWith,
  onBack,
  setError,
}: {
  connectWith: ConnectWith;
  onBack: () => void;
  setError: (e: string | null) => void;
}) {
  const [url, setUrl] = useState("http://");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await connectWith("Plex", (replace) => api.post<Connected>("/api/plex/manual", { base_url: url, token, replace }));
    } catch (err) {
      setError(
        err instanceof ApiError && err.kind === "unauthorized"
          ? "Plex answered, but refused that token. Check it and try again."
          : err instanceof ApiError
            ? err.message
            : "Couldn't connect.",
      );
    }
    setBusy(false);
  };

  const field = "rounded-lg border border-line bg-raised px-3 py-2.5 font-mono text-sm text-text outline-none focus:border-accent";
  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <StepHead n={2} title="Connect by address">
        Use the address FrameTxt's container can reach, for example http://192.168.1.10:32400. Your Plex token is in Plex
        Web: open any item's menu, Get Info, View XML, and copy the X-Plex-Token value from the address.
      </StepHead>
      <label className="flex flex-col gap-2">
        <span className="text-xs text-muted">Server address</span>
        <input className={field} value={url} onChange={(e) => setUrl(e.target.value)} required autoFocus />
      </label>
      <label className="flex flex-col gap-2">
        <span className="text-xs text-muted">Plex token</span>
        <input className={field} type="password" value={token} onChange={(e) => setToken(e.target.value)} required autoComplete="off" />
      </label>
      <div className="flex items-center justify-between pt-1">
        <button type="button" className="text-sm text-muted hover:text-text" onClick={onBack}>
          ← Back
        </button>
        <Button variant="primary" type="submit" busy={busy}>
          Connect
        </Button>
      </div>
    </form>
  );
}

function LibraryPick({
  initial,
  switched,
  serverLabel,
  onChangeServer,
  onDone,
  setError,
}: {
  initial: LibraryInfo[] | null;
  switched?: Connected["switched"];
  serverLabel: string;
  onChangeServer: () => void;
  onDone: () => Promise<void>;
  setError: (e: string | null) => void;
}) {
  const [libs, setLibs] = useState<LibraryInfo[] | null>(initial);
  const [chosen, setChosen] = useState<Set<number>>(new Set((initial ?? []).filter((l) => l.enabled).map((l) => l.id)));
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (initial) return;
    api
      .get<{ libraries: LibraryInfo[]; plex_error: { message: string } | null }>("/api/libraries?refresh=true")
      .then((res) => {
        setLibs(res.libraries);
        setChosen(new Set(res.libraries.filter((l) => l.enabled).map((l) => l.id)));
        if (res.plex_error) setError(`Showing the last known libraries: ${res.plex_error.message}`);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load libraries."));
  }, [initial, setError]);

  const start = async () => {
    if (!libs) return;
    setBusy(true);
    setError(null);
    try {
      await api.put("/api/libraries", { libraries: libs.map((l) => ({ id: l.id, enabled: chosen.has(l.id) })) });
      await api.post("/api/sync");
      await onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
      setBusy(false);
    }
  };

  return (
    <>
      <StepHead n={3} title="Pick your TV libraries">
        FrameTxt only reads the libraries you switch on. Movie libraries aren't listed: FrameTxt works on episode
        thumbnails.
      </StepHead>
      {switched && (switched.cards > 0 || switched.lost_cards > 0) && (
        <Banner tone="info" title={`Kept ${switched.cards} ${switched.cards === 1 ? "card" : "cards"} from your old server`}>
          {switched.cards > 0 && `Libraries with those shows are switched on. `}
          {switched.to_send > 0 && `${switched.to_send} ${switched.to_send === 1 ? "card was" : "cards were"} sent before: send ${switched.to_send === 1 ? "it" : "them"} again from Ready to send. `}
          {switched.lost_cards > 0 &&
            `${switched.lost_cards} ${switched.lost_cards === 1 ? "card" : "cards"} went: ${serverLabel} doesn't have ${
              switched.lost_show_count > 0 ? lostList(switched) : "those episodes"
            }.`}
        </Banner>
      )}
      {!libs ? (
        <div className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Reading libraries from {serverLabel}…
        </div>
      ) : libs.length === 0 ? (
        <p className="text-sm text-muted">This server has no TV libraries.</p>
      ) : (
        <div className="flex flex-col gap-2">
          {libs.map((lib) => (
            <div key={lib.id} className="flex items-center gap-4 rounded-lg border border-line px-4 py-3.5">
              <span className="flex-1 text-sm font-medium">{lib.title}</span>
              <Toggle
                label={`Include ${lib.title}`}
                checked={chosen.has(lib.id)}
                onChange={(on) => {
                  const next = new Set(chosen);
                  if (on) next.add(lib.id);
                  else next.delete(lib.id);
                  setChosen(next);
                }}
              />
            </div>
          ))}
        </div>
      )}
      <div className="flex items-center justify-between pt-1">
        <button className="text-sm text-muted hover:text-text" onClick={onChangeServer}>
          ← Use a different server
        </button>
        <Button variant="primary" onClick={start} busy={busy} disabled={!chosen.size}>
          Start sync and continue
        </Button>
      </div>
    </>
  );
}

function strength(pw: string): { score: number; label: string } {
  if (!pw) return { score: 0, label: "" };
  if (pw.length < 10) return { score: 1, label: `Too short · ${pw.length} of 10 characters` };
  const kinds = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  const score = Math.min(4, 1 + (pw.length >= 12 ? 1 : 0) + (pw.length >= 16 ? 1 : 0) + (kinds >= 3 ? 1 : 0));
  return { score, label: `${["", "Weak", "Fair", "Strong", "Very strong"][score]} · ${pw.length} characters` };
}

function AccountStep({ onMade }: { onMade: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const s = strength(password);
  const matches = again.length > 0 && again === password;
  const ready = username.trim().length > 0 && password.length >= 10 && matches;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/auth/setup", { username: username.trim(), password, remember: true });
      onMade();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't make the account.");
      setBusy(false);
    }
  };

  const colour = s.score <= 1 ? "bg-failed" : s.score === 2 ? "bg-stale" : "bg-approved";
  const text = s.score <= 1 ? "text-failed" : s.score === 2 ? "text-stale" : "text-approved";
  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <StepHead n={1} title="Make your account">
        You'll sign in with this to use FrameTxt. It stays on this server; nothing is sent anywhere.
      </StepHead>
      <div className="flex flex-col gap-4">
        <label className="flex flex-col gap-2 text-xs text-muted" htmlFor="setup-user">
          Username
          <input
            id="setup-user"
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
          <label htmlFor="setup-password">Password</label>
          <PasswordInput id="setup-password" value={password} onChange={setPassword} autoComplete="new-password" />
          {password && (
            <div className="flex items-center gap-2.5" aria-live="polite">
              <div className="flex flex-1 gap-1">
                {[1, 2, 3, 4].map((i) => (
                  <span key={i} className={cx("h-1 flex-1 rounded-full", i <= s.score ? colour : "bg-line")} />
                ))}
              </div>
              <span className={cx("text-xs", text)}>{s.label}</span>
            </div>
          )}
        </div>
        <div className="flex flex-col gap-2 text-xs text-muted">
          <label htmlFor="setup-again">Password again</label>
          <PasswordInput id="setup-again" value={again} onChange={setAgain} autoComplete="new-password" invalid={again.length > 0 && !matches} />
          {again && <span className={cx("text-xs", matches ? "text-approved" : "text-failed")}>{matches ? "✓ Matches" : "Doesn't match yet"}</span>}
        </div>
      </div>
      <p className="flex gap-3 rounded-lg border border-line bg-raised/70 px-4 py-3.5 text-xs leading-[18px] text-muted">
        <span className="font-mono text-accent">i</span>
        <span>
          At least 10 characters. There's no email reset: if you forget it, run{" "}
          <code className="font-mono text-text">{RESET_COMMAND}</code> in the container.
        </span>
      </p>
      {error && (
        <p role="alert" className="rounded-lg border border-failed/40 bg-failed/10 px-4 py-3 text-sm text-text">
          {error}
        </p>
      )}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" busy={busy} disabled={!ready}>
          Make account and continue
        </Button>
      </div>
    </form>
  );
}
