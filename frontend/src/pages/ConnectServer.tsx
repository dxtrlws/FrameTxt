// Connecting a media server: which kind it is, then signing in to it. In first-time setup it becomes the main server; in
// Settings → Media servers → Add a server it's another one. All of it is rows for a section (SettingsParts.tsx).
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type AddingServer, type Connected, type JellyfinCheck, type LibraryInfo } from "../api";
import { Segmented } from "../components/ui/segmented";
import { ServerLogo } from "../ServerLogo";
import { Button, cx } from "../ui";
import { Block, Dot, FieldRow, input, message, monoInput } from "./SettingsParts";
import { PasswordInput } from "./SignIn";

/** Another server isn't the main one, and isn't saved yet once it's signed in to (`onHeld`). */
type Going = {
  onHeld?: (server: AddingServer) => Promise<void>;
  onConnected?: (libs: LibraryInfo[]) => Promise<void>;
  setError: (e: string | null) => void;
  /** A sign-in is under way: the server gets connected even if its form is gone, so nothing else can be picked meanwhile. */
  connecting: boolean;
  setConnecting: (on: boolean) => void;
};
type SignedIn = (result: Connected | AddingServer) => Promise<void>;
const signedInTo =
  ({ onHeld, onConnected }: Going): SignedIn =>
  async (r) =>
    onHeld ? onHeld(r as AddingServer) : onConnected?.((r as Connected).libraries);

/** Whether the form is still on the page: what it hears after that isn't said under another one. */
function useHere() {
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => void (here.current = false);
  }, []);
  return here;
}

/** Signs in once at a time, and says why it didn't work. */
function useConnect({ setError, setConnecting }: Pick<Going, "setError" | "setConnecting">, why: (e: unknown) => string) {
  const [busy, setBusy] = useState(false);
  const here = useHere();
  const connect = async (work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setConnecting(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      if (here.current) setError(why(e));
    }
    setConnecting(false);
    setBusy(false);
  };
  return { busy, connect };
}

/** Which kind of server, each with its logo. */
export function ServerKinds({ kind, disabled, onPick }: { kind: AnyServer | null; disabled: boolean; onPick: (kind: AnyServer) => void }) {
  return (
    <div className="grid grid-cols-2 gap-2 @xl:grid-cols-4">
      {(["plex", "jellyfin", "emby", "tofa"] as const).map((k) => (
        <button
          key={k}
          type="button"
          aria-pressed={kind === k}
          disabled={disabled}
          onClick={() => onPick(k)}
          className={cx(
            "flex items-center gap-3 rounded-lg border px-2 py-[7px] text-left text-sm font-semibold",
            kind === k ? "border-text bg-raised" : "border-edge hover:not-disabled:bg-raised/50 disabled:opacity-50",
          )}
        >
          <ServerLogo kind={k} small />
          {LABEL[k]}
        </button>
      ))}
    </div>
  );
}

/** A Plex server by its address and a token. `onBack`: to the account sign-in it was opened from. */
export function PlexAddress({ onBack, ...going }: Going & { onBack?: () => void }) {
  const [url, setUrl] = useState("http://");
  const [token, setToken] = useState("");
  const { busy, connect } = useConnect(going, (err) =>
    err instanceof ApiError && err.kind === "unauthorized" ? "Plex answered, but refused that token. Check it and try again." : message(err, "Couldn't connect."),
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void connect(async () => signedInTo(going)(await api.post<Connected | AddingServer>("/api/plex/manual", { base_url: url, token: token.trim(), extra: !!going.onHeld })));
  };

  return (
    <form onSubmit={submit}>
      <FieldRow label="Plex address" htmlFor="plex-url" hint="The address FrameTxt's container can reach. Plex's usual port is 32400.">
        <input id="plex-url" className={monoInput} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://192.168.1.30:32400" spellCheck={false} autoCapitalize="none" autoFocus={!!onBack} required />
      </FieldRow>
      <FieldRow label="Plex token" htmlFor="plex-token">
        <input id="plex-token" type="password" className={monoInput} value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" spellCheck={false} required />
        <Help>
          The token of an account that owns the server. In Plex Web, open any item's menu, then Get Info, then View XML, and copy the X-Plex-Token value from the address. FrameTxt keeps it encrypted.
        </Help>
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button type="submit" variant="primary" busy={busy} disabled={token.trim().length < 4}>
            Connect
          </Button>
          {onBack && (
            <Button type="button" variant="ghost" onClick={onBack} disabled={busy}>
              Sign in with Plex instead
            </Button>
          )}
        </div>
      </FieldRow>
    </form>
  );
}

const Help = ({ children }: { children: ReactNode }) => <p className="text-xs leading-[18px] text-muted">{children}</p>;

