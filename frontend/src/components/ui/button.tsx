// shadcn/ui's button on Base UI, in FrameTxt's colors. Pages use Button in ui.tsx, which adds `busy`.
import { Button as ButtonPrimitive } from "@base-ui/react/button";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

// Sized by padding, not height, so a caller's px-/py-/text- classes make it smaller or larger.
export const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg border border-transparent px-3.5 py-[7px] text-sm font-semibold whitespace-nowrap transition-colors select-none disabled:cursor-not-allowed disabled:opacity-50 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-primary text-primary-foreground hover:brightness-90",
        secondary: "bg-raised text-text hover:bg-hover",
        ghost: "text-muted hover:text-text",
        danger: "border-destructive text-failed hover:bg-destructive/10",
      },
    },
    defaultVariants: { variant: "secondary" },
  },
);

export function Button({ className, variant, ...props }: Omit<ButtonPrimitive.Props, "className"> & { className?: string } & VariantProps<typeof buttonVariants>) {
  return <ButtonPrimitive data-slot="button" className={cn(buttonVariants({ variant }), className)} {...props} />;
}
