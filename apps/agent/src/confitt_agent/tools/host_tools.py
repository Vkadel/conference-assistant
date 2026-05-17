"""Host-side tools the agent calls.

PR2: `extract_text_from_image` (Claude vision OCR).
PR3: `propose_themes` (HITL interrupt — pauses the orchestrator until the
     user accepts/edits/rejects the candidate themes).
PR5: `transcribe_audio` (faster-whisper `distil-large-v3` on the host).
PR6: `web_search` + `fetch_url` (Tavily / Exa / Jina via the SearchProvider
     abstraction; every response is wrapped in `<untrusted_external>` and
     subject to F11 capability gating).
PR8b: `execute_skill_script` — subprocess-runs a SKILL's render script
     against a stdin-supplied JSON payload (prototype's stand-in for
     deepagents' QuickJS/Modal `execute` capability).

Future tools (deck-export, etc.) land alongside the sub-agents that need them.
"""

import asyncio
import base64
import json
import sys
import tempfile
from pathlib import Path
from typing import Annotated, Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..config import get_settings
from ..llm import get_provider
from ..search import (
    ExaProvider,
    SearchProviderError,
    TavilyProvider,
)
from ..search import (
    extract_url as jina_extract_url,
)
from ..skills_loader import skills_root
from ..vfs import LocalVfsBackend
from .capability_gate import (
    can_call,
    gated_denial_message,
    mark_untrusted_seen,
    query_hash,
    untrusted_wrap,
)


class SlideOcrResult(BaseModel):
    """Structured slide-OCR output from Claude vision."""

    raw_text: str = Field(description="Full text content of the slide, in reading order.")
    slide_title: str | None = Field(
        default=None,
        description="The slide's title, if one is visually distinct.",
    )
    bullets: list[str] = Field(
        default_factory=list,
        description="Top-level bullet points / list items as separate strings.",
    )
    confidence_low_high: bool = Field(
        description=(
            "True if the model has high confidence in the extraction; False if "
            "the image is blurry, low-contrast, partly cut off, or otherwise hard to read."
        ),
    )


_OCR_PROMPT = (
    "Extract the text content from this conference slide. Return:\n"
    "- raw_text: the slide's full text in reading order\n"
    "- slide_title: the title if visually distinct, else null\n"
    "- bullets: each top-level bullet as a separate string\n"
    "- confidence_low_high: true if confident, false if blurry / hard to read\n"
    "Stay faithful to what's on the slide — do not summarize, paraphrase, "
    "or invent content."
)


@tool
async def extract_text_from_image(
    vfs_path: Annotated[str, "Path of the slide image relative to CONFITT_VFS_ROOT."],
) -> dict[str, Any]:
    """Read a slide image from the VFS and extract its text via Claude vision.

    Args:
        vfs_path: Relative path under CONFITT_VFS_ROOT, e.g.
            ``dev-user/<project_id>/photos/<sha256>.jpg``.

    Returns:
        Dict matching `SlideOcrResult`: raw_text, slide_title, bullets,
        confidence_low_high.
    """
    settings = get_settings()
    vfs = LocalVfsBackend(settings.vfs_root)
    image_bytes = vfs.read(vfs_path)

    # Assume JPEG since the API layer normalizes everything to JPEG at ingest.
    b64 = base64.standard_b64encode(image_bytes).decode("ascii")

    provider = get_provider()
    llm = provider.build_chat_model().with_structured_output(SlideOcrResult)
    message = {
        "role": "user",
        "content": [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": b64,
                },
            },
            {"type": "text", "text": _OCR_PROMPT},
        ],
    }
    raw = await llm.ainvoke([message])
    # `with_structured_output(SlideOcrResult)` returns a `SlideOcrResult` at
    # runtime but the typed signature is `dict | BaseModel`; coerce explicitly.
    result = raw if isinstance(raw, SlideOcrResult) else SlideOcrResult.model_validate(raw)
    return result.model_dump()


