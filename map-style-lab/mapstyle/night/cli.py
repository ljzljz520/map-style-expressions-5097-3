#!/usr/bin/env python3
"""Command-line entry for the night-voyage theme migration.

    python3 -m mapstyle.night.cli init      # 引导落盘工程（封存旧样式+缺记成件）
    python3 -m mapstyle.night.cli state     # 打印画布视图模型摘要
    python3 -m mapstyle.night.cli check     # 交付检查：夜图能走通的线并落盘报告
    python3 -m mapstyle.night.cli replay    # 回放 operations.jsonl
    python3 -m mapstyle.night.cli seams --amplitude 6
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mapstyle.night.service import DEFAULT_ROOT, NightService  # noqa: E402


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="夜航地图主题包迁入 CLI")
    parser.add_argument("--project-dir", default=None,
                        help=f"工程目录（默认 {DEFAULT_ROOT}）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("state")
    sub.add_parser("check")
    sub.add_parser("replay")
    seams = sub.add_parser("seams")
    seams.add_argument("--cols", type=int, default=None)
    seams.add_argument("--rows", type=int, default=None)
    seams.add_argument("--amplitude", type=float, default=None)
    toggle = sub.add_parser("toggle-port")
    toggle.add_argument("port_id")
    toggle.add_argument("--stopped", choices=["true", "false"], default=None)
    decision = sub.add_parser("decision")
    decision.add_argument("link_id")
    decision.add_argument("policy", choices=["undecided", "light-only",
                                             "carry-legacy", "hold"])
    args = parser.parse_args(argv)

    service = NightService(args.project_dir)
    if args.cmd == "init":
        meta = service.ensure_project()
        _print_json({"root": str(service.store.root), "meta": meta})
    elif args.cmd == "state":
        view = service.state()
        _print_json({
            "root": view["project"]["root"],
            "sealed": view["project"]["sealed"],
            "links": [
                {"id": v["id"], "credibility": v["credibility"],
                 "walkable": v["walkable"], "policy": v["policy"]}
                for v in view["links"]
            ],
            "stopped_ports": view["editor_state"]["stopped_ports"],
            "walkable": view["delivery"]["walkable_links"],
            "gate": view["delivery"]["gate"],
            "impact": view["impact"]["summary"],
        })
    elif args.cmd == "check":
        result = service.delivery_check()
        report = result["report"]
        print(f"gate={report['gate']} walkable={report['walkable_links']}")
        for row in report["return_options"]:
            print(f"  return {row['port_id']} {row['port_name']}: "
                  f"{'reachable' if row['reachable'] else 'BLOCKED'} "
                  f"hops={row['hops']} path={'->'.join(row['path'])}")
        for check in report["checks"]:
            print(f"  [{'OK' if check['ok'] else 'FAIL'}] {check['id']}: {check['detail']}")
        for warning in report["warnings"]:
            print(f"  warn: {warning}")
        return 0 if report["gate"] == "pass" else 1
    elif args.cmd == "replay":
        result = service.replay_operations()
        for step in result["trace"]:
            print(f"  #{step['seq']} {step['op']} {json.dumps(step['args'], ensure_ascii=False)}"
                  f"{'  (state changed)' if step['changed'] else ''}")
        print(f"replayed {len(result['trace'])} operations")
    elif args.cmd == "seams":
        result = service.set_seams(cols=args.cols, rows=args.rows,
                                   amplitude=args.amplitude)
        layout = result["view"]["layout"]
        print(f"sheets {layout['cols']}x{layout['rows']} "
              f"seam segments={len(layout['seams'])}")
    elif args.cmd == "toggle-port":
        stopped = None if args.stopped is None else args.stopped == "true"
        result = service.toggle_port(args.port_id, stopped=stopped)
        print(json.dumps(result["record"], ensure_ascii=False))
    elif args.cmd == "decision":
        result = service.set_decision(args.link_id, args.policy)
        print(json.dumps(result["record"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
