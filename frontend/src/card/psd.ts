// Layered PSD export: the server draws each layer as a transparent PNG (the same images as the
// ZIP export), and ag-psd puts them together into a Photoshop file in the browser.

import { api } from "../api";
import { loadImage } from "./sources";

type LayerInfo = { index: number; id: string; name: string; hidden: boolean };

function toCanvas(img: HTMLImageElement): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = img.naturalWidth;
  c.height = img.naturalHeight;
  c.getContext("2d")!.drawImage(img, 0, 0);
  return c;
}

export async function downloadPsd(cardId: number): Promise<void> {
  const [{ writePsd }, info] = await Promise.all([
    import("ag-psd"),
    api.get<{ name: string; version_id: number; layers: LayerInfo[] }>(`/api/cards/${cardId}/export/layers`),
  ]);
  const images = await Promise.all(
    info.layers.map((ly) => loadImage(`/api/cards/${cardId}/export/layer/${ly.index}.png?v=${info.version_id}`)),
  );
  const canvases = images.map(toCanvas);
  const W = canvases[0]?.width ?? 1920;
  const H = canvases[0]?.height ?? 1080;
  // A flattened preview for apps that don't read layers.
  const flat = document.createElement("canvas");
  flat.width = W;
  flat.height = H;
  const ctx = flat.getContext("2d")!;
  canvases.forEach((c, i) => !info.layers[i].hidden && ctx.drawImage(c, 0, 0));

  const buffer = writePsd({
    width: W,
    height: H,
    canvas: flat,
    children: info.layers.map((ly, i) => ({ name: ly.name, canvas: canvases[i], hidden: ly.hidden, top: 0, left: 0 })),
  });
  const url = URL.createObjectURL(new Blob([buffer], { type: "image/vnd.adobe.photoshop" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${info.name}.psd`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10000);
}
