"""Tests for the night-voyage theme migration workflow.

Covers the narrative contract:

* the pre-migration map style expression is preserved verbatim on disk and
  the old colour implications are re-derived through the real engine;
* 夜灯缺记 leaves a re-readable ledger, and missing lamps are never equated
  with stopped service;
* canvas operations (notably 渡口已停夜班 and link decisions) are appended
  to operations.jsonl and replay to the same state after a restart;
* carrying an old connection changes the night graph and passenger return
  reachability;
* changing a stopped-port condition flags implicated persisted artifacts;
* paper sheet seams can be staggered and sheet crossing is reported;
* the delivery check lists the walkable night lines with a gate.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mapstyle.night.cli import main as night_cli_main
from mapstyle.night.dataset import (
    PATH_DELIVERY_REPORT,
    PATH_LEGACY_EXPRESSION,
    PATH_MISSING_LIGHT,
    PATH_OPERATION_LOG,
    PATH_THEME_PACKAGE,
)
from mapstyle.night.legacy import export_legacy_expression
from mapstyle.night.service import NightService
from mapstyle.bridge import Bridge


class NightTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="night-test-"))
        self.svc = NightService(self.tmp)
        self.view = self.svc.state()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def link(self, lid, view=None):
        view = view or self.view
        return next(l for l in view["links"] if l["id"] == lid)

    def port(self, pid, view=None):
        view = view or self.view
        return next(p for p in view["ports"] if p["id"] == pid)


class LegacyPreservationTests(NightTestCase):
    def test_legacy_expression_preserved_verbatim_and_readable(self):
        legacy_path = self.tmp / PATH_LEGACY_EXPRESSION
        self.assertTrue(legacy_path.is_file())
        on_disk = json.loads(legacy_path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["format"], "map-style-expression/legacy-preserved-v1")
        self.assertEqual(on_disk, export_legacy_expression())
        # The preserved document carries the full engineering rule set
        # (6 station rules + 6 instantiated ferry rules = 12).
        self.assertEqual(len(on_disk["rules"]), 12)
        self.assertTrue(any(r["id"] == "ferry-restricted-ferry-allow" for r in on_disk["rules"]))
        art = self.svc.read_artifact("legacy")
        self.assertTrue(art["sha256"])
        self.assertEqual(art["data"]["rules"][0]["id"], "station-zero")

    def test_old_colour_implication_is_re_evaluated_not_copied(self):
        self.assertEqual(self.link("L06")["legacy"]["rule_id"],
                         "ferry-restricted-ferry-allow")
        self.assertEqual(self.link("L06")["legacy"]["color"], "#229954")
        self.assertIs(self.link("L06")["legacy"]["implies_night"], True)
        self.assertIs(self.link("L03")["legacy"]["implies_night"], None)
        self.assertEqual(self.link("L03")["legacy"]["color"], "#2e86c1")
        self.assertIs(self.link("L04")["legacy"]["implies_night"], False)
        self.assertEqual(self.link("L04")["legacy"]["color"], "#e74c3c")


class MissingLightLedgerTests(NightTestCase):
    def test_missing_light_artifact_is_complete_and_readable(self):
        artifact = self.svc.read_artifact("night-light-missing.json")
        data = artifact["data"]
        self.assertEqual(data["artifact"], "night-light-missing")
        self.assertEqual(
            {row["link_id"] for row in data["missing_links"]},
            {"L03", "L06", "L08", "L10"},
        )
        self.assertEqual(data["summary"]["trips_missing_light"], 8)
        # Every missing trip is individually recorded.
        missing_trip_ids = {row["trip_id"] for row in data["missing_trips"]}
        self.assertIn("L06-N1", missing_trip_ids)
        self.assertIn("L10-N1", missing_trip_ids)
        # The ledger explicitly forbids reading missing lamps as stoppage.
        self.assertIn("并非都停航", data["reading_note"])
        on_disk = json.loads((self.tmp / PATH_MISSING_LIGHT).read_text("utf-8"))
        self.assertEqual(on_disk["summary"], data["summary"])


class SeededCanvasStateTests(NightTestCase):
    def test_seed_operations_reproduce_earlier_canvas_decisions(self):
        # The seeded log already contains the earlier P04 stop and L06 carry.
        self.assertTrue(self.port("P04")["night_stopped"])
        self.assertEqual(self.link("L06")["policy"], "carry-legacy")
        self.assertEqual(self.link("L06")["credibility"], "legacy-carried")
        self.assertTrue(self.link("L06")["walkable"])
        self.assertEqual(self.link("L08")["policy"], "light-only")
        # P04 stop cuts both incident links even though L09 has a green lamp.
        self.assertEqual(self.link("L04")["credibility"], "port-stopped")
        self.assertEqual(self.link("L09")["credibility"], "port-stopped")
        self.assertFalse(self.link("L09")["walkable"])

    def test_restart_from_disk_replays_operations_log(self):
        self.svc.toggle_port("P04", stopped=False, note="条件变化：恢复石浦夜班")
        self.svc.set_decision("L03", "carry-legacy")
        # A brand-new service against the same directory is a process restart.
        restarted = NightService(self.tmp)
        view = restarted.state()
        self.assertNotIn("P04", view["editor_state"]["stopped_ports"])
        self.assertEqual(view["editor_state"]["decisions"]["L03"], "carry-legacy")
        records = restarted.store.read_operations()
        self.assertEqual([r["op"] for r in records[-2:]],
                         ["port_stop_set", "link_decision"])
        replay = restarted.replay_operations()
        self.assertTrue(all(step["op"] for step in replay["trace"]))
        # Replaying the log reproduces the same P04 state.
        replay_view = replay["view"]
        self.assertFalse(replay_view["ports"][3]["night_stopped"])


class DecisionReachabilityTests(NightTestCase):
    def test_seed_night_graph_return_options_from_lantern_island(self):
        report = self.view["delivery"]
        self.assertEqual(report["gate"], "pass")
        self.assertIn("L06", report["walkable_links"])
        reach = {r["port_id"]: r for r in report["return_options"]}
        # L06 carried old line opens P07 下沙; L07 lamp line reaches P08 南闸.
        self.assertTrue(reach["P07"]["reachable"])
        self.assertEqual(reach["P07"]["path"], ["P05", "P07"])
        self.assertTrue(reach["P08"]["reachable"])
        self.assertEqual(reach["P08"]["path"], ["P05", "P07", "P08"])
        # P03 has no lamp and no decision -> not reachable; stopped P04 neither.
        self.assertFalse(reach["P03"]["reachable"])
        self.assertFalse(reach["P04"]["reachable"])

    def test_dropping_carry_legacy_removes_passenger_return_options(self):
        result = self.svc.set_decision("L06", "light-only")
        view = result["view"]
        self.assertNotIn("L06", view["delivery"]["walkable_links"])
        reach = {r["port_id"]: r for r in view["delivery"]["return_options"]}
        self.assertFalse(reach["P07"]["reachable"])
        # P08 was only reachable through L06 + L07.
        self.assertFalse(reach["P08"]["reachable"])
        # Lamp-confirmed direct returns P01/P02/P06 remain.
        for pid in ("P01", "P02", "P06"):
            self.assertTrue(reach[pid]["reachable"], pid)

    def test_carrying_a_legacy_unknown_link_is_an_explicit_risk_decision(self):
        result = self.svc.set_decision("L03", "carry-legacy")
        link = self.link("L03", result["view"])
        self.assertEqual(link["credibility"], "legacy-carried")
        self.assertTrue(link["walkable"])
        self.assertTrue(any("人工裁定" in reason for reason in link["reasons"]))
        reach = {r["port_id"]: r for r in result["view"]["delivery"]["return_options"]}
        self.assertTrue(reach["P03"]["reachable"])

    def test_stopping_a_required_return_port_fails_delivery_gate(self):
        result = self.svc.toggle_port("P01", stopped=True)
        report = result["view"]["delivery"]
        self.assertEqual(report["gate"], "fail")
        missing = [c for c in report["checks"]
                   if c["id"] == "required-returns-reachable"][0]
        self.assertFalse(missing["ok"])
        self.assertIn("P01", missing["detail"])


class ImpactAndPersistenceTests(NightTestCase):
    def test_first_state_has_no_baseline_but_outputs_are_pending(self):
        impact = self.view["impact"]
        self.assertFalse(impact["has_baseline"])
        self.assertTrue(impact["needs_repersist"])
        package = next(a for a in impact["artifacts"] if a["path"] == PATH_THEME_PACKAGE)
        self.assertEqual(package["status"], "unwritten")

    def test_delivery_persists_package_and_report_then_impact_is_clean(self):
        result = self.svc.delivery_check()
        self.assertEqual(result["report"]["gate"], "pass")
        self.assertTrue((self.tmp / PATH_THEME_PACKAGE).is_file())
        self.assertTrue((self.tmp / PATH_DELIVERY_REPORT).is_file())
        impact = self.svc.verify_impact()
        self.assertEqual(impact["changed_link_ids"], [])
        statuses = {a["path"]: a["status"] for a in impact["artifacts"]}
        self.assertEqual(statuses[PATH_THEME_PACKAGE], "fresh")
        self.assertEqual(statuses[PATH_DELIVERY_REPORT], "fresh")
        self.assertEqual(statuses[PATH_MISSING_LIGHT], "evidence-ok")
        # The migrated package is itself a style expression in the same language.
        package = self.svc.read_artifact("night-theme-package.json")["data"]
        self.assertEqual(package["format"], "map-style-theme/night-paper-v1")
        cond = next(r["condition"] for r in package["rules"]
                    if r["id"] == "night-link-lamp-confirmed")
        self.assertEqual(cond, ["==", ["get", "credibility"], "lamp-confirmed"])
        self.assertEqual(package["migration"]["legacy_expression_sha256"],
                         self.svc.store.file_sha256(PATH_LEGACY_EXPRESSION))

    def test_port_condition_change_implicates_package_and_report_only(self):
        self.svc.delivery_check()
        result = self.svc.toggle_port("P04", stopped=False)
        impact = result["view"]["impact"]
        changed = {row["link_id"]: row for row in impact["changed_links"]}
        # L04 moves from port-stopped to lamp-red-stop; L09 becomes lamp-confirmed.
        self.assertIn("L04", changed)
        self.assertIn("L09", changed)
        l09_after = changed["L09"]["after"]
        self.assertEqual(l09_after["credibility"], "lamp-confirmed")
        self.assertTrue(l09_after["walkable"])
        by_path = {a["path"]: a for a in impact["artifacts"]}
        self.assertEqual(by_path[PATH_THEME_PACKAGE]["status"], "stale")
        self.assertEqual(by_path[PATH_DELIVERY_REPORT]["status"], "stale")
        self.assertTrue(by_path[PATH_THEME_PACKAGE]["implicated"])
        # The source ledger of missing lamps is not implicated by a port condition.
        missing = by_path[PATH_MISSING_LIGHT]
        self.assertEqual(missing["status"], "evidence-ok")
        self.assertFalse(missing["implicated"])
        # Re-persisting clears the implication.
        self.svc.persist_outputs()
        self.assertEqual(self.svc.verify_impact()["changed_link_ids"], [])


class SheetSeamTests(NightTestCase):
    def test_default_sheets_and_staggered_seams(self):
        layout = self.view["layout"]
        self.assertEqual((layout["cols"], layout["rows"]), (2, 2))
        # One vertical seam split into R row segments + one horizontal into C segments.
        self.assertEqual(len([s for s in layout["seams"] if s["kind"] == "vertical"]), 2)
        self.assertEqual(len([s for s in layout["seams"] if s["kind"] == "horizontal"]), 2)
        self.assertTrue(layout["jogs"])
        result = self.svc.set_seams(amplitude=7)
        layout = result["view"]["layout"]
        offsets = {s["id"]: s["offset"] for s in layout["seams"]}
        self.assertEqual(offsets["V0R0"], 7.0)
        self.assertEqual(offsets["V0R1"], -7.0)
        # Adjacent segments of the same seam are staggered apart.
        v0 = next(s for s in layout["seams"] if s["id"] == "V0R0")
        v1 = next(s for s in layout["seams"] if s["id"] == "V0R1")
        self.assertNotEqual(v0["points"][0][0], v1["points"][0][0])
        # The layout decision is on disk and survives a restart.
        restarted = NightService(self.tmp).state()
        self.assertEqual(restarted["layout"]["seam_offsets"]["V0R0"], 7.0)

    def test_grid_resize_adds_segments(self):
        result = self.svc.set_seams(cols=3, rows=2, amplitude=0)
        layout = result["view"]["layout"]
        self.assertEqual(len([s for s in layout["seams"] if s["kind"] == "vertical"]), 4)
        self.assertEqual(len([s for s in layout["seams"] if s["kind"] == "horizontal"]), 3)

    def test_sheet_check_reports_crossed_sheets_for_earlier_decision(self):
        check = next(c for c in self.view["sheet_check"] if c["link_id"] == "L06")
        self.assertEqual(check["policy"], "carry-legacy")
        self.assertIn("S11", check["sheets"])  # P07 south-west cell
        self.assertIn("S22", check["sheets"])  # P05 north-east cell


class BridgeWireTests(unittest.TestCase):
    def test_bridge_protocol_night_ops(self):
        tmp = Path(tempfile.mkdtemp(prefix="night-bridge-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        bridge = Bridge()
        bridge.night = NightService(tmp)

        def call(op, args=None):
            return bridge.handle({"id": "1", "op": op, "args": args or {}})

        state = call("night_state")
        self.assertEqual(len(state["links"]), 10)
        decided = call("night_decision", {"link_id": "L10", "policy": "carry-legacy"})
        self.assertTrue(decided["view"]["links"][9]["walkable"])
        toggled = call("night_toggle_port", {"port_id": "P02", "stopped": True})
        self.assertTrue(toggled["view"]["ports"][1]["night_stopped"])
        seams = call("night_set_seams", {"amplitude": 5})
        self.assertEqual(seams["view"]["layout"]["stagger_amplitude"], 5.0)
        report = call("night_delivery")
        self.assertIn("walkable_links", report["report"])
        artifact = call("night_artifact", {"name": "missing"})
        self.assertEqual(artifact["data"]["artifact"], "night-light-missing")
        replay = call("night_replay")
        self.assertGreaterEqual(len(replay["trace"]), 6)
        # JSON-serializable answers (the bridge writes one JSON line per answer).
        json.dumps(state, ensure_ascii=False)
        json.dumps(replay, ensure_ascii=False)


class CliTests(NightTestCase):
    def test_cli_check_returns_zero_on_seed_gate(self):
        rc = night_cli_main(["--project-dir", str(self.tmp), "check"])
        self.assertEqual(rc, 0)
        self.assertTrue((self.tmp / PATH_DELIVERY_REPORT).is_file())

    def test_cli_decision_and_replay(self):
        rc = night_cli_main(["--project-dir", str(self.tmp), "decision", "L06", "light-only"])
        self.assertEqual(rc, 0)
        rc = night_cli_main(["--project-dir", str(self.tmp), "replay"])
        self.assertEqual(rc, 0)
        records = [json.loads(line) for line in
                   (self.tmp / PATH_OPERATION_LOG).read_text("utf-8").splitlines()]
        self.assertTrue(any(r["op"] == "link_decision"
                           and r["args"]["link_id"] == "L06"
                           and r["args"]["policy"] == "light-only"
                           for r in records))


if __name__ == "__main__":
    unittest.main(verbosity=2)
