"""Line-delimited JSON bridge between the Node GUI and the Python engine.

Request protocol (one JSON object per line)::

    {"id": "1", "op": "render", "args": {...}}
    {"id": "2", "op": "pick", "args": {"x": 40, "y": 70}}

Every answer is a single JSON line: ``{"id": "1", "ok": true, "data": ...}``
or ``{"id": "1", "ok": false, "error": "..."}``. The bridge keeps one long
lived :class:`Pipeline` so undo/redo and snapshots persist across requests.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mapstyle.engine import Pipeline  # noqa: E402
from mapstyle.engine.reference import reference_bucket, reference_hits  # noqa: E402


class Bridge:
    def __init__(self) -> None:
        self.pipeline = Pipeline()

    def handle(self, request: dict) -> dict:
        op = request["op"]
        args = request.get("args", {})
        handler = getattr(self, f"op_{op}")
        return handler(args)

    def op_render(self, args: dict) -> dict:
        if "zoom" in args:
            self.pipeline.set_zoom(args["zoom"])
        if "profile" in args:
            self.pipeline.set_profile(args["profile"])
        if "strategy" in args:
            self.pipeline.set_strategy(args["strategy"])
        return self.pipeline.render()

    def op_pick(self, args: dict) -> dict:
        return self.pipeline.pick(args["x"], args["y"], args.get("tolerance", 6.0)) or {}

    def op_set_threshold(self, args: dict) -> dict:
        self.pipeline.set_threshold(args["index"], args["value"])
        return self.pipeline.render()

    def op_update_property(self, args: dict) -> dict:
        if "value" not in args:
            value = "__DELETE__"
        else:
            value = args["value"]
        self.pipeline.update_property(
            args["feature_id"], args["key"], value
        )
        return self.pipeline.render()

    def op_restore_original(self, args: dict) -> dict:
        self.pipeline.restore_original()
        return self.pipeline.render()

    def op_undo(self, args: dict) -> dict:
        moved = self.pipeline.undo()
        return {"moved": moved, "render": self.pipeline.render()}

    def op_redo(self, args: dict) -> dict:
        moved = self.pipeline.redo()
        return {"moved": moved, "render": self.pipeline.render()}

    def op_snapshot(self, args: dict) -> dict:
        snapshot = self.pipeline.take_snapshot(args.get("label", "snapshot"))
        return {"label": snapshot["label"], "render": snapshot["render"]}

    def op_priority_report(self, args: dict) -> dict:
        return self.pipeline.priority_report()

    def op_match_table(self, args: dict) -> dict:
        return self.pipeline.match_table()

    def op_reference(self, args: dict) -> dict:
        zoom = args.get("zoom", self.pipeline.zoom)
        return {
            "hits": reference_hits(),
            "bucket": reference_bucket(zoom, self.pipeline.thresholds),
        }

    def op_state(self, args: dict) -> dict:
        return {
            "zoom": self.pipeline.zoom,
            "profile": self.pipeline.profile,
            "strategy": self.pipeline.strategy,
            "thresholds": self.pipeline.thresholds,
            "undo_depth": len(self.pipeline.undo_stack),
            "redo_depth": len(self.pipeline.redo_stack),
        }


def main() -> None:
    bridge = Bridge()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            data = bridge.handle(request)
            answer = {"id": request.get("id"), "ok": True, "data": data}
        except Exception as exc:  # surface engine errors to the GUI
            answer = {"id": request.get("id"), "ok": False, "error": repr(exc)}
        sys.stdout.write(json.dumps(answer, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
