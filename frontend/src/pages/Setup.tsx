// First-time setup: six steps, of which the last three can wait. Designs: Paper, page "28 shadcn rebuild", frames 16 to 25.
import { Check } from "lucide-react";
import { useEffect, useRef, useState, type ComponentProps, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type AIModel, type Connected, type LibraryInfo, type PlexServerResource, type Status } from "../api";
import { BlurFade } from "../components/magicui/blur-fade";
import { usePlexSignIn } from "../plexSignIn";
import { navigate } from "../router";
import { AiModelForm, MediaForm, TmdbForm } from "../SettingsForms";
import { Button, cx, Logo, Spinner, Toggle } from "../ui";
import { JellyfinConnect, PlexAddress, ServerKinds, type AnyServer } from "./ConnectServer";
import { Block, Dot, FieldRow, input, message, Problem, Row } from "./SettingsParts";
import { OptionalStep, SetupFooter, SetupSection, StepHead, type SetupNav } from "./SetupParts";
import { PasswordInput, RESET_COMMAND } from "./SignIn";

const STEPS = [
  { id: "account", label: "Your account" },
  { id: "server", label: "Media server" },
  { id: "libraries", label: "TV libraries" },
  { id: "tmdb", label: "TMDB key", optional: true },
  { id: "ai", label: "AI model", optional: true },
  { id: "media", label: "Media folder", optional: true },
] as const;
type Step = (typeof STEPS)[number]["id"];

