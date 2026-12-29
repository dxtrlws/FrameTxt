// shadcn/ui's popover on Base UI, in FrameTxt's colors.
import { Popover as PopoverPrimitive } from "@base-ui/react/popover";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { popupClass } from "./menu";

export const Popover = PopoverPrimitive.Root;
export const PopoverTrigger = PopoverPrimitive.Trigger;

export function PopoverContent({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Positioner className="isolate z-40 outline-none" align="start" sideOffset={8} collisionPadding={8}>
        <PopoverPrimitive.Popup className={cn(popupClass, className)}>{children}</PopoverPrimitive.Popup>
      </PopoverPrimitive.Positioner>
    </PopoverPrimitive.Portal>
  );
}
