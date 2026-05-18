"""Unit tests for the extraction sub-agent dict shape + `analyze_image` tool."""

import base64
import io
from pathlib import Path
from typing import Any

import pytest
from confitt_agent.subagents import EXTRACTION_SUBAGENT, extraction_subagent_dict
from confitt_agent.subagents.base import ExecutionMode
from PIL import Image


def test_subagent_dict_has_required_deepagents_keys() -> None:
    """deepagents v0.6 SubAgent TypedDict expects these exact keys."""
    spec = extraction_subagent_dict()
    assert spec["name"] == "extraction-agent"
    assert "description" in spec
    assert "system_prompt" in spec
    assert "tools" in spec and len(spec["tools"]) == 1


def test_subagent_metadata_is_async_per_prototype_scope() -> None:
    """docs/prototype-scope.md locks image analysis to async, off the critical path."""
    assert EXTRACTION_SUBAGENT.execution_mode is ExecutionMode.ASYNC


def test_description_under_1024_chars_per_skill_convention() -> None:
    """AGENTS.md § "Skills are SKILL.md directories" caps descriptions at 1024."""
    assert len(EXTRACTION_SUBAGENT.description) <= 1024


def test_subagent_description_advertises_multimodal_fields() -> None:
    """Theme-discovery upstream relies on these fields landing in the analysis record."""
    desc = EXTRACTION_SUBAGENT.description
    assert "visual_summary" in desc
    assert "chart_or_diagram" in desc
    assert "emphasis" in desc
    assert "layout" in desc


async def test_analyze_image_invokes_llm_with_base64(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tool reads the VFS file, base64-encodes it, and calls Claude with image content.

    Also asserts the new multimodal fields (layout, visual_summary,
    chart_or_diagram, emphasis) are returned to the caller verbatim.
    """
    # Arrange: write a real PNG into a temp VFS
    img = Image.new("RGB", (10, 10), color=(255, 0, 0))
    out = io.BytesIO()
    img.save(out, format="JPEG")
    image_bytes = out.getvalue()

    vfs_root = tmp_path / "vfs"
    vfs_root.mkdir()
    rel = "dev-user/proj/photos/abc.jpg"
    (vfs_root / "dev-user" / "proj" / "photos").mkdir(parents=True)
    (vfs_root / rel).write_bytes(image_bytes)

    monkeypatch.setenv("CONFITT_VFS_ROOT", str(vfs_root))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")

    # Bust the cached settings (lru_cache) so the new env var is picked up.
    from confitt_agent import config  # noqa: PLC0415

    config.get_settings.cache_clear()

    captured_messages: list[Any] = []
    from confitt_agent.tools.host_tools import (  # noqa: PLC0415
        ChartOrDiagram,
        ImageAnalysis,
    )

    class _FakeStructuredLLM:
        async def ainvoke(self, messages: list[dict[str, Any]]) -> ImageAnalysis:
            captured_messages.extend(messages)
            return ImageAnalysis(
                raw_text="Hello slide",
                slide_title="Hello slide",
                bullets=[],
                layout="chart_centric",
                visual_summary="Line chart of synthetic-data share over time.",
                chart_or_diagram=ChartOrDiagram(
                    kind="line_chart",
                    description="Synthetic-data share rises from 10% to 60% (2022-2026).",
                    key_data_points=["line crosses 50% around 2024"],
                ),
                emphasis=["50%"],
                confidence_low_high=True,
            )

    class _FakeChatModel:
        def with_structured_output(self, _schema: Any) -> _FakeStructuredLLM:
            return _FakeStructuredLLM()

    class _FakeProvider:
        def build_chat_model(self) -> _FakeChatModel:
            return _FakeChatModel()

    from confitt_agent.llm import anthropic_provider  # noqa: PLC0415

    monkeypatch.setattr(anthropic_provider, "get_provider", lambda *_args, **_kw: _FakeProvider())
    # The host_tools module imports `get_provider` at the module level via
    # `from ..llm import get_provider`, so monkeypatch it there too.
    from confitt_agent.tools import host_tools  # noqa: PLC0415

    monkeypatch.setattr(host_tools, "get_provider", lambda *_args, **_kw: _FakeProvider())

    # Act
    result = await host_tools.analyze_image.ainvoke({"vfs_path": rel})

    # Assert — base64 image was sent
    assert result["raw_text"] == "Hello slide"
    assert captured_messages, "LLM was never invoked"

    user_msg = captured_messages[0]
    image_block = next(b for b in user_msg["content"] if b["type"] == "image")
    decoded = base64.standard_b64decode(image_block["source"]["data"])
    assert decoded == image_bytes

    # Assert — multimodal fields land in the returned dict
    assert result["layout"] == "chart_centric"
    assert "Line chart" in result["visual_summary"]
    assert result["chart_or_diagram"]["kind"] == "line_chart"
    assert result["chart_or_diagram"]["key_data_points"] == ["line crosses 50% around 2024"]
    assert result["emphasis"] == ["50%"]


async def test_analyze_image_appends_hint_to_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a user-correction hint is passed, it lands in the prompt text."""
    img = Image.new("RGB", (10, 10), color=(0, 255, 0))
    out = io.BytesIO()
    img.save(out, format="JPEG")
    image_bytes = out.getvalue()

    vfs_root = tmp_path / "vfs"
    vfs_root.mkdir()
    rel = "dev-user/proj/photos/hint.jpg"
    (vfs_root / "dev-user" / "proj" / "photos").mkdir(parents=True)
    (vfs_root / rel).write_bytes(image_bytes)

    monkeypatch.setenv("CONFITT_VFS_ROOT", str(vfs_root))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")

    from confitt_agent import config  # noqa: PLC0415

    config.get_settings.cache_clear()

    captured: list[Any] = []
    from confitt_agent.tools.host_tools import ImageAnalysis  # noqa: PLC0415

    class _FakeLLM:
        async def ainvoke(self, messages: list[dict[str, Any]]) -> ImageAnalysis:
            captured.extend(messages)
            return ImageAnalysis(
                raw_text="",
                bullets=[],
                layout="mixed",
                visual_summary="",
                emphasis=[],
                confidence_low_high=True,
            )

    class _FakeChat:
        def with_structured_output(self, _s: Any) -> _FakeLLM:
            return _FakeLLM()

    class _FakeProvider:
        def build_chat_model(self) -> _FakeChat:
            return _FakeChat()

    from confitt_agent.tools import host_tools  # noqa: PLC0415

    monkeypatch.setattr(host_tools, "get_provider", lambda *_a, **_k: _FakeProvider())

    await host_tools.analyze_image.ainvoke(
        {"vfs_path": rel, "hint": "you missed the bar chart bottom-right"}
    )

    user_msg = captured[0]
    text_block = next(b for b in user_msg["content"] if b["type"] == "text")
    assert "USER CORRECTION HINT" in text_block["text"]
    assert "bar chart bottom-right" in text_block["text"]


def test_image_analysis_text_only_slide_accepts_null_chart() -> None:
    """A text-only slide must validate with chart_or_diagram=None."""
    from confitt_agent.tools.host_tools import ImageAnalysis  # noqa: PLC0415

    s = ImageAnalysis(
        raw_text="Just a title slide",
        slide_title="Welcome",
        bullets=[],
        layout="title_only",
        visual_summary="Text-only title slide; no chart or diagram.",
        chart_or_diagram=None,
        emphasis=[],
        confidence_low_high=True,
    )
    assert s.chart_or_diagram is None
    assert s.emphasis == []
