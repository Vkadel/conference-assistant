"use client";

import Link from "next/link";
import { use, useState } from "react";

import { ChatPane } from "../../../../../components/chat-pane";
import { SlideGrid } from "../../../../../components/slide-grid";

export default function RunPage({ params }: { params: Promise<{ id: string; runId: string }> }) {
  const { id, runId } = use(params);
  const [slideRefreshSignal, setSlideRefreshSignal] = useState(0);

  return (
    <main className="flex h-screen flex-col">
      <header className="flex items-center gap-3 border-b border-zinc-900 px-4 py-2 text-xs">
        <Link href={`/projects/${id}`} className="text-zinc-500 hover:text-zinc-300">
          ← Back to project
        </Link>
        <span className="text-zinc-700">·</span>
        <span className="font-mono text-zinc-500">run {runId.slice(0, 8)}</span>
      </header>

      <div className="grid flex-1 grid-cols-1 gap-4 overflow-hidden px-4 py-4 md:grid-cols-2">
        <ChatPane
          projectId={id}
          runId={runId}
          onAgentTurnComplete={() => setSlideRefreshSignal((n) => n + 1)}
        />
        <SlideGrid projectId={id} refreshSignal={slideRefreshSignal} />
      </div>
    </main>
  );
}
