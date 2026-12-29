// shadcn/ui's select on Base UI, in FrameTxt's colors.
import { Select as SelectPrimitive } from "@base-ui/react/select";
import { Check, ChevronDown } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { popupClass } from "./menu";

export type Option<T> = { value: T; label: string; note?: ReactNode };

/** `prefix`: quiet words before the choice ("Sort"). */
export function Select<T extends string | number>({ value, options, onChange, label, prefix, align = "start", disabled, className }: { value: T; options: Option<T>[]; onChange: (v: T) => void; label: string; prefix?: string; align?: "start" | "end"; disabled?: boolean; className?: string }) {
  return (
    <SelectPrimitive.Root value={value} items={options} disabled={disabled} onValueChange={(v) => v !== null && onChange(v as T)}>
      <SelectPrimitive.Trigger
        aria-label={label}
        className={cn(
          "flex h-9 items-center gap-2 rounded-lg bg-raised px-3 text-sm font-medium whitespace-nowrap text-text transition-colors select-none hover:bg-hover data-disabled:opacity-50 data-disabled:hover:bg-raised",
          className,
        )}
      >
        {prefix && <span className="font-normal text-muted">{prefix}</span>}
        <SelectPrimitive.Value className="min-w-0 flex-1 truncate text-left" />
        <SelectPrimitive.Icon>
          <ChevronDown className="size-4 text-muted" aria-hidden />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Positioner className="isolate z-50 outline-none" alignItemWithTrigger={false} sideOffset={6} align={align} collisionPadding={8}>
          <SelectPrimitive.Popup className={cn(popupClass, "min-w-(--anchor-width)")}>
            <SelectPrimitive.List>
              {options.map((o) => (
                <SelectPrimitive.Item key={o.value} value={o.value} className="flex cursor-default items-center gap-3 rounded-md py-2 pr-2.5 pl-3 text-sm leading-5 outline-none select-none data-highlighted:bg-hover">
                  <SelectPrimitive.ItemText className="flex-1 whitespace-nowrap">{o.label}</SelectPrimitive.ItemText>
                  {o.note != null && <span className="text-xs text-muted">{o.note}</span>}
                  <span className="flex w-4">
                    <SelectPrimitive.ItemIndicator>
                      <Check className="size-4" aria-hidden />
                    </SelectPrimitive.ItemIndicator>
                  </span>
                </SelectPrimitive.Item>
              ))}
            </SelectPrimitive.List>
          </SelectPrimitive.Popup>
        </SelectPrimitive.Positioner>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}
