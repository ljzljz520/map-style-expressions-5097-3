"""夜航地图主题包迁入：新资料（部分班次留有灯号）与旧样式线索。

坐标沿用 map-style-lab 画布约定：点坐标为 0..100 的画布单位，y 轴向北为正，
前端投影时翻转。每条连线（渡线）携带：

* ``legacy`` —— 迁移前地图样式表达式在旧渡口图层上的输入属性，
  由 :mod:`mapstyle.night.legacy` 用保留下来的原样表达式重新求值，
  得到旧颜色对“是否夜航”的暗示；
* ``trips`` —— 新资料的班次灯号。只有部分班次留有 ``light``
  （green/white 为在航灯号，red 为停航警示灯，None 即夜灯缺记）。
"""

from __future__ import annotations

from typing import Any

PROJECT_ID = "night-voyage-map"
PROJECT_NAME = "夜航地图的主题包迁入"

# 落盘工程内的相对路径（NightProject 根目录下）。
PATH_LEGACY_EXPRESSION = "source/legacy-map-style.expression.json"
PATH_NIGHT_SURVEY = "source/night-survey.json"
PATH_MISSING_LIGHT = "artifacts/night-light-missing.json"
PATH_THEME_PACKAGE = "artifacts/night-theme-package.json"
PATH_DELIVERY_REPORT = "artifacts/delivery-report.json"
PATH_PROJECT_META = "project.json"
PATH_OPERATION_LOG = "operations.jsonl"

ARTIFACT_PATHS = [
    PATH_LEGACY_EXPRESSION,
    PATH_NIGHT_SURVEY,
    PATH_MISSING_LIGHT,
    PATH_THEME_PACKAGE,
    PATH_DELIVERY_REPORT,
]

# 纸图样张默认分幅：2 列 × 2 行，一条纵向接缝、一条横向接缝。
DEFAULT_SHEET_LAYOUT: dict[str, Any] = {
    "cols": 2,
    "rows": 2,
    # 键为 "V<c>R<r>"（纵向接缝段的水平错位，数据单位）或
    # "H<r>C<c>"（横向接缝段的垂直错位）。0 表示相邻图幅接缝对齐。
    "seam_offsets": {},
    "stagger_amplitude": 0.0,
}

NIGHT_SURVEY: dict[str, Any] = {
    "schema": "night-survey/v1",
    "name": "夜航渡口新资料（灯号班次）",
    "bounds": {"minx": 8.0, "maxx": 94.0, "miny": 14.0, "maxy": 90.0},
    "river": [
        [4, 60], [18, 58], [30, 55], [44, 56], [52, 54],
        [62, 50], [74, 46], [86, 48], [98, 52],
    ],
    "ports": [
        {"id": "P01", "name": "津口", "bank": "北岸", "geometry": [16, 80],
         "note": "北岸西端返程集散点"},
        {"id": "P02", "name": "芦湾", "bank": "北岸", "geometry": [42, 84],
         "note": "北岸中部渔村渡口"},
        {"id": "P03", "name": "星桥", "bank": "北岸", "geometry": [70, 80],
         "note": "北岸东端，邻星桥闸"},
        {"id": "P04", "name": "石浦", "bank": "东岸", "geometry": [90, 58],
         "note": "东岸石浦港，早先画布裁定已停夜班"},
        {"id": "P05", "name": "灯洲", "bank": "中洲", "geometry": [52, 54],
         "note": "河心灯洲，夜航集会与返程起点"},
        {"id": "P06", "name": "榕渡", "bank": "南岸", "geometry": [24, 26],
         "note": "南岸西端榕树渡口"},
        {"id": "P07", "name": "下沙", "bank": "南岸", "geometry": [50, 20],
         "note": "南岸中部下沙码头"},
        {"id": "P08", "name": "南闸", "bank": "南岸", "geometry": [78, 26],
         "note": "南岸东端南闸口"},
    ],
    "links": [
        {
            "id": "L01", "name": "津口—灯洲", "from": "P01", "to": "P05",
            "bend": 7.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": True, "name": "旧图绿灯渡"}},
            "trips": [
                {"trip_id": "L01-N1", "time": "21:05", "light": "green"},
                {"trip_id": "L01-N2", "time": "23:50", "light": None},
            ],
        },
        {
            "id": "L02", "name": "芦湾—灯洲", "from": "P02", "to": "P05",
            "bend": -5.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": True}},
            "trips": [
                {"trip_id": "L02-N1", "time": "22:10", "light": "white"},
            ],
        },
        {
            "id": "L03", "name": "星桥—灯洲", "from": "P03", "to": "P05",
            "bend": 8.0,
            "legacy": {"layer_id": "ferry-unknown", "properties": {"name": "旧图缺字段渡"}},
            "trips": [
                {"trip_id": "L03-N1", "time": "21:30", "light": None},
                {"trip_id": "L03-N2", "time": "23:10", "light": None},
            ],
        },
        {
            "id": "L04", "name": "石浦—灯洲", "from": "P04", "to": "P05",
            "bend": -6.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": False}},
            "trips": [
                {"trip_id": "L04-N1", "time": "20:50", "light": "red"},
            ],
        },
        {
            "id": "L05", "name": "榕渡—灯洲", "from": "P05", "to": "P06",
            "bend": 6.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": True}},
            "trips": [
                {"trip_id": "L05-N1", "time": "22:00", "light": "green"},
                {"trip_id": "L05-N2", "time": "23:30", "light": "green"},
            ],
        },
        {
            "id": "L06", "name": "下沙—灯洲", "from": "P05", "to": "P07",
            "bend": -7.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": True}},
            "trips": [
                {"trip_id": "L06-N1", "time": "21:40", "light": None},
                {"trip_id": "L06-N2", "time": "23:20", "light": None},
            ],
        },
        {
            "id": "L07", "name": "下沙—南闸", "from": "P07", "to": "P08",
            "bend": 5.0,
            "legacy": {"layer_id": "ferry-unknown", "properties": {"name": "旧图蓝色回退渡"}},
            "trips": [
                {"trip_id": "L07-N1", "time": "22:30", "light": "white"},
            ],
        },
        {
            "id": "L08", "name": "榕渡—下沙", "from": "P06", "to": "P07",
            "bend": -6.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": False}},
            "trips": [
                {"trip_id": "L08-N1", "time": "21:15", "light": None},
            ],
        },
        {
            "id": "L09", "name": "石浦—南闸", "from": "P04", "to": "P08",
            "bend": 8.0,
            "legacy": {"layer_id": "ferry-restricted",
                       "properties": {"navigable": True}},
            "trips": [
                {"trip_id": "L09-N1", "time": "21:20", "light": "green"},
                {"trip_id": "L09-N2", "time": "23:05", "light": None},
            ],
        },
        {
            "id": "L10", "name": "星桥—南闸", "from": "P03", "to": "P08",
            "bend": -9.0,
            "legacy": {"layer_id": "ferry-unknown", "properties": {}},
            "trips": [
                {"trip_id": "L10-N1", "time": "22:40", "light": None},
            ],
        },
    ],
    # 交付时关心的返程：夜航集会起点 P05 灯洲，旅客需要回到北岸/南岸各点。
    "return_check": {
        "origin": "P05",
        "label": "灯洲夜集旅客返程",
        "required_returns": ["P01", "P02", "P06"],
        "all_targets": ["P01", "P02", "P03", "P04", "P06", "P07", "P08"],
    },
}

