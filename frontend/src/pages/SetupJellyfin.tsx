import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type AddingServer, type Connected, type JellyfinCheck, type LibraryInfo } from "../api";
import { Button, cx } from "../ui";
import { StepHead, type AskReplace, type ConnectWith } from "./Setup";
import { inputClass, PasswordInput } from "./SignIn";

type Method = "quick" | "password" | "key";

const METHODS: { id: Method; label: string }[] = [
  { id: "quick", label: "Quick Connect" },
  { id: "password", label: "Password" },
  { id: "key", label: "API key" },
];

/** Jellyfin, Emby and Tofa share this step. Emby (the server Jellyfin was forked from) has no Quick Connect;
 * Tofa only takes an API key. */
export type ServerKind = "jellyfin" | "emby" | "tofa";
const LABEL: Record<ServerKind, string> = { jellyfin: "Jellyfin", emby: "Emby", tofa: "Tofa" };
const PORT: Record<ServerKind, string> = { jellyfin: "8096", emby: "8096", tofa: "33333" };
const ALLOWED: Record<ServerKind, Method[]> = { jellyfin: ["quick", "password", "key"], emby: ["password", "key"], tofa: ["key"] };

/** A refused sign-in, said for the way the user signed in. Other problems keep the server's own words. */
function problem(e: unknown, method: Method, fallback: string, label: string): string {
  if (!(e instanceof ApiError)) return fallback;
  if (e.kind === "unauthorized" && !/administrator/.test(e.message)) {
    if (method === "password") return `${label} refused that user name and password.`;
    if (method === "key") return `${label} refused that API key.`;
  }
  return e.message;
}

/** Setup step 2 for Jellyfin or Emby: check the address, then sign in as an admin. FrameTxt keeps only the token. */
export function JellyfinConnect({
  kind = "jellyfin",
  onHeld,
  connectWith = async (_label, call) => onHeld?.((await call(false)) as unknown as AddingServer),
  askReplace = async () => false,
  onConnected = async () => undefined,
  onBack,
  setError,
}: {
  kind?: ServerKind;
  /** Settings → Media servers → Add a server: it isn't the main one, and isn't saved yet once it's signed in to. */
  onHeld?: (server: AddingServer) => Promise<void>;
  connectWith?: ConnectWith;
  askReplace?: AskReplace;
  onConnected?: (libs: LibraryInfo[], switched?: Connected["switched"]) => Promise<void>;
  onBack?: () => void;
  setError: (e: string | null) => void;
}) {
  const extra = !!onHeld;
  const label = LABEL[kind];
  const methods = METHODS.filter((m) => ALLOWED[kind].includes(m.id));
  const [url, setUrl] = useState("http://");
  const [server, setServer] = useState<JellyfinCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [method, setMethod] = useState<Method>("quick");

  const check = async (e: FormEvent) => {
    e.preventDefault();
    setChecking(true);
    setError(null);
    setServer(null);
    try {
      const found = await api.post<JellyfinCheck>(`/api/servers/${kind}/check`, { base_url: url });
      setServer(found);
      setUrl(found.base_url);
      setMethod(kind === "tofa" ? "key" : found.quick_connect ? "quick" : "password");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't reach that address.");
    }
    setChecking(false);
  };

  return (
    <>
      {extra ? (
        <p className="text-sm leading-[21px] text-muted">
          {kind === "tofa"
            ? "Connect with an API key that can change artwork. Tofa's API keys need a direct address, not tofa.tv."
            : `Sign in as an administrator. ${label} only lets admins change episode pictures.`}
        </p>
      ) : (
        <StepHead n={2} title={`Connect ${label}`}>
          {kind === "tofa"
            ? "Connect with an API key that can change artwork. Tofa's API keys need a direct address, not tofa.tv."
            : `Sign in as an administrator. ${label} only lets admins change episode pictures.`}
        </StepHead>
      )}

      <form onSubmit={check} className={cx("flex flex-col gap-2.5", !extra && "rounded-xl bg-raised/40 p-4")}>
        <label htmlFor="jf-url" className="text-xs text-muted">
          {label} address
        </label>
        <div className="flex gap-2">
          <input
            id="jf-url"
            className={cx(inputClass, "font-mono")}
            value={url}
            onChange={(e) => {
              setUrl(e.target.value);
              setServer(null);
            }}
            placeholder={`http://192.168.1.30:${PORT[kind]}`}
            spellCheck={false}
            autoCapitalize="none"
            autoFocus={!extra}
            required
          />
          {!server && (
            <Button type="submit" variant="primary" busy={checking}>
              Check
            </Button>
          )}
        </div>
        {server ? (
          <p className="flex items-center gap-2 text-xs text-muted">
            <span className="h-2 w-2 shrink-0 rounded-full bg-approved" />
            <span>
              <b className="font-semibold text-text">{server.name}</b>
              {server.version && ` · ${label} ${server.version}`}
              {kind === "jellyfin" && ` · Quick Connect is ${server.quick_connect ? "on" : "off"}`}
            </span>
          </p>
        ) : (
          <p className="text-xs text-muted">
            The address FrameTxt's container can reach. {label}'s usual port is {PORT[kind]}.
          </p>
        )}
      </form>

      {server && (
        <div className={cx("flex flex-col gap-[18px]", !extra && "rounded-xl bg-raised/40 p-4")}>
          <div
            role="tablist"
            aria-label="How to sign in"
            className={cx("flex gap-1 self-start rounded-full bg-ground p-1", methods.length < 2 && "hidden")}
          >
            {methods.map((m) => (
              <button
                key={m.id}
                role="tab"
                aria-selected={method === m.id}
                onClick={() => {
                  setError(null);
                  setMethod(m.id);
                }}
                className={cx(
                  "rounded-full px-4 py-2 text-sm",
                  method === m.id ? "bg-raised font-semibold text-text" : "font-medium text-muted hover:text-text",
                )}
              >
                {m.label}
              </button>
            ))}
          </div>
          {method === "quick" && (
            <QuickConnect
              key={server.base_url}
              server={server}
              onHeld={onHeld}
              askReplace={askReplace}
              onConnected={onConnected}
              usePassword={() => setMethod("password")}
              setError={setError}
            />
          )}
          {method === "password" && <PasswordSignIn kind={kind} extra={extra} server={server} connectWith={connectWith} setError={setError} />}
          {method === "key" && <ApiKeySignIn kind={kind} extra={extra} server={server} connectWith={connectWith} setError={setError} />}
        </div>
      )}

      {onBack && (
        <button className="self-start text-sm text-muted hover:text-text" onClick={onBack}>
          ← Choose another server
        </button>
      )}
    </>
  );
}