class ThemeCandidate(BaseModel):
    """One candidate theme passed into `propose_themes`."""

    claim: str = Field(description="Single declarative sentence stating the theme.")
    evidence_refs: list[str] = Field(
        default_factory=list,
        description="VFS paths of slides that support this theme.",
    )
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


@tool
async def propose_themes(
    themes: Annotated[list[ThemeCandidate], "Candidate themes to confirm with the user."],
) -> dict[str, Any]:
    """Pause and ask the user to accept, reject, or edit the candidate themes.

    The orchestrator should call this AFTER `theme-discovery-agent` returns
    its candidates. The agent loop pauses here (HITL via `interrupt_on=`
    in graph.py); when the user resumes via POST /api/.../resume the
    body of this function is replaced by the user's structured response.

    Args:
        themes: 3-5 candidate themes from `theme-discovery-agent`.

    Returns:
        `{accepted: [int], rejected: [int], edited: {int: str}}` — indices
        into the `themes` argument.
    """
    # Body never executes — HITL middleware intercepts and replaces the
    # output with the user's response. Kept here for documentation and
    # for the case where HITL is disabled in unit tests.
    return {"accepted": [], "rejected": [], "edited": {}}


# ─── Transcription (Whisper) ──────────────────────────────────────────────

_WHISPER_MODEL_SIZE = "distil-large-v3"
_whisper_singleton: Any = None


def _get_whisper() -> Any:  # noqa: ANN401  # WhisperModel type isn't importable without deferred import
    """Lazy-load the WhisperModel singleton.

    Cold-start downloads ~1.5GB from HF Hub on first call. CPU-only with
    int8 quantization — Apple Silicon CPU achieves ~3-8x real-time.
    """
    global _whisper_singleton  # noqa: PLW0603
    if _whisper_singleton is None:
        from faster_whisper import (  # type: ignore[import-untyped]  # noqa: PLC0415
            WhisperModel,
        )

        _whisper_singleton = WhisperModel(
            _WHISPER_MODEL_SIZE,
            device="cpu",
            compute_type="int8",
        )
    return _whisper_singleton


