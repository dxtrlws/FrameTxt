// shadcn/ui's alert, in FrameTxt's colors. Pages use Banner in ui.tsx.
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const alertVariants = cva("flex items-center gap-4 rounded-lg border px-4 py-3.5 [&_[data-slot=alert-dot]]:bg-current", {
  variants: {
    variant: {
      error: "border-failed/40 bg-failed/10 text-failed",
      info: "border-review/40 bg-review/10 text-review",
      progress: "border-primary/40 bg-primary/10 text-primary",
    },
  },
  defaultVariants: { variant: "info" },
});

/** The colour is the dot's and the edge's; what's written inside sets its own. */
export function Alert({ className, variant, children, ...props }: ComponentProps<"div"> & VariantProps<typeof alertVariants>) {
  return (
    <div data-slot="alert" className={cn(alertVariants({ variant }), className)} {...props}>
      <span data-slot="alert-dot" aria-hidden className="h-2 w-2 shrink-0 rounded-full" />
      {children}
    </div>
  );
}
