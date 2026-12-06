"""Style rules, zoom thresholds and the two matching strategies.

A *rule* is a typed condition expression plus a style. Rules live in layers
and have an explicit priority. Two evaluators are provided:

* ``evaluate_sequential`` - walk rules in priority order, evaluate every
  condition against the feature until one is true;
* ``compile_table`` / ``evaluate_compiled`` - pre-evaluate every condition for
  every (zoom bucket, attribute-state) combination once, producing a match
  table that is later consulted by direct lookup.

Both return the same :class:`RuleHit` carrying the rule id that actually won
and which strategy produced it, so the GUI can show the style *source* inside
the pick result rather than only the final colour.

Colors and widths are stored in nested dictionaries (``NESTED_STYLES``);
``resolve_nested`` walks zoom bucket -> attribute state and reports every
level it touched, which backs the "explain hit level" view.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any

from .expressions import EvalContext, evaluate
from .values import EMPTY, MISSING, FAILURE, Failure, classify, state_name

STATE_KEYS = ("zero", "empty", "missing", "failure", "false", "true", "value")
STATE_VALUES = {
    "zero": 0,
    "empty": EMPTY,
    "missing": MISSING,
    "failure": Failure("sample failure"),
    "false": False,
    "true": True,
    "value": 1,
}


@dataclass(frozen=True)
class Rule:
    id: str
    layer_id: str
    condition: Any  # boolean style expression
    style: dict[str, Any]
    label: str = ""
    priority: int = 0


@dataclass
class RuleHit:
    rule_id: str | None
    layer_id: str
    style: dict[str, Any]
    strategy: str
    trace: list[dict[str, Any]] = field(default_factory=list)
    bucket: str = ""
    state_map: dict[str, str] = field(default_factory=dict)
    fallback: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "layer_id": self.layer_id,
            "style": self.style,
            "strategy": self.strategy,
            "trace": self.trace,
            "bucket": self.bucket,
            "state_map": self.state_map,
            "fallback": self.fallback,
            "note": self.note,
        }


def _label(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def zoom_bucket(zoom: float, thresholds: list[float]) -> str:
    """Name the bucket ``zoom`` falls into given ascending thresholds.

    Adjacent integer zoom levels share a bucket until the next threshold is
    crossed, e.g. thresholds [11, 13] -> "z<11", "z11-12", "z>=13".
    """
    bounds = sorted(thresholds)
    if not bounds or zoom < bounds[0]:
        return f"z<{_label(bounds[0])}" if bounds else "all"
    for low, high in zip(bounds, bounds[1:]):
        if low <= zoom < high:
            return f"z{_label(low)}-{_label(high - 1)}"
    return f"z>={_label(bounds[-1])}"


def bucket_zoom(bucket: str, thresholds: list[float]) -> float:
    """A representative zoom inside a bucket (used when compiling the table)."""
    bounds = sorted(thresholds)
    if bucket.startswith("z<"):
        return max(0.0, bounds[0] - 0.5)
    if bucket.startswith("z>="):
        return float(bucket[3:])
    # "z11-12"
    low = float(bucket[1:].split("-")[0])
    return low


def all_buckets(thresholds: list[float]) -> list[str]:
    bounds = sorted(thresholds)
    names = [f"z<{_label(bounds[0])}"]
    for low, high in zip(bounds, bounds[1:]):
        names.append(f"z{_label(low)}-{_label(high - 1)}")
    names.append(f"z>={_label(bounds[-1])}")
    return names


NUMERIC_FIELDS = {"passengers": True}


def feature_states(
    feature: dict[str, Any],
    keys: list[str],
    numeric_keys: set[str] | None = None,
) -> dict[str, str]:
    props = feature.get("properties", {})
    numeric_keys = numeric_keys or set()
    return {
        key: state_name(classify(props, key), numeric=key in numeric_keys)
        for key in keys
    }


def ordered_rules(rules: list[Rule], profile: str) -> list[Rule]:
    """Return rules in the priority order of the given profile.

    Profiles only re-order / disable rules; conditions never change, so a
    difference between profiles is genuinely a priority effect. Catch-all
    fallback rules (constant-true conditions) stay last in every profile.
    """
    specific = [r for r in rules if r.condition is not True]
    fallbacks = [r for r in rules if r.condition is True]
    if profile == "reverse":
        specific = sorted(specific, key=lambda r: (-r.priority, r.id))
    elif profile == "fallback-first":
        # Demonstration profile: among specific rules, lower-priority ones
        # get considered first; the catch-all still remains last.
        specific = sorted(specific, key=lambda r: (-r.priority, r.id))
    else:
        specific = sorted(specific, key=lambda r: (r.priority, r.id))
    return specific + fallbacks


def evaluate_sequential(
    feature: dict[str, Any],
    layer_id: str,
    zoom: float,
    rules: list[Rule],
    thresholds: list[float],
    profile: str = "default",
) -> RuleHit:
    """Evaluate each rule's condition in priority order until one is true."""
    props = feature.get("properties", {})
    ctx = EvalContext(props, zoom)
    bucket = zoom_bucket(zoom, thresholds)
    states = feature_states(feature, _condition_keys(rules, layer_id), NUMERIC_FIELDS)
    chosen: Rule | None = None
    for rule in ordered_rules(rules, profile):
        if rule.layer_id != layer_id:
            continue
        result = evaluate(rule.condition, ctx, fallback=False)
        ctx.steps.append(
            {
                "expr": f"rule {rule.id} ({rule.label or rule.id})",
                "result": result,
                "state": "boolean",
                "note": "condition evaluated in priority order",
            }
        )
        if result is True:
            chosen = rule
            break
    return _build_hit(chosen, layer_id, "sequential", ctx, bucket, states)


