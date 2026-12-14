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
import fab_gate  # noqa: E402
import triage_drc  # noqa: E402
import verify_pcb  # noqa: E402


def record(rtype: str, body, rid: str | None = None, ticket: int = 1) -> str:
    header = {"type": rtype, "ticket": ticket}
    if rid is not None:
        header["id"] = rid
    return json.dumps(header) + "||" + json.dumps(body) + "|\n"


def build_board(path: Path, lines: list[dict], components: list[tuple[str, dict]] = (),
                footprint_pads: list[dict] = (), vias: list[dict] = (),
                pours: list[dict] = (), teardrops: list[dict] = (),
                extra_footprints: dict[str, list[dict]] | None = None) -> None:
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
            "padAngle": pad.get("pad_angle", 0),
            "hole": {"width": pad.get("hole", 0), "height": pad.get("hole", 0)},
        }, "p%d" % index))
    for uuid, pads in (extra_footprints or {}).items():
        out.append(record("DOCHEAD", {"docType": "FOOTPRINT", "uuid": uuid}))
        for index, pad in enumerate(pads):
            out.append(record("PAD", {
                "num": str(index + 1),
                "centerX": pad["x"], "centerY": pad["y"],
                "padOffsetX": 0, "padOffsetY": 0,
                "defaultPad": {"width": pad.get("w", 20), "height": pad.get("h", 20)},
                "padAngle": pad.get("pad_angle", 0),
                "hole": {"width": pad.get("hole", 0), "height": pad.get("hole", 0)},
            }, "p%d" % index))
    out.append(record("DOCHEAD", {"docType": "PCB", "uuid": "pcb1"}))
    out.append(record("LAYER", {"layerId": 1, "layerType": "TOP", "layerName": "Top Layer", "use": True}))
    out.append(record("LAYER", {"layerId": 2, "layerType": "BOTTOM", "layerName": "Bottom Layer", "use": True}))
    for comp_id, body in components:
        out.append(record("COMPONENT", body, comp_id))
        out.append(record("ATTR", {"parentId": comp_id, "key": "Footprint",
                                   "value": body.get("_footprint", "fp1")}))
        out.append(record("ATTR", {"parentId": comp_id, "key": "Designator", "value": body.get("_ref", "U1")}))
    for index, line in enumerate(lines):
        out.append(record("LINE", line, "L%d" % index))
    for index, via in enumerate(vias):
        out.append(record("VIA", via, "V%d" % index))
    for index, pour in enumerate(pours):
        out.append(record("POUR", pour, "P%d" % index))
    for index, teardrop in enumerate(teardrops):
        out.append(record("TEARDROP", teardrop, "T%d" % index))
    path.write_text("".join(out), encoding="utf-8")


def line(x1, y1, x2, y2, net="N1", layer=1, width=10):
    return {"netName": net, "layerId": layer, "startX": x1, "startY": y1,
            "endX": x2, "endY": y2, "width": width}


def via(x, y, net="N1", drill=12, diameter=24):
    return {"netName": net, "centerX": x, "centerY": y,
            "holeDiameter": drill, "viaDiameter": diameter}


