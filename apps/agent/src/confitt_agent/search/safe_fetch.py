"""Minimal SSRF-defending HTTP GET.

Per AGENTS.md § Security model F3. PR6 implements:
- https-only
- private-IP rejection via socket.getaddrinfo
- 5 MiB body cap
- explicit redirect cap

NOT in PR6 (production-grade hardening): pinned-DNS to defeat DNS
rebinding, per-hop re-validation on redirect chains. Both land when we
go multi-tenant.
"""

import ipaddress
import socket
from urllib.parse import urlparse

import httpx

_BODY_CAP_BYTES = 5 * 1024 * 1024


class UnsafeUrlError(ValueError):
    """Raised when a URL fails the SSRF gate."""


def _resolves_to_global_ip(hostname: str) -> bool:
    """True iff `hostname` resolves to at least one address AND none are private."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if isinstance(sockaddr, tuple) and sockaddr:
            addresses.append(str(sockaddr[0]))
    if not addresses:
        return False
    for addr in addresses:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return False
        if not ip.is_global:
            return False
    return True


def _validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        msg = f"unsafe URL: only https is allowed, got {parsed.scheme!r}"
        raise UnsafeUrlError(msg)
    if parsed.username or parsed.password:
        msg = "unsafe URL: userinfo in URL is not allowed"
        raise UnsafeUrlError(msg)
    if not parsed.hostname:
        msg = "unsafe URL: missing hostname"
        raise UnsafeUrlError(msg)
    if not _resolves_to_global_ip(parsed.hostname):
        msg = f"unsafe URL: hostname does not resolve to a global IP: {parsed.hostname!r}"
        raise UnsafeUrlError(msg)


async def safe_get(url: str, max_redirects: int = 3, request_timeout: float = 15.0) -> str:
    """GET `url` with the SSRF gate applied. Returns at most 5 MiB of text.

    Raises:
        UnsafeUrlError: if URL fails validation (any hop).
        httpx.HTTPError: on transport / HTTP errors.
    """
    _validate_url(url)
    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=request_timeout,
    ) as client:
        current_url = url
        for _ in range(max_redirects + 1):
            response = await client.get(current_url)
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    break
                _validate_url(location)
                current_url = location
                continue
            response.raise_for_status()
            content = response.text
            return content[:_BODY_CAP_BYTES]
        msg = f"too many redirects fetching {url!r}"
        raise UnsafeUrlError(msg)
