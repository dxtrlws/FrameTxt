import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type LibraryInfo, type MediaServerRow, type ServerLibrary } from "../api";
import { Link } from "../router";
import { usePlexSignIn } from "../plexSignIn";
import { ServerLogo } from "../ServerLogo";
import { Button, cx, Dialog, Spinner, Toggle } from "../ui";
import { ConfirmPassword, inputClass, PasswordInput, refusal, type Refusal } from "./SignIn";

type Method = "plex" | "quick" | "password" | "key";

/** The ways setup has to sign in to each kind of server. */
const METHODS: Record<string, { id: Method; label: string }[]> = {
  plex: [
    { id: "plex", label: "Plex account" },
    { id: "key", label: "Token" },
  ],
  jellyfin: [
    { id: "quick", label: "Quick Connect" },
    { id: "password", label: "Password" },
    { id: "key", label: "API key" },
  ],
  emby: [
    { id: "password", label: "Password" },
    { id: "key", label: "API key" },
  ],
  tofa: [{ id: "key", label: "API key" }],
};

type SignInWith =
  | { method: "key"; key: string }
  | { method: "password"; username: string; password: string }
  | { method: "quick"; secret: string }
  | { method: "plex" };

const same = (a: string, b: string) => a.trim().replace(/\/+$/, "") === b.replace(/\/+$/, "");

/** What's chosen for another server's library and not saved yet. */
export type Mapping = { enabled?: boolean; source_id?: number | null };

