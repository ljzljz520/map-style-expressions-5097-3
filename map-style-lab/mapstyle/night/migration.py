"""夜航主题包迁入的纯领域逻辑：回放、可信度、走通线、交付与牵连 diff。

不碰文件系统与 HTTP，便于单元测试；:mod:`mapstyle.night.store` 负责落盘，
:mod:`mapstyle.night.service` 负责组装视图模型。
"""

from __future__ import annotations

from collections import deque
from typing import Any

from .dataset import (
    CREDIBILITY,
    DEFAULT_SHEET_LAYOUT,
    POLICIES,
)


# ----------------------------------------------------------------- 操作回放
def initial_state() -> dict[str, Any]:
    return {
        "stopped_ports": {},   # port_id -> True（仅记录停夜班的渡口）
        "decisions": {},       # link_id -> policy
        "layout": {
            "cols": DEFAULT_SHEET_LAYOUT["cols"],
            "rows": DEFAULT_SHEET_LAYOUT["rows"],
            "seam_offsets": dict(DEFAULT_SHEET_LAYOUT["seam_offsets"]),
            "stagger_amplitude": DEFAULT_SHEET_LAYOUT["stagger_amplitude"],
        },
        "sealed": False,
    }


def apply_operation(state: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    op = entry.get("op")
    args = entry.get("args", {}) or {}
    if op == "port_stop_set":
        port_id = args["port_id"]
        if bool(args.get("stopped", True)):
            state["stopped_ports"][port_id] = True
        else:
            state["stopped_ports"].pop(port_id, None)
    elif op == "link_decision":
        link_id = args["link_id"]
        policy = args["policy"]
        if policy not in POLICIES:
            raise ValueError(f"unknown migration policy: {policy!r}")
        if policy == "undecided":
            state["decisions"].pop(link_id, None)
        else:
            state["decisions"][link_id] = policy
    elif op == "sheet_layout":
        state["layout"] = {
            "cols": int(args.get("cols", state["layout"]["cols"])),
            "rows": int(args.get("rows", state["layout"]["rows"])),
            "seam_offsets": dict(args.get("seam_offsets", {}) or {}),
            "stagger_amplitude": float(
                args.get("stagger_amplitude", state["layout"]["stagger_amplitude"])
            ),
        }
    elif op == "style_sealed":
        state["sealed"] = bool(args.get("sealed", True))
    return state


def replay_state(operations: list[dict[str, Any]]) -> dict[str, Any]:
    """Rebuild the editor state by re-applying the persisted canvas log."""
    state = initial_state()
    trace: list[dict[str, Any]] = []
    for index, entry in enumerate(operations):
        before = _state_fingerprint(state)
        apply_operation(state, entry)
        trace.append(
            {
                "seq": entry.get("seq", index + 1),
                "op": entry.get("op"),
                "args": entry.get("args", {}),
                "actor": entry.get("actor", "cartographer"),
                "surface": entry.get("surface", ""),
                "note": (entry.get("args") or {}).get("note", ""),
                "changed": before != _state_fingerprint(state),
            }
        )
    return {"state": state, "trace": trace}


def _state_fingerprint(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "stopped_ports": dict(state["stopped_ports"]),
        "decisions": dict(state["decisions"]),
        "layout": json_safe(state["layout"]),
        "sealed": state["sealed"],
    }


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


# ------------------------------------------------------------- 灯号缺记成件
def lamp_summary(link: dict[str, Any]) -> dict[str, int]:
    trips = link.get("trips", [])
    lamp_trips = [t for t in trips if t.get("light") in ("green", "white", "red")]
    go_lamp = [t for t in trips if t.get("light") in ("green", "white")]
    red_lamp = [t for t in trips if t.get("light") == "red"]
    missing = [t for t in trips if t.get("light") is None]
    return {
        "trip_count": len(trips),
        "lamp_count": len(lamp_trips),
        "go_lamp_count": len(go_lamp),
        "red_lamp_count": len(red_lamp),
        "missing_light_count": len(missing),
        "missing_trip_ids": [t["trip_id"] for t in missing],
    }


def build_missing_light_artifact(
    survey: dict[str, Any],
    legacy_by_link: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The immutable 夜灯缺记 ledger: every missing lamp record, readable back."""
    legacy_by_link = legacy_by_link or {}
    missing_links: list[dict[str, Any]] = []
    missing_trips: list[dict[str, Any]] = []
    for link in survey["links"]:
        summary = lamp_summary(link)
        for trip in link["trips"]:
            if trip.get("light") is None:
                missing_trips.append(
                    {
                        "link_id": link["id"],
                        "trip_id": trip["trip_id"],
                        "time": trip.get("time"),
                        "record": "night-light-missing",
                    }
                )
        if summary["lamp_count"] == 0:
            verdict = legacy_by_link.get(link["id"], {})
            missing_links.append(
                {
                    "link_id": link["id"],
                    "name": link["name"],
                    "from_port": link["from"],
                    "to_port": link["to"],
                    "trip_count": summary["trip_count"],
                    "missing_trip_ids": summary["missing_trip_ids"],
                    "legacy_rule": verdict.get("rule_id"),
                    "legacy_color": verdict.get("color"),
                    "legacy_implies_night": verdict.get("implies_night"),
                    "record": "no-night-light-on-any-trip",
                }
            )
    return {
        "artifact": "night-light-missing",
        "schema": "night-light-missing/v1",
        "title": "夜灯缺记成件：新资料中未留灯号的班次与连线清单",
        "project": survey.get("name", ""),
        "summary": {
            "links_total": len(survey["links"]),
            "links_with_any_lamp": len(survey["links"]) - len(missing_links),
            "links_without_any_lamp": len(missing_links),
            "trips_total": sum(len(l.get("trips", [])) for l in survey["links"]),
            "trips_missing_light": len(missing_trips),
        },
        "missing_links": missing_links,
        "missing_trips": missing_trips,
        "reading_note": (
            "没留灯号的站并非都停航：本件只登记灯号缺记事实；"
            "是否沿用旧连线由制图编辑在 project.json 的操作日志中裁定，"
            "不得把缺记直接改写为停航。"
        ),
    }


# ----------------------------------------------------------------- 可信度
def evaluate_links(
    survey: dict[str, Any],
    state: dict[str, Any],
    legacy_by_link: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compute the paper-night-map verdict for every connection."""
    port_by_id = {p["id"]: p for p in survey["ports"]}
    views: list[dict[str, Any]] = []
    for link in survey["links"]:
        lid = link["id"]
        summary = lamp_summary(link)
        policy = state["decisions"].get(lid, "undecided")
        stopped_here = [
            pid for pid in (link["from"], link["to"])
            if state["stopped_ports"].get(pid)
        ]
        legacy = legacy_by_link.get(lid, {})
        reasons: list[str] = []

        if policy == "hold":
            tier = "held"
            reasons.append("制图编辑裁定该连线暂缓出图")
        elif stopped_here:
            tier = "port-stopped"
            reasons.append(
                f"画布条件：渡口 {', '.join(stopped_here)} 已标记「渡口已停夜班」"
            )
            if summary["red_lamp_count"]:
                reasons.append("新资料另有红色停航灯号")
            elif summary["go_lamp_count"]:
                reasons.append("虽有在航灯号，渡口停夜班条件优先切断连线")
        elif summary["go_lamp_count"] > 0:
            tier = "lamp-confirmed"
            lit = [
                t["trip_id"] for t in link["trips"]
                if t.get("light") in ("green", "white")
            ]
            reasons.append(f"灯号证实夜航班次：{', '.join(lit)}")
            if summary["missing_light_count"]:
                reasons.append(
                    f"另有 {summary['missing_light_count']} 个班次灯号缺记，"
                    "不影响已留灯班次的可信判定"
                )
        elif summary["red_lamp_count"] > 0:
            tier = "lamp-red-stop"
            reds = [t["trip_id"] for t in link["trips"] if t.get("light") == "red"]
            reasons.append(f"红色停航警示灯：{', '.join(reds)}")
        elif policy == "carry-legacy":
            tier = "legacy-carried"
            implies = legacy.get("implies_night")
            if implies is True:
                reasons.append(
                    f"夜灯缺记；旧样式命中 {legacy.get('rule_id')} "
                    f"（{legacy.get('color')} 绿）以颜色暗示夜航，选择沿用旧连线"
                )
            elif implies is False:
                reasons.append(
                    f"夜灯缺记；旧样式命中 {legacy.get('rule_id')} "
                    f"（{legacy.get('color')} 红）本为显式禁行，"
                    "沿用旧连线属制图编辑人工裁定，风险已留痕"
                )
            else:
                reasons.append(
                    f"夜灯缺记；旧样式命中 {legacy.get('rule_id')} "
                    f"（{legacy.get('color')} 回退蓝）未暗示夜航，"
                    "沿用旧连线属人工裁定，须纸图样张复核"
                )
        else:
            tier = "unverified"
            if policy == "light-only":
                reasons.append("夜灯缺记且策略为「只认灯号」，旧连线不迁入可信线")
            else:
                reasons.append("夜灯缺记且尚未裁定：纸面夜图只给待核样式，不计走通")

        meta = CREDIBILITY[tier]
        views.append(
            {
                "id": lid,
                "name": link["name"],
                "from_port": link["from"],
                "to_port": link["to"],
                "from_name": port_by_id[link["from"]]["name"],
                "to_name": port_by_id[link["to"]]["name"],
                "geometry": {
                    "from": list(port_by_id[link["from"]]["geometry"]),
                    "to": list(port_by_id[link["to"]]["geometry"]),
                    "bend": float(link.get("bend", 0.0)),
                },
                "trips": link.get("trips", []),
                "lamp": summary,
                "legacy": legacy,
                "policy": policy,
                "stopped_endpoints": stopped_here,
                "credibility": tier,
                "credibility_label": meta["label"],
                "colors": {
                    "paper": meta["color_paper"],
                    "dark": meta["color_dark"],
                },
                "line": meta["line"],
                "walkable": bool(meta["walkable"] and tier != "port-stopped"
                                and tier != "held"),
                "evidence": meta["evidence"],
                "reasons": reasons,
            }
        )
    return views


# ----------------------------------------------------------------- 夜图走通
def build_graph(link_views: list[dict[str, Any]]) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = {}
    for view in link_views:
        if not view["walkable"]:
            continue
        a, b = view["from_port"], view["to_port"]
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
        adj.setdefault(a, adj.get(a, set()))
        adj.setdefault(b, adj.get(b, set()))
    return adj


def reachable_from(adj: dict[str, set[str]], origin: str) -> dict[str, dict[str, Any]]:
    """BFS over the night graph; returns hop count and one shortest path."""
    result: dict[str, dict[str, Any]] = {origin: {"hops": 0, "path": [origin]}}
    if origin not in adj:
        return result
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        for nxt in sorted(adj.get(node, ())):
            if nxt in result:
                continue
            result[nxt] = {
                "hops": result[node]["hops"] + 1,
                "path": result[node]["path"] + [nxt],
            }
            queue.append(nxt)
    return result


def delivery_report(
    survey: dict[str, Any],
    state: dict[str, Any],
    link_views: list[dict[str, Any]],
) -> dict[str, Any]:
    """交付检查：夜图能走通的线 + 灯洲返程可达性 + 闸门。"""
    adj = build_graph(link_views)
    check = survey["return_check"]
    origin = check["origin"]
    reach = reachable_from(adj, origin)
    port_name = {p["id"]: p["name"] for p in survey["ports"]}

    walkable = [v["id"] for v in link_views if v["walkable"]]
    blocked = [
        {
            "link_id": v["id"],
            "name": v["name"],
            "credibility": v["credibility"],
            "credibility_label": v["credibility_label"],
            "reason": v["reasons"][-1] if v["reasons"] else "",
        }
        for v in link_views if not v["walkable"]
    ]

    returns = []
    for target in check["all_targets"]:
        hit = reach.get(target)
        returns.append(
            {
                "port_id": target,
                "port_name": port_name[target],
                "reachable": hit is not None,
                "hops": hit["hops"] if hit else None,
                "path": hit["path"] if hit else [],
                "required": target in check["required_returns"],
            }
        )
    required_rows = [r for r in returns if r["required"]]
    missing_required = [r["port_id"] for r in required_rows if not r["reachable"]]

    checks = [
        {
            "id": "walkable-lines-listed",
            "desc": "逐条给出纸面夜图上能走通的连线",
            "ok": len(walkable) > 0,
            "detail": f"能走通 {len(walkable)} 条：{', '.join(walkable) or '无'}",
        },
        {
            "id": "required-returns-reachable",
            "desc": f"{port_name[origin]}夜集旅客的必需返程可达",
            "ok": not missing_required,
            "detail": (
                "必需返程全部可达"
                if not missing_required
                else f"必需返程不可达：{', '.join(missing_required)}"
            ),
        },
        {
            "id": "stopped-ports-cut-lines",
            "desc": "「渡口已停夜班」条件切断其全部关联连线",
            "ok": all(
                not v["walkable"]
                for v in link_views
                if v["stopped_endpoints"]
            ),
            "detail": (
                f"停夜渡口：{', '.join(sorted(state['stopped_ports'])) or '无'}"
            ),
        },
        {
            "id": "lamp-evidence-respected",
            "desc": "留有在航灯号且渡口未停的连线必须判为可信走通",
            "ok": all(
                v["walkable"]
                for v in link_views
                if v["credibility"] == "lamp-confirmed"
            ),
            "detail": "灯号证实线与走通集合一致",
        },
    ]
    warnings = []
    undecided_missing = [
        v["id"] for v in link_views
        if v["credibility"] == "unverified" and v["policy"] == "undecided"
    ]
    if undecided_missing:
        warnings.append(
            f"夜灯缺记且尚未裁定的连线：{', '.join(undecided_missing)}"
            "（按保守策略不计走通，可在制图画布裁定后重查）"
        )
    carried = [v["id"] for v in link_views if v["credibility"] == "legacy-carried"]
    if carried:
        warnings.append(
            f"沿用旧连线得到的可信线：{', '.join(carried)}"
            "（证据等级为旧样式推断，纸图样张需重点核对）"
        )

    gate = "pass" if all(c["ok"] for c in checks) else "fail"
    return {
        "artifact": "delivery-report",
        "schema": "night-delivery-report/v1",
        "title": "交付检查：夜图能走通的线",
        "gate": gate,
        "return_check": {
            "origin": origin,
            "origin_name": port_name[origin],
            "label": check["label"],
            "required_returns": check["required_returns"],
        },
        "walkable_links": walkable,
        "walkable_count": len(walkable),
        "blocked_links": blocked,
        "return_options": returns,
        "checks": checks,
        "warnings": warnings,
        "reachable_count": len(reach) - 1,
    }


# ----------------------------------------------------------------- 牵连核实
def verdict_snapshot(link_views: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        v["id"]: {
            "credibility": v["credibility"],
            "walkable": v["walkable"],
            "policy": v["policy"],
            "stopped_endpoints": list(v["stopped_endpoints"]),
            "reasons": list(v["reasons"]),
        }
        for v in link_views
    }


def diff_verdicts(
    current: dict[str, dict[str, Any]],
    previous: dict[str, dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    previous = previous or {}
    changed: list[dict[str, Any]] = []
    for lid in sorted(current):
        before = previous.get(lid)
        after = current[lid]
        if before != after:
            changed.append(
                {
                    "link_id": lid,
                    "before": before,
                    "after": {
                        k: after[k] for k in ("credibility", "walkable", "policy",
                                             "stopped_endpoints")
                    },
                }
            )
    return changed


def build_theme_package(
    survey: dict[str, Any],
    link_views: list[dict[str, Any]],
    legacy_document: dict[str, Any],
    legacy_sha: str,
) -> dict[str, Any]:
    """The migrated night theme package: same expression language, new semantics."""
    stopped_ports = {
        pid for view in link_views for pid in view["stopped_endpoints"]
    }
    rules = []
    order = [
        ("lamp-confirmed", 10, "灯号证实：夜航可信连线"),
        ("lamp-red-stop", 20, "红色灯号：示停连线"),
        ("port-stopped", 30, "渡口已停夜班：画布条件切断"),
        ("legacy-carried", 40, "夜灯缺记但沿用旧连线：推断可信"),
        ("held", 50, "人工暂缓出图"),
        ("unverified", 90, "夜灯缺记且未沿用：待核，不判可信"),
    ]
    for tier, priority, label in order:
        meta = CREDIBILITY[tier]
        rules.append(
            {
                "id": f"night-link-{tier}",
                "layer_id": "night-link",
                "condition": ["==", ["get", "credibility"], tier],
                "style": {
                    "line_color_paper": meta["color_paper"],
                    "line_color_dark": meta["color_dark"],
                    "line": meta["line"],
                    "width": 4.0 if meta["walkable"] else 2.2,
                    "night_passable": meta["walkable"],
                },
                "label": label,
                "priority": priority,
            }
        )
    port_rules = [
        {
            "id": "night-port-stopped",
            "layer_id": "night-port",
            "condition": ["==", ["get", "night_stopped"], True],
            "style": {"marker": "stopped-port", "color_paper": "#8c2f26",
                      "color_dark": "#ff5d5d"},
            "label": "渡口已停夜班（制图画布操作落盘）",
            "priority": 10,
        },
        {
            "id": "night-port-open",
            "layer_id": "night-port",
            "condition": ["==", ["get", "night_stopped"], False],
            "style": {"marker": "port", "color_paper": "#2f4a6b",
                      "color_dark": "#cfe0f2"},
            "label": "在夜渡口",
            "priority": 20,
        },
    ]
    return {
        "format": "map-style-theme/night-paper-v1",
        "name": "夜航地图主题包（纸面夜图）",
        "title": "夜航地图的主题包迁入 · 转换后纸面夜图样式表达式",
        "migration": {
            "from_format": legacy_document.get("format"),
            "preserved_artifact": "source/legacy-map-style.expression.json",
            "legacy_expression_sha256": legacy_sha,
            "survey_artifact": "source/night-survey.json",
            "principle": "旧颜色只作旧连线证据；可信与否以灯号+落盘画布裁定为准",
        },
        "expression_language": "map-style-expression (same engine operators)",
        "legend": [
            {"credibility": tier, "label": CREDIBILITY[tier]["label"],
             "color_paper": CREDIBILITY[tier]["color_paper"],
             "color_dark": CREDIBILITY[tier]["color_dark"],
             "walkable": CREDIBILITY[tier]["walkable"]}
            for tier in ("lamp-confirmed", "legacy-carried", "lamp-red-stop",
                         "port-stopped", "unverified", "held")
        ],
        "layers": [
            {"id": "night-link", "type": "night-ferry-link",
             "features": [
                 {"id": v["id"], "credibility": v["credibility"],
                  "night_passable": v["walkable"],
                  "policy": v["policy"]}
                 for v in link_views
             ]},
            {"id": "night-port", "type": "night-port",
             "features": [
                 {"id": p["id"], "night_stopped": p["id"] in stopped_ports}
                 for p in survey["ports"]
             ]},
        ],
        "rules": rules + port_rules,
    }
