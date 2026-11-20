import { useEffect, useState } from "react";
import { api, ApiError, timeAgo, type LibraryInfo, type Status } from "../api";
import { navigate } from "../router";
import { Banner, Button, PageHeader, Spinner, Toggle } from "../ui";

export function Settings({ status, onChanged }: { status: Status | null; onChanged: () => Promise<void> }) {
  const [libs, setLibs] = useState<LibraryInfo[] | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ tone: "error" | "info"; text: string } | null>(null);

  useEffect(() => {
    api
      .get<{ libraries: LibraryInfo[]; plex_error: { message: string } | null }>("/api/libraries?refresh=true")
      .then((r) => {
        setLibs(r.libraries);
        if (r.plex_error) setMessage({ tone: "error", text: `Couldn't refresh the list from Plex: ${r.plex_error.message}` });
      })
      .catch((e) => setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't load libraries." }));
  }, []);

  const save = async () => {
    if (!libs) return;
    setSaving(true);
    try {
      const r = await api.put<{ libraries: LibraryInfo[] }>("/api/libraries", {
        libraries: libs.map((l) => ({ id: l.id, enabled: l.enabled })),
      });
      setLibs(r.libraries);
      setDirty(false);
      await api.post("/api/sync");
      await onChanged();
      setMessage({ tone: "info", text: "Saved. A sync has started so the Library matches." });
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Couldn't save." });
    }
    setSaving(false);
  };

  const server = status?.server;
  const section = "flex flex-col gap-4 rounded-xl border border-line bg-surface p-6";

  return (
    <div className="flex max-w-[880px] flex-col gap-7 px-10 py-9">
      <PageHeader title="Settings" />
      {message && <Banner tone={message.tone} title={message.text} />}

      <section className={section}>
        <span className="label-caps">Plex server</span>
        {server ? (
          <div className="flex items-center gap-6">
            <div className="flex flex-1 flex-col gap-1">
              <span className="text-[15px] font-semibold">{server.name}</span>
              <span className="font-mono text-xs text-muted">
                {server.base_url}
                {server.version && ` · Plex ${server.version}`} · last sync {timeAgo(server.last_sync_at)}
              </span>
            </div>
            <Button onClick={() => navigate("/setup?step=plex")}>Reconnect or change server</Button>
          </div>
        ) : (
          <p className="text-sm text-muted">Not connected.</p>
        )}
      </section>

      <section className={section}>
        <div className="flex items-center justify-between">
          <span className="label-caps">TV libraries</span>
          <Button variant="primary" onClick={save} busy={saving} disabled={!dirty}>
            Save and sync
          </Button>
        </div>
        {!libs ? (
          <div className="flex items-center gap-3 text-sm text-muted">
            <Spinner /> Loading…
          </div>
        ) : (
          libs.map((lib) => (
            <div key={lib.id} className="flex items-center gap-4 border-t border-line pt-4">
              <div className="flex flex-1 flex-col gap-0.5">
                <span className="text-sm font-medium">{lib.title}</span>
                <span className="text-xs text-muted">{lib.enabled ? `${lib.show_count} ${lib.show_count === 1 ? "show" : "shows"}` : "Not included"}</span>
              </div>
              <Toggle
                label={`Include ${lib.title}`}
                checked={lib.enabled}
                onChange={(on) => {
                  setLibs(libs.map((l) => (l.id === lib.id ? { ...l, enabled: on } : l)));
                  setDirty(true);
                }}
              />
            </div>
          ))
        )}
        <p className="text-xs text-muted">
          FrameTxt syncs on its own every 6 hours (change it with FRAMETXT_SYNC_HOURS). Per-library auto-apply and
          spoiler-safe stills arrive with card layout.
        </p>
      </section>

      <section className={section}>
        <span className="label-caps">About</span>
        <div className="flex flex-col gap-1">
          <span className="text-sm">FrameTxt {status?.version}</span>
          <span className="text-xs text-muted">Designed episode thumbnails for Plex. FrameTxt is not affiliated with Plex Inc.</span>
        </div>
      </section>
    </div>
  );
}
