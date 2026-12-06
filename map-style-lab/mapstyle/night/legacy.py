"""格式迁移前的地图样式表达式：原样封存 + 用原引擎回读旧颜色暗示。

``export_legacy_expression`` 直接从工程里的 :data:`mapstyle.engine.sample.all_rules`
与样例文档序列化，不做任何“迁移友好”改写；落盘的 JSON 就是迁移前的原样成件，
可被 :func:`load_legacy_rules` 重建为 :class:`~mapstyle.engine.styles.Rule`，
再交给同一条表达式求值链，因此夜航新资料里的旧样式线索不是手抄的颜色，
而是原表达式对旧属性的真实求值结果。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..engine.sample import SAMPLE_DOCUMENT, ZOOM_THRESHOLDS, all_rules
from ..engine.styles import Rule, evaluate_sequential

LEGACY_FORMAT = "map-style-expression/legacy-preserved-v1"
LEGACY_ZOOM = 10.0


def _rule_to_dict(rule: Rule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "layer_id": rule.layer_id,
        "condition": rule.condition,
        "style": dict(rule.style),
        "label": rule.label,
        "priority": rule.priority,
    }


def export_legacy_expression() -> dict[str, Any]:
    """Return the verbatim pre-migration style expression document.

    The rule list is the exact object graph shipped in the engineering
    files (same ids, conditions, styles and priorities); only JSON-shaping
    happens here so the artifact is byte-readable by any JSON client.
    """
    return {
        "format": LEGACY_FORMAT,
        "name": SAMPLE_DOCUMENT["name"],
        "preservation": "pre-migration-verbatim",
        "source_module": "mapstyle.engine.sample",
        "zoom_for_verdict": LEGACY_ZOOM,
        "thresholds": list(SAMPLE_DOCUMENT.get("thresholds", ZOOM_THRESHOLDS)),
        "layers": [
            {
                "id": layer["id"],
                "type": layer["type"],
                "field": layer["field"],
                "feature_count": len(layer["features"]),
            }
            for layer in SAMPLE_DOCUMENT["layers"]
        ],
        "rules": [_rule_to_dict(rule) for rule in all_rules()],
    }


def legacy_expression_json() -> str:
    """Stable-ish pretty JSON text of the preserved expression."""
    return json.dumps(export_legacy_expression(), ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def expression_sha256(payload: dict[str, Any] | str) -> str:
    if isinstance(payload, str):
        raw = payload.encode("utf-8")
    else:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_legacy_rules(document: dict[str, Any]) -> list[Rule]:
    """Rebuild Rule objects from a preserved legacy expression artifact."""
    rules: list[Rule] = []
    for row in document["rules"]:
        rules.append(
            Rule(
                id=row["id"],
                layer_id=row["layer_id"],
                condition=row["condition"],
                style=dict(row["style"]),
                label=row.get("label", ""),
                priority=int(row.get("priority", 0)),
            )
        )
    return rules


def legacy_verdict(
    legacy_ref: dict[str, Any],
    preserved: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate the preserved ferry rules against one link's old properties.

    Returns the winning legacy rule, its colour/passable flag and the
    ``implies_night`` reading of the old colour language:

    * ``True``  — 旧样式显式允许通航（绿），颜色暗示该渡日夜航；
    * ``False`` — 旧样式显式禁行（红），颜色暗示停航；
    * ``None``  — 旧记录缺失/空值落到蓝色回退，颜色不构成夜航暗示。
    """
    preserved = preserved or export_legacy_expression()
    rules = load_legacy_rules(preserved)
    layer_id = legacy_ref["layer_id"]
    props = dict(legacy_ref.get("properties", {}))
    feature = {"id": "legacy-link", "geometry": [0, 0], "properties": props}
    thresholds = list(preserved.get("thresholds", ZOOM_THRESHOLDS))
    hit = evaluate_sequential(
        feature, layer_id, LEGACY_ZOOM, rules, thresholds, "default"
    )
    style = hit.style or {}
    passable = style.get("passable", None)
    if passable is True:
        implies: bool | None = True
    elif passable is False:
        implies = False
    else:
        implies = None
    return {
        "rule_id": hit.rule_id,
        "label": hit.note or "",
        "color": style.get("color"),
        "width": style.get("width"),
        "passable": passable if isinstance(passable, bool) else None,
        "implies_night": implies,
        "bucket": hit.bucket,
        "state_map": hit.state_map,
    }
