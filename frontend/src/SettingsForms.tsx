// Forms shared by the setup wizard and the Settings page: TMDB key, AI model, media folder.
import { useEffect, useState, type ReactNode } from "react";
import {
  api,
  ApiError,
  FRAMETXT_HEADER,
  placementWhyNot,
  timeAgo,
  type AIModel,
  type ImageModelSettings,
  type ImageProvider,
  type MediaSettings,
  type ModelTest,
  type PlacementSettings,
  type StillSettings,
} from "./api";
import { Button, cx, Spinner, Toggle } from "./ui";

const field =
  "w-full rounded-lg border border-line bg-raised px-3 py-2.5 font-mono text-sm text-text outline-none placeholder:text-muted/60 focus:border-accent";

function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="flex min-w-0 flex-1 flex-col gap-2">
      <span className="text-xs text-muted">{label}</span>
      {children}
      {hint && <span className="text-[11px] leading-4 text-muted">{hint}</span>}
    </label>
  );
}

function ErrorLine({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <p role="alert" className="rounded-lg border border-failed/40 bg-failed/10 px-3.5 py-2.5 text-sm text-text">
      {text}
    </p>
  );
}

// -- Image model (title art) -------------------------------------------------------------

/** The model that draws title art in the style of each show's logo. Optional: without it,
 * titles are typed in a font. Only used from a show's Title style window. */
export function ImageModelForm({ onSaved }: { onSaved?: () => void }) {
  const [state, setState] = useState<ImageModelSettings | null>(null);
  const [provider, setProvider] = useState<ImageProvider>("openai");
  const [model, setModel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [quality, setQuality] = useState<"low" | "medium" | "high">("medium");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  const load = (s: ImageModelSettings) => {
    setState(s);
    if (s.configured && s.provider) {
      setProvider(s.provider);
      setModel(s.model ?? "");
      setBaseUrl(s.base_url ?? "");
      setQuality(s.quality ?? "medium");
    }
  };

  useEffect(() => {
    api.get<ImageModelSettings>("/api/settings/image-model").then(load).catch(() => setState({ configured: false, defaults: {} }));
  }, []);

  const save = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const r = await api.put<ImageModelSettings>("/api/settings/image-model", { provider, model, quality, api_key: key || null, base_url: local ? baseUrl || null : null });
      load(r);
      setResult(r.test ?? null);
      setKey("");
      onSaved?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save the image model.");
    }
    setBusy(false);
  };

  const remove = async () => {
    const r = await fetch("/api/settings/image-model", { method: "DELETE", headers: FRAMETXT_HEADER });
    if (r.ok) {
      load(await r.json());
      setResult(null);
      onSaved?.();
    }
  };

  const fallback = state?.defaults?.[provider] ?? "";
  const local = provider === "ollama" || provider === "openai_local";
  return (
    <div className="flex flex-col gap-4">
      <p className="text-xs text-muted">
        This is the only model that <span className="text-text">draws</span> anything: it draws each episode title in the
        style of the show's logo, like a designer would in Photoshop. Optional: without it, titles are typed in a font. It's
        only used when you ask for it in a show's Title style, and each episode is one image request.
      </p>
      {state?.configured && (
        <div className="flex items-center gap-3 rounded-lg border border-approved/30 bg-approved/5 px-3.5 py-2.5 text-sm">
          <span className="text-approved">✓ {state.name}</span>
          <span className="font-mono text-xs text-muted">
            {state.api_key ?? (state.key_from_ai_model ? "using your AI model's key" : state.local ? state.base_url ?? "localhost" : "no key")}
          </span>
          <button className="ml-auto text-xs text-muted hover:text-text" onClick={remove}>
            Remove
          </button>
        </div>
      )}
      <div className="flex flex-wrap items-start gap-3">
        <Field label="Company">
          <select className={field} value={provider} onChange={(e) => setProvider(e.target.value as ImageProvider)}>
            <option value="openai">OpenAI</option>
            <option value="google">Google (Gemini)</option>
            <option value="ollama">Ollama (local)</option>
            <option value="openai_local">Other local server (OpenAI-style)</option>
          </select>
        </Field>
        <Field label="Model" hint={fallback ? `Blank uses ${fallback}` : "As named on your server"}>
          <input className={field} value={model} onChange={(e) => setModel(e.target.value)} placeholder={fallback} spellCheck={false} />
        </Field>
        {provider === "openai" && (
          <Field label="Quality" hint="Higher costs more">
            <select className={field} value={quality} onChange={(e) => setQuality(e.target.value as "low" | "medium" | "high")}>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
            </select>
          </Field>
        )}
      </div>
      {local && (
        <>
          <p className="rounded-lg border border-line bg-raised/50 px-3.5 py-2.5 text-xs text-muted">
            Local models can't look at the poster, so your AI model first describes the logo's lettering in words (once per
            show) and the local model draws from that description. The match is usually looser than with OpenAI or Google.
            {provider === "ollama" && (
              <>
                {" "}
                Ollama's image generation is experimental: pull an image model first, e.g.{" "}
                <span className="font-mono text-text">ollama pull x/z-image-turbo</span>.
              </>
            )}
          </p>
          <Field
            label="Server address"
            hint={
              provider === "ollama"
                ? "Where Ollama runs, as seen from the FrameTxt container, e.g. http://192.168.1.20:11434. Blank uses http://localhost:11434."
                : "Base address of a server with /v1/images/generations (LocalAI, ComfyUI or Stable Diffusion wrappers), e.g. http://192.168.1.20:8080/v1"
            }
          >
            <input className={field} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="http://192.168.1.20:11434" spellCheck={false} />
          </Field>
        </>
      )}
      <div className="flex items-end gap-3">
        {provider !== "ollama" && (
          <Field
            label={state?.configured && state.api_key ? "Replace API key" : local ? "API key (if your server needs one)" : "API key"}
            hint={local ? undefined : "Leave blank to use the key of an AI model you saved from the same company."}
          >
            <input className={field} type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" placeholder="paste it here" />
          </Field>
        )}
        <Button onClick={save} busy={busy} className="mb-[22px]">
          Check and save
        </Button>
      </div>
      {result && (
        <p className={cx("text-sm", result.ok ? "text-approved" : "text-stale")}>
          {result.ok ? "✓ " : ""}
          {result.message}
        </p>
      )}
      <ErrorLine text={error} />
    </div>
  );
}

