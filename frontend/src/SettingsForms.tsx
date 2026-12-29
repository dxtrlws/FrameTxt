// Forms shared by the setup wizard and the Settings pages: TMDB key, AI model, media folder. The TMDB key and the media
// folder are rows for a section (pages/SettingsParts.tsx).
import { useEffect, useId, useState, type FormEvent } from "react";
import { api, ApiError, FRAMETXT_HEADER, type AIModel, type MediaSettings, type ModelTest } from "./api";
import { Select } from "./components/ui/select";
import { Button, cx, Spinner, Toggle } from "./ui";
import { server } from "./server";
import { Block, ChoiceBox, Dot, FieldRow, monoInput, Problem, Row, Shown, State, textButton, Choices } from "./pages/SettingsParts";

// -- TMDB ------------------------------------------------------------------------------

type TmdbKey = { configured: boolean; key: string | null };

export function TmdbForm({ onSaved }: { onSaved?: () => void }) {
  const id = useId();
  const [state, setState] = useState<TmdbKey | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<TmdbKey>("/api/settings/tmdb").then(setState).catch(() => setState({ configured: false, key: null }));
  }, []);

  const close = () => {
    setReplacing(false);
    setKey("");
    setError(null);
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setState(await api.put("/api/settings/tmdb", { key }));
      close();
      onSaved?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save the key.");
    }
    setBusy(false);
  };

  const remove = async () => {
    const r = await fetch("/api/settings/tmdb", { method: "DELETE", headers: FRAMETXT_HEADER });
    if (!r.ok) return setError("Couldn't remove the key.");
    setState(await r.json());
    onSaved?.();
  };

  if (!state)
    return (
      <Block>
        <Spinner className="text-muted" />
      </Block>
    );
  return (
    <>
      {state.configured && !replacing ? (
        <FieldRow label="Key">
          <div className="flex items-center gap-2">
            <Shown
              action={
                <button type="button" onClick={() => setReplacing(true)} className={cx(textButton, "font-sans")}>
                  Replace
                </button>
              }
            >
              {state.key}
            </Shown>
            <Button type="button" variant="ghost" onClick={remove}>
              Remove
            </Button>
          </div>
        </FieldRow>
      ) : (
        <form onSubmit={save}>
          <FieldRow
            label={replacing ? "New key" : "Key"}
            htmlFor={id}
            hint={
              <>
                Free from{" "}
                <a className="underline" href="https://www.themoviedb.org/settings/api" target="_blank" rel="noreferrer">
                  themoviedb.org → Settings → API
                </a>
                . Either the short API key or the long read access token works.
              </>
            }
          >
            <div className="flex flex-wrap items-center gap-2">
              <input id={id} className={cx(monoInput, "flex-1 basis-48")} type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" placeholder="Paste it here" autoFocus={replacing} />
              <Button busy={busy} disabled={key.trim().length < 10}>
                Check and save
              </Button>
              {replacing && (
                <Button type="button" variant="ghost" onClick={close} disabled={busy}>
                  Cancel
                </Button>
              )}
            </div>
          </FieldRow>
        </form>
      )}
      <Problem text={error} />
    </>
  );
}

// -- AI model --------------------------------------------------------------------------

type ProviderChoice = "openai" | "anthropic" | "google" | "local";

const PROVIDERS: { id: ProviderChoice; label: string; sub: string }[] = [
  { id: "openai", label: "OpenAI", sub: "or compatible" },
  { id: "anthropic", label: "Anthropic", sub: "API key" },
  { id: "google", label: "Google", sub: "API key" },
  { id: "local", label: "Local", sub: "Ollama · LM Studio" },
];

function apiProvider(p: ProviderChoice): AIModel["provider"] {
  return p === "anthropic" ? "anthropic" : p === "google" ? "google" : "openai_compatible";
}

/** Same model? Allows an alias answered by its dated version (claude-x → claude-x-20260101) or a
 * name with a provider prefix (models/gemini-x). */
