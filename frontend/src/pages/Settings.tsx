import { useEffect, useState } from "react";
import { api, ApiError, timeAgo, type LibraryInfo, type Status } from "../api";
import { navigate } from "../router";
import { AiModelList, ImageModelForm, MediaForm, StillsForm, TmdbForm } from "../SettingsForms";
import { Banner, Button, PageHeader, Spinner, Toggle } from "../ui";

function TmdbLogo() {
  const [failed, setFailed] = useState(false);
  return (
    <a href="https://www.themoviedb.org" target="_blank" rel="noreferrer" className="shrink-0 text-sm font-semibold text-review">
      {failed ? "The Movie Database (TMDB)" : <img src="/tmdb-logo.svg" alt="The Movie Database (TMDB)" className="h-5 w-auto" onError={() => setFailed(true)} />}
    </a>
  );
}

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
        libraries: libs.map((l) => ({ id: l.id, enabled: l.enabled, spoiler_safe: l.spoiler_safe })),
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
              <label className="flex items-center gap-2.5 text-xs text-muted">
                Spoiler-safe stills
                <Toggle
                  label={`Spoiler-safe stills for ${lib.title}`}
                  checked={lib.spoiler_safe}
                  onChange={(on) => {
                    setLibs(libs.map((l) => (l.id === lib.id ? { ...l, spoiler_safe: on } : l)));
                    setDirty(true);
                  }}
                />
              </label>
              <label className="flex items-center gap-2.5 text-xs text-muted">
                Included
                <Toggle
                  label={`Include ${lib.title}`}
                  checked={lib.enabled}
                  onChange={(on) => {
                    setLibs(libs.map((l) => (l.id === lib.id ? { ...l, enabled: on } : l)));
                    setDirty(true);
                  }}
                />
              </label>
            </div>
          ))
        )}
        <p className="text-xs text-muted">
          FrameTxt syncs on its own every 6 hours (change it with FRAMETXT_SYNC_HOURS). Spoiler-safe stills use only TMDB
          stills and frames from the first third of each episode. Auto-apply arrives with the review screens.
        </p>
      </section>

      <section className={section}>
        <span className="label-caps">TMDB</span>
        <TmdbForm onSaved={onChanged} />
      </section>

      <section className={section}>
        <span className="label-caps">Still sources</span>
        <StillsForm />
      </section>

      <section className={section}>
        <span className="label-caps">AI model</span>
        <p className="text-xs text-muted">
          Used to <span className="text-text">look at</span> images, not to draw them: it picks where the text goes on each
          card, reads the title lettering off a show's poster, and checks the spelling of title art. Claude, GPT, Gemini and
          Ollama vision models all work here. To draw title art, add an image model below.
        </p>
        <AiModelList />
      </section>

      <section className={section}>
        <span className="label-caps">Image model (title art)</span>
        <ImageModelForm onSaved={onChanged} />
      </section>

      <section className={section}>
        <span className="label-caps">Media folder</span>
        <MediaForm onSaved={onChanged} />
      </section>

      <section className={section}>
        <span className="label-caps">Placement</span>
        <div className="flex flex-col gap-1.5 text-sm">
          <span className={status?.capabilities.face_detection ? "text-approved" : "text-stale"}>
            {status?.capabilities.face_detection ? "✓ Face detection is on" : "Face detection is off: the model file is missing from the image"}
          </span>
          <span className="text-xs text-muted">
            {status?.capabilities.fonts} title fonts available. Add your own .ttf or .otf files to the fonts folder inside
            /config and restart.
          </span>
        </div>
      </section>

      <section className={section}>
        <span className="label-caps">About</span>
        <div className="flex flex-col gap-1">
          <span className="text-sm">FrameTxt {status?.version}</span>
          <span className="text-xs text-muted">Designed episode thumbnails for Plex. FrameTxt is not affiliated with Plex Inc.</span>
        </div>
        <div className="flex items-center gap-5 border-t border-line pt-4">
          <TmdbLogo />
          <span className="text-xs text-muted">This product uses the TMDB API but is not endorsed or certified by TMDB.</span>
        </div>
      </section>
    </div>
  );
}
