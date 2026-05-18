"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";

import { cn } from "../lib/utils";

/**
 * Light / dark toggle in the top-right of every page.
 *
 * Idiomatic next-themes pattern: avoid rendering a wrong-state icon on
 * first paint by holding off until `mounted` is true. Otherwise SSR
 * always picks one theme and the mismatched icon flashes.
 *
 * The button cycles through `dark` ↔ `light` only — system mode is the
 * INITIAL state but explicit toggling sets a fixed preference (closer
 * to user expectations on a desktop product).
 */
export function ThemeToggle({ className }: { className?: string }) {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => setMounted(true), []);

  const isDark = resolvedTheme === "dark";
  const next = isDark ? "light" : "dark";

  function handleToggle() {
    // Add the .theme-transition class for ~250ms so the swap looks
    // smooth instead of strobing.
    const root = document.documentElement;
    root.classList.add("theme-transition");
    setTheme(next);
    window.setTimeout(() => root.classList.remove("theme-transition"), 250);
  }

  return (
    <button
      type="button"
      aria-label={mounted ? `Switch to ${next} mode` : "Toggle theme"}
      onClick={handleToggle}
      className={cn(
        "inline-flex h-9 w-9 items-center justify-center rounded-md border border-border bg-background text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
    >
      {/* Render both icons; only the active one is visible. Avoids
          first-paint flash + keeps layout stable across the toggle. */}
      <Sun
        className={cn(
          "h-4 w-4 transition-opacity",
          mounted && isDark ? "opacity-0" : "opacity-100",
        )}
        aria-hidden
      />
      <Moon
        className={cn(
          "absolute h-4 w-4 transition-opacity",
          mounted && isDark ? "opacity-100" : "opacity-0",
        )}
        aria-hidden
      />
    </button>
  );
}
