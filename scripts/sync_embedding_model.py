"""Download BAAI/bge-base-en-v1.5 to ./models/bge-base-en-v1.5/.

Run via `make sync-embedding-model` (which invokes this with `uv run`).
Idempotent — re-runs are no-ops once the model is on disk.

The same path is read by `apps/api/src/confitt_api/embeddings.py` at
runtime and by the Dockerfile builder stage at image build time.

Why a custom script instead of just calling `SentenceTransformer(...)`
once: that path also downloads PyTorch weights (`pytorch_model.bin`)
that we don't need because we use the `.safetensors` copy — wastes
~440 MB. `snapshot_download` lets us filter.

Authentication: `bge-base-en-v1.5` is a public model, so anonymous
download works. Set `HF_TOKEN` (or `HUGGING_FACE_HUB_TOKEN`) to (a)
raise the ~100 req/hour anonymous rate limit during concurrent CI
builds, or (b) download gated/private models. `huggingface_hub` reads
either env var automatically — no code change needed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MODEL_REPO = "BAAI/bge-base-en-v1.5"
TARGET_DIR = Path("./models/bge-base-en-v1.5")


def main() -> int:
    """Download the model files; return 0 on success, 1 if huggingface_hub is missing."""
    try:
        from huggingface_hub import snapshot_download  # noqa: PLC0415
    except ImportError:
        print("huggingface_hub not installed — run `uv sync` first.", file=sys.stderr)
        return 1

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    auth_note = "authenticated" if token else "anonymous (rate-limited)"
    print(f"downloading {MODEL_REPO} → {TARGET_DIR}  [{auth_note}]")
    TARGET_DIR.parent.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        repo_id=MODEL_REPO,
        local_dir=str(TARGET_DIR),
        token=token,
        # Skip the redundant pytorch_model.bin (we use safetensors).
        # Also skip onnx/openvino exports we don't load.
        allow_patterns=[
            "*.safetensors",
            "config*.json",
            "tokenizer*",
            "vocab.txt",
            "special_tokens_map.json",
            "modules.json",
            "sentence_bert_config.json",
            "1_Pooling/*",
            "2_Normalize/*",
            "README.md",
        ],
    )
    print(f"done. files in {TARGET_DIR}:")
    for p in sorted(TARGET_DIR.rglob("*")):
        if p.is_file():
            size_mb = p.stat().st_size / (1024 * 1024)
            print(f"  {p.relative_to(TARGET_DIR)}  ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