/** `?step=`: a step, or a kind of server for the server step. Everything after it needs a server. */
function firstStep(status: Status | null): { step: Step; kind: AnyServer } {
  const connected = status?.server?.kind as AnyServer | undefined;
  const asked = new URLSearchParams(window.location.search).get("step") ?? "";
  if (["plex", "jellyfin", "emby", "tofa"].includes(asked)) return { step: "server", kind: asked as AnyServer };
  const kind = connected ?? "plex";
  if (!connected || asked === "server") return { step: "server", kind };
  return { step: ["tmdb", "ai", "media"].includes(asked) ? (asked as Step) : "libraries", kind };
}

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
  const [first] = useState(() => firstStep(status));
  const [step, setStep] = useState<Step>(accountOnly ? "account" : first.step);
  const [kind, setKind] = useState(first.kind);
  const [libraries, setLibraries] = useState<LibraryInfo[] | null>(null);
  const content = useRef<HTMLDivElement>(null);
  const current = STEPS.findIndex((s) => s.id === step);

  // The button that was pressed is gone: the keyboard, and a screen reader, go on from the new step's top. The account's
  // first field has the keyboard already.
  useEffect(() => {
    if (step === "account") return;
    window.scrollTo(0, 0);
    content.current?.focus({ preventScroll: true });
  }, [step]);

  const finish = async () => {
    await onChanged();
    navigate("/", true);
  };
  const syncing = status?.sync?.status === "queued" || status?.sync?.status === "running";

  return (
    <div className="mx-auto flex min-h-view w-full max-w-[620px] flex-col gap-6 px-4 pt-6 pb-[calc(32px+env(safe-area-inset-bottom))] md:pt-10 lg:max-w-[1048px] lg:flex-row lg:gap-[88px] lg:px-10 lg:pt-[120px] lg:pb-16">
      {/* Phone and tablet: the steps as a bar across the top */}
      <div className="flex flex-col gap-4 lg:hidden">
        <div className="flex items-center justify-between gap-4">
          <Logo size={20} />
          <span className="text-[13px] text-muted">
            Step {current + 1} of {STEPS.length}
          </span>
        </div>
        <div className="flex gap-1.5" aria-hidden>
          {STEPS.map((s, i) => (
            <span key={s.id} className={cx("h-1 flex-1 rounded-full", i < current ? "bg-approved" : i === current ? "bg-accent" : "bg-edge")} />
          ))}
        </div>
      </div>

      <div className="hidden w-[260px] shrink-0 flex-col gap-11 lg:flex">
        <Logo size={28} />
        <ol className="flex flex-col gap-[22px]">
          {STEPS.map((s, i) => (
            <li key={s.id} aria-current={i === current ? "step" : undefined} className="flex items-center gap-3.5 text-sm leading-5">
              <span
                className={cx(
                  "flex size-[26px] shrink-0 items-center justify-center rounded-full text-[13px] font-semibold",
                  i < current ? "bg-raised text-approved" : i === current ? "bg-primary text-primary-foreground" : "border border-edge text-muted",
                )}
              >
                {i < current ? <Check className="size-3.5" strokeWidth={2.5} role="img" aria-label="Done" /> : i + 1}
              </span>
              <span className={i === current ? "font-semibold" : i < current ? "font-medium text-soft" : "font-medium text-muted"}>{s.label}</span>
              {"optional" in s && i > current && <span className="ml-auto text-xs text-muted">Optional</span>}
            </li>
          ))}
        </ol>
        <p className="text-[13px] leading-[19px] text-muted">The first three get you going. The rest make the cards better, and can wait: they're in Settings too.</p>
      </div>

      <div ref={content} tabIndex={-1} className="min-w-0 flex-1 outline-none">
        <BlurFade key={step} className="flex flex-col gap-6">
          {step === "account" && <AccountStep onMade={() => onAccountMade?.()} />}
          {step === "server" && (
            <ServerStep
              kind={kind}
              setKind={setKind}
              onBack={status?.server ? () => setStep("libraries") : undefined}
              onConnected={async (libs) => {
                setLibraries(libs);
                setStep("libraries");
                await onChanged();
              }}
            />
          )}
          {step === "libraries" && (
            <LibraryStep
              key={status?.server?.base_url} // another server has other libraries
              initial={libraries}
              serverLabel={status?.server?.label ?? "your server"}
              onChangeServer={() => setStep("server")}
              onDone={async () => {
                await onChanged();
                setLibraries(null); // coming back reads what's on now
                setStep("tmdb");
              }}
            />
          )}
          {step === "tmdb" && (
            <>
              <StepHead title="Add a TMDB key">
                {status?.server?.kind === "plex"
                  ? "The Movie Database has official episode stills, often sharper than Plex's thumbnails. Without a key, FrameTxt uses Plex's thumbnails and frames from your video files."
                  : "The Movie Database has official episode stills. Without a key, FrameTxt uses frames from your video files."}
              </StepHead>
              <TmdbForm setup={{ onBack: () => setStep("libraries"), onNext: () => setStep("ai") }} />
            </>
          )}
          {step === "ai" && (
            <>
              <StepHead title="Bring your own AI model">
                FrameTxt uses it to read the title lettering off a show's poster. Any model that can read images works. Built-in rules decide where the text goes, unless you turn on AI placement later in Settings.
              </StepHead>
              <AiStep nav={{ onBack: () => setStep("tmdb"), onNext: () => setStep("media") }} />
            </>
          )}
          {step === "media" && (
            <>
              <StepHead title="Your media folder">With your TV folders mounted read-only, FrameTxt can take a frame from the video when there's no good still.</StepHead>
              <MediaForm
                setup={{
                  onBack: () => setStep("ai"),
                  onNext: finish,
                  last: true,
                  note: syncing && (
                    <p className="flex items-center gap-3 text-[13px] leading-[18px] text-muted">
                      <Dot tone="bg-review" />
                      Your first sync is running in the background.
                    </p>
                  ),
                }}
              />
            </>
          )}
        </BlurFade>
      </div>
    </div>
  );
}

/** Which server, and signing in to it, on one page. */
function ServerStep({ kind, setKind, onBack, onConnected }: { kind: AnyServer; setKind: (kind: AnyServer) => void; onBack?: () => void; onConnected: (libs: LibraryInfo[]) => Promise<void> }) {
  const [error, setError] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const going = { onConnected, setError, connecting, setConnecting };
  return (
    <>
      <StepHead title="Connect your media server">FrameTxt reads your episodes from it and sends finished cards back. You can add more servers later.</StepHead>
      <SetupSection>
        <Block className="py-4 @lg:py-5">
          <ServerKinds
            kind={kind}
            disabled={connecting}
            onPick={(k) => {
              setError(null);
              setKind(k);
            }}
          />
        </Block>
        {kind === "plex" ? <PlexConnect {...going} /> : <JellyfinConnect key={kind} kind={kind} {...going} />}
        <Problem text={error} />
      </SetupSection>
      {onBack && <SetupFooter onBack={onBack} busy={connecting} />}
    </>
  );
}

