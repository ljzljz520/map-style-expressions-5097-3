"""Sample map: an empty-attribute station document, two ferry layers, rules.

The document deliberately covers every attribute state so the GUI opens with
something to inspect immediately:

* station properties may hold a real ``0``, an empty string/null, be absent,
  or fail a numeric conversion;
* ``ferry-restricted`` carries an explicit deny value, while
  ``ferry-unknown`` is drawn with the same symbol logic but has no
  ``navigable`` field at all;
* one station holds BOTH a zero field and a missing field, used to prove a
  zero value can never pick up the default/missing colour.
"""

from __future__ import annotations

from typing import Any

from .styles import Rule

ZOOM_THRESHOLDS = [11.0, 13.0]

# GeoJSON-like feature collection. Geometry is simple point [x, y] in canvas
# units (0..100); the drawing canvas applies its own scaling.
SAMPLE_DOCUMENT: dict[str, Any] = {
    "name": "empty-attribute-station-map",
    "thresholds": ZOOM_THRESHOLDS,
    "layers": [
        {
            "id": "station",
            "type": "station",
            "field": "passengers",
            "features": [
                {
                    "id": "st-zero",
                    "label": "真零站点 passengers=0",
                    "geometry": [18, 70],
                    "properties": {"passengers": 0, "name": "Zero Crossing"},
                },
                {
                    "id": "st-empty",
                    "label": "空值站点 passengers=\"\"",
                    "geometry": [38, 70],
                    "properties": {"passengers": "", "name": "Empty Field"},
                },
                {
                    "id": "st-null",
                    "label": "null 站点 passengers=null",
                    "geometry": [58, 70],
                    "properties": {"passengers": None, "name": "Null Field"},
                },
                {
                    "id": "st-missing",
                    "label": "缺字段站点（无 passengers）",
                    "geometry": [78, 70],
                    "properties": {"name": "No Field"},
                },
                {
                    "id": "st-fail",
                    "label": "计算失败站点 passengers=\"N/A\"",
                    "geometry": [18, 42],
                    "properties": {"passengers": "N/A", "name": "Bad Number"},
                },
                {
                    "id": "st-value",
                    "label": "正常值站点 passengers=120",
                    "geometry": [38, 42],
                    "properties": {"passengers": 120, "name": "Riverside"},
                },
                {
                    "id": "st-mixed",
                    "label": "零与缺失并存 passengers=0, 无 level 字段",
                    "geometry": [58, 42],
                    "properties": {"passengers": 0, "name": "Mixed Signals"},
                },
                {
                    "id": "st-missing-near",
                    "label": "碰撞对：缺失字段占位，阈值后与空值占位重叠",
                    "geometry": [49, 70],
                    "properties": {"name": "Missing Neighbour"},
                },
            ],
        },
        {
            "id": "ferry-restricted",
            "type": "ferry",
            "field": "navigable",
            "features": [
                {
                    "id": "fy-denied",
                    "label": "显式禁行渡口 navigable=false",
                    "geometry": [62, 22],
                    "properties": {"navigable": False, "name": "Closed Ferry"},
                },
                {
                    "id": "fy-allowed",
                    "label": "允许通航渡口 navigable=true",
                    "geometry": [82, 22],
                    "properties": {"navigable": True, "name": "Open Ferry"},
                },
            ],
        },
        {
            "id": "ferry-unknown",
            "type": "ferry",
            "field": "navigable",
            "features": [
                {
                    "id": "fy-nofield",
                    "label": "缺通航字段渡口（无 navigable）",
                    "geometry": [72, 12],
                    "properties": {"name": "Unsurveyed Ferry"},
                },
            ],
        },
    ],
}


def station_rules() -> list[Rule]:
    """Rules keyed on passengers state. Order here is the default priority."""
    field = ["to-number", ["get", "passengers"]]
    return [
        Rule(
            id="station-zero",
            layer_id="station",
            condition=["all", ["==", ["get", "passengers"], 0], ["not", ["empty", ["get", "passengers"]]]],
            style={"color": "#8e44ad", "width": 3.0, "symbol": "circle"},
            label="显式零值（不取缺省色）",
            priority=10,
        ),
        Rule(
            id="station-failure",
            layer_id="station",
            condition=[
                "all",
                ["has", "passengers"],
                ["not", ["empty", ["get", "passengers"]]],
                ["failed", field],
            ],
            style={"color": "#e74c3c", "width": 3.0, "symbol": "cross"},
            label="数值转换失败（字段存在但非数值）",
            priority=20,
        ),
        Rule(
            id="station-empty",
            layer_id="station",
            condition=["empty", ["get", "passengers"]],
            style={"color": "#bdc3c7", "width": 2.0, "symbol": "ring"},
            label="空值（null 或空串）",
            priority=30,
        ),
        Rule(
            id="station-missing",
            layer_id="station",
            condition=["missing", ["get", "passengers"]],
            style={"color": "#7f8c8d", "width": 2.0, "symbol": "diamond"},
            label="字段缺失",
            priority=40,
        ),
        Rule(
            id="station-value",
            layer_id="station",
            condition=["all", [">", field, 0], ["not", ["empty", ["get", "passengers"]]]],
            style={"color": "#16a085", "width": 4.0, "symbol": "circle"},
            label="正常正值",
            priority=50,
        ),
        Rule(
            id="station-fallback",
            layer_id="station",
            condition=True,
            style={"color": "#34495e", "width": 1.5, "symbol": "circle"},
            label="显式回退（缺省色，零值不可命中）",
            priority=90,
        ),
    ]


def ferry_rules() -> list[Rule]:
    """Same rule set attached to both ferry layers; styles identical on
    fallback so the two drawings share a default colour, but missing/empty
    states are flagged as unknown rather than passable."""
    nav = ["get", "navigable"]
    return [
        Rule(
            id="ferry-deny",
            layer_id="__LAYER__",
            condition=["any", ["==", nav, False], ["==", nav, 0]],
            style={"color": "#e74c3c", "width": 3.0, "symbol": "half-circle", "passable": False},
            label="显式禁行值",
            priority=10,
        ),
        Rule(
            id="ferry-allow",
            layer_id="__LAYER__",
            condition=["==", nav, True],
            style={"color": "#229954", "width": 3.0, "symbol": "half-circle", "passable": True},
            label="显式允许通航",
            priority=20,
        ),
        Rule(
            id="ferry-fallback",
            layer_id="__LAYER__",
            condition=True,
            style={"color": "#2e86c1", "width": 2.0, "symbol": "half-circle", "passable": None},
            label="缺通航数据：颜色照常渲染，但通行状态未知（不得当允许）",
            priority=90,
        ),
    ]


def all_rules() -> list[Rule]:
    rules = list(station_rules())
    for layer_id in ("ferry-restricted", "ferry-unknown"):
        for template in ferry_rules():
            rules.append(
                Rule(
                    id=f"{layer_id}-{template.id}",
                    layer_id=layer_id,
                    condition=template.condition,
                    style=dict(template.style),
                    label=template.label,
                    priority=template.priority,
                )
            )
    return rules


WATCHED_KEYS = {
    "station": ["passengers"],
    "ferry-restricted": ["navigable"],
    "ferry-unknown": ["navigable"],
}
