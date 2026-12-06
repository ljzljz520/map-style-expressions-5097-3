"""Night migration service: the facade used by the Node bridge and the CLI.

Every call reads the persisted project from disk (or bootstraps the seeded
project on first use), replays ``operations.jsonl`` into editor state, and
returns JSON-safe view models for the cartography canvas and paper sheets.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .dataset import (
    ARTIFACT_PATHS,
    PATH_DELIVERY_REPORT,
    PATH_LEGACY_EXPRESSION,
    PATH_MISSING_LIGHT,
    PATH_NIGHT_SURVEY,
    PATH_PROJECT_META,
    PATH_OPERATION_LOG,
    PATH_THEME_PACKAGE,
    PROJECT_ID,
)
from .layout import build_sheet_layout, sheets_crossed_by_link, stagger_offsets
from .legacy import expression_sha256, legacy_verdict
from .migration import (
    build_theme_package,
    delivery_report,
    diff_verdicts,
    evaluate_links,
    replay_state,
    verdict_snapshot,
)
from .store import NightProjectStore

DEFAULT_ROOT = (
    Path(__file__).resolve().parents[2] / "projects" / PROJECT_ID
)


class NightService:
    def __init__(self, root: str | Path | None = None) -> None:
        root = root or os.environ.get("NIGHT_PROJECT_DIR") or DEFAULT_ROOT
        self.store = NightProjectStore(root)
        self._survey: dict[str, Any] | None = None
        self._legacy_doc: dict[str, Any] | None = None

    # ------------------------------------------------------------ lifecycle
    def ensure_project(self) -> dict[str, Any]:
        meta = self.store.bootstrap()
        self._load_sources()
        return meta

    def reload(self) -> dict[str, Any]:
        self.ensure_project()
        return self.state()

    def _load_sources(self) -> None:
        self._survey = self.store.read_json(PATH_NIGHT_SURVEY)
        self._legacy_doc = self.store.read_json(PATH_LEGACY_EXPRESSION)

    @property
    def survey(self) -> dict[str, Any]:
        if self._survey is None:
            self._load_sources()
        assert self._survey is not None
        return self._survey

    @property
    def legacy_doc(self) -> dict[str, Any]:
        if self._legacy_doc is None:
            self._load_sources()
        assert self._legacy_doc is not None
        return self._legacy_doc

    def _replayed(self) -> dict[str, Any]:
        operations = self.store.read_operations()
        return replay_state(operations)

    def _legacy_by_link(self) -> dict[str, dict[str, Any]]:
        return {
            link["id"]: legacy_verdict(link["legacy"], self.legacy_doc)
            for link in self.survey["links"]
        }

    # ------------------------------------------------------------ view model
    def state(self) -> dict[str, Any]:
        self.ensure_project()
        meta = self.store.read_meta()
        replayed = self._replayed()
        editor_state = replayed["state"]
        legacy_by_link = self._legacy_by_link()
        links = evaluate_links(self.survey, editor_state, legacy_by_link)
        layout_cfg = editor_state["layout"]
        layout = build_sheet_layout(
            self.survey,
            layout_cfg["cols"],
            layout_cfg["rows"],
            layout_cfg["seam_offsets"],
            layout_cfg["stagger_amplitude"],
        )
        port_by_id = {p["id"]: p for p in self.survey["ports"]}
        ports = []
        for port in self.survey["ports"]:
            incident = [v["id"] for v in links if port["id"] in (v["from_port"], v["to_port"])]
            ports.append(
                {
                    **port,
                    "night_stopped": bool(editor_state["stopped_ports"].get(port["id"])),
                    "incident_links": incident,
                    "has_lamp": any(
                        v["lamp"]["go_lamp_count"] or v["lamp"]["red_lamp_count"]
                        for v in links if v["id"] in incident
                    ),
                }
            )
        sheet_check = [
            {
                "link_id": v["id"],
                "name": v["name"],
                "credibility": v["credibility"],
                "credibility_label": v["credibility_label"],
                "walkable": v["walkable"],
                "policy": v["policy"],
                "sheets": sheets_crossed_by_link(
                    next(l for l in self.survey["links"] if l["id"] == v["id"]),
                    port_by_id,
                    layout,
                ),
            }
            for v in links
        ]
        report = delivery_report(self.survey, editor_state, links)
        impact = self._impact(links, meta)
        missing_artifact = self.store.read_json(PATH_MISSING_LIGHT)
        files = [
            {
                **self.store.artifact_info(rel),
                "role": self._artifact_role(rel),
                "readable": True,
            }
            for rel in ARTIFACT_PATHS
        ]
        return {
            "project": {
                "root": str(self.store.root),
                "project_id": meta["project_id"],
                "name": meta["name"],
                "schema": meta.get("schema"),
                "created_at": meta.get("created_at"),
                "updated_at": meta.get("updated_at"),
                "sealed": bool(meta.get("sealed")),
                "sealed_at": meta.get("sealed_at"),
            },
            "files": files,
            "survey": {
                "name": self.survey.get("name"),
                "bounds": self.survey["bounds"],
                "river": self.survey.get("river", []),
                "ports": self.survey["ports"],
                "return_check": self.survey["return_check"],
            },
            "legacy": {
                "path": PATH_LEGACY_EXPRESSION,
                "format": self.legacy_doc.get("format"),
                "rule_count": len(self.legacy_doc.get("rules", [])),
                "sha256": self.store.file_sha256(PATH_LEGACY_EXPRESSION),
                "verbatim_match": self._legacy_verbatim_match(),
            },
            "missing_light": missing_artifact,
            "editor_state": editor_state,
            "layout": layout,
            "ports": ports,
            "links": links,
            "sheet_check": sheet_check,
            "delivery": report,
            "impact": impact,
            "operations": self.store.read_operations(),
            "replay_trace": replayed["trace"],
        }

    def _legacy_verbatim_match(self) -> bool:
        from .legacy import export_legacy_expression

        try:
            return self.legacy_doc == export_legacy_expression()
        except Exception:
            return False

    def _artifact_role(self, rel: str) -> str:
        return {
            PATH_LEGACY_EXPRESSION: "迁移前地图样式表达式原样（封存源件）",
            PATH_NIGHT_SURVEY: "新资料：部分班次留有灯号",
            PATH_MISSING_LIGHT: "夜灯缺记成件（可回读）",
            PATH_THEME_PACKAGE: "转换后的夜航主题包表达式",
            PATH_DELIVERY_REPORT: "交付检查：夜图能走通的线",
        }.get(rel, rel)

    # ------------------------------------------------------------ impact
    def _impact(self, links: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
        current_snapshot = verdict_snapshot(links)
        persisted = meta.get("last_persisted") or {}
        previous = persisted.get("verdicts")
        has_baseline = bool(previous)
        changed = diff_verdicts(current_snapshot, previous) if has_baseline else []
        artifacts = []
        for rel in ARTIFACT_PATHS:
            info = self.store.artifact_info(rel)
            recorded = (meta.get("artifacts") or {}).get(rel, {}).get("sha256")
            if rel in (PATH_THEME_PACKAGE, PATH_DELIVERY_REPORT):
                recorded = persisted.get(
                    "theme_package_sha256" if rel == PATH_THEME_PACKAGE
                    else "delivery_report_sha256"
                )
                if not persisted:
                    status = "unwritten"
                elif not info["exists"]:
                    status = "missing"
                elif changed:
                    status = "stale"
                else:
                    status = "fresh"
                implicated = bool(changed) and rel in (
                    PATH_THEME_PACKAGE, PATH_DELIVERY_REPORT
                )
                note = (
                    "条件/裁定变化后，成件内容已落后于画布当前判定，需重新落盘"
                    if status == "stale"
                    else "与画布当前判定一致"
                    if status == "fresh"
                    else "尚未落盘"
                )
            else:
                if not info["exists"]:
                    status = "missing"
                elif recorded and info["sha256"] == recorded:
                    status = "evidence-ok"
                else:
                    status = "evidence-changed"
                implicated = False
                note = "源件/缺记台账只登记事实，渡口条件变化不改动其记录"
            artifacts.append(
                {**info, "recorded_sha256": recorded, "status": status,
                 "implicated": implicated, "note": note}
            )
        return {
            "has_baseline": has_baseline,
            "changed_links": changed,
            "changed_link_ids": [row["link_id"] for row in changed],
            "artifacts": artifacts,
            "needs_repersist": bool(changed) or not persisted,
            "last_persisted_at": persisted.get("at"),
            "last_gate": persisted.get("gate"),
            "summary": self._impact_summary(changed, artifacts, bool(persisted)),
        }

    @staticmethod
    def _impact_summary(
        changed: list[dict[str, Any]],
        artifacts: list[dict[str, Any]],
        has_persisted: bool,
    ) -> str:
        if not has_persisted:
            return (
                "主题包与交付报告尚未落盘：旧样式原样与夜灯缺记成件已在盘上，"
                "可先在制图画布核对决定，再执行「重新落盘成件」或「交付检查」。"
            )
        if not changed:
            return "画布当前判定与最近落盘成件一致，没有成件被牵连。"
        ids = "、".join(row["link_id"] for row in changed)
        stale = [a["path"] for a in artifacts if a["status"] == "stale"]
        if stale:
            return (
                f"条件变化牵连连线 {ids}；成件 {', '.join(stale)} 已落后，"
                "请到制图画布核实并重新落盘。"
            )
        return f"画布判定相对上次落盘发生变化：{ids}（成件待重新落盘）。"

    def verify_impact(self) -> dict[str, Any]:
        view = self.state()
        return view["impact"]

    # ------------------------------------------------------------ mutations
    def toggle_port(self, port_id: str, stopped: bool | None = None,
                    note: str = "") -> dict[str, Any]:
        self.ensure_project()
        port_ids = {p["id"] for p in self.survey["ports"]}
        if port_id not in port_ids:
            raise KeyError(f"unknown port {port_id}")
        current = self._replayed()["state"]["stopped_ports"].get(port_id, False)
        new_value = (not current) if stopped is None else bool(stopped)
        args = {"port_id": port_id, "stopped": new_value}
        if note:
            args["note"] = note
        record = self.store.append_operation(
            "port_stop_set", args, surface="night-canvas"
        )
        return {"record": record, "view": self.state()}

    def set_decision(self, link_id: str, policy: str, note: str = "") -> dict[str, Any]:
        self.ensure_project()
        link_ids = {l["id"] for l in self.survey["links"]}
        if link_id not in link_ids:
            raise KeyError(f"unknown link {link_id}")
        if policy not in ("undecided", "light-only", "carry-legacy", "hold"):
            raise ValueError(f"unknown policy {policy!r}")
        args = {"link_id": link_id, "policy": policy}
        if note:
            args["note"] = note
        record = self.store.append_operation(
            "link_decision", args, surface="night-canvas"
        )
        return {"record": record, "view": self.state()}

    def set_seams(
        self,
        cols: int | None = None,
        rows: int | None = None,
        offsets: dict[str, float] | None = None,
        amplitude: float | None = None,
    ) -> dict[str, Any]:
        self.ensure_project()
        current_layout = self._replayed()["state"]["layout"]
        new_cols = int(cols if cols is not None else current_layout["cols"])
        new_rows = int(rows if rows is not None else current_layout["rows"])
        new_cols = max(1, min(6, new_cols))
        new_rows = max(1, min(4, new_rows))
        if offsets is not None:
            new_offsets = {str(k): float(v) for k, v in offsets.items()}
            new_amp = float(amplitude or current_layout.get("stagger_amplitude", 0.0))
        else:
            new_amp = float(
                current_layout.get("stagger_amplitude", 0.0)
                if amplitude is None else amplitude
            )
            new_offsets = stagger_offsets(new_cols, new_rows, new_amp) if new_amp else {
                **{f"V{c}R{r}": 0.0 for c in range(new_cols - 1) for r in range(new_rows)},
                **{f"H{r}C{c}": 0.0 for r in range(new_rows - 1) for c in range(new_cols)},
            }
        args = {
            "cols": new_cols,
            "rows": new_rows,
            "seam_offsets": new_offsets,
            "stagger_amplitude": new_amp,
        }
        record = self.store.append_operation(
            "sheet_layout", args, surface="paper-sheets"
        )
        return {"record": record, "view": self.state()}

    def seal_style_expression(self) -> dict[str, Any]:
        self.ensure_project()
        match = self._legacy_verbatim_match()
        meta = self.store.mark_sealed()
        self.store.append_operation(
            "style_sealed",
            {"sealed": True, "legacy_sha256": self.store.file_sha256(PATH_LEGACY_EXPRESSION),
             "verbatim_match": match},
            surface="style-workbench",
        )
        return {"meta": meta, "verbatim_match": match, "view": self.state()}

    def replay_operations(self) -> dict[str, Any]:
        operations = self.store.read_operations()
        result = replay_state(operations)
        return {"trace": result["trace"], "operations": operations, "view": self.state()}

    # ------------------------------------------------------------ artifacts
    def read_artifact(self, name: str) -> dict[str, Any]:
        known = {
            "legacy": PATH_LEGACY_EXPRESSION,
            "legacy-expression": PATH_LEGACY_EXPRESSION,
            "legacy-map-style.expression.json": PATH_LEGACY_EXPRESSION,
            "survey": PATH_NIGHT_SURVEY,
            "night-survey.json": PATH_NIGHT_SURVEY,
            "missing": PATH_MISSING_LIGHT,
            "night-light-missing.json": PATH_MISSING_LIGHT,
            "package": PATH_THEME_PACKAGE,
            "night-theme-package.json": PATH_THEME_PACKAGE,
            "report": PATH_DELIVERY_REPORT,
            "delivery-report.json": PATH_DELIVERY_REPORT,
            "project": PATH_PROJECT_META,
            "project.json": PATH_PROJECT_META,
            "operations": PATH_OPERATION_LOG,
            "operations.jsonl": PATH_OPERATION_LOG,
        }
        rel = known.get(name, name)
        if rel not in ARTIFACT_PATHS + [PATH_PROJECT_META, PATH_OPERATION_LOG]:
            # Allow a direct relative path inside the project, but only safe files.
            if ".." in Path(rel).parts or not self.store.path(rel).is_file():
                raise KeyError(f"unknown artifact {name!r}")
        info = self.store.artifact_info(rel)
        if rel == PATH_OPERATION_LOG:
            data: Any = {"records": self.store.read_operations()}
        else:
            data = self.store.read_json(rel)
        return {"name": name, "path": rel, **info, "data": data}

    def persist_outputs(self) -> dict[str, Any]:
        """Regenerate theme package + delivery report from the current canvas."""
        view = self.state()
        links = view["links"]
        editor_state = view["editor_state"]
        meta = self.store.read_meta()
        legacy_sha = self.store.file_sha256(PATH_LEGACY_EXPRESSION) or expression_sha256(self.legacy_doc)
        package = build_theme_package(self.survey, links, self.legacy_doc, legacy_sha)
        report = delivery_report(self.survey, editor_state, links)
        snapshot = verdict_snapshot(links)
        updated_meta = self.store.persist_migration_outputs(
            package, report, snapshot, report["gate"]
        )
        return {
            "theme_package": package,
            "delivery_report": report,
            "meta": updated_meta,
            "view": self.state(),
        }

    def delivery_check(self) -> dict[str, Any]:
        written = self.persist_outputs()
        return {"report": written["delivery_report"], "view": written["view"]}

    def reset_project(self) -> dict[str, Any]:
        self.store.bootstrap(force=True)
        self._survey = None
        self._legacy_doc = None
        return self.state()
