"""Pipeline facade: evaluation, pick results, collision and document state.

The GUI talks to this module only. It owns the working document (a deep copy
of the shipped sample), the undo/redo history for the "replay expression
step by step" workflow, and the single-input snapshots used for side-by-side
comparison of actual hit rules.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from .collision import collision_pass, placeholder_radius
from .sample import SAMPLE_DOCUMENT, WATCHED_KEYS, all_rules
from .styles import (
    RuleHit,
    compile_table,
    evaluate_compiled,
    evaluate_sequential,
    resolve_nested,
    zoom_bucket,
)
from .values import classify, state_name


def fresh_document() -> dict[str, Any]:
    return copy.deepcopy(SAMPLE_DOCUMENT)


@dataclass
class RenderedFeature:
    feature_id: str
    layer_id: str
    label: str
    geometry: list[float]
    properties: dict[str, Any]
    sequential: RuleHit
    compiled: RuleHit
    nested: dict[str, Any]
    passable: Any
    route_hint: str
    radius: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_id": self.feature_id,
            "layer_id": self.layer_id,
            "label": self.label,
            "geometry": self.geometry,
            "properties": _json_properties(self.properties),
            "states": {
                key: state_name(
                    classify(self.properties, key), numeric=(key == "passengers")
                )
                for key in ("passengers", "navigable", "level")
            },
            "sequential": self.sequential.to_dict(),
            "compiled": self.compiled.to_dict(),
            "strategies_agree": self.sequential.rule_id == self.compiled.rule_id,
            "nested": self.nested,
            "passable": self.passable,
            "route_hint": self.route_hint,
            "radius": self.radius,
        }


def _json_properties(props: dict[str, Any]) -> dict[str, Any]:
    from .values import EMPTY, MISSING  # local import to avoid cycles

    out: dict[str, Any] = {}
    for key, value in props.items():
        if value is EMPTY or value is MISSING:
            out[key] = None
        else:
            out[key] = value
    return out


class Pipeline:
    def __init__(self, document: dict[str, Any] | None = None) -> None:
        self.document = document or fresh_document()
        self.profile = "default"
        self.strategy = "sequential"
        self.zoom = 10.0
        self._rules = all_rules()
        self._compiled = compile_table(
            self._rules, self.thresholds, WATCHED_KEYS, self.profile
        )
        self.undo_stack: list[dict[str, Any]] = []
        self.redo_stack: list[dict[str, Any]] = []
        self.snapshots: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ doc
    @property
    def thresholds(self) -> list[float]:
        return list(self.document["thresholds"])

    def layers(self) -> list[dict[str, Any]]:
        return self.document["layers"]

    def find_feature(self, feature_id: str) -> tuple[str, dict[str, Any]]:
        for layer in self.layers():
            for feature in layer["features"]:
                if feature["id"] == feature_id:
                    return layer["id"], feature
        raise KeyError(feature_id)

    def set_threshold(self, index: int, value: float) -> None:
        self._push_history()
        self.document["thresholds"][index] = float(value)
        self._recompile()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = float(zoom)

    def set_profile(self, profile: str) -> None:
        self.profile = profile
        self._recompile()

    def set_strategy(self, strategy: str) -> None:
        if strategy not in ("sequential", "compiled"):
            raise ValueError(strategy)
        self.strategy = strategy

    def update_property(self, feature_id: str, key: str, value: Any) -> None:
        """Change exactly one input; records history for stepwise redo."""
        self._push_history()
        _, feature = self.find_feature(feature_id)
        if value == "__DELETE__":
            feature["properties"].pop(key, None)
        else:
            feature["properties"][key] = value

    def restore_original(self) -> None:
        self._push_history()
        original = fresh_document()
        self.document["thresholds"] = original["thresholds"]
        for layer in self.document["layers"]:
            src = next(l for l in original["layers"] if l["id"] == layer["id"])
            for feature in layer["features"]:
                source = next(f for f in src["features"] if f["id"] == feature["id"])
                feature["properties"] = copy.deepcopy(source["properties"])
        self._recompile()

    def _push_history(self) -> None:
        self.undo_stack.append(copy.deepcopy(self.document))
        self.redo_stack.clear()

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(copy.deepcopy(self.document))
        self.document = self.undo_stack.pop()
        self._recompile()
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(copy.deepcopy(self.document))
        self.document = self.redo_stack.pop()
        self._recompile()
        return True

    def take_snapshot(self, label: str) -> dict[str, Any]:
        snapshot = {
            "label": label,
            "document": copy.deepcopy(self.document),
            "render": self.render(),
        }
        self.snapshots.append(snapshot)
        return snapshot

    def _recompile(self) -> None:
        self._compiled = compile_table(
            self._rules, self.thresholds, WATCHED_KEYS, self.profile
        )

    # -------------------------------------------------------------- evaluate
    def evaluate_feature(self, layer_id: str, feature: dict[str, Any]) -> RenderedFeature:
        layer = next(l for l in self.layers() if l["id"] == layer_id)
        field = layer["field"]
        seq = evaluate_sequential(
            feature, layer_id, self.zoom, self._rules, self.thresholds, self.profile
        )
        comp = evaluate_compiled(
            feature, layer_id, self.zoom, self._rules, self._compiled, self.thresholds
        )
        state = state_name(
            classify(feature["properties"], field), numeric=(field == "passengers")
        )
        nested = resolve_nested(
            layer["type"], field, state, self.zoom, self.thresholds
        )
        # Rule owns colour/symbol; the nested dictionary owns the width that
        # steps up at shared zoom thresholds. Both hits receive the same
        # bucket width so the two strategies render identically.
        for hit in (seq, comp):
            if hit.style:
                hit.style["width"] = nested["width"]
                hit.style["nested_levels"] = nested["_levels"]
        hit = seq if self.strategy == "sequential" else comp
        passable = hit.style.get("passable", "n/a")
        route_hint = self._route_hint(layer["type"], state, passable)
        radius = placeholder_radius(hit.style, self.zoom, self.thresholds)
        return RenderedFeature(
            feature_id=feature["id"],
            layer_id=layer_id,
            label=feature.get("label", feature["id"]),
            geometry=list(feature["geometry"]),
            properties=feature["properties"],
            sequential=seq,
            compiled=comp,
            nested=nested,
            passable=passable,
            route_hint=route_hint,
            radius=radius,
        )

    @staticmethod
    def _route_hint(layer_type: str, state: str, passable: Any) -> str:
        if layer_type != "ferry":
            return "陆地站点，无通航路线"
        if passable is True:
            return "路线可规划：显式允许通航"
        if passable is False:
            return "路线禁行：显式禁行值"
        return (
            f"路线不可判定（属性状态={state}）：缺失/空值不得当作允许通过，"
            "必须人工核实"
        )

    def render(self) -> dict[str, Any]:
        rendered: list[RenderedFeature] = []
        features_by_layer: dict[str, list[dict[str, Any]]] = {}
        for layer in self.layers():
            features_by_layer[layer["id"]] = layer["features"]
            for feature in layer["features"]:
                rendered.append(self.evaluate_feature(layer["id"], feature))
        hits = {r.feature_id: r.sequential for r in rendered}
        placeholders = collision_pass(
            features_by_layer, hits, self._rules, self.zoom, self.thresholds
        )
        kept = {p.feature_id: p.kept for p in placeholders}
        return {
            "zoom": self.zoom,
            "bucket": zoom_bucket(self.zoom, self.thresholds),
            "thresholds": self.thresholds,
            "profile": self.profile,
            "strategy": self.strategy,
            "features": [
                {**r.to_dict(), "visible": kept[r.feature_id]}
                for r in rendered
            ],
            "placeholders": [p.to_dict() for p in placeholders],
        }

    def pick(self, x: float, y: float, tolerance: float = 6.0) -> dict[str, Any] | None:
        """Pick tool: return the feature under the point with its rule source."""
        best: tuple[float, RenderedFeature] | None = None
        for layer in self.layers():
            for feature in layer["features"]:
                rendered = self.evaluate_feature(layer["id"], feature)
                fx, fy = rendered.geometry
                distance = ((fx - x) ** 2 + (fy - y) ** 2) ** 0.5
                if distance <= rendered.radius + tolerance:
                    if best is None or distance < best[0]:
                        best = (distance, rendered)
        if best is None:
            return None
        rendered = best[1]
        active = rendered.sequential if self.strategy == "sequential" else rendered.compiled
        return {
            "feature": rendered.to_dict(),
            "active_strategy": self.strategy,
            "active_rule_id": active.rule_id,
            "active_rule_source": {
                "rule_id": active.rule_id,
                "layer_id": active.layer_id,
                "bucket": active.bucket,
                "state_map": active.state_map,
                "fallback": active.fallback,
                "note": active.note,
                "style": active.style,
            },
            "route_hint": rendered.route_hint,
        }

    def match_table(self) -> dict[str, Any]:
        return self._compiled

    def priority_report(self) -> dict[str, Any]:
        """Run both strategies over every feature and list any disagreement."""
        rows = []
        for layer in self.layers():
            for feature in layer["features"]:
                rendered = self.evaluate_feature(layer["id"], feature)
                rows.append(
                    {
                        "feature_id": feature["id"],
                        "layer_id": layer["id"],
                        "sequential_rule": rendered.sequential.rule_id,
                        "compiled_rule": rendered.compiled.rule_id,
                        "agree": rendered.sequential.rule_id
                        == rendered.compiled.rule_id,
                        "bucket": rendered.sequential.bucket,
                        "states": rendered.sequential.state_map,
                    }
                )
        return {"profile": self.profile, "rows": rows}
