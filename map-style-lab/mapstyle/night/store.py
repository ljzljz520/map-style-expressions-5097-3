"""夜航迁入工程的落盘存储：源件、成件、操作日志与工程元数据。

所有“早先决定”都以两种可回读形式留在工程目录里：

* ``operations.jsonl`` —— 制图画布操作流（追加写），回放即可再现当时状态；
* ``artifacts/*.json`` —— 旧样式原样、夜灯缺记成件、主题包、交付报告。

存储层不做业务判定；时间戳与序号在这里分配，业务状态由
:func:`mapstyle.night.migration.replay_state` 从日志重建。
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .dataset import (
    NIGHT_SURVEY,
    PATH_DELIVERY_REPORT,
    PATH_LEGACY_EXPRESSION,
    PATH_MISSING_LIGHT,
    PATH_OPERATION_LOG,
    PATH_PROJECT_META,
    PATH_NIGHT_SURVEY,
    PATH_THEME_PACKAGE,
    PROJECT_ID,
    PROJECT_NAME,
    SEED_OPERATIONS,
)
from .legacy import legacy_expression_json, legacy_verdict
from .migration import build_missing_light_artifact


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class NightProjectStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # ------------------------------------------------------------- paths
    def path(self, relative: str) -> Path:
        candidate = (self.root / relative).resolve()
        root_resolved = self.root.resolve()
        if root_resolved not in candidate.parents and candidate != root_resolved:
            raise ValueError(f"artifact path escapes project root: {relative}")
        return candidate

    def exists(self) -> bool:
        return self.path(PATH_PROJECT_META).is_file() and self.path(PATH_OPERATION_LOG).is_file()

    def ensure_dirs(self) -> None:
        (self.root / "source").mkdir(parents=True, exist_ok=True)
        (self.root / "artifacts").mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- io
    def write_text(self, relative: str, text: str) -> Path:
        target = self.path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
        return target

    def write_json(self, relative: str, payload: Any) -> Path:
        return self.write_text(
            relative, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        )

    def read_text(self, relative: str) -> str:
        return self.path(relative).read_text(encoding="utf-8")

    def read_json(self, relative: str) -> Any:
        return json.loads(self.read_text(relative))

    def file_sha256(self, relative: str) -> str | None:
        target = self.path(relative)
        if not target.is_file():
            return None
        return sha256_bytes(target.read_bytes())

    def artifact_info(self, relative: str) -> dict[str, Any]:
        target = self.path(relative)
        if not target.is_file():
            return {"path": relative, "exists": False, "sha256": None, "bytes": 0}
        raw = target.read_bytes()
        return {
            "path": relative,
            "exists": True,
            "sha256": sha256_bytes(raw),
            "bytes": len(raw),
        }

    # ------------------------------------------------------------- bootstrap
    def bootstrap(self, force: bool = False) -> dict[str, Any]:
        """Create the persisted project from shipped seed sources.

        The legacy style expression is written byte-for-byte from the
        engineering rules BEFORE any migration output exists; the missing
        light ledger is then derived from the new survey and the re-evaluated
        legacy verdicts. Existing projects are left untouched unless force.
        """
        if self.exists() and not force:
            return self.read_meta()
        self.ensure_dirs()

        survey = json.loads(json.dumps(NIGHT_SURVEY, ensure_ascii=False))
        self.write_json(PATH_NIGHT_SURVEY, survey)

        legacy_text = legacy_expression_json()
        self.write_text(PATH_LEGACY_EXPRESSION, legacy_text)
        legacy_doc = json.loads(legacy_text)

        legacy_by_link: dict[str, dict[str, Any]] = {}
        for link in survey["links"]:
            legacy_by_link[link["id"]] = legacy_verdict(link["legacy"], legacy_doc)
        missing = build_missing_light_artifact(survey, legacy_by_link)
        self.write_json(PATH_MISSING_LIGHT, missing)

        log_path = self.path(PATH_OPERATION_LOG)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        for seq, seed in enumerate(SEED_OPERATIONS, start=1):
            record = {
                "seq": seq,
                "ts": now_iso(),
                "actor": seed.get("actor", "cartographer"),
                "surface": seed.get("surface", "night-canvas"),
                "op": seed["op"],
                "args": seed.get("args", {}),
                "seed": True,
            }
            lines.append(json.dumps(record, ensure_ascii=False))
        tmp = log_path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, log_path)

        meta = {
            "project_id": PROJECT_ID,
            "name": PROJECT_NAME,
            "schema": "night-voyage-project/v1",
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "sealed": False,
            "artifacts": {
                PATH_LEGACY_EXPRESSION: self.artifact_info(PATH_LEGACY_EXPRESSION),
                PATH_NIGHT_SURVEY: self.artifact_info(PATH_NIGHT_SURVEY),
                PATH_MISSING_LIGHT: self.artifact_info(PATH_MISSING_LIGHT),
            },
            "last_persisted": None,
        }
        self.write_json(PATH_PROJECT_META, meta)
        return meta

    # ------------------------------------------------------------- meta/log
    def read_meta(self) -> dict[str, Any]:
        return self.read_json(PATH_PROJECT_META)

    def write_meta(self, meta: dict[str, Any]) -> dict[str, Any]:
        meta["updated_at"] = now_iso()
        self.write_json(PATH_PROJECT_META, meta)
        return meta

    def read_operations(self) -> list[dict[str, Any]]:
        path = self.path(PATH_OPERATION_LOG)
        if not path.is_file():
            return []
        records: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))
        return records

    def append_operation(
        self,
        op: str,
        args: dict[str, Any],
        actor: str = "cartographer",
        surface: str = "night-canvas",
    ) -> dict[str, Any]:
        records = self.read_operations()
        record = {
            "seq": (records[-1]["seq"] + 1) if records else 1,
            "ts": now_iso(),
            "actor": actor,
            "surface": surface,
            "op": op,
            "args": args,
        }
        with self.path(PATH_OPERATION_LOG).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    # ------------------------------------------------------------- artifacts
    def read_artifact(self, relative: str) -> dict[str, Any]:
        return self.read_json(relative)

    def persist_migration_outputs(
        self,
        theme_package: dict[str, Any],
        delivery_report: dict[str, Any],
        verdict_snapshot: dict[str, Any],
        gate: str,
    ) -> dict[str, Any]:
        self.write_json(PATH_THEME_PACKAGE, theme_package)
        self.write_json(PATH_DELIVERY_REPORT, delivery_report)
        meta = self.read_meta()
        meta.setdefault("artifacts", {})
        meta["artifacts"][PATH_THEME_PACKAGE] = self.artifact_info(PATH_THEME_PACKAGE)
        meta["artifacts"][PATH_DELIVERY_REPORT] = self.artifact_info(PATH_DELIVERY_REPORT)
        meta["last_persisted"] = {
            "at": now_iso(),
            "theme_package_sha256": meta["artifacts"][PATH_THEME_PACKAGE]["sha256"],
            "delivery_report_sha256": meta["artifacts"][PATH_DELIVERY_REPORT]["sha256"],
            "verdicts": verdict_snapshot,
            "gate": gate,
        }
        return self.write_meta(meta)

    def mark_sealed(self) -> dict[str, Any]:
        meta = self.read_meta()
        meta["sealed"] = True
        meta["sealed_at"] = now_iso()
        meta["artifacts"][PATH_LEGACY_EXPRESSION] = self.artifact_info(
            PATH_LEGACY_EXPRESSION
        )
        return self.write_meta(meta)
