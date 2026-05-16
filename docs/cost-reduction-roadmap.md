# Cost-reduction roadmap (year 2+)

**Companion to `docs/plan.md`.** The architecture plan is deliberately buy-heavy: solo-engineer-with-AI-assistance leverage collapses on platform engineering, and year-1 infra is a rounding error against an engineer's loaded cost. This document captures the in-housing candidates we revisit **once we have more human capital** (a second engineer, or an SRE, or a platform hire) and have validated product-market fit. It is the answer to "what could we be paying less for once it's worth our time?"

## Premise

Three things change in year 2 that move the build-vs-buy line:

1. **Engineering capacity is no longer scarce.** A second engineer means ~40 hr/wk of net new bandwidth that didn't exist before. Tasks that would have eaten 10% of solo capacity become a 1-week sprint for a dedicated person.
2. **Product wedge is validated.** We know which features are load-bearing for retention, so the risk of an in-housing project taking attention off product is lower.
3. **Usage volume amplifies vendor markup.** The vendors we buy in Stage 1 charge per-seat or per-event; their unit economics become unfavorable above a few thousand users.

The framework: **trigger conditions** (volume / org-size threshold), **savings estimate** (per month at the trigger), **engineering cost estimate** (one-time + ongoing), **reversibility** (can we go back?), and **regression risk** (what breaks if this goes wrong?).

## Decision framework

Before greenlighting any of the below, ask:

1. **Has the vendor become more than 2% of revenue at our current ARR?** If no, ignore — there's almost always a higher-leverage product investment.
2. **Is the in-housing reversible?** If we run our own X for six months and hate it, can we go back to the vendor in a week? Cheap-to-reverse migrations earn the green light easier.
3. **Does it free a wedge feature?** If the in-housing also unlocks something the vendor's API can't do (custom eval views, deeper telemetry into the agent), the calculus is much better.
4. **Is there a Stage-3 enterprise customer demanding it?** Single-tenant deployment, EU data residency, BAA-grade isolation — these are deal-blockers that flip the math regardless of cost.

**Never in-house** regardless of scale: auth (WorkOS), error tracking (Sentry), billing (Stripe), DNS (Route53/Cloudflare). The blast radius of getting these wrong dwarfs any savings.

## Ranked candidates

Ordered by net expected value at year-2 scale. The top items are about real money; the bottom items are mostly about strategic posture.

### 1. Transcribe → self-hosted Whisper

**Trigger:** monthly Transcribe spend > $2K, or > ~2,000 active users.
**Savings:** Transcribe is $0.024/min Standard, $0.048/min Medical. At 2 hr/user/wk × 8,000 users = ~64K min/wk = ~$6K/wk. Self-hosted Whisper (large-v3 or distil-large-v3) on Modal H100 = ~$0.002/min realized. **~12× savings, ~$5K/wk = ~$20K/mo recovered.**
**Engineering cost:** 2–3 weeks for one engineer. Container packaging, batch-vs-streaming choice, speaker-diarization layer (pyannote), output schema parity test against current `transcribe-agent` contract. Ongoing: model upgrades, cost/quality monitoring.
**Reversibility:** **High.** `transcribe-agent` already has a provider abstraction (it calls a host tool, not Transcribe directly). Flip a feature flag, fall back to Transcribe immediately if quality regresses.
**Regression risk:** Medium. Speaker diarization quality differs; eval corpus must include diarization labels before cutover.
**Recommendation:** **First to do.** Biggest line item, lowest reversibility risk, no enterprise dependency.

### 2. LangGraph Cloud → self-hosted LangGraph Platform

**Trigger:** an enterprise customer requires single-tenant deployment (Stage 3 pivot, not pure cost), **OR** LangGraph Cloud spend exceeds ~$2K/mo from per-run charges at scale.
**Savings (cost-driven case):** LangGraph Cloud Plus is ~$370/mo base + per-run costs. At high run volume, self-hosted on existing Fargate/EKS = ~$50–100/mo infra + ~5–10 ops hr/mo. **Net ~$200–300/mo at single-cluster scale**; the math gets better if we're already operating LGTM-style observability in-house.
**Engineering cost:** Stage 3 pivot is ~2 weeks because the Terraform module already exists (`compute/langgraph_self_hosted/`) — Phase-0 deliberately kept it deploy-validated. Net: 1–2 weeks of hardening + runbooks.
**Reversibility:** Medium. The `langgraph-sdk` client points at either endpoint, so the application code doesn't change. The hard part is migrating live run state — best to schedule a maintenance window.
**Regression risk:** Medium-high if not careful. The blast radius of a bad LangGraph version upgrade is "all agent runs broken." LangSmith integration also requires more glue.
**Recommendation:** **Do for enterprise demand, not for cost.** The $300/mo saved is not worth a solo engineer's attention; with a platform engineer on staff and an enterprise contract on the table, it's a Tuesday.

### 3. Aurora provisioned → Reserved Instances or right-sized Serverless v2

