import { cx } from "./ui";

/** A media server's own logo on a tile. Decoration: the kind of server is always written next to it as well. */
export function ServerLogo({ kind, small }: { kind: string; small?: boolean }) {
  return (
    <span className={cx("flex shrink-0 items-center justify-center rounded-[10px] bg-raised", small ? "h-9 w-9" : "h-10 w-10")}>
      <img src={`/servers/${kind}.svg`} alt="" className={small ? "h-[22px] w-[22px]" : "h-6 w-6"} />
    </span>
  );
}