/** An open server in Settings → Media servers. Nothing is saved until Save. */
export function EditServer({
  server,
  libraries,
  mainLibraries = [],
  onSaved,
  onClose,
  footer,
}: {
  server: MediaServerRow;
  /** The main server's own, when this is it. */
  libraries?: LibraryInfo[] | null;
  /** The main server's, for another server's libraries to get cards from. */
  mainLibraries?: ServerLibrary[];
  onSaved: (server: MediaServerRow, needsSync: boolean) => Promise<void>;
  onClose: () => void;
  /** Left of Cancel and Save. `changed`: something isn't saved yet. */
  footer?: (changed: boolean) => ReactNode;
}) {
  const id = useId();
  const [name, setName] = useState(server.name);
  const [address, setAddress] = useState(server.base_url);
  const [mediaPath, setMediaPath] = useState(server.media_path ?? "");
  const [replacing, setReplacing] = useState(false);
  const [signIn, setSignIn] = useState<SignInWith | null>(null);
  const [libs, setLibs] = useState<Record<number, Partial<Pick<LibraryInfo, "enabled" | "spoiler_safe">>>>({});
  const [mapping, setMapping] = useState<Record<number, Mapping>>({});
  const [replaces, setReplaces] = useState<number | null>(null);
  const [password, setPassword] = useState("");
  const [wrong, setWrong] = useState<Refusal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tested, setTested] = useState<string | null>(null);
  const [busy, setBusy] = useState<"test" | "save" | null>(null);

  const moved = !same(address, server.base_url);
  const signingIn = replacing || moved;
  const incomplete = signingIn && !signIn;
  const changedMapping = server.role === "main" ? [] : server.libraries.filter((l) => isChanged(l, mapping[l.id])).map((l) => ({ id: l.id, ...mapping[l.id] }));
  const changedMain = (libraries ?? [])
    .map((l) => ({ id: l.id, ...libs[l.id] }))
    .filter((c) => {
      const l = libraries!.find((x) => x.id === c.id)!;
      return (c.enabled ?? l.enabled) !== l.enabled || (c.spoiler_safe ?? l.spoiler_safe) !== l.spoiler_safe;
    });
  const changedLibs = [...changedMain, ...changedMapping];
  const renamed = name.trim() !== server.name;
  const repathed = mediaPath.trim() !== (server.media_path ?? "");
  const changed = renamed || repathed || signingIn || changedLibs.length > 0;

  // What was tested or refused was about what's changed now.
  const edited = () => {
    setTested(null);
    setError(null);
    setWrong(null);
  };

  const connection = { base_url: address, ...(signingIn && signIn ? { sign_in: signIn } : {}) };

  const test = async () => {
    setBusy("test");
    edited();
    try {
      const r = await api.post<{ version: string | null; approved: boolean }>(`/api/servers/${server.id}/test`, connection);
      if (r.approved) setTested(`Connected${r.version ? ` · ${server.label} ${r.version}` : ""}`);
      else setError("That code isn't approved in Jellyfin yet.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't reach that address.");
    }
    setBusy(null);
  };

  // "Looks right" was pressed, not Save: also after the question about replacing cards.
  const looksRight = useRef(false);
  const lost = server.libraries.filter((l) => l.source_lost && (mapping[l.id]?.enabled ?? l.enabled) && mapping[l.id]?.source_id === undefined);

  /** `replace`: how many cards on this server the owner agreed to replace. */
  const save = async (replace?: number) => {
    // Saving a mapping that was to be checked says it's right too, but not a save that's only about something else
    const checked = looksRight.current || (server.held && !lost.length && (!changed || changedMapping.length > 0));
    if (!changed && !checked) return onClose();
    setBusy("save");
    edited();
    const body = { ...(renamed ? { name } : {}), ...(repathed ? { media_path: mediaPath } : {}), ...(changedLibs.length ? { libraries: changedLibs } : {}), ...(replace ? { replace } : {}), ...(checked ? { checked: true } : {}) };
    try {
      const r = signingIn
        ? await api.put<{ server: MediaServerRow }>(`/api/servers/${server.id}/connection`, { ...body, ...connection, password })
        : await api.put<{ server: MediaServerRow }>(`/api/servers/${server.id}`, body);
      await onSaved(r.server, signingIn || changedLibs.length > 0);
      return;
    } catch (err) {
      const why = refusal(err, "Couldn't save.");
      const asks = err instanceof ApiError ? err.replaces : undefined;
      setReplaces(asks ?? null);
      setBusy(null);
      if (asks) return;
      if (why.wrongPassword) setWrong(why);
      else setError(why.text);
    }
  };

  const testButton = (
    <Button type="button" className="w-full" onClick={test} busy={busy === "test"} disabled={incomplete || !!busy}>
      Test connection
    </Button>
  );

  return (
    <form
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        looksRight.current = false;
        save();
      }}
      aria-label={`Edit ${server.name}`}
      className="flex flex-col"
    >
      {replaces !== null && (
        <Dialog
          title={`Replace ${replaces} ${replaces === 1 ? "card" : "cards"} on ${server.name}?`}
          onClose={() => setReplaces(null)}
          busy={busy === "save"}
          buttons={
            <>
              <Button type="button" onClick={() => setReplaces(null)} disabled={busy === "save"}>
                Cancel
              </Button>
              <Button type="button" variant="primary" busy={busy === "save"} onClick={() => save(replaces)}>
                Save and send {replaces}
              </Button>
            </>
          }
        >
          <p className="text-[15px] leading-[23px] text-muted">
            These episodes get the card of another library now, so it's sent in place of the one that's there. Restore still brings back{" "}
            {server.name}'s own picture. Cards with nothing to take their place stay as they are.
          </p>
        </Dialog>
      )}
      <div className="flex items-center gap-4 border-b border-line px-5 py-4">
        <ServerLogo kind={server.kind} />
        <div className="flex min-w-0 flex-1 flex-col gap-[3px]">
          <span className="flex items-center gap-2.5 text-[15px] leading-5 font-semibold">
            <span className="truncate">{server.name}</span>
            {server.role === "main" && <MainBadge />}
            {server.held && <CheckBadge />}
          </span>
          <span className="truncate font-mono text-xs text-muted">{server.base_url}</span>
          <span role="status" className="text-[13px] leading-[18px] text-muted">
            {tested ? <span className="text-approved">{tested}</span> : `${server.label}${server.version ? ` ${server.version}` : ""}`}
          </span>
        </div>
        <div className="hidden md:block">{testButton}</div>
      </div>

      <div className="flex flex-col gap-4 border-b border-line px-5 py-[18px]">
        <Row label="Name" htmlFor={`${id}-name`}>
          <input
            id={`${id}-name`}
            className={inputClass}
            value={name}
            maxLength={200}
            placeholder={server.own_name}
            onChange={(e) => {
              edited();
              setName(e.target.value);
            }}
          />
        </Row>
        <Row label="Address" htmlFor={`${id}-address`}>
          <input
            id={`${id}-address`}
            className={cx(inputClass, "font-mono")}
            value={address}
            onChange={(e) => {
              edited();
              setAddress(e.target.value);
              // A code is for one address, and back at the saved one its own sign-in is used again.
              if (signIn?.method === "quick" || (!replacing && same(e.target.value, server.base_url))) setSignIn(null);
            }}
            spellCheck={false}
            autoCapitalize="none"
            autoCorrect="off"
            required
          />
        </Row>
        {signingIn ? (
          <SignInFields
            server={server}
            address={address}
            moved={moved}
            onChange={(how) => {
              edited();
              setSignIn(how);
            }}
            setError={setError}
            onKeep={
              moved
                ? undefined
                : () => {
                    edited();
                    setSignIn(null);
                    setReplacing(false);
                  }
            }
          />
        ) : (
          <Row label={server.kind === "tofa" ? "API key" : "Sign-in"}>
            <div className="flex items-center gap-3 rounded-lg border border-line bg-raised px-3 py-2.5 text-sm">
              <span className="flex-1">{server.kind === "tofa" ? <span className="font-mono">••••••••</span> : "Signed in"}</span>
              <button
                type="button"
                className="text-[13px] font-medium text-muted hover:text-text"
                onClick={() => {
                  edited();
                  setReplacing(true);
                }}
              >
                {server.kind === "tofa" ? "Replace" : "Sign in again"}
              </button>
            </div>
            <span className="text-xs text-muted">
              A new address needs {server.kind === "tofa" ? "the key" : "a sign-in"} again, and your FrameTxt password.
            </span>
          </Row>
        )}
        {server.role === "main" && (
          <Row label="Media folder" htmlFor={`${id}-media`}>
            <input
              id={`${id}-media`}
              className={cx(inputClass, "font-mono")}
              value={mediaPath}
              maxLength={500}
              placeholder="/data/tv"
              onChange={(e) => {
                edited();
                setMediaPath(e.target.value);
              }}
              spellCheck={false}
              autoCapitalize="none"
              autoCorrect="off"
            />
            <span className="text-xs text-muted">
              Your TV folder as {server.label} sees it. Video frames need it.{" "}
              <Link href="/settings/stills" className="font-semibold text-text hover:underline">
                Find it for me
              </Link>
            </span>
          </Row>
        )}
        <div className="md:hidden">{testButton}</div>
      </div>

      {server.role === "main" && (
        <MainLibraries
          label={server.label}
          libraries={libraries ?? null}
          chosen={libs}
          onChange={(lib, change) => {
            edited();
            setLibs((now) => ({ ...now, [lib.id]: { ...now[lib.id], ...change } }));
          }}
        />
      )}

      {server.held && (
        <div className="px-5 pt-4 pb-1">
          <div className="flex flex-wrap items-center gap-4 rounded-xl bg-stale/[0.12] px-4 py-3.5">
            <p className="min-w-0 flex-1 basis-60 text-[13px] leading-[19px] text-stale-soft">
              {lost.length > 0
                ? `The library ${lost.map((l) => l.title).join(" and ")} got cards from is gone. Choose where cards come from now and save. Nothing is sent to ${server.name} until you do.`
                : server.libraries.some((l) => l.enabled && l.source_lost)
                  ? `Nothing is sent to ${server.name} until you save.`
                  : `Your main server changed, so FrameTxt filled these in again. Nothing is sent to ${server.name} until you check them.`}
            </p>
            {!server.libraries.some((l) => l.enabled && l.source_lost) && (
              <Button
                type="button"
                variant="primary"
                disabled={!!busy || incomplete || (signingIn && !password)}
                onClick={() => {
                  looksRight.current = true;
                  save();
                }}
              >
                Looks right
              </Button>
            )}
          </div>
        </div>
      )}

      {server.role !== "main" && server.libraries.length > 0 && (
        <LibraryMapping
          name={server.name}
          libraries={server.libraries}
          mainLibraries={mainLibraries}
          chosen={mapping}
          onChange={(lib, change) => {
            edited();
            setMapping((now) => ({ ...now, [lib.id]: { ...now[lib.id], ...change } }));
          }}
        />
      )}

      {signingIn && (
        <div className="border-b border-line px-5 py-4">
          <ConfirmPassword
            id={`${id}-password`}
            value={password}
            onChange={(v) => {
              setWrong(null);
              setPassword(v);
            }}
            error={wrong}
          />
        </div>
      )}
      {error && (
        <p role="alert" className="px-5 pt-4 text-sm text-failed">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2.5 px-5 py-4 max-md:[&>*]:min-w-[40%] max-md:[&>*]:flex-1">
        {footer?.(changed)}
        <span className="hidden flex-1 md:block" />
        <Button type="button" onClick={onClose} disabled={busy === "save"}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={busy === "save"} disabled={!!busy || (signingIn && (incomplete || !password))}>
          Save
        </Button>
      </div>
    </form>
  );
}

