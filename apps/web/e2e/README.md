# Playwright E2E suite

Full-stack smoke tests for the Phase 1 (extraction) loop:

- project creation form
- image upload + thumbnail rendering + delete
- single-image Claude vision analysis (real API call)
- analysis edit + redo with hint (real API call)

The suite hits **real Claude vision** per the project decision. Expect
**~$0.05–0.10 per full run** and **~60–90s wall clock**. Use sparingly
on iteration; CI should run this only on PRs that touch the extraction
path or as a nightly.

## Prerequisites

Three services must be up before `pnpm test:e2e`. None are auto-started
by Playwright.

```bash
# 1. Postgres (one-time per machine, persists)
docker-compose up -d

# 2. FastAPI on :8000
cd apps/api && uv run uvicorn confitt_api.main:app --reload \
  --host 127.0.0.1 --port 8000

# 3. Next.js on :3000
pnpm --filter web dev
```

`apps/api/.env` must contain a working `ANTHROPIC_API_KEY` — without it,
the `/redo` and `/artifacts/{id}/analyze` endpoints return 500.

## Running

From the workspace root:

```bash
pnpm --filter web test:e2e                       # all specs
pnpm --filter web test:e2e project-creation       # one spec
pnpm --filter web test:e2e --ui                   # debugger / step-through
```

The HTML report lands at `apps/web/e2e/playwright-report/`. Open
`index.html` after a run to inspect failures with full traces +
screenshots.

## Fixtures

Five synthetic JPEGs live in `fixtures/images/` — title slide, bullet
slide, chart slide, diagram slide, speaker photo. They're committed so
the suite works on a fresh clone; regenerate with PIL via:

```bash
uv run python apps/web/e2e/fixtures/generate.py
```

The fixtures total ~55 KB. They're synthetic so we don't ship real
attendee/speaker likenesses, and the chart/diagram have unmistakable
visual structure Claude reliably reads.

## What's tested vs. what's NOT

✅ Tested:

- Project create → API + UI persist
- Multi-file upload → all artifacts appear, server-side and in the UI
- Thumbnail rendering via `/artifacts/{id}/content`
- Delete artifact → DB + VFS cleanup, UI updates
- `POST /artifacts/{id}/analyze` → real Claude vision call, row inserts
- Multimodal field shape (raw_text, layout, visual_summary, chart_or_diagram
  on the chart fixture)
- PATCH edit → new row created, old superseded, user_notes carried
- POST redo with hint → attempt counter advances, hint persisted
- `listImageAnalyses` returns only non-superseded rows

❌ Not yet covered (defer until Phase 2/3 ship):

- Full agent run via langgraph dev (extraction-agent dispatch)
- External search (Phase 2)
- Theme discovery, evidence checker, insight synthesizer (Phase 3)
- HITL interrupt flow (propose_themes)
- Deck render + download
- YouTube ingest (requires real yt-dlp download, slow)
- Scoring page (Phase 3 scope)

## Troubleshooting

| Symptom                                        | Likely fix                                                                                                                                                                                                    |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `FastAPI unreachable at http://localhost:8000` | Restart uvicorn; check `tail /tmp/confitt-logs/api.log`                                                                                                                                                       |
| `Next.js unreachable at http://localhost:3000` | Restart `pnpm --filter web dev`; check `tail /tmp/confitt-logs/web.log`                                                                                                                                       |
| Test hangs on extraction-flow                  | Anthropic rate limit or model 5xx — re-run after a minute, or check `/tmp/confitt-logs/api.log` for stack traces                                                                                              |
| `JSONDecodeError` from Claude                  | Vision sometimes returns prose; the API strips fences but a malformed response will surface here. Re-run; if persistent, the prompt drifted and `apps/api/src/confitt_api/image_analysis.py` needs tightening |
| Stale test projects pile up in DB              | Tests use unique names + cascade-delete on teardown; if a test crashed mid-run, manually `docker exec confitt-postgres psql -U confitt -d confitt -c "DELETE FROM projects WHERE name LIKE 'playwright-%';"`  |

## Cost discipline

If you're iterating on the suite, set `WORKERS=1 ANTHROPIC_API_KEY=`
to short-circuit the Claude calls (they'll fail with 500, but the
non-Claude specs still validate). Or comment out the extraction +
edit-redo specs while iterating on the cheaper ones.
