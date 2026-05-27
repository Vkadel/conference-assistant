"""Per-model `HarnessProfile` registrations for the agent.

Each `_<name>.py` submodule registers exactly one profile (or one
provider-wide profile, if there's no per-model lever). The pattern
mirrors deepagents' own built-in harness package (`_anthropic_sonnet_4_6.py`,
`_openai_codex.py`, ...) so a new profile is added by:

1. Drop a new file in this directory: `_my_model.py`. Inside, define
   a `register()` that calls `register_harness_profile(key, profile)`
   and call it once at module load.

2. Add a single line to `_REGISTRARS` below so this package's
   `register_all()` runs your module's `register()`.

The `register_all()` entry point is imported once by `graph.py` so
profiles are in the deepagents registry by the time
`create_deep_agent` resolves the model. Each registrar is idempotent —
re-importing the package (e.g. via langgraph dev's hot reload)
replaces the prior profile in-place.

Why explicit registrar list vs auto-discovery: explicit is greppable.
A typo in a submodule name silently disables the profile under
auto-discovery; under this scheme an ImportError surfaces at startup.
"""

from . import (
    _anthropic_provider,
    _deepseek_v4_pro_cloud,
    _gemma4_31b,
    _ollama_provider,
    _openai_provider,
    _qwen3_32b,
)

_REGISTRARS = (
    _deepseek_v4_pro_cloud.register,
    _qwen3_32b.register,
    _gemma4_31b.register,
    _ollama_provider.register,
    _anthropic_provider.register,
    _openai_provider.register,
)


def register_all() -> None:
    """Register every harness profile this package defines.

    Called once from `graph.py` at agent module-load. Each registrar is
    idempotent — deepagents replaces an existing key in place, so
    repeated calls (hot reload) don't accumulate state.
    """
    for fn in _REGISTRARS:
        fn()
