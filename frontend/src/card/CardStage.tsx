// The editor canvas (react-konva): the card drawn by the shared renderer, a handle to drag the
// text block, and optional face boxes. Dragging stays inside the allowed area (5% margins,
// never in the top part); the server checks the rules again on save.

import type Konva from "konva";
import { pageZoom, useA11y } from "../a11y";
import { useEffect, useMemo, useRef, useState } from "react";
import { Image as KImage, Layer, Rect, Stage, Text as KText } from "react-konva";
import type { Box } from "../api";
import { canvasSize, visibleArt, type CardDoc } from "./doc";
import { clampMove, moved, withZone, zoneOf } from "./edit";
import type { FontBook } from "./fonts";
import { renderCard, textBlock, type Rect as FRect } from "./render";

export type StageSources = { fonts: FontBook; background: HTMLImageElement; art: HTMLImageElement | null; icon?: HTMLImageElement | null };

type Props = {
  doc: CardDoc;
  sources: StageSources | null;
  faces?: Box[];
  showFaces?: boolean;
  /** Live while dragging (commit false), then once more when the drag ends (commit true). */
  onChange?: (doc: CardDoc, commit: boolean) => void;
  editable?: boolean;
};

function useWidth(ref: React.RefObject<HTMLDivElement | null>): number {
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, [ref]);
  return w;
}

export function CardStage({ doc, sources, faces = [], showFaces = false, onChange, editable = true }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const width = useWidth(wrap);
  const [W, H] = canvasSize(doc);
  const scale = width ? width / W : 0;

  // The card is drawn into an offscreen canvas at full size (1920×1080) and shown scaled.
  const canvas = useMemo(() => {
    const c = document.createElement("canvas");
    c.width = W;
    c.height = H;
    return c;
  }, [W, H]);
  const imageNode = useRef<Konva.Image>(null);

  // A bigger Text size zooms the page, which would stretch the canvas and blur it: draw it with that many more pixels.
  const layerRef = useRef<Konva.Layer>(null);
  const { textSize } = useA11y();
  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    layer.getCanvas().setPixelRatio((window.devicePixelRatio || 1) * pageZoom());
    layer.batchDraw();
  }, [textSize, scale]);
  const frame = useRef(0);
  useEffect(() => {
    if (!sources) return;
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => {
      renderCard(canvas.getContext("2d")!, doc, sources);
      imageNode.current?.getLayer()?.batchDraw();
    });
    return () => cancelAnimationFrame(frame.current);
  }, [doc, sources, canvas]);

  const artOk = !visibleArt(doc) || Boolean(sources?.art);
  const block = useMemo<FRect | null>(() => (sources ? textBlock(doc, sources.fonts, artOk) : null), [doc, sources, artOk]);

  // Drag: remember the document and block at the start, move relative to them.
  const start = useRef<{ doc: CardDoc; block: FRect } | null>(null);
  const [hover, setHover] = useState(false);
  const [dragging, setDragging] = useState(false);

  const moveTo = (node: Konva.Node, commit: boolean) => {
    const s = start.current;
    if (!s || !onChange) return;
    const [dx, dy] = clampMove(s.block, node.x() / W - s.block.x, node.y() / H - s.block.y);
    node.position({ x: (s.block.x + dx) * W, y: (s.block.y + dy) * H });
    let next = moved(s.doc, dx, dy);
    if (commit) next = withZone(next, zoneOf({ ...s.block, x: s.block.x + dx, y: s.block.y + dy }));
    onChange(next, commit);
  };

  return (
    <div ref={wrap} className="relative aspect-video w-full overflow-hidden rounded-lg bg-raised">
      {scale > 0 && (
        <Stage width={width} height={width * (H / W)} scaleX={scale} scaleY={scale}>
          <Layer ref={layerRef} listening={editable}>
            <KImage ref={imageNode} image={sources ? canvas : undefined} width={W} height={H} listening={false} />
            {showFaces &&
              faces.map((f, i) => (
                <Rect key={i} x={f.x * W} y={f.y * H} width={f.w * W} height={f.h * H} stroke="#e0614f" strokeWidth={3 / scale} listening={false} />
              ))}
            {showFaces &&
              faces.map((f, i) => (
                <KText key={`t${i}`} x={f.x * W} y={f.y * H - 22 / scale} text="Face" fontSize={13 / scale} fill="#e0614f" listening={false} />
              ))}
            {block && editable && onChange && (
              <Rect
                x={block.x * W}
                y={block.y * H}
                width={block.w * W}
                height={block.h * H}
                draggable
                stroke={hover || dragging ? "#f2f2f3" : undefined}
                strokeWidth={2 / scale}
                dash={[8 / scale, 6 / scale]}
                fill="rgba(0,0,0,0.001)"
                onMouseEnter={(e) => {
                  setHover(true);
                  const c = e.target.getStage()?.container();
                  if (c) c.style.cursor = "move";
                }}
                onMouseLeave={(e) => {
                  setHover(false);
                  const c = e.target.getStage()?.container();
                  if (c) c.style.cursor = "";
                }}
                onDragStart={() => {
                  start.current = { doc, block };
                  setDragging(true);
                }}
                onDragMove={(e) => moveTo(e.target, false)}
                onDragEnd={(e) => {
                  moveTo(e.target, true);
                  start.current = null;
                  setDragging(false);
                }}
              />
            )}
          </Layer>
        </Stage>
      )}
      {!sources && <div className="absolute inset-0 flex items-center justify-center text-sm text-muted">Loading…</div>}
    </div>
  );
}
