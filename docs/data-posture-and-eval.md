# Data posture and eval — owning the long-term asset

**Companion to `docs/plan.md` and `docs/cost-reduction-roadmap.md`.**

The data-flywheel section in the architecture plan establishes *what* we capture. This document specifies *how* we own it, *how* we curate it into useful datasets, *how* we evaluate against it, and *how* it becomes a real product differentiator in year 2 — fine-tuned models, learned quality classifiers, retrieval-augmented prompting, preference-optimized agents.

## The principle

**Aurora is the system of record. LangSmith is a debugging UX.**

LangSmith trace retention is short (14–90 days depending on plan). LangSmith Datasets are persistent and versioned, but the source data they reference — the actual run transcripts, prompts, completions, intermediate state — ages out. If our long-term IP is "we know what makes a good insight-first deck for a specific user/conference/audience profile," then **the source data must live in storage we control with retention we set**. LangSmith remains valuable for:

- Browsing runs in the last 30 days while debugging.
- Orchestrating eval experiments against versioned datasets.
- The Studio UI for diagnosing a specific bad-deck run while the trace is still in retention.

Everything that survives past 30 days — every prompt, completion, tool call, state snapshot, decision counterfactual, user response, lagged outcome signal — lands in Aurora (or S3 Parquet exported from Aurora) with retention measured in years, not weeks. `agent_run_transcripts` rows carry a `langsmith_trace_id` so you can pivot back to the LangSmith UI while it still has the trace; once LangSmith expires it, our row is the source of truth.

This is non-negotiable for the year-2 differentiator. You cannot fine-tune on data you don't own.

## What "good" means (and why it's multi-dimensional)

A useful "good insight" classifier or fine-tuning signal cannot collapse to a single binary. The same theme can be brilliant for an engineering audience and worthless for a CFO. The dimensions that condition "good":

| Dimension class | Specific features | Why it matters |
|---|---|---|
| **User** | Audience defaults, prior project history (themes accepted/rejected), communication style (terse vs. narrative), role, glossary entries, saved templates | The same theme phrasing lands differently for the same user across contexts. |
| **Project** | Audience for *this* deck, deck objective (recap / recommendation / proposal / pitch), session selection scope, expected deck length | A 3-slide exec recap and a 30-slide team teach-back have orthogonal "good." |
| **Conference / field** | Conference type (academic / industry / customer / vendor), field (ML / biotech / fintech / devops), scale (100 vs. 50K attendees), format (single-track / multi-track / unconference), year, year-over-year theme drift | A "scaling" theme is table stakes at NeurIPS 2026 and a fresh insight at a regional fintech meetup. |
| **Output** | Theme novelty vs. the conference corpus, evidence density (refs per claim), evidence diversity (own session + recap + speaker tweet vs. one source), audience-fit signal, claim-specificity | These are *features of the output itself* that correlate with acceptance. |
| **Temporal** | Time-of-extraction since the conference, time-of-day, days-since-attendee-returned-home, days-until-deck-needed | Decks generated within 48h of conference end are scored against fresher recall. |

The dataset schema must capture all of these as **first-class queryable columns**, not collapse them into a free-text JSON blob. Otherwise we can never ask "how does the model perform on industry-conference / engineering-audience / 2-week-stale projects?" — and that is exactly the question whose answer makes a fine-tuned model materially better than a generic one.

## The capture layer

### What we capture, beyond `feedback_events`

The data-flywheel section in `docs/plan.md` defined `feedback_events` (what the user did) and `conference_corpus` (anonymized cross-user priors). Both are necessary but neither is sufficient for fine-tuning. Add three more capture surfaces:

#### `agent_run_transcripts` — the immutable run record

The complete, append-only transcript of every agent turn: every prompt, every completion, every tool call, every tool result, every state delta, every interrupt and resume. Partitioned by month + `org_id`, **retained indefinitely** for runs flagged as training-eligible (per TOS); 90 days for the rest.

Key columns (illustrative; final DDL in Alembic migration):

