// Font library: every title font FrameTxt can use, with a sample drawn from the same font file
// the cards are rendered with.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { confirm } from "../confirm";
import { fontBook } from "../card/sources";
import type { ResolvedFont } from "../card/fonts";
import { Banner, Button, cx, PageHeader, Spinner } from "../ui";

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
  google: "From Google Fonts (fetched for a show's title style)",
  yours: "Yours (uploaded, or from /config/fonts)",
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
    <span className="block truncate text-[34px] leading-tight text-text" style={{ fontFamily: `"${font.css}"`, fontWeight: font.weight }}>
      {family.uppercase ? text.toUpperCase() : text}
    </span>
  );
}

/** The font library. `embedded`: inside Settings → Fonts and placement (no page title or page margins). */
export function Fonts({ embedded = false }: { embedded?: boolean }) {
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
    <div className={cx("flex flex-col", embedded ? "gap-5" : "gap-7 px-4 py-5 md:px-8 md:py-8 xl:px-10 xl:py-9")}>
      {embedded ? (
        <p className="text-xs text-muted">A show's font is chosen in Title style; it's the same on every episode.</p>
      ) : (
        <PageHeader
          title="Fonts"
          subtitle="The title fonts FrameTxt can use. A show's font is chosen in Title style; it's the same on every episode."
        />
      )}
      <div className="flex flex-wrap items-center gap-4">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Sample text"
          className="w-80 rounded-md border border-line bg-raised px-3 py-2 text-sm"
        />
        <input
          value={fontName}
          onChange={(e) => setFontName(e.target.value)}
          maxLength={60}
          placeholder="Name (optional)"
          title="What to call the font, e.g. Grey's Anatomy title. Leave empty to use the name inside the file. All the files you upload together get this name."
          className="w-56 rounded-md border border-line bg-raised px-3 py-2 text-sm"
        />
        <Button onClick={() => fileRef.current?.click()} busy={uploading} title="Add .ttf or .otf files, one per weight (Regular, Bold…)">
          Upload fonts
        </Button>
        <input
          ref={fileRef}
          type="file"
          multiple
          accept=".ttf,.otf,font/ttf,font/otf"
          className="hidden"
          onChange={(e) => {
            const files = Array.from(e.target.files ?? []);
            e.target.value = "";
            if (files.length) upload(files);
          }}
        />
        <span className="text-xs text-muted">
          .ttf or .otf, one file per weight. "Read the poster" in Title style also looks at your fonts, so a clear name helps. They're saved in{" "}
          <span className="font-mono text-text">/config/fonts</span> and stay after updates; fonts you copy there yourself show up
          after a restart.
        </span>
      </div>
      {error && <Banner tone="error" title={error} />}
      {notice && <Banner tone={notice.tone} title={notice.title}>{notice.body}</Banner>}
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
                  <div className="min-w-0 flex-1 overflow-hidden">
                    <Sample family={f} text={text || f.name} />
                  </div>
                  {src === "yours" && (
                    <Button
                      onClick={() => remove(f)}
                      busy={deleting === f.name}
                      title={f.used_by?.length ? `Used by ${f.used_by.join(", ")}` : "Not used by any show"}
                    >
                      Delete
                    </Button>
                  )}
                </div>
              ))}
            </section>
          ) : null,
        )
      )}
    </div>
  );
}
