"""Unit tests for the OCR sub-agent dict shape + `extract_text_from_image` tool."""

import base64
import io
from pathlib import Path
from typing import Any

import pytest
from confitt_agent.subagents import OCR_SUBAGENT, ocr_subagent_dict
from confitt_agent.subagents.base import ExecutionMode
from PIL import Image


def test_subagent_dict_has_required_deepagents_keys() -> None:
    """deepagents v0.6 SubAgent TypedDict expects these exact keys."""
    spec = ocr_subagent_dict()
    assert spec["name"] == "ocr-agent"
    assert "description" in spec
    assert "system_prompt" in spec
    assert "tools" in spec and len(spec["tools"]) == 1


def test_subagent_metadata_is_async_per_prototype_scope() -> None:
    """docs/prototype-scope.md locks OCR to async, off the critical path."""
    assert OCR_SUBAGENT.execution_mode is ExecutionMode.ASYNC


def test_description_under_1024_chars_per_skill_convention() -> None:
    """AGENTS.md § "Skills are SKILL.md directories" caps descriptions at 1024."""
    assert len(OCR_SUBAGENT.description) <= 1024


def test_subagent_description_advertises_multimodal_fields() -> None:
    """Theme-discovery upstream relies on these fields landing in the OCR record."""
    desc = OCR_SUBAGENT.description
    assert "visual_summary" in desc
    assert "chart_or_diagram" in desc
    assert "emphasis" in desc
    assert "layout" in desc


async def test_extract_text_from_image_invokes_llm_with_base64(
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
        SlideAnalysis,
    )

    class _FakeStructuredLLM:
        async def ainvoke(self, messages: list[dict[str, Any]]) -> SlideAnalysis:
            captured_messages.extend(messages)
            return SlideAnalysis(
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
    result = await host_tools.extract_text_from_image.ainvoke({"vfs_path": rel})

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


def test_slide_analysis_text_only_slide_accepts_null_chart() -> None:
    """A text-only slide must validate with chart_or_diagram=None."""
    from confitt_agent.tools.host_tools import SlideAnalysis  # noqa: PLC0415

    s = SlideAnalysis(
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
