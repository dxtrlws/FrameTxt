import { useEffect, useRef, useState } from "react";
import { api, ApiError, hasPlex, timeAgo, type LibraryInfo, type Status } from "../api";
import { Link, navigate } from "../router";
import { ServerLogo } from "../ServerLogo";
import { Banner, Button, Spinner, Toggle } from "../ui";
import { KometaSection } from "./SettingsKometa";
import { libraryNames, OtherServers } from "./SettingsServers";

type Summary = { on_plex: number; locked: number; changed: number; taken_over?: number };
type Field = "enabled" | "spoiler_safe";

const COLUMNS: { field: Field; label: string; hint: string }[] = [
  { field: "enabled", label: "Included", hint: "Include" },
  { field: "spoiler_safe", label: "Spoiler-safe", hint: "Spoiler-safe stills for" },
];

/** Settings → Media servers: the connected server, the others that get cards, its TV libraries, and Kometa (Plex only). */
export function PlexSettings({ status, onChanged }: { status: Status | null; onChanged: () => Promise<void> }) {
  const label = status?.server?.label ?? "the server";
  const canLock = status?.server?.can_lock ?? true;
  const [libs, setLibs] = useState<LibraryInfo[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ tone: "error" | "info"; text: string } | null>(null);
  const [plex, setPlex] = useState<Summary | null>(null);
  const [checking, setChecking] = useState(false);
  const syncTimer = useRef<number | undefined>(undefined);

  const loadPlex = () =>
    api
      .get<Summary>("/api/plex/summary")
      .then(setPlex)
      .catch(() => undefined);

  useEffect(() => {
    loadPlex();
    api
      .get<{ libraries: LibraryInfo[]; plex_error: { message: string } | null }>("/api/libraries?refresh=true")
      .then((r) => {
        setLibs(r.libraries);
        if (r.plex_error) setMessage({ tone: "error", text: `Couldn't refresh the list from the server: ${r.plex_error.message}` });
      })
      .catch((e) => setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't load libraries." }));
    return () => window.clearTimeout(syncTimer.current);
  }, []);

  const checkPlex = async () => {
    setChecking(true);
    try {
      await api.post("/api/plex/check");
      await onChanged();
      setMessage({ tone: "info", text: `Syncing with ${label}. Cards changed in ${label} go back to review.` });
      window.setTimeout(loadPlex, 4000);
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't start the check." });
    }
    setChecking(false);
  };

  // Each change is saved at once; the sync starts a moment later so a few quick changes share one.
  const change = async (lib: LibraryInfo, field: Field, on: boolean) => {
    if (!libs) return;
    const before = libs;
    const next = libs.map((l) => (l.id === lib.id ? { ...l, [field]: on } : l));
    setLibs(next);
    setSaving(true);
    try {
      const r = await api.put<{ libraries: LibraryInfo[] }>("/api/libraries", {
        libraries: next.map((l) => ({ id: l.id, enabled: l.enabled, spoiler_safe: l.spoiler_safe, auto_apply: l.auto_apply })),
      });
      setLibs(r.libraries);
      setMessage(null);
      window.clearTimeout(syncTimer.current);
      syncTimer.current = window.setTimeout(async () => {
        try {
          await api.post("/api/sync");
          await onChanged();
        } catch {
          // a sync already running picks the change up
        }
      }, 1500);
    } catch (e) {
      setLibs(before);
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't save." });
    }
    setSaving(false);
  };

  const server = status?.server;

  return (
    <>
      {message && <Banner tone={message.tone} title={message.text} />}

      <div className="flex flex-col gap-3">
        <span className="label-caps">Main server</span>
        <div className="flex flex-wrap items-center gap-4 rounded-2xl bg-surface px-5 py-4">
          {server ? (
            <>
              <ServerLogo kind={server.kind} />
              <div className="flex min-w-[min(100%,200px)] flex-1 flex-col gap-[3px]">
                <span className="flex items-center gap-2.5 text-[15px] leading-5 font-semibold">
                  <span className="truncate">{server.name}</span>
                  <span className="shrink-0 rounded-full border border-edge px-[9px] py-0.5 text-xs leading-4 text-muted">Main</span>
                </span>
                <span className="truncate font-mono text-xs text-muted">{server.base_url}</span>
                {libs && libs.length > 0 && <span className="text-[13px] leading-[18px]">{libraryNames(libs)}</span>}
                <span className="text-[13px] leading-[18px] text-muted">
                  {server.label}
                  {server.version && ` ${server.version}`} · {server.last_sync_at ? `synced ${timeAgo(server.last_sync_at)}` : "not synced yet"}
                </span>
              </div>
              <Button onClick={() => navigate("/setup?step=server")}>Change server</Button>
            </>
          ) : (
            <>
              <span className="h-2 w-2 shrink-0 rounded-full bg-queued" />
              <span className="flex-1 text-sm text-muted">Not connected.</span>
              <Button variant="primary" onClick={() => navigate("/setup?step=server")}>
                Connect
              </Button>
            </>
          )}
        </div>
        {server && plex && (
          <div className="flex items-center gap-4 px-1 text-sm">
            <span className="flex-1">
              {plex.on_plex} {plex.on_plex === 1 ? "card" : "cards"} on {label}
              {canLock && plex.on_plex > 0 && (
                <span className={plex.locked === plex.on_plex ? "text-approved" : "text-stale"}>
                  {" "}
                  · {plex.locked === plex.on_plex ? "all locked" : `${plex.locked} locked`}
                </span>
              )}
              {plex.changed > 0 && (
                <span className="text-stale">
                  {" "}
                  · {plex.changed} {canLock ? "changed" : "replaced"} in {label}
                </span>
              )}
              {!!plex.taken_over && <span className="text-stale"> · {plex.taken_over} replaced by another app</span>}
            </span>
            <button onClick={checkPlex} disabled={checking} className="flex items-center gap-2 font-semibold text-accent hover:brightness-110 disabled:opacity-50">
              {checking && <Spinner />}
              Check {label} now
            </button>
          </div>
        )}
        {server && canLock && (
          <p className="px-1 text-xs text-muted">
            Every sync checks whether something else replaced a card in {label}. The originals are backed up and can be put back from
            each show.
          </p>
        )}
        {server && !canLock && (
          <p className="flex gap-2.5 rounded-xl border border-line px-3.5 py-3 text-[13px] leading-[19px] text-muted">
            <span className="font-mono text-accent">i</span>
            <span>
              {label} can't lock just the episode picture. FrameTxt checks after each sync and tells you if a card was replaced, for
              example by a metadata refresh. The originals are backed up and can be put back from each show.
            </span>
          </p>
        )}
      </div>

      {server && <OtherServers mainLabel={label} onChanged={onChanged} />}

      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-4 px-5">
          <span className="label-caps flex flex-1 items-center gap-3">
            TV libraries {saving && <Spinner className="text-muted" />}
          </span>
          {COLUMNS.map((c) => (
            <span key={c.field} className="w-24 text-center text-xs text-muted">
              {c.label}
            </span>
          ))}
        </div>
        {!libs ? (
          <div className="flex items-center gap-3 px-5 text-sm text-muted">
            <Spinner /> Loading…
          </div>
        ) : libs.length === 0 ? (
          <p className="px-5 text-sm text-muted">No TV libraries found on this server.</p>
        ) : (
          <div className="overflow-hidden rounded-2xl bg-surface">
            {libs.map((lib) => (
              <div key={lib.id} className="flex items-center gap-4 border-t border-line px-5 py-3.5 first:border-t-0">
                <div className="flex flex-1 flex-col gap-0.5">
                  <span className="text-sm font-semibold">{lib.title}</span>
                  <span className="text-xs text-muted">
                    {lib.enabled ? `${lib.show_count} ${lib.show_count === 1 ? "show" : "shows"}` : "Not included"}
                  </span>
                </div>
                {COLUMNS.map((c) => (
                  <span key={c.field} className="flex w-24 justify-center">
                    <Toggle label={`${c.hint} ${lib.title}`} checked={lib[c.field]} onChange={(on) => change(lib, c.field, on)} />
                  </span>
                ))}
              </div>
            ))}
          </div>
        )}
        <p className="px-1 text-xs text-muted">
          Changes are saved as you make them and start a sync. FrameTxt also syncs on its own (every 6 hours unless you change it in
          Settings → Schedules). Spoiler-safe stills use only TMDB stills and frames from the first third of each episode. To send new
          episodes' cards to {label} without review, see{" "}
          <Link href="/settings/new-episodes" className="font-semibold text-text hover:underline">
            New episodes
          </Link>
          .
        </p>
      </div>

      {/* Kometa only works with Plex: shown when a Plex server gets cards (the main one or another). */}
      {hasPlex(status) && <KometaSection status={status} />}
    </>
  );
}
