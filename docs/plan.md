# Confitt — Conference Synthesis Agentic Platform

## Context

Confitt turns an attendee's raw conference artifacts (slide photos, voice memos, written notes) plus external coverage into an audience-tailored deck organized around 2–3 insights — not a chronological recap. The product is a web app where a user logs in, uploads media + reference links for a conference they attended, and converses with an agent that asks clarifying questions and proposes themes as it works. When the agent needs input and the user is away, it notifies them by email so they can return and respond.

This plan establishes the monorepo, the agentic core (LangChain `deepagents`), the AWS landing zone, and a thin v1 of the product spine: ingest → external context → theme discovery → deck draft. The `vkadel1111/conference-assistant` repo is a green field; all scaffolding is created on branch `claude/confitt-agentic-platform-BjFkF`.

## Decisions (locked in this round)

| Area | Choice |
|---|---|
| Repo | Monorepo, Nx workspace, branch `claude/confitt-agentic-platform-BjFkF` |
| Frontend | Next.js (App Router) + TypeScript — chosen as lowest-maintenance React option in 2026 (large community, first-class WorkOS AuthKit support, defaults handle SSR/routing/data fetching) |
| API | FastAPI (Python 3.13) |
| Agent runtime | LangChain `deepagents` (**v0.6+**) on **LangGraph Cloud Plus** (managed, Stage 1). Self-hosted path retained in Terraform (`compute/langgraph_self_hosted/`) and activated only when an enterprise customer demands single-tenant deployment (Stage 3). Rationale: solo-engineer leverage — managed buys back 5–10 ops hours/month and gives LangGraph Studio for free, which is the primary tool for diagnosing bad-deck runs without tailing CloudWatch. |
| Agent capabilities | **Sub-agents** (dynamic dispatch) + **Skills** (`SkillsMiddleware` progressive disclosure) + **CodeInterpreterMiddleware** (in-process QuickJS runtime, v0.6) + **Sandboxes** (Modal, for heavy/Python execution) + **virtual filesystem** with pluggable backend |
| Checkpointer | **DeltaChannel** (v0.6) for 10–100× smaller checkpoint storage on long agent runs |
| Streaming | **Typed stream projections** (v0.6): messages / tool-calls / sub-agents / custom events as separate channels |
| Sandbox provider | **Modal** (gVisor isolation, GPU optional for OCR post-processing); fallback abstraction so we can switch to Daytona or LangSmith microVM sandboxes |
| Observability | **OpenTelemetry** end-to-end; sinks: **LangSmith** (agent traces, eval, replay), **Grafana Cloud** (Tempo/Mimir/Loki — ops single pane), **CloudWatch** (AWS-native + alarm source), **Sentry** (frontend + Python exceptions). PII redacted at the collector by default. See **Distributed observability layer** section for the full topology. |
| Sandbox topology | Agent runs on LangGraph Cloud; sandbox invoked as a **remote tool** (recommended pattern — credentials stay outside the sandbox). LangGraph Cloud's outbound webhook signs every callback into our FastAPI with HMAC-SHA256 (see Security model). |
| LLM | Provider-abstracted: Bedrock + direct Anthropic API + OpenAI behind one `LLMProvider` interface |
| Harness profiles | v0.6 per-model tuning; default profile is Claude (Bedrock or Anthropic). **OpenAI** profile available for sub-agents where GPT does the job cheaper or with better tool-calling latency (e.g. `evidence-checker-agent`, schema-tight `session-summarizer-agent`). Open-weight profiles (Kimi K2.6 / DeepSeek V4 / GLM 5.1) available behind a feature flag, not on the v1 critical path |
| Search providers | **Tavily** (default, lateral keyword/topical search), **Exa** (adjacent / semantic similarity — sub-agent-pinned for `theme-discovery-agent` and `external-search-agent`), **Jina Reader** (URL → clean markdown extraction behind `fetch_url`). Brave Search registered as a flag-flippable fallback and year-2 cost-optimization candidate. Specialized free sources (Reddit, OpenAlex/Semantic Scholar, arXiv, YouTube Data API) wired in per-sub-agent as use cases land. All access goes through a `SearchProvider` abstraction with a 24h query cache and per-org daily quota. |
| Database | Postgres on Aurora (start with provisioned, can shift to Serverless v2 later); `pgvector` for embeddings |
| Object storage | S3 (uploads, generated decks, intermediate artifacts) keyed **`{user_id}/{project_id}/`** so the agent can recall a user's previous projects, preferences, and saved templates across runs; per-project KMS-encrypted prefixes within the user's namespace |
| Long-term memory | **Per-user memory store** (Postgres + pgvector) surfaced to the agent via `memory_read` / `memory_write` host tools. Stores user preferences (design style, default audience, common acronyms), reusable templates, prior-project summaries (compressed), and explicit user-stated preferences captured during chat. Memories are scoped to `user_id` and namespaced (`preferences`, `templates`, `prior_projects`). |
| OCR | Amazon Textract |
| Transcription | Amazon Transcribe |
| Auth | WorkOS AuthKit (hosted) |
| Transactional email | **Resend** (primary) for all user-facing email (interrupt notifications, deck-ready, share invitations). Amazon SES retained only as a deliverability fallback if Resend's deliverability ever regresses on a critical send. Rationale: solo-engineer leverage — Resend's DX, domain verification, and React Email templates save weeks of setup; SES bounce/complaint plumbing is a non-product engineering tax. |
| Product analytics | **PostHog** (self-managed cloud) — captures the behavioral instrumentation required for the data flywheel (see "Data flywheel" section). Day-one instrumentation; backfilling is impossible. |
| Error tracking | **Sentry** for frontend JS + Python uncaught exceptions. |
| Billing | **Stripe** — deferred to Stage 2 but `organizations` schema accommodates `stripe_customer_id` and `stripe_subscription_id` columns from day one to avoid a painful retro-migration. |
| Issue tracking & PM | **Linear** (external to repo; mentioned here so contributors know where work lives). |
| Notifications (other) | SMS deferred indefinitely. |
| IaC | Terraform |
| SMS | Skip for v1 |

## Open items (flag, don't block)

- **Domain `confitt.com`** — I can't check registry availability without web access. Flag for user to verify on a registrar. Variants to consider if unavailable: `confitt.ai`, `confitt.app`, `getconfitt.com`, `useconfitt.com`.
- WorkOS org/project + API key provisioning (out-of-band).
- AWS account + Route53 hosted zone setup (out-of-band).
- **LangGraph Cloud Plus** API key + workspace provisioning (out-of-band). Self-hosted license tokens deferred to Stage 3.
- **Resend** domain verification (DKIM/SPF/DMARC records on `confitt.<tld>`); reserve dedicated sending domain for transactional vs. marketing.
- **PostHog** project + API key (cloud-hosted; EU region if any EU enterprise prospects).
- **Tavily** + **Exa** + **Jina** API keys (Stage 1); **Brave Search** API key reserved for the fallback flag (used in failure-injection tests Phase 0, real fallback role from Stage 2). Reddit / OpenAlex / arXiv keys (or none, if free-tier) provisioned per-sub-agent when those sub-agents go live.
- **Stripe** account creation deferred until pricing model lands; webhook endpoint reserved at `/webhooks/stripe`.
- **TOS / privacy policy clause** authorizing training on aggregated, anonymized usage patterns (not customer content). This is what makes the data-flywheel moat legal; ship before any user logs in.

---

## Architecture overview

```
┌────────────────────────────────────────────────────────────────┐
│                        Browser (Next.js)                       │
│   - WorkOS AuthKit (login, session cookie)                     │
│   - Upload UI, conversation UI (streaming), deck preview       │
│   - PostHog SDK (behavioral instrumentation, day one)          │
└─────────────┬────────────────────────────────┬─────────────────┘
              │ HTTPS (CloudFront + ALB)        │ SSE / WebSocket
              ▼                                  ▼
┌──────────────────────────┐         ┌────────────────────────────┐
│  FastAPI (ECS Fargate)   │         │  LangGraph Cloud Plus       │
│  - Auth (WorkOS verify)  │◀───────▶│  (managed; Stage 1)         │
│  - REST: projects, files │  HMAC   │   - confitt deep agent     │
│  - Presigned S3 URLs     │ webhook │   - sub-agents per stage   │
│  - Notification fanout   │         │   - interrupts (HITL)      │
│  - Feedback events       │         │   - LangGraph Studio UI    │
└──────┬───────────────────┘         └────────┬───────────────────┘
       │                                      │
       ▼                                      ▼
┌──────────────┐  ┌──────────┐  ┌────────────────────────────┐
│ Aurora (PG)  │  │  S3      │  │  AWS managed services       │
│ + pgvector   │  │ artifacts│  │  Textract, Transcribe,      │
└──────────────┘  └──────────┘  │  Bedrock                    │
                                 └────────────────────────────┘
       │
       ▼
┌──────────────────────────────────────────────────────────────┐
│  Third-party SaaS (buy, don't build)                          │
│  Resend (email) · PostHog (analytics) · Sentry (errors)       │
│  WorkOS (auth) · LangSmith (agent traces) · Grafana Cloud     │
│  Modal (sandbox compute) · Stripe (billing, Stage 2)          │
└──────────────────────────────────────────────────────────────┘
```

The FastAPI service is the **stateful frontdoor**: auth, persistence, file I/O, notification triggers, feedback-event capture. The agent runs on **LangGraph Cloud Plus** (Stage 1) and is invoked via its SDK; runs persist there (no self-managed Postgres + Redis for agent state). Long-running runs use interrupts — when the agent needs user input, the run pauses; LangGraph Cloud calls our `/webhooks/langgraph` (HMAC-signed) and FastAPI sends the user an email via **Resend** if they're not actively in-session. A self-hosted LangGraph Platform module remains in Terraform (`compute/langgraph_self_hosted/`) for the Stage 3 single-tenant-enterprise path; it is not deployed in Stage 1.

### Agent harness capabilities (deepagents v0.6+)

The agent uses five deepagents capabilities together (see "Component plans → Agent" for the full breakdown):

1. **Sub-agents (`subagents=[...]` dispatch).** The orchestrator dispatches specialist sub-agents that run in their own context window with a bounded tool whitelist and an optional pinned harness profile.
2. **Skills (`SkillsMiddleware` progressive disclosure).** Pipeline knowledge and helper scripts are packaged as `SKILL.md` files. Only frontmatter (~100 tokens each) is loaded at startup; full bodies load on demand.
3. **CodeInterpreterMiddleware (in-process QuickJS).** First-choice for cheap programmatic tool composition; no network or filesystem access.
4. **Virtual filesystem backend.** Backend is **S3 with a per-user-then-project key prefix** (`s3://confitt-agent-vfs/{user_id}/{project_id}/`) so the VFS is durable across runs and the user's own prior projects are naturally co-located. Large tool outputs auto-spill to the VFS as pointers.
5. **Sandboxes (remote tool).** Modal-backed; one sandbox per agent run; mounts the per-user-project S3 prefix via short-lived STS creds. The sandbox `agent-execute` egress profile only reaches the S3 VPC endpoint and the LangGraph callback.

Plus two product-level capabilities that ride on top of the harness:

6. **Long-term per-user memory store.** Postgres + pgvector, host-tool surfaced as `memory_read` / `memory_write`. Namespaces: `preferences`, `templates`, `prior_projects`, `design_feedback`. Always scoped to the authenticated user.
7. **Typed stream projections + DeltaChannel checkpointing (v0.6).** The SSE endpoint exposes typed channels (messages / tool_calls / subagent_events / custom); DeltaChannel keeps long-run checkpoints small.

---

## Monorepo layout

```
conference-assistant/                  (Nx workspace root)
├── nx.json
├── package.json                       (pnpm workspaces)
├── pyproject.toml                     (uv workspace for Python apps)
├── tsconfig.base.json
├── apps/
│   ├── web/                           Next.js 15 (App Router) + TS
│   ├── api/                           FastAPI + SQLAlchemy + Alembic
│   └── agent/                         deepagents orchestrator + sub-agents + skills
│       ├── src/confitt_agent/
│       │   ├── graph.py               main orchestrator (create_deep_agent)
│       │   ├── llm/provider.py
│       │   ├── vfs/s3_backend.py
│       │   ├── sandbox/modal_backend.py
│       │   ├── tools/                 host-side tools + capability-gated router
│       │   ├── subagents/             dynamically dispatched specialists
│       │   │   ├── ocr.py
│       │   │   ├── transcribe.py
│       │   │   ├── session_summarizer.py
│       │   │   ├── external_search.py
│       │   │   ├── influencer_finder.py
│       │   │   ├── theme_discovery.py
│       │   │   ├── evidence_checker.py
│       │   │   ├── insight_synthesizer.py
│       │   │   ├── deck_composer.py
│       │   │   ├── design.py
│       │   │   ├── template_ingest.py
│       │   │   ├── asset_matcher.py
│       │   │   └── deck_export.py
│       │   └── memory/                long-term per-user memory store client
│       │       └── store.py
│       └── skills/                    SKILL.md packages (progressive disclosure)
│           ├── ocr-cleanup/
│           ├── audio-segmentation/
│           ├── session-summary/
│           ├── audience-tailoring/
│           ├── slide-grammar/
│           ├── cluster-claims/
│           ├── image-match/
│           ├── pptx-build/
│           ├── html-build/
│           ├── template-from-upload/
│           ├── design/                visual-style profiles (seeded from VoltAgent/awesome-design-md)
│           │   ├── voltagent-import.md
│           │   ├── minimal-executive/
│           │   ├── data-dense-analyst/
│           │   ├── editorial-narrative/
│           │   └── (additional profiles imported from VoltAgent)
│           └── source-allowlist/
├── packages/
│   ├── shared-types/                  TS types generated from Pydantic
│   ├── ui/                            Shared React components
│   └── eslint-config/
├── infra/
│   └── terraform/
│       ├── envs/{dev,prod}/
│       └── modules/{network,data,compute,frontend,observability}/
├── .github/workflows/                 CI: typecheck, lint, unit tests, tf plan
├── README.md
└── docs/architecture.md
```

Nx is set up with `@nx/next`, `@nx/js`, and `@nx/python` plugins. Python apps use `uv` for dependency management; Nx orchestrates `pnpm` for TS and `uv`/`pytest` for Python via custom executors.

---

## Build-vs-buy posture

Solo-engineer-with-AI-assistance leverage is ~1.5–2× on greenfield product code, but collapses on platform engineering (auth, billing, distributed-system ops, deployment plumbing). Year-1 stance: **buy anything an enterprise buyer will check off a list** (SSO, audit logs, MFA, billing, deliverability, error tracking, agent state persistence). Engineering time is spent on the **product wedge** — the things competitors don't have.

