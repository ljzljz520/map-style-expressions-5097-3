"""Value model for map-style expressions.

Four distinct attribute states are modelled explicitly so an evaluator never
has to guess whether ``None`` means "null stored in the data" or "the field
is absent":

* EMPTY  - the property is present but empty (``None`` / ``""``)
* MISSING - the feature has no such property at all
* FAILURE - an upstream expression (e.g. arithmetic on text) could not compute
* concrete values, including the real number ``0`` and the boolean ``False``,
  keep their Python identity so zero is never confused with any of the above.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class _Sentinel:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"<{self.name}>"

    def __bool__(self) -> bool:
        return False


EMPTY = _Sentinel("EMPTY")
MISSING = _Sentinel("MISSING")
FAILURE = _Sentinel("FAILURE")

SENTINELS = (EMPTY, MISSING, FAILURE)


@dataclass(frozen=True)
class Failure:
    """A computed value that failed, carrying the reason for the trace."""

    reason: str

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"<FAILURE: {self.reason}>"

    @property
    def state(self) -> _Sentinel:
        return FAILURE


def classify(props: dict[str, Any], key: str) -> Any:
    """Return the state/value of ``key`` in a feature's property dict.

    Absent keys yield ``MISSING``; present-but-null/"" yields ``EMPTY``;
    every other value (including 0 and False) is returned unchanged.
    """
    if key not in props:
        return MISSING
    value = props[key]
    if value is None or value == "":
        return EMPTY
    return value


def state_name(value: Any, numeric: bool = False) -> str:
    """Human-readable state label used by traces and the pick panel.

    ``numeric=True`` means the owning style field expects a number: a
    non-numeric string then counts as a computation failure rather than a
    generic value, which is what lets the compiled table distinguish the
    "N/A" sample from genuine numeric values.
    """
    if value is EMPTY:
        return "empty"
    if value is MISSING:
        return "missing"
    if isinstance(value, Failure):
        return "failure"
    if value is FAILURE:
        return "failure"
    if value == 0 and not isinstance(value, bool):
        return "zero"
    if value is False:
        return "false"
    if value is True:
        return "true"
    if numeric and isinstance(value, str):
        try:
            float(value)
        except ValueError:
            return "failure"
    return "value"


def is_missing_like(value: Any) -> bool:
    """True for every value that must NOT be treated as a real pass/value."""
    return value in SENTINELS or isinstance(value, Failure)