**Trigger:** Aurora baseline > $200/mo (basically anytime we have steady traffic).
**Savings:** Reserved Instances are 40–60% off list price for 1-year commitments; Serverless v2 right-sizing (set min ACU to 0.5 for low-volume periods) can save 30–40% if traffic is bursty. **~$100–300/mo recovered at year-2 scale.**
**Engineering cost:** Half-day. Reserved Instance purchase is a CLI call; Serverless v2 tuning is a Terraform change.
**Reversibility:** RIs are 1-year locked — partially refundable but lossy. Serverless v2 is fully reversible.
**Regression risk:** Low. RI is identical compute; Serverless v2 just changes the scale floor.
**Recommendation:** **Do early in year 2.** Cheapest, fastest, lowest-risk savings. Pair with read-replica analytics offload if `feedback_events` rollup queries start affecting OLTP latency.

### 4. NAT Gateway data processing → expand VPC interface endpoints

**Trigger:** NAT data-processing line on AWS bill > $200/mo (basically when S3/Bedrock traffic gets significant).
**Savings:** Every GB through NAT costs $0.045; every GB through a VPC endpoint costs $0 (just the per-hour endpoint fee). At high volume, NAT data-processing dominates. **$200–600/mo recoverable** by routing Bedrock, Anthropic API (via PrivateLink if available), and S3 traffic exclusively through VPC endpoints.
**Engineering cost:** 1–2 days. Add interface endpoints, update Modal sandbox egress allowlist, verify nothing relies on NAT routing.
**Reversibility:** **Total.** Endpoints can be removed in seconds.
**Regression risk:** Low. Worst case: a service stops resolving an endpoint and we add a fallback DNS entry.
**Recommendation:** **Do alongside #3.** Pure infrastructure win, no product impact.

### 5. Textract → Tesseract + commercial-OSS layout model

**Trigger:** monthly Textract spend > $1K (annual ~$12K).
**Savings:** Textract is $1.50/1000 pages for synchronous DocumentAnalysis; $0.60/1000 for just text. Tesseract is free; layout-aware OSS models (LayoutLMv3, docTR) run for the cost of inference. On Modal, ~$0.0002/page realized. **~7× savings at high volume.**
**Engineering cost:** 3–4 weeks. Textract handles complex layouts (tables, forms) well; matching that quality requires careful model selection plus a re-OCR pipeline for low-confidence outputs. The current `ocr-agent` + `ocr-cleanup` skill already does post-processing — extend that.
**Reversibility:** High. Same provider abstraction as #1.
**Regression risk:** Medium-high. Slide-photo OCR is the input to every downstream insight; quality regressions are felt across the product. Strong eval corpus required.
**Recommendation:** **Do after #1.** Higher engineering cost, similar leverage. Whisper has a clearer quality benchmark than slide OCR.

### 6. Resend → SES (for high-volume marketing; transactional stays)

**Trigger:** monthly Resend spend > $200/mo, which roughly means > ~100K emails/mo (Resend Pro is $20/mo for 50K).
**Savings:** SES is $0.10/1000 emails (~$10/mo for 100K). **~$190/mo at the trigger.**
**Engineering cost:** Half-day if we keep the Resend abstraction we already built (it has an SES fallback adapter from Phase 1). Just flip the flag for marketing email; transactional stays on Resend because deliverability matters more than the cost difference.
**Reversibility:** Total.
**Regression risk:** Marketing-list deliverability is finicky; warm the SES sending identity gradually.
**Recommendation:** **Only if marketing volume explodes.** Transactional volume stays cheap on Resend.

### 7. LangSmith → in-house trace UI on Tempo

**Trigger:** LangSmith spend > $1K/mo **AND** we have a platform engineer who can build a custom agent-trace UI.
**Savings:** LangSmith team plan + trace ingestion scales to $1–2K/mo at significant volume. Tempo is free if we already self-host LGTM. **$1–2K/mo recoverable.**
**Engineering cost:** 6–8 weeks for a usable agent-trace UI. **Significant.** This is product engineering masquerading as cost reduction; only pursue if the in-house UI also unlocks views the LangSmith UI can't (e.g. cost-per-deck heatmaps, theme-extraction-confidence drilldowns, sub-agent ROI dashboards).
**Reversibility:** High in terms of data (everything is in OTel format) but the muscle-memory loss of LangSmith Studio is real.
**Regression risk:** High during transition.
**Recommendation:** **Probably never.** The product engineering opportunity cost is enormous; LangSmith Studio is genuinely good. Revisit only if pricing fundamentally changes.

### 8. Grafana Cloud → self-hosted LGTM in VPC

**Trigger:** Grafana Cloud spend > $500/mo, **OR** Stage-3 enterprise customer demands data-in-VPC.
**Savings:** Self-hosted Tempo + Mimir + Loki on a t4g.medium tier costs ~$40/mo infra + ops time. Grafana Cloud Pro starts at $19/mo but scales fast at our metric/log volume. **$200–800/mo at year-2 scale.**
**Engineering cost:** 1–2 weeks for initial deploy + alerting parity. Ongoing: 2–4 hr/wk maintenance, version upgrades, capacity planning.
**Reversibility:** Medium. The OTel collectors don't care; the dashboards have to be re-imported.
**Regression risk:** Medium. Self-hosted observability has the classic "the observability system is down so we can't see why production is down" failure mode.
**Recommendation:** **Do only when Stage-3 enterprise forces it.** The Terraform path already exists (`enable_grafana_self_hosted = true`); we keep the option warm. Pure cost-driven self-hosting is rarely worth the ongoing tax.