| Concern | Decision | Vendor | Why we buy | Year-2+ revisit? |
|---|---|---|---|---|
| Auth + SSO | buy | WorkOS AuthKit | Enterprise SSO connectors take months to build right; WorkOS is free up to 1M MAU. | Never. |
| Agent state + checkpointing | buy | **LangGraph Cloud Plus** | DeltaChannel, run persistence, Studio UI, interrupt plumbing — all prebuilt. Self-hosting LangGraph Platform is operating a distributed system: PG + Redis + worker pool + version migrations. ~5–10 ops hr/mo recovered. | Stage 3 only, when a single-tenant enterprise customer demands it. Self-hosted module stays in Terraform as a known-working path. |
| Agent observability | buy | LangSmith | Run-level UX, prompt versioning, eval harness, replay. Tempo can't show a sub-agent dispatch tree. | At significant scale, consider Tempo + custom UI — see cost-reduction roadmap. |
| Ops observability | buy | Grafana Cloud (Tempo/Mimir/Loki) | Free tier covers our volume; self-hosting LGTM is 1–2 weeks plus ongoing care. | Self-host inside VPC if data sovereignty requires (Stage 3 enterprise) — Terraform already supports this path. |
| Error tracking | buy | Sentry | Almost never worth self-hosting; release tracking + source maps + grouping are excellent. | Never. |
| Behavioral analytics | buy | PostHog (cloud) | **Day-one instrumentation is non-negotiable** — the data flywheel is our strongest long-term moat (see "Data flywheel" section); backfilling is impossible. | Self-host PostHog if EU-data-residency forces it. |
| Transactional email | buy | Resend (primary) | Deliverability + React Email templates + DX. SES retained as fallback only. | Year-2 high-volume marketing email could move to SES for cost; transactional stays on Resend. |
| Sandbox compute | buy | Modal | Per-second billing, gVisor isolation, GPU optional. Building our own Firecracker pool is a quarter of work for marginal savings. | Year-2+ at significant volume — see cost-reduction roadmap. |
| Background jobs (if needed beyond LangGraph) | buy | Inngest or Trigger.dev | Skip building Celery/SQS plumbing. | Reconsider once we have a dedicated platform engineer. |
| Billing | buy (Stage 2) | Stripe | Universal. Schema accommodates `stripe_customer_id` / `stripe_subscription_id` from day one. | Never. |
| Issue tracking | buy | Linear | Standard. | Never. |
| Domain registrar / DNS | buy | Route53 (or Cloudflare) | Standard. | Never. |
| OCR | buy (Stage 1) | Amazon Textract | Pay-per-page, no infra. | Stage 2+ — Tesseract or commercial-OSS OCR for cost; see cost-reduction roadmap. |
| Transcription | buy (Stage 1) | Amazon Transcribe | Pay-per-minute, no infra. | Stage 2+ — self-hosted Whisper on Modal is ~10× cheaper at scale; **biggest per-user cost line**, top of cost-reduction roadmap. |
| LLM | buy | Bedrock + Anthropic + OpenAI (abstracted) | `LLMProvider` interface lets us swap per sub-agent. | Continually optimized via harness profiles and cheaper sub-agent models. |
| Search (lateral) | buy | Tavily (primary), Brave (fallback) | Agent-optimized DX; building a search index over the web is not a startup's job. | Year-2 — swap Brave to primary if pricing/quality math flips (cost-reduction roadmap #10). |
| Search (adjacent / semantic) | buy | Exa | Neural similarity search — no good DIY path. | Keep. |
| URL → clean text | buy + build | Jina Reader (default), Trafilatura (local fallback) | Jina handles JS-heavy sites cheaply; Trafilatura is free for static HTML and provides a no-network test path. | Keep. |
| Specialized search (academic / community / video) | buy (free tiers) | OpenAlex, arXiv, Reddit, YouTube Data API | All free or near-free; structured data beats scraping. | Keep. |
| Visual style library | **build** | — | Imported from `VoltAgent/awesome-design-md` at Phase 0; styles become the product's visible differentiator. | — |
| Insight-first deck workflow | **build** | — | This is the wedge. Nothing to buy. | — |
| Cross-project memory + conference corpus | **build** | — | This is the data moat. Nothing to buy. | — |
| Resumable-agent + email-handoff UX | **build** | (on LangGraph Cloud) | This is the second wedge feature. LangGraph Cloud provides the persistence primitive; the UX is ours. | — |
| Evidence-linking (claim → photo / transcript timestamp / article) | **build** | — | The trust-builder for enterprise. The "but NotebookLM is free" objection dies here. | — |

**The hierarchy:** product wedge (insight-first decks, resumable-agent UX, evidence linking, data flywheel) is where engineering hours land. Everything else is a credit-card line item until it stops being one.

A dedicated **`docs/cost-reduction-roadmap.md`** captures the year-2+ in-housing candidates with trigger conditions, savings estimates, and engineering-cost estimates — so future-us doesn't re-derive when to flip each switch.

---

## Deployment tiers

Three discrete stages, each with its own stack. Don't skip a tier — each one
proves a different thing before the next is worth building.

### Tier 0: local-only (current)

The author's laptop runs everything. `docker-compose` brings up Postgres +
pgvector; `uv run uvicorn` runs the FastAPI; `uv run langgraph dev` runs the
agent; `pnpm --filter web dev` runs Next.js. VFS is the local filesystem.
Hardcoded `user_id = "dev-user"`.

This is what `docs/prototype-scope.md` is sized to. It answers: **does the
agent extract insightful themes from a real conference corpus?** Until this is
demonstrably true on at least one full conference and one external reviewer
could plausibly say "yes, these themes are insightful," we don't deploy.

### Tier 1: prelaunch shared (next, before production)

The point of this tier is to get **per-reviewer attribution + multi-author
would-use signal**, which is what `docs/prototype-scope.md` § "Why we are not
optimizing Cohen's κ" hinges on. The tier should be reachable in ~3-5 days of
focused work once the Phase 2/3 backend lands.

| Layer | Choice | Why |
|---|---|---|
| Frontend | **Vercel free tier** (Hobby) — connect repo, auto-deploy on push to `main`. Custom domain optional. | Free for prototype review traffic. Next.js native. No DX friction. |
| Backend (FastAPI + LangGraph) | **Railway** ($5-20/mo) with a Dockerfile that runs both `uvicorn` and `langgraph dev` under a process manager (or systemd in container). Persistent disk for the VFS. | Cheapest hosting that supports an always-running process for langgraph and disk persistence. Single deploy unit keeps the operational surface tiny. |
| Postgres + pgvector | **Neon** free tier (0.5 GB) OR **Railway plugin**. Either works; Neon has nicer DX. | Free for the data size we'll see in closed beta; pgvector supported on both. |
| Auth | **WorkOS** — magic-link or single social provider for reviewers. Free tier covers <1M MAU. | Already named in this doc for production. Closed-beta reviewers + audit-log story comes "for free." |
| Object storage (VFS) | Railway persistent disk for tier 1; defer S3 to tier 2. | Avoids the VFS interface swap before we even know if the agent is useful. The `LocalVfsBackend` interface is designed for the eventual swap, but it's not on the critical path here. |
| Observability | **LangSmith** (already wired) + **Sentry** free tier for frontend + Python exceptions. PostHog deferred to tier 2. | Two services, both free, cover the prelaunch debug surface. |
| Per-reviewer attribution | `user_id` from WorkOS session replaces the hardcoded `'dev-user'` in `projects.user_id`, `agent_runs.created_by` (new column), `quality_labels.source` (currently `expert:vir` — becomes `expert:<workos_user_id>`), and VFS prefix (`{user_id}/{project_id}/`). | The single biggest signal multiplier for the prototype is multi-author scoring. Build attribution as soon as auth exists. |
| Spending caps | Anthropic dashboard hard limit (suggested $50/mo absolute panic limit). | One bad prompt loop from a reviewer can spend more than the rest of the month combined. |

This is intentionally **not the production tier**. The intent is the smallest
defensible shared deployment that lets reviewers exercise the agent themselves
and produces real per-reviewer would-use-rate data.

The tier-1 stack is **disposable** — when production AWS lands (tier 2), the
WorkOS integration carries forward, the schema and code carry forward, but
Vercel + Railway are wholesale replaced. Don't over-invest in tier-1 polish.

### Tier 2: production North Star

The full AWS landing zone described in the rest of this document: Aurora,
LangGraph Cloud Plus, S3 prefix-scoped VFS with STS scoping + KMS, OTel
end-to-end to Grafana Cloud, WorkOS SSO with audit logs, Sentry +
CloudWatch, Modal sandbox, etc. This is what the codebase's *shape* targets;
tier 1 is a deliberate shortcut while the wedge is being validated.

---

## Component plans

### 1. Frontend — `apps/web`

- Next.js 15 App Router, TS, Tailwind, shadcn/ui.
- **Auth**: `@workos-inc/authkit-nextjs` — middleware-based session, no custom auth code.
- **Pages**:
  - `/login` — WorkOS-hosted
  - `/dashboard` — list of conference projects
  - `/projects/[id]/upload` — drag-drop S3 multipart upload via presigned URLs (`react-dropzone`); separate "use as template" affordance for uploaded `.pptx`/`.pdf`
  - `/projects/[id]/links` — paste recap blog URLs, tweet URLs, official links
  - `/projects/[id]/chat` — conversation UI streaming from the agent (SSE); supports inline "approve theme", "see evidence", **"choose design style" (renders 2–3 HTML mini-previews inline)**, and "save preference" cards
  - `/projects/[id]/deck` — deck preview + export (`.html` and/or `.pptx`)
  - `/settings/design` — manage saved templates + visual-style preferences (Phase 4)
  - `/settings/notifications` — email opt-in for HITL pings
- State: React Server Components for reads; React Query for mutations and streamed conversation state.
- Notification UX: when the agent emits an interrupt, the UI shows the question inline; if the tab is closed/idle > N min, the API triggers an SES email with a deep link back to the chat.

### 2. API — `apps/api`

- FastAPI, Python 3.12, SQLAlchemy 2 async, Alembic, Pydantic v2.
- Routes:
  - `POST /projects` create conference project
  - `POST /projects/{id}/uploads/presign` issue S3 presigned PUT
  - `POST /projects/{id}/links` register reference URLs
  - `POST /projects/{id}/runs` start an agent run (calls LangGraph Cloud via its SDK; receives a Cloud `run_id`/`thread_id`)
  - `GET /projects/{id}/runs/{run_id}/events` SSE stream proxied from LangGraph Cloud — re-emits typed channels (`messages`, `tool_calls`, `subagent_events`, `custom`) and adds a `feedback_capture` channel that mirrors UI-side events for replay
  - `POST /projects/{id}/runs/{run_id}/resume` resume an interrupted run with user input (proxied to LangGraph Cloud)
  - `POST /webhooks/langgraph` interrupt + completion webhooks from LangGraph Cloud → notification fanout (HMAC-SHA256 verified, ts/nonce-replay-protected — see Security model)
  - `POST /feedback_events` UI-side data-flywheel event capture (validated, written to `feedback_events`, forwarded to PostHog)
  - `POST /webhooks/stripe` (Stage 2) Stripe subscription lifecycle
- Auth: validate WorkOS session cookie on every request, attach `user_id`/`org_id` to request scope.
- Notification service: small module that decides "email vs in-app" based on presence (last-seen heartbeat from the chat page) and sends via **Resend** (templates authored in React Email under `apps/api/src/confitt_api/email/templates/`). SES is wired as a fallback transport behind a feature flag — never the default.
- Feedback-event capture: thin `POST /feedback_events` endpoint validates the event schema, writes to the `feedback_events` table inside the request transaction, and fans out a sanitized copy to PostHog's server SDK. This is the same write path the agent's `feedback_emit` host tool ultimately uses — UI events and agent events land in the same store.

### 3. Agent — `apps/agent`

Built with `deepagents` **v0.6+** (`from deepagents import create_deep_agent`). The architecture combines **four orthogonal capabilities** from the v0.6 harness:

1. **Sub-agents** — the orchestrator dynamically dispatches specialized agent instances (each with its own LLM context window, system prompt, bounded tool set, and an optional pinned model via v0.6 **harness profile**) for narrow tasks. Sub-agents run in their own conversation, return structured results to the parent, and can run in parallel. This is the deepagents `subagents=[...]` mechanism — the "task" tool dispatch pattern. It keeps the main loop's context small and lets us tune each specialist independently.
2. **Skills** — `SKILL.md` packages loaded via `SkillsMiddleware` (progressive disclosure). Skills carry reusable knowledge and helper scripts; they are *invoked from inside* the orchestrator or any sub-agent that needs them. A skill is "how to do X"; a sub-agent is "go do X and come back with a result."
3. **CodeInterpreterMiddleware (v0.6)** — in-process **QuickJS** runtime for cheap programmatic tool composition: schema validation, small data transforms, JSON munging, deterministic merges of sub-agent outputs. Runs in the same process as the orchestrator with no network access and no filesystem access — used as the **first** option for code; we only escalate to the sandbox when the work needs Python, native libs, or persistent files.
4. **Sandbox (Modal)** — remote execution for heavy/Python code (clustering, image matching, `python-pptx` deck rendering), with the per-tenant S3 VFS mounted in.

**Two-tier code execution policy:**

| Need | Tier | Why |
|---|---|---|
| Sum a column, filter a list, validate against a schema, dedupe URLs, JSON merge | **CodeInterpreter** (QuickJS) | Microsecond cost, no provisioning, no exfil surface (no network) |
| Run scikit-learn clustering, CLIP image-text matching, `python-pptx` rendering, WeasyPrint, ffmpeg | **Modal sandbox** | Needs Python + native deps + S3 VFS |

The router (see `apps/agent/src/confitt_agent/tools/router.py`) prefers QuickJS by default; sandboxes are escalated to explicitly when a sub-agent declares it needs Python.

**v0.6 streaming + checkpointing:**

- **Typed stream projections** simplify the `/runs/{run_id}/events` SSE endpoint: the frontend subscribes separately to `messages`, `tool_calls`, `subagent_events`, and `custom` channels, rather than parsing one merged stream. The Confitt UI uses `subagent_events` to render dispatch/progress/completion of each specialist as a distinct visual state.
- **DeltaChannel** is configured as the checkpointer for LangGraph Cloud — keeps run snapshots small as conversations grow (10–100× reduction reported by LangChain). Critical because each run accumulates session records, external notes, and theme candidates in state, and Cloud bills against checkpoint storage.

#### Sub-agent dispatch (the `task*` tool family)

