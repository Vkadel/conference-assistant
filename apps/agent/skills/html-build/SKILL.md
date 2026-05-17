---
name: html-build
description: Render a Confitt DeckOutline JSON to a single-file, semantic HTML deck. Use after deck-composer-agent returns a DeckOutline and you need the final readable artifact. Returns the VFS path the rendered file was written to.
allowed-tools: execute_skill_script
---

# html-build

## When to use

Call this skill exactly once per agent run, **after** `deck-composer-agent`
has returned its `DeckOutline` JSON. The skill renders the outline into a
self-contained `.html` file at a deterministic VFS path that the API
serves to the user.

## Input shape

The orchestrator passes a JSON object on stdin matching:

```json
{
  "title": "NeurIPS 2026: three insights for engineering leads",
  "subtitle": "Sat Nov 30 - Fri Dec 6 · audience: engineering leads at a mid-stage AI startup",
  "sections": [
    {
      "claim": "Frontier labs are training on >50% synthetic tokens.",
      "audience_framing": "For engineering leads at a mid-stage AI startup: this changes how you should staff your eval pipeline in Q3...",
      "supporting_evidence_refs": ["dev-user/p1/photos/abc.jpg", "https://recap.example.com"],
      "open_questions": ["What's the eval rebuild timeline at your org?"]
    },
    ...
  ]
}
```

## How to invoke

The orchestrator calls:

```
execute_skill_script(
  skill_name="html-build",
  args_json="<the outline JSON serialized as a string>",
  output_relpath="dev-user/<project_id>/decks/<run_id>.html"
)
```

The host tool subprocess-runs `render.py` with the outline on stdin and
the absolute path of `output_relpath` (resolved against `CONFITT_VFS_ROOT`)
as its sole positional argument.

## Output

`render.py` writes the HTML to the specified path and prints a JSON
status line: `{"vfs_path": "<output_relpath>", "byte_size": <int>}`.
The orchestrator's final reply to the user should reference this path
so the API can construct a viewer URL.

## Style decisions (locked)

- Single-file: all CSS inline; no external assets except slide-image
  refs that point at `/api/projects/.../artifacts/...`
- Dark theme matching the chat UI (zinc-950 background, zinc-100 text)
- Max-width 720px center column
- Print-friendly via `@media print` so users can ⌘P to PDF
- No JavaScript — the deck is pure semantic HTML so screen readers and
  archival snapshots work
