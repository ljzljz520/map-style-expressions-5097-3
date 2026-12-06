"""Collision placeholders for rendered symbols.

Every evaluated feature gets a circular placeholder whose radius depends on
the style width that actually won (and therefore on the zoom bucket). Features
whose placeholders overlap compete for the slot: the feature whose winning
rule has the better (smaller) priority keeps it, the other is suppressed.

Fallback is tracked explicitly. When a fallback rule occupies a placeholder
that suppresses another feature the record says so; when a fallback feature
is itself suppressed that is recorded too. This is the data the GUI uses to
explain "how fallback affected collision placement".
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .styles import RuleHit, zoom_bucket


def placeholder_radius(style: dict[str, Any], zoom: float, thresholds: list[float]) -> float:
    """Radius in canvas units. Grows when a zoom threshold is crossed."""
    bucket_index = 0
    bounds = sorted(thresholds)
    for bound in bounds:
        if zoom >= bound:
            bucket_index += 1
    width = float(style.get("width", 1.5))
    return 2.4 + width * 1.1 + bucket_index * 0.6


@dataclass
class Placeholder:
    feature_id: str
    layer_id: str
    x: float
    y: float
    radius: float
    kept: bool
    occupant_rule: str | None
    occupant_fallback: bool
    suppressed_by: str | None = None
    reason: str = ""
    state_map: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_id": self.feature_id,
            "layer_id": self.layer_id,
            "x": self.x,
            "y": self.y,
            "radius": self.radius,
            "kept": self.kept,
            "occupant_rule": self.occupant_rule,
            "occupant_fallback": self.occupant_fallback,
            "suppressed_by": self.suppressed_by,
            "reason": self.reason,
            "state_map": self.state_map,
        }


def collision_pass(
    features_by_layer: dict[str, list[dict[str, Any]]],
    hits: dict[str, RuleHit],
    rules: list[Any],
    zoom: float,
    thresholds: list[float],
) -> list[Placeholder]:
    """Lay out placeholders in document order and resolve overlaps."""
    placeholders: list[Placeholder] = []
    index: dict[str, Placeholder] = {}
    bucket = zoom_bucket(zoom, thresholds)

    for layer_id, features in features_by_layer.items():
        for feature in features:
            fid = feature["id"]
            hit = hits[fid]
            x, y = feature["geometry"]
            radius = placeholder_radius(hit.style, zoom, thresholds)
            placeholder = Placeholder(
                feature_id=fid,
                layer_id=layer_id,
                x=float(x),
                y=float(y),
                radius=radius,
                kept=True,
                occupant_rule=hit.rule_id,
                occupant_fallback=hit.fallback,
                state_map=hit.state_map,
            )
            for other in placeholders:
                if not other.kept:
                    continue
                distance = math.hypot(placeholder.x - other.x, placeholder.y - other.y)
                if distance < placeholder.radius + other.radius:
                    winner, loser = _resolve(placeholder, other, hits, rules)
                    loser.kept = False
                    loser.suppressed_by = winner.feature_id
                    loser.reason = _reason(winner, loser, bucket)
                    break
            placeholders.append(placeholder)
            index[fid] = placeholder
    return placeholders


def _resolve(a: Placeholder, b: Placeholder, hits: dict[str, RuleHit], rules: list[Any]):
    """The feature with the better rule priority keeps the slot."""
    priorities = {rule.id: rule.priority for rule in rules}
    pa = _rule_priority(hits[a.feature_id].rule_id, priorities)
    pb = _rule_priority(hits[b.feature_id].rule_id, priorities)
    if pa <= pb:
        return a, b
    return b, a


def _rule_priority(rule_id: str | None, priorities: dict[str, int]) -> int:
    if rule_id is None:
        return 999
    return priorities.get(rule_id, 900)


def _reason(winner: Placeholder, loser: Placeholder, bucket: str) -> str:
    if winner.occupant_fallback and not loser.occupant_fallback:
        return (
            f"bucket {bucket}: fallback rule {winner.occupant_rule} occupied the "
            f"placeholder and suppressed {loser.feature_id}"
        )
    if loser.occupant_fallback:
        return (
            f"bucket {bucket}: fallback feature {loser.feature_id} lost the slot "
            f"to {winner.occupant_rule}"
        )
    return (
        f"bucket {bucket}: overlapping placeholders; {winner.occupant_rule} "
        f"outranked {loser.occupant_rule}"
    )