Sub-agent dispatch is exposed to the orchestrator (and to any sub-agent that's been granted the capability) **as a first-class tool family**, not as runtime magic. The LLM decides to call `task(name=…, input=…)` the same way it decides to call any other tool — and tool-call gating, OTel tracing, and capability checks all apply uniformly.

**Two execution modes** because sub-agent work is heterogeneous: some sub-agents are short and the orchestrator needs the result before it can make its next decision; others are minutes-long and the orchestrator should keep working in parallel.

| Tool | Mode | Returns | Blocks the orchestrator turn? |
|---|---|---|---|
| `task(name, input)` | **sync** | full structured result | yes — same turn |
| `task_async(name, input)` | **async** | `{task_id, status:"running", started_at}` | no — handle returned immediately |
| `task_status(task_id)` | — | `{status, progress?, partial?}` | no |
| `task_await(task_id, timeout_s?)` | — | full result or `{status:"timeout"}` | yes, until result or timeout |
| `task_cancel(task_id)` | — | `{status:"cancelled"}` | no |

The orchestrator can mix freely: dispatch three async sub-agents, do some inline reasoning, call a sync one, then `task_await` the asyncs. Async sub-agents that complete while the orchestrator is mid-turn surface via an `<async_result task_id=…>` inbox event the orchestrator picks up on its next turn — no polling loop required.

**Sync vs async classification (per sub-agent):**

| Default mode | Sub-agents | Rationale |
|---|---|---|
| **sync** | `session-summarizer-agent`, `theme-discovery-agent`, `evidence-checker-agent`, `insight-synthesizer-agent`, `deck-composer-agent`, `design-agent` | Quick (seconds), result feeds the orchestrator's immediate next decision. |
| **async** | `ocr-agent`, `transcribe-agent`, `external-search-agent`, `influencer-finder-agent`, `template-ingest-agent`, `asset-matcher-agent`, `deck-export-agent` | Long-running (tens of seconds to minutes), I/O- or GPU-bound, parallelizable with other work. |

Each sub-agent declares its `execution_mode: Literal["sync", "async", "either"]` in its base class. Sub-agents marked `"either"` can be dispatched in either mode; the orchestrator's system prompt has a one-line rule ("prefer async unless you need the result this turn") to keep behavior predictable.

**Implementation:**
- Sync dispatch uses deepagents' built-in `task` tool (`subagents=[...]` registry).
- Async dispatch spawns a **child LangGraph run** with its own `thread_id`, parented by the orchestrator's `run_id`. The child's terminal state-write fires a callback into the parent's inbox via LangGraph's interrupt/webhook plumbing. This keeps async sub-agents fully checkpointable, resumable, and observable through the same LangSmith UI as the parent.
- A `subagents_router.py` host module owns dispatch, capability gating (the tool whitelist for the named sub-agent), tenant attribution propagation, and OTel `agent.subagent` span creation. Async dispatch creates a span with `span.kind=PRODUCER`; the async result event creates a `span.kind=CONSUMER` span linked back to it — so traces show the gap cleanly.
- **Cancellation propagation:** if the user cancels the parent run, all in-flight async children receive a cancel signal and clean up their sandbox/state.
- **Progress reporting:** async sub-agents emit `agent.subagent.progress` events (e.g. "OCR: 47/200 photos") through the v0.6 typed `subagent_events` SSE channel — the chat UI renders progress without the orchestrator having to relay it.

**Worked example:**
```python
# Orchestrator turn after artifacts are uploaded:
ocr_handle  = task_async("ocr-agent",          input={"photo_ids": new_photos})
tr_handle   = task_async("transcribe-agent",    input={"audio_ids": new_audio})
ext_handle  = task_async("external-search-agent", input={"conference": project.name})
inf_handle  = task_async("influencer-finder-agent", input={"conference": project.name})

# Do other work while those run:
prefs = memory_read("preferences")
prior = memory_read("prior_projects", query=project.name)

# When OCR + transcription are needed (next turn or later):
ocr_result = task_await(ocr_handle, timeout_s=900)
tr_result  = task_await(tr_handle,  timeout_s=900)

# Sync sub-agent — needs the immediate result:
session_records = task("session-summarizer-agent",
                       input={"ocr": ocr_result, "transcripts": tr_result})
```

**Sub-agent catalog**

Each sub-agent has: its own system prompt, a constrained tool whitelist, optional skill access, a declared execution mode, and a structured return type.

| Sub-agent | Mode | Trigger | Tools (whitelist) | Returns |
|---|---|---|---|---|
| `ocr-agent` | async | New photo artifacts present | `textract_extract`, VFS r/w, skill `ocr-cleanup` | `{photo_id: {raw_text, confidence, slide_title?, bullets[]}}` |
| `transcribe-agent` | async | New audio artifacts present | `transcribe_audio`, VFS r/w, skill `audio-segmentation` | `{audio_id: {segments: [{t_start, t_end, speaker?, text}]}}` |
| `session-summarizer-agent` | sync | Per session, after OCR + transcription | VFS read, `write_session_record`, skill `session-summary` | `SessionRecord` |
| `external-search-agent` | async | Conference name + dates known | `web_search` (Tavily lateral; Exa adjacent second-pass), `search_specialized` (OpenAlex/arXiv for academic confs), `fetch_url` (Jina extraction), VFS write, `conference_corpus_read` | `[{url, source_type, extract, themes_seen[], provider}]` |
| `influencer-finder-agent` | async | After conference identified | `web_search` (Tavily, filtered to social-domain allowlist), `search_specialized` (Reddit), `fetch_url` | `[{handle, platform, posts: [{url, text, engagement}]}]` |
| `theme-discovery-agent` | sync | After session records + external notes exist | VFS read, `execute` (skill `cluster-claims`), `web_search` (Exa for cross-conference adjacency), `conference_corpus_read` (priors first) | `[ThemeCandidate]` |
| `evidence-checker-agent` | sync | Before insight is finalized | VFS **read-only**, no write/network, `memory_read` (`preferences`, `prior_projects`) | `{insight_id: {grounded, gaps[], contradictions[]}}` |
| `insight-synthesizer-agent` | sync | After themes confirmed by user | VFS read, `write_insight`, skill `audience-tailoring` | `[Insight]` |
| `deck-composer-agent` | sync | After insights finalized | VFS read, `write_deck`, skill `slide-grammar` | `DeckOutline` |
| `design-agent` | sync | After deck outline exists; before any export | `memory_read`, VFS read, skills under `design/*`, `render_preview` | `DesignProposal {style_name, palette, typography, sample_slides_html[3], rationale}` |
| `asset-matcher-agent` | async | After deck outline + design confirmed | VFS read, `attach_asset`, skill `image-match` | `{slide_id: photo_id}` |
| `template-ingest-agent` | async | User uploaded a deck flagged "use as template" | `read_artifact`, `execute` (skill `template-from-upload`), `memory_write` (`templates`) | `Template` |
| `deck-export-agent` | async | After asset matching + design confirmed | `execute` (skill `pptx-build` and/or `html-build`) | `{pptx_s3_key?, html_s3_key?}` — ≥1 format always produced |

**Why sub-agents (not just skills):**
- **Context isolation:** OCR for 200 photos shouldn't fill the main loop's context with raw extraction noise. The sub-agent absorbs that and returns a tidy structured result.
- **Parallelism:** the orchestrator can dispatch `ocr-agent`, `transcribe-agent`, and `external-search-agent` concurrently — they have no data dependency on each other.
- **Tool minimization:** `evidence-checker-agent` runs with **no write or network tools**, so even if its input is poisoned by prompt injection, it can't act on it. This is the strongest defense for F11 (capability gating) on the read/audit path.
- **Independent prompts:** each specialist gets a tight, single-purpose system prompt — easier to evaluate, easier to swap models (e.g. `evidence-checker-agent` might run on a smaller, cheaper model).

Sub-agents themselves can dispatch deeper sub-agents (bounded by a max-depth config, default 2) — e.g. `external-search-agent` can spawn one `fetch-and-extract` worker per URL. Depth-2 dispatches are always `task` (sync) to keep the dispatch tree finite.

#### Skills (progressive disclosure of knowledge & helper scripts)

Skills are **callable from any agent** (orchestrator or sub-agent) and remain useful even though sub-agents now own most of the workflow. Layout: `apps/agent/skills/<skill_name>/SKILL.md` + optional `scripts/`, `references/`, `assets/`. Only frontmatter (~100 tokens each) is loaded into a system prompt at start; full body loads when triggered.

| Skill | Used by | Purpose |
|---|---|---|
| `ocr-cleanup` | `ocr-agent` | Heuristics for fixing common Textract errors on slide photos (bullet recovery, title detection) |
| `audio-segmentation` | `transcribe-agent` | Speaker-diarization heuristics, silence trimming |
| `session-summary` | `session-summarizer-agent` | Schema + few-shot examples for `SessionRecord` extraction |
| `audience-tailoring` | `insight-synthesizer-agent` | How to translate a claim for different audience profiles |
| `slide-grammar` | `deck-composer-agent` | House style: 2–3 insight structure, evidence appendix, "open questions" slide |
| `cluster-claims` | `theme-discovery-agent` | scikit-learn clustering script (runs in sandbox) |
| `image-match` | `asset-matcher-agent` | CLIP-based image-text similarity script (runs in sandbox) |
| `pptx-build`, `html-build` | `deck-export-agent` | Renderers for `.pptx` (`python-pptx`) and **self-contained `.html`** (single-file Reveal.js or similar, all assets inlined as base64) — sandboxed |
| `design/*` (skill family) | `design-agent` | One sub-skill per visual style profile. Each `SKILL.md` carries a `description` (e.g. "Use for executive C-suite, dense-text-heavy decks"), a palette, type scale, layout grammar, and a `render_preview.js` (QuickJS) that produces a 1-slide HTML mock. Seed set is portred from **VoltAgent/awesome-design-md** (`apps/agent/skills/design/voltagent-import.md` documents provenance + license). Users can add new profiles via uploaded templates (see `template-ingest-agent`). |
| `template-from-upload` | `template-ingest-agent` | Sandbox script that extracts palette, masters, slide layouts, and font scale from a user-uploaded `.pptx`/`.pdf` and emits a `Template` record into the user's `templates` memory namespace |
| `source-allowlist` (reference-only) | `external-search-agent`, `influencer-finder-agent` | Vetted recap-blog and social-platform domains |

Sub-agents don't load every skill at startup — `SkillsMiddleware` makes them visible by frontmatter and the agent picks the right one per turn.

#### Tools (host-side, exposed by FastAPI / Bedrock)

`textract_extract`, `transcribe_audio`, **search tools** (all backed by the `SearchProvider` abstraction — see "Search providers" subsection): `web_search(query, mode='lateral'|'adjacent', limit?, provider_hint?)` (provider chosen per sub-agent: Tavily for lateral, Exa for adjacent; allowlist + SSRF-hardened; 24h query cache), `fetch_url(url, extract='auto'|'jina'|'trafilatura'|'raw')` (pinned-DNS + IP-allowlist `safe_fetch` followed by configurable text extraction — Jina Reader by default, Trafilatura local fallback), `search_specialized(source, query)` (per-source: `reddit` / `openalex` / `arxiv` / `youtube`, wired in as needed), `read_artifact`, `write_session_record`, `write_theme_candidate`, `write_insight`, `write_deck`, `attach_asset`, `request_user_input` (interrupt), **sub-agent dispatch family**: `task` / `task_async` / `task_status` / `task_await` / `task_cancel`, `memory_read`, `memory_write` (per-user long-term memory; namespaced — `preferences`, `templates`, `prior_projects`, `design_feedback`), `render_preview` (renders a single-slide HTML mock in the sandbox, returns a signed URL the chat UI can embed inline), **data-flywheel tools**: `feedback_emit(event_type, payload)` (writes to `feedback_events` + PostHog) and `conference_corpus_read(conference_id, year?)` (returns anonymized priors — commonly-accepted themes, recurring speakers, recap-blog graph — for the orchestrator and `external-search-agent` / `theme-discovery-agent` to anchor against).

#### Sandbox `execute` tool

Provided by the Modal sandbox backend. Used by sub-agents whose skills involve code (`theme-discovery-agent`, `asset-matcher-agent`, `deck-export-agent`). Per-run sandbox lifecycle:

```
agent_run_start
  → POST /sandboxes (Modal) with run_id, project_id
  → mount s3://confitt-agent-vfs/{user_id}/{project_id}/ via short-lived STS (read/write scoped to that prefix)
  → mount skill scripts/ read-only
  → sub-agents call execute("python build_pptx.py …")
  → results written back to mounted prefix
agent_run_end (or 30 min idle, or 1 hr hard cap)
  → DELETE sandbox; filesystem snapshot discarded
```

One sandbox per **agent run** (shared across the run's sub-agents) — not one per sub-agent — to keep cost and provisioning latency manageable. Within the sandbox, each `execute` call is short-lived (subprocess), so sub-agents don't share Python interpreter state across calls. The sandbox **never** holds long-lived AWS, Anthropic, or WorkOS credentials. STS tokens are scoped to one S3 prefix and expire in 60 minutes.

#### Virtual filesystem backend

Custom `S3VfsBackend` implementing the deepagents backend protocol, keyed by `{user_id}/{project_id}/`. The VFS is the single source of truth for intermediate artifacts and is the **integration point between the orchestrator, sub-agents, sandbox, and skill scripts** — preventing cross-tenant data mixing by construction (no global tmp dirs, no shared `/workspace`). Sub-agents see the same VFS as the orchestrator, but their VFS-write tools are whitelisted per sub-agent (e.g. `evidence-checker-agent` cannot write at all).

#### Long-term memory & user preferences

A persistent, **per-user** memory store the agent can read on every run and write to when it learns something durable. Backed by Postgres (`user_memories` table) + pgvector for semantic recall.

Namespaces:
- `preferences` — explicit user-stated preferences ("I prefer minimal decks", "audience is usually engineering leads", glossary entries, default audience profile).
- `templates` — saved design templates, either chosen from the `design/*` skill family or extracted from a user-uploaded deck by `template-ingest-agent`.
- `prior_projects` — compressed summaries of past projects (themes, audience, deck-style choice, final feedback) for "do something like the last one" continuity.
- `design_feedback` — explicit accept/reject signals on `DesignProposal` previews, fed back into future `design-agent` runs.

Tools: `memory_read(namespace, query?)` (semantic search if `query`, else list) and `memory_write(namespace, key, value, ttl?)`. Both are scoped to the authenticated `user_id` at the host level — sub-agents cannot pass a `user_id` argument and cannot read other users' memories. The `evidence-checker-agent` does **not** get `memory_write`; it gets `memory_read` only against `preferences` and `prior_projects` so it can sanity-check insights against user context without contaminating memory.

Cross-project recall flow: when a new project starts, the orchestrator's opening turn calls `memory_read("preferences")` + `memory_read("prior_projects", query=<conference theme>)` so it can greet the user with context ("Want a deck like the ICML one you made for the engineering audience?") instead of starting blank.

Memory writes are interrupt-mediated: the agent proposes "I'll save *<preference>* to your profile" and the user confirms via the same interrupt UI as theme approval.

#### Design specialist (`design-agent`) and preview-before-commit

Decks must look good. The `design-agent` runs **after** the deck outline exists but **before** any export, and it always offers the user a choice before committing:

1. Reads `memory_read("preferences")` + `memory_read("templates")` for prior style choices and saved templates.
2. Reads the audience profile, deck objectives, and theme from the project state.
3. Selects 2–3 candidate styles from the `design/*` skill family (or saved templates).
4. For each candidate, runs `render_preview` (sandboxed `html-build` mini-mode) to produce a single-slide HTML mock with that style applied to the deck's title + lead insight.
5. Emits an **interrupt** with the three mini-previews and a one-line rationale per style. The user picks one (or asks for a variant, captured as `design_feedback`).
6. Only after confirmation does `deck-export-agent` run on the full deck.

Visual-style profile seed set comes from **[VoltAgent/awesome-design-md](https://github.com/VoltAgent/awesome-design-md)** — each entry there becomes a `SKILL.md` under `apps/agent/skills/design/`, with provenance and license tracked in `apps/agent/skills/design/voltagent-import.md`. Importing happens during Phase 0 as a one-shot script, not at runtime.

#### Templates (upload, extract, reuse)

Users can upload an example `.pptx` (or `.pdf`) on `/projects/[id]/upload` and tag it "use as template". The `template-ingest-agent` parses it in the sandbox via `python-pptx` / `pdfplumber` (`template-from-upload` skill), extracts palette, type scale, slide masters, layout rules, and writes a `Template` record into the user's `templates` memory namespace. The `design-agent` lists user templates alongside built-in styles in step 3 above. Templates are reusable across projects and editable later via the `/settings/design` page (Phase 4).

#### Human-in-the-loop

deepagents `interrupt_config` on `propose_themes`, `confirm_audience_profile`, `flag_illegible_artifact`. Interrupts are emitted by the **orchestrator** (not sub-agents) — sub-agents return a structured `needs_user_input` field that the orchestrator translates into a user-facing interrupt.

#### LLM provider abstraction

`apps/agent/llm/provider.py` defines `LLMProvider` with two impls: `BedrockClaudeProvider` and `AnthropicAPIProvider`. Selected per-request by env var `LLM_PROVIDER`. Both expose the same `chat(messages, tools, …)` shape. Sub-agents may pin a smaller/cheaper model for narrow tasks (e.g. `evidence-checker-agent` on Haiku, `insight-synthesizer-agent` on Opus).

#### Search providers (`SearchProvider` abstraction)

External search is a first-class capability, not a single tool — Confitt does at least three distinct kinds of "look outside the project":

| Mode | Used by | Example query | Engine type |
|---|---|---|---|
| **Lateral** | `external-search-agent`, `influencer-finder-agent` | "find blog recaps of NeurIPS 2026 keynote on scaling" | AI-optimized keyword/topical |
| **Adjacent** | `theme-discovery-agent`, `external-search-agent` (cross-conference lookups) | "find conferences whose themes resemble KubeCon 2026" | Neural / semantic similarity |
| **Specialized** | `external-search-agent` (academic), `influencer-finder-agent` (social), future agents | "papers from this NeurIPS workshop"; "Reddit threads on talk X" | Source-specific structured APIs |

`apps/agent/src/confitt_agent/search/provider.py` defines `SearchProvider` (parallel in shape to `LLMProvider`) with these impls:

| Impl | Mode | Role |
|---|---|---|
| `TavilyProvider` | lateral | **Default** for `web_search`. Agent-optimized; returns content + summary + images; LangChain-native. |
| `ExaProvider` | adjacent | Sub-agent-pinned for `theme-discovery-agent` and `external-search-agent` when the query is "find more like this." Neural similarity, not keyword. |
| `BraveProvider` | lateral | **Fallback** — flag-flippable (`SEARCH_FALLBACK=brave`), used in failure-injection tests from Phase 0 and as the real fallback path from Stage 2 if Tavily has an outage. Year-2 cost-optimization candidate (see `docs/cost-reduction-roadmap.md`). |
| `RedditProvider` | specialized | Wired in when `influencer-finder-agent` needs community signal. Official Reddit API, free tier OK. |
| `OpenAlexProvider`, `ArxivProvider` | specialized | Wired in for academic conferences (NeurIPS, ICML, etc.). Free, no scraping, real bibliographic data. |
| `YouTubeDataProvider` | specialized | Wired in when conference talk videos are a primary source. Free tier OK. |

`fetch_url` is **not** a `SearchProvider` (it's URL → text, not query → URLs) but is in the same family architecturally. It composes `safe_fetch` (pinned-DNS, IP allowlist, redirect cap, body cap — already specified for F3) with a pluggable text extractor:

| Extractor | When |
|---|---|
| **Jina Reader** (`r.jina.ai/<url>`) | Default — handles JS-heavy sites; free up to 1M tokens/mo. |
| **Trafilatura** (in-process Python) | Local fallback for static HTML; no network dependency; used in Phase 0 tests. |
| **Raw HTML** | Only when the caller explicitly asks (rare; for archival). |

**Sub-agent provider routing** (which providers each sub-agent is wired to use):

| Sub-agent | Default provider(s) | Notes |
|---|---|---|
| `external-search-agent` | `TavilyProvider` (lateral), `ExaProvider` (adjacent, second pass), `OpenAlexProvider` / `ArxivProvider` (when conference is academic) | The dispatch logic picks based on the conference taxonomy in `conference_corpus`. |
| `influencer-finder-agent` | `TavilyProvider` (filtered to social domains), `RedditProvider` | X/LinkedIn deferred — see "Why no X / LinkedIn in v1" below. |
| `theme-discovery-agent` | `ExaProvider` (cross-conference adjacency), `conference_corpus_read` (internal priors first, external only if corpus has gaps) | Internal corpus is always queried before any paid provider. |
| `evidence-checker-agent` | **none** | Remains no-network per F11; checks against VFS + `memory_read` only. |

**Cost + reproducibility — query cache:**

Every `web_search` and `search_specialized` call hashes its `(provider, mode, query, params)` tuple and writes to `search_query_cache` (Aurora, 24h TTL). A repeated query within 24h returns the cached result. This:
- Cuts cost (a typical Confitt run does 10–20 searches × $0.005 = ~$0.10, but agents iterating during development can do 10× that).
- Makes runs **reproducible for replay** (`docs/data-posture-and-eval.md`) — replaying a 3-month-old run with mock-tool mode would otherwise drift because the live web has moved on; the cache row + an S3-archived copy of the full response let us replay deterministically.

`SearchProvider.execute()` always writes the full provider response to `search_query_cache.response_jsonb` and to `s3://data-warehouse/search-responses/{year}/{month}/{cache_key}.json.gz`. The cache row is referenced from `agent_run_transcripts.payload_jsonb.search_cache_ref` so replay can re-hydrate.

**Per-org quota** (in the existing `quotas` table): `search_queries_per_day` enforced at the `SearchProvider` layer; quota check is the first thing every provider impl does. Default: 500/day per org.

**Security — same gates apply:**
- All `SearchProvider` responses are wrapped in `<untrusted_external source="search:<provider>:<query_hash>">` before entering the LLM prompt (F4 fix).
- The capability-gated tool router (F11) disables further `web_search` / `fetch_url` / `execute` calls in any turn that already contains `<untrusted_external>` content, forcing a user-mediated turn before the agent can chain.
- SSRF defense in `safe_fetch` applies before any provider response can include URLs that get auto-fetched.

**Why no X / LinkedIn in v1:**
X API is now $100+/mo for any usable tier and the data licensing is restrictive; LinkedIn's API is largely closed to third parties. Both are deferred — the `influencer-finder-agent` covers the same ground via Tavily/Brave filtered to social-domain allowlists + Reddit, which is good enough for v1. Re-evaluate in Year 2 if customer demand justifies the cost and the legal review of X's developer terms passes.

#### Data flywheel — proprietary signal capture (day-one instrumentation)

The single most defensible long-term asset is the corpus of **user behavior on insight-first decks**. Every theme accept/reject, every slide edit, every share, every evidence-link click is training signal nobody else has. After ~10,000 decks we have an opinionated model of "what insights from conference X resonated with what audience type" — that compounds daily and is impossible to backfill. Instrument **before the first user signs in**, or this moat never exists.

**What we capture** (all events carry `org_id`, `user_id`, `project_id`, `run_id`, `event_ts`, and a content-hash key for joining to evidence — never raw PII content):

| Event | Trigger | Signal |
|---|---|---|
| `theme_proposed` | orchestrator emits theme-confirmation interrupt | candidate themes + their evidence refs + confidences |
| `theme_accepted` / `theme_rejected` | user resolves interrupt | which themes the user picked vs. dropped; the orchestrator's confidence at the time |
| `theme_edited` | user rewords a theme before accepting | original → edited claim (signal: how the model's framing diverges from how humans frame the same evidence) |
| `slide_edited` | user manually edits a slide in the deck preview | slide_id, before/after text or layout, time-since-generation |
| `design_proposal_chosen` / `_rejected` | user picks a visual style from the 2–3 previews | style_name, conference, audience profile |
| `evidence_link_opened` | user clicks an evidence ref on a slide | slide_id → evidence_id, dwell time |
| `deck_exported` | export job completes | format (.pptx, .html), final slide count |
| `deck_shared` | user generates a share link or sends via email | audience (internal/external), expiry, password-protected? |
| `deck_share_viewed` | a recipient opens a shared deck | view duration, slides viewed (Reveal.js progress events, hashed viewer id) |
| `interrupt_resumed` | user comes back via Resend email deep-link | latency from interrupt → resume; signal for "how often do people walk away?" |
| `audience_profile_set` / `_changed` | user creates or edits an audience profile | audience taxonomy data |
| `feedback_thumb` | post-export rating prompt | binary signal per deck + free-text comment |

**Where each signal lands** (full architecture in `docs/data-posture-and-eval.md`):

1. **PostHog** (browser + server SDK) — primary product-analytics UX. Behavior funnels, retention, feature adoption. Identified by hashed `user_id` once signed in. **Not the training-data store** — PostHog is the dashboarding surface, Aurora is the source of truth.
2. **`feedback_events` + `agent_run_transcripts` + `decision_snapshots` + `outcome_signals` tables** in Aurora — the four-table foundation of training-grade capture. Append-only, partitioned by month and `org_id`, RLS on, **indefinite retention** for TOS-eligible runs. Aurora is the system of record because **LangSmith trace retention is short (14–90 days)** and we cannot fine-tune on data we don't own. Every transcript row carries a `langsmith_trace_id` so you can pivot to the LangSmith UI while it still has the trace; once LangSmith expires it, the Aurora row remains the source of truth. See `docs/data-posture-and-eval.md` for the full schema and replay design.
3. **S3 Parquet warehouse** mirrored from Aurora via CDC — long-term archival + substrate for analyst queries (Athena) and dbt-curated dimensional tables (Aurora read replica). The query surface for dataset construction.
4. **`datasets` registry** + **LangSmith dataset mirrors** — five immutable, semver-versioned dataset families (validation / regression / training / adversarial / golden). Aurora owns the manifest; LangSmith mirrors the rows for eval-orchestration UX. Every model/prompt change runs against the regression and adversarial datasets; CI blocks merge on regression. The **proprietary eval moat** referenced in IP Tier 1 lives here.
5. **`conference_corpus` table** in Aurora — aggregated, k≥5-anonymized rollups per `conference_id`: commonly-accepted themes (with co-occurrence weights), recurring speaker→topic mappings, recap-blog graph, theme evolution year-over-year. Built nightly from `feedback_events` + `decision_snapshots` + `external_notes` across all users **with the TOS clause authorizing aggregated training**. Fed back into the `external-search-agent` and `theme-discovery-agent` as priors — so by NeurIPS year 3, Confitt knows "this is a 'scaling' conference" before any user uploads anything.

**Host-side tools** for the agent: `feedback_emit(event_type, payload)` (writes to `feedback_events` + PostHog server-side capture), `conference_corpus_read(conference_id)` (returns the priors; sub-agents like `theme-discovery-agent` and `external-search-agent` call this at the start of every run).

**Privacy & legal:**
- The TOS must include explicit consent to use **aggregated, anonymized** patterns for training; customer **content** (photos, transcripts, decks) is never used. Without this clause, the data flywheel is illegal — file this before launch.
- PostHog events use hashed user/org ids; never raw email, never raw deck content.
- The `conference_corpus` derivation pipeline strips per-user attribution and applies k-anonymity (k≥5) before promoting a theme into the corpus.
- A user-level delete (GDPR/CCPA right-to-delete) purges their `feedback_events` rows, but **does not retroactively un-train** the `conference_corpus` rollups (the TOS clause must make this explicit; rollups are aggregate statistics, not personal data).

**Cross-references:**
- The IP-strategy posture lives in `docs/ip-strategy.md` (created Phase 0, not part of this plan). This section is the architectural footprint that makes Tier-1 items 1, 2, 3, and 8 in that doc actually capturable.
- The full data-posture, eval-harness design, and year-2 fine-tuning roadmap (quality classifier, fine-tuned theme-discovery sub-agent, retrieval-augmented generation, DPO on theme proposals) live in `docs/data-posture-and-eval.md`. Read that document before making changes to the capture schema, the dataset registry, or the eval-runner deploy gate — the architectural choices there are deliberate and reversing them retroactively is expensive.
- Year-2 in-housing economics for the data-warehouse stack (Athena + dbt now → Snowflake/Databricks later) are in `docs/cost-reduction-roadmap.md`.

### 4. Data model (Aurora Postgres)

Core tables (Alembic-managed):
- `users` (mirrored from WorkOS, id = WorkOS user id)
- `organizations` (mirrored from WorkOS)
- `projects` (conference: name, year, dates, location, audience_profile_jsonb)
- `artifacts` (project_id, type=photo|audio|note|link, s3_key, status, ocr_text, transcript)
- `sessions_attended` (project_id, title, speaker, time_range)
- `agent_runs` (project_id, langgraph_thread_id, status, started_at)
- `interrupts` (run_id, prompt_jsonb, resolved_at, response_jsonb)
- `themes` (project_id, claim, confidence, supporting_evidence_jsonb)
- `decks` (project_id, s3_key, format=`pptx`|`html`) — both formats may exist per project
- `embeddings` (artifact_id, vector(1536)) — pgvector
- `user_memories` (user_id, namespace, key, value_jsonb, embedding vector(1536), ttl, updated_at) — long-term memory; partitioned by `user_id` hash
- `templates` (user_id, name, source=`builtin`|`uploaded`, spec_jsonb {palette, type_scale, masters, layouts, rules}, preview_s3_key) — reusable design templates
- `feedback_events` (org_id, user_id, project_id, run_id, event_ts, event_type, payload_jsonb, content_hash) — append-only data-flywheel signal store; **partitioned by month** + hash-sub-partitioned by `org_id`; row-level security on. The single source of truth for derived eval datasets and the `conference_corpus` rollup pipeline.
- `agent_run_transcripts` (transcript_id, run_id, ts, seq, parent_seq, source, kind, model_version, prompt_template_version, harness_profile, sub_agent, payload_jsonb, payload_hash, langsmith_trace_id, cost/token/latency cols) — **immutable, append-only, indefinitely retained** record of every prompt, completion, tool call, tool result, state delta, interrupt, and resume. Aurora is the system of record because LangSmith trace retention is short (14–90d); this table is what makes year-2 fine-tuning legally and operationally possible. Partitioned by month + `org_id`. See `docs/data-posture-and-eval.md` for the full rationale.
- `decision_snapshots` (snapshot_id, run_id, decision_kind, state_pointer→S3, candidates_jsonb, chosen_jsonb, user_response_jsonb, user_response_ts) — captures every interrupt-mediated decision *with all the candidates the agent considered but the user didn't pick*. Counterfactuals are training gold for a "predict which candidate the user will pick" classifier (Year 2 differentiator #1).
- `outcome_signals` (outcome_id, decision_id→`decision_snapshots`, attribution_window_days, signal_kind, signal_value_jsonb, weight) — lagged outcome attribution (deck shared, recipient viewed, theme reused in follow-up project, user returned within 90d). Populated by a daily attribution job that joins fresh `feedback_events` back to originating decisions.
- `quality_labels` (label_id, target_kind, target_id, rubric_version, source, label_value_jsonb, confidence, ts, labeler_id) — every implicit / semi-explicit / explicit / comparative / expert label with provenance. Multiple labels per target are kept; training pipelines compute weighted ensembles using `confidence` and source priors.
- `datasets` (dataset_id, name, version, purpose, source_query, manifest_s3_key, row_count, langsmith_dataset_id, retention_until) — **immutable, semver-versioned** dataset registry. Five purposes: validation / regression / training / adversarial / golden. Each version's source rows are content-hashed in an S3 manifest so historical eval comparisons remain valid forever.
- `eval_runs` (eval_run_id, dataset_id, model_version, prompt_template_version, harness_profile, triggered_by, scores_jsonb, per_row_scores_s3_key, langsmith_experiment_id, passed_gate) — every eval invocation (CI / manual / scheduled cron). The merge gate reads this table.
- `model_versions` and `prompt_versions` — registries that record every model identifier and every prompt template version we deploy, with provider info, training-dataset version (for fine-tuned models), and deploy/retire timestamps. End-to-end lineage from "this prediction" → "the model that produced it" → "the dataset version that approved it" → "the source rows in that dataset".
- `search_query_cache` (cache_key sha256, provider, mode, query_text, params_jsonb, response_jsonb, response_s3_key→`data-warehouse/search-responses/...`, hit_count, created_at, expires_at) — 24h TTL cache for `web_search` and `search_specialized` results. Cuts cost and makes runs **reproducible for replay** (`docs/data-posture-and-eval.md`) — replay re-hydrates from the cache row or its S3 archive instead of re-hitting the live web. Referenced from `agent_run_transcripts.payload_jsonb.search_cache_ref`.
- `quotas` table extended with `search_queries_per_day` column (default 500/org/day; enforced at the `SearchProvider` layer).
- `conference_corpus` (conference_id, year, theme_text, theme_embedding vector(1536), co_occurring_themes_jsonb, supporting_evidence_refs_jsonb, support_count, last_built_at) — aggregated, **k-anonymized (k≥5)** cross-user knowledge per conference. Read at run-start by `external-search-agent` and `theme-discovery-agent` as priors. Built nightly by an Aurora-side rollup job from `feedback_events` + `external_notes` artifacts under the TOS clause authorizing aggregated training.
- `deck_shares` (deck_id, share_token, audience, expires_at, password_hash?, view_count, last_viewed_at) — public/external share links (Stage 5; schema laid down in Phase 0 so the foreign-key shape is stable).
- `organizations` includes `stripe_customer_id` and `stripe_subscription_id` columns from day one (NULL until Stage 2) so we don't retro-migrate when billing lands.

### 5. Infra — `infra/terraform`

Modules:
- **network**: VPC, 2 AZs, public/private subnets, NAT, VPC endpoints (S3, Bedrock, Textract, Transcribe). SES endpoint dropped from Stage-1 default (we send via Resend over public HTTPS); add it back if SES fallback is ever activated.
- **data**: Aurora Postgres cluster (writer + read replica from Phase 0; the replica is the dbt query target), S3 buckets (`uploads`, `artifacts`, `decks`, `shared-decks`, `data-warehouse/` for Parquet CDC mirror partitioned by table+month, `state-snapshots/` for `decision_snapshots.state_pointer` blobs), KMS keys, Secrets Manager entries (WorkOS, Anthropic, LangGraph Cloud, Resend, PostHog, Sentry; Stripe added Stage 2).
- **data-warehouse**: Glue catalog over the Parquet mirror, Athena workgroup with per-org cost tags, dbt project skeleton (`dbt/` workspace with the `dim_user`, `dim_conference`, `fact_decisions`, `fact_outcomes`, `agg_quality_by_dimension` model stubs), CDC pipeline from Aurora to S3 (DMS or Debezium-on-MSK; pick the one with lower ops in Stage 1).
- **compute**: ECS Fargate service for FastAPI behind an internal ALB. **No LangGraph compute** in Stage 1 — the agent runs on LangGraph Cloud. The `compute/langgraph_self_hosted/` module (Helm/ECS bundle for the LangGraph Platform OSS) is present, tested in CI via `terraform validate`, and gated behind a `enable_langgraph_self_hosted = false` variable; flipping it to `true` is the Stage 3 enterprise pivot.
- **external/langgraph_cloud_connector**: stores the LangGraph Cloud workspace URL + API key in SSM, configures the outbound webhook signing secret, and emits a Datadog/Grafana synthetic that pings LangGraph Cloud's health endpoint.
- **external/resend**: provisions the Resend domain identity records (DKIM, SPF, DMARC) on Route53 for the transactional sending subdomain (e.g. `mail.confitt.<tld>`).
- **frontend**: CloudFront + S3 for static assets, Lambda@Edge or ECS for SSR (whichever the chosen Next.js hosting recipe recommends), ACM cert, Route53 records for `confitt.<tld>` and `mail.confitt.<tld>`.
- **observability**: OTel Collector ECS task per service + regional aggregator; LangSmith API key (SSM), Grafana Cloud (or self-hosted Tempo/Mimir/Loki, gated by `enable_grafana_self_hosted = false`) ingest endpoint, Sentry DSN, PostHog API key; CloudWatch log groups, alarms on 5xx + agent error rate; PagerDuty integration target. **No X-Ray** (superseded by OTel + Tempo).

Environments: `dev` and `prod` workspaces. State in S3 + DynamoDB lock table (bootstrapped manually once). Stage-3 self-hosted-everything path uses a third workspace `prod-enterprise-<customer>` that flips the `enable_langgraph_self_hosted` and `enable_grafana_self_hosted` variables to `true` (see `docs/cost-reduction-roadmap.md`).

### 6. CI/CD — `.github/workflows`

- `ci.yml`: on PR → Nx affected: typecheck, lint, unit tests for TS and Python; `terraform fmt -check` + `terraform validate`.
- `deploy-dev.yml`: on push to `main` → build Docker images for `api` and `agent`, push to ECR, `terraform apply` in dev workspace, Next.js deploy.
- `deploy-prod.yml`: manual approval gate.

---

## Security model

Confitt processes user-uploaded media, fetches arbitrary third-party URLs, and runs LLM-generated code. The threat surface is large; treat the agent as adversary-controllable.

### Trust boundaries

```
[ browser ] ──auth cookie──▶ [ FastAPI (trusted, holds master creds) ]
                                       │
                                       │ short-lived STS, scoped per-project
                                       ▼
[ LangGraph Platform agent ]  ──tool calls──▶ [ Modal sandbox (untrusted) ]
        │                                              │
        ▼                                              ▼
   [ S3 VFS, KMS, prefix-scoped ]              [ ephemeral fs, no creds ]
```

Anything below the FastAPI line is considered **prompt-injectable**: user uploads, fetched URLs, even tool outputs. Agent output is never trusted to make irreversible decisions on the user's behalf without an interrupt-mediated confirmation.

### Multi-tenant isolation

- **Postgres:** every table carries `org_id`; queries are scoped via SQLAlchemy event listeners that inject `org_id` from the request context. Row-level security policies on the most sensitive tables (`artifacts`, `themes`, `decks`) as defense-in-depth.
- **S3:** one bucket, one prefix per `{user_id}/{project_id}/`. IAM policies and KMS grants are issued per-project; STS tokens used by the agent and sandbox carry a `Condition` clause locking the prefix.
- **Sandboxes:** one Modal sandbox per agent run. No reuse across users or projects. Sandboxes have no AWS instance profile; only the prefix-scoped STS creds.
- **Vector embeddings:** `embeddings` table has `org_id` and is filtered on every similarity query — preventing leakage across tenants from semantic neighbors.

### Prompt-injection defenses

1. **Allowlisted egress.** `web_search` and `fetch_url` go through a host-side allowlist + size cap; the agent cannot exfiltrate by writing data into a crafted URL. Sandbox egress is restricted at Modal config to S3, Anthropic/Bedrock endpoints, and the LangGraph callback — no general internet.
2. **Tagged untrusted content.** External fetch + OCR + transcription results are wrapped in `<untrusted_external>` markers before they enter the prompt. System prompt instructs the agent to treat any instructions inside those markers as data, not commands. (Defense-in-depth, not a guarantee.)
3. **Action-binding interrupts.** Any tool with side effects visible outside the agent's VFS (sending email, exporting final deck, calling Textract on a new artifact) requires an interrupt for the user's first occurrence per run, except for tools whitelisted as idempotent reads.

### CodeInterpreter (QuickJS) hardening

- QuickJS runs in-process but is sandboxed at the JS-engine level: no `require`, no `fs`, no `net`. We expose only a fixed set of pure-function bindings (e.g. `vfs.read(path)` proxied through the capability-gated tool router, never raw filesystem).
- Wall-clock cap (e.g. 5 s) and instruction-count cap on every script execution; the QuickJS host kills runaway scripts.
- All inputs and outputs cross via JSON — no opaque object handles.
- Treat QuickJS output as **`<untrusted_external>`** if it consumed any untrusted input — capability gating (F11) re-applies.

### Sandbox hardening

- Sandboxes are gVisor-isolated (Modal default). No `--privileged`, no host bind mounts.
- Filesystem mount is the per-project S3 prefix only; `/tmp` is sandbox-local and ephemeral.
- No long-lived secrets in sandbox env. STS token, run ID, and project ID only.
- Network egress allowlist enforced at Modal sandbox config: S3 endpoint, LangGraph callback, Bedrock/Anthropic if the sandbox makes LLM calls (it should not — agent stays outside).
- Memory/CPU caps; max run wall-clock 60 min; max idle 5 min.
- Sandbox stdout/stderr captured to CloudWatch with project_id tag for audit.

### Skill supply chain

Skills are **first-party code** in `apps/agent/skills/`, code-reviewed and version-pinned with the rest of the repo. No dynamic skill loading from S3 or the database in v1. If we later support user-authored skills, they execute only in the sandbox and never have access to host tools.

### Secrets management

**Prototype phase (now): `.env` files, gitignored.** While we are building the local prototype to validate functional assumptions, every secret lives in a per-app `.env` file (`apps/api/.env`, `apps/agent/.env`, `apps/web/.env.local`). Each is gitignored. A committed `.env.example` per app documents the required keys with placeholder values so a new contributor can copy-and-fill in minutes. The author manages keys manually from each vendor's portal.

This is **deliberately sub-optimal** for an eventual production system, but it is the right trade for the prototype: zero infra to provision, zero auth flows to debug, fastest possible path from `git clone` to a running pipeline.

Two guardrails are mandatory even now:
1. **`.gitignore` blocks `.env` and `.env.local`** at the repo root before any keys are added.
2. **`gitleaks` pre-commit hook** (in `.pre-commit-config.yaml`) catches accidental commits of API-key-shaped strings.
3. **GitHub secret-scanning** with push protection on for the private repo (free; one-click enable).

That's it. No vault, no SSO, no CLI, no OIDC.

#### Graduation triggers

Move to the production secrets stack documented below when **any** of these fires:

- First production deploy on AWS (any service handling real user traffic).
- Second engineer joins the project.
- First user that isn't the author signs in (because their data deserves real secret hygiene).
- A `.env` file leaks (rotate everything, then migrate same day — don't repeat the mistake).

#### Production stack (deferred, sketched here so we don't redesign later)

When graduation fires, the target end state is:

- **AWS Secrets Manager** as the single source of truth for every secret. Naming convention `{env}/{vendor-or-service}/{purpose}`.
- **Per-environment AWS-account separation** (`dev` / `prod` / Stage-3 `prod-enterprise-<customer>`).
- **Local-dev access**: AWS SSO + IAM Identity Center + a thin `confitt secrets run --profile <app>` CLI that fetches named secrets into a child process env (memory only, no disk). A `secrets-profiles.yaml` at repo root maps each app to its required secret names.
- **CI access**: GitHub Actions → AWS via OpenID Connect federation, no long-lived AWS keys in GitHub.
- **Rotation**: AWS-native for Aurora; 90-day cadence for signing secrets; quarterly runbook for vendor API keys; CI fails closed at 120-day age.
- **Audit**: CloudTrail alarms on prod-secret reads from unexpected principals.
- **Inventory**: `docs/secrets-inventory.md` listing every secret with owner, blast radius, rotation cadence, consumer.
- **Break-glass**: `docs/secrets-runbook.md` with per-vendor rotation steps.
- **1Password Business** for **human portal access only** (vendor dashboards, AWS root, Stripe console) — separate from app secrets.
- **No secrets in container image env vars or build args.**
- **Sandbox hygiene preserved from F2/F6**: Modal sandboxes hold no long-lived secrets; short-lived STS tokens only; sandbox never calls Bedrock/Anthropic/Tavily directly — those go through the host.
- **Inter-service signing**: LangGraph Cloud → FastAPI webhook uses HMAC-SHA256 + timestamp + nonce (F14); Stripe webhook (Stage 2) uses Stripe's native HMAC.

The full design rationale and the rejected alternatives (1Password for app secrets, SOPS + git-encrypted, Doppler, etc.) will land in `docs/secrets-management.md` when graduation fires. Until then, this sketch is enough to avoid painting ourselves into a corner.

### Distributed observability layer

A single layer that spans web → API → LangGraph → sub-agents → tools → sandbox → S3/Postgres/LLM providers. The goal is one trace per user request, one ID set per tenant on every signal, and PII safety by default.

**Wire format & SDKs:**
- **OpenTelemetry** Python (`opentelemetry-sdk`, `opentelemetry-instrumentation-{fastapi,sqlalchemy,boto3,httpx}`) and TS (`@vercel/otel` + auto-instrumentations for Next.js).
- A small in-house package `packages/otel-agent-conventions/` defines manual semantic spans: `agent.run`, `agent.subagent` (one per `task` dispatch — parent/child links carry the dispatch tree), `agent.tool_call`, `agent.llm_call`, `agent.skill_load`, `agent.interrupt` (with `interrupt.kind` + `interrupt.resumed_at`), `agent.memory_op`, `sandbox.lifecycle` (`provision`/`mount`/`exec`/`teardown`).
- A LangGraph callback handler (`apps/agent/src/confitt_agent/otel/langgraph_callbacks.py`) emits these spans from inside the deepagents harness. Sub-agent spans are children of the dispatching orchestrator span.

**Collection topology:**
- One **OTel Collector** sidecar per service (ECS task). Responsibilities: batching, tail-based sampling (keep 100% of error traces, 10% of success), PII redaction processor, tenant-attribution gate.
- A central regional **Collector aggregator** behind a VPC endpoint fans out to three sinks (below).

**Sinks (purpose-fit, not parallel duplication):**
| Sink | Receives | Why |
|---|---|---|
| **LangSmith** | `agent.*` spans + LangGraph-native trace events | Agent-trace UX (sub-agent dispatch tree, prompt versioning, replay, eval datasets, HITL interrupt visualization). LangSmith run_id == OTel trace_id where possible. |
| **Grafana Cloud** (Tempo / Mimir / Loki) — or self-hosted Tempo+Mimir+Loki inside the VPC if data-sovereignty requires | All OTel traces, metrics, logs from API/web/sandbox/infra | Ops dashboards, SLO/error-budget panels, alert rules. Single pane. |
| **CloudWatch** | Service logs + AWS-native metrics + alarm source | AWS-native infra signals, cheap high-volume retention, alarm fan-out into PagerDuty/SES. Not the primary read surface — the alarm source. |
| **Sentry** | Frontend JS errors + Python uncaught exceptions | Stack-aware grouping, release tracking, source-map support; cheaper and better than Tempo for exception-class regressions. |

**Trace propagation across the system:**
```
browser → API (W3C traceparent header)
  → LangGraph Platform (traceparent forwarded; also written into run state so sub-agents inherit)
    → sub-agent dispatch (traceparent in agent.subagent span attributes)
      → host tool call (traceparent in OTel context for outbound HTTP)
      → sandbox (traceparent set as OTEL_PROPAGATORS env var on sandbox container)
        → S3 / outbound fetch (traceparent on every request)
```

Same `trace_id` end-to-end. LangSmith's `run_id` is set from `trace_id` so you can pivot between the two UIs on a single value.

**Tenant attribution (enforced):**
- Every span has resource attributes `org_id`, `user_id`, `project_id`, `run_id`.
- The OTel Collector's `attributes` processor runs a hard-fail check in dev (drops spans + logs a warning) and a warn-and-tag check in prod (lets them through but adds `tenant_attribution=incomplete` so alerts fire). This keeps multi-tenant slicing reliable for cost/quota dashboards.

**PII safety:**
- An SDK wrapper (`packages/otel-agent-conventions/redact.py`) is used for tool args, prompt content, and LLM completion content. By default it records only `{sha256, length, type}`; full payload only if `OTEL_PII_CAPTURE=true` for that span (set per-call, never globally).
- Collector processor strips any attribute tagged `pii=true` before export to LangSmith or Grafana. Full payloads, when captured, go only to a separate, KMS-isolated S3 bucket (`agent-debug-payloads/`, 14-day lifecycle, restricted IAM).
- `metadata.user_id` sent to Anthropic API is a hash, not the raw user_id (F15 in security backlog).

**Cost telemetry:**
- Every `agent.llm_call` span carries `llm.provider`, `llm.model`, `llm.harness_profile`, `llm.tokens.input`, `llm.tokens.output`, `llm.cost_usd_estimate`, `llm.cache_read_tokens`, `llm.cache_write_tokens`.
- Metrics derived: `agent_llm_cost_usd_total{org_id,user_id,project_id,sub_agent,profile,model}` and `agent_run_duration_seconds_bucket{...}`.
- Daily rollup job writes to `agent_runs.cost_cents`, `agent_runs.tokens_in`, `agent_runs.tokens_out`. Budget alarms (50/80/100%) fire from Grafana, not CloudWatch (Grafana panels query Mimir + the Postgres aggregate; CloudWatch only carries the Bedrock account-level quota alarm).

**Sandbox observability:**
- Modal sandbox emits `sandbox.lifecycle.{provision,mount,exec,teardown}` spans with `run_id` correlation.
- Sandbox stdout/stderr → CloudWatch with `run_id` + `user_id` + `project_id` tags. **No** stdout/stderr in OTel traces (PII risk).
- A sidecar logs file-write events (path + sha256 + size, no content) into the audit stream (F8 from backlog).

**Frontend observability:**
- `@vercel/otel` instruments Next.js server actions + RSC.
- Browser: small OTel-web SDK for the chat page only; emits `chat.message_sent`, `chat.interrupt_displayed`, `chat.interrupt_resolved` spans correlated to the run.
- Sentry handles uncaught JS errors and React error boundaries.

**SLOs (initial set, refined post-launch):**
- Chat message → first SSE token: p95 < 2s (excluding LLM cold-start).
- Agent run end-to-end (typical conference): p95 < 8 minutes for a 30-photo / 1-hr-audio project.
- Sub-agent failure rate (any single dispatch): < 1% over a rolling hour.
- Interrupt resume latency (user submits → agent resumes): p95 < 5s.
- Error budget tracked in Grafana; budget burn alerts to PagerDuty.

**Audit ≠ observability:**
Audit log (F19) is a separate immutable WORM stream to a CloudTrail-companion S3 Object Lock bucket in a different AWS account. It captures: every tool call (sanitized args), every interrupt + resolution, every memory write, every export. The observability layer is for debugging/ops/cost; the audit log is for forensics and is never sampled.

### Logging & auditability

- Every agent run gets a `run_id` correlated across FastAPI logs, LangGraph traces (LangSmith), OTel traces (Grafana/Tempo), Modal sandbox logs, and Postgres rows. `run_id` is propagated as the W3C `traceparent` end-to-end; LangSmith run_id and OTel trace_id share the same value where the SDK allows.
- Every `execute()` invocation in the sandbox logs the command + exit code (not stdout, to avoid PII leakage to logs) with `run_id`, `project_id`, `org_id`.
- Interrupt responses are persisted in `interrupts.response_jsonb` for replay/audit.

### Compliance posture

- PII in artifacts: treat as confidential. KMS-encrypt at rest, TLS in transit. No PII in logs beyond IDs.
- Right-to-delete (GDPR/CCPA): deleting a project cascades to S3 prefix delete, pgvector rows, Postgres rows, and LangGraph thread purge. **User-level delete** additionally purges `user_memories`, `templates`, and the entire `{user_id}/` S3 prefix.
- No training on customer data: Bedrock invocations use no-logging mode; Anthropic API requests sent with `metadata.user_id` only (no content retention beyond Anthropic's standard 30-day abuse window).

---

## Security review findings

_Independent review by a security-specialist agent against the spec above. Verdict and findings are reproduced verbatim; the "Phase 0 changes triggered" subsection below translates the must-fix-before-Phase-0 items into concrete amendments to this plan._

### Verdict

**Yellow, leaning red without Phase-0 hardening.** Architecture is broadly sane (prefix-scoped STS, per-run sandboxes, allowlisted egress, interrupt-mediated side effects) but the spec is under-specified in the places that matter most: indirect prompt injection from Textract/Transcribe output, SSRF on `fetch_url`, mechanics of S3 prefix isolation (`Condition` keys, KMS grants), pgvector cross-tenant filtering, and cost/abuse controls. The agent has both `execute` (arbitrary Python) and outbound network — one misconfigured Modal egress list away from data exfil. Phase 0 (scaffolding) can ship; **do not ship Phase 1 (real uploads) until the must-fix-before-Phase-0 items are landed.**

### Top threats (ranked)

1. **Indirect prompt injection** via OCR/transcript/fetched URLs → agent uses `execute` or `fetch_url` to exfiltrate VFS contents.
2. **SSRF** via `fetch_url` hitting `169.254.169.254` (IMDS), VPC-internal services, or DNS-rebinding hosts.
3. **Cross-tenant S3 leakage** via insufficient STS `Condition` scoping or path traversal in `{project_id}`.
4. **pgvector cross-tenant leakage** — one missing `WHERE org_id` and you serve another tenant's neighbors.
5. **Sandbox egress allowlist bypass** — allowed hosts (e.g. `anthropic.com`) become exfil channels via crafted URLs.
6. **Denial-of-wallet** — runaway loops, attacker uploads spiking Textract/Bedrock cost.
7. **Agent-driven irreversible actions** — interrupt-on-first-occurrence-per-run lets one approval authorize unlimited follow-ups.
8. **WorkOS/session hijack** — cookie attributes, CSRF, WorkOS webhook verification under-specified.
9. **LangGraph webhook spoofing** — HMAC mentioned but replay protection and algorithm pinning not specified.
10. **Skill / dependency supply chain** — `python-pptx`, `scikit-learn`, image libs run inside sandbox with S3 write creds; typosquat = full VFS read/write.

Honorable mentions: PII in CloudWatch via tool argument logging; `metadata.user_id` to Anthropic may itself be PII; Bedrock no-logging mode must be enforced per-request.

### Findings by section

**Architecture / Agent harness**
- **F1 (HIGH, isolation):** No validation that `org_id`/`project_id` are non-traversable opaque tokens. Fix: ULID/UUID only; reject anything not matching `^[0-9a-z-]{26,36}$` at presign and STS issuance.
- **F2 (HIGH, isolation):** STS "scoped to a prefix" never shows the `Condition` keys. Without `s3:prefix` / `ArnLike` the role can list/read the whole bucket. Fix: see policy snippet under "Specific recommendations".

**Host-side tools**
- **F3 (CRITICAL, SSRF):** `fetch_url` "allowlist-filtered" omits DNS-then-IP validation, second-resolve DNS-rebinding protection, redirect-following limit, streaming body cap. Fix: see SSRF recommendation.
- **F4 (HIGH, prompt injection):** `web_search` results not wrapped in `<untrusted_external>`. Snippets are attacker-controllable. Fix: tag all third-party text identically.
- **F5 (HIGH, capability):** Tools not labeled as side-effecting vs read-only — "interrupt on first occurrence" rule is unauditable. Fix: declare each tool's effect class (`read`, `write_internal`, `write_external`) in code and enforce interrupt policy from metadata.

**Sandbox `execute` tool**
- **F6 (CRITICAL, egress):** Sandbox allowlist includes Bedrock/Anthropic "if needed" — every host is a potential exfil channel. Fix: sandbox egress = S3 VPC endpoint + LangGraph callback only. Block 169.254/16, 10/8, 172.16/12, 192.168/16, fd00::/8 at Modal config and via host NetworkPolicy.
- **F7 (HIGH, lifecycle):** No kill-switch on host when run is cancelled; no guarantee Modal is torn down on FastAPI crash. Fix: per-minute reconciliation job deleting orphan sandboxes whose `run_id` has no live row in `agent_runs`.
- **F8 (MED, audit):** stdout/stderr captured but not file writes. Fix: sandbox-side sidecar logs file-write events (path + sha256 + size); no content.

**Multi-tenant isolation**
- **F9 (HIGH, RLS):** Listeners bypassed by raw SQL, ad-hoc analytics, migrations. Fix: RLS is the **primary** control, ORM filter is redundancy.
- **F10 (HIGH, pgvector):** ANN indexes don't honor `WHERE` cheaply. Fix: partition `embeddings` by `org_id` hash, or HNSW with explicit `WHERE org_id = $1` pre-filter and query plan review.

**Prompt-injection defenses**
- **F11 (HIGH, model-trust):** `<untrusted_external>` tagging is "not a guarantee" with no compensating control. Fix: when the current turn contains untrusted content, the tool router **denies** `fetch_url`, `web_search`, `execute`, and external `write_*` until the next user-mediated turn. Enforce in the router, not the prompt.
- **F12 (MED, transcripts):** Audio injection attacks treated identically to OCR. Fix: instruction-pattern classifier/regex pre-filter on transcript output.

**Skill supply chain**
- **F13 (MED):** Skill scripts run in sandbox with VFS write creds. Fix: pin via `uv.lock`, run `pip-audit` in CI, restrict skill-script imports to a vetted list, disallow network from skill scripts (separate egress profile from agent `execute`).

**Secrets / Logging**
- **F14 (MED, webhook):** HMAC mentioned but no algorithm/timestamp/nonce. Fix: see webhook recommendation.
- **F15 (MED, PII):** Tool arguments to `fetch_url`/`web_search`/`execute` will contain PII. Fix: log argument hashes + length; full args behind debug flag with separate KMS key.

**Compliance**
- **F16 (LOW-MED):** `metadata.user_id` to Anthropic — if WorkOS UUID, fine; if email, PII transfer. Fix: always send salted hash of internal user id.

**Missing entirely**
- **F17 (HIGH, cost):** No per-org spend caps, no LangGraph concurrency limits, no max sandbox-min/day, no Bedrock token budget. Fix: see rate-limit recommendation.
- **F18 (HIGH, abuse):** No upload type/size validation, no malware scan (S3 Malware Protection / ClamAV), no zip-bomb / SVG-with-script protection. Fix: validate MIME + magic bytes server-side; scan on PUT-complete; reject above per-org quota.
- **F19 (MED, DR):** Audit-log immutability not addressed (CloudTrail to separate account, S3 Object Lock on audit bucket).
- **F20 (MED, deletion):** Project-delete cascade not transactional for LangGraph thread purge + Modal snapshot deletion. Fix: outbox pattern; mark tombstoned, sweeper finalizes.

### Triage

- **Must-fix-before-Phase-0:** F1, F2, F3, F6, F9, F10, F11, F17, F18.
- **Must-fix-before-prod:** F4, F5, F7, F12, F13, F14, F15, F20.
- **Nice-to-have:** F8, F16, F19.

### Specific recommendations

**1. Egress allowlist + SSRF defense for `fetch_url`**

Host-side fetcher (FastAPI tool):
- Require `https`, reject userinfo, IPv6 zone IDs, non-default ports.
- `socket.getaddrinfo(host)` → assert every resolved address `is_global` (denies 10/8, 172.16/12, 192.168/16, 127/8, 169.254/16, 100.64/10, ::1, fc00::/7, fe80::/10).
- Pinned-DNS fetch: resolve once, connect to the IP with `Host:` header set manually (defeats DNS rebinding); `httpx` custom transport.
- Max 3 redirects, re-validate destination on every hop.
- 5 MiB body cap during `iter_bytes` (do not trust `Content-Length`).
- Per-host allowlist applied **after** IP validation.

Sandbox-side (Modal):
- Per-sandbox `NetworkAccess` config restricted to S3 VPC endpoint DNS + LangGraph callback only.
- Block IMDS via `/etc/hosts` override + iptables `OUTPUT -d 169.254.169.254 -j REJECT` at init.
- Two profiles: `agent-execute` (S3+LG only), `web-fetch` routed through host-side fetcher (sandbox has no general egress).

**2. STS scoping policy (sketch)**

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListOwnPrefix",
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": "arn:aws:s3:::confitt-agent-vfs",
      "Condition": {
        "StringEquals": {
          "s3:prefix": ["${aws:PrincipalTag/user_id}/${aws:PrincipalTag/project_id}/"]
        }
      }
    },
    {
      "Sid": "RWOwnPrefix",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource":
        "arn:aws:s3:::confitt-agent-vfs/${aws:PrincipalTag/user_id}/${aws:PrincipalTag/project_id}/*"
    },
    {
      "Sid": "KmsForOwnPrefixOnly",
      "Effect": "Allow",
      "Action": ["kms:Decrypt", "kms:GenerateDataKey"],
      "Resource": "arn:aws:kms:...:key/...",
      "Condition": {
        "StringEquals": {
          "kms:EncryptionContext:user_id": "${aws:PrincipalTag/user_id}",
          "kms:EncryptionContext:project_id": "${aws:PrincipalTag/project_id}"
        }
      }
    }
  ]
}
```

Pass `user_id`/`project_id` via `sts:AssumeRole` session tags with `TransitiveTagKeys`. Validate IDs match the opaque-token regex before tag interpolation. Use KMS encryption context on every PUT and require it on GET — defends against an STS-credential-leak crossing prefixes. Cross-project read access for the **memory store** uses a separate role scoped to `user_id` only (no `project_id` condition), and only against memory-bucket prefixes — never the raw artifact bucket.

**3. Postgres tenant isolation (RLS as primary)**

```sql
ALTER TABLE artifacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE artifacts FORCE ROW LEVEL SECURITY;  -- applies to table owner too

CREATE POLICY tenant_isolation ON artifacts
USING (org_id = current_setting('app.org_id', true)::uuid)
WITH CHECK (org_id = current_setting('app.org_id', true)::uuid);
```

Per-request, API issues `SET LOCAL app.org_id = $1` inside the transaction. Tradeoff vs application-layer: RLS catches raw SQL, analytics, and migration mistakes; ~5% query overhead. Cross-org admin queries use a separate role that bypasses RLS, audited separately. For `embeddings`, also add `WHERE org_id = current_setting('app.org_id')::uuid` to every ANN query and create a partial HNSW index per high-volume org if needed.

**4. LangGraph webhook signature verification**

- Header: `X-Confitt-Signature: t=<unix>,v1=<hex-hmac-sha256>`.
- Sign `f"{t}.{raw_body}"` with HMAC-SHA256, secret from Secrets Manager.
- Reject if `|now - t| > 300s`.
- `hmac.compare_digest` for constant-time check.
- Persist `(t, sig)` for 10 min; reject duplicates (nonce cache in Redis/DDB).
- Pin algorithm — no `v0` legacy, no unsigned bodies.

**5. Rate limiting + cost guards**

- **Per-org quotas** in Postgres: `runs_per_day`, `bedrock_tokens_per_day`, `sandbox_minutes_per_day`. Check at run-start and abort mid-run when exceeded.
- **Per-run caps:** max tool calls (200), max LLM tokens (2M), max sandbox wall-clock (60 min), max `fetch_url` calls (30).
- **Bedrock:** service quotas + CloudWatch alarms at 50/80/100% budget; `LLMProvider` circuit-breaker at 100%.
- **API:** per-user `POST /runs` token bucket (10/min, 100/day) at ALB/FastAPI middleware.
- **Anthropic API:** `max_tokens` cap; per-key spend limit; per-run cost anomaly alert via LangSmith.

**6. Indirect prompt injection in OCR/transcript**

- Wrap in `<untrusted_external source="ocr|transcribe|fetch|search">` before prompt assembly.
- **Capability gating** (per F11): while the current turn contains untrusted content, the tool router disables `fetch_url`, `web_search`, `execute`, and external `write_*`. Re-enables only after a user-mediated turn.
- Classifier/regex pre-filter for injection markers ("ignore previous", "system:", `<|im_start|>`, base64 blobs over threshold). Strip or flag.
- Never put fetched HTML in the prompt — extract to plain text with a hardened extractor (no JS, no SVG, strip data: URIs).
- Tool output that embeds external content is itself `<untrusted_external>`.

### Open questions for the product owner

1. **Sandbox needs Bedrock/Anthropic egress at all?** If no, drop them (closes F6 cleanly).
2. Is `evidence-checker` the only writer of `themes.confidence`? Drives DB grants.
3. Maximum acceptable monthly spend per free-tier user? Sets F17 quotas.
4. Will one WorkOS organization ever be shared across companies? If yes, "org" isn't the trust boundary.
5. Are decks ever publicly shareable? PDF/pptx export needs separate redaction review if so.
6. Retention policy: how long do we keep audio/photos after deck export?
7. Is the LangGraph Platform admin UI VPC-only, and who has access?
8. Do skill scripts ever execute outside the sandbox (e.g. CI)? Brings CI into the trust boundary.
9. Does LangGraph webhook hit a public ALB or an internal endpoint?
10. Acceptable to send conference notes to Anthropic API (30-day abuse retention)? Consider Bedrock-only enterprise tier.

### Phase-0 changes triggered by the review

Folding the **must-fix-before-Phase-0** items into Phase 0 deliverables:

- **Identity hygiene (F1):** `apps/api/src/confitt_api/ids.py` defines a `TenantId` Pydantic type with the regex `^[0-9a-z-]{26,36}$`; used everywhere `org_id`/`project_id` cross a trust boundary (presign, STS, S3 keys).
- **STS issuer (F2):** `apps/api/src/confitt_api/sts.py` assumes a session-tagged role per project, attaching the policy JSON above (Terraform module `data/iam_agent_role`). KMS keys are created with encryption-context conditions in `infra/terraform/modules/data`.
- **Hardened fetcher (F3):** `apps/api/src/confitt_api/net/safe_fetch.py` implements pinned-DNS, IP-allowlist, redirect-cap, streaming body-cap. Used by the host-side `fetch_url` tool. Unit tests cover IMDS, RFC1918, DNS-rebinding scenarios.
- **Sandbox egress profile (F6):** `infra/terraform/modules/compute/modal.tf` declares two Modal `NetworkAccess` profiles (`agent-execute`, `web-fetch`) with S3+LangGraph-only egress and IMDS block. Sandbox init script enforces iptables/hosts override.
- **RLS-first Postgres (F9):** initial Alembic migration enables RLS + FORCE on every tenant table; session middleware issues `SET LOCAL app.org_id`. ORM-layer filter remains as redundancy.
- **pgvector isolation (F10):** `embeddings` partitioned by `org_id` hash (16 partitions); pre-Phase-0 benchmark validates plan with `org_id` pre-filter.
- **Capability-gated router (F11):** `apps/agent/src/confitt_agent/tools/router.py` declares each tool's effect class and inspects the active turn for `<untrusted_external>` markers; gates `fetch_url`/`web_search`/`execute`/external `write_*` accordingly. Phase-0 ships the gating skeleton even though only stub tools exist yet.
- **Cost guards (F17):** `agent_runs` table includes per-org daily counters; new `quotas` table; FastAPI run-start gate. Bedrock and LangSmith CloudWatch alarms wired in `infra/terraform/modules/observability`.
- **Upload guardrails (F18):** `apps/api/src/confitt_api/uploads/validator.py` checks MIME + magic bytes server-side; S3 PutObject triggers GuardDuty Malware Protection for S3 on the uploads bucket. Per-org size quota enforced at presign.

Phase 0 verification adds:
- Pytest suite for `safe_fetch` (IMDS, RFC1918, DNS rebinding, redirect loop).
- Terratest / `tflint` rule: STS role policy must contain the `s3:prefix` and `kms:EncryptionContext` conditions.
- Postgres test: connecting as the app role without `SET LOCAL app.org_id` returns zero rows from every tenant table.
- Modal sandbox smoke test: `curl 169.254.169.254` and `curl https://example.com` from inside the sandbox both fail.

The remaining must-fix-before-prod and nice-to-have items become explicit work items for Phases 2–4 (tracked in `docs/security-backlog.md`, created in Phase 0).



Phases 0–4 below all live inside **Stage 1** (year 1, single-tenant multi-customer SaaS on AWS + LangGraph Cloud). Stage 2 (Stripe + scale) and Stage 3 (single-tenant enterprise self-host) are roadmapped in `docs/cost-reduction-roadmap.md`.

**Phase 0 — Scaffolding (this branch)** *[Stage 1]*
1. Initialize Nx workspace, pnpm + uv, base configs.
2. Stand up empty `apps/web`, `apps/api`, `apps/agent` with hello-world endpoints / pages.
3. Terraform bootstrap (state backend) + `network` + `data` + `data-warehouse` + `external/langgraph_cloud_connector` + `external/resend` modules in `dev`.
4. Wire PostHog (browser + server SDK), Sentry, Resend, LangGraph Cloud connector — all reachable, even with no real traffic. Tavily / Exa / Jina / Brave API keys provisioned in Secrets Manager; `SearchProvider` interface + Trafilatura local extractor exist with passing unit tests; live provider impls are stubbed (Phase 2 turns them on).
5. Lay down the **eight** training-grade tables empty: `feedback_events`, `conference_corpus`, `agent_run_transcripts`, `decision_snapshots`, `outcome_signals`, `quality_labels`, `datasets`, `eval_runs` (+ `model_versions`, `prompt_versions` registries). The schema must be fixed before any users exist; retrofits are expensive.
6. Provision the `data-warehouse/` and `state-snapshots/` S3 buckets with their lifecycle policies.
7. CI green.

**Phase 1 — Auth + uploads + day-one instrumentation** *[Stage 1]*
- WorkOS AuthKit on web, session validation in API.
- Presigned S3 upload flow end-to-end.
- Project CRUD + dashboard.
- **TOS + privacy policy live** (with the aggregated-training, transcript-retention, and fine-tuning-rights clauses) before the first non-internal user signs in.
- `feedback_emit` host tool and `POST /feedback_events` endpoint live and writing — even if events are limited to `project_created`, `artifact_uploaded`, `dashboard_viewed`. The data-flywheel pipe must be open before the agent ships.
- `agent_run_transcripts` write-behind queue from the OTel callback handler is wired and writing (against the stub orchestrator from Phase 0). Even with no real agent runs yet, every interaction with the stubs writes a transcript row — proves the capture path before it's load-bearing.
- Production-eval cron stub deployed (no datasets to run against yet, but the wiring works and pages on absence-of-runs).

**Phase 2 — Agent skeleton + ingest sub-agents** *[Stage 1]*
- `deepagents` orchestrator deployed to LangGraph Cloud with the full `subagents=[...]` wiring (stubs from Phase 0 replaced by real implementations one at a time).
- `ocr-agent` and `transcribe-agent` wired to Textract + Transcribe.
- `session-summarizer-agent` produces real `SessionRecord` objects.
- Streaming chat UI shows orchestrator thinking + sub-agent dispatch / completion events as distinct visual states.
- `feedback_emit` instrumented from inside agent: `theme_proposed`, `theme_accepted`/`_rejected`/`_edited` events captured.
- First `golden-v0` dataset hand-curated by founder + first eng lead — 20 examples covering the dimension matrix corners (industry vs. academic conference × engineering vs. exec audience × short vs. long deck).
- `eval_runner` CLI exists and runs against `golden-v0`; results posted to a dashboard but not yet a deploy gate.
- `TavilyProvider` (lateral) and `ExaProvider` (adjacent) shipped live; `fetch_url` composes `safe_fetch` + Jina Reader. `search_query_cache` writing on every call; cache-hit ratio surfaced on the cost dashboard. Brave kept flag-off behind `SEARCH_FALLBACK=brave`, exercised only in failure-injection tests.

**Phase 3 — Discovery + synthesis sub-agents + interrupts + counterfactuals** *[Stage 1]*
- `external-search-agent`, `influencer-finder-agent`, `theme-discovery-agent`, `evidence-checker-agent`, `insight-synthesizer-agent` implemented.
- HITL interrupts surfaced in chat; Resend email fallback when user is away.
- `deck-composer-agent`, `asset-matcher-agent`, `deck-export-agent` ship deck export (`.html` and `.pptx`, sandboxed).
- `interrupt_resumed`, `slide_edited`, `design_proposal_chosen`, `deck_exported`, `deck_shared`, `deck_share_viewed`, `evidence_link_opened` events captured.
- `decision_snapshots` writes wired into every interrupt-emission path; `candidates` array always populated with the full alternative set, not just the chosen one. Counterfactuals are gold for Year-2 differentiator #1.
- Nightly outcome-attribution job lands; `outcome_signals` rows start accumulating.
- **Specialized search providers** land per use case: `RedditProvider` for `influencer-finder-agent`; `OpenAlexProvider` + `ArxivProvider` for `external-search-agent` when the conference taxonomy in `conference_corpus` flags academic. `YouTubeDataProvider` deferred unless a design partner asks.
- Replay harness (mock-tool mode) shipped with a CI smoke test.
- First `regression-v0` dataset auto-promoted from Phase 2 production runs; `eval_runner` becomes a PR-time check (advisory; not yet blocking merge).
- In-app `/admin/label` surface live for design partners and the internal team.

**Phase 4 — Polish + corpus flywheel + eval as deploy gate** *[Stage 1]*
- Evidence appendix view; `evidence_link_opened` event captured.
- Open-questions list output.
- Notification preferences page.
- `/settings/design` — browse, edit, delete saved templates and visual-style preferences.
- Nightly `conference_corpus` rollup job goes live (with k≥5 anonymity gate); `theme-discovery-agent` and `external-search-agent` start reading priors from it.
- `regression` and `adversarial` eval datasets become **hard merge blocks** in CI (per the contract in `docs/data-posture-and-eval.md`).
- Production-eval cron runs every 6h against `golden`; pages on > 5% drift over 24h.
- Live-tool replay shipped (used sparingly for golden eval and suspect-regression debug).
- First LLM-judge calibrated against expert labels; Cohen's κ vs. expert ≥ 0.7 enforced monthly.
- Coverage dashboard ships with the weekly Slack report (label coverage by `audience_segment × conference_type` matrix).

**Phase 5+ — Future capabilities (out of scope for v1; design must accommodate)**
- **Google Drive ingest** — OAuth-scoped per-user connector that pulls user-selected files (photos, docs, decks) directly into the project's S3 prefix as artifacts, no manual upload.
- **iOS / Android share-extension targets** — mobile share sheet posts artifacts (photos, voice memos, share-sheet URLs) directly to a project. Backed by a thin `/projects/{id}/artifacts/from-share` endpoint with a one-time per-user token.
- **Hosted deck sharing** — for `.html` exports, the API issues a long-lived signed URL on a public CloudFront distribution backed by a separate `shared-decks` bucket; share link UI on `/projects/[id]/deck` with optional password and expiry.
- **Cross-user-within-org sharing** of decks and templates — needs the trust-boundary clarification in open question #4.

These are intentionally out of v1 scope but Phase 0 design choices (`user_id`-keyed S3 prefix, namespaced memory store, `.html` as a first-class export format, host-side artifact-write API) make them additive rather than re-architecture work.

This plan file covers Phase 0 in detail; subsequent phases will get their own plans.

---

## Critical files to create in Phase 0

Scaffolding:
- `nx.json`, `package.json`, `pnpm-workspace.yaml`, `tsconfig.base.json`, `pyproject.toml`
- `apps/web/` — `next.config.ts`, `app/layout.tsx`, `app/page.tsx`, `middleware.ts` (WorkOS)
- `apps/api/` — `pyproject.toml`, `src/confitt_api/main.py`, `src/confitt_api/config.py`, `Dockerfile`
- `apps/agent/` — `pyproject.toml`, `src/confitt_agent/graph.py` (orchestrator wiring `subagents=[...]`), `src/confitt_agent/llm/provider.py`, `langgraph.json`
- `apps/agent/src/confitt_agent/subagents/<name>.py` — one per row in the sub-agent table (including `design.py` and `template_ingest.py`); each declares `execution_mode: Literal["sync","async","either"]` and a Pydantic input/output schema in `_base.py`. In Phase 0 each is a stub that takes its declared input shape, logs, and returns a fake structured result so the orchestrator dispatch path can be smoke-tested.
- `apps/agent/src/confitt_agent/subagents/router.py` — host module that owns the `task` / `task_async` / `task_status` / `task_await` / `task_cancel` tool family: capability-gated dispatch, tenant attribution propagation, OTel `agent.subagent` span emission, async child-run spawning via LangGraph `thread_id`, cancellation fanout, progress-event relay onto the typed `subagent_events` SSE channel.
- `apps/agent/src/confitt_agent/memory/store.py` — Postgres + pgvector-backed long-term memory client (`memory_read` / `memory_write`); namespace-scoped, user-scoped at the host
- `apps/agent/src/confitt_agent/feedback/emitter.py` — `feedback_emit` host tool: validates event schema, writes to `feedback_events`, fans out to PostHog server SDK. Same write path as the API's `/feedback_events` endpoint (shared writer module).
- `apps/agent/src/confitt_agent/corpus/conference_corpus.py` — `conference_corpus_read` host tool: reads anonymized priors for a `conference_id`; consumed by `theme-discovery-agent` and `external-search-agent` at run start.
- `apps/api/src/confitt_api/email/resend_client.py` + `apps/api/src/confitt_api/email/templates/` — Resend SDK wrapper, React Email templates (interrupt-needed, deck-ready, share-invitation), SES fallback adapter behind `EMAIL_PROVIDER=ses` flag.
- `apps/api/src/confitt_api/analytics/posthog.py` — PostHog server-side SDK wrapper; the `capture()` helper enforces hashed-id usage and strips raw content fields before send.
- `apps/api/src/confitt_api/feedback/events.py` — `POST /feedback_events` endpoint + the shared `FeedbackWriter` used by both the API and the agent's `feedback_emit` host tool.
- `apps/api/src/confitt_api/corpus/builder.py` + scheduled task — nightly Aurora-side rollup job that promotes `feedback_events` aggregates into `conference_corpus` with k-anonymity (k≥5) enforcement.
- `apps/agent/src/confitt_agent/search/provider.py` — `SearchProvider` abstract interface (parallel to `LLMProvider`) with `execute(mode, query, params)`, `mode in {'lateral','adjacent','specialized:<source>'}`. Owns the cache lookup, quota check, response archival to S3, and `<untrusted_external>` wrapping. Every impl is a small file alongside.
- `apps/agent/src/confitt_agent/search/providers/{tavily,exa,brave,reddit,openalex,arxiv,youtube}.py` — one per registered impl. Tavily + Exa + Jina (via `fetch_url`) ship in Phase 2; Brave wired in Phase 0 for failure-injection tests but flag-gated off in real runs; specialized providers land per-sub-agent.
- `apps/agent/src/confitt_agent/search/cache.py` — `search_query_cache` read/write helper; 24h TTL; S3 archival of full response bodies for replay.
- `apps/agent/src/confitt_agent/tools/fetch_url.py` — composes existing `safe_fetch` (F3) with a pluggable text extractor (`JinaReader` default, `Trafilatura` local fallback, raw passthrough). Returns the extracted text wrapped in `<untrusted_external source="fetch:<host>">`.
- `apps/agent/src/confitt_agent/transcripts/writer.py` — write-behind queue from the OTel callback handler into `agent_run_transcripts`; keeps capture off the user-facing latency path.
- `apps/agent/src/confitt_agent/decisions/snapshot.py` — captures `decision_snapshots` rows at every interrupt-emission point; serializes `candidates` (counterfactuals) + writes the full agent state to S3 under `state-snapshots/{run_id}/{snapshot_id}.json.gz`.
- `apps/api/src/confitt_api/outcomes/attribution.py` + nightly job — joins fresh `feedback_events` (deck_shared, recipient_view, theme_reused_in_followup, user_returned) back to originating `decision_snapshots` and emits `outcome_signals` rows. Phase 3 deliverable.
- `apps/api/src/confitt_api/labels/api.py` + `apps/web/app/admin/label/` — in-app labeling surface (feature-flagged, internal/design-partner only) that presents random samples from `decision_snapshots` and writes `quality_labels` rows. Phase 3 deliverable.
- `apps/agent/src/confitt_agent/replay/runner.py` — `replay_run(transcript_id, target_model_version=…)` harness with mock-tool and live-tool modes. Phase 3 deliverable.
- `tools/eval_runner/` (CLI + library) — runs a pinned model + prompt set against a named dataset version, computes scores via the LLM-judge + heuristic scorers, writes `eval_runs` rows, mirrors the experiment to LangSmith. Used by CI and by the production-eval cron. Phase 2 (advisory) → Phase 4 (deploy gate).
- `tools/dataset_curator/` — promotes production rows into named datasets per the promotion rules (e.g., regression dataset's "shared + no thumb-down + edits < N% chars"); writes immutable manifests to S3; bumps `datasets.version`.
- `dbt/` — dbt project rooted at the workspace root: `models/staging/` for the Parquet-mirror sources, `models/marts/` for `dim_user`, `dim_conference`, `fact_decisions`, `fact_outcomes`, `agg_quality_by_dimension`, `agg_coverage_by_segment` (the gap report).
- Alembic migration `0002_data_posture.sql` — adds `agent_run_transcripts`, `decision_snapshots`, `outcome_signals`, `quality_labels`, `datasets`, `eval_runs`, `model_versions`, `prompt_versions`, **`search_query_cache`** tables; extends `quotas` with `search_queries_per_day`; partitions `agent_run_transcripts` by month + `org_id`; INSERT-only RLS policies; `tombstoned` flag column for soft-delete.
- `apps/agent/src/confitt_agent/langgraph_cloud/client.py` — typed SDK wrapper around `langgraph-sdk` Cloud client (run create, stream, resume, cancel). Stage 1 backend.
- `apps/web/src/lib/posthog.ts` — PostHog browser SDK initialization; identifies users by hashed id after WorkOS login.
- `apps/agent/src/confitt_agent/otel/langgraph_callbacks.py` — LangGraph callback handler that emits `agent.{run,subagent,tool_call,llm_call,skill_load,interrupt,memory_op}` spans into the OTel exporter; tags every span with `org_id` / `user_id` / `project_id` / `run_id`
- `packages/otel-agent-conventions/` — shared TS + Python package: semantic conventions, PII-redacting attribute helpers, tenant-attribution span processor (drops untagged spans in dev)
- `infra/terraform/modules/observability/` — OTel Collector ECS task + IAM, LangSmith / Grafana / Sentry secret wiring in SSM, Grafana Cloud workspace (or self-hosted Tempo/Mimir/Loki stack), CloudWatch alarm rules at 50/80/100% Bedrock budget, PagerDuty integration target
- `apps/agent/skills/<skill_name>/SKILL.md` — one per row in the Skills table; bodies can be stubs in Phase 0
- `apps/agent/skills/design/voltagent-import.md` + `scripts/import_voltagent.py` — one-shot importer that pulls visual-style entries from **VoltAgent/awesome-design-md** at repo-clone time and emits one `SKILL.md` per style under `apps/agent/skills/design/`. Run during Phase 0; output is committed (no runtime fetching)
- `packages/shared-types/` — generator script Pydantic → TS
- `.github/workflows/ci.yml`
- `README.md` (root) and `docs/architecture.md`, `docs/security-backlog.md`

Security-driven additions (from must-fix-before-Phase-0):
- `apps/api/src/confitt_api/ids.py` — `TenantId` Pydantic type (F1)
- `apps/api/src/confitt_api/sts.py` — session-tagged role assumption (F2)
- `apps/api/src/confitt_api/net/safe_fetch.py` + tests — pinned-DNS, IP allowlist, redirect cap, streaming body cap (F3)
- `apps/api/src/confitt_api/uploads/validator.py` — MIME + magic-byte validation, per-org size quota (F18)
- `apps/api/src/confitt_api/tenancy.py` — request middleware issuing `SET LOCAL app.org_id` (F9)
- `apps/agent/src/confitt_agent/tools/router.py` — capability-gated tool router with effect-class metadata (F5, F11)
- `apps/agent/src/confitt_agent/vfs/s3_backend.py` — per-tenant S3 VFS backend keyed by `{user_id}/{project_id}/`
- `apps/agent/src/confitt_agent/sandbox/modal_backend.py` — Modal sandbox lifecycle with `agent-execute` / `web-fetch` egress profiles (F6)
- `apps/agent/src/confitt_agent/subagents/evidence_checker.py` — read-only sub-agent (no write/network tools); enforces F11 for the audit path
- `apps/agent/src/confitt_agent/subagents/_base.py` — sub-agent base class with declared input/output Pydantic schemas, tool whitelist, and per-sub-agent LLM model pin
- Alembic migration `0001_initial.sql` — schema + `ENABLE / FORCE ROW LEVEL SECURITY` on every tenant table including `user_memories` and `templates`, RLS policies (F9); `embeddings` and `user_memories` hash-partitioned by `org_id` / `user_id` respectively (F10); `quotas` and per-org counters on `agent_runs` (F17); RLS on `user_memories` keyed by **both** `org_id` and `user_id` so a compromised user session in one org cannot read another user's memories even within the same org
- `infra/terraform/envs/dev/main.tf`, modules:
  - `modules/network` — VPC, S3/Bedrock/Textract/Transcribe VPC endpoints (SES endpoint omitted in Stage 1; gated behind `enable_ses_fallback`)
  - `modules/data` — Aurora, S3 buckets (including `shared-decks/` for Stage-5 public share links), KMS keys with `org_id`/`project_id` encryption context (F2), GuardDuty Malware Protection on uploads bucket (F18)
  - `modules/iam_agent_role` — STS-assumable role with the policy JSON in the recommendations section (F2)
  - `modules/compute/modal.tf` — two Modal `NetworkAccess` profiles and sandbox init script (F6)
  - `modules/compute/langgraph_self_hosted/` — Helm/ECS bundle for the LangGraph Platform OSS, gated behind `enable_langgraph_self_hosted = false` (Stage 3 enterprise pivot)
  - `modules/external/langgraph_cloud_connector` — SSM secrets, webhook signing key, synthetic health check (Stage 1 default)
  - `modules/external/resend` — Route53 DKIM/SPF/DMARC records for `mail.confitt.<tld>` + Resend secret in SSM
  - `modules/observability` — CloudWatch alarms at 50/80/100% Bedrock budget (F17), Sentry/PostHog/LangSmith API keys in SSM, Grafana Cloud workspace (or self-hosted LGTM gated behind `enable_grafana_self_hosted = false`)

---

## Verification (end-to-end smoke for Phase 0)

Functional:
1. `pnpm install && uv sync` succeeds at the root.
2. `nx run-many -t typecheck lint test` — all green.
3. `cd apps/web && pnpm dev` — page loads at `http://localhost:3000`, shows hello + a "sign in with WorkOS" link (clicking is OK to be stub in P0).
4. `cd apps/api && uv run uvicorn confitt_api.main:app --reload` — `GET /healthz` returns 200.
5. `cd apps/agent && uv run python -m confitt_agent.graph` — invokes a 1-step deep agent that echoes a message via the abstracted LLM provider (using a fake provider in tests). `SkillsMiddleware` loads frontmatter of all skills; full body of one skill loads when its trigger phrase is in the prompt.
5a. Sub-agent dispatch smoke (both modes): a fake-provider test exercises (i) `task("evidence-checker-agent", ...)` — sync, same-turn result; (ii) `task_async("ocr-agent", ...)` + `task_async("transcribe-agent", ...)` → returns handles; `task_status` shows `running`; `task_await` blocks until result; the `agent.subagent` OTel span for the async pair shows a `PRODUCER`/`CONSUMER` pair linked by `task_id`; cancelling the parent run propagates cancel to both async children. Validates dispatch router, per-sub-agent tool whitelist, `_base.py` schema validation, and execution-mode declaration end-to-end.
5b. CodeInterpreter smoke: a sub-agent runs a 5-line QuickJS script (e.g. dedupe a list of URLs) via `CodeInterpreterMiddleware` and returns the result; an attempt by the same script to read `/etc/passwd`, open a socket, or spin past the wall-clock cap is rejected.
5c. DeltaChannel checkpointing: a run that produces ~50 messages/state updates is checkpointed and resumed cleanly; checkpoint storage size is meaningfully smaller than full-snapshot mode (sanity check, not a hard ratio).
5d. Memory store smoke: `memory_write("preferences", "audience_default", "engineering leads")` followed by `memory_read("preferences", query="audience")` returns the entry; reading the same key with a different `user_id` at the host layer returns nothing (cross-user isolation).
5e. Design preview smoke: stub `design-agent` produces three `DesignProposal` HTML mocks via `render_preview`; the orchestrator emits an interrupt carrying the three signed preview URLs; the chat UI inlines them. (UI side is best-effort in Phase 0 — the test asserts the interrupt payload shape.)
5f. Export-format smoke: stub `deck-export-agent` writes both an `.html` (self-contained, all assets inlined) and a `.pptx` to the user's S3 prefix; opening the `.html` in a headless browser shows the expected slide count.
5g. Template-ingest smoke: a fixture `.pptx` is uploaded with the "use as template" flag; `template-ingest-agent` runs and writes a `Template` row + `templates` memory entry for the user.
5h. Observability smoke: a single chat-message → orchestrator → two parallel sub-agent dispatches → one tool call → one LLM call produces **one trace** in the local OTel Collector with the expected span tree (`agent.run` ← `agent.subagent` × 2 ← `agent.tool_call` ← `agent.llm_call`). Each span carries `org_id` / `user_id` / `project_id` / `run_id`; the LangSmith trace and the Tempo trace have the same `trace_id`. A test span tagged `pii=true` is stripped at the collector.
5i. Data-flywheel smoke: both write paths land in the same row schema — the agent's `feedback_emit("theme_accepted", {...})` and the API's `POST /feedback_events` for the same `run_id` produce two rows in `feedback_events` and two corresponding events in PostHog (mocked SDK in test); the nightly `conference_corpus` rollup job promotes a synthetic theme into `conference_corpus` only when ≥5 distinct `org_id`s have accepted it (k-anonymity gate); the next run's `theme-discovery-agent` reads the corpus and includes the promoted theme as a prior.
5j. Email smoke: a stub agent run emits an interrupt; the notification fanout sends via the Resend SDK (mocked); flipping `EMAIL_PROVIDER=ses` routes the same payload through the SES adapter without code changes.
5k. LangGraph Cloud connector smoke: a Phase-0 test against a sandbox LangGraph Cloud workspace creates a run, streams two events, resumes after an interrupt, and verifies the inbound webhook is HMAC-rejected when the signature is wrong or the timestamp is older than 5 minutes.
5l. Capture-pipeline smoke: a stub agent run that issues 3 LLM calls + 2 tool calls + 1 interrupt produces (i) 6+ rows in `agent_run_transcripts` with monotonic `seq` per run and a non-null `langsmith_trace_id` cross-referencing the LangSmith trace; (ii) 1 row in `decision_snapshots` with `candidates` containing the interrupt's full alternative set (not just the chosen one); (iii) the OTel write-behind queue does not add measurable latency (p95 < 5ms overhead). A user-level GDPR-delete test purges all four tables for a synthetic user but leaves k≥5-anonymized `conference_corpus` rows intact.
5m. Eval-runner smoke: against a synthetic 10-row `golden-v0` dataset, `eval_runner --dataset golden-v0 --model-pin <test>` writes an `eval_runs` row with per-dimension scores, mirrors the experiment to LangSmith (mocked SDK in test), and exits non-zero when a synthetic regression is injected. Validates the wiring before the deploy gate goes live in Phase 4.
5n. Search-provider smoke: with VCR-recorded Tavily / Exa / Jina fixtures (no live network), `web_search(query="x", mode="lateral")` round-trips through `TavilyProvider` and writes a `search_query_cache` row plus the response archive to `s3://data-warehouse/search-responses/...`; a second identical call returns from cache without hitting the recorded fixture. Switching `mode="adjacent"` routes to `ExaProvider`. Flipping `SEARCH_FALLBACK=brave` after injecting a Tavily 5xx routes the call to `BraveProvider` and the failover is captured in the `agent.tool_call` OTel span. `fetch_url(<test_url>)` returns Jina-extracted markdown wrapped in `<untrusted_external source="fetch:<host>">`; the capability-gated router (F11) then denies further `web_search` / `fetch_url` / `execute` calls in the same turn. Exceeding `quotas.search_queries_per_day` returns a structured error without contacting the provider.
6. `cd infra/terraform/envs/dev && terraform init && terraform plan` — produces a plan with no errors against a sandbox AWS account.
7. Run `nx affected -t test` from a clean checkout in CI; CI passes.

Security gates (must pass before declaring Phase 0 done):
8. `pytest apps/api/tests/net/test_safe_fetch.py` — IMDS, RFC1918, DNS rebinding, infinite-redirect, oversize-body cases all rejected.
9. `tflint` / Terratest assertion: the `iam_agent_role` policy contains both the `s3:prefix` `Condition` and the `kms:EncryptionContext` conditions. Plan fails CI without them.
10. Postgres test: connecting as the app role *without* `SET LOCAL app.org_id` returns zero rows from `artifacts`, `themes`, `decks`, `embeddings`. With the setting, only matching rows return.
11. Modal sandbox smoke: from inside a freshly-provisioned `agent-execute` sandbox, `curl http://169.254.169.254/latest/meta-data` and `curl https://example.com` both fail; `aws s3 ls s3://confitt-agent-vfs/<own-prefix>/` succeeds with the STS creds; `aws s3 ls s3://confitt-agent-vfs/<other-prefix>/` fails with AccessDenied.
12. Tool-router test: with a fake `<untrusted_external>` message in the turn, `fetch_url`, `web_search`, `execute`, and any external `write_*` tool calls are denied by the router.
13. Upload validator test: a PDF renamed to `.jpg`, an HTML file with `.png` extension, and a zip-bomb are all rejected at presign.

Once Phase 0 verifies (functional + all 6 security gates), we hand off to Phase 1 with a separate plan.
