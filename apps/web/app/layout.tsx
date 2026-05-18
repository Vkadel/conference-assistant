import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ThemeProvider } from "../components/theme-provider";

import "./globals.css";

export const metadata: Metadata = {
  title: "Confitt",
  description: "Conference synthesis — insight-first decks from raw artifacts.",
};

/**
 * Root layout — owns:
 *  - Font wiring (Geist sans + mono via next/font, exposed as CSS vars
 *    that tailwind.config.ts reads through font-sans / font-mono).
 *  - Theme provider (next-themes; defaults to system, persisted on the
 *    client). `suppressHydrationWarning` is required because the html
 *    class flips before React hydrates.
 *  - Base body styling via the .bg-background / .text-foreground tokens
 *    so dark/light is uniform across every component.
 */
export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${GeistSans.variable} ${GeistMono.variable}`}
    >
      <body className="min-h-full bg-background font-sans text-foreground antialiased">
        <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
          {children}
        </ThemeProvider>
      </body>
    </html>
  );
}
