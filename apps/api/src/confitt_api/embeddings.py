"""Local sentence-transformer embedder for image-analysis semantic search.

Uses `BAAI/bge-base-en-v1.5` (768 dims, ~440 MB) loaded from a project-
local path so the container image is self-contained and the prototype
works offline once set up. The model file lives at
`./models/bge-base-en-v1.5/` locally (populated by
`make sync-embedding-model`) and at `/app/models/bge-base-en-v1.5/` in
the Docker image (baked by the builder stage).

BGE retrieval gotcha: documents and queries embed differently. Documents
have no prefix; queries are prefixed with
"Represent this sentence for searching relevant passages: ". Without
this, recall drops noticeably. Both `embed_documents` and `embed_query`
handle their respective sides; callers pick the right one.

Loading is lazy — the SentenceTransformer constructor is the heaviest
import (~3 s + RAM), so we defer until the first embed call. Subsequent
calls share the loaded model via a process-level singleton. Apple
Silicon MPS is auto-detected; everywhere else falls back to CPU.
"""

from __future__ import annotations

import logging
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

EMBEDDING_DIMS = 768
"""Vector dimensionality. Must match the schema column type
`vector(768)` declared in the alembic migration. Changing models means a
migration + full re-embed."""

_BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_load_lock = threading.Lock()


def _model_path() -> Path:
    """Resolve the on-disk path for the bge-base model files.

    Override with `CONFITT_EMBEDDING_MODEL_PATH` (e.g. for the Docker
    container which uses `/app/models/bge-base-en-v1.5`). Default is
    `<repo-root>/models/bge-base-en-v1.5/` so the API process can be
    launched from any cwd. Repo root is identified by `uv.lock` (same
    trick `design_styles.py` uses).
    """
    env = os.environ.get("CONFITT_EMBEDDING_MODEL_PATH")
    if env:
        return Path(env).expanduser().resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "uv.lock").is_file():
            return (parent / "models" / "bge-base-en-v1.5").resolve()
    # Last-resort fallback — caller will get FileNotFoundError if the
    # cwd-relative path isn't populated.
    return Path("./models/bge-base-en-v1.5").resolve()


def _pick_device() -> str:
    """Best available local device. MPS on Apple Silicon, else CPU."""
    try:
        import torch  # noqa: PLC0415

        if torch.backends.mps.is_available():
            return "mps"
    except (ImportError, AttributeError):
        pass
    return "cpu"


@lru_cache(maxsize=1)
def _load_model() -> SentenceTransformer:
    """Load the model once per process.

    First call cost: ~3-5 s on MPS, ~5-8 s on CPU. Subsequent calls
    return the cached instance. Lru-cache makes this thread-safe enough
    for our single-worker FastAPI; the explicit lock below covers the
    initial double-load race in multi-worker setups.
    """
    from sentence_transformers import SentenceTransformer  # noqa: PLC0415

    path = _model_path()
    if not path.exists():
        msg = (
            f"Embedding model not found at {path}. Run "
            "`make sync-embedding-model` (or set CONFITT_EMBEDDING_MODEL_PATH)."
        )
        raise FileNotFoundError(msg)

    device = _pick_device()
    logger.info("loading bge-base-en-v1.5 from %s on %s", path, device)
    return SentenceTransformer(str(path), device=device)


def embed_documents(texts: list[str]) -> list[list[float]]:
    """Embed a batch of documents (no query prefix).

    Returns a list of 768-dim float vectors, one per input text. Empty
    strings are embedded too — the caller is responsible for filtering
    if they want to skip them.
    """
    if not texts:
        return []
    with _load_lock:
        model = _load_model()
    vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return [v.tolist() for v in vecs]


def embed_query(text: str) -> list[float]:
    """Embed a single search query (with BGE's required prefix).

    Returns a 768-dim float vector. The prefix matters — without it,
    BGE's retrieval quality degrades by 5-15% depending on query length.
    """
    with _load_lock:
        model = _load_model()
    prefixed = _BGE_QUERY_PREFIX + text
    vec = model.encode([prefixed], normalize_embeddings=True, show_progress_bar=False)[0]
    return vec.tolist()


def build_searchable_text(
    *,
    caption: str | None,
    visual_summary: str,
    bullets: list[str] | None,
    raw_text: str,
) -> str:
    """Concatenate analysis fields into the text we embed.

    Order: title → bullets → raw OCR → visual_summary. The model weights
    early tokens more heavily, so content (bullet headlines, OCR text)
    goes first and the meta description (how the slide *looks*) goes
    last. Without this, slides whose summary describes a screenshot
    generically — e.g. "a Hacker News page" — bury their actual headline
    deep enough that the embedder under-weights it. Tokens past the
    512-token window get clipped, which is why summary lands last:
    losing visual prose hurts recall less than losing OCR substance.
    """
    parts: list[str] = []
    if caption:
        parts.append(caption.strip())
    if bullets:
        for b in bullets:
            if isinstance(b, str) and b.strip():
                parts.append(b.strip())
    if raw_text:
        parts.append(raw_text.strip())
    if visual_summary:
        parts.append(visual_summary.strip())
    return "\n".join(parts)