type PlexGoing = ComponentProps<typeof PlexAddress>;

/** Signing in with a Plex account, or typing an address and a token. */
function PlexConnect(going: PlexGoing) {
  const [byHand, setByHand] = useState<boolean | null>(null);
  const swap = (to: boolean) => {
    going.setError(null);
    setByHand(to);
  };
  return byHand ? <PlexAddress {...going} onBack={() => swap(false)} /> : <PlexAccount {...going} autoFocus={byHand === false} onByHand={() => swap(true)} />;
}

/** Signing in with a Plex account, then picking one of its servers. */
function PlexAccount({ onConnected, setError, setConnecting, autoFocus, onByHand }: PlexGoing & { autoFocus: boolean; onByHand: () => void }) {
  const plex = usePlexSignIn(setError);
  const [reading, setReading] = useState(false);
  const [servers, setServers] = useState<PlexServerResource[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => void (gone.current = true);
  }, []);
  const waiting = plex.waiting || reading;

  const signIn = async () => {
    if (!(await plex.signIn())) return;
    setReading(true);
    try {
      const { servers } = await api.get<{ servers: PlexServerResource[] }>("/api/plex/servers");
      if (gone.current) return;
      if (servers.length) setServers(servers);
      else setError("Your Plex account doesn't have any servers FrameTxt can see. You can use an address and token instead.");
    } catch (e) {
      if (!gone.current) setError(message(e, "Sign-in failed."));
    }
    setReading(false);
  };

  const connect = async (s: PlexServerResource) => {
    setBusy(s.machine_id);
    setConnecting(true);
    setError(null);
    try {
      const r = await api.post<Connected>(`/api/plex/servers/${encodeURIComponent(s.machine_id)}/connect`);
      await onConnected?.(r.libraries);
    } catch (e) {
      setError(message(e, "Couldn't connect to that server."));
    }
    setConnecting(false);
    setBusy(null);
  };

  const hand = (
    <Button type="button" variant="ghost" disabled={!!busy} onClick={onByHand}>
      Use an address and token
    </Button>
  );
  if (servers)
    return (
      <>
        <Block className="flex flex-col gap-0.5">
          <span className="text-sm leading-5 font-semibold">Pick your server</span>
          <span className="text-[13px] leading-[19px] text-muted">These are on your Plex account. FrameTxt tries the local address first.</span>
        </Block>
        {servers.map((s) => {
          const addresses = s.connections.filter((c) => !c.relay).length;
          return (
            <Row
              key={s.machine_id}
              title={s.name}
              note={`${s.owned ? "Your server" : "Shared with you"}${s.version ? ` · ${s.version}` : ""} · ${addresses} ${addresses === 1 ? "address" : "addresses"}`}
            >
              <Button type="button" variant={servers.length === 1 ? "primary" : "secondary"} busy={busy === s.machine_id} disabled={!!busy} onClick={() => connect(s)}>
                Connect
              </Button>
            </Row>
          );
        })}
        <Block className="py-2 [&>button]:-ml-3.5">{hand}</Block>
      </>
    );
  return (
    <Block className="flex flex-col gap-4 py-5">
      <div className="flex flex-col gap-0.5">
        <span className="text-sm leading-5 font-semibold">Sign in with your Plex account</span>
        <span className="text-[13px] leading-[19px] text-muted">FrameTxt finds your server by itself. It never sees your Plex password.</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="primary" onClick={signIn} busy={waiting} autoFocus={autoFocus}>
          {waiting ? "Waiting for Plex…" : "Sign in with Plex"}
        </Button>
        {hand}
      </div>
      {waiting && plex.authUrl && (
        <p className="text-[13px] leading-[19px] text-muted">
          Plex sign-in didn't open?{" "}
          <a className="text-text underline" href={plex.authUrl} target="_blank" rel="noreferrer">
            Open it here
          </a>
          .
        </p>
      )}
    </Block>
  );
}

