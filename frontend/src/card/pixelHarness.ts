// Runs inside headless Chromium for `npm run test:pixels`: draws each fixture card with the
// browser renderer and compares it with the server's (Pillow) render, pixel by pixel.

import type { CardDoc } from "./doc";
import { FontBook, type FaceInfo } from "./fonts";
import { loadDocFonts, renderCard } from "./render";

type Case = { name: string; doc: CardDoc; ref: string; jpg: string; art: string | null; icon?: string | null };
export type CaseResult = {
  name: string;
  mean: number; // mean absolute difference per channel (0-255)
  over16: number; // share of pixels where any channel differs by more than 16
  over64: number; // share of pixels where any channel differs by more than 64
  max: number;
  jpgMean: number; // mean absolute difference against the JPG sent to Plex
  jpegLoss: number; // the same for the server's own lossless render (what JPEG compression costs)
  diffPng?: string; // data URL of a diff picture
  browserPng?: string;
};

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Couldn't load ${url}`));
    img.src = url;
  });
}

function pixels(source: CanvasImageSource, W: number, H: number): Uint8ClampedArray {
  const c = document.createElement("canvas");
  c.width = W;
  c.height = H;
  const ctx = c.getContext("2d")!;
  ctx.drawImage(source, 0, 0);
  return ctx.getImageData(0, 0, W, H).data;
}

async function run(base: string, withImages: boolean): Promise<CaseResult[]> {
  const data = (await (await fetch(`${base}/cases.json`)).json()) as { cases: Case[]; faces: (FaceInfo & { path: string })[] };
  const fonts = new FontBook(data.faces, (f) => `${base}/font?path=${encodeURIComponent((f as FaceInfo & { path: string }).path)}`);
  const background = await loadImage(`${base}/background.png`);
  const results: CaseResult[] = [];
  for (const c of data.cases) {
    await loadDocFonts(c.doc, fonts);
    const art = c.art ? await loadImage(`${base}/${c.art}`) : null;
    const icon = c.icon ? await loadImage(`${base}/${c.icon}`) : null;
    const W = c.doc.canvas?.width ?? 1920;
    const H = c.doc.canvas?.height ?? 1080;
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    renderCard(canvas.getContext("2d")!, c.doc, { background, art, icon, fonts });
    const mine = canvas.getContext("2d")!.getImageData(0, 0, W, H).data;
    const ref = pixels(await loadImage(`${base}/${c.ref}`), W, H);
    let sum = 0;
    let over16 = 0;
    let over64 = 0;
    let max = 0;
    const diff = new ImageData(W, H);
    for (let i = 0; i < mine.length; i += 4) {
      const d = Math.max(Math.abs(mine[i] - ref[i]), Math.abs(mine[i + 1] - ref[i + 1]), Math.abs(mine[i + 2] - ref[i + 2]));
      sum += Math.abs(mine[i] - ref[i]) + Math.abs(mine[i + 1] - ref[i + 1]) + Math.abs(mine[i + 2] - ref[i + 2]);
      if (d > 16) over16++;
      if (d > 64) over64++;
      if (d > max) max = d;
      const g = ref[i] * 0.1;
      diff.data[i] = Math.min(255, g + d * 4);
      diff.data[i + 1] = g;
      diff.data[i + 2] = g;
      diff.data[i + 3] = 255;
    }
    const n = W * H;
    const jpg = pixels(await loadImage(`${base}/${c.jpg}`), W, H);
    let jsum = 0;
    let lsum = 0;
    for (let i = 0; i < mine.length; i += 4) {
      for (let ch = 0; ch < 3; ch++) {
        jsum += Math.abs(mine[i + ch] - jpg[i + ch]);
        lsum += Math.abs(ref[i + ch] - jpg[i + ch]);
      }
    }
    const result: CaseResult = { name: c.name, mean: sum / (n * 3), over16: over16 / n, over64: over64 / n, max, jpgMean: jsum / (n * 3), jpegLoss: lsum / (n * 3) };
    if (withImages) {
      const dc = document.createElement("canvas");
      dc.width = W;
      dc.height = H;
      dc.getContext("2d")!.putImageData(diff, 0, 0);
      result.diffPng = dc.toDataURL("image/png");
      result.browserPng = canvas.toDataURL("image/png");
    }
    results.push(result);
  }
  return results;
}

(window as unknown as { runPixelTest: typeof run }).runPixelTest = run;
