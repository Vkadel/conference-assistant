"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { createProject } from "../../../lib/api";

export default function NewProjectPage() {
  const router = useRouter();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSubmitting(true);
    setError(null);
    try {
      const project = await createProject({
        name: String(form.get("name") ?? ""),
        year: Number(form.get("year") ?? 0),
        dates_start: String(form.get("dates_start") ?? ""),
        dates_end: String(form.get("dates_end") ?? ""),
        audience_profile: String(form.get("audience_profile") ?? ""),
      });
      router.push(`/projects/${project.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto max-w-2xl px-4 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">New project</h1>
      <p className="mt-2 text-sm text-zinc-500">
        One conference. The agent will OCR your slides, propose 3-5 candidate themes, and pause for
        your confirmation.
      </p>

      <form onSubmit={onSubmit} className="mt-8 space-y-4">
        <Field label="Conference name" name="name" placeholder="NeurIPS 2026" required />
        <div className="grid grid-cols-3 gap-3">
          <Field label="Year" name="year" type="number" defaultValue="2026" required />
          <Field label="Start date" name="dates_start" type="date" required />
          <Field label="End date" name="dates_end" type="date" required />
        </div>
        <Field
          label="Audience profile"
          name="audience_profile"
          placeholder="engineering leads at a mid-stage AI startup"
          required
        />

        {error && (
          <div className="rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="rounded bg-emerald-500 px-4 py-2 font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting ? "Creating…" : "Create project"}
        </button>
      </form>
    </main>
  );
}

function Field(props: {
  label: string;
  name: string;
  type?: string;
  required?: boolean;
  placeholder?: string;
  defaultValue?: string;
}) {
  return (
    <label className="block">
      <span className="text-xs uppercase tracking-wider text-zinc-500">{props.label}</span>
      <input
        name={props.name}
        type={props.type ?? "text"}
        required={props.required}
        placeholder={props.placeholder}
        defaultValue={props.defaultValue}
        className="mt-1 block w-full rounded border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none [color-scheme:dark]"
      />
    </label>
  );
}