export function sameModel(asked: string, answered: string): boolean {
  const a = asked.toLowerCase().replace(/^models\//, "");
  const b = answered.toLowerCase().replace(/^models\//, "");
  return a === b || b.startsWith(`${a}-`) || a.startsWith(`${b}-`) || b.endsWith(`/${a}`);
}

export function TestResult({ test }: { test: ModelTest }) {
  const good = "text-approved";
  const bad = "text-failed";
  const differs = !!test.asked && !!test.model && !sameModel(test.asked, test.model);
  return (
    <div
      className={cx(
        "flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg border px-3.5 py-3 text-sm",
        test.ok ? "border-approved/40" : "border-failed/40",
      )}
    >
      <span className={test.reads_images ? good : bad}>{test.reads_images ? "✓" : "✕"} Reads images</span>
      <span className={test.valid_json ? good : bad}>{test.valid_json ? "✓" : "✕"} Answers in the right format</span>
      {test.seconds != null && <span className="font-mono text-muted">{test.seconds} s</span>}
      {test.model && (
        <span className={cx("w-full text-xs", differs ? "text-stale" : "text-muted")}>
          {differs
            ? `You picked ${test.asked}, but the server says ${test.model} answered. Check the model name or the server.`
            : `Answered by ${test.model}`}
        </span>
      )}
      {!test.model && test.asked && test.reply != null && (
        <span className="w-full text-xs text-muted">Asked {test.asked} (the server didn't say which model answered)</span>
      )}
      {test.error && <span className="w-full text-xs text-muted">{test.error}</span>}
      {test.reply && !test.ok && (
        <span className="w-full truncate font-mono text-[11px] text-muted" title={test.reply}>
          Reply: {test.reply}
        </span>
      )}
    </div>
  );
}

function providerChoice(m: AIModel): ProviderChoice {
  if (m.provider !== "openai_compatible") return m.provider;
  return m.base_url && !/^https:\/\/api\.openai\.com(\/|$)/.test(m.base_url) ? "local" : "openai";
}

/** The choice in the list of models that lets you type one. */
const TYPE_IT = "__type__";

/** Add a model, or change a saved one (`editing`): a blank API key keeps the saved key, at the same address. */
export function AiModelForm({
  onSaved,
  onCancel,
  editing,
  primary = true,
}: {
  onSaved?: (m: AIModel, test: ModelTest) => void;
  onCancel?: () => void;
  editing?: AIModel;
  primary?: boolean;
}) {
  const id = useId();
  const [provider, setProvider] = useState<ProviderChoice>(editing ? providerChoice(editing) : "local");
  const [baseUrl, setBaseUrl] = useState(editing?.base_url && providerChoice(editing) === "local" ? editing.base_url : "http://");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState(editing?.model ?? "");
  const [available, setAvailable] = useState<string[]>([]);
  const [typing, setTyping] = useState(false); // typing a model name instead of picking from the list
  const [loadingModels, setLoadingModels] = useState(false);
  const [test, setTest] = useState<ModelTest | null>(null);
  const [busy, setBusy] = useState<"test" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const sameProvider = !!editing && provider === providerChoice(editing);
  const body = () => ({
    provider: apiProvider(provider),
    base_url: provider === "local" ? baseUrl : sameProvider ? editing.base_url : null,
    api_key: apiKey || null,
    model,
    model_id: editing?.id ?? null,
  });

  // When changing a saved model, its key is reused if the field is left blank (only at the same address).
  const tidy = (url: string | null) => (url ?? "").trim().replace(/\/+$/, "");
  const keepsKey = !!editing?.api_key && sameProvider && (provider !== "local" || tidy(baseUrl) === tidy(editing.base_url));
  const keepsHint = keepsKey ? `Saved key ${editing?.api_key ?? ""} (leave blank to keep it)` : undefined;
  const ready = provider === "local" ? baseUrl.length > 8 : apiKey.length > 8 || keepsKey;

  const loadModels = async () => {
    if (!ready) return;
    setLoadingModels(true);
    const r = await api.post<{ models: string[]; error?: string }>("/api/ai-models/available", body()).catch(() => ({ models: [], error: "Couldn't list models" }));
    setAvailable(r.models);
    setTyping(false);
    if (r.error) setError(`Couldn't list models: ${r.error}`);
    else setError(null);
    setLoadingModels(false);
  };

  const runTest = async () => {
    setBusy("test");
    setError(null);
    try {
      setTest(await api.post<ModelTest>("/api/ai-models/test", body()));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Test failed.");
    }
    setBusy(null);
  };

  const save = async () => {
    setBusy("save");
    setError(null);
    try {
      const r = editing
        ? await api.put<{ model: AIModel; test: ModelTest }>(`/api/ai-models/${editing.id}`, { ...body(), name: "" })
        : await api.post<{ model: AIModel; test: ModelTest }>("/api/ai-models", { ...body(), name: "", make_default: true });
      setTest(r.test);
      if (r.test.reads_images) onSaved?.(r.model, r.test);
      else setError("Saved, but this model couldn't read the test image, so FrameTxt won't use it.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
    setBusy(null);
  };

  const names = available.map((m) => ({ value: m, label: m }));
  if (!available.includes(model)) names.unshift({ value: model, label: model || "Pick a model" });

  return (
    <div className="flex flex-col gap-4">
      <FieldRow bare label="Provider">
        <Choices label="Provider" className="grid grid-cols-2 gap-2 @lg:grid-cols-4">
          {PROVIDERS.map((p) => (
            <ChoiceBox
              key={p.id}
              title={p.label}
              picked={provider === p.id}
              onPick={() => {
                setProvider(p.id);
                setApiKey(""); // it's for the other one
                setAvailable([]);
                setTest(null);
              }}
            >
              {p.sub}
            </ChoiceBox>
          ))}
        </Choices>
      </FieldRow>

      {provider === "local" && (
        <FieldRow bare label="Server address" htmlFor={`${id}-url`} hint="Ollama is usually :11434, LM Studio :1234. Use an address the container can reach.">
          <input id={`${id}-url`} className={monoInput} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} onBlur={loadModels} placeholder="http://192.168.1.20:11434" spellCheck={false} />
        </FieldRow>
      )}
      <FieldRow bare label="API key" htmlFor={`${id}-key`} hint={provider === "local" ? "Only if your server needs one." : undefined}>
        <input
          id={`${id}-key`}
          className={monoInput}
          type="password"
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
          onBlur={loadModels}
          autoComplete="off"
          placeholder={keepsHint ?? (provider === "local" && editing?.api_key && sameProvider ? "Type the key again for this address" : undefined)}
        />
      </FieldRow>
      <FieldRow bare label="Model" htmlFor={available.length > 0 && !typing ? undefined : `${id}-model`} hint={available.length ? `${available.length} models on this server` : "Pick one that can read images"}>
        <div className="flex gap-2">
          {available.length > 0 && !typing ? (
            <Select label="Model" value={model} options={[...names, { value: TYPE_IT, label: "Type a name…" }]} onChange={(m) => (m === TYPE_IT ? setTyping(true) : setModel(m))} className="min-w-0 flex-1" />
          ) : (
            <input id={`${id}-model`} className={cx(monoInput, "flex-1")} value={model} onChange={(e) => setModel(e.target.value)} placeholder="model name" spellCheck={false} />
          )}
          <Button type="button" onClick={loadModels} disabled={!ready} busy={loadingModels}>
            List
          </Button>
        </div>
      </FieldRow>

      {test && <TestResult test={test} />}
      {error && (
        <p role="alert" className="text-sm text-failed">
          {error}
        </p>
      )}

      <div className="flex flex-wrap justify-end gap-2">
        {onCancel && (
          <Button type="button" variant="ghost" onClick={onCancel} disabled={!!busy}>
            Cancel
          </Button>
        )}
        <Button type="button" onClick={runTest} busy={busy === "test"} disabled={!ready || !model || !!busy}>
          Test
        </Button>
        <Button type="button" variant={primary ? "primary" : "secondary"} onClick={save} busy={busy === "save"} disabled={!ready || !model || !!busy}>
          {editing ? "Save changes" : "Save as default"}
        </Button>
      </div>
    </div>
  );
}

// -- media folder ----------------------------------------------------------------------

export function MediaForm({ onSaved, rev = 0 }: { onSaved?: () => void; rev?: number }) {
  const id = useId();
  const [m, setM] = useState<MediaSettings | null>(null);
  const [prefix, setPrefix] = useState("");
  const [busy, setBusy] = useState<"detect" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const apply = (r: MediaSettings) => {
    setM(r);
    setPrefix(r.plex_prefix ?? "");
  };
  useEffect(() => {
    // Once it's here, a change under Which stills to use only refreshes the toggle: keep a folder being typed.
    api.get<MediaSettings>("/api/settings/media").then(
      (r) => {
        if (m) setM(r);
        else apply(r);
        setError(null);
      },
      () => setError("Couldn't load this setting."),
    );
  }, [rev]);

  const detect = async () => {
    setBusy("detect");
    setError(null);
    try {
      apply(await api.post<MediaSettings>("/api/settings/media/detect"));
      onSaved?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't detect it.");
    }
    setBusy(null);
  };

  const save = async (frames?: boolean) => {
    setBusy("save");
    setError(null);
    try {
      apply(await api.put<MediaSettings>("/api/settings/media", { plex_prefix: prefix || null, frames: frames ?? m?.frames ?? true }));
      onSaved?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
    setBusy(null);
  };

  if (!m)
    return error ? (
      <Problem text={error} />
    ) : (
      <Block>
        <Spinner className="text-muted" />
      </Block>
    );
  const them = server().label;
  return (
    <>
      <State tone={m.mounted ? "bg-approved" : "bg-stale"}>
        {m.mounted ? (
          `FrameTxt can read your TV folders at ${m.media_root}`
        ) : (
          <>
            Nothing is mounted at {m.media_root}. Add your TV folders read-only in docker-compose.yml (e.g.{" "}
            <span className="font-mono text-[13px]">D:/Media/TV:/media:ro</span>) and restart. Until then FrameTxt uses {them} and TMDB stills only.
          </>
        )}
      </State>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <FieldRow label={`Folder in ${them}`} htmlFor={id} hint={`This part of each ${them} file path is swapped for ${m.media_root}.`}>
          <div className="flex flex-wrap items-center gap-2">
            <input id={id} className={cx(monoInput, "flex-1 basis-48")} value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="/data/tv  or  D:\Media\TV" spellCheck={false} />
            <Button type="button" onClick={detect} busy={busy === "detect"} disabled={!m.mounted || !!busy}>
              Detect
            </Button>
            <Button busy={busy === "save"} disabled={!!busy}>
              Save
            </Button>
          </div>
          {m.sample.plex_path && (
            <div className="flex flex-col gap-1 rounded-lg bg-ground/60 px-3 py-2.5 font-mono text-xs leading-[18px] break-all text-muted">
              <span>
                {them}: {m.sample.plex_path}
              </span>
              <span className={m.sample.found ? "text-approved" : "text-stale"}>
                {m.sample.found ? "✓ " : "✕ "}FrameTxt: {m.sample.container_path ?? "not under that folder"}
              </span>
            </div>
          )}
        </FieldRow>
      </form>
      <Problem text={error} />
      {m.mounted && m.libraries.length > 0 && (
        <Block className="flex flex-col gap-3">
          <span className="text-[13px] text-muted">Video files FrameTxt can reach, from a few episodes of each library</span>
          {m.libraries.map((lib) => {
            const ok = lib.checked > 0 && lib.found === lib.checked;
            const none = lib.checked > 0 && lib.found === 0;
            return (
              <div key={lib.id} className="flex flex-col gap-0.5">
                <div className="flex items-center gap-4 text-sm">
                  <Dot tone={ok ? "bg-approved" : none ? "bg-failed" : "bg-stale"} />
                  <span className="min-w-0 flex-1">{lib.title}</span>
                  <span className={cx("text-[13px]", ok ? "text-muted" : none ? "text-failed" : "text-stale")}>
                    {lib.checked === 0 ? `No file paths from ${them} yet` : `${lib.found} of ${lib.checked} found`}
                  </span>
                </div>
                {lib.missing_example && <span className="pl-6 font-mono text-xs leading-[18px] break-all text-muted">Not found: {lib.missing_example}</span>}
              </div>
            );
          })}
          {m.libraries.some((l) => l.found < l.checked) && (
            <span className="text-xs leading-5 [overflow-wrap:anywhere] text-muted">
              A library whose files aren't found is probably in a folder that isn't mounted. Mount that folder under {m.media_root} too, keeping the folder
              name {them} uses (if {them} has it at <span className="font-mono">/mnt/disk2/anime</span>, mount it as{" "}
              <span className="font-mono">{m.media_root}/anime</span>). FrameTxt finds each file by the end of its {them} path.
            </span>
          )}
        </Block>
      )}
      <Row
        title="Grab frames from video files"
        note={
          <>
            {m.frames_first
              ? 'Tried first, because "Video frames" is picked under Which stills to use. Turning this off goes back to TMDB stills first.'
              : `Used when ${them} and TMDB have no good still.`}{" "}
            You can always grab frames for one episode with "Video frames" in the editor.{m.ffmpeg ? "" : " ffmpeg isn't available."}
          </>
        }
      >
        <Toggle label="Grab frames" checked={m.frames} onChange={(on) => save(on)} />
      </Row>
    </>
  );
}
