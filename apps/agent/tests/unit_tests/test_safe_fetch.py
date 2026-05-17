"""Unit tests for `safe_fetch` SSRF defense."""

import pytest
from confitt_agent.search.safe_fetch import UnsafeUrlError, _validate_url


def test_rejects_http_scheme() -> None:
    with pytest.raises(UnsafeUrlError, match="https"):
        _validate_url("http://example.com")


def test_rejects_file_scheme() -> None:
    with pytest.raises(UnsafeUrlError):
        _validate_url("file:///etc/passwd")


def test_rejects_userinfo_in_url() -> None:
    with pytest.raises(UnsafeUrlError, match="userinfo"):
        _validate_url("https://user:pw@example.com")


def test_rejects_loopback() -> None:
    """`localhost` resolves to 127.0.0.1 which is not is_global."""
    with pytest.raises(UnsafeUrlError, match="global IP"):
        _validate_url("https://localhost/")


def test_rejects_rfc1918_ip_literal() -> None:
    with pytest.raises(UnsafeUrlError, match="global IP"):
        _validate_url("https://10.0.0.1/")


def test_rejects_link_local() -> None:
    with pytest.raises(UnsafeUrlError, match="global IP"):
        _validate_url("https://169.254.169.254/latest/meta-data/")
