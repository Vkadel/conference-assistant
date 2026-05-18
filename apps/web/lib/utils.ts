import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/**
 * Tailwind-aware class-name combiner.
 *
 * Used by every shadcn component to compose variants. `clsx` handles
 * falsy values + objects; `twMerge` collapses conflicting Tailwind
 * utilities (e.g. `px-2 px-4` -> `px-4`).
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
