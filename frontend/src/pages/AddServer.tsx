import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type AddingServer, type ServerLibrary } from "../api";
import { ServerLogo } from "../ServerLogo";
import { Button, cx } from "../ui";
import { FieldRow, monoInput, Problem } from "./SettingsParts";
import { LibraryMapping, type Mapping } from "./EditServer";
import { JellyfinConnect, type ServerKind } from "./SetupJellyfin";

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
      <section aria-label="Add a server" className="flex flex-col rounded-xl bg-surface">
        <div className="flex flex-col gap-4 px-4 py-4 @lg:px-5">
          <Heading step={2} />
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
        <Problem text={error} />
        <div className="flex justify-end gap-2 border-t border-line px-4 py-3.5 @lg:px-5 max-md:[&>*]:flex-1">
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
    <section aria-label="Add a server" className="flex flex-col gap-4 rounded-xl bg-surface px-4 py-4 @lg:px-5">
      <Heading step={1} />
      <div className="grid grid-cols-2 gap-2 @xl:grid-cols-4">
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
              "flex items-center gap-3 rounded-lg border p-2.5 text-left text-sm font-semibold",
              kind === k.kind ? "border-text bg-raised" : "border-edge hover:bg-raised/50",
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
      <Button type="button" className="self-end" onClick={onClose}>
        Cancel
      </Button>
    </section>
  );
}

function Heading({ step }: { step: number }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <h2 className="text-base leading-[22px] font-semibold">Add a server</h2>
      <span className="text-[13px] text-muted">Step {step} of 2</span>
    </div>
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
      <FieldRow bare label="Plex address" htmlFor="extra-plex-url">
        <input
          id="extra-plex-url"
          className={monoInput}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="http://192.168.1.30:32400"
          spellCheck={false}
          autoCapitalize="none"
          required
        />
      </FieldRow>
      <FieldRow bare label="Plex token" htmlFor="extra-plex-token" hint="The token of an account that owns the server. FrameTxt keeps it encrypted.">
        <input id="extra-plex-token" type="password" className={monoInput} value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" spellCheck={false} required />
      </FieldRow>
      <Button type="submit" variant="primary" className="self-start" busy={busy} disabled={token.trim().length < 4}>
        Connect
      </Button>
    </form>
  );
}
