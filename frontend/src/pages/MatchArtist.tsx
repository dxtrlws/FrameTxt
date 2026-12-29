import { useEffect, useState, type ReactNode } from "react";
import { aiCostText, api, ApiError, plexImage, type LayoutCount, type PlacementSettings, type StyleMatch } from "../api";
import { confirm } from "../confirm";
import { artistName } from "../artist";
import { Link, navigate } from "../router";
import { Banner, Button, Spinner } from "../ui";
import { POSITION_NAMES, PRESET_NAMES, SCRIM_NAMES } from "./TitleStyle";

/** /shows/:id/match: a title style close to the artist's cards from AURA. The AI model is only asked when the button is
 *  pressed (one request), and nothing is saved until "Use this style". Designs: Paper, "25 AURA artist cards", E. */
export function MatchArtist({ id }: { id: number }) {
  const [data, setData] = useState<StyleMatch | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "match" | "use">("");
  const back = `/shows/${id}`;

  useEffect(() => {
    api.get<StyleMatch>(`/api/shows/${id}/style/match`).then(setData, (e) => setError(e instanceof ApiError ? e.message : "Couldn't load the artist's cards."));
    api.get<{ show: { title: string } }>(`/api/shows/${id}`).then((d) => setTitle(d.show.title), () => undefined);
  }, [id]);

  const look = async () => {
    setBusy("match");
    setError(null);
    try {
      setData(await api.post<StyleMatch>(`/api/shows/${id}/style/match`));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't match the cards.");
    }
    setBusy("");
  };

  const style = data?.style;
  const use = async () => {
    if (!style) return;
    setBusy("use");
    setError(null);
    try {
      // Say what it costs before sending AI requests (one per card).
      const placement = await api.get<PlacementSettings>("/api/settings/placement");
      const who = style.placement ?? "default";
      if ((style.text_position ?? "auto") === "auto" && (who === "default" ? placement.mode : who) === "ai") {
        const n = await api.get<LayoutCount>(`/api/shows/${id}/layout/count?force=true`);
        const cost = aiCostText(n.episodes, n.model ?? placement.model);
        if (cost && !(await confirm({ title: "Use this style?", text: "FrameTxt's cards for this show are laid out again.", cost, action: "Use this style" }))) {
          setBusy("");
          return;
        }
      }
      await api.put(`/api/shows/${id}/style`, { style, apply: true });
      navigate(back);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save the style.");
      setBusy("");
    }
  };

  const name = artistName(data?.creator);
  const canAsk = !!data?.model && !!data.cards.length;
  const requests = `${data?.ai_requests ?? 1} AI request`;

  return (
    <div className="flex flex-col gap-6 px-4 py-5 md:px-8 md:py-8 xl:px-11">
      <div className="flex flex-col gap-1.5">
        <Link href={back} className="self-start text-sm font-medium text-muted hover:text-text">
          {title || "Show"} · Title style
        </Link>
        <h1 className="font-display text-[30px] leading-9 font-extrabold tracking-[-0.04em] md:text-[36px] md:leading-[42px]">Match the artist's cards</h1>
        <p className="text-[15px] text-muted">
          {style
            ? `FrameTxt looked at ${name}'s cards and found the closest title style it can make.`
            : `Your AI model looks at ${name}'s cards and FrameTxt finds the closest title style it can make. Nothing changes until you use it.`}
        </p>
      </div>
      {error && <Banner tone="error" title={error} />}
      {!data && !error && <Spinner className="text-muted" />}

      {data && (
        <>
          <Row title={data.creator ? `${data.creator}'s cards` : "The artist's cards"} color="text-artist">
            {data.cards.map((c) => (
              <img key={c.episode_id} src={plexImage(c.thumb, 480, 270)} alt={c.title} className="aspect-video w-full rounded-[10px] bg-raised object-cover" />
            ))}
          </Row>
          {!data.cards.length && <p className="text-sm text-muted">There are no artist cards to look at for this show right now.</p>}

          {style ? (
            <>
              {!!data.previews?.length && (
                <Row title="FrameTxt's cards, matched" color="text-approved">
                  {data.previews.map((p) => (
                    <img key={p.episode_id} src={p.url} alt={p.title} className="aspect-video w-full rounded-[10px] bg-raised object-cover" />
                  ))}
                </Row>
              )}
              <div className="grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl bg-surface px-[18px] py-3.5 md:grid-cols-5">
                <Fact label="Font">{style.title_font}</Fact>
                <Fact label="Colour">{colorName(style.title_color)}</Fact>
                <Fact label="Position">{POSITION_NAMES[style.text_position ?? "auto"]}</Fact>
                <Fact label="Label">{sampleLabel(style.label_format, data)}</Fact>
                <Fact label="Shading">{SCRIM_NAMES[style.scrim_style ?? "soft"]}</Fact>
              </div>
              {(data.notes ?? []).map((n) => (
                <p key={n} className="text-[13px] text-muted">
                  {n}
                </p>
              ))}
              <div className="flex flex-wrap items-center gap-2.5">
                <Button variant="primary" onClick={use} busy={busy === "use"} disabled={!!busy}>
                  Use this style
                </Button>
                <Button onClick={() => navigate(back)} disabled={busy === "use"} className="border border-edge-strong bg-transparent font-bold hover:bg-raised">
                  Keep my style
                </Button>
                <button onClick={look} disabled={!!busy} className="flex items-center gap-2 text-[13px] text-muted hover:text-text disabled:opacity-60 md:ml-auto">
                  {busy === "match" && <Spinner />} Look again ({requests})
                </button>
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="primary" onClick={look} busy={busy === "match"} disabled={!canAsk}>
                {busy === "match" ? "Looking at the cards…" : `Look at the cards (${requests})`}
              </Button>
              <Button onClick={() => navigate(back)} className="border border-edge-strong bg-transparent font-bold hover:bg-raised">
                Keep my style
              </Button>
              {!data.model && (
                <span className="text-[13px] text-muted">
                  {data.problem ? "Your AI model can't read images. " : "This needs an AI model that can read images. "}
                  <Link href="/settings/ai" className="font-semibold text-text hover:underline">
                    AI models
                  </Link>
                </span>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Row({ title, color, children }: { title: string; color: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5">
      <h2 className={`text-[13px] font-semibold ${color}`}>{title}</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 md:gap-[18px]">{children}</div>
    </section>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <span className="text-xs text-muted">{label}</span>
      <span className="truncate text-[15px] font-bold">{children}</span>
    </div>
  );
}

const colorName = (hex: string) => ({ "#FFFFFF": "White", "#000000": "Black" })[hex.toUpperCase()] ?? hex.toUpperCase();

/** The label line as the first previewed episode shows it. */
function sampleLabel(format: string, data: StyleMatch): string {
  const ep = data.previews?.[0] ?? data.cards[0];
  const n = ep?.number ?? 1;
  const s = ep?.season ?? 1;
  const values: Record<string, string> = { season: String(s), season2: String(s).padStart(2, "0"), episode: String(n), episode2: String(n).padStart(2, "0") };
  const text = format.replace(/\{(\w+)\}/g, (all, k: string) => values[k] ?? all);
  return text.includes("{") ? PRESET_NAMES.words : text;
}