def _run_whisper_sync(wav_bytes: bytes) -> dict[str, Any]:
    """Run faster-whisper.transcribe synchronously on a WAV byte blob."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        handle.write(wav_bytes)
        tmp_path = Path(handle.name)
    try:
        model = _get_whisper()
        segments, info = model.transcribe(str(tmp_path), beam_size=5)
        return {
            "segments": [
                {"t_start": float(s.start), "t_end": float(s.end), "text": s.text} for s in segments
            ],
            "language": info.language,
        }
    finally:
        tmp_path.unlink(missing_ok=True)


@tool
async def transcribe_audio(
    vfs_path: Annotated[str, "Path of the audio file relative to CONFITT_VFS_ROOT."],
) -> dict[str, Any]:
    """Read a WAV audio file from the VFS and transcribe via Whisper.

    Args:
        vfs_path: Relative path under CONFITT_VFS_ROOT, typically
            ``dev-user/<project_id>/audio/<sha256>.wav``.

    Returns:
        Dict with keys ``segments`` (list of {t_start, t_end, text}) and
        ``language`` (ISO-639-1 code Whisper detected).
    """
    settings = get_settings()
    vfs = LocalVfsBackend(settings.vfs_root)
    wav_bytes = vfs.read(vfs_path)
    # faster-whisper is sync; offload to a thread so we don't block the loop.
    return await asyncio.to_thread(_run_whisper_sync, wav_bytes)


# ─── External search (PR6) ────────────────────────────────────────────────


@tool
async def web_search(
    query: Annotated[str, "Search query text."],
    mode: Annotated[
        str,
        "Either 'lateral' (Tavily — keyword/topical) or 'adjacent' (Exa — semantic).",
    ] = "lateral",
    limit: Annotated[int, "Max results to return (default 5)."] = 5,
) -> str:
    """Search the web. Returns results wrapped in `<untrusted_external>`.

    F11: after this returns, any subsequent call to a network tool in this
    run is denied (the model must finish or emit an interrupt).
    """
    if not can_call("web_search"):
        return gated_denial_message()
    provider: TavilyProvider | ExaProvider
    provider = TavilyProvider() if mode != "adjacent" else ExaProvider()
    try:
        results = await provider.execute(query, limit=limit)
    except SearchProviderError as exc:
        return f"web_search failed: {exc}"
    payload = json.dumps(
        [
            {
                "url": r.url,
                "title": r.title,
                "snippet": r.snippet,
                "provider": r.provider,
                "score": r.score,
            }
            for r in results
        ]
    )
    mark_untrusted_seen()
    return untrusted_wrap(payload, source=f"search:{provider.name}:{query_hash(query)}")


@tool
async def fetch_url(
    url: Annotated[str, "Absolute https URL to fetch."],
) -> str:
    """Fetch a URL and return its content as Markdown (via Jina Reader).

    F11: see `web_search` — denied after any prior untrusted-external return.
    Returns content wrapped in `<untrusted_external>`.
    """
    if not can_call("fetch_url"):
        return gated_denial_message()
    try:
        markdown = await jina_extract_url(url)
    except SearchProviderError as exc:
        return f"fetch_url failed: {exc}"
    mark_untrusted_seen()
    return untrusted_wrap(markdown, source=f"fetch:jina:{query_hash(url)}")


# ─── Skill execution (PR8b) ───────────────────────────────────────────────

_RENDER_SCRIPT_TIMEOUT_S = 30.0


@tool
async def execute_skill_script(
    skill_name: Annotated[
        str, "Skill directory name under apps/agent/skills/ (e.g. 'html-build')."
    ],
    args_json: Annotated[str, "JSON payload passed to the script on stdin."],
    output_relpath: Annotated[
        str,
        "Relative path inside CONFITT_VFS_ROOT where the script's output file should land.",
    ],
) -> dict[str, Any]:
    """Subprocess-run a SKILL's `render.py` against a stdin-supplied payload.

    Prototype's stand-in for deepagents' QuickJS / Modal `execute` capability
    (per docs/prototype-scope.md "Code execution: Direct Python for skill
    scripts; no QuickJS layer; prototype doesn't need the security/cost
    separation").

    Returns the script's stdout (parsed as JSON when possible) plus the
    resolved output path. On non-zero exit, returns ``{"error": stderr}``.
    """
    settings = get_settings()
    vfs_root = Path(settings.vfs_root).expanduser().resolve()  # noqa: ASYNC240  # local dev; trio not in stack
    skill_dir = skills_root() / skill_name
    script = skill_dir / "render.py"

    if not script.exists():
        return {"error": f"skill {skill_name!r} has no render.py at {script}"}

    out_abs = (vfs_root / output_relpath).resolve()
    if not out_abs.is_relative_to(vfs_root):
        return {"error": f"output_relpath escapes VFS root: {output_relpath!r}"}
    out_abs.parent.mkdir(parents=True, exist_ok=True)

    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script),
        str(out_abs),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(args_json.encode("utf-8")),
            timeout=_RENDER_SCRIPT_TIMEOUT_S,
        )
    except TimeoutError:
        proc.kill()
        return {"error": f"skill {skill_name!r} timed out after {_RENDER_SCRIPT_TIMEOUT_S}s"}

    if proc.returncode != 0:
        return {"error": stderr.decode("utf-8", errors="replace").strip()}

    stdout_text = stdout.decode("utf-8", errors="replace").strip()
    try:
        parsed = json.loads(stdout_text) if stdout_text else {}
    except json.JSONDecodeError:
        parsed = {"raw_stdout": stdout_text}
    parsed["output_relpath"] = output_relpath
    return parsed
