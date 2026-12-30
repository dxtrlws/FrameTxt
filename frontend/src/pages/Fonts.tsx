// Settings → Title style and fonts → Fonts: every title font FrameTxt can use, with a sample drawn from the same font file
// the cards are rendered with.

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError } from "../api";
import { confirm } from "../confirm";
import { fontBook } from "../card/sources";
import type { ResolvedFont } from "../card/fonts";
import { Banner, Button, Spinner } from "../ui";
import { Block, FieldRow, input, Section } from "./SettingsParts";

type Family = {
  name: string;
  source: "bundled" | "google" | "yours";
  variable: boolean;
  weights: number[];
  title_weight: number;
  uppercase: boolean;
  genres: string[];
  label: boolean;
  used_by: string[];
};

const SOURCE: Record<Family["source"], string> = {
  bundled: "Comes with FrameTxt",
  google: "From Google Fonts",
  yours: "Yours",
};

const ABOUT: Record<Family["source"], string | undefined> = {
  bundled: undefined,
  google: "Fetched for a show's title style.",
  yours: "Uploaded, or from /config/fonts.",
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
    <span className="block text-[30px] [overflow-wrap:anywhere] leading-tight text-text" style={{ fontFamily: `"${font.css}"`, fontWeight: font.weight }}>
      {family.uppercase ? text.toUpperCase() : text}
    </span>
  );
}

/** `corner`: where in the header its button goes. */
export function Fonts({ corner }: { corner: HTMLElement | null }) {
  const id = useId();
  const [families, setFamilies] = useState<Family[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("The Long Way Home");
  const [uploading, setUploading] = useState(false);
  const [fontName, setFontName] = useState("");
  const [notice, setNotice] = useState<{ tone: "info" | "error"; title: string; body?: string } | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(
    () =>
      api
        .get<{ families: Family[] }>("/api/fonts/library")
        .then((r) => setFamilies(r.families))
        .catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load the fonts.")),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);

  /** Upload each file in turn; the font list reloads at the end. One bad file doesn't stop the rest. */
  const upload = async (files: File[]) => {
    setUploading(true);
    setNotice(null);
    const added: string[] = [];
    const failed: string[] = [];
    for (const file of files) {
      try {
        const q = new URLSearchParams({ name: file.name, family: fontName.trim() });
        const r = await api.upload<{ family: string; weight: number }>(`/api/fonts/upload?${q}`, file);
        added.push(`${r.family} ${r.weight}`);
      } catch (e) {
        failed.push(`${file.name}: ${e instanceof ApiError ? e.message : "upload failed"}`);
      }
    }
    await load();
    setUploading(false);
    if (added.length) setFontName("");
    if (failed.length && !added.length) setNotice({ tone: "error", title: failed.length === 1 ? "That font wasn't added" : "Those fonts weren't added", body: failed.join(" · ") });
    else
      setNotice({
        tone: "info",
        title: `Added ${added.join(", ")}. You can use it in Title style now.`,
        body: failed.length ? `Not added: ${failed.join(" · ")}` : undefined,
      });
  };

  const remove = async (f: Family) => {
    const shows = f.used_by ?? [];
    const uses = shows.length
      ? `${shows.length === 1 ? "1 show uses it" : `${shows.length} shows use it`} (${shows.slice(0, 5).join(", ")}${shows.length > 5 ? "…" : ""}). They'll go back to their automatic font next time their cards are laid out.`
      : null;
    if (!(await confirm({ title: `Delete ${f.name}?`, text: "Its files are removed from /config/fonts and can't be brought back.", warning: uses, action: `Delete ${f.name}`, danger: true }))) return;
    setDeleting(f.name);
    setNotice(null);
    try {
      await api.del(`/api/fonts?${new URLSearchParams({ family: f.name })}`);
      setNotice({ tone: "info", title: `Deleted ${f.name}.` });
    } catch (e) {
      setNotice({ tone: "error", title: `${f.name} wasn't deleted`, body: e instanceof ApiError ? e.message : undefined });
    }
    await load();
    setDeleting(null);
  };

  const groups = (["bundled", "google", "yours"] as const).map((src) => ({ src, items: (families ?? []).filter((f) => f.source === src) }));

  return (
    <>
      {corner &&
        createPortal(
          <Button type="button" onClick={() => fileRef.current?.click()} busy={uploading} title="Add .ttf or .otf files, one per weight (Regular, Bold…)">
            Upload fonts
          </Button>,
          corner,
        )}
      <input
        ref={fileRef}
        type="file"
        multiple
        accept=".ttf,.otf,font/ttf,font/otf"
        aria-label="Font files"
        className="hidden"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = "";
          if (files.length) upload(files);
        }}
      />
      {error && <Banner tone="error" title={error} />}
      {notice && (
        <Banner tone={notice.tone} title={notice.title}>
          {notice.body}
        </Banner>
      )}
      <Section
        title="Adding your own"
        note={
          <>
            .ttf or .otf, one file per weight. "Read the poster" in Title style also looks at your fonts, so a clear name helps. They're saved in{" "}
            <span className="font-mono text-xs text-text">/config/fonts</span> and stay after updates. Fonts you copy there yourself show up after a restart.
          </>
        }
      >
        <FieldRow label="Name" htmlFor={`${id}-name`} hint="What to call the fonts you upload next. All the files you pick together get this name. Leave it empty to use the name inside the file.">
          <input id={`${id}-name`} value={fontName} onChange={(e) => setFontName(e.target.value)} maxLength={60} placeholder="Grey's Anatomy title (optional)" className={input} />
        </FieldRow>
        <FieldRow label="Sample text" htmlFor={`${id}-text`} hint="What the fonts below are shown with.">
          <input id={`${id}-text`} value={text} onChange={(e) => setText(e.target.value)} className={input} />
        </FieldRow>
      </Section>
      {!families
        ? !error && (
            <span className="flex items-center gap-3 text-sm text-muted">
              <Spinner /> Loading…
            </span>
          )
        : groups.map(
            ({ src, items }) =>
              items.length > 0 && (
                <Section key={src} title={`${SOURCE[src]} · ${items.length}`} note={ABOUT[src]}>
                  {items.map((f) => (
                    <Block key={f.name} className="flex flex-wrap items-center gap-x-5 gap-y-2">
                      <div className="flex min-w-0 basis-full flex-col gap-0.5 @2xl:w-52 @2xl:shrink-0 @2xl:basis-auto">
                        <span className="text-sm leading-5 font-semibold">{f.name}</span>
                        <span className="text-xs leading-[18px] text-muted">
                          {f.variable ? "Any weight" : `Weights ${f.weights.join(", ")}`} · titles at {f.title_weight}
                          {f.label && " · S/E line"}
                        </span>
                        {f.genres.length > 0 && <span className="text-xs leading-[18px] text-muted">For {f.genres.slice(0, 4).join(", ")}</span>}
                      </div>
                      <div className="min-w-0 flex-1 overflow-hidden">
                        <Sample family={f} text={text || f.name} />
                      </div>
                      {src === "yours" && (
                        <Button type="button" onClick={() => remove(f)} busy={deleting === f.name} aria-label={`Delete ${f.name}`} title={f.used_by?.length ? `Used by ${f.used_by.join(", ")}` : "Not used by any show"}>
                          Delete
                        </Button>
                      )}
                    </Block>
                  ))}
                </Section>
              ),
          )}
    </>
  );
}
