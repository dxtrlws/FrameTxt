// Font library: every title font FrameTxt can use, with a sample drawn from the same font file
// the cards are rendered with.

import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { fontBook } from "../card/sources";
import type { ResolvedFont } from "../card/fonts";
import { Banner, cx, PageHeader, Spinner } from "../ui";

type Family = {
  name: string;
  source: "bundled" | "google" | "yours";
  variable: boolean;
  weights: number[];
  title_weight: number;
  uppercase: boolean;
  genres: string[];
  label: boolean;
};

const SOURCE: Record<Family["source"], string> = {
  bundled: "Comes with FrameTxt",
  google: "From Google Fonts (fetched for a show's title style)",
  yours: "Yours (from /config/fonts)",
};

function Sample({ family, text }: { family: Family; text: string }) {
  const [font, setFont] = useState<ResolvedFont | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    fontBook([family.name])
      .then((book) => book.load(family.name, family.title_weight))
      .then((f) => alive && setFont(f))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [family.name, family.title_weight]);
  if (failed) return <span className="text-xs text-failed">Couldn't load this font</span>;
  if (!font) return <Spinner className="text-muted" />;
  return (
    <span className="truncate text-[34px] leading-tight text-text" style={{ fontFamily: `"${font.css}"`, fontWeight: font.weight }}>
      {family.uppercase ? text.toUpperCase() : text}
    </span>
  );
}

export function Fonts() {
  const [families, setFamilies] = useState<Family[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("The Long Way Home");

  useEffect(() => {
    api
      .get<{ families: Family[] }>("/api/fonts/library")
      .then((r) => setFamilies(r.families))
      .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load the fonts."));
  }, []);

  const groups = (["bundled", "google", "yours"] as const).map((src) => ({ src, items: (families ?? []).filter((f) => f.source === src) }));

  return (
    <div className="flex flex-col gap-7 px-10 py-9">
      <PageHeader
        title="Fonts"
        subtitle="The title fonts FrameTxt can use. A show's font is chosen in Title style; it's the same on every episode."
      />
      <div className="flex flex-wrap items-center gap-4">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Sample text"
          className="w-80 rounded-md border border-line bg-raised px-3 py-2 text-sm"
        />
        <span className="text-xs text-muted">
          To add your own, put .ttf or .otf files in the <span className="font-mono text-text">fonts</span> folder inside /config and
          restart FrameTxt.
        </span>
      </div>
      {error && <Banner tone="error" title={error} />}
      {!families ? (
        <span className="flex items-center gap-3 text-sm text-muted">
          <Spinner /> Loading…
        </span>
      ) : (
        groups.map(({ src, items }) =>
          items.length ? (
            <section key={src} className="flex flex-col gap-2">
              <span className="label-caps">
                {SOURCE[src]} · {items.length}
              </span>
              {items.map((f) => (
                <div key={f.name} className="flex items-center gap-6 border-t border-line py-3 last:border-b">
                  <div className="flex w-56 shrink-0 flex-col gap-0.5">
                    <span className="text-sm font-medium">{f.name}</span>
                    <span className="text-[11px] text-muted">
                      {f.variable ? "Any weight" : `Weights ${f.weights.join(", ")}`} · titles at {f.title_weight}
                      {f.label && " · S/E line"}
                    </span>
                    {f.genres.length > 0 && <span className="truncate text-[11px] text-muted">For {f.genres.slice(0, 4).join(", ")}</span>}
                  </div>
                  <div className={cx("min-w-0 flex-1")}>
                    <Sample family={f} text={text || f.name} />
                  </div>
                </div>
              ))}
            </section>
          ) : null,
        )
      )}
    </div>
  );
}