// -- TMDB ------------------------------------------------------------------------------

export function TmdbForm({ onSaved }: { onSaved?: () => void }) {
  const [state, setState] = useState<{ configured: boolean; key: string | null } | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<{ configured: boolean; key: string | null }>("/api/settings/tmdb").then(setState).catch(() => setState({ configured: false, key: null }));
  }, []);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      setState(await api.put("/api/settings/tmdb", { key }));
      setKey("");
      onSaved?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save the key.");
    }
    setBusy(false);
  };

  const remove = async () => {
    const r = await fetch("/api/settings/tmdb", { method: "DELETE", headers: FRAMETXT_HEADER });
    if (r.ok) setState(await r.json());
  };

  return (
    <div className="flex flex-col gap-4">
      {state?.configured && (
        <div className="flex items-center gap-3 rounded-lg border border-approved/30 bg-approved/5 px-3.5 py-2.5 text-sm">
          <span className="text-approved">✓ Key saved</span>
          <span className="font-mono text-xs text-muted">{state.key}</span>
          <button className="ml-auto text-xs text-muted hover:text-text" onClick={remove}>
            Remove
          </button>
        </div>
      )}
      <div className="flex items-end gap-3">
        <Field
          label={state?.configured ? "Replace key" : "TMDB API key or read access token"}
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
          <input className={field} type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" placeholder="paste it here" />
        </Field>
        <Button onClick={save} busy={busy} disabled={key.trim().length < 10} className="mb-[22px]">
          Check and save
        </Button>
      </div>
      <ErrorLine text={error} />
    </div>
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
        "flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg border px-4 py-3 text-sm",
        test.ok ? "border-approved/30 bg-approved/5" : "border-failed/40 bg-failed/5",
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
  return m.base_url && !m.base_url.includes("api.openai.com") ? "local" : "openai";
}

