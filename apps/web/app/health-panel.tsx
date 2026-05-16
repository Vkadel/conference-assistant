"use client";

import { useEffect, useState } from "react";

import { fetchHealth, type Health } from "../lib/api";

type Probe = Health | "loading" | "error";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function HealthPanel() {
  const [probe, setProbe] = useState<Probe>("loading");

  useEffect(() => {
    let cancelled = false;

    const run = () => {
      fetchHealth(API_URL)
        .then((health) => {
          if (!cancelled) setProbe(health);
        })
        .catch(() => {
          if (!cancelled) setProbe("error");
        });
    };

    run();
    const id = setInterval(run, 5000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  return (
    <div className="mt-8 rounded-lg border border-zinc-800 bg-zinc-900 p-4">
      <div className="text-xs uppercase tracking-wider text-zinc-500">FastAPI</div>
      <div className="mt-1 font-mono text-sm">
        {probe === "loading" && <span className="text-zinc-400">connecting…</span>}
        {probe === "error" && <span className="text-red-400">unreachable at {API_URL}</span>}
        {typeof probe === "object" && (
          <span className={probe.status === "ok" ? "text-emerald-400" : "text-amber-400"}>
            {probe.status} · db {probe.db}
          </span>
        )}
      </div>
    </div>
  );
}