def pour(net, layer, ring, width=8):
    return {"netName": net, "layerId": layer, "width": width, "name": "P",
            "path": [ring], "pourType": {"pourType": "SOLID", "fineness": 8}}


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
    def audit(self, lines, components=(), pads=(), **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            build_board(path, lines, list(components), list(pads), **kwargs)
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


class TestPadPlacementConvention(unittest.TestCase):
    """The transform every pad-based check stands on.

    Mirroring the wrong axis does not crash - it silently reports hundreds of false
    violations, which is exactly the failure that makes an audit tool useless. These tests
    pin the convention measured on real files.
    """

    def footprint(self):
        return {"name": "R", "pads": {
            "1": {"num": "1", "x_mil": 100.0, "y_mil": 20.0, "width_mil": 20, "height_mil": 20},
        }}

    def test_top_side_is_plain_rotation(self):
        placed = audit_epcb2.component_pads_mm(
            {"x": 0, "y": 0, "angle": 90, "layerId": 1}, self.footprint())
        pad = placed[0]
        # (100, 20) rotated 90 CCW -> (-20, 100) mil
        self.assertAlmostEqual(pad["x_mm"], audit_epcb2.mm(-20), places=4)
        self.assertAlmostEqual(pad["y_mm"], audit_epcb2.mm(100), places=4)

    def test_bottom_side_mirrors_y_not_x(self):
        placed = audit_epcb2.component_pads_mm(
            {"x": 0, "y": 0, "angle": 0, "layerId": 2}, self.footprint())
        pad = placed[0]
        # Mirror in Y: (100, 20) -> (100, -20). Mirroring X would give (-100, 20).
        self.assertAlmostEqual(pad["x_mm"], audit_epcb2.mm(100), places=4)
        self.assertAlmostEqual(pad["y_mm"], audit_epcb2.mm(-20), places=4)

    def test_bottom_side_pad_rotation_subtracts(self):
        footprint = {"name": "R", "pads": {
            "1": {"num": "1", "x_mil": 0.0, "y_mil": 0.0, "width_mil": 20, "height_mil": 20,
                  "pad_angle_deg": 30.0},
        }}
        top = audit_epcb2.component_pads_mm({"x": 0, "y": 0, "angle": 10, "layerId": 1}, footprint)
        bottom = audit_epcb2.component_pads_mm({"x": 0, "y": 0, "angle": 10, "layerId": 2}, footprint)
        self.assertAlmostEqual(top[0]["angle_deg"], 40.0, places=4)
        self.assertAlmostEqual(bottom[0]["angle_deg"], -20.0 % 360.0, places=4)

    def test_pad_distance_honours_rotation(self):
        # A long thin pad rotated 90 degrees: a point 0.4 mm along +X is inside it.
        pad = {"x_mm": 0.0, "y_mm": 0.0, "width_mm": 0.3, "height_mm": 1.2, "angle_deg": 90.0}
        self.assertEqual(audit_epcb2.point_to_pad_distance(0.4, 0.0, pad), 0.0)
        # Without the rotation it would be outside by 0.25 mm.
        unrotated = dict(pad, angle_deg=0.0)
        self.assertAlmostEqual(audit_epcb2.point_to_pad_distance(0.4, 0.0, unrotated), 0.25, places=4)

    def test_agreement_detects_a_wrong_transform(self):
        """A trace landing on the pad proves the convention; agreement reports it."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            # Bottom-side part at the origin with one pad 100 mil along +X. With the correct
            # Y mirror the pad stays at +X, so a trace ending there agrees on the net.
            build_board(
                path,
                [line(0, 0, 100, 0, net="N1")],
                [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 2, "_ref": "R1"})],
                [{"x": 100, "y": 0}],
            )
            documents, _ = audit_epcb2.parse_records(path)
            board = audit_epcb2.collect_board(audit_epcb2.pick_pcb_document(documents))
            board["pad_nets"][("c1", "1")] = "N1"
            result = audit_epcb2.pad_agreement(board, audit_epcb2.collect_footprints(documents))
            self.assertEqual(result["hits"], 1)
            self.assertEqual(result["agree"], 1)
            self.assertEqual(result["agreement_pct"], 100.0)


class TestEndpointChecks(unittest.TestCase):
    """Dead stubs, side kisses, off-centre stops and duplicate segments."""

    def audit(self, lines, components=(), pads=(), **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.epcb2"
            build_board(path, lines, list(components), list(pads), **kwargs)
            documents, _ = audit_epcb2.parse_records(path)
            board = audit_epcb2.collect_board(audit_epcb2.pick_pcb_document(documents))
            footprints = audit_epcb2.collect_footprints(documents)
            board["pad_nets"][("c1", "1")] = "N1"
            board["pad_nets"][("c1", "2")] = "N1"
            return audit_epcb2.audit(board, footprints)

    def test_dead_stub_is_flagged(self):
        # One pad at the origin; a trace that stops 5 mm away from anything.
        report = self.audit(
            [line(0, 0, 200, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0}, {"x": 100, "y": 0}],
        )
        self.assertEqual(report["counts"]["dangling"], 1)
        self.assertEqual(report["findings"]["dangling"][0]["end"], "end")

    def test_trace_ending_on_a_pad_is_not_a_stub(self):
        report = self.audit(
            [line(0, 0, 100, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0}, {"x": 100, "y": 0}],
        )
        self.assertEqual(report["counts"]["dangling"], 0)

    def test_stub_checks_are_skipped_without_pad_geometry(self):
        # A PCB-only file cannot tell a dead end from a pad, so it must stay silent rather
        # than report every endpoint on the board.
        report = self.audit([line(0, 0, 200, 0), line(200, 0, 400, 0)])
        self.assertEqual(report["counts"]["dangling"], 0)
        self.assertFalse(report["summary"]["pad_checks_enabled"])

    def test_side_kiss_is_flagged_and_a_corner_join_is_not(self):
        pads = [{"x": 0, "y": 0}, {"x": 100, "y": 0}]
        component = [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})]
        # A stub approaches the middle of a long trunk from the side and stops one
        # half-width short of the trunk's centreline: copper touches, centrelines do not.
        # 10 mil half-widths, a 10 mil gap to the trunk centreline.
        kiss = self.audit(
            [line(0, 0, 1000, 0, width=10), line(500, 60, 500, 10, width=10)],
            component, pads,
        )
        self.assertGreaterEqual(kiss["counts"]["side_kiss"], 1)

        # The same geometry with the stub meeting the trunk end to end is a corner.
        corner = self.audit(
            [line(0, 0, 1000, 0, width=10), line(1000, 0, 1000, 200, width=10)],
            component, pads,
        )
        self.assertEqual(corner["counts"]["side_kiss"], 0)

    def test_rim_stop_inside_a_pad_is_reported(self):
        # A 100 mil (2.54 mm) pad spans 350-450 mil. The trace arrives from the far pad and
        # stops 2 mil (0.05 mm) inside the near edge - touching the copper, not landing on it.
        report = self.audit(
            [line(400, 0, 48, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0, "w": 100, "h": 100}, {"x": 400, "y": 0, "w": 100, "h": 100}],
        )
        self.assertEqual(report["counts"]["off_center"], 1)
        self.assertEqual(report["findings"]["off_center"][0]["kind"], "pad")
        self.assertLess(report["findings"]["off_center"][0]["penetration_mm"], 0.12)

    def test_deep_entry_into_a_pad_is_not_flagged(self):
        # The same pad reached by a trace that drives right through to its centre.
        report = self.audit(
            [line(400, 0, 0, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0, "w": 100, "h": 100}, {"x": 400, "y": 0, "w": 100, "h": 100}],
        )
        self.assertEqual(report["counts"]["off_center"], 0)

    def test_duplicate_segment_is_flagged(self):
        report = self.audit(
            [line(0, 0, 200, 0), line(0, 0, 200, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0}, {"x": 200, "y": 0}],
        )
        self.assertEqual(report["counts"]["duplicate"], 1)

    def test_via_inside_a_small_passive_pad_is_flagged(self):
        report = self.audit(
            [line(0, 0, 100, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0, "w": 30, "h": 30}, {"x": 100, "y": 0, "w": 30, "h": 30}],
            vias=[via(0, 0)],
        )
        self.assertEqual(report["counts"]["via_in_pad"], 1)

    def test_via_on_a_through_hole_pad_is_not_via_in_pad(self):
        report = self.audit(
            [line(0, 0, 100, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "J1"})],
            [{"x": 0, "y": 0, "w": 30, "h": 30, "hole": 20},
             {"x": 100, "y": 0, "w": 30, "h": 30, "hole": 20}],
            vias=[via(0, 0)],
        )
        self.assertEqual(report["counts"]["via_in_pad"], 0)

    def test_wide_trace_between_pads_inside_a_pour_is_kept(self):
        """A neck that reaches a pad is a connection, not a redundant stub."""
        ring = [0, -500, "L", 1000, -500, 1000, 500, 0, 500, 0, -500]
        report = self.audit(
            [line(0, 0, 300, 0, width=40)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0, "w": 100, "h": 100}, {"x": 300, "y": 0, "w": 100, "h": 100}],
            pours=[pour("N1", 1, ring)],
        )
        self.assertEqual(report["counts"]["buried_track"], 0)

    def test_wide_trace_fully_inside_a_pour_is_flagged(self):
        ring = [0, -500, "L", 1000, -500, 1000, 500, 0, 500, 0, -500]
        report = self.audit(
            [line(0, 0, 300, 0), line(300, 0, 700, 0, width=40), line(700, 0, 1000, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0, "w": 100, "h": 100}, {"x": 1000, "y": 0, "w": 100, "h": 100}],
            pours=[pour("N1", 1, ring)],
        )
        self.assertEqual(report["counts"]["buried_track"], 1)

    def test_nested_pour_is_flagged(self):
        outer = [0, 0, "L", 2000, 0, 2000, 2000, 0, 2000, 0, 0]
        inner = [200, 200, "L", 800, 200, 800, 800, 200, 800, 200, 200]
        report = self.audit(
            [line(0, 0, 100, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0}, {"x": 100, "y": 0}],
            pours=[pour("GND", 1, outer), pour("GND", 1, inner)],
        )
        self.assertEqual(report["counts"]["nested_pour"], 1)

    def test_orphan_teardrop_is_flagged(self):
        report = self.audit(
            [line(0, 0, 100, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0}, {"x": 100, "y": 0}],
            teardrops=[{"netName": "N1", "layerId": 1, "refs": ["gone1", "gone2"],
                        "path": [0, 0, "L", 10, 0, 10, 10, 0, 0]}],
        )
        self.assertEqual(report["counts"]["orphan_teardrop"], 1)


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

    def test_no_hardcoded_install_paths_are_guessed(self):
        """Discovery must not enumerate drive letters or vendor directory names.

        The install root is chosen by the user, so a hardcoded guess finds a default
        install and silently misses every other one. The uninstall registry is the
        replacement; this test pins the absence of the guess, not the registry lookup,
        because the registry only exists on a machine that has the client installed.
        """
        source = (Path(verify_pcb.__file__)).read_text(encoding="utf-8")
        for guess in ('"D:/"', '"C:/"', '"E:/"', "/opt/lceda-pro"):
            self.assertNotIn(guess, source, f"hardcoded install root came back: {guess}")

    def test_registry_lookup_is_windows_only_and_never_raises(self):
        """It must return None rather than raise on a platform without winreg."""
        result = verify_pcb._find_cli_windows_registry()
        self.assertTrue(result is None or Path(result).exists())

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


class TestTriageDrc(unittest.TestCase):
    """Clustering a DRC report is the difference between one fix and forty."""

    def write(self, directory: Path, payload) -> Path:
        path = directory / "drc.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_reads_the_nested_report_shape_verify_pcb_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), {"ok": True, "drc": {
                "passed": False, "failedItems": 0,
                "violations": [{"rule": "Clearance", "x": 1.0, "y": 2.0}],
            }})
            violations, context = triage_drc.load_violations(path)
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0]["rule"], "Clearance")
            # `failedItems` must survive into the context: a triage that drops it hides the
            # fact that some rules never ran.
            self.assertEqual(context["failedItems"], 0)

    def test_reads_a_bare_array(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), [{"type": "SilkOverPad"}])
            violations, _ = triage_drc.load_violations(path)
            self.assertEqual(violations[0]["rule"], "SilkOverPad")

    def test_string_violations_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), {"violations": ["something at (1.5, 2.5) is wrong"]})
            violations, _ = triage_drc.load_violations(path)
            self.assertEqual(violations[0]["rule"], "UNKNOWN")
            self.assertEqual(violations[0]["x_mm"], 1.5)

    def test_coordinates_are_recovered_from_the_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), {"violations": [
                {"rule": "Clearance", "message": "gap 0.1mm at (12.34, 56.78)"}]})
            violations, _ = triage_drc.load_violations(path)
            self.assertAlmostEqual(violations[0]["x_mm"], 12.34)
            self.assertAlmostEqual(violations[0]["y_mm"], 56.78)

    def test_nearby_violations_form_a_zone_and_far_ones_stay_singletons(self):
        with tempfile.TemporaryDirectory() as tmp:
            violations = [
                {"rule": "Clearance", "x": 12.0, "y": 20.0},
                {"rule": "Clearance", "x": 12.5, "y": 20.5},
                {"rule": "Clearance", "x": 13.0, "y": 21.0},
                {"rule": "SilkOverPad", "x": 80.0, "y": 60.0},
            ]
            path = self.write(Path(tmp), {"violations": violations})
            parsed, _ = triage_drc.load_violations(path)
            report = triage_drc.cluster(parsed, grid_mm=5.0, min_zone=3)
            self.assertEqual(report["total"], 4)
            self.assertEqual(report["zone_count"], 1)
            self.assertEqual(report["zones"][0]["count"], 3)
            self.assertEqual(report["singleton_count"], 1)

    def test_unlocated_violations_are_reported_not_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(Path(tmp), {"violations": [
                {"rule": "Clearance"}, {"rule": "Clearance", "x": 1, "y": 1}]})
            parsed, _ = triage_drc.load_violations(path)
            report = triage_drc.cluster(parsed)
            self.assertEqual(report["unlocated_count"], 1)
            self.assertEqual(report["total"], 2)

    def test_breaker_trips_after_two_attempts_without_a_drop(self):
        result = triage_drc.breaker([41, 38, 38])
        self.assertTrue(result["tripped"])

    def test_breaker_stays_quiet_while_the_count_falls(self):
        self.assertFalse(triage_drc.breaker([41, 38, 30])["tripped"])
        self.assertFalse(triage_drc.breaker([41])["tripped"])

    def test_budget_exhaustion_trips_the_breaker(self):
        self.assertTrue(triage_drc.breaker([10, 9, 8], budget=3)["tripped"])

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            clean = self.write(directory, {"violations": []})
            self.assertEqual(triage_drc.main(["--input", str(clean), "--json"]),
                             triage_drc.EXIT_CLEAN)

            found = directory / "found.json"
            found.write_text(json.dumps({"violations": [{"rule": "Clearance", "x": 1, "y": 1}]}),
                             encoding="utf-8")
            self.assertEqual(triage_drc.main(["--input", str(found), "--json"]),
                             triage_drc.EXIT_FINDINGS)
            # History falls 5 -> 1 -> 1: the last two attempts did not improve, so the loop
            # must stop instead of guessing a third time.
            self.assertEqual(
                triage_drc.main(["--input", str(found), "--history", "5,1", "--json"]),
                triage_drc.EXIT_BREAKER)
            # ...but a run that is still improving keeps going.
            self.assertEqual(
                triage_drc.main(["--input", str(found), "--history", "9,7", "--json"]),
                triage_drc.EXIT_FINDINGS)
            self.assertEqual(triage_drc.main(["--input", str(directory / "nope.json")]),
                             triage_drc.EXIT_BROKEN)


class TestFabGate(unittest.TestCase):
    """A package that is from the wrong revision looks perfectly normal on its own."""

    def make_project(self, directory: Path, width_mil=2440.94, height_mil=1653.54) -> Path:
        path = directory / "Board.epcb2"
        outline = [0, 0, "L", width_mil, 0, width_mil, height_mil, 0, height_mil, 0, 0]
        build_board(
            path,
            [line(0, 0, 100, 0)],
            [("c1", {"x": 0, "y": 0, "angle": 0, "layerId": 1, "_ref": "R1"})],
            [{"x": 0, "y": 0}, {"x": 100, "y": 0}],
            vias=[via(50, 0, drill=12, diameter=24)],
        )
        with path.open("a", encoding="utf-8") as handle:
            handle.write(record("POLY", {"layerId": 11, "width": 10, "path": outline}, "outline1"))
        return path

    def make_gerber(self, directory: Path, width_mm: float, height_mm: float,
                    drill_mm: float = 0.3048, copper_files: int = 2) -> Path:
        package = directory / "gerbers"
        package.mkdir()
        # `%FSLAX45Y45*%` means 4 integer and 5 decimal digits, so one unit is 10^-5 mm.
        scale = 100000
        x = int(width_mm * scale)
        y = int(height_mm * scale)
        outline = ("%%FSLAX45Y45*%%\n%%MOMM*%%\nG04 outline*\nX0Y0D02*\n"
                   "X%dY0D01*\nX%dY%dD01*\nX0Y%dD01*\nX0Y0D01*\nM02*\n" % (x, x, y, y))
        (package / "BoardOutline.gko").write_text(outline, encoding="ascii")
        drill = ("M48\nMETRIC\nT1C%g\n%%\nT1\nX1000Y1000\nM30\n" % drill_mm)
        (package / "Board.drl").write_text(drill, encoding="ascii")
        body = "G04 copper*\n" + ("X100000Y100000D01*\n" * 200)
        for index in range(copper_files):
            (package / ("copper%d.gtl" % index)).write_text(body, encoding="ascii")
        return package

    def test_matching_package_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            project = self.make_project(directory)
            package = self.make_gerber(directory, 62.0, 42.0)
            report = fab_gate.check(project, package)
            self.assertTrue(report["passed"], report["findings"])
            self.assertEqual(report["facts"]["outline_mm"], (62.0, 42.0))

    def test_wrong_revision_is_caught_by_the_outline(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            project = self.make_project(directory)
            package = self.make_gerber(directory, 55.0, 42.0)
            report = fab_gate.check(project, package)
            self.assertFalse(report["passed"])
            self.assertTrue(any(f["check"] == "outline" for f in report["findings"]))

    def test_missing_drill_size_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            project = self.make_project(directory)
            package = self.make_gerber(directory, 62.0, 42.0, drill_mm=0.8)
            report = fab_gate.check(project, package)
            self.assertFalse(report["passed"])
            self.assertTrue(any(f["check"] == "drill" for f in report["findings"]))

    def test_outline_parser_reads_the_format_header_not_a_guess(self):
        # 4.6 format in inches: a hard-coded 1e-5 scale would report a board 25x too small.
        text = ("%FSLAX46Y46*%\n%MOIN*%\nX0Y0D02*\nX1000000Y0D01*\n"
                "X1000000Y1000000D01*\nX0Y1000000D01*\nM02*\n")
        measured = fab_gate.outline_bbox_mm(text)
        self.assertAlmostEqual(measured[0], 25.4, places=2)
        self.assertAlmostEqual(measured[1], 25.4, places=2)

    def test_missing_outline_layer_is_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            project = self.make_project(directory)
            package = self.make_gerber(directory, 62.0, 42.0)
            (package / "BoardOutline.gko").unlink()
            report = fab_gate.check(project, package)
            self.assertFalse(report["passed"])

    def test_project_folder_resolves_to_its_pcb(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "pcb").mkdir()
            self.make_project(directory / "pcb")
            entry = directory / "Board.eprj3"
            entry.write_text("{}", encoding="utf-8")
            resolved = fab_gate.resolve_pcb_source(entry)
            self.assertEqual(resolved.suffix, ".epcb2")
            self.assertEqual(resolved.parent.name, "pcb")


if __name__ == "__main__":
    unittest.main()