/** Add a model, or change a saved one (`editing`): a blank API key keeps the saved key. */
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

  const body = () => ({
    provider: apiProvider(provider),
    base_url: provider === "local" ? baseUrl : null,
    api_key: apiKey || null,
    model,
    model_id: editing?.id ?? null,
  });

  // When changing a saved model, its key is reused if the field is left blank (same provider).
  const keepsKey = !!editing?.api_key && apiProvider(provider) === editing.provider;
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

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <span className="text-xs text-muted">Provider</span>
        <div className="grid grid-cols-4 gap-2">
          {PROVIDERS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => {
                setProvider(p.id);
                setAvailable([]);
                setTest(null);
              }}
              className={cx(
                "flex flex-col items-start gap-1 rounded-lg px-3 py-3 text-left",
                provider === p.id ? "border-[1.5px] border-accent bg-accent/10" : "border border-line hover:bg-raised",
              )}
            >
              <span className={cx("text-sm", provider === p.id ? "font-semibold" : "font-medium")}>{p.label}</span>
              <span className={cx("text-[11px]", provider === p.id ? "text-accent" : "text-muted")}>{p.sub}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="flex gap-3">
        {provider === "local" ? (
          <Field label="Server URL" hint="Ollama is usually :11434, LM Studio :1234. Use an address the container can reach.">
            <input className={field} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} onBlur={loadModels} placeholder="http://192.168.1.20:11434" />
          </Field>
        ) : (
          <Field label="API key">
            <input
              className={field}
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              onBlur={loadModels}
              autoComplete="off"
              placeholder={keepsKey ? `Saved key ${editing?.api_key ?? ""} (leave blank to keep it)` : undefined}
            />
          </Field>
        )}
        <Field label="Model" hint={available.length ? `${available.length} models on this server` : "Pick one that can read images"}>
          <div className="flex gap-2">
            {available.length > 0 && !typing ? (
              // A real list: every model on the server, whatever is picked now (a datalist hides
              // the names that don't match what's already in the box).
              <select
                className={field}
                value={model}
                onChange={(e) => (e.target.value === "__type__" ? setTyping(true) : setModel(e.target.value))}
              >
                {!model && <option value="">Pick a model</option>}
                {model && !available.includes(model) && <option value={model}>{model}</option>}
                {available.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
                <option value="__type__">Type a name…</option>
              </select>
            ) : (
              <input className={field} value={model} onChange={(e) => setModel(e.target.value)} placeholder="model name" />
            )}
            <Button type="button" variant="ghost" onClick={loadModels} disabled={!ready} busy={loadingModels} className="px-2">
              List
            </Button>
          </div>
        </Field>
      </div>

      {test && <TestResult test={test} />}
      <ErrorLine text={error} />

      <div className="flex gap-2.5">
        <Button onClick={runTest} busy={busy === "test"} disabled={!ready || !model || !!busy}>
          Test
        </Button>
        <Button variant={primary ? "primary" : "secondary"} onClick={save} busy={busy === "save"} disabled={!ready || !model || !!busy}>
          {editing ? "Save changes" : "Save as default"}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel} disabled={!!busy}>
            Cancel
          </Button>
        )}
      </div>
    </div>
  );
}

