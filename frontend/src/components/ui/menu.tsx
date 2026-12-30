// shadcn/ui's dropdown menu on Base UI, in FrameTxt's colors.
import { Menu as MenuPrimitive } from "@base-ui/react/menu";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export const Menu = MenuPrimitive.Root;
export const MenuTrigger = MenuPrimitive.Trigger;

/** What menus and selects open. */
export const popupClass =
  "max-h-(--available-height) max-w-[calc(100vw/var(--view-zoom)-32px)] origin-(--transform-origin) overflow-y-auto rounded-lg border border-edge bg-popover p-1 text-popover-foreground shadow-[0_16px_40px_rgba(0,0,0,0.35)] outline-none transition-[opacity,scale] duration-100 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0";

export function MenuContent({ children, align = "start", side = "bottom" }: { children: ReactNode; align?: "start" | "center" | "end"; side?: "top" | "bottom" }) {
  return (
    <MenuPrimitive.Portal>
      <MenuPrimitive.Positioner className="isolate z-50 outline-none" align={align} side={side} sideOffset={8} collisionPadding={8}>
        <MenuPrimitive.Popup data-slot="menu" className={cn(popupClass, "min-w-60")}>
          {children}
        </MenuPrimitive.Popup>
      </MenuPrimitive.Positioner>
    </MenuPrimitive.Portal>
  );
}

/** `note`: a second line, e.g. why it's off. */
export function MenuItem({ icon, note, danger, className, children, ...props }: Omit<MenuPrimitive.Item.Props, "className"> & { className?: string; icon?: ReactNode; note?: ReactNode; danger?: boolean }) {
  return (
    <MenuPrimitive.Item
      data-slot="menu-item"
      className={cn(
        "flex max-w-80 cursor-default gap-3 rounded-md px-3 py-2 text-sm leading-5 outline-none select-none data-disabled:text-muted data-highlighted:bg-hover data-disabled:data-highlighted:bg-transparent [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0",
        danger ? "text-failed" : "[&_svg]:text-muted",
        className,
      )}
      {...props}
    >
      {icon}
      <span className="flex min-w-0 flex-col">
        {children}
        {note && <span className="text-xs leading-4 text-muted">{note}</span>}
      </span>
    </MenuPrimitive.Item>
  );
}

export function MenuSeparator() {
  return <MenuPrimitive.Separator className="mx-1 my-1 h-px bg-line" />;
}
