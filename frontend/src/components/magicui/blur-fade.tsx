// Magic UI's Blur Fade, done with a CSS animation (blur-fade in index.css) instead of its motion library.
// "Less motion" shows it at once.
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function BlurFade({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("animate-blur-fade", className)} {...props} />;
}
