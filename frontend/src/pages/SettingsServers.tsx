import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, timeAgo, type MediaServerRow } from "../api";
import { Button, cx, Spinner } from "../ui";
import { JellyfinConnect, type ServerKind } from "./SetupJellyfin";
import { inputClass } from "./SignIn";

type AddKind = ServerKind | "plex";
const KINDS: { kind: AddKind; label: string }[] = [
  { kind: "jellyfin", label: "Jellyfin" },
  { kind: "emby", label: "Emby" },
  { kind: "tofa", label: "Tofa" },
  { kind: "plex", label: "Plex" },
];

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** Settings → Media server → Also send to: other servers that get every card. The main server stays the
 * only source of shows and stills; each other server keeps its own sent state, backup and change check. */
export function OtherServers({ mainLabel, onChanged }: { mainLabel: string; onChanged: () => Promise<void> }) {
  const [extras, setExtras] = useState<MediaServerRow[] | null>(null);
  const [adding, setAdding] = useState<AddKind | "choose" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);

  const load = () =>
    api
      .get<{ extras: MediaServerRow[] }>("/api/servers")
      .then((r) => setExtras(r.extras))
      .catch(() => setExtras([]));

  useEffect(() => {
    load();
  }, []);

  const added = async () => {
    setAdding(null);
    setError(null);
    try {
      await api.post("/api/sync"); // finds its episodes
    } catch {
      // a sync already running reads it too
    }
    await onChanged();
    await load();
    window.setTimeout(load, 4000);
  };

  const remove = async (s: MediaServerRow) => {
    if (!window.confirm(`Stop sending cards to ${s.name}? Cards already there stay there.`)) return;
    setBusy(s.id);
    try {
      await api.del(`/api/servers/${s.id}`);
      await onChanged();
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't remove it.");
    }
    setBusy(null);
  };

  const sendMissing = async (s: MediaServerRow) => {
    setBusy(s.id);
    try {
      await api.post(`/api/servers/${s.id}/send`);
      window.setTimeout(load, 3000);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't send them.");
    }
    setBusy(null);
  };

  return (
    <div className="flex flex-col gap-3">
      <span className="label-caps">Also send to</span>
      {error && <p className="px-1 text-sm text-failed">{error}</p>}
      {extras === null ? (
        <div className="flex items-center gap-3 px-1 text-sm text-muted">
          <Spinner /> Loading…
        </div>
      ) : (
        extras.length > 0 && (
          <div className="overflow-hidden rounded-2xl bg-surface">
            {extras.map((s) => {
              const c = s.counts;
              const replaced = c ? c.stale + c.taken_over : 0;
              return (
                <div key={s.id} className="flex items-center gap-4 border-t border-line px-5 py-3.5 first:border-t-0">
                  <span className={cx("h-2 w-2 shrink-0 rounded-full", s.sync?.error ? "bg-failed" : "bg-approved")} />
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="text-sm font-semibold">
                      {s.name} <span className="font-normal text-muted">· {s.label}</span>
                    </span>
                    <span className="truncate font-mono text-xs text-muted">
                      {s.base_url} · {s.last_sync_at ? `synced ${timeAgo(s.last_sync_at)}` : "not synced yet"}
                    </span>
                    {s.sync?.error ? (
                      <span className="text-xs text-failed">Last sync couldn't read it: {s.sync.error}</span>
                    ) : (
                      c && (
                        <span className="text-xs text-muted">
                          {plural(c.sent + c.stale + c.taken_over, "card")} there
                          {s.sync?.of_shows ? ` · ${s.sync.shows} of ${plural(s.sync.of_shows, "show")} found` : ""}
                          {replaced > 0 && <span className="text-stale"> · {replaced} replaced there</span>}
                          {c.failed > 0 && <span className="text-failed"> · {c.failed} couldn't be sent</span>}
                        </span>
                      )
                    )}
                    {!s.sync?.error && c && c.failed > 0 && c.failed_why && <span className="text-xs leading-5 text-failed">{c.failed_why}</span>}
                  </div>
                  {c && c.to_send > 0 && (
                    <Button onClick={() => sendMissing(s)} busy={busy === s.id} title={`Send cards already on ${mainLabel} to ${s.name}`}>
                      Send {plural(c.to_send, "card")}
                    </Button>
                  )}
                  <Button variant="ghost" onClick={() => remove(s)} disabled={busy === s.id}>
                    Remove
                  </Button>
                </div>
              );
            })}
          </div>
        )
      )}

      {adding === null && (
        <button className="self-start px-1 text-sm font-semibold text-accent hover:brightness-110" onClick={() => setAdding("choose")}>
          + Add a server
        </button>
      )}
      {adding === "choose" && (
        <div className="flex flex-col gap-3 rounded-xl bg-raised/40 p-4">
          <p className="text-sm text-muted">Which kind of server? It gets every card you send to {mainLabel}.</p>
          <div className="flex flex-wrap gap-2">
            {KINDS.map((k) => (
              <Button key={k.kind} onClick={() => setAdding(k.kind)}>
                {k.label}
              </Button>
            ))}
            <Button variant="ghost" onClick={() => setAdding(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {adding === "plex" && <AddPlex onAdded={added} onBack={() => setAdding("choose")} setError={setError} />}
      {adding && adding !== "choose" && adding !== "plex" && (
        <div className="flex flex-col gap-4 rounded-xl border border-line p-4">
          <JellyfinConnect
            kind={adding}
            extra
            connectWith={async (_label, call) => {
              await call(false);
              await added();
            }}
            askReplace={async () => false}
            onConnected={added}
            onBack={() => setAdding("choose")}
            setError={setError}
          />
        </div>
      )}

      <p className="px-1 text-xs text-muted">
        Shows, posters and stills come from {mainLabel}. Each sync finds the same episodes on the other servers, by TMDB, TVDB or IMDb
        id, then by title, season and number. Sending a card sends it to all of them; each keeps its own backup of the original.
      </p>
    </div>
  );
}

function AddPlex({ onAdded, onBack, setError }: { onAdded: () => Promise<void>; onBack: () => void; setError: (e: string | null) => void }) {
  const [url, setUrl] = useState("http://");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/plex/manual", { base_url: url, token: token.trim(), extra: true });
      await onAdded();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't connect.");
    }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4 rounded-xl border border-line p-4">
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
      <div className="flex items-center gap-4">
        <Button type="submit" variant="primary" busy={busy} disabled={token.trim().length < 4}>
          Connect
        </Button>
        <button type="button" className="text-sm text-muted hover:text-text" onClick={onBack}>
          ← Back
        </button>
      </div>
    </form>
  );
}
