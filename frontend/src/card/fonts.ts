// Fonts for the browser preview: the same files the server renders with, chosen the same way
// (closest weight; variable fonts take any weight), and the same baseline offset.

export type FaceInfo = {
  family: string;
  key: string; // "var" or a weight such as "700"
  variable: boolean;
  weight: number | null;
  ascent: number; // first baseline = y + ascent * size (fraction of the font size)
  title_weight: number;
  uppercase: boolean;
  line_height: number;
};

export type ResolvedFont = { css: string; weight: number; ascent: number };

const REF_PX = 2048;

export class FontBook {
  private faces: FaceInfo[];
  private urlFor: (face: FaceInfo) => string;
  private loaded = new Map<string, Promise<void>>();
  private advances = new Map<string, number>();
  private measure: CanvasRenderingContext2D;

  constructor(faces: FaceInfo[], urlFor: (face: FaceInfo) => string) {
    this.faces = faces;
    this.urlFor = urlFor;
    const c = document.createElement("canvas");
    c.width = c.height = 8;
    this.measure = c.getContext("2d")!;
  }

  families(): string[] {
    return [...new Set(this.faces.map((f) => f.family))];
  }

  has(family: string): boolean {
    return this.faces.some((f) => f.family === family);
  }

  /** Same choice as FontRegistry.font(): the family (or the first one), then for static
   *  fonts the file with the closest weight (first listed on a tie). */
  resolve(family: string | undefined, weight: number | null | undefined): { face: FaceInfo; resolved: ResolvedFont } {
    let faces = this.faces.filter((f) => f.family === family);
    if (!faces.length) faces = this.faces.filter((f) => f.family === this.faces[0]?.family);
    if (!faces.length) throw new Error("No fonts available");
    const want = weight || faces[0].title_weight;
    const variable = faces.find((f) => f.variable);
    let face: FaceInfo;
    if (variable) face = variable;
    else {
      face = faces[0];
      for (const f of faces) if (Math.abs((f.weight ?? 400) - want) < Math.abs((face.weight ?? 400) - want)) face = f;
    }
    return { face, resolved: { css: cssName(face), weight: face.variable ? want : 400, ascent: face.ascent } };
  }

  async load(family: string | undefined, weight: number | null | undefined): Promise<ResolvedFont> {
    const { face, resolved } = this.resolve(family, weight);
    const name = cssName(face);
    let p = this.loaded.get(name);
    if (!p) {
      const ff = new FontFace(name, `url("${this.urlFor(face)}")`, face.variable ? { weight: "1 1000" } : {});
      p = ff.load().then((f) => {
        document.fonts.add(f);
      });
      this.loaded.set(name, p);
    }
    await p;
    return resolved;
  }

  /** Design (unhinted) advance of one character in px: measured at a large size and scaled,
   *  like the server's REF_SIZE measurement. */
  advance(font: ResolvedFont, ch: string, px: number): number {
    const key = `${font.css}|${font.weight}|${ch}`;
    let units = this.advances.get(key);
    if (units === undefined) {
      this.measure.font = fontString(font, REF_PX);
      units = this.measure.measureText(ch).width / REF_PX;
      this.advances.set(key, units);
    }
    return units * px;
  }

  lineWidth(font: ResolvedFont, text: string, px: number, trackingPx = 0): number {
    let w = 0;
    for (const ch of text) w += this.advance(font, ch, px);
    return w + trackingPx * Math.max(0, [...text].length - 1);
  }
}

export function cssName(face: FaceInfo): string {
  return `FT ${face.family} ${face.key}`;
}

export function fontString(font: ResolvedFont, px: number): string {
  return `${font.weight} ${px}px "${font.css}"`;
}
