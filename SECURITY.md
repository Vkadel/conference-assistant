# Security Policy

## Supported versions

Confitt is in **research prototype** phase. There is no stable release line; security fixes
land on `main` and are not backported. If you are running a fork or a tag, please first
update to the latest `main` and confirm the issue still reproduces.

## Reporting a vulnerability

**Please do not open a public GitHub issue for security reports.**

Use one of the following private channels:

1. **GitHub Security Advisories** — preferred.
   [Open a draft advisory](../../security/advisories/new) on this repository. The maintainers
   are notified privately and can collaborate with you on a fix in a private fork before
   public disclosure.
2. **Email** — `virginiakadel@gmail.com` with subject `[confitt-security]`.

Please include:

- A description of the issue and the impact you observed.
- Reproduction steps (sample input, expected vs. actual behaviour).
- The commit SHA or branch you reproduced against.
- Optionally, a suggested fix or mitigation.

We aim to acknowledge reports within **72 hours** and to ship a fix or mitigation within
**14 days** of triage for high-severity issues. Lower-severity issues may take longer.

## Scope

Confitt's threat model is documented in [`docs/plan.md`](docs/plan.md) § *Security model*
and summarised in [`AGENTS.md`](AGENTS.md) § *Security model (the short version)*. The
prototype treats every uploaded artifact and every external URL as
**adversary-controllable** — slide photos contain text, fetched URLs contain HTML,
transcripts contain speech. The mandatory invariants are:

- Tagged untrusted content (`<untrusted_external>` wrapping around any text reaching
  the model from outside the user turn).
- Capability gating on the tool router — `fetch_url` / `web_search` / `execute` /
  external writes are denied in any turn that already saw untrusted content.
- Action-binding interrupts for side-effecting tools.
- SSRF defence in `safe_fetch`: pinned DNS, IP allowlist denying RFC1918 +
  169.254/16 + ::1, max 3 redirects, 5 MiB body cap, re-validate per hop.

**In scope** for security reports:

- Bypasses of the invariants above (prompt-injection that exfiltrates data,
  capability-gating bypass, SSRF, sandbox escape, secret leakage).
- Authentication / authorisation issues if and when multi-tenant code paths exist.
- Insecure-defaults that a typical operator would not catch in a self-hosted deploy.
- Vulnerabilities in dependencies that are exploitable through Confitt's surface.

**Out of scope:**

- Issues that require a privileged local position (the prototype is single-user, runs on
  the operator's laptop).
- DoS via excessive cost (the cost-cap envelope and `ModelCallLimitMiddleware` are the
  defence; reports of "I can spend a lot of money if I have valid keys" are not
  vulnerabilities).
- Reports against the search providers (Tavily, Exa, Jina), the LLM providers
  (Anthropic, OpenAI, Google, Ollama), or other third-party APIs — please report
  directly to the vendor.
- Reports against `langgraph dev` running in the optional Studio mode — this is a
  developer-only path documented as such.

## Handling of secrets in commits

`gitleaks` and `detect-private-key` run in the pre-commit hook chain (see
`.pre-commit-config.yaml`). If you accidentally commit a secret:

1. Rotate the secret immediately at the issuing provider.
2. Open a private report through the channels above so we can coordinate any
   history rewrite if the leak reached `main`.

## Acknowledgements

We are happy to credit reporters in release notes once a fix has shipped, unless you
prefer to remain anonymous.