```sql
agent_run_transcripts (
  transcript_id UUID,
  run_id UUID,
  org_id, user_id, project_id UUID,
  ts TIMESTAMPTZ,
  seq BIGINT,                          -- monotonic per run
  parent_seq BIGINT,                   -- DAG parent (e.g. tool_call → tool_result link)
  source TEXT,                         -- 'orchestrator' | 'subagent:<name>' | 'tool' | 'user' | 'system'
  kind TEXT,                           -- 'llm_request' | 'llm_response' | 'tool_call' | 'tool_result' |
                                       -- 'state_delta' | 'interrupt' | 'interrupt_resume' | 'memory_op'
  model_version TEXT,                  -- 'claude-opus-4-7@2026-04-15'
  prompt_template_version TEXT,        -- 'theme_discovery@v17'
  harness_profile TEXT,                -- 'claude-default' | 'gpt-cheap-evidence-checker'
  sub_agent TEXT,                      -- denormalized for fast slicing
  payload JSONB,                       -- full content; redacted at field level by OTel-side rules
  payload_hash TEXT,                   -- sha256 for dedup + integrity verification
  langsmith_trace_id TEXT,             -- pivot back to LangSmith UI within retention
  cost_usd_estimate NUMERIC(10,6),
  tokens_in INT, tokens_out INT,
  cache_read_tokens INT, cache_write_tokens INT,
  latency_ms INT
) PARTITION BY RANGE (ts);
```

This is not a debug log — it is **training data**. Every row must be reproducible: given the same inputs, model version, and prompt template version, the LLM call should be re-runnable for replay (modulo non-determinism, which we address below).

#### `decision_snapshots` — what the agent considered, including counterfactuals

When the orchestrator emits an interrupt offering N candidate themes and the user picks 2, we currently lose the other N–2. Those are gold-standard negative examples. Capture:

```sql
decision_snapshots (
  snapshot_id UUID,
  run_id UUID,
  org_id, user_id, project_id UUID,
  ts TIMESTAMPTZ,
  decision_kind TEXT,                  -- 'theme_proposal' | 'design_proposal' | 'deck_export'
                                       -- | 'evidence_check' | 'audience_inference'
  state_pointer TEXT,                  -- s3://state-snapshots/{run_id}/{snapshot_id}.json.gz
                                       -- — the full agent state at decision time
  candidates JSONB,                    -- ALL options the agent considered: [{claim, evidence_refs,
                                       --   model_confidence, embedding_id}, ...]
  chosen JSONB,                        -- what the agent actually emitted to the user
  user_response JSONB,                 -- {accepted: [ids], rejected: [ids], edited: {id: new_text}}
  user_response_ts TIMESTAMPTZ
);
```

The `candidates` array is the bit that turns a single observation into a comparator dataset. With 10K decision snapshots we can train a "predict which candidate the user will pick given the user/project/conference state" classifier — far cheaper to inference than calling Opus and likely a better signal for steering theme generation.

State pointers go to S3 (not Aurora) because state can be tens of MB per run; `state_pointer` is the addressable handle. Stored gzipped JSON for now; Parquet/Arrow if we ever need columnar access at scale.

#### `outcome_signals` — lagged attribution

The most valuable quality signal is the one we can't measure at decision time: did the deck get shared? Did the recipient open it? Did the user create a follow-up project? Did the same theme reappear in their next deck? These trail the decision by days or weeks and require a join-back job:

```sql
outcome_signals (
  outcome_id UUID,
  decision_id UUID REFERENCES decision_snapshots(snapshot_id),
  attribution_window_days INT,         -- 7, 30, 90
  measured_at TIMESTAMPTZ,
  signal_kind TEXT,                    -- 'deck_shared' | 'recipient_view' |
                                       -- 'theme_reused_in_followup' | 'user_returned_within_90d' |
                                       -- 'design_partner_explicit_label' | 'thumb_post_export'
  signal_value JSONB,
  weight NUMERIC(4,3)                  -- pre-computed confidence-as-quality-indicator
);
```

