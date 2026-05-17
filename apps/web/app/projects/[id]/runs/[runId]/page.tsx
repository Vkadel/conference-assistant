"use client";

import Link from "next/link";
import { use } from "react";

import { ChatStream } from "../../../../../components/chat-stream";

export default function RunPage({ params }: { params: Promise<{ id: string; runId: string }> }) {
  const { id, runId } = use(params);

  return (
    <main className="mx-auto max-w-3xl px-4 py-10">
      <Link href={`/projects/${id}`} className="text-xs text-zinc-500 hover:text-zinc-300">
        ← Back to project
      </Link>

      <h1 className="mt-4 text-2xl font-semibold tracking-tight">Agent run</h1>
      <p className="mt-1 font-mono text-xs text-zinc-500">{runId}</p>

      <div className="mt-8">
        <ChatStream projectId={id} runId={runId} />
      </div>
    </main>
  );
}
