import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type AddingServer, type ServerLibrary } from "../api";
import { ServerLogo } from "../ServerLogo";
import { Button, cx } from "../ui";
import { LibraryMapping, type Mapping } from "./EditServer";
import { JellyfinConnect, type ServerKind } from "./SetupJellyfin";
import { inputClass } from "./SignIn";

type AddKind = ServerKind | "plex";
const KINDS: { kind: AddKind; label: string }[] = [
  { kind: "plex", label: "Plex" },
  { kind: "jellyfin", label: "Jellyfin" },
  { kind: "emby", label: "Emby" },
  { kind: "tofa", label: "Tofa" },
];

const drop = (server: AddingServer) => api.del(`/api/servers/adding/${server.adding}`).catch(() => undefined);

/** Settings → Media servers → Add a server: sign in, then see which of the main server's libraries each of its libraries gets
 * cards from. Nothing is saved until the end. */
export function AddServer({
  mainLabel,
  mainLibraries,
  onAdded,
  onClose,
}: {
  mainLabel: string;
  mainLibraries: ServerLibrary[];
  onAdded: () => Promise<void>;
  onClose: () => void;
}) {
  const [kind, setKind] = useState<AddKind | null>(null);
  const [found, setFound] = useState<AddingServer | null>(null);
  const [chosen, setChosen] = useState<Record<number, Mapping>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Signed in to and not added: dropped when this closes, also by going to another page.
  const waiting = useRef<AddingServer | null>(null);
  const closed = useRef(false);

  useEffect(() => {
    closed.current = false;
    return () => {
      closed.current = true;
      if (waiting.current) drop(waiting.current);
      waiting.current = null;
    };
  }, []);

  const signedIn = async (server: AddingServer) => {
    if (closed.current) {
      await drop(server);
      return;
    }
    waiting.current = server;
    setChosen(Object.fromEntries(server.libraries.map((l) => [l.id, { source_id: l.suggested_id }])));
    setFound(server);
  };

  const back = () => {
    if (waiting.current) drop(waiting.current);
    waiting.current = null;
    setFound(null);
    setError(null);
  };

  const add = async () => {
    if (!found) return;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/api/servers/adding/${found.adding}`, { libraries: found.libraries.map((l) => ({ id: l.id, ...chosen[l.id] })) });
      waiting.current = null;
      await onAdded();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't add it.");
      setBusy(false);
    }
  };

  if (found)
    return (
      <section aria-label="Add a server" className="flex flex-col overflow-hidden rounded-2xl bg-surface">
        <div className="flex flex-col gap-4 border-b border-line p-5">
          <span className="label-caps">Add a server · step 2 of 2</span>
          <div className="flex items-center gap-3.5">
            <ServerLogo kind={found.server.kind} />
            <div className="flex min-w-0 flex-col gap-[3px]">
              <span className="truncate text-[15px] leading-5 font-semibold">{found.server.name}</span>
              <span className="text-[13px] leading-[18px] text-muted">
                Connected to {found.server.label}. {found.libraries.length ? "FrameTxt paired its libraries by the shows they share." : "It has no TV libraries yet."}
              </span>
            </div>
          </div>
        </div>
        {found.libraries.length > 0 && (
          <LibraryMapping
            name={found.server.name}
            libraries={found.libraries}
            mainLibraries={mainLibraries}
            chosen={chosen}
            onChange={(lib, change) => setChosen((now) => ({ ...now, [lib.id]: { ...now[lib.id], ...change } }))}
          />
        )}
        {error && (
          <p role="alert" className="px-5 pt-4 text-sm text-failed">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2.5 px-5 py-4 max-md:[&>*]:flex-1">
          <Button onClick={back} disabled={busy}>
            Back
          </Button>
          <Button variant="primary" onClick={add} busy={busy}>
            Add {found.server.name}
          </Button>
        </div>
      </section>
    );

  return (
    <section aria-label="Add a server" className="flex flex-col gap-4 rounded-2xl bg-surface p-5">
      <span className="label-caps">Add a server · step 1 of 2</span>
      <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
        {KINDS.map((k) => (
          <button
            key={k.kind}
            type="button"
            aria-pressed={kind === k.kind}
            onClick={() => {
              setError(null);
              setKind(k.kind);
            }}
            className={cx(
              "flex items-center gap-3 rounded-xl border p-3 text-left text-[15px] font-semibold transition-colors",
              kind === k.kind ? "border-text bg-raised" : "border-edge hover:border-accent/60 hover:bg-raised/50",
            )}
          >
            <ServerLogo kind={k.kind} small />
            {k.label}
          </button>
        ))}
      </div>
      {!kind && <p className="text-[13px] leading-[18px] text-muted">It gets every card you send to {mainLabel}.</p>}
      {kind === "plex" && <PlexToken onSignedIn={signedIn} setError={setError} />}
      {kind && kind !== "plex" && <JellyfinConnect key={kind} kind={kind} onHeld={signedIn} setError={setError} />}
      {error && (
        <p role="alert" className="text-sm text-failed">
          {error}
        </p>
      )}
      <Button className="self-end" onClick={onClose}>
        Cancel
      </Button>
    </section>
  );
}

function PlexToken({ onSignedIn, setError }: { onSignedIn: (server: AddingServer) => Promise<void>; setError: (e: string | null) => void }) {
  const [url, setUrl] = useState("http://");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSignedIn(await api.post<AddingServer>("/api/plex/manual", { base_url: url, token: token.trim(), extra: true }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't connect.");
    }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className="flex flex-col gap-2 text-xs text-muted" htmlFor="extra-plex-url">
        Plex address
        <input
          id="extra-plex-url"
          className={cx(inputClass, "font-mono")}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="http://192.168.1.30:32400"
          spellCheck={false}
          autoCapitalize="none"
          required
        />
      </label>
      <label className="flex flex-col gap-2 text-xs text-muted" htmlFor="extra-plex-token">
        Plex token
        <input
          id="extra-plex-token"
          type="password"
          className={cx(inputClass, "font-mono")}
          value={token}
          onChange={(e) => setToken(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          required
        />
      </label>
      <p className="text-xs text-muted">The token of an account that owns the server. FrameTxt keeps it encrypted.</p>
      <Button type="submit" variant="primary" className="self-start" busy={busy} disabled={token.trim().length < 4}>
        Connect
      </Button>
    </form>
  );
}
