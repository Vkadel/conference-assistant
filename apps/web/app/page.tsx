import { HealthPanel } from "./health-panel";

export default function Page() {
  return (
    <main className="mx-auto max-w-2xl px-4 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">Confitt</h1>
      <p className="mt-2 text-sm text-zinc-500">
        Conference synthesis — insight-first decks from raw artifacts.
      </p>
      <p className="mt-1 text-xs text-zinc-600">
        PR1 scaffolding · live probe to the FastAPI backend ↓
      </p>
      <HealthPanel />
    </main>
  );
}