def _condition_keys(rules: list[Rule], layer_id: str) -> list[str]:
    keys: list[str] = []
    for rule in rules:
        if rule.layer_id != layer_id:
            continue
        for token in _walk(rule.condition):
            if (
                isinstance(token, list)
                and token
                and token[0] == "get"
                and token[1] not in keys
            ):
                keys.append(token[1])
    return keys


def _walk(expr: Any):
    yield expr
    if isinstance(expr, list):
        for sub in expr[1:]:
            yield from _walk(sub)


def compile_table(
    rules: list[Rule],
    thresholds: list[float],
    watched_keys: dict[str, list[str]],
    profile: str = "default",
) -> dict[str, Any]:
    """Pre-evaluate every rule for every bucket x attribute-state combination.

    The resulting table maps ``layer -> bucket -> state tuple -> winning rule``.
    Conditions are evaluated once here against synthetic features; runtime
    matching is then a dictionary lookup with no expression work.
    """
    table: dict[str, Any] = {"profile": profile, "layers": {}}
    for layer_id, keys in watched_keys.items():
        layer_rules = [r for r in rules if r.layer_id == layer_id]
        layer_table: dict[str, Any] = {}
        state_options = [STATE_KEYS] * len(keys)
        for bucket in all_buckets(thresholds):
            zoom = bucket_zoom(bucket, thresholds)
            bucket_table: dict[str, str | None] = {}
            for combo in product(*state_options):
                synth_props = {
                    key: STATE_VALUES[state]
                    for key, state in zip(keys, combo)
                    if state != "missing"
                }
                ctx = EvalContext(synth_props, zoom)
                winner: Rule | None = None
                for rule in ordered_rules(layer_rules, profile):
                    if evaluate(rule.condition, ctx, fallback=False) is True:
                        winner = rule
                        break
                bucket_table["|".join(combo)] = winner.id if winner else None
            layer_table[bucket] = bucket_table
        table["layers"][layer_id] = {"keys": keys, "table": layer_table}
    return table


def evaluate_compiled(
    feature: dict[str, Any],
    layer_id: str,
    zoom: float,
    rules: list[Rule],
    compiled: dict[str, Any],
    thresholds: list[float],
) -> RuleHit:
    """Look the feature up in the precompiled match table (no condition eval)."""
    bucket = zoom_bucket(zoom, thresholds)
    layer_info = compiled["layers"][layer_id]
    keys = layer_info["keys"]
    states = feature_states(feature, keys, NUMERIC_FIELDS)
    combo = "|".join(states[key] for key in keys)
    rule_id = layer_info["table"][bucket][combo]
    chosen = next((r for r in rules if r.id == rule_id), None)

    ctx = EvalContext(feature.get("properties", {}), zoom)
    ctx.log(
        ["table-lookup", layer_id, bucket, combo],
        rule_id,
        "compiled match-table lookup; no conditions evaluated at runtime",
    )
    hit = _build_hit(chosen, layer_id, "compiled", ctx, bucket, states)
    hit.note = f"table key={combo}"
    return hit