function LibraryStep({ initial, serverLabel, onChangeServer, onDone }: { initial: LibraryInfo[] | null; serverLabel: string; onChangeServer: () => void; onDone: () => Promise<void> }) {
  const [error, setError] = useState<string | null>(null);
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
      <StepHead title="Pick your TV libraries">FrameTxt only reads the ones you turn on. Movies aren't listed: it works on episode thumbnails.</StepHead>
      <SetupSection>
        {!libs ? (
          !error && (
            <Block className="flex items-center gap-3 text-sm text-muted">
              <Spinner /> Reading libraries from {serverLabel}…
            </Block>
          )
        ) : libs.length === 0 ? (
          <Block className="text-sm text-muted">This server has no TV libraries.</Block>
        ) : (
          libs.map((lib) => (
            <Row key={lib.id} title={lib.title}>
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
            </Row>
          ))
        )}
        <Problem text={error} />
      </SetupSection>
      <SetupFooter back="Use another server" onBack={onChangeServer} busy={busy}>
        <Button type="button" variant="primary" onClick={start} busy={busy} disabled={!chosen.size}>
          Start the sync and continue
        </Button>
      </SetupFooter>
    </>
  );
}

/** The model that's already there, when setup is opened again, or a form for the first one. */
function AiStep({ nav }: { nav: SetupNav }) {
  const [model, setModel] = useState<AIModel | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const load = () => {
    setError(null);
    api.get<{ models: AIModel[] }>("/api/ai-models").then(
      (r) => setModel(r.models.find((m) => m.is_default) ?? r.models[0] ?? null),
      (e) => setError(message(e, "Couldn't load your AI models.")),
    );
  };
  useEffect(load, []);
  if (model === null) return <AiModelForm setup={nav} />;
  return (
    <OptionalStep nav={nav} unsaved={!model} ready={false} busy={false} onSave={() => undefined}>
      {model ? (
        <Row title={model.name} note={model.supports_vision ? "Saved. You can change it, or add another, in Settings." : "Saved, but it couldn't read the test image, so FrameTxt won't use it. You can change it in Settings."}>
          <Dot tone={model.supports_vision ? "bg-approved" : "bg-stale"} />
        </Row>
      ) : error ? (
        <Row title={<span role="alert">{error}</span>}>
          <Button type="button" onClick={load}>
            Try again
          </Button>
        </Row>
      ) : (
        <Block>
          <Spinner className="text-muted" />
        </Block>
      )}
    </OptionalStep>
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
  const under = (children: ReactNode) => <span className="flex items-center gap-3 text-xs leading-[18px]">{children}</span>;
  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <StepHead title="Make your account">You'll sign in with this to use FrameTxt. It stays on this server.</StepHead>
      <SetupSection>
        <FieldRow label="Username" htmlFor="setup-user">
          <input
            id="setup-user"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            autoFocus
            className={input}
          />
        </FieldRow>
        <FieldRow label="Password" htmlFor="setup-password">
          <PasswordInput id="setup-password" value={password} onChange={setPassword} autoComplete="new-password" />
          <div aria-live="polite">
            {under(
              password ? (
                <>
                  <span className="flex flex-1 gap-1" aria-hidden>
                    {[1, 2, 3, 4].map((i) => (
                      <span key={i} className={cx("h-1 flex-1 rounded-full", i <= s.score ? colour : "bg-raised")} />
                    ))}
                  </span>
                  <span className={text}>{s.label}</span>
                </>
              ) : (
                <span className="text-muted">At least 10 characters.</span>
              ),
            )}
          </div>
        </FieldRow>
        <FieldRow label="Password again" htmlFor="setup-again">
          <PasswordInput id="setup-again" value={again} onChange={setAgain} autoComplete="new-password" invalid={again.length > 0 && !matches} />
          <div aria-live="polite">{again && under(<span className={matches ? "text-approved" : "text-failed"}>{matches ? "Matches" : "Doesn't match yet"}</span>)}</div>
        </FieldRow>
        <Block className="text-[13px] leading-[19px] text-muted">
          There's no email reset. If you forget it, run <code className="font-mono text-text">{RESET_COMMAND}</code> in the container.
        </Block>
        <Problem text={error} />
      </SetupSection>
      <SetupFooter>
        <Button type="submit" variant="primary" busy={busy} disabled={!ready}>
          Make account and continue
        </Button>
      </SetupFooter>
    </form>
  );
}
