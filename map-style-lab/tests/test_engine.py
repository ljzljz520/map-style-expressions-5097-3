"""Engine tests covering every attribute-state requirement in the brief."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mapstyle.engine import Pipeline, fresh_document
from mapstyle.engine.collision import placeholder_radius
from mapstyle.engine.expressions import EvalContext, evaluate
from mapstyle.engine.reference import reference_bucket, reference_hits
from mapstyle.engine.sample import WATCHED_KEYS, all_rules
from mapstyle.engine.styles import (
    compile_table,
    evaluate_compiled,
    evaluate_sequential,
    zoom_bucket,
)
from mapstyle.engine.values import EMPTY, MISSING, Failure, classify, state_name


class ValueModelTests(unittest.TestCase):
    def test_four_states_are_distinct(self):
        props = {"zero": 0, "empty": "", "nullv": None, "flag": False}
        self.assertEqual(classify(props, "zero"), 0)
        self.assertIs(classify(props, "empty"), EMPTY)
        self.assertIs(classify(props, "nullv"), EMPTY)
        self.assertIs(classify(props, "absent"), MISSING)
        self.assertEqual(classify(props, "flag"), False)
        self.assertEqual(
            [state_name(classify(props, k)) for k in ("zero", "empty", "absent", "flag")],
            ["zero", "empty", "missing", "false"],
        )

    def test_failure_state(self):
        self.assertEqual(state_name(Failure("bad")), "failure")

    def test_zero_equals_zero_but_false_is_not_zero(self):
        ctx = EvalContext({"a": 0, "b": False}, 10)
        self.assertIs(evaluate(["==", ["get", "a"], 0], ctx, fallback=False), True)
        self.assertIs(evaluate(["==", ["get", "b"], 0], ctx, fallback=False), False)

    def test_missing_comparison_never_passes(self):
        ctx = EvalContext({}, 10)
        self.assertIs(evaluate(["==", ["get", "x"], 0], ctx, fallback=False), False)
        ctx = EvalContext({"x": ""}, 10)
        self.assertIs(evaluate(["==", ["get", "x"], 0], ctx, fallback=False), False)

    def test_arithmetic_failure_is_total(self):
        ctx = EvalContext({"x": "N/A"}, 10)
        result = evaluate(["+", ["to-number", ["get", "x"]], 1], ctx, fallback="FB")
        self.assertEqual(result, "FB")
        self.assertTrue(any(step["state"] == "failure" for step in ctx.steps))

    def test_division_by_zero_fails_then_fallback(self):
        ctx = EvalContext({"x": 0}, 10)
        result = evaluate(["/", 1, ["get", "x"]], ctx, fallback=-1)
        self.assertEqual(result, -1)


class RuleHitTests(unittest.TestCase):
    def setUp(self):
        self.pipe = Pipeline()

    def hit(self, feature_id, strategy="sequential"):
        layer_id, feature = self.pipe.find_feature(feature_id)
        if strategy == "sequential":
            return evaluate_sequential(
                feature, layer_id, self.pipe.zoom, all_rules(),
                self.pipe.thresholds, self.pipe.profile,
            )
        return evaluate_compiled(
            feature, layer_id, self.pipe.zoom, all_rules(),
            self.pipe._compiled, self.pipe.thresholds,
        )

    def test_three_records_hit_distinct_rules(self):
        expected = {
            "st-empty": "station-empty",
            "st-zero": "station-zero",
            "st-missing": "station-missing",
        }
        for fid, rule in expected.items():
            self.assertEqual(self.hit(fid).rule_id, rule, fid)
            self.assertEqual(self.hit(fid, "compiled").rule_id, rule, fid)

    def test_null_is_empty_state(self):
        self.assertEqual(self.hit("st-null").rule_id, "station-empty")

    def test_failure_record(self):
        self.assertEqual(self.hit("st-fail").rule_id, "station-failure")

    def test_zero_never_takes_default_colour(self):
        hit = self.hit("st-zero")
        self.assertEqual(hit.rule_id, "station-zero")
        fallback_style = next(
            r.style for r in all_rules() if r.id == "station-fallback"
        )
        self.assertNotEqual(hit.style["color"], fallback_style["color"])

    def test_mixed_zero_and_missing_fields(self):
        # st-mixed: passengers is a real zero, level is absent.
        hit = self.hit("st-mixed")
        self.assertEqual(hit.rule_id, "station-zero")
        self.assertNotEqual(hit.style["color"], "#34495e")
        _, feature = self.pipe.find_feature("st-mixed")
        self.assertIs(classify(feature["properties"], "level"), MISSING)
        self.assertEqual(classify(feature["properties"], "passengers"), 0)

    def test_ferry_layers_share_default_but_missing_is_not_passable(self):
        denied = self.hit("fy-denied")
        unknown = self.hit("fy-nofield")
        self.assertEqual(denied.rule_id, "ferry-restricted-ferry-deny")
        self.assertEqual(unknown.rule_id, "ferry-unknown-ferry-fallback")
        # Default rendering colour can coincide...
        self.assertEqual(unknown.style["color"], "#2e86c1")
        # ...but passability must remain unknown, never True.
        self.assertIsNone(unknown.style["passable"])
        self.assertFalse(denied.style["passable"])
        allowed = self.hit("fy-allowed")
        self.assertTrue(allowed.style["passable"])

    def test_route_hint_refuses_missing_as_passable(self):
        rendered = self.pipe.evaluate_feature(
            *self.pipe.find_feature("fy-nofield")[::-1]
        ) if False else self._rendered("fy-nofield")
        self.assertIn("不可判定", rendered.route_hint)
        self.assertIn("不得当作允许", rendered.route_hint)

    def _rendered(self, fid):
        layer_id, feature = self.pipe.find_feature(fid)
        return self.pipe.evaluate_feature(layer_id, feature)


class StrategyAndReferenceTests(unittest.TestCase):
    def test_compiled_and_sequential_agree_everywhere(self):
        pipe = Pipeline()
        report = pipe.priority_report()
        for row in report["rows"]:
            self.assertTrue(row["agree"], row)
            self.assertEqual(row["sequential_rule"], row["compiled_rule"])

    def test_engine_matches_independent_reference(self):
        pipe = Pipeline()
        reference = {row["feature_id"]: row for row in reference_hits()}
        for layer in pipe.layers():
            for feature in layer["features"]:
                hit = evaluate_sequential(
                    feature, layer["id"], pipe.zoom, all_rules(),
                    pipe.thresholds, pipe.profile,
                )
                ref = reference[feature["id"]]
                self.assertEqual(hit.rule_id, ref["expected_rule"], feature["id"])

    def test_compiled_table_lookup_uses_state_combo(self):
        table = compile_table(all_rules(), [11.0, 13.0], WATCHED_KEYS)
        station = table["layers"]["station"]["table"]
        for bucket in station:
            self.assertEqual(station[bucket]["zero"], "station-zero")
            self.assertEqual(station[bucket]["empty"], "station-empty")
            self.assertEqual(station[bucket]["missing"], "station-missing")
            self.assertEqual(station[bucket]["failure"], "station-failure")

    def test_priority_profile_reverse_changes_table_but_engine_still_consistent(self):
        pipe = Pipeline()
        pipe.set_profile("reverse")
        report = pipe.priority_report()
        # Both strategies use the same profile, so they still agree with
        # each other; the reverse profile changes *which* overlapping rule
        # wins for fallback-shaped features.
        for row in report["rows"]:
            self.assertTrue(row["agree"], row)
        # Explicit states keep their dedicated rules even when reversed,
        # because no other rule's condition matches them.
        layer_id, feature = pipe.find_feature("st-zero")
        hit = evaluate_sequential(
            feature, layer_id, pipe.zoom, all_rules(), pipe.thresholds, "reverse"
        )
        self.assertEqual(hit.rule_id, "station-zero")


class ZoomAndCollisionTests(unittest.TestCase):
    def test_bucket_thresholds(self):
        thresholds = [11.0, 13.0]
        self.assertEqual(zoom_bucket(10, thresholds), "z<11")
        self.assertEqual(zoom_bucket(11, thresholds), "z11-12")
        self.assertEqual(zoom_bucket(12, thresholds), "z11-12")
        self.assertEqual(zoom_bucket(13, thresholds), "z>=13")
        self.assertEqual(reference_bucket(12, thresholds), "z11-12")

    def test_zero_vs_empty_visibly_differ_across_threshold(self):
        pipe = Pipeline()
        pipe.set_zoom(10)
        low = {f["feature_id"]: f for f in pipe.render()["features"]}
        pipe.set_zoom(13)
        high = {f["feature_id"]: f for f in pipe.render()["features"]}
        self.assertNotEqual(
            low["st-zero"]["sequential"]["style"]["color"],
            low["st-empty"]["sequential"]["style"]["color"],
        )
        # Widths step up at the shared threshold.
        self.assertLess(
            low["st-zero"]["sequential"]["style"]["width"],
            high["st-zero"]["sequential"]["style"]["width"],
        )
        self.assertEqual(
            high["st-zero"]["sequential"]["rule_id"],
            high["st-empty"]["sequential"]["rule_id"].replace("empty", "zero"),
        )

    def test_collision_appears_after_threshold_and_records_fallback(self):
        pipe = Pipeline()
        pipe.set_zoom(10)
        low = {p["feature_id"]: p for p in pipe.render()["placeholders"]}
        self.assertTrue(low["st-missing-near"]["kept"])
        self.assertTrue(low["st-empty"]["kept"])
        pipe.set_zoom(13)
        high_render = pipe.render()
        high = {p["feature_id"]: p for p in high_render["placeholders"]}
        pair = [p for p in high_render["placeholders"]
                if not p["kept"] and p["feature_id"] == "st-missing-near"]
        self.assertEqual(len(pair), 1)
        self.assertIn("bucket z>=13", pair[0]["reason"])

    def test_radius_grows_with_bucket(self):
        small = placeholder_radius({"width": 2.0}, 10, [11.0, 13.0])
        large = placeholder_radius({"width": 2.0}, 13, [11.0, 13.0])
        self.assertGreater(large, small)


class HistoryAndSnapshotTests(unittest.TestCase):
    def test_single_input_change_and_undo(self):
        pipe = Pipeline()
        before = pipe.pick(38, 70)["active_rule_id"]
        self.assertEqual(before, "station-empty")
        pipe.update_property("st-empty", "passengers", 0)
        after = pipe.pick(38, 70)
        self.assertEqual(after["active_rule_id"], "station-zero")
        self.assertTrue(pipe.undo())
        self.assertEqual(pipe.pick(38, 70)["active_rule_id"], "station-empty")

    def test_delete_field_moves_empty_to_missing(self):
        pipe = Pipeline()
        pipe.update_property("st-empty", "passengers", "__DELETE__")
        self.assertEqual(pipe.pick(38, 70)["active_rule_id"], "station-missing")

    def test_threshold_edit_and_restore(self):
        pipe = Pipeline()
        pipe.set_threshold(0, 8.0)
        self.assertEqual(pipe.thresholds, [8.0, 13.0])
        # zoom 10 now falls in the renamed middle bucket, and the nested
        # table resolves through bucket position rather than the old name.
        self.assertEqual(pipe.render()["bucket"], "z8-12")
        pipe.restore_original()
        self.assertEqual(pipe.thresholds, [11.0, 13.0])
        self.assertEqual(pipe.render()["bucket"], "z<11")

    def test_snapshot_keeps_render_for_comparison(self):
        pipe = Pipeline()
        snap = pipe.take_snapshot("before")
        self.assertIn("render", snap)
        self.assertIn("features", snap["render"])
        pipe.update_property("st-empty", "passengers", 5)
        current = pipe.render()
        snap_rule = next(
            f["sequential"]["rule_id"]
            for f in snap["render"]["features"] if f["feature_id"] == "st-empty"
        )
        now_rule = next(
            f["sequential"]["rule_id"]
            for f in current["features"] if f["feature_id"] == "st-empty"
        )
        self.assertEqual(snap_rule, "station-empty")
        self.assertEqual(now_rule, "station-value")


class NestedDictionaryTests(unittest.TestCase):
    def test_nested_levels_explain_every_step(self):
        pipe = Pipeline()
        layer_id, feature = pipe.find_feature("st-zero")
        rendered = pipe.evaluate_feature(layer_id, feature)
        levels = rendered.nested["_levels"]
        self.assertEqual(levels, ["station", "passengers", "z<11", "zero"])
        self.assertIn("color", rendered.nested)
        self.assertIn("width", rendered.nested)

    def test_nested_zero_and_empty_are_different_colours(self):
        pipe = Pipeline()
        _, zero = pipe.find_feature("st-zero")
        _, empty = pipe.find_feature("st-empty")
        rz = pipe.evaluate_feature("station", zero).nested
        re_ = pipe.evaluate_feature("station", empty).nested
        self.assertNotEqual(rz["color"], re_["color"])
        self.assertEqual(rz["_levels"][-1], "zero")
        self.assertEqual(re_["_levels"][-1], "empty")

    def test_nested_width_steps_across_shared_thresholds(self):
        pipe = Pipeline()
        _, feature = pipe.find_feature("st-value")
        pipe.set_zoom(10)
        low = pipe.evaluate_feature("station", feature).nested["width"]
        pipe.set_zoom(13)
        high = pipe.evaluate_feature("station", feature).nested["width"]
        self.assertLess(low, high)


if __name__ == "__main__":
    unittest.main(verbosity=2)