function QuickConnect({
  server,
  onHeld,
  askReplace,
  onConnected,
  usePassword,
  setError,
}: {
  server: JellyfinCheck;
  onHeld?: (server: AddingServer) => Promise<void>;
  askReplace: AskReplace;
  onConnected: (libs: LibraryInfo[], switched?: Connected["switched"]) => Promise<void>;
  usePassword: () => void;
  setError: (e: string | null) => void;
}) {
  const [code, setCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const replace = useRef(false);
  // Each code gets its own number; a newer code (or leaving the page) stops the older one's waiting.
  const round = useRef(0);

  useEffect(
    () => () => {
      round.current++;
    },
    [],
  );

  if (!server.quick_connect) {
    return (
      <>
        <p className="text-[15px] leading-[22px] text-muted">
          Quick Connect is off on this server. An admin can turn it on in Jellyfin under{" "}
          <span className="text-text">Dashboard → General → Quick Connect</span>, or sign in with a password instead.
        </p>
        <Button className="self-start" onClick={usePassword}>
          Use a password instead
        </Button>
      </>
    );
  }

  const start = async () => {
    setError(null);
    // Ask before the code: once Jellyfin approves it, the sign-in can't wait for an answer.
    if (server.replacing && !replace.current && !onHeld) {
      if (!(await askReplace(server.replacing, "Jellyfin"))) return;
      replace.current = true;
    }
    const mine = ++round.current;
    setBusy(true);
    setCode(null);
    try {
      const started = await api.post<{ code: string; secret: string }>("/api/servers/jellyfin/quick-connect", { base_url: server.base_url });
      if (round.current !== mine) return;
      setCode(started.code);
      setBusy(false);
      const deadline = Date.now() + 10 * 60_000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2000));
        if (round.current !== mine) return;
        const res = await api.post<{ authorized: boolean } & Partial<Connected & AddingServer>>("/api/servers/jellyfin/quick-connect/finish", {
          base_url: server.base_url,
          secret: started.secret,
          replace: replace.current,
          extra: !!onHeld,
        });
        if (onHeld && res.authorized) {
          round.current++;
          await onHeld(res as AddingServer); // also after leaving: it's dropped there
          return;
        }
        if (round.current !== mine) return;
        if (res.authorized && res.libraries) {
          round.current++;
          await onConnected(res.libraries ?? [], res.switched);
          return;
        }
      }
      setError("That code ran out before it was approved. Get a new one.");
    } catch (e) {
      if (round.current !== mine) return;
      setError(e instanceof ApiError ? e.message : "Quick Connect didn't work.");
    }
    setCode(null);
    setBusy(false);
  };

  if (!code) {
    return (
      <>
        <p className="text-[15px] leading-[22px] text-muted">
          FrameTxt shows you a code. Enter it in Jellyfin while signed in as an admin:{" "}
          <span className="text-text">your profile → Quick Connect</span>. No password goes through FrameTxt.
        </p>
        <Button variant="primary" className="self-start" busy={busy} onClick={start}>
          Get a code
        </Button>
      </>
    );
  }

  return (
    <>
      <div className="flex flex-col items-center gap-3.5 rounded-xl bg-ground p-[22px]">
        <span className="label-caps">Your code</span>
        {/* The gap is spacing, not a space: Jellyfin won't find the code if a space is typed or copied with it. */}
        <span className="flex gap-[0.4em] font-mono text-[44px] leading-[52px] font-semibold tracking-[0.12em]" aria-live="polite">
          {code.length === 6 ? (
            <>
              <span>{code.slice(0, 3)}</span>
              <span>{code.slice(3)}</span>
            </>
          ) : (
            code
          )}
        </span>
        <span className="flex items-center gap-2 text-sm text-muted">
          <span className="h-2 w-2 animate-pulse rounded-full bg-accent" />
          Waiting for you to approve it in Jellyfin…
        </span>
      </div>
      <ol className="flex flex-col gap-1.5 text-[15px] leading-[22px] text-muted">
        <li>1. Open Jellyfin and sign in as an admin.</li>
        <li>
          2. Go to <span className="text-text">your profile → Quick Connect</span>.
        </li>
        <li>3. Enter the six digits (no space). This page carries on by itself.</li>
      </ol>
      <div className="flex items-center gap-[18px]">
        <Button onClick={start}>Get a new code</Button>
        <button
          className="text-sm font-medium text-muted hover:text-text"
          onClick={() => {
            round.current++;
            usePassword();
          }}
        >
          Use a password instead
        </button>
      </div>
    </>
  );
}

