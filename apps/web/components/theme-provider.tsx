"use client";

import { ThemeProvider as NextThemesProvider, type ThemeProviderProps } from "next-themes";

/**
 * Thin client-side wrapper around next-themes' ThemeProvider.
 *
 * Lives in its own file (and is "use client") because next-themes pokes
 * `document.documentElement.classList` directly — that has to happen
 * after hydration. The root layout (a server component) mounts this.
 */
export function ThemeProvider({ children, ...props }: ThemeProviderProps) {
  return <NextThemesProvider {...props}>{children}</NextThemesProvider>;
}
