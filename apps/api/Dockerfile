# syntax=docker/dockerfile:1.7
#
# Confitt API container image.
#
# Three-stage build:
#   1. design-styles — clones VoltAgent/awesome-design-md once at a pinned
#      ref and stashes just the design-md subtree.
#   2. embedding-model — fetches bge-base-en-v1.5 (~420 MB) from HuggingFace.
#      Lives in its own stage so the layer is cache-reused across rebuilds
#      and so the download tools don't bloat the runtime image.
#   3. runtime — Python 3.13 with uv, copies in API source + pre-fetched
#      design-styles + pre-fetched model. No network at run time (pods with
#      strict egress / read-only RFS are fine).
#
# Build (from repo root):
#   docker build -f apps/api/Dockerfile -t confitt-api:dev .
#
# With HF auth (rate-limit insurance or gated models):
#   docker build --secret id=hf_token,env=HF_TOKEN -f apps/api/Dockerfile -t confitt-api:dev .
#
# Bump the catalog or model ref:
#   --build-arg DESIGN_STYLES_REF=<sha>
#   --build-arg EMBEDDING_MODEL_REPO=BAAI/bge-base-en-v1.5

# ─── stage 1: pull design-styles catalog ───────────────────────────────────
FROM alpine/git:2.45.2 AS design-styles
ARG DESIGN_STYLES_REPO=https://github.com/VoltAgent/awesome-design-md.git
ARG DESIGN_STYLES_REF=main
WORKDIR /work
RUN git clone --depth 1 --branch "${DESIGN_STYLES_REF}" "${DESIGN_STYLES_REPO}" repo \
    && mv repo/design-md /design-styles \
    && rm -rf repo

# ─── stage 2: pull embedding model ─────────────────────────────────────────
FROM python:3.13-slim AS embedding-model
ARG EMBEDDING_MODEL_REPO=BAAI/bge-base-en-v1.5
# Pinning to a specific revision is recommended for reproducibility. Bump
# this when intentionally upgrading the model. `main` is fine for dev.
ARG EMBEDDING_MODEL_REVISION=main
RUN pip install --no-cache-dir "huggingface_hub>=0.27.0"
# `--secret id=hf_token,env=HF_TOKEN` mounts the token at /run/secrets/hf_token
# WITHOUT baking it into a layer. Falls back to anonymous if unset.
RUN --mount=type=secret,id=hf_token,required=false \
    set -eux; \
    HF_TOKEN="$(cat /run/secrets/hf_token 2>/dev/null || true)"; \
    HF_TOKEN="${HF_TOKEN}" python -c "\
from huggingface_hub import snapshot_download; \
import os; \
snapshot_download( \
    repo_id='${EMBEDDING_MODEL_REPO}', \
    revision='${EMBEDDING_MODEL_REVISION}', \
    local_dir='/model', \
    token=os.environ.get('HF_TOKEN') or None, \
    allow_patterns=['*.safetensors', 'config*.json', 'tokenizer*', \
                    'vocab.txt', 'special_tokens_map.json', 'modules.json', \
                    'sentence_bert_config.json', '1_Pooling/*', \
                    '2_Normalize/*', 'README.md'], \
)"

# ─── stage 3: runtime ──────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime

# uv (matches the dev workflow). Pinned to a stable version; bump as needed.
COPY --from=ghcr.io/astral-sh/uv:0.5.9 /uv /uvx /usr/local/bin/

# ffmpeg + libpq for psycopg are runtime deps (audio extraction + DB driver).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libpq5 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy the workspace pyproject + lock first so `uv sync` cache is reusable
# across iterations of API source changes.
COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml ./apps/api/pyproject.toml

# Now copy the API source + workspace metadata for `uv sync --frozen`.
COPY apps/api ./apps/api

# Install runtime deps (no dev extras).
RUN uv sync --frozen --package confitt-api --no-dev

# Bake the design-styles catalog at the path the config defaults to.
# Read-only — never written to at runtime. Refresh by rebuilding the
# image with a bumped DESIGN_STYLES_REF.
COPY --from=design-styles /design-styles /app/design-styles

# Bake the embedding model. Same pattern as the catalog — read-only,
# refresh by rebuilding. ~420 MB on disk, in its own layer so a code-only
# rebuild reuses this layer from cache.
COPY --from=embedding-model /model /app/models/bge-base-en-v1.5

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    CONFITT_DESIGN_STYLES_ROOT=/app/design-styles \
    CONFITT_EMBEDDING_MODEL_PATH=/app/models/bge-base-en-v1.5

EXPOSE 8000

# Non-root runtime user. Pods often set `runAsNonRoot: true`; we ship
# compatible by default.
RUN useradd --create-home --shell /bin/bash --uid 10001 confitt \
    && chown -R confitt:confitt /app
USER confitt

CMD ["uvicorn", "confitt_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
