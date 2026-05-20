"""Optional at-rest encryption for transcript payloads.

When `LANGGRAPH_AES_KEY` is set in the environment, every write to
`agent_run_transcripts.payload_jsonb` (and corresponding reads) goes
through Fernet (AES-128-CBC + HMAC-SHA256). Mixed-mode is supported —
rows written before the key was set remain plaintext and continue to
decode through `decrypt_payload` as-is.

Threat model: a leaked DB credential or a stolen snapshot reveals only
ciphertext. The key lives in process memory + the operator's secrets
manager; never in the DB.

`LANGGRAPH_AES_KEY` is the same env var LangGraph's
`EncryptedSerializer.from_pycryptodome_aes` reads, so one knob enables
encryption on both layers (LangGraph checkpoints + our transcripts).

Key format: 32 raw bytes (matches AES-256). We base64url-encode for
Fernet's API. Generate with:

    python -c "import secrets; print(secrets.token_urlsafe(32)[:32])"
"""

import base64
import json
import logging
import os
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

_log = logging.getLogger(__name__)

_ENC_MARKER_KEY = "_enc"
_CT_KEY = "ct"
_FERNET_TAG = "fernet"
_FERNET_KEY_BYTES = 32  # Fernet requires exactly 32 bytes of key material


@lru_cache(maxsize=1)
def _fernet() -> Fernet | None:
    """Return a Fernet instance if `LANGGRAPH_AES_KEY` is set, else None.

    Cached because Fernet construction is non-trivial and the env var is
    process-lifetime. Returns None silently when unset so all writes/reads
    become passthroughs — the prototype keeps working without ceremony.
    """
    raw = os.getenv("LANGGRAPH_AES_KEY")
    if not raw:
        return None
    key_bytes = raw.encode("utf-8")
    if len(key_bytes) != _FERNET_KEY_BYTES:
        # The same env var feeds LangGraph's EncryptedSerializer, which
        # accepts 16/24/32 bytes (AES-128/192/256). Fernet is fixed at 32.
        # Fail loud rather than silently producing unreadable ciphertext.
        msg = (
            f"LANGGRAPH_AES_KEY must be exactly {_FERNET_KEY_BYTES} bytes for "
            f"transcript encryption (got {len(key_bytes)}). Use AES-256 length."
        )
        raise RuntimeError(msg)
    _log.info("transcript encryption: enabled (Fernet, 32-byte key)")
    return Fernet(base64.urlsafe_b64encode(key_bytes))


def encryption_enabled() -> bool:
    """True iff a valid `LANGGRAPH_AES_KEY` is configured."""
    return _fernet() is not None


def encrypt_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Encrypt a transcript payload if a key is configured, else passthrough.

    Returns either the original dict (key not set) or a wrapper of the
    form `{"_enc": "fernet", "ct": "<urlsafe-base64-ciphertext>"}`. The
    column is still JSONB-shaped either way, so no DDL change is needed
    to enable encryption later.
    """
    fernet = _fernet()
    if fernet is None:
        return payload
    plaintext = json.dumps(payload, default=str).encode("utf-8")
    return {_ENC_MARKER_KEY: _FERNET_TAG, _CT_KEY: fernet.encrypt(plaintext).decode("ascii")}


def decrypt_payload(stored: dict[str, Any] | None) -> dict[str, Any]:
    """Decrypt a stored payload if it carries the encryption marker.

    Mixed-mode safe: a row written when no key was set (plaintext dict)
    flows through unchanged. A row tagged as encrypted raises if no key
    is configured — better to fail loud than silently surface ciphertext
    as if it were a valid payload.

    Args:
        stored: The dict pulled from `agent_run_transcripts.payload_jsonb`.
            None is treated as an empty dict for defensive callers.

    Returns:
        The plaintext dict.

    Raises:
        RuntimeError: if `stored` is encrypted but no key is set, or if
            the key doesn't decrypt the ciphertext (corrupt row / wrong key).
    """
    if not stored:
        return {}
    if not isinstance(stored, dict) or stored.get(_ENC_MARKER_KEY) != _FERNET_TAG:
        return stored
    fernet = _fernet()
    if fernet is None:
        msg = (
            "transcript row is encrypted but LANGGRAPH_AES_KEY is not set. "
            "Configure the same key used at write-time to decrypt."
        )
        raise RuntimeError(msg)
    ciphertext = stored.get(_CT_KEY, "")
    if not isinstance(ciphertext, str):
        msg = "encrypted transcript row missing 'ct' field"
        raise RuntimeError(msg)
    try:
        plaintext = fernet.decrypt(ciphertext.encode("ascii"))
    except InvalidToken as exc:
        msg = (
            "transcript decryption failed — LANGGRAPH_AES_KEY doesn't match the "
            "key used at write-time, or the row is corrupt"
        )
        raise RuntimeError(msg) from exc
    parsed = json.loads(plaintext)
    if not isinstance(parsed, dict):
        msg = f"decrypted transcript payload was not a dict: {type(parsed).__name__}"
        raise RuntimeError(msg)
    return parsed