function PasswordSignIn({
  kind,
  extra,
  server,
  connectWith,
  setError,
}: {
  kind: ServerKind;
  extra: boolean;
  server: JellyfinCheck;
  connectWith: ConnectWith;
  setError: (e: string | null) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await connectWith(LABEL[kind], (replace) =>
        api.post<Connected>(`/api/servers/${kind}/password`, { base_url: server.base_url, username: username.trim(), password, replace, extra }),
      );
    } catch (err) {
      setError(problem(err, "password", "Couldn't sign in.", LABEL[kind]));
    }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className="flex flex-col gap-2 text-xs text-muted" htmlFor="jf-user">
        Admin user name
        <input
          id="jf-user"
          className={inputClass}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          required
        />
      </label>
      <div className="flex flex-col gap-2 text-xs text-muted">
        <label htmlFor="jf-password">Password</label>
        <PasswordInput id="jf-password" value={password} onChange={setPassword} autoComplete="off" />
      </div>
      <p className="text-xs text-muted">
        The password goes to {LABEL[kind]} once. FrameTxt keeps only the sign-in {LABEL[kind]} gives back.
      </p>
      <Button type="submit" variant="primary" className="self-start" busy={busy} disabled={!username.trim()}>
        Connect
      </Button>
    </form>
  );
}

function ApiKeySignIn({
  kind,
  extra,
  server,
  connectWith,
  setError,
}: {
  kind: ServerKind;
  extra: boolean;
  server: JellyfinCheck;
  connectWith: ConnectWith;
  setError: (e: string | null) => void;
}) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await connectWith(LABEL[kind], (replace) =>
        api.post<Connected>(`/api/servers/${kind}/api-key`, { base_url: server.base_url, api_key: key.trim(), replace, extra }),
      );
    } catch (err) {
      setError(problem(err, "key", "Couldn't connect.", LABEL[kind]));
    }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className="flex flex-col gap-2 text-xs text-muted" htmlFor="jf-key">
        API key
        <input
          id="jf-key"
          type="password"
          className={cx(inputClass, "font-mono")}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          required
        />
      </label>
      <p className="text-xs text-muted">
        {kind === "tofa" ? (
          <>
            Make one in Tofa: <span className="text-text">Settings → API → API keys</span>, with{" "}
            <span className="text-text">Metadata and artwork edits</span> access.
          </>
        ) : kind === "emby" ? (
          <>
            Make one in Emby: <span className="text-text">Settings → Api Keys → New Api Key</span>.
          </>
        ) : (
          <>
            Make one in Jellyfin: <span className="text-text">Dashboard → API Keys → +</span>.
          </>
        )}{" "}
        Name it FrameTxt so you know what it's for.
      </p>
      <Button type="submit" variant="primary" className="self-start" busy={busy} disabled={key.trim().length < 8}>
        Connect
      </Button>
    </form>
  );
}