def _build_hit(
    rule: Rule | None,
    layer_id: str,
    strategy: str,
    ctx: EvalContext,
    bucket: str,
    states: dict[str, str],
) -> RuleHit:
    if rule is None:
        return RuleHit(
            rule_id=None,
            layer_id=layer_id,
            style={},
            strategy=strategy,
            trace=ctx.steps,
            bucket=bucket,
            state_map=states,
            fallback=True,
            note="no rule matched",
        )
    return RuleHit(
        rule_id=rule.id,
        layer_id=layer_id,
        style=dict(rule.style),
        strategy=strategy,
        trace=ctx.steps,
        bucket=bucket,
        state_map=states,
        fallback=rule.id.endswith("fallback"),
        note=rule.label,
    )


# ---------------------------------------------------------------------------
# Nested style dictionary: colors and widths keyed by zoom bucket and state.
# ---------------------------------------------------------------------------

NESTED_STYLES: dict[str, Any] = {
    "station": {
        "passengers": {
            "z<11": {
                "zero": {"color": "#8e44ad", "width": 1.0},
                "empty": {"color": "#95a5a6", "width": 1.0},
                "missing": {"color": "#7f8c8d", "width": 1.0},
                "failure": {"color": "#c0392b", "width": 1.0},
                "value": {"color": "#2980b9", "width": 1.0},
            },
            "z11-12": {
                "zero": {"color": "#8e44ad", "width": 2.0},
                "empty": {"color": "#95a5a6", "width": 2.0},
                "missing": {"color": "#7f8c8d", "width": 2.0},
                "failure": {"color": "#c0392b", "width": 2.0},
                "value": {"color": "#2980b9", "width": 2.5},
            },
            "z>=13": {
                "zero": {"color": "#8e44ad", "width": 3.0},
                "empty": {"color": "#bdc3c7", "width": 3.0},
                "missing": {"color": "#7f8c8d", "width": 3.0},
                "failure": {"color": "#e74c3c", "width": 3.0},
                "value": {"color": "#16a085", "width": 4.0},
            },
        }
    },
    "ferry": {
        "navigable": {
            "z<11": {
                "false": {"color": "#c0392b", "width": 1.0},
                "zero": {"color": "#c0392b", "width": 1.0},
                "empty": {"color": "#2471a3", "width": 1.0},
                "missing": {"color": "#2471a3", "width": 1.0},
                "failure": {"color": "#2471a3", "width": 1.0},
                "value": {"color": "#1e8449", "width": 1.0},
            },
            "z11-12": {
                "false": {"color": "#c0392b", "width": 2.0},
                "zero": {"color": "#c0392b", "width": 2.0},
                "empty": {"color": "#2471a3", "width": 2.0},
                "missing": {"color": "#2471a3", "width": 2.0},
                "failure": {"color": "#2471a3", "width": 2.0},
                "value": {"color": "#1e8449", "width": 2.5},
            },
            "z>=13": {
                "false": {"color": "#e74c3c", "width": 3.0},
                "zero": {"color": "#e74c3c", "width": 3.0},
                "empty": {"color": "#2e86c1", "width": 3.0},
                "missing": {"color": "#2e86c1", "width": 3.0},
                "failure": {"color": "#2e86c1", "width": 3.0},
                "value": {"color": "#229954", "width": 4.0},
            },
        }
    },
}


def resolve_nested(
    layer_type: str,
    field: str,
    state: str,
    zoom: float,
    thresholds: list[float],
) -> dict[str, Any]:
    """Walk the nested dictionary and return the style plus the levels hit.

    The nested table is authored with canonical bucket names; an edited
    threshold set still maps onto the same bucket *positions* (below /
    between / above the thresholds), so lookups use bucket order rather than
    matching edited names literally.
    """
    bucket = zoom_bucket(zoom, thresholds)
    field_table = NESTED_STYLES[layer_type][field]
    canonical_buckets = list(field_table.keys())
    bounds = sorted(thresholds)
    position = sum(1 for bound in bounds if zoom >= bound)
    position = min(position, len(canonical_buckets) - 1)
    bucket_table = field_table[canonical_buckets[position]]
    if state not in bucket_table:
        state = "missing"
    style = dict(bucket_table[state])
    style["_levels"] = [layer_type, field, bucket, state]
    style["_canonical_bucket"] = canonical_buckets[position]
    style["_bucket"] = bucket
    return style
