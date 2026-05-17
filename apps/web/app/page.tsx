import Link from "next/link";

import { HealthPanel } from "./health-panel";

export default function Page() {
  return (
    <main className="mx-auto max-w-2xl px-4 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">Confitt</h1>
      <p className="mt-2 text-sm text-zinc-500">
        Conference synthesis — insight-first decks from raw artifacts.
      </p>

      <div className="mt-8 flex flex-wrap gap-3">
        <Link
          href="/projects/new"
          className="rounded bg-emerald-500 px-4 py-2 font-medium text-zinc-950 hover:bg-emerald-400"
        >
          New project →
        </Link>
        <OpenProjectByIdForm />
      </div>

      <HealthPanel />
    </main>
  );
}

function OpenProjectByIdForm() {
  return (
    <form
      action={async (formData: FormData) => {
        "use server";
        const id = String(formData.get("id") ?? "").trim();
        if (id) {
          const { redirect } = await import("next/navigation");
          redirect(`/projects/${id}`);
        }
      }}
      className="flex gap-2"
    >
      <input
        name="id"
        placeholder="Project ID"
        className="w-56 rounded border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
      />
      <button
        type="submit"
        className="rounded border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
      >
        Open
      </button>
    </form>
  );
}
