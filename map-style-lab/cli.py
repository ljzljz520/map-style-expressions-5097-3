#!/usr/bin/env python3
"""Command-line entry: render the sample and list every rule hit.

Used for quick verification without the graphical entry point. The GUI is
launched with ``node server.js``; this script only exercises the same engine.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mapstyle.engine import Pipeline
from mapstyle.engine.reference import reference_hits


def main() -> int:
    parser = argparse.ArgumentParser(description="Map Style Lab CLI inspection")
    parser.add_argument("--zoom", type=float, default=10.0)
    parser.add_argument("--profile", default="default",
                        choices=["default", "reverse", "fallback-first"])
    parser.add_argument("--strategy", default="sequential",
                        choices=["sequential", "compiled"])
    args = parser.parse_args()

    pipe = Pipeline()
    pipe.set_zoom(args.zoom)
    pipe.set_profile(args.profile)
    pipe.set_strategy(args.strategy)
    render = pipe.render()
    reference = {row["feature_id"]: row for row in reference_hits()}

    print(f"bucket={render['bucket']} thresholds={render['thresholds']} "
          f"profile={args.profile} strategy={args.strategy}\n")
    header = f"{'feature':<18}{'state':<9}{'hit rule':<34}{'reference':<34}{'match'}"
    print(header)
    print("-" * len(header))
    for feature in render["features"]:
        hit = feature[args.strategy]
        ref = reference[feature["feature_id"]]
        state = next(iter(hit["state_map"].values()), "?")
        match = "OK" if hit["rule_id"] == ref["expected_rule"] else "DIFF"
        print(f"{feature['feature_id']:<18}{state:<9}"
              f"{str(hit['rule_id']):<34}{ref['expected_rule']:<34}{match}")

    print("\ncollision placeholders:")
    for placeholder in render["placeholders"]:
        status = "kept" if placeholder["kept"] else f"SUPPRESSED ({placeholder['reason']})"
        print(f"  {placeholder['feature_id']:<18} rule={placeholder['occupant_rule']}  {status}")

    mismatches = [
        f["feature_id"] for f in render["features"]
        if f["sequential"]["rule_id"] != reference[f["feature_id"]]["expected_rule"]
    ]
    if mismatches:
        print(f"\nREFERENCE MISMATCH: {mismatches}", file=sys.stderr)
        return 1
    print("\nAll actual hits match the independently derived reference.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
