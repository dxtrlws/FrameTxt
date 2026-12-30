import { useState } from "react";
import { cardImage } from "../api";
import { Link } from "../router";

/** A row's small picture, and the way to its card. An empty box when there's no picture. */
export function RowPicture({ card, src, name }: { card?: number | null; src?: string | null; name: string }) {
  const url = src === undefined && card ? cardImage(card, null, 80) : src;
  const [broken, setBroken] = useState<string | null>(null);
  const picture =
    url && url !== broken ? (
      <img src={url} alt="" loading="lazy" onError={() => setBroken(url)} className="h-[45px] w-20 rounded-md bg-raised object-cover" />
    ) : (
      <span className="block h-[45px] w-20 rounded-md border border-dashed border-edge" />
    );
  return card ? (
    <Link href={`/cards/${card}`} aria-label={`Open the card of ${name}`} title="Open the card" className="shrink-0 rounded-md">
      {picture}
    </Link>
  ) : (
    <span className="shrink-0">{picture}</span>
  );
}