export function AiModelList() {
  const [models, setModels] = useState<AIModel[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [saved, setSaved] = useState<{ id: number; text: string } | null>(null);
  const [tests, setTests] = useState<Record<number, ModelTest>>({});
  const [busy, setBusy] = useState<number | null>(null);

  const load = () => api.get<{ models: AIModel[] }>("/api/ai-models").then((r) => setModels(r.models));
  useEffect(() => {
    load();
  }, []);

  const retest = async (m: AIModel) => {
    setBusy(m.id);
    const r = await api.post<{ model: AIModel; test: ModelTest }>(`/api/ai-models/${m.id}/test`);
    setTests({ ...tests, [m.id]: r.test });
    await load();
    setBusy(null);
  };

  if (!models) return <Spinner className="text-muted" />;
  return (
    <div className="flex flex-col gap-3">
      {models.map((m) => (
        <div key={m.id} className="flex flex-col gap-2 border-t border-line pt-3">
          <div className="flex items-center gap-3">
            <div className="flex flex-1 flex-col gap-0.5">
              <span className="text-sm font-medium">
                {m.name} {m.is_default && <span className="ml-1.5 rounded-full border border-accent/50 px-2 py-0.5 text-[10px] text-accent">default</span>}
              </span>
              <span className="font-mono text-[11px] text-muted">
                {m.provider === "openai_compatible" ? m.base_url : m.provider} · {m.model}
              </span>
              <span className={cx("text-xs", m.used_for_layout ? "text-approved" : "text-stale")}>
                {m.used_for_layout
                  ? "✓ Used to read the poster for Title style, to check title art and, if it's on, for AI placement"
                  : !m.supports_vision
                    ? "Not used: it couldn't read the test image. Test again, or pick a model that supports images."
                    : "Not used: only the default model is used"}
              </span>
            </div>
            <Button variant="ghost" onClick={() => setEditing(editing === m.id ? null : m.id)}>
              Edit
            </Button>
            <Button variant="ghost" onClick={() => retest(m)} busy={busy === m.id}>
              Test
            </Button>
            {!m.is_default && (
              <Button variant="ghost" onClick={async () => setModels((await api.post<{ models: AIModel[] }>(`/api/ai-models/${m.id}/default`)).models)}>
                Make default
              </Button>
            )}
            <Button
              variant="ghost"
              onClick={async () => {
                const r = await fetch(`/api/ai-models/${m.id}`, { method: "DELETE", headers: FRAMETXT_HEADER });
                if (r.ok) setModels((await r.json()).models);
              }}
            >
              Remove
            </Button>
          </div>
          {saved?.id === m.id && editing !== m.id && <p className="text-xs text-approved">✓ {saved.text}</p>}
          {tests[m.id] && editing !== m.id && <TestResult test={tests[m.id]} />}
          {editing === m.id && (
            <div className="pt-2">
              <AiModelForm
                key={m.id}
                editing={m}
                onCancel={() => setEditing(null)}
                onSaved={(nm, test) => {
                  setEditing(null);
                  setTests({ ...tests, [nm.id]: test });
                  setSaved({
                    id: nm.id,
                    text: `Saved. FrameTxt now uses ${nm.model}${nm.is_default ? " for every AI request" : ""}.`,
                  });
                  load();
                }}
              />
            </div>
          )}
        </div>
      ))}
      {models.length === 0 && !adding && (
        <p className="text-sm text-muted">No model yet. Without one, the built-in rules decide where the text goes.</p>
      )}
      {adding ? (
        <div className="border-t border-line pt-4">
          <AiModelForm
            onSaved={() => {
              setAdding(false);
              load();
            }}
          />
        </div>
      ) : (
        <Button className="self-start" onClick={() => setAdding(true)}>
          Add a model
        </Button>
      )}
    </div>
  );
}

// -- media folder ----------------------------------------------------------------------

export function MediaForm({ onSaved, rev = 0 }: { onSaved?: () => void; rev?: number }) {
  const [m, setM] = useState<MediaSettings | null>(null);
  const [prefix, setPrefix] = useState("");
  const [busy, setBusy] = useState<"detect" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const apply = (r: MediaSettings) => {
    setM(r);
    setPrefix(r.plex_prefix ?? "");
  };
  useEffect(() => {
    // A change under Still sources (rev > 0) only refreshes the toggle: keep a folder being typed.
    api.get<MediaSettings>("/api/settings/media").then(rev ? setM : apply);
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

  if (!m) return <Spinner className="text-muted" />;
  return (
    <div className="flex flex-col gap-4">
      <div className={cx("rounded-lg border px-3.5 py-2.5 text-sm", m.mounted ? "border-approved/30 bg-approved/5" : "border-stale/40 bg-stale/5")}>
        {m.mounted ? (
          <span className="text-approved">✓ Your TV folders are mounted at {m.media_root}</span>
        ) : (
          <span className="text-stale">
            Nothing is mounted at {m.media_root}. Add your TV folders read-only in docker-compose.yml (e.g.
            <span className="font-mono"> D:/Media/TV:/media:ro</span>) and restart. Until then FrameTxt uses Plex and TMDB stills only.
          </span>
        )}
      </div>
      <div className="flex items-end gap-3">
        <Field label="Folder as Plex sees it" hint="This part of each Plex file path is swapped for /media.">
          <input className={field} value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="/data/tv  or  D:\Media\TV" />
        </Field>
        <Button onClick={detect} busy={busy === "detect"} disabled={!m.mounted || !!busy} className="mb-[22px]">
          Detect
        </Button>
        <Button onClick={() => save()} busy={busy === "save"} disabled={!!busy} className="mb-[22px]">
          Save
        </Button>
      </div>
      {m.sample.plex_path && (
        <div className="flex flex-col gap-1 rounded-lg bg-raised px-3.5 py-2.5 font-mono text-[11px] break-all text-muted">
          <span>Plex: {m.sample.plex_path}</span>
          <span className={m.sample.found ? "text-approved" : "text-stale"}>
            {m.sample.found ? "✓ " : "✕ "}FrameTxt: {m.sample.container_path ?? "not under that folder"}
          </span>
        </div>
      )}
      {m.mounted && m.libraries.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span className="text-xs text-muted">Video files FrameTxt can reach, from a few episodes of each library</span>
          <div className="flex flex-col rounded-lg border border-line">
            {m.libraries.map((lib) => {
              const ok = lib.checked > 0 && lib.found === lib.checked;
              const none = lib.checked > 0 && lib.found === 0;
              return (
                <div key={lib.id} className="flex flex-col gap-0.5 border-t border-line px-3.5 py-2.5 first:border-t-0">
                  <div className="flex items-center justify-between gap-3 text-sm">
                    <span>{lib.title}</span>
                    <span className={cx("text-xs", ok ? "text-approved" : none ? "text-failed" : "text-stale")}>
                      {lib.checked === 0 ? "No file paths from Plex yet" : `${ok ? "✓ " : ""}${lib.found} of ${lib.checked} found`}
                    </span>
                  </div>
                  {lib.missing_example && (
                    <span className="truncate font-mono text-[11px] text-muted" title={lib.missing_example}>
                      Not found: {lib.missing_example}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
          {m.libraries.some((l) => l.found < l.checked) && (
            <span className="text-xs leading-5 break-words text-muted">
              A library whose files aren't found is probably in a folder that isn't mounted. Mount that folder under {m.media_root} too,
              keeping the folder name Plex uses (if Plex has it at <span className="font-mono">/mnt/disk2/anime</span>, mount it as{" "}
              <span className="font-mono">{m.media_root}/anime</span>). FrameTxt finds each file by the end of its Plex path.
            </span>
          )}
        </div>
      )}
      <div className="flex items-center justify-between">
        <div className="flex flex-col gap-0.5">
          <span className="text-sm">Grab frames from video files</span>
          <span className="text-xs text-muted">
            {m.frames_first
              ? 'Tried first, because "Video frames" is picked under Still sources. Turning this off goes back to TMDB stills first.'
              : "Used automatically when Plex and TMDB have no good still."}{" "}
            You can always grab frames for one episode with "Video frames" in the editor. {m.ffmpeg ? "" : "ffmpeg isn't available."}
          </span>
        </div>
        <Toggle label="Grab frames" checked={m.frames} onChange={(on) => save(on)} />
      </div>
      <ErrorLine text={error} />
    </div>
  );
}


// -- still sources -----------------------------------------------------------------------

export function StillsForm({ onSaved, rev = 0 }: { onSaved?: () => void; rev?: number }) {
  const [st, setSt] = useState<StillSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<StillSettings>("/api/settings/stills").then(setSt);
  }, [rev]);
  const save = async (next: Partial<StillSettings>) => {
    if (!st) return;
    setError(null);
    try {
      setSt(await api.put<StillSettings>("/api/settings/stills", { prefer: next.prefer ?? st.prefer, use_plex: next.use_plex ?? st.use_plex }));
      onSaved?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
  };
  if (!st) return <Spinner className="text-muted" />;
  const choices = [
    ["tmdb", "TMDB stills", "Official episode stills. Recommended: other apps can't change them.", null],
    ["plex", "Plex's thumbnails", "Whatever Plex shows today, which other apps may have changed.", null],
    [
      "frame",
      "Video frames",
      "Moments picked from the episode's own video file. TMDB and Plex only when no file or no good frame.",
      st.media_mounted ? null : `Mount your TV folders at ${st.media_root} first (see Media folder below)`,
    ],
  ] as const;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <span className="text-xs text-muted">Try first</span>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {choices.map(([id, label, sub, whyNot]) => (
            <button
              key={id}
              onClick={() => save({ prefer: id })}
              disabled={!!whyNot && st.prefer !== id}
              title={whyNot ?? undefined}
              className={cx(
                "flex flex-col items-start gap-1 rounded-lg px-3.5 py-3 text-left disabled:cursor-not-allowed disabled:opacity-50",
                st.prefer === id ? "border-[1.5px] border-accent bg-accent/10" : "border border-line enabled:hover:bg-raised",
              )}
            >
              <span className="text-sm font-medium">{label}</span>
              <span className="text-[11px] leading-4 text-muted [overflow-wrap:anywhere]">{whyNot ?? sub}</span>
            </button>
          ))}
        </div>
        {!st.tmdb_configured && <span className="text-xs text-stale">Add a TMDB key above to use TMDB stills.</span>}
        {st.prefer === "frame" && (
          <span className="text-xs text-muted">Frame grabs (Media folder below) stay on while video frames come first.</span>
        )}
        <ErrorLine text={error} />
      </div>
      <div className="flex items-center justify-between">
        <div className="flex flex-col gap-0.5">
          <span className="text-sm">Use Plex's current thumbnails</span>
          <span className="text-xs text-muted">Turn off if other apps have put overlays or their own cards on them.</span>
        </div>
        <Toggle label="Use Plex thumbnails" checked={st.use_plex} onChange={(on) => save({ use_plex: on })} />
      </div>
      <p className="text-xs text-muted">
        Changes apply to new layouts. To fetch new stills for cards you already have, use "Redo with fresh TMDB stills" on a show,
        or "Fresh TMDB still" on a card.
      </p>
    </div>
  );
}

// -- where the text goes: built-in rules or the AI model ------------------------------

/** The default for every show (each show can change it in Title style). */
export function PlacementForm() {
  const [st, setSt] = useState<PlacementSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<PlacementSettings>("/api/settings/placement").then(setSt, () => setError("Couldn't load this setting."));
  }, []);
  const save = async (mode: "rules" | "ai") => {
    setError(null);
    try {
      setSt(await api.put<PlacementSettings>("/api/settings/placement", { mode }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save.");
    }
  };
  if (!st) return error ? <ErrorLine text={error} /> : <Spinner className="text-muted" />;
  const whyNot = placementWhyNot(st);
  const options = [
    ["rules", "Built-in rules", "Free. Picks the clearest, most readable spot on the best still. Recommended."],
    ["ai", st.model ? `AI model (${st.model})` : "AI model", "For each episode, your AI model picks the best still and spot among the ones the rules allow. One request per card, each time a card is laid out."],
  ] as const;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-2">
        {options.map(([id, label, sub]) => (
          <button
            key={id}
            onClick={() => save(id)}
            disabled={id === "ai" && !!whyNot && st.mode !== "ai"}
            title={id === "ai" && whyNot ? whyNot : undefined}
            className={cx(
              "flex flex-col items-start gap-1 rounded-lg px-3.5 py-3 text-left disabled:cursor-not-allowed disabled:opacity-40",
              st.mode === id ? "border-[1.5px] border-accent bg-accent/10" : "border border-line hover:bg-raised",
            )}
          >
            <span className="text-sm font-medium">{label}</span>
            <span className="text-[11px] leading-4 text-muted">{sub}</span>
          </button>
        ))}
      </div>
      {whyNot && <span className="text-xs text-stale">{whyNot}{st.mode === "ai" ? " Until then the rules pick, and each card says so." : ""}</span>}
      <p className="text-xs text-muted">
        Each show can change this in Title style. The rules always decide what's allowed: never the top, never over a face,
        always readable. Cards you already have don't change until they're laid out again, and every button that lays out
        cards says how many AI requests it will send first.
        {st.shows_using_ai > 0 && <> {st.shows_using_ai} {st.shows_using_ai === 1 ? "show uses" : "shows use"} the AI model now.</>}
      </p>
      <ErrorLine text={error} />
    </div>
  );
}

// -- new episodes: automatic layout and the Plex webhook ------------------------------

type WebhookSettings = {
  on: boolean;
  code: string;
  base_url: string | null;
  last: { at: string; event: string; about: string; action: "sync" | "ignored" | "off" } | null;
  auto_layout: boolean;
};

const LAST_ACTION: Record<string, string> = {
  sync: "sync started; new episodes of laid-out shows get cards",
  ignored: "not about something added, so nothing to do",
  off: "the webhook is off, so nothing happened",
};

function isLocal(url: string): boolean {
  return /^https?:\/\/(localhost|127\.|\[::1\]|0\.0\.0\.0)/i.test(url);
}

export function NewEpisodesForm() {
  const [st, setSt] = useState<WebhookSettings | null>(null);
  const [base, setBase] = useState("");
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [placement, setPlacement] = useState<PlacementSettings | null>(null);

  const load = () =>
    api.get<WebhookSettings>("/api/settings/plex-webhook").then((s) => {
      setSt(s);
      setBase(s.base_url ?? window.location.origin);
    });
  useEffect(() => {
    load();
    api.get<PlacementSettings>("/api/settings/placement").then(setPlacement, () => undefined);
  }, []);

  const save = async (body: Partial<{ on: boolean; base_url: string; auto_layout: boolean }>) => {
    const s = await api.put<WebhookSettings>("/api/settings/plex-webhook", body);
    setSt(s);
    if (body.base_url !== undefined) setBase(s.base_url ?? window.location.origin);
  };

  if (!st) return <Spinner className="text-muted" />;
  const address = `${(base || window.location.origin).replace(/\/+$/, "")}/api/plex/webhook?code=${st.code}`;
  const local = isLocal(base || window.location.origin);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(address);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex items-center justify-between gap-4">
        <div className="flex flex-col gap-0.5">
          <span className="text-sm">Lay out new episodes automatically</span>
          <span className="text-xs text-muted">
            When Plex has a new episode of a show you've already laid out, it gets a card in that show's style and goes to
            Review (or straight to Plex if the library has auto-apply on). Episodes without a real title yet wait for it.
          </span>
          {placement && placement.shows_using_ai > 0 && (
            <span className="text-xs text-stale">
              {placement.shows_using_ai} {placement.shows_using_ai === 1 ? "show uses" : "shows use"} AI placement: each new
              episode of {placement.shows_using_ai === 1 ? "it" : "them"} sends one request to your AI model
              {placement.model ? ` (${placement.model})` : ""}.
            </span>
          )}
        </div>
        <Toggle label="Lay out new episodes automatically" checked={st.auto_layout} onChange={(on) => save({ auto_layout: on })} />
      </div>

      <div className="flex flex-col gap-3 border-t border-line pt-4">
        <div className="flex items-center justify-between gap-4">
          <div className="flex flex-col gap-0.5">
            <span className="text-sm">Plex webhook (Plex Pass)</span>
            <span className="text-xs text-muted">
              Plex tells FrameTxt the moment something is added, so new episodes are picked up in about a minute instead of at
              the next sync (every 6 hours).
            </span>
          </div>
          <Toggle label="Plex webhook" checked={st.on} onChange={(on) => save({ on })} />
        </div>

        {st.on && (
          <>
            <Field
              label="FrameTxt address the Plex server can reach"
              hint={
                local ? (
                  <span className="text-stale">
                    This address only works on this computer. Use the address of the machine FrameTxt runs on, e.g.
                    http://192.168.1.20:8789.
                  </span>
                ) : (
                  "Usually the address you use to open FrameTxt."
                )
              }
            >
              <input
                className={field}
                value={base}
                onChange={(e) => setBase(e.target.value)}
                onBlur={() => base !== (st.base_url ?? window.location.origin) && save({ base_url: base })}
                placeholder="http://192.168.1.20:8789"
              />
            </Field>

            <div className="flex flex-col gap-2">
              <span className="text-xs text-muted">Paste this into Plex</span>
              <div className="flex gap-2">
                <input className={cx(field, "text-xs")} readOnly value={address} onFocus={(e) => e.target.select()} />
                <Button onClick={copy}>{copied ? "Copied" : "Copy"}</Button>
              </div>
            </div>

            <ol className="flex list-decimal flex-col gap-1 pl-5 text-xs text-muted">
              <li>
                Open Plex Web, then <span className="text-text">Settings → Webhooks</span> (under your account).
              </li>
              <li>
                Click <span className="text-text">Add Webhook</span>, paste the address above, and click{" "}
                <span className="text-text">Save Changes</span>.
              </li>
              <li>Add an episode to Plex (or wait for one): it shows up below.</li>
            </ol>

            <div className="flex items-center justify-between gap-4 rounded-lg border border-line px-4 py-3">
              <div className="flex flex-col gap-0.5 text-xs">
                <span className="text-muted">Last heard from Plex</span>
                {st.last ? (
                  <span className="text-text">
                    {timeAgo(st.last.at)}: {st.last.event} · {st.last.about || "—"} ({LAST_ACTION[st.last.action] ?? st.last.action})
                  </span>
                ) : (
                  <span className="text-text">Nothing received yet</span>
                )}
              </div>
              <Button variant="ghost" onClick={load}>
                Check again
              </Button>
            </div>

            <div className="flex items-center justify-between gap-4">
              <span className="text-xs text-muted">
                Make a new code if the address got out. The old address stops working; paste the new one into Plex.
              </span>
              <Button
                variant="ghost"
                busy={busy}
                onClick={async () => {
                  setBusy(true);
                  setSt(await api.post<WebhookSettings>("/api/settings/plex-webhook/new-code"));
                  setBusy(false);
                }}
              >
                Make a new code
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
