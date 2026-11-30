"""Record matching adapter. Every Bidwise call goes through here.

Tributary (the companion matching library) is preferred; if it can't be imported we use
`bidwise.matching.fallback`, which exposes the same interface. Swapping is this one import.
"""

from __future__ import annotations

try:
    from tributary import FieldRule, MatchConfig, MatchResult, match_to_reference, normalise

    BACKEND = "tributary"
except ImportError:  # pragma: no cover - exercised by the fallback test via direct import
    from bidwise.matching.fallback import (  # type: ignore[assignment]
        FieldRule,
        MatchConfig,
        MatchResult,
        match_to_reference,
        normalise,
    )

    BACKEND = "fallback"


def org_key(name: str | None) -> str:
    """Normalised registered name used for indexing and blocking ('' when empty)."""
    parsed = normalise.org_name(name)
    return parsed.registered if parsed else ""


__all__ = [
    "BACKEND",
    "FieldRule",
    "MatchConfig",
    "MatchResult",
    "match_to_reference",
    "normalise",
    "org_key",
]
