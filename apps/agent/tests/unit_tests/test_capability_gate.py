"""Unit tests for the F11 capability gate."""

import pytest
from confitt_agent.tools.capability_gate import (
    can_call,
    gated_denial_message,
    is_gated,
    mark_untrusted_seen,
    query_hash,
    reset,
    untrusted_wrap,
)


@pytest.fixture(autouse=True)
def _reset_gate() -> None:
    reset()


def test_is_gated_for_network_tools() -> None:
    assert is_gated("web_search") is True
    assert is_gated("fetch_url") is True
    assert is_gated("extract_url") is True


def test_is_gated_false_for_local_tools() -> None:
    assert is_gated("extract_text_from_image") is False
    assert is_gated("transcribe_audio") is False
    assert is_gated("propose_themes") is False


def test_can_call_starts_true_and_flips_after_untrusted() -> None:
    assert can_call("web_search") is True
    mark_untrusted_seen()
    assert can_call("web_search") is False
    assert can_call("fetch_url") is False


def test_can_call_unchanged_for_non_gated_tools_after_untrusted() -> None:
    mark_untrusted_seen()
    assert can_call("transcribe_audio") is True
    assert can_call("propose_themes") is True


def test_reset_clears_the_flag() -> None:
    mark_untrusted_seen()
    assert can_call("web_search") is False
    reset()
    assert can_call("web_search") is True


def test_untrusted_wrap_uses_canonical_envelope() -> None:
    wrapped = untrusted_wrap("hello", source="search:tavily:abcd1234")
    assert wrapped.startswith('<untrusted_external source="search:tavily:abcd1234">')
    assert wrapped.endswith("</untrusted_external>")
    assert "hello" in wrapped


def test_query_hash_is_deterministic_and_short() -> None:
    h1 = query_hash("NeurIPS 2026 recap")
    h2 = query_hash("NeurIPS 2026 recap")
    assert h1 == h2
    assert len(h1) == 8


def test_gated_denial_message_mentions_f11_and_remediation() -> None:
    msg = gated_denial_message()
    assert "F11" in msg
    assert "interrupt" in msg.lower()