export function MainBadge() {
  return <span className="shrink-0 rounded-full border border-edge px-[9px] py-0.5 text-xs leading-4 font-normal text-muted">Main</span>;
}

/** Nothing is sent to this server until its library mapping is checked. */
export function CheckBadge() {
  return <span className="shrink-0 rounded-full border border-stale/60 px-[9px] py-0.5 text-xs leading-4 font-semibold text-stale">Check mapping</span>;
}

function Row({ label, htmlFor, children }: { label: string; htmlFor?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2 md:grid md:grid-cols-[148px_1fr] md:items-start md:gap-0">
      {htmlFor ? (
        <label htmlFor={htmlFor} className="text-[13px] text-muted md:pt-2.5">
          {label}
        </label>
      ) : (
        <span className="text-[13px] text-muted md:pt-2.5">{label}</span>
      )}
      <div className="flex min-w-0 flex-col gap-2">{children}</div>
    </div>
  );
}

/** Signing in again. `onChange` gets how, once it's filled in. */
function SignInFields({
  server,
  address,
  moved,
  onChange,
  setError,
  onKeep,
}: {
  server: MediaServerRow;
  address: string;
  moved: boolean;
  onChange: (how: SignInWith | null) => void;
  setError: (e: string | null) => void;
  onKeep?: () => void;
}) {
  const id = useId();
  const methods = METHODS[server.kind] ?? METHODS.tofa;
  const [method, setMethod] = useState<Method>(methods[0].id);
  const [key, setKey] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const keyLabel = server.kind === "plex" ? "Plex token" : "API key";

  // Another way starts empty: what was typed for the last one isn't meant for it.
  const choose = (m: Method) => {
    setMethod(m);
    setKey("");
    setUsername("");
    setPassword("");
    onChange(null);
  };
  const typed = (user: string, pass: string) => {
    setUsername(user);
    setPassword(pass);
    onChange(user.trim() ? { method: "password", username: user.trim(), password: pass } : null);
  };

  return (
    <>
      {methods.length > 1 && (
        <Row label="Sign-in">
          <div role="tablist" aria-label="How to sign in" className="flex flex-wrap gap-1 self-start rounded-full bg-ground p-1">
            {methods.map((m) => (
              <button
                key={m.id}
                type="button"
                role="tab"
                aria-selected={method === m.id}
                onClick={() => choose(m.id)}
                className={cx("rounded-full px-3.5 py-1.5 text-[13px]", method === m.id ? "bg-raised font-semibold text-text" : "font-medium text-muted hover:text-text")}
              >
                {m.label}
              </button>
            ))}
          </div>
        </Row>
      )}
      {method === "key" && (
        <Row label={keyLabel} htmlFor={`${id}-key`}>
          <input
            id={`${id}-key`}
            type="password"
            className={cx(inputClass, "font-mono")}
            value={key}
            onChange={(e) => {
              setKey(e.target.value);
              onChange(e.target.value.trim() ? { method: "key", key: e.target.value.trim() } : null);
            }}
            autoComplete="off"
            spellCheck={false}
          />
          {server.kind === "tofa" && <span className="text-xs text-muted">It needs Metadata and artwork edits access.</span>}
        </Row>
      )}
      {method === "password" && (
        <>
          <Row label="Admin user name" htmlFor={`${id}-user`}>
            <input
              id={`${id}-user`}
              className={inputClass}
              value={username}
              onChange={(e) => typed(e.target.value, password)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
            />
          </Row>
          <Row label={`${server.label} password`} htmlFor={`${id}-pass`}>
            <PasswordInput id={`${id}-pass`} value={password} onChange={(v) => typed(username, v)} autoComplete="off" />
            <span className="text-xs text-muted">FrameTxt keeps only the sign-in {server.label} gives back.</span>
          </Row>
        </>
      )}
      {method === "quick" && <QuickCode key={address} server={server} address={address} onChange={onChange} setError={setError} />}
      {method === "plex" && <PlexAgain onSignedIn={() => onChange({ method: "plex" })} setError={setError} />}
      {onKeep ? (
        <button type="button" className="self-start text-[13px] font-medium text-muted hover:text-text md:ml-[148px]" onClick={onKeep}>
          Keep the saved {server.kind === "tofa" ? "key" : "sign-in"}
        </button>
      ) : (
        moved && <span className="text-xs text-muted md:ml-[148px]">The saved {server.kind === "tofa" ? "key" : "sign-in"} only goes to the address it was saved for.</span>
      )}
    </>
  );
}

function PlexAgain({ onSignedIn, setError }: { onSignedIn: () => void; setError: (e: string | null) => void }) {
  const { signIn, waiting, authUrl } = usePlexSignIn(setError);
  const [done, setDone] = useState(false);
  return (
    <Row label="">
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          busy={waiting}
          onClick={async () => {
            if (!(await signIn())) return;
            setDone(true);
            onSignedIn();
          }}
        >
          {waiting ? "Waiting for Plex…" : "Sign in with Plex"}
        </Button>
        {done && !waiting && <span className="text-[13px] text-approved">Signed in with Plex</span>}
        {waiting && authUrl && (
          <a className="text-xs text-text underline" href={authUrl} target="_blank" rel="noreferrer">
            Open the sign-in here
          </a>
        )}
      </div>
    </Row>
  );
}

/** A Quick Connect code for this address. Once it's approved it's used by Save. */
function QuickCode({
  server,
  address,
  onChange,
  setError,
}: {
  server: MediaServerRow;
  address: string;
  onChange: (how: SignInWith | null) => void;
  setError: (e: string | null) => void;
}) {
  const [code, setCode] = useState<string | null>(null);
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  // Each code gets its own number; a newer one, or leaving, stops the older one's waiting.
  const round = useRef(0);

  useEffect(
    () => () => {
      round.current++;
    },
    [],
  );

  const start = async () => {
    const mine = ++round.current;
    onChange(null);
    setBusy(true);
    setCode(null);
    setApproved(false);
    try {
      const started = await api.post<{ code: string; secret: string }>("/api/servers/jellyfin/quick-connect", { base_url: address });
      if (round.current !== mine) return;
      setCode(started.code);
      setBusy(false);
      const how: SignInWith = { method: "quick", secret: started.secret };
      const deadline = Date.now() + 10 * 60_000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2000));
        if (round.current !== mine) return;
        const r = await api.post<{ approved: boolean }>(`/api/servers/${server.id}/test`, { base_url: address, sign_in: how });
        if (round.current !== mine) return;
        if (r.approved) {
          setApproved(true);
          onChange(how);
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

  return (
    <Row label={code ? "Your code" : ""}>
      <div className="flex flex-wrap items-center gap-4">
        {code && (
          <span className="font-mono text-2xl font-semibold tracking-[0.12em]" aria-live="polite">
            {code}
          </span>
        )}
        {approved ? (
          <span className="text-[13px] text-approved">Approved in Jellyfin</span>
        ) : (
          <Button type="button" busy={busy} onClick={start}>
            {code ? "Get a new code" : "Get a code"}
          </Button>
        )}
      </div>
      {!approved && (
        <span className="text-xs text-muted">
          {code ? "Enter it in Jellyfin as an admin: your profile → Quick Connect. This page carries on by itself." : "You enter the code in Jellyfin while signed in as an admin."}
        </span>
      )}
    </Row>
  );
}

function isChanged(lib: ServerLibrary, chosen: Mapping | undefined): boolean {
  if (!chosen) return false;
  if (chosen.enabled !== undefined && chosen.enabled !== lib.enabled) return true;
  return chosen.source_id !== undefined && (chosen.source_id !== (lib.source_id ?? null) || !!lib.source_lost);
}

/** Another server's libraries: whether each gets cards, and from which of the main server's. */
export function LibraryMapping({
  name,
  libraries,
  mainLibraries,
  chosen,
  onChange,
}: {
  name: string;
  libraries: ServerLibrary[];
  mainLibraries: ServerLibrary[];
  chosen: Record<number, Mapping>;
  onChange: (lib: ServerLibrary, change: Mapping) => void;
}) {
  const id = useId();
  const rows = libraries.map((lib) => ({
    lib,
    enabled: chosen[lib.id]?.enabled ?? lib.enabled,
    source: chosen[lib.id]?.source_id !== undefined ? chosen[lib.id].source_id! : (lib.source_id ?? null),
    lost: !!lib.source_lost && chosen[lib.id]?.source_id === undefined,
  }));
  const on = rows.filter((r) => r.enabled);
  const matched = on.filter((r) => r.source !== null).length;
  const any = on.filter((r) => r.source === null && !r.lost).length;
  const summary = [matched && `${matched} matched`, any && `${any} on Any library`].filter(Boolean).join(", ");
  return (
    <div className="flex flex-col border-b border-line">
      <div className="flex items-center gap-4 px-5 py-3 text-[13px]">
        <span className="min-w-0 flex-1 text-muted">
          <span className="font-semibold text-text">Libraries on {name}</span>
          {summary && ` · ${summary}`}
        </span>
        <span className="hidden w-[232px] md:block">Gets cards from</span>
      </div>
      {rows.map(({ lib, enabled, source, lost }) => (
        <div key={lib.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-5 py-3">
          <div className="order-2 md:order-1">
            <Toggle label={`Send cards to ${lib.title}`} checked={enabled} onChange={(v) => onChange(lib, { enabled: v })} />
          </div>
          <div className="order-1 flex min-w-0 flex-1 flex-col gap-0.5 md:order-2">
            <span className="text-sm font-semibold">{lib.title}</span>
            <span className="text-xs text-muted">
              {!enabled ? "Gets no cards. The ones there stay." : lib.show_count === null ? "Not synced yet" : `${lib.show_count} ${lib.show_count === 1 ? "show" : "shows"}`}
            </span>
          </div>
          {enabled && (
            <div className="order-3 flex w-full flex-col gap-1.5 md:w-[232px]">
              <label htmlFor={`${id}-${lib.id}`} className="text-xs text-muted md:sr-only">
                {lib.title} gets cards from
              </label>
              <select
                id={`${id}-${lib.id}`}
                className={cx(inputClass, lost && "!border-stale")}
                value={lost ? "lost" : (source ?? "any")}
                onChange={(e) => onChange(lib, { source_id: e.target.value === "any" ? null : Number(e.target.value) })}
              >
                {lost && (
                  <option value="lost" disabled>
                    Choose a library
                  </option>
                )}
                <option value="any">Any library</option>
                {mainLibraries
                  .filter((m) => m.enabled || m.id === source)
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.title}
                    </option>
                  ))}
              </select>
              <WhyThisOne lib={lib} source={source} lost={lost} mainLibraries={mainLibraries} onUse={(id) => onChange(lib, { source_id: id })} />
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

/** Under a library's choice: how many of its shows that library has too, or the one that goes better with it. */
function WhyThisOne({
  lib,
  source,
  lost,
  mainLibraries,
  onUse,
}: {
  lib: ServerLibrary;
  source: number | null;
  lost: boolean;
  mainLibraries: ServerLibrary[];
  onUse: (id: number) => void;
}) {
  const count = (id: number) => `${lib.matches?.[id] ?? 0} of ${lib.show_count} ${lib.show_count === 1 ? "show matches" : "shows match"}`;
  const suggested = lib.suggested_id !== source ? mainLibraries.find((m) => m.id === lib.suggested_id) : undefined;
  return (
    <div className="flex flex-col gap-1 text-xs">
      {lost ? (
        <span className="text-stale">Its library on the main server is gone</span>
      ) : !lib.show_count || !lib.matches ? null : source !== null ? (
        <span className={lib.matches[source] ? "text-approved" : "text-stale"}>{count(source)}</span>
      ) : (
        !suggested && <span className="text-muted">No clear match, so any library is used</span>
      )}
      {suggested && (
        <span className="text-muted">
          <button type="button" className="font-semibold text-text hover:underline" onClick={() => onUse(suggested.id)}>
            Use {suggested.title}
          </button>
          {" · "}
          {count(suggested.id)}
        </span>
      )}
    </div>
  );
}

const COLUMNS = [
  { field: "enabled", label: "Included", hint: "Include" },
  { field: "spoiler_safe", label: "Spoiler-safe", hint: "Spoiler-safe stills for" },
] as const;

function MainLibraries({
  label,
  libraries,
  chosen,
  onChange,
}: {
  label: string;
  libraries: LibraryInfo[] | null;
  chosen: Record<number, Partial<Pick<LibraryInfo, "enabled" | "spoiler_safe">>>;
  onChange: (lib: LibraryInfo, change: Partial<Pick<LibraryInfo, "enabled" | "spoiler_safe">>) => void;
}) {
  return (
    <div className="flex flex-col border-b border-line">
      <div className="flex items-center gap-4 px-5 py-3">
        <span className="flex-1 text-[13px] font-semibold">TV libraries on {label}</span>
        {COLUMNS.map((c) => (
          <span key={c.field} className="w-20 text-center text-xs text-muted md:w-24">
            {c.label}
          </span>
        ))}
      </div>
      {!libraries ? (
        <div className="flex items-center gap-3 px-5 pb-4 text-sm text-muted">
          <Spinner /> Loading…
        </div>
      ) : libraries.length === 0 ? (
        <p className="px-5 pb-4 text-sm text-muted">No TV libraries found on this server.</p>
      ) : (
        libraries.map((lib) => {
          const now = { ...lib, ...chosen[lib.id] };
          return (
            <div key={lib.id} className="flex items-center gap-4 border-t border-line px-5 py-3">
              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="text-sm font-semibold">{lib.title}</span>
                <span className="text-xs text-muted">
                  {!now.enabled ? "Not included" : lib.enabled ? `${lib.show_count} ${lib.show_count === 1 ? "show" : "shows"}` : "Included when you save"}
                </span>
              </div>
              {COLUMNS.map((c) => (
                <span key={c.field} className="flex w-20 justify-center md:w-24">
                  <Toggle label={`${c.hint} ${lib.title}`} checked={now[c.field]} onChange={(on) => onChange(lib, { [c.field]: on })} />
                </span>
              ))}
            </div>
          );
        })
      )}
      <p className="border-t border-line px-5 py-3 text-xs text-muted">Spoiler-safe stills use only TMDB stills and frames from the first third of each episode.</p>
    </div>
  );
}