A nightly attribution job joins fresh `feedback_events` (deck shares, recipient views, project creations) back to the originating `decision_snapshots` and emits `outcome_signals` rows. **Without this, we never learn what predicts a deck that gets shared widely vs. one that dies in drafts.**

### Capture mechanics

The instrumentation point is the `OtelLangGraphCallbacks` handler already in the plan. Extend it:

1. Every span emitted (`agent.llm_call`, `agent.tool_call`, `agent.subagent`, `agent.interrupt`) **also** writes a corresponding row to `agent_run_transcripts` via a write-behind queue (so trace emission isn't on the critical path).
2. The orchestrator's interrupt-emission code path writes a `decision_snapshots` row before calling `request_user_input`, capturing all candidates including the ones not chosen.
3. The `feedback_events` write path triggers a downstream Aurora trigger (or an out-of-band job) that updates relevant `outcome_signals`.
4. State pointers are captured by `S3VfsBackend` — every state-write operation can produce a snapshot pointer; we sample one per decision boundary.

The write-behind queue uses a small SQS or LISTEN/NOTIFY-on-Aurora pattern to keep transcript writes off the user-facing latency budget.

### What we deliberately don't capture (privacy)

- Raw user-uploaded photos, audio, or notes are referenced **by S3 key**, not embedded in transcripts.
- Raw recipient identities on shared decks are **hashed** with a per-org salt before landing in `outcome_signals.signal_value`.
- Free-text user comments and slide edits are stored, but PII detectors (Presidio or equivalent) flag rows that contain emails / phone numbers / SSNs, and these get a `pii_flag = true` column. Training pipelines exclude `pii_flag = true` rows by default.
- A user-level GDPR delete purges their `agent_run_transcripts`, `decision_snapshots`, `outcome_signals`, and `feedback_events` rows. Aggregated rollups in `conference_corpus` survive (they're aggregate statistics, not personal data — TOS makes this explicit).

## Run replay

For an eval to be meaningful, we must be able to **replay any historical run** with a different model or prompt and compare outcomes against the original. Two requirements:

1. **All inputs to non-deterministic systems are captured.** For LLM calls, that means: the full prompt (system + messages + tools), the model version, the temperature/sampling params, and the random seed if the provider supports it. For tool calls, that means: the exact arguments passed, the deterministic state of the VFS at call time (via the state pointer).

2. **Re-execution harness.** A `replay_run(transcript_id, target_model_version=…, target_prompt_version=…)` function that reconstructs the input context and re-issues the LLM call. For tool calls, replay either invokes the real tool (against a sandboxed VFS snapshot) or substitutes a recorded result.

Replay capability is a **Phase 3 deliverable** — not strictly required for first user, but needed before we ship the eval harness's deploy gate.

Two replay modes:
- **Mock-tool replay** — re-runs the LLM with the original tool results substituted. Fast, deterministic, useful for prompt/model comparisons.
- **Live-tool replay** — re-runs the LLM and re-executes any tool calls against a fresh sandbox. Slower, costs real money, but tests end-to-end agent behavior including tool call generation. Used sparingly (golden-set eval, suspect-regression debugging).

## Dataset taxonomy

Three distinct dataset purposes, each with its own curation, retention, and update cadence. **Stop conflating them** — the eval workflow falls apart if validation and improvement datasets are mixed.

| Purpose | What it is | Source | Update cadence | How it's used |
|---|---|---|---|---|
| **Validation** | Small (~50–500 examples), labeled by humans against the rubric, covering the full dimension matrix | Hand-curated by team + design partners | Quarterly refresh, additive | Manual model/prompt comparisons, design-partner alignment checks |
| **Regression** | Medium (~500–5000 examples), captured production cases that the previous model handled correctly | Auto-promoted from production runs that scored well by combined implicit signal | Nightly additions, quarterly pruning | **Deploy gate**: every PR runs against this; merge blocked on regression |
| **Improvement / Training** | Large (~10K+ examples), full transcripts + decision snapshots + outcome signals, used for fine-tuning, classifier training, retrieval index construction | All training-TOS-eligible production data | Continuous; versioned snapshots monthly | Fine-tuning runs, classifier training, RAG index builds |
| **Adversarial** | Small (~100–500 examples), known-failure cases with ground truth | Auto-promoted from production failures + manually constructed | Continuous additions | Pre-deploy gate; ensures we don't regress on known-bad inputs |
| **Golden** | Tiny (~20–50 examples), the canonical "if we get these wrong, ship is blocked" set | Hand-picked by founder + first eng lead | Annual review, very stable | Smoke test on every model swap; canary in production-eval cron |

Datasets are registered:

```sql
datasets (
  dataset_id UUID,
  name TEXT,                           -- 'theme-quality-golden'
  version TEXT,                        -- semver: '3.1.0'
  purpose TEXT,                        -- enum from table above
  source_query TEXT,                   -- the dbt model name or SQL that built this version
  manifest_s3_key TEXT,                -- immutable S3 manifest with row IDs + content hashes
  row_count INT,
  created_at TIMESTAMPTZ,
  langsmith_dataset_id TEXT,           -- mirror in LangSmith for eval orchestration UX
  retention_until TIMESTAMPTZ,         -- NULL = indefinite
  UNIQUE (name, version)
);
```

**Critical constraint: dataset versions are immutable.** A v3.1.0 dataset never changes. If the source rows are updated, you bump to v3.1.1 (or v3.2.0). Eval runs reference the immutable version, so historical comparisons remain valid forever.

## Label aggregation

Labels arrive from sources of varying fidelity. Treat them as a **graded ensemble**, not a binary signal:

| Source | Volume | Fidelity | Latency | Use |
|---|---|---|---|---|
| **Implicit — acceptance rate** | High (every theme proposal) | Low (confounded by UI affordance, default-bias) | Same-turn | Bulk training signal; needs calibration |
| **Implicit — slide-edit distance** | Medium (every export) | Medium (high distance = low quality, mostly) | Same-session | Quality regression signal |
| **Implicit — share rate** | Medium (~30% of decks get shared) | Medium-high (sharing is a real bet) | T+1 day | Strong positive signal; absence is weakly negative |
| **Implicit — recipient view-through** | Low–medium (only shared decks; only some recipients open) | High (someone else thought it was worth their time) | T+7 days | Strongest implicit positive signal |
| **Semi-explicit — thumb post-export** | Low (most users skip) | Medium (binary, no nuance) | Same-session | Calibration anchor for implicit signals |
| **Explicit — design partner labeling sessions** | Very low (~50–200/month from 5–10 partners) | Very high (trained labelers, dimensional rubric) | Ongoing | Validation set ground truth; rubric refinement |
| **Explicit — internal team labeling** | Very low (~20–50/week of founder + eng time) | Very high | Continuous | Golden set + adversarial set seed |
| **Comparative — A/B between model versions** | Low (only when we run experiments) | Highest available — same input, different output, real user picks one | Same-session | Direct preference data for DPO / preference modeling |
| **Comparative — shadow generation** | Medium (run a second model on a sample, compare to user's eventual pick) | Medium (proxy for true preference) | T+1 day | Cheap preference data when explicit A/B isn't running |

The `quality_labels` table records every label with its source and confidence:

```sql
quality_labels (
  label_id UUID,
  target_kind TEXT,                    -- 'theme' | 'insight' | 'deck' | 'evidence_chain' | 'design_choice'
  target_id UUID,                      -- FK to the relevant entity table
  rubric_version TEXT,                 -- 'v3.1' — which labeling rubric produced this score
  source TEXT,                         -- 'implicit:acceptance' | 'implicit:share_rate' |
                                       -- 'thumb:positive' | 'expert:vir' |
                                       -- 'partner:foo-corp' | 'comparative:ab-test-19'
  label_value JSONB,                   -- {good: bool, dimensions: {audience_fit: 4, novelty: 3,
                                       --   evidence: 5, specificity: 4}}
  confidence NUMERIC(3,2),
  ts TIMESTAMPTZ,
  labeler_id UUID                      -- NULL for implicit; user_id of human labeler otherwise
);
```

**Aggregation rules:**
- Multiple labels on the same target are kept (never overwritten); training pipelines compute a weighted ensemble using `confidence` and source priors.
- Implicit signals get a low default confidence (0.3) and require `weight` boost from `outcome_signals` (e.g., a theme that was both accepted *and* appeared in a widely-shared deck gets effective confidence ~0.7).
- Explicit labels carry their labeler's prior (computed from inter-rater agreement against the golden set during onboarding).
- The improvement dataset filters labels by minimum confidence (default 0.5) per training-task requirements.

### Labeling UI

Ship a lightweight in-app labeling surface (Phase 3) so design partners and internal raters can label real outputs against the current rubric. Without this, explicit labels stay at zero and the validation set ages out. A dedicated `/admin/label` route, behind a feature flag, presents random samples from `decision_snapshots` and writes `quality_labels` rows.

## Data warehouse + curation pipeline

Aurora is OLTP. For analytics queries (dimension slicing, dataset construction, eval scoring) we need an OLAP layer. The proposal:

```
Aurora (OLTP, source of truth)
  │
  │ Logical replication / CDC (Debezium → Kinesis)
  ▼
S3 Parquet (partitioned by month + table; columnar, cheap, append-only mirror)
  │
  ├─▶ Athena (ad-hoc SQL over Parquet — analyst queries, dataset construction)
  │
  └─▶ dbt models in Aurora read replica (curated tables: dim_user, dim_conference,
                                          fact_decisions, fact_outcomes, agg_quality_by_dimension)
        │
        ▼
   `datasets` registry (Aurora) ←─── promoted dataset versions, with manifest in S3
        │
        ▼
   LangSmith Dataset (mirror) — for eval-orchestration UX
```

### Why this stack

- **Aurora + read replica + dbt** scales easily to ~10M-row fact tables with sub-second analyst queries. Sufficient through year 2.
- **S3 Parquet** is our long-term archive (cheap, queryable forever via Athena), insurance against Aurora cost growth, and the substrate for any heavy training-data preprocessing (Spark/Ray jobs read Parquet directly).
- **Athena** is pay-per-query and zero-ops; sufficient for the analyst workload until the data scientist on staff (year 2+) wants Snowflake/Databricks.
- **No Snowflake / BigQuery in year 1.** Overkill, expensive, and dbt-on-Aurora handles the workload.

### Curation pipeline

A nightly job (Inngest or simple cron-on-Lambda):

1. **Mirror** new Aurora rows to S3 Parquet (Debezium-style CDC; falls back to a watermarked SELECT for tables without LSN tracking).
2. **Run dbt models** on the read replica to refresh:
   - `dim_user` (user × audience defaults × prior project history aggregates)
   - `dim_conference` (year × type × field × scale × format, joined to `conference_corpus`)
   - `fact_decisions` (one row per `decision_snapshots` decision, joined to inputs)
   - `fact_outcomes` (one row per outcome signal, joined to its originating decision)
   - `agg_quality_by_dimension` (rollup: avg quality score per user-segment × conference-segment)
3. **Promote candidate dataset rows** — e.g., the regression dataset's nightly addition rule is "rows from the last 24h where the deck was shared AND no slides were heavily edited AND no thumbs-down."
4. **Snapshot the dataset** when row count crosses a threshold, write the immutable manifest to S3, register in `datasets` table, mirror to LangSmith.

A coverage report ships to Slack weekly: row counts per dataset, label coverage by `(audience_segment × conference_type)` matrix, gaps highlighted in red. **Coverage gaps are roadmap inputs** — they tell us which user/conference segments need more design partners or more aggressive labeling.

## Eval harness

### CI-integrated, not ad-hoc

LangSmith's eval UI is fine for exploratory comparisons. For deploy gates, we need eval as code, in CI, with a clear pass/fail contract.

```
On every PR that touches:
  apps/agent/src/**, apps/agent/skills/**, apps/agent/prompts/**,
  configs/model_pins.yaml, configs/harness_profiles.yaml

CI runs:
  1. pytest                            # functional correctness
  2. eval_runner --dataset golden-v3   # fast smoke; ~50 examples; ~3 min
  3. eval_runner --dataset regression-v17 # full regression; ~5000 examples; ~30 min, parallelized
  4. eval_runner --dataset adversarial-v9  # known-failure protection; ~200 examples; ~5 min

Pass criteria (configurable per dataset):
  - golden-v3:        zero regressions (binary)
  - regression-v17:   no per-dimension regression > 5% AND no overall regression > 2%
  - adversarial-v9:   zero new failures vs. last main-branch eval

Output:
  - PR comment with score diffs vs. main, per-dimension breakdown, links to the worst regressions
  - `eval_runs` row written to Aurora with PR number, model version, all scores
  - LangSmith experiment created and linked from the PR comment
  - On FAIL, merge blocked unless `eval-override` label is set with reviewer approval + justification
```

Eval scoring rubric (pluggable per dataset):

- **Theme-quality eval**: per-candidate score on `(audience_fit, novelty, evidence_density, specificity)`. Computed by an LLM-judge using the golden rubric, calibrated against expert-labeled subset. Aggregate score = weighted dimensional average.
- **Evidence-grounding eval**: each generated insight cross-checked against its claimed evidence; deduction for ungrounded or hallucinated refs.
- **End-to-end deck eval**: full pipeline replay, scored by the LLM-judge against the rubric on the resulting deck outline.

LLM-judge calibration is itself a recurring task — run the judge against the human-labeled validation set monthly; if Cohen's κ vs. expert labels drops below 0.7, retrain or upgrade the judge prompt.

### Production eval (canary)

In addition to PR-time eval, run the golden set against the **production model and prompt versions every 6 hours**. Drift in production scores (model provider silently changes behavior, upstream API quality fluctuates) shows up in a dashboard and pages on > 5% drift over 24h. This is what catches "Bedrock changed something" before users do.

## Year-2 differentiator candidates

These are the paths the data above unlocks. They're not products yet — they're optionality. The point of the capture work is that **any of these become possible without a retroactive backfill**.

### 1. Quality classifier (highest leverage, lowest novelty)

Train a small model to predict `P(theme accepted by user | user_dim, project_dim, conference_dim, theme_features)`. Inputs are the `decision_snapshots.candidates` array; targets are the `decision_snapshots.user_response` field, weighted by `outcome_signals`.

**Use:** rerank the orchestrator's theme proposals before the user sees them. If we generate 5 candidates and the classifier predicts 3 will be rejected, rewrite or drop them before display. Cuts theme-rejection rate, increases trust.

**Data needed:** ~5K decision snapshots with user responses + lagged outcomes. Achievable by end of Phase 4 if instrumentation is correct. Classifier itself is a ~50M-param transformer; trains in hours on a single GPU; inference cost is negligible compared to a Claude call.

**Risk:** if poorly trained, becomes a regressive filter that homogenizes outputs ("the model only proposes themes it predicts will be accepted, so the user never sees creative outliers"). Mitigation: classifier is a *reranker*, not a *filter*; always show one outlier with low predicted-acceptance.

### 2. Fine-tuned theme-discovery sub-agent

Fine-tune a smaller open-weight model (Llama 3.x 8B / Mistral 7B / Qwen 3 14B) on `(user_dim + project_dim + conference_dim + raw_evidence) → user-accepted-theme` examples extracted from `decision_snapshots`.

**Use:** replace the `theme-discovery-agent`'s LLM call with the fine-tuned model. ~10–20× cheaper inference, plausibly better quality on the user/conference distribution we serve.

**Data needed:** ~10K accepted-theme examples across enough dimension coverage that the model doesn't catastrophically forget on edge cases. Probably mid–year 2.

**Risk:** fine-tuned models drift from the base model's broader capabilities; an evidence-checker call from inside the fine-tuned theme generator may hallucinate. Mitigation: fine-tune only the *generation* step; keep the *checking* step on a frontier model.

### 3. Retrieval index over historical "good decks"

Build a vector index over `decision_snapshots` rows where the resulting deck scored well by combined implicit + explicit signals. At theme-discovery time, retrieve k-nearest historical good decks for the current `(user × conference × audience)` profile and inject as few-shot examples into the prompt.

**Use:** RAG-as-personalization. The model "remembers" how good decks looked for similar contexts.

**Data needed:** ~2K good-deck examples + the embeddings (cheap to recompute monthly). Achievable by end of Phase 4.

**Risk:** retrieval contamination — feeding back the model's own outputs as good examples reinforces its biases. Mitigation: retrieval candidates require explicit-label confirmation (not just implicit acceptance).

### 4. DPO / preference optimization on theme proposals

The `decision_snapshots.candidates` array is direct preference data: chosen vs. rejected, with the same context. This is the cleanest possible input to Direct Preference Optimization (DPO) or related methods.

**Use:** preference-train the orchestrator's theme-proposal step on ~50K (chosen, rejected) pairs. Lowest-friction path from data to an aligned generator.

**Data needed:** ~50K pairs. Year 2.

**Risk:** the same homogenization risk as #1. Mitigation: include a diversity-preserving regularizer in the DPO objective.

### 5. Audience-conditioned generation models

Train per-audience-segment adapters (LoRA or similar) on the deck-generation step, conditioned on detected audience profile. Lets the same base model produce dramatically different outputs for "engineering team" vs. "C-suite" without prompt engineering.

**Use:** highest-novelty differentiator. "Confitt knows your audience" becomes a real product claim, not marketing.

**Data needed:** ~5K examples per audience segment with explicit audience metadata. Need design partner support to seed diverse audience types early.

### 6. Conference-specific priors as a model input

Use the `conference_corpus` rollups as structured prompt context: "this is NeurIPS 2027; in the last 3 years the dominant themes were X, Y, Z; common audience confusions were A, B." The current plan reads this; year 2 we can train the model to actually use the structure (e.g., explicit attention over corpus entries).

**Use:** conference-aware generation that knows what's stale vs. fresh in this specific community.

## Governance

| Concern | Decision |
|---|---|
| **Retention** | `agent_run_transcripts` for training-TOS-eligible runs: indefinite. For non-eligible: 90 days. `decision_snapshots`: indefinite for eligible, 180 days otherwise. `outcome_signals`: indefinite. `quality_labels`: indefinite. `feedback_events`: 2 years rolling. PII-flagged rows: 30 days hard cap regardless of source. |
| **Immutability** | Datasets versioned and immutable. Aurora rows append-only via INSERT-only RLS policies; "deletes" are a separate `tombstoned` flag column. Hard delete only via the GDPR purge job. |
| **Lineage** | Every dataset row carries a content hash + source row IDs. Every `eval_runs` row references its dataset version. Every model deployed in prod has its training-data dataset version recorded in `model_versions`. End-to-end lineage from "this prediction" → "the eval that approved this model" → "the dataset version it was evaluated against" → "the source rows in that dataset". |
| **Privacy** | PII detection on every `quality_labels` and `decision_snapshots.user_response` insert; flagged rows excluded from training pipelines by default. Per-org salt for hashing recipient identities. GDPR delete cascades to all data tables; aggregated rollups in `conference_corpus` are k≥5 anonymized so they survive deletes legally. |
| **TOS** | The aggregated-training clause already in the plan is the legal foundation. Add explicit clauses for: (a) retention of run transcripts for training, (b) cross-user pattern aggregation in `conference_corpus`, (c) right to construct fine-tuned models from anonymized data. Without these, this entire roadmap is off the table. |
| **Access control** | Aurora training-data tables are accessible only to the agent service role and the data-science role (created in year 2). No human reads raw transcripts without an audit-logged justification. The dbt-curated tables that aggregate to k≥5 are accessible to all engineers. |

## Phase plan integration

What lands when, mapped to the phases in `docs/plan.md`:

**Phase 0 (now)** — schemas defined and migrations written, even though no rows yet:
- `agent_run_transcripts`, `decision_snapshots`, `outcome_signals`, `datasets`, `eval_runs`, `quality_labels` table DDL.
- S3 bucket `confitt-data-warehouse/` with monthly-partition layout reserved.
- Decision: data-warehouse stack = Aurora read replica + dbt + S3 Parquet + Athena.
- TOS draft includes all training-related clauses.

**Phase 1 (auth + uploads)** — write paths live before any agent ships:
- `agent_run_transcripts` write-behind queue from the OTel callback handler.
- `feedback_events` already in plan; this phase adds `decision_snapshots` writes from the (stub) interrupt code path.
- TOS live in production; signup gated on consent.
- Production eval cron stub exists (no datasets yet, but the wiring works).

**Phase 2 (agent skeleton)** — capture starts in earnest:
- Real `agent_run_transcripts` rows from real agent runs.
- First version of `golden-v0` — 20 hand-curated examples by founder + first eng lead.
- Eval runner exists as a CLI; not yet a deploy gate.

**Phase 3 (synthesis + interrupts)** — counterfactuals + outcome attribution:
- `decision_snapshots.candidates` populated with all theme alternatives.
- Nightly outcome attribution job lands; `outcome_signals` start accumulating.
- Replay harness (mock-tool mode) shipped; replay smoke test in CI.
- First `regression-v0` dataset built from Phase 2 production runs that scored well.
- Eval runner becomes a PR-time check (advisory; not yet blocking).
- In-app labeling surface live for design partners.

**Phase 4 (polish + corpus flywheel)** — eval becomes a deploy gate:
- `regression` eval is a hard merge block.
- Production eval cron runs every 6h against `golden`; alerts on drift.
- Live-tool replay shipped (used sparingly).
- First version of the LLM-judge calibrated against expert labels.
- Coverage dashboard ships; weekly Slack report.

**Year 2** — differentiator candidates become projects:
- Quality-classifier prototype trained from accumulated `decision_snapshots` (target: end of Q1).
- Fine-tuning experiments on theme-discovery sub-agent (target: end of Q2).
- Retrieval-augmented theme generation in production (target: end of Q3).
- DPO on orchestrator's theme-proposal step (target: end of Q4).

## Open questions

1. **Should we use a vector DB (Pinecone, Weaviate) or pgvector for the retrieval index?** pgvector keeps everything in Aurora and is free; dedicated vector DBs scale better past ~50M vectors. Defer until we know the size.
2. **How do we handle TOS changes for users who signed up under v1 of the TOS?** Either grandfather them out of training (legally safe, data-loss expensive) or require re-consent (UX friction). Probably grandfather + nudge re-consent at next login.
3. **Do design partners have data-use opt-outs that override aggregated training?** Likely yes for enterprise. Need a per-org `training_eligible` flag on `agent_runs`.
4. **What's the threshold for promoting a row from production to the regression dataset?** Suggest: implicit acceptance + share + no thumb-down + no slide edits > N% chars. Calibrate against the validation set.
5. **Who owns the labeling rubric?** Founder + first eng lead initially; year 2, hand off to a quality lead.
6. **At what data volume do we hire a dedicated data scientist?** Suggested trigger: `decision_snapshots` row count > 5K AND `outcome_signals` > 10K, OR an enterprise customer's data-use clause requires a named accountable role.

## Cross-references

- Schema additions land in the data-model section of `docs/plan.md`.
- Phase plan additions update the phase descriptions in `docs/plan.md`.
- TOS clause requirements feed into `docs/legal/tos-requirements.md` (created Phase 0; not part of this plan).
- The data-warehouse infrastructure feeds back into `docs/cost-reduction-roadmap.md` — Athena/dbt are cheap in year 1 but the read-replica scaling story should be revisited in year 2.
- Year-2 differentiator candidates are the input to a future `docs/year-2-product-roadmap.md` once we hit the data thresholds.

The architectural cost of doing this right is small. The cost of *not* doing it right is that in year 2 we look at what we have, realize the rows can't be joined back to the user/conference/outcome dimensions we need, and discover the year-2 differentiator was foreclosed by year-1 instrumentation choices we never reconsidered.
