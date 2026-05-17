"""Default middleware stack — see AGENTS.md § "Compose behavior through middleware".

PR2 ships `ModelCallLimitMiddleware` as a cost guardrail (cap mirrors the
search-budget cap in `docs/prototype-scope.md`). `SummarizationMiddleware`
and `HumanInTheLoopMiddleware` land in PR3 alongside long-conversation
flows and the first interrupt.
"""

from typing import Any


def default_middleware() -> list[Any]:
    """Return the orchestrator's default middleware list.

    Imported lazily so module-load doesn't pull in langchain prematurely.
    """
    from langchain.agents.middleware.model_call_limit import (  # noqa: PLC0415
        ModelCallLimitMiddleware,
    )

    return [
        # PR2 cap: 20 LLM calls / run, terminate gracefully on hit. Matches the
        # spirit of the search-budget cap in docs/prototype-scope.md; tune up
        # if real conferences need it (never blow past silently).
        ModelCallLimitMiddleware(run_limit=20, exit_behavior="end"),
    ]