### 9. Modal → in-house Firecracker/EKS sandbox runner

**Trigger:** Modal spend > $3K/mo, basically only at very large scale.
**Savings:** Modal charges ~$0.000033/CPU-sec + memory. Raw EC2 + Firecracker is ~5–8× cheaper at sustained utilization, but only if utilization is sustained. **~$2K/mo at the trigger threshold.**
**Engineering cost:** 6–12 weeks. Sandbox isolation is a deep specialty; gVisor/Firecracker pool management, cold-start optimization, security hardening, and ongoing kernel-CVE response are all non-trivial. This is the highest engineering-cost item on this list.
**Reversibility:** High in code (same abstraction), but the operational lift to retire the in-house pool is significant.
**Regression risk:** **Very high.** A sandbox-escape bug in our own implementation is a P0 security incident. Modal carries that risk for us today.
**Recommendation:** **Almost never.** Only if a customer-specific compliance requirement (e.g. FedRAMP) forces it. Even then, prefer LangSmith microVM sandboxes or Daytona as alternatives before rolling our own.

### 10. Tavily → Brave Search (or self-hosted SearXNG) for lateral search

**Trigger:** Tavily spend > $300/mo (~60K queries/mo, roughly 3000+ active runs).
**Savings:** Tavily basic is ~$0.005/query, advanced ~$0.008. Brave Search Pro is ~$0.003/query and has its own independent index. Self-hosted SearXNG fronting Brave + Mojeek + Marginalia is ~$0.001/query realized (basically just compute) but adds ops burden. **~$200–500/mo at the trigger threshold.**
**Engineering cost:** Trivial for Brave — the `SearchProvider` abstraction already has `BraveProvider` registered as a fallback from Phase 0; promote it to the default by flipping `SEARCH_PRIMARY=brave` and re-running the eval suite to confirm no quality regression on the lateral-search benchmark. ~1 day. SearXNG self-host is a 1–2 week project plus ongoing maintenance.
**Reversibility:** **Total** for Brave (env var flip). SearXNG is medium (data layer fine, ops layer needs decommissioning).
**Regression risk:** Brave's index is different from Tavily's; the LLM-judge eval on the `search-quality` dataset must show parity before cutover. Quality on long-tail conference recap blogs is the bit that varies most.
**Recommendation:** **Promote Brave to primary in Year 2 if Tavily price/quality drift makes the math work.** Self-hosted SearXNG only if data sovereignty (enterprise) or extreme volume forces it. Keep Tavily registered as a fallback flip even after promotion — provider diversity is operational insurance.

Adjacent search (Exa) has no good alternative at present; keep it regardless of cost.

### 11. Bedrock + Anthropic → strategic mix with open-weight models

**Trigger:** continuous, regardless of stage. Already supported by the `LLMProvider` abstraction.
**Savings:** Per-token economics shift across providers; open-weight models on Bedrock (Llama 3.x, Mistral) or via Together/Fireworks can run 5–20× cheaper for narrow sub-agents like `evidence-checker-agent` or `session-summarizer-agent`. **Variable savings, potentially substantial** if we route 30–50% of sub-agent calls to cheaper models.
**Engineering cost:** Per sub-agent: ~3 days to build eval coverage, swap the model pin, verify regression-free. The provider abstraction already exists.
**Reversibility:** Total.
**Regression risk:** Per sub-agent: low if eval coverage is good.
**Recommendation:** **Ongoing optimization, never a project.** Pick one sub-agent per quarter, run an eval bake-off, commit. This is normal product hygiene, not a roadmap item.

## Things to never in-house

- **Auth (WorkOS).** Building SSO connectors for every enterprise IdP is a years-long project. Pay forever.
- **Error tracking (Sentry).** Group-by-stack, source maps, release tracking — buying these is always cheaper than building.
- **Billing (Stripe).** Subscription lifecycle, dunning, tax compliance, payment-method handling. Pay forever.
- **DNS (Route53 / Cloudflare).** Critical-path service we should never operate.
- **TLS certificate management (ACM).** Free, automatic. There is no upside.

## Year-2 trigger summary

In rough chronological order of when these triggers are likely to fire:

1. **Q1 year 2** — Aurora RIs (#3), VPC endpoint expansion (#4). Cheap, fast, no risk.
2. **Q2 year 2** — Whisper migration (#1) — biggest savings, decent engineering investment.
3. **Q3 year 2** — Textract migration (#5) if volume justifies; Tavily → Brave primary swap (#10) if search-quality eval allows.
4. **Year 3+** — Stage-3 single-tenant pivot (#2, #8) when the first enterprise contract requires it.
5. **Ongoing** — LLM provider optimization (#11) as normal eval hygiene.

The deliberately-defaulted-to-buy decisions in `docs/plan.md` give us 12–18 months of focus on product. This roadmap is what we look at on the day a second engineer starts — not before.
