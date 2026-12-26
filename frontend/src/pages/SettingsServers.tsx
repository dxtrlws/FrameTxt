import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, timeAgo, type MediaServerRow, type MissingShow, type ServerLibrary, type ShowThere } from "../api";
import { Link } from "../router";
import { ServerLogo } from "../ServerLogo";
import { Button, cx, Spinner } from "../ui";
import { EditServer } from "./EditServer";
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

/** "TV Shows, Kids TV and Anime": the libraries that are on, or all of them when none is. */
export function libraryNames(libraries: { title: string; enabled: boolean }[]): string {
  const on = libraries.filter((l) => l.enabled);
  const names = (on.length ? on : libraries).map((l) => l.title);
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** Settings → Media servers → Other servers: the ones that get every card too. The main server stays the
 * only source of shows and stills; each other server keeps its own sent state, backup and change check. */
export function OtherServers({ mainLabel, onChanged }: { mainLabel: string; onChanged: () => Promise<void> }) {
  const [extras, setExtras] = useState<MediaServerRow[] | null>(null);
  const [mainLibraries, setMainLibraries] = useState<ServerLibrary[]>([]);
  const [adding, setAdding] = useState<AddKind | "choose" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  // The server whose missing shows are shown (`?missing=<id>`: from "Match by hand" on the show page)
  const [open, setOpen] = useState<number | null>(() => Number(new URLSearchParams(window.location.search).get("missing")) || null);

  const load = () =>
    api
      .get<{ main: MediaServerRow | null; extras: MediaServerRow[] }>("/api/servers")
      .then((r) => {
        setMainLibraries(r.main?.libraries ?? []);
        setExtras(r.extras);
      })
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

  const saved = async (needsSync: boolean) => {
    setEditing(null);
    if (needsSync) await api.post("/api/sync").catch(() => undefined); // one already running reads it too
    await onChanged();
    await load();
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
      <span className="label-caps">Other servers</span>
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
              if (editing === s.id)
                return (
                  <div key={s.id} className="border-t border-line first:border-t-0">
                    <EditServer
                      server={s}
                      mainLibraries={mainLibraries}
                      onSaved={(_server, needsSync) => saved(needsSync)}
                      onClose={() => setEditing(null)}
                      footer={
                        <Button type="button" className="!bg-failed/15 !text-failed hover:!bg-failed/25" onClick={() => remove(s)} busy={busy === s.id}>
                          Remove
                        </Button>
                      }
                    />
                  </div>
                );
              return (
                <div key={s.id} className="border-t border-line first:border-t-0">
                <div className="flex flex-wrap items-center gap-4 px-5 py-4">
                  <ServerLogo kind={s.kind} />
                  <div className="flex min-w-0 flex-1 basis-60 flex-col gap-[3px]">
                    <span className="text-[15px] leading-5 font-semibold">{s.name}</span>
                    <span className="truncate font-mono text-xs text-muted">{s.base_url}</span>
                    {s.libraries.length > 0 && <span className="text-[13px] leading-[18px]">{libraryNames(s.libraries)}</span>}
                    <span className="text-[13px] leading-[18px] text-muted">
                      {s.label}
                      {s.version && ` ${s.version}`} · {s.last_sync_at ? `synced ${timeAgo(s.last_sync_at)}` : "not synced yet"}
                    </span>
                    {s.sync?.error ? (
                      <span className="text-xs text-failed">Last sync couldn't read it: {s.sync.error}</span>
                    ) : (
                      c && (
                        <span className="text-xs text-muted">
                          {plural(c.sent + c.stale + c.taken_over, "card")} there
                          {s.sync?.of_shows ? ` · ${s.sync.shows} of ${plural(s.sync.of_shows, "show")} with cards found` : ""}
                          {!!s.sync?.missing && (
                            <button className="ml-1 font-semibold text-accent hover:brightness-110" onClick={() => setOpen(open === s.id ? null : s.id)}>
                              · {open === s.id ? "Hide" : "See"} what's missing ({s.sync.missing})
                            </button>
                          )}
                          {replaced > 0 && <span className="text-stale"> · {replaced} replaced there</span>}
                          {c.kept > 0 && <span> · keeping {plural(c.kept, "picture")} of its own</span>}
                          {c.artist > 0 && <span> · {plural(c.artist, "artist card")}</span>}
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
                  <Button onClick={() => setEditing(s.id)} disabled={busy === s.id} aria-label={`Edit ${s.name}`}>
                    Edit
                  </Button>
                </div>
                {open === s.id && <MissingShows server={s} onMatched={load} />}
                </div>
              );
            })}
          </div>
        )
      )}

      {adding === null && (
        <div className="flex items-center gap-4 rounded-2xl border border-dashed border-edge px-5 py-3.5">
          <span className="flex-1 text-[13px] leading-[18px] text-muted">Plex, Jellyfin, Emby or Tofa. It gets every card you send.</span>
          <Button onClick={() => setAdding("choose")}>Add a server</Button>
        </div>
      )}
      {adding === "choose" && (
        <div className="flex flex-col gap-3 rounded-2xl bg-surface p-5">
          <p className="text-sm text-muted">Which kind of server? It gets every card you send to {mainLabel}.</p>
          <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
            {KINDS.map((k) => (
              <button
                key={k.kind}
                onClick={() => setAdding(k.kind)}
                className="flex items-center gap-3 rounded-xl border border-edge p-3 text-left text-[15px] font-semibold transition-colors hover:border-accent/60 hover:bg-raised/50"
              >
                <ServerLogo kind={k.kind} small />
                {k.label}
              </button>
            ))}
          </div>
          <Button variant="ghost" className="self-end" onClick={() => setAdding(null)}>
            Cancel
          </Button>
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

const WHY: Record<MissingShow["reason"], (name: string) => string> = {
  no_match: (n) => `No show on ${n} has the same TMDB, TVDB or IMDb id, or the same title. Check it's in a library ${n} reads and matched to the right show there, then sync. Or match it here.`,
  title_shared: (n) => `More than one show on ${n} has this title, and none has the same id. Match it here.`,
  hand_gone: (n) => `The show you matched it to isn't on ${n} any more. Match it again.`,
  episodes: (n) => `Found, but these episodes with cards aren't on ${n}. It may not have them yet, or numbers them differently.`,
};

/** Shows with cards that weren't found on one of the other servers at the last sync, why, and a way to match
 * each by hand. */
function MissingShows({ server, onMatched }: { server: MediaServerRow; onMatched: () => Promise<void> }) {
  const [shows, setShows] = useState<MissingShow[] | null>(null);
  const [matching, setMatching] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = () =>
    api
      .get<{ shows: MissingShow[] }>(`/api/servers/${server.id}/missing`)
      .then((r) => setShows(r.shows))
      .catch(() => setShows([]));

  useEffect(() => {
    load();
  }, [server.id, server.sync?.at]);

  const matched = async (msg: string) => {
    setMatching(null);
    setNote(msg);
    await onMatched();
    window.setTimeout(async () => {
      await load();
      await onMatched();
    }, 4000);
  };

  if (shows === null)
    return (
      <div className="flex items-center gap-2 px-5 pb-4 text-xs text-muted">
        <Spinner /> Loading…
      </div>
    );
  return (
    <div className="flex flex-col gap-2 px-5 pb-4">
      {note && <p className="text-xs text-approved">{note}</p>}
      {shows.length === 0 ? (
        <p className="text-xs text-muted">Nothing missing at the last sync.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line rounded-xl bg-raised/40">
          {shows.map((m) => (
            <li key={m.show_id} className="flex flex-col gap-1.5 px-4 py-3">
              <div className="flex items-center gap-3">
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="text-sm">
                    <Link href={`/shows/${m.show_id}`} className="font-semibold text-text hover:underline">
                      {m.title}
                    </Link>
                    <span className="text-muted">
                      {m.year ? ` (${m.year})` : ""}
                      {m.library ? ` · ${m.library}` : ""} · {plural(m.cards, "card")}
                      {m.by_hand ? " · matched by hand" : ""}
                    </span>
                  </span>
                  <span className="text-xs leading-5 text-muted">{WHY[m.reason](server.name)}</span>
                  {m.episodes && m.episodes.length > 0 && <span className="font-mono text-xs text-muted">{m.episodes.join(" · ")}</span>}
                </div>
                {m.reason !== "episodes" && matching !== m.show_id && (
                  <Button onClick={() => setMatching(m.show_id)}>Match</Button>
                )}
              </div>
              {matching === m.show_id && (
                <MatchSearch server={server} show={m} onDone={matched} onCancel={() => setMatching(null)} />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function MatchSearch({
  server,
  show,
  onDone,
  onCancel,
}: {
  server: MediaServerRow;
  show: MissingShow;
  onDone: (msg: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [q, setQ] = useState(show.title);
  const [found, setFound] = useState<ShowThere[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const search = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.get<{ shows: ShowThere[] }>(`/api/servers/${server.id}/shows?${new URLSearchParams({ q: q.trim() })}`);
      setFound(r.shows);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't search.");
    }
    setBusy(false);
  };

  useEffect(() => {
    search();
  }, []);

  const pick = async (there: ShowThere) => {
    setBusy(true);
    try {
      await api.put(`/api/servers/${server.id}/match`, { show_id: show.show_id, remote_id: there.id });
      await onDone(`${show.title} is matched to ${there.title} on ${server.name}. Syncing now; its cards can then be sent.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't match it.");
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line p-3">
      <form onSubmit={search} className="flex items-center gap-2">
        <input className={cx(inputClass, "flex-1")} value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${server.name}`} />
        <Button type="submit" busy={busy}>
          Search
        </Button>
        <Button variant="ghost" type="button" onClick={onCancel}>
          Cancel
        </Button>
      </form>
      {error && <p className="text-xs text-failed">{error}</p>}
      {found && found.length === 0 && <p className="text-xs text-muted">No show on {server.name} has that in its title.</p>}
      {found && found.length > 0 && (
        <ul className="flex flex-col">
          {found.map((t) => (
            <li key={t.id}>
              <button
                className="flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-raised disabled:opacity-50"
                disabled={busy}
                onClick={() => pick(t)}
              >
                <span className="font-semibold">{t.title}</span>
                <span className="text-xs text-muted">
                  {t.year ?? ""} · {t.library}
                  {t.tmdb_id ? ` · TMDB ${t.tmdb_id}` : ""}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
