"""Independent reference derivation for the sample.

This module deliberately does NOT import the rule engine or the compiled
match table. It re-derives the expected winning rule for every sample
feature from first principles (presence checks + type tests in plain
Python), so a test or the GUI can compare the engine's actual hit against a
reference produced by independent logic.

The reference covers the shipped sample only; it is an oracle for that
document, not a second generic engine.
"""

from __future__ import annotations

from typing import Any

from .sample import SAMPLE_DOCUMENT, ZOOM_THRESHOLDS
from .values import classify, state_name


def _reference_station(props: dict[str, Any]) -> str:
    passengers = classify(props, "passengers")
    state = state_name(passengers, numeric=True)
    if state == "zero":
        return "station-zero"
    if state == "failure":
        return "station-failure"
    if state == "empty":
        return "station-empty"
    if state == "missing":
        return "station-missing"
    if isinstance(passengers, (int, float)) and passengers > 0:
        return "station-value"
    return "station-fallback"


def _reference_ferry(props: dict[str, Any], layer_id: str) -> str:
    navigable = classify(props, "navigable")
    prefix = layer_id
    if navigable is False or navigable == 0 and state_name(navigable) != "missing":
        return f"{prefix}-ferry-deny"
    if navigable is True:
        return f"{prefix}-ferry-allow"
    # Empty, missing or failure: fallback, and never an "allow" verdict.
    return f"{prefix}-ferry-fallback"


def reference_hits() -> list[dict[str, Any]]:
    """One independently-derived expected row per sample feature."""
    rows: list[dict[str, Any]] = []
    for layer in SAMPLE_DOCUMENT["layers"]:
        field = layer["field"]
        for feature in layer["features"]:
            props = feature["properties"]
            if layer["type"] == "station":
                rule_id = _reference_station(props)
            else:
                rule_id = _reference_ferry(props, layer["id"])
            rows.append(
                {
                    "feature_id": feature["id"],
                    "layer_id": layer["id"],
                    "field": field,
                    "state": state_name(
                        classify(props, field), numeric=(field == "passengers")
                    ),
                    "expected_rule": rule_id,
                    "expected_passable": _expected_passable(layer["type"], rule_id),
                }
            )
    return rows


def _expected_passable(layer_type: str, rule_id: str) -> Any:
    if layer_type == "station":
        return "n/a"
    if rule_id.endswith("ferry-deny"):
        return False
    if rule_id.endswith("ferry-allow"):
        return True
    return None  # unknown: must not be treated as passable


def reference_bucket(zoom: float, thresholds: list[float] | None = None) -> str:
    """Plain re-derivation of the zoom bucket naming used by the engine."""
    bounds = sorted(thresholds or ZOOM_THRESHOLDS)
    if zoom < bounds[0]:
        return f"z<{int(bounds[0])}"
    for low, high in zip(bounds, bounds[1:]):
        if low <= zoom < high:
            return f"z{int(low)}-{int(high) - 1}"
    return f"z>={int(bounds[-1])}"