type Method = "quick" | "password" | "key";

const METHODS: { id: Method; label: string }[] = [
  { id: "quick", label: "Quick Connect" },
  { id: "password", label: "Password" },
  { id: "key", label: "API key" },
];

/** Jellyfin, Emby and Tofa share a form. Emby (the server Jellyfin was forked from) has no Quick Connect;
 * Tofa only takes an API key. */
type ServerKind = "jellyfin" | "emby" | "tofa";
export type AnyServer = ServerKind | "plex";
const LABEL: Record<AnyServer, string> = { plex: "Plex", jellyfin: "Jellyfin", emby: "Emby", tofa: "Tofa" };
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

/** Check the address, then sign in as an admin. FrameTxt keeps only the token. */
export function JellyfinConnect({ kind, ...going }: Going & { kind: ServerKind }) {
  const { setError, connecting } = going;
  const here = useHere();
  const extra = !!going.onHeld;
  const label = LABEL[kind];
  const signedIn = signedInTo(going);
  const methods = METHODS.filter((m) => ALLOWED[kind].includes(m.id));
  const [url, setUrl] = useState("http://");
  const [server, setServer] = useState<JellyfinCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [method, setMethod] = useState<Method>("quick");
  const [sentToPassword, setSentToPassword] = useState(false); // by a button that's gone now: the keyboard goes along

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
      if (here.current) setError(message(err, "Couldn't reach that address."));
    }
    setChecking(false);
  };

  return (
    <>
      <form onSubmit={check}>
        <FieldRow label={`${label} address`} htmlFor="server-url">
          <div className="flex gap-2">
            <input
              id="server-url"
              className={monoInput}
              value={url}
              onChange={(e) => {
                setUrl(e.target.value);
                setServer(null);
              }}
              placeholder={`http://192.168.1.30:${PORT[kind]}`}
              spellCheck={false}
              autoCapitalize="none"
              disabled={connecting}
              required
            />
            <Button type="submit" disabled={connecting} variant={server ? "secondary" : "primary"} busy={checking}>
              Check
            </Button>
          </div>
          {server ? (
            <p role="status" className="flex flex-wrap items-center gap-x-2 text-[13px] leading-[18px] text-muted">
              <Dot tone="bg-approved" />
              <b className="font-semibold [overflow-wrap:anywhere] text-text">{server.name}</b>
              {server.version && (
                <span>
                  {label} {server.version}
                </span>
              )}
            </p>
          ) : (
            <Help>
              The address FrameTxt's container can reach. {label}'s usual port is {PORT[kind]}.{" "}
              {kind === "tofa" ? "Tofa's API keys need a direct address, not tofa.tv." : `Then sign in as an administrator: ${label} only lets admins change episode pictures.`}
            </Help>
          )}
        </FieldRow>
      </form>
      {server && methods.length > 1 && (
        <FieldRow label="Sign in with">
          <Segmented<Method>
            label="How to sign in"
            className="self-start"
            disabled={connecting}
            value={method}
            options={methods.map((m) => ({ value: m.id, label: m.label }))}
            onChange={(m) => {
              setError(null);
              setSentToPassword(false);
              setMethod(m);
            }}
          />
        </FieldRow>
      )}
      {server && method === "quick" && (
        <QuickConnect
          key={server.base_url}
          server={server}
          extra={extra}
          onSignedIn={signedIn}
          usePassword={() => {
            setSentToPassword(true);
            setMethod("password");
          }}
          setError={setError}
        />
      )}
      {server && method === "password" && <PasswordSignIn kind={kind} server={server} going={going} autoFocus={sentToPassword} />}
      {server && method === "key" && <ApiKeySignIn kind={kind} server={server} going={going} />}
    </>
  );
}

