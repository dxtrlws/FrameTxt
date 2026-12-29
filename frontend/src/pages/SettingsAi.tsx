// Settings → AI models: the models that look at pictures, and whether one decides where the text goes.
import { Fragment, useEffect, useState } from "react";
import { api, FRAMETXT_HEADER, placementWhyNot, type AIModel, type ModelTest, type PlacementSettings } from "../api";
import { AiModelForm, TestResult } from "../SettingsForms";
import { Button, PageHeader, Spinner } from "../ui";
import { Block, ChoiceRow, Problem, Row, Section, Choices, message } from "./SettingsParts";

export function AiSettings() {
  const [rev, setRev] = useState(0); // a model was added, changed or removed
  return (
    <>
      <PageHeader title="AI models" subtitle="Optional. Used for title styles and, if you turn it on, where the text goes." />
      <ModelsSection onChanged={() => setRev((r) => r + 1)} />
      <PlacementSection rev={rev} />
    </>
  );
}

function ModelsSection({ onChanged }: { onChanged: () => void }) {
  const [models, setModels] = useState<AIModel[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [saved, setSaved] = useState<{ id: number; text: string } | null>(null);
  const [tests, setTests] = useState<Record<number, ModelTest>>({});
  const [busy, setBusy] = useState<number | null>(null);

  const [error, setError] = useState<string | null>(null);

  const show = (now: AIModel[]) => {
    setModels(now);
    onChanged();
  };
  const load = () =>
    api.get<{ models: AIModel[] }>("/api/ai-models").then(
      (r) => {
        show(r.models);
        setError(null);
      },
      (e) => setError(message(e, "Couldn't load your AI models.")),
    );
  useEffect(() => {
    load();
  }, []);

  const retest = async (m: AIModel) => {
    setBusy(m.id);
    setError(null);
    try {
      const r = await api.post<{ model: AIModel; test: ModelTest }>(`/api/ai-models/${m.id}/test`);
      setTests({ ...tests, [m.id]: r.test });
      await load();
    } catch (e) {
      setError(message(e, "Couldn't test that model."));
    }
    setBusy(null);
  };

  const remove = async (m: AIModel) => {
    const r = await fetch(`/api/ai-models/${m.id}`, { method: "DELETE", headers: FRAMETXT_HEADER });
    if (r.ok) show((await r.json()).models);
  };

  return (
    <Section
      title="AI model"
      note="It looks at pictures: it reads the title lettering off a show's poster and, if you turn it on below, picks where the text goes. A small, cheap vision model is enough. Claude, GPT, Gemini and Ollama vision models all work."
      action={
        models &&
        !adding && (
          <Button type="button" onClick={() => setAdding(true)}>
            Add a model
          </Button>
        )
      }
    >
      <Problem text={error} />
      {!models && !error && (
        <Block>
          <Spinner className="text-muted" />
        </Block>
      )}
      {models?.map((m) =>
        editing === m.id ? (
          <Block key={m.id} className="pb-4">
            <AiModelForm
              editing={m}
              onCancel={() => {
                setEditing(null);
                void load(); // it may have been saved, with a test that failed
              }}
              onSaved={(nm, test) => {
                setEditing(null);
                setTests({ ...tests, [nm.id]: test });
                setSaved({ id: nm.id, text: `Saved. FrameTxt now uses ${nm.model}${nm.is_default ? " for every AI request" : ""}.` });
                load();
              }}
            />
          </Block>
        ) : (
          <Fragment key={m.id}>
            <Row
              title={
                <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                  {m.name}
                  {m.is_default && <span className="rounded-full border border-edge px-2 py-px text-xs font-medium text-muted">Default</span>}
                </span>
              }
              note={
                <span className="flex flex-col gap-0.5">
                  <span className="font-mono text-xs leading-[18px]">
                    {m.provider === "openai_compatible" ? m.base_url : m.provider} · {m.model}
                  </span>
                  <span className={m.used_for_layout ? undefined : "text-stale"}>
                    {m.used_for_layout
                      ? "Reads posters for Title style and, if it's on, places the text."
                      : !m.supports_vision
                        ? "Not used: it couldn't read the test image. Test again, or pick a model that supports images."
                        : "Not used: only the default model is used."}
                  </span>
                </span>
              }
            >
              {!m.is_default && (
                <Button type="button" variant="ghost" onClick={async () => show((await api.post<{ models: AIModel[] }>(`/api/ai-models/${m.id}/default`)).models)}>
                  Make default
                </Button>
              )}
              <Button type="button" variant="ghost" onClick={() => remove(m)}>
                Remove
              </Button>
              <Button type="button" onClick={() => retest(m)} busy={busy === m.id}>
                Test
              </Button>
              <Button type="button" onClick={() => setEditing(m.id)}>
                Edit
              </Button>
            </Row>
            {(saved?.id === m.id || tests[m.id]) && (
              <div className="flex flex-col gap-2.5 px-4 pb-4 @lg:px-5">
                {saved?.id === m.id && <p className="text-[13px] text-approved">✓ {saved.text}</p>}
                {tests[m.id] && <TestResult test={tests[m.id]} />}
              </div>
            )}
          </Fragment>
        ),
      )}
      {models?.length === 0 && !adding && <Block className="text-sm text-muted">No model yet. Without one, the built-in rules decide where the text goes.</Block>}
      {adding && (
        <Block className="pb-4">
          <AiModelForm
            onCancel={() => {
              setAdding(false);
              void load(); // it may have been saved, with a test that failed
            }}
            onSaved={() => {
              setAdding(false);
              load();
            }}
          />
        </Block>
      )}
    </Section>
  );
}

/** The default for every show (each show can change it in Title style). */
function PlacementSection({ rev }: { rev: number }) {
  const [st, setSt] = useState<PlacementSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<PlacementSettings>("/api/settings/placement").then(
      (r) => {
        setSt(r);
        setError(null);
      },
      () => setError("Couldn't load this setting."),
    );
  }, [rev]);
  const save = async (mode: "rules" | "ai") => {
    setError(null);
    const before = st;
    setSt((s) => s && { ...s, mode }); // shown at once, so a quick change of mind counts
    try {
      setSt(await api.put<PlacementSettings>("/api/settings/placement", { mode }));
    } catch (e) {
      setSt(before);
      setError(message(e, "Couldn't save."));
    }
  };
  const whyNot = st && placementWhyNot(st);
  return (
    <Section id="placement" title="What decides where the text goes" note="For every show, unless its Title style says otherwise.">
      {!st ? (
        !error && (
          <Block>
            <Spinner className="text-muted" />
          </Block>
        )
      ) : (
        <Choices label="What decides where the text goes">
          <ChoiceRow picked={st.mode === "rules"} onPick={() => save("rules")} title="Built-in rules" tag="Recommended">
            Free. Picks the clearest, most readable spot on the best still.
          </ChoiceRow>
          <ChoiceRow picked={st.mode === "ai"} onPick={() => save("ai")} title={st.model ? `AI model (${st.model})` : "AI model"} disabled={!!whyNot && st.mode !== "ai"}>
            For each episode, your AI model picks the best still and spot among the ones the rules allow. One request per card, each time a card is laid out.
            {whyNot && (
              <span className="block text-stale">
                {whyNot}
                {st.mode === "ai" ? " Until then the rules pick, and each card says so." : ""}
              </span>
            )}
          </ChoiceRow>
        </Choices>
      )}
      <Problem text={error} />
      <Block className="text-[13px] leading-[19px] text-muted">
        The rules always decide what's allowed: never the top, never over a face, always readable. Cards you already have don't change until they're laid out
        again, and every button that lays out cards says how many AI requests it will send first.
        {!!st?.shows_using_ai && ` ${st.shows_using_ai} ${st.shows_using_ai === 1 ? "show uses" : "shows use"} the AI model now.`}
      </Block>
    </Section>
  );
}