# 启动工程时写入 operations.jsonl 的“早先画布操作”。制图编辑之后从这份
# 落盘日志回放，即可在画布上再现当初的决定（含 P04 停夜班与 L06 沿用旧连线）。
SEED_OPERATIONS: list[dict[str, Any]] = [
    {
        "op": "port_stop_set",
        "args": {"port_id": "P04", "stopped": True,
                 "note": "早先画布操作：东岸石浦渡口已停夜班"},
        "actor": "cartographer",
        "surface": "night-canvas",
    },
    {
        "op": "link_decision",
        "args": {"link_id": "L06", "policy": "carry-legacy",
                 "note": "早先决定：夜灯缺记，沿用旧样式绿色连线（下沙返程）"},
        "actor": "cartographer",
        "surface": "night-canvas",
    },
    {
        "op": "link_decision",
        "args": {"link_id": "L08", "policy": "light-only",
                 "note": "早先决定：旧样式本为显式禁行红，缺灯号不沿用"},
        "actor": "cartographer",
        "surface": "night-canvas",
    },
    {
        "op": "sheet_layout",
        "args": {"cols": 2, "rows": 2, "seam_offsets": {}, "stagger_amplitude": 0.0},
        "actor": "cartographer",
        "surface": "paper-sheets",
    },
]

POLICIES = ("undecided", "light-only", "carry-legacy", "hold")
POLICY_LABELS = {
    "undecided": "未裁定",
    "light-only": "只认灯号",
    "carry-legacy": "沿用旧连线",
    "hold": "暂缓出图",
}

# 纸面夜图可信度分级（同时驱动新主题包表达式规则与画布配色）。
CREDIBILITY = {
    "lamp-confirmed": {
        "label": "灯号证实可信",
        "color_paper": "#0e7a5f",
        "color_dark": "#35e0a0",
        "line": "solid",
        "walkable": True,
        "evidence": "新资料留有在航灯号（green/white）",
    },
    "legacy-carried": {
        "label": "旧连线沿用·推断可信",
        "color_paper": "#9a6b00",
        "color_dark": "#f0b429",
        "line": "dashed",
        "walkable": True,
        "evidence": "夜灯缺记，制图编辑选择沿用迁移前旧样式连线",
    },
    "lamp-red-stop": {
        "label": "灯号示停",
        "color_paper": "#b3362c",
        "color_dark": "#ff6b6b",
        "line": "red-dash",
        "walkable": False,
        "evidence": "新资料留有红色停航警示灯号",
    },
    "unverified": {
        "label": "夜灯缺记·未沿用",
        "color_paper": "#8a8372",
        "color_dark": "#7d8a99",
        "line": "dotted",
        "walkable": False,
        "evidence": "无在航灯号且未选择沿用旧连线",
    },
    "port-stopped": {
        "label": "渡口已停夜班",
        "color_paper": "#8c2f26",
        "color_dark": "#ff5d5d",
        "line": "barrier",
        "walkable": False,
        "evidence": "画布条件：所属渡口已标记停夜班",
    },
    "held": {
        "label": "暂缓出图",
        "color_paper": "#6e6250",
        "color_dark": "#9aa7b5",
        "line": "dotted",
        "walkable": False,
        "evidence": "制图编辑裁定暂缓，不进入夜图走通线",
    },
}
