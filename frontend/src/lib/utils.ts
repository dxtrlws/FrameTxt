import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** Joins class names; where two set the same thing (px-4, px-2), the last one wins. */
export function cn(...parts: ClassValue[]) {
  return twMerge(clsx(parts));
}