function QuickConnect({
  server,
  extra,
  onSignedIn,
  usePassword,
  setError,
}: {
  server: JellyfinCheck;
  extra: boolean;
  onSignedIn: SignedIn;
  usePassword: () => void;
  setError: (e: string | null) => void;
}) {
  const [code, setCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Each code gets its own number; a newer code (or leaving the page) stops the older one's waiting.
  const round = useRef(0);
  const shown = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (code) shown.current?.focus(); // the button is gone, and this is what comes next
  }, [code]);

  useEffect(
    () => () => {
      round.current++;
    },
    [],
  );

  if (!server.quick_connect) {
    return (
      <Block className="flex flex-col items-start gap-3">
        <p className="text-[13px] leading-[19px] text-muted">
          Quick Connect is off on this server. An admin can turn it on in Jellyfin under{" "}
          <span className="text-text">Dashboard → General → Quick Connect</span>, or sign in with a password instead.
        </p>
        <Button type="button" onClick={usePassword}>
          Use a password instead
        </Button>
      </Block>
    );
  }

  const start = async () => {
    setError(null);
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
        const res = await api.post<{ authorized: boolean } & Partial<Connected | AddingServer>>("/api/servers/jellyfin/quick-connect/finish", {
          base_url: server.base_url,
          secret: started.secret,
          extra,
        });
        if (round.current !== mine && !res.authorized) return;
        if (res.authorized) {
          round.current++;
          await onSignedIn(res as Connected | AddingServer); // also after leaving: a main server is connected by now, and another one is dropped there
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
      <Block className="flex flex-col items-start gap-3">
        <p className="text-[13px] leading-[19px] text-muted">
          FrameTxt shows you a code. Enter it in Jellyfin while signed in as an admin: <span className="text-text">your profile → Quick Connect</span>. No password goes through FrameTxt.
        </p>
        <Button type="button" variant="primary" busy={busy} onClick={start}>
          Get a code
        </Button>
      </Block>
    );
  }

  return (
    <Block className="flex flex-col gap-4 py-5 @lg:flex-row-reverse @lg:items-center @lg:justify-between @lg:gap-6">
      <div ref={shown} tabIndex={-1} role="group" aria-label="Your code" className="flex shrink-0 flex-col items-center gap-2 rounded-lg bg-ground px-6 py-4 outline-none">
        {/* The gap is spacing, not a space: Jellyfin won't find the code if a space is typed or copied with it. */}
        <span className="flex gap-[0.4em] font-mono text-[36px] leading-[42px] font-semibold tracking-[0.06em]">
          {code.length === 6 ? (
            <>
              <span>{code.slice(0, 3)}</span>
              <span>{code.slice(3)}</span>
            </>
          ) : (
            code
          )}
        </span>
        <button type="button" className="text-[13px] font-semibold text-muted hover:text-text" onClick={start}>
          Get a new code
        </button>
      </div>
      <div className="flex min-w-0 flex-col gap-2 text-[13px] leading-[19px] text-muted">
        <span className="text-sm leading-5 font-semibold text-text">Enter this code in Jellyfin</span>
        <span>Sign in there as an admin, then go to your profile → Quick Connect. This page carries on by itself.</span>
        <span className="flex items-center gap-2">
          <Dot tone="bg-review" className="animate-pulse" />
          Waiting for you to approve it…
        </span>
      </div>
    </Block>
  );
}

type SignInForm = { kind: ServerKind; server: JellyfinCheck; going: Going };

function PasswordSignIn({ kind, server, going, autoFocus }: SignInForm & { autoFocus: boolean }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { busy, connect } = useConnect(going, (e) => problem(e, "password", "Couldn't sign in.", LABEL[kind]));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void connect(async () =>
      signedInTo(going)(await api.post<Connected | AddingServer>(`/api/servers/${kind}/password`, { base_url: server.base_url, username: username.trim(), password, extra: !!going.onHeld })),
    );
  };

  return (
    <form onSubmit={submit}>
      <FieldRow label="Admin user name" htmlFor="server-user">
        <input id="server-user" className={input} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" autoCapitalize="none" spellCheck={false} autoFocus={autoFocus} required />
      </FieldRow>
      <FieldRow label="Password" htmlFor="server-password">
        <PasswordInput id="server-password" value={password} onChange={setPassword} autoComplete="off" />
        <Help>
          The password goes to {LABEL[kind]} once. FrameTxt keeps only the sign-in {LABEL[kind]} gives back.
        </Help>
        <Button type="submit" variant="primary" className="mt-1 self-start" busy={busy} disabled={!username.trim()}>
          Connect
        </Button>
      </FieldRow>
    </form>
  );
}

function ApiKeySignIn({ kind, server, going }: SignInForm) {
  const [key, setKey] = useState("");
  const { busy, connect } = useConnect(going, (e) => problem(e, "key", "Couldn't connect.", LABEL[kind]));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void connect(async () => signedInTo(going)(await api.post<Connected | AddingServer>(`/api/servers/${kind}/api-key`, { base_url: server.base_url, api_key: key.trim(), extra: !!going.onHeld })));
  };

  return (
    <form onSubmit={submit}>
      <FieldRow label="API key" htmlFor="server-key">
        <input id="server-key" type="password" className={monoInput} value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck={false} required />
        <Help>
          {kind === "tofa" ? (
            <>
              Make one in Tofa: <span className="text-text">Settings → API → API keys</span>, with <span className="text-text">Metadata and artwork edits</span> access.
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
        </Help>
        <Button type="submit" variant="primary" className="mt-1 self-start" busy={busy} disabled={key.trim().length < 8}>
          Connect
        </Button>
      </FieldRow>
    </form>
  );
}
