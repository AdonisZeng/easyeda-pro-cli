#!/usr/bin/env python3
"""Unit tests for the scripts that do not need a running editor.

Run:
    python -m unittest discover -s tests -v

Everything here is offline: the geometry audit parses records from a temporary file, and
the CLI driver is exercised against a fake executable. Anything that needs the real client
is a manual check documented in PLAYBOOK.md, not a unit test - a test suite that silently
skips on a machine without EasyEDA Pro installed teaches nothing.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_epcb2  # noqa: E402
import verify_pcb  # noqa: E402


def record(rtype: str, body, rid: str | None = None, ticket: int = 1) -> str:
    header = {"type": rtype, "ticket": ticket}
    if rid is not None:
        header["id"] = rid
    return json.dumps(header) + "||" + json.dumps(body) + "|\n"


def build_board(path: Path, lines: list[dict], components: list[tuple[str, dict]] = (),
                footprint_pads: list[dict] = ()) -> None:
    """Write a minimal but structurally valid PCB source file."""
    out = []
    out.append(record("DOCHEAD", {"docType": "FOOTPRINT", "uuid": "fp1"}))
    out.append(record("ATTR", {"parentId": "", "key": "Name", "value": "SOIC-8"}))
    for index, pad in enumerate(footprint_pads):
        out.append(record("PAD", {
            "num": str(index + 1),
            "centerX": pad["x"], "centerY": pad["y"],
            "padOffsetX": 0, "padOffsetY": 0,
            "defaultPad": {"width": pad.get("w", 20), "height": pad.get("h", 20)},
        }, "p%d" % index))
    out.append(record("DOCHEAD", {"docType": "PCB", "uuid": "pcb1"}))
    out.append(record("LAYER", {"layerId": 1, "layerType": "TOP", "layerName": "Top Layer", "use": True}))
    out.append(record("LAYER", {"layerId": 2, "layerType": "BOTTOM", "layerName": "Bottom Layer", "use": True}))
    for comp_id, body in components:
        out.append(record("COMPONENT", body, comp_id))
        out.append(record("ATTR", {"parentId": comp_id, "key": "Footprint", "value": "fp1"}))
        out.append(record("ATTR", {"parentId": comp_id, "key": "Designator", "value": body.get("_ref", "U1")}))
    for index, line in enumerate(lines):
        out.append(record("LINE", line, "L%d" % index))
    path.write_text("".join(out), encoding="utf-8")


def line(x1, y1, x2, y2, net="N1", layer=1, width=10):
    return {"netName": net, "layerId": layer, "startX": x1, "startY": y1,
            "endX": x2, "endY": y2, "width": width}


class TestMilConversion(unittest.TestCase):
    def test_mil_to_mm(self):
        # 1000 mil = 25.4 mm; this is the unit every PCB coordinate in the file uses.
        self.assertAlmostEqual(audit_epcb2.mm(1000), 25.4, places=4)
        self.assertAlmostEqual(audit_epcb2.mm(11.811), 0.3, places=4)


class TestRecordParsing(unittest.TestCase):
    def test_documents_are_split_on_dochead(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            build_board(path, [line(0, 0, 100, 0)], [("c1", {"x": 0, "y": 0, "layerId": 1})],
                        [{"x": -50, "y": -50}, {"x": 50, "y": 50}])
            documents, bad = audit_epcb2.parse_records(path)
            self.assertEqual(bad, 0)
            self.assertEqual([d["head"]["docType"] for d in documents], ["FOOTPRINT", "PCB"])

    def test_malformed_line_is_counted_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            build_board(path, [line(0, 0, 100, 0)])
            with path.open("a", encoding="utf-8") as handle:
                handle.write("this is not a record\n")
            documents, bad = audit_epcb2.parse_records(path)
            self.assertEqual(bad, 1)
            self.assertTrue(any(d["head"].get("docType") == "PCB" for d in documents))


class TestAppendOnlyLog(unittest.TestCase):
    """The record stream is a log, not a snapshot: later tickets win, empty bodies delete."""

    def collapse(self, records):
        return audit_epcb2.collapse_log(records)

    def test_later_ticket_replaces_earlier_record(self):
        first = ({"type": "LINE", "id": "L1", "ticket": 5}, {"netName": "OLD", "startX": 0})
        second = ({"type": "LINE", "id": "L1", "ticket": 9}, {"netName": "NEW", "startX": 0})
        result = self.collapse([first, second])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][1]["netName"], "NEW")

    def test_out_of_order_tickets_still_resolve_to_highest(self):
        high = ({"type": "LINE", "id": "L1", "ticket": 9}, {"netName": "NEW"})
        low = ({"type": "LINE", "id": "L1", "ticket": 5}, {"netName": "OLD"})
        result = self.collapse([high, low])
        self.assertEqual(result[0][1]["netName"], "NEW")

    def test_empty_body_is_a_deletion_tombstone(self):
        live = ({"type": "LINE", "id": "L1", "ticket": 5}, {"netName": "A"})
        gone = ({"type": "LINE", "id": "L1", "ticket": 9}, "")
        self.assertEqual(self.collapse([live, gone]), [])

    def test_deleted_document_collapses_to_nothing(self):
        live = ({"type": "LINE", "id": "L1", "ticket": 5}, {"netName": "A"})
        marker = ({"type": "DELETE_DOC", "id": "pcb1", "ticket": 9}, "")
        self.assertEqual(self.collapse([live, marker]), [])

    def test_distinct_ids_are_kept(self):
        a = ({"type": "LINE", "id": "L1", "ticket": 5}, {"netName": "A"})
        b = ({"type": "LINE", "id": "L2", "ticket": 5}, {"netName": "B"})
        self.assertEqual(len(self.collapse([a, b])), 2)

    def test_raw_line_count_is_preserved_for_reporting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            build_board(path, [line(0, 0, 1000, 0)])
            # Re-append the same line id with a new ticket: an edit, in log terms.
            with path.open("a", encoding="utf-8") as handle:
                handle.write(record("LINE", line(0, 0, 500, 0), "L0", ticket=99))
            documents, _ = audit_epcb2.parse_records(path)
            pcb = audit_epcb2.pick_pcb_document(documents)
            board = audit_epcb2.collect_board(pcb)
            self.assertEqual(len(board["lines"]), 1)
            self.assertEqual(board["lines"][0]["length_mm"], 12.7)
            self.assertEqual(pcb["raw_record_count"], 4)


class TestGeometryChecks(unittest.TestCase):
    def audit(self, lines, components=(), pads=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            build_board(path, lines, list(components), list(pads))
            documents, _ = audit_epcb2.parse_records(path)
            board = audit_epcb2.collect_board(audit_epcb2.pick_pcb_document(documents))
            footprints = audit_epcb2.collect_footprints(documents)
            return audit_epcb2.audit(board, footprints)

    def test_orthogonal_and_45_are_clean(self):
        # A long 45-degree run would be a shortcut; a 70 mil chamfer is just a corner.
        report = self.audit([line(0, 0, 1000, 0), line(1000, 0, 1050, 50)])
        self.assertEqual(report["counts"]["non_45"], 0)
        self.assertEqual(report["counts"]["long_diagonal"], 0)

    def test_arbitrary_angle_is_flagged(self):
        # 30 degrees: not a chamfer, not orthogonal.
        report = self.audit([line(0, 0, 1000, 577)])
        self.assertEqual(report["counts"]["non_45"], 1)
        self.assertEqual(report["findings"]["non_45"][0]["net"], "N1")

    def test_long_45_shortcut_is_flagged_but_short_chamfer_is_not(self):
        # 200 mil at 45 degrees = 5.08 mm > 3 mm threshold; 50 mil = 1.27 mm < threshold.
        report = self.audit([line(0, 0, 200, 200), line(0, 500, 50, 550)])
        self.assertEqual(report["counts"]["long_diagonal"], 1)
        self.assertAlmostEqual(report["findings"]["long_diagonal"][0]["length_mm"], 7.184, places=2)

    def test_fragment_is_flagged(self):
        # 10 mil = 0.254 mm, below the 0.5 mm fragment threshold.
        report = self.audit([line(0, 0, 10, 0)])
        self.assertEqual(report["counts"]["fragment"], 1)

    def test_t_junction_needs_three_segments_on_one_net_and_layer(self):
        # Three segments meeting at (1000, 0) on net N1 / layer 1.
        report = self.audit([
            line(0, 0, 1000, 0),
            line(1000, 0, 2000, 0),
            line(1000, 0, 1000, 1000),
        ])
        self.assertEqual(report["counts"]["t_junction"], 1)
        self.assertEqual(report["findings"]["t_junction"][0]["degree"], 3)

    def test_same_geometry_on_two_layers_is_not_a_t_junction(self):
        report = self.audit([
            line(0, 0, 1000, 0, layer=1),
            line(1000, 0, 2000, 0, layer=2),
            line(1000, 0, 1000, 1000, layer=1),
        ])
        self.assertEqual(report["counts"]["t_junction"], 0)

    def test_trace_crossing_component_body_is_flagged(self):
        # 4-pad part spanning 100 mil in each direction, crossed straight through the middle.
        pads = [{"x": -100, "y": -100}, {"x": 100, "y": -100},
                {"x": -100, "y": 100}, {"x": 100, "y": 100}]
        components = [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "U1"})]
        report = self.audit([line(-500, 0, 500, 0)], components, pads)
        self.assertEqual(report["counts"]["passthrough"], 1)
        self.assertEqual(report["findings"]["passthrough"][0]["component"], "U1")

    def test_trace_beside_component_is_not_a_passthrough(self):
        pads = [{"x": -100, "y": -100}, {"x": 100, "y": -100},
                {"x": -100, "y": 100}, {"x": 100, "y": 100}]
        components = [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "U1"})]
        report = self.audit([line(-500, 500, 500, 500)], components, pads)
        self.assertEqual(report["counts"]["passthrough"], 0)

    def test_trace_on_other_layer_is_not_a_passthrough(self):
        pads = [{"x": -100, "y": -100}, {"x": 100, "y": -100},
                {"x": -100, "y": 100}, {"x": 100, "y": 100}]
        components = [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "U1"})]
        report = self.audit([line(-500, 0, 500, 0, layer=2)], components, pads)
        self.assertEqual(report["counts"]["passthrough"], 0)

    def test_component_rotation_moves_pads(self):
        # One pad 100 mil along +X from the origin; rotating 90 degrees puts it on +Y.
        pads = [{"x": 100, "y": 0}, {"x": -100, "y": 0}]
        footprint = {"name": "R", "pads": {
            "1": {"num": "1", "x_mil": 100.0, "y_mil": 0.0, "width_mil": 20, "height_mil": 20},
            "2": {"num": "2", "x_mil": -100.0, "y_mil": 0.0, "width_mil": 20, "height_mil": 20},
        }}
        placed = audit_epcb2.component_pads_mm({"x": 0, "y": 0, "angle": 90}, footprint)
        first = next(p for p in placed if p["num"] == "1")
        self.assertAlmostEqual(first["x_mm"], 0.0, places=3)
        self.assertAlmostEqual(first["y_mm"], 2.54, places=3)


class TestBaselineDiff(unittest.TestCase):
    def test_regression_is_reported(self):
        before = {"counts": {"fragment": 0, "non_45": 0}, "summary": {"total_length_mm": 100.0},
                  "source": "before.epcb2"}
        after = {"counts": {"fragment": 3, "non_45": 0}, "summary": {"total_length_mm": 100.0},
                 "source": "after.epcb2"}
        diff = audit_epcb2.diff_against(before, after)
        self.assertEqual(diff["delta"]["fragment"], 3)
        self.assertIn("fragment", diff["regressed"])

    def test_improvement_is_not_a_regression(self):
        before = {"counts": {"fragment": 5}, "summary": {}, "source": "b"}
        after = {"counts": {"fragment": 0}, "summary": {}, "source": "a"}
        diff = audit_epcb2.diff_against(before, after)
        self.assertEqual(diff["regressed"], [])


class TestCliDiscovery(unittest.TestCase):
    def test_missing_executable_returns_none(self):
        self.assertIsNone(verify_pcb.find_cli("/definitely/not/here/lceda-pro"))

    def test_epro2_is_rejected_before_spawning_anything(self):
        result = verify_pcb.open_project("ignored", Path("Board.epro2"), timeout=1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "unsupported_extension")
        self.assertIn(".eprj3", result["detail"])

    def test_missing_project_file_is_rejected(self):
        result = verify_pcb.open_project("ignored", Path("no-such-board.eprj3"), timeout=1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "not_found")


class TestDriverAgainstFakeCli(unittest.TestCase):
    """Drive the whole verify flow against a stub executable, so the plumbing is covered."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make_fake_cli(self, invoke_value: dict, open_ok: bool = True) -> Path:
        """A stub executable that answers like the real CLI.

        Responses are written to files and printed verbatim, so no shell quoting can
        mangle the JSON on the way out.
        """
        responses = {
            "help.txt": "JLCEDA Pro 9.9.9.fake\n",
            "open.json": json.dumps({"ok": True, "value": {"sessionId": "fake-session"}}),
            "session.json": json.dumps({"ok": True, "value": []}),
            "invoke.json": json.dumps({"ok": True, "value": invoke_value}),
        }
        for name, text in responses.items():
            (self.dir / name).write_text(text, encoding="utf-8")

        if sys.platform == "win32":
            script = self.dir / "lceda-pro.cmd"
            script.write_text(
                "@echo off\r\n"
                "if \"%1\"==\"--help\" (\r\n"
                "  type \"%~dp0help.txt\"\r\n"
                "  exit /b 0\r\n"
                ")\r\n"
                "if \"%1\"==\"open\" (\r\n"
                "  type \"%~dp0open.json\"\r\n"
                "  exit /b 0\r\n"
                ")\r\n"
                "if \"%1\"==\"session\" (\r\n"
                "  type \"%~dp0session.json\"\r\n"
                "  exit /b 0\r\n"
                ")\r\n"
                "if \"%1\"==\"invoke\" (\r\n"
                "  type \"%~dp0invoke.json\"\r\n"
                "  exit /b 0\r\n"
                ")\r\n"
                "exit /b 0\r\n",
                encoding="ascii",
            )
        else:
            script = self.dir / "lceda-pro"
            script.write_text(
                "#!/bin/sh\n"
                "case \"$1\" in\n"
                "  --help) cat \"$(dirname \"$0\")/help.txt\" ;;\n"
                "  open) cat \"$(dirname \"$0\")/open.json\" ;;\n"
                "  session) cat \"$(dirname \"$0\")/session.json\" ;;\n"
                "  invoke) cat \"$(dirname \"$0\")/invoke.json\" ;;\n"
                "  *) echo '{\"ok\":true}' ;;\n"
                "esac\n",
                encoding="ascii",
            )
            script.chmod(0o755)
        return script

    def test_passing_run_maps_to_exit_zero(self):
        cli = self.make_fake_cli({"verdict": "drc_passed", "pcb": {"name": "PCB1"}})
        project = self.dir / "Board.eprj3"
        project.write_text("{}", encoding="utf-8")
        report = verify_pcb.verify(project, str(cli), ROOT / "scripts/verify_pcb.js",
                                   None, 5000, False, False)
        self.assertEqual(report["verdict"], "drc_passed")
        self.assertTrue(report["session"]["closed"])
        self.assertEqual(verify_pcb.exit_code_for(report), verify_pcb.EXIT_OK)

    def test_failed_drc_maps_to_exit_one(self):
        cli = self.make_fake_cli({"verdict": "drc_failed"})
        project = self.dir / "Board.eprj3"
        project.write_text("{}", encoding="utf-8")
        report = verify_pcb.verify(project, str(cli), ROOT / "scripts/verify_pcb.js",
                                   None, 5000, False, False)
        self.assertEqual(verify_pcb.exit_code_for(report), verify_pcb.EXIT_CAVEAT)

    def test_session_is_closed_even_when_invoke_fails(self):
        cli = self.make_fake_cli({})
        project = self.dir / "Board.eprj3"
        project.write_text("{}", encoding="utf-8")
        # Point at a payload that cannot parse, so invoke reports a JSON-less failure.
        broken = self.dir / "broken.js"
        broken.write_text("this is not javascript ((((", encoding="utf-8")
        report = verify_pcb.verify(project, str(cli), broken, None, 5000, False, False)
        self.assertTrue(report["session"]["closed"])
        self.assertEqual(verify_pcb.exit_code_for(report), verify_pcb.EXIT_BROKEN)


if __name__ == "__main__":
    unittest.main()
