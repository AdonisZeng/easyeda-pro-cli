#!/usr/bin/env python3
"""audit_epcb2.py - geometry audit for EasyEDA Pro PCB source, without opening the editor.

Official DRC answers "is this board electrically legal". It does not answer "is this board
reviewable or manufacturable": a board can pass strict DRC while carrying hundreds of
sub-millimetre fragments, right-angle stubs and traces running under component bodies.

This script reads a `.epcb2` record stream directly and reports five geometry facts:

    non_45        segments whose angle is not 0/45/90/135/180 degrees
    long_diagonal 45-degree segments longer than a threshold (a lazy shortcut, not a corner)
    fragment      segments shorter than a threshold (drag residue)
    t_junction    points where one net branches three ways on one layer
    passthrough   traces crossing a component body centre on the component's own layer

It deliberately does NOT produce a weighted "cost score". Those numbers are not comparable
between boards - a dense board legitimately has many 45-degree corners - so the only honest
comparison is the same board before and after a change, which `--baseline` does.

Usage
    python scripts/audit_epcb2.py --input Board.epcb2
    python scripts/audit_epcb2.py --input Board.epcb2 --out audit.json
    python scripts/audit_epcb2.py --input after.epcb2 --baseline before.json

Exit codes
    0  no findings
    1  findings present
    2  the file could not be read

Format facts this relies on (verified on client 4.1.123 / 4.1.128 files):
    * one JSON record per line as `{header}||{body}|`, LF terminated
    * a file holds several DOCHEAD documents (PCB, FOOTPRINT, SYMBOL, DEVICE); records
      belong to the document opened by the most recent DOCHEAD
    * the record stream is an append-only log, NOT a current-state snapshot: the same
      (type, id) can appear many times and the one with the highest `ticket` wins; a
      deletion is a record whose body is the empty string, or a `DELETE_DOC` marker.
      Counting raw lines therefore over-reports every edited or deleted primitive.
    * PCB coordinates, widths and drill sizes are in mil (1 mil = 0.0254 mm)
    * `COMPONENT.attrs` carries Name / Device but NOT Designator; the designator is a
      separate ATTR record with parentId = the component id
    * pad geometry lives in the FOOTPRINT document, referenced by the component's
      `Footprint` ATTR, and is relative to the component origin
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

MIL_TO_MM = 0.0254

# Angles a hand-routed or well-auto-routed board should consist of. 45-degree chamfers are
# legitimate; a 45-degree segment that runs for millimetres is a shortcut that dodges the
# orthogonal channel structure, so it is counted separately.
STANDARD_ANGLES = (0.0, 45.0, 90.0, 135.0, 180.0)

# Layers that carry copper traces. Inner layers are SIGNAL type with names Inner1..Inner4;
# the outline (11), mechanical (14) and silkscreen layers are not routing.
OUTLINE_LAYER_ID = 11


def mm(value: Any) -> float:
    return round(float(value) * MIL_TO_MM, 4)


def parse_records(path: Path) -> Tuple[List[Dict[str, Any]], int]:
    """Split the record stream into documents. Returns (documents, bad_line_count).

    Documents are returned with their records already collapsed to current state, so a
    caller never has to think about the log. See `collapse_log`.
    """
    documents: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    bad = 0

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            header_text, sep, rest = raw.partition("||")
            if not sep:
                bad += 1
                continue
            body_text = rest[:-1] if rest.endswith("|") else rest
            try:
                header = json.loads(header_text)
                body = json.loads(body_text) if body_text else {}
            except json.JSONDecodeError:
                bad += 1
                continue

            if header.get("type") == "DOCHEAD":
                current = {"head": body, "records": []}
                documents.append(current)
                continue
            if current is not None:
                current["records"].append((header, body))

    for document in documents:
        document["raw_record_count"] = len(document["records"])
        document["records"] = collapse_log(document["records"])

    return documents, bad


def collapse_log(records: Sequence[Tuple[Dict[str, Any], Any]]) -> List[Tuple[Dict[str, Any], Any]]:
    """Fold the append-only record log down to its current state.

    The format is a log, not a snapshot: an edit appends a new record with the same
    (type, id) and a higher `ticket`, and a delete appends the same key with an empty
    body. Summing lines therefore double-counts every primitive that was ever edited and
    resurrects every primitive that was ever deleted - on a board with a long edit history
    that is most of them.

    Rules applied, per the shipped `easyeda-format.md`:
      * same (type, id): keep the record with the highest `ticket`
      * body is the empty string or `{}`: the primitive was deleted, drop it
      * `DELETE_DOC` marks a whole document as deleted; the caller sees it as a header only
    """
    best: Dict[Tuple[str, str], Tuple[int, Dict[str, Any], Any]] = {}
    ordered: List[Tuple[str, str]] = []
    doc_deleted = False
    anonymous = 0

    for header, body in records:
        rtype = header.get("type")
        if rtype == "DELETE_DOC":
            doc_deleted = True
            continue

        record_id = header.get("id")
        if record_id is None or record_id == "":
            # No id means no identity to merge on. Treating every id-less record as the
            # same key would silently collapse unrelated records into one.
            anonymous += 1
            key = (str(rtype), "\x00anon-%d" % anonymous)
        else:
            key = (str(rtype), str(record_id))
        ticket = int(header.get("ticket", 0) or 0)
        if key not in best:
            ordered.append(key)
            best[key] = (ticket, header, body)
        elif ticket >= best[key][0]:
            best[key] = (ticket, header, body)

    if doc_deleted:
        return []

    collapsed = []
    for key in ordered:
        _ticket, header, body = best[key]
        if body == "" or body == {}:
            continue  # deletion tombstone
        collapsed.append((header, body))
    return collapsed


def pick_pcb_document(documents: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The PCB document is the one whose DOCHEAD says docType == PCB."""
    for doc in documents:
        if doc["head"].get("docType") == "PCB":
            return doc
    return None


def collect_board(pcb_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten the PCB document into the handful of collections the checks need."""
    layers: Dict[int, Dict[str, Any]] = {}
    components: Dict[str, Dict[str, Any]] = {}
    attrs_by_parent: Dict[str, Dict[str, str]] = defaultdict(dict)
    lines: List[Dict[str, Any]] = []
    vias: List[Dict[str, Any]] = []
    pads_net: Dict[Tuple[str, str], str] = {}

    for header, body in pcb_doc["records"]:
        rtype = header.get("type")

        if rtype == "LAYER":
            if body.get("use"):
                layers[int(body.get("layerId", 0))] = {
                    "id": int(body.get("layerId", 0)),
                    "type": body.get("layerType", ""),
                    "name": body.get("layerName", ""),
                }

        elif rtype == "COMPONENT":
            components[header.get("id", "")] = body

        elif rtype == "ATTR":
            parent = body.get("parentId")
            if parent and body.get("key"):
                attrs_by_parent[parent][str(body["key"])] = body.get("value")

        elif rtype == "LINE":
            start = (mm(body.get("startX", 0.0)), mm(body.get("startY", 0.0)))
            end = (mm(body.get("endX", 0.0)), mm(body.get("endY", 0.0)))
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            angle = math.degrees(math.atan2(dy, dx)) % 180.0
            lines.append({
                "id": header.get("id", ""),
                "net": body.get("netName", "") or "",
                "layer": int(body.get("layerId", 0)),
                "start": start,
                "end": end,
                "length_mm": round(length, 4),
                "angle_deg": round(angle, 3),
                "width_mm": mm(body.get("width", 0.0)),
            })

        elif rtype == "VIA":
            vias.append({
                "id": header.get("id", ""),
                "net": body.get("netName", "") or "",
                "xy": (mm(body.get("centerX", 0.0)), mm(body.get("centerY", 0.0))),
                "drill_mm": mm(body.get("holeDiameter", 0.0)),
                "diameter_mm": mm(body.get("viaDiameter", 0.0)),
            })

        elif rtype == "PAD_NET":
            # header.id is a JSON array: ["PAD_NET", componentId, padNumber, padId]
            try:
                parts = json.loads(header.get("id", "[]"))
                if isinstance(parts, list) and len(parts) >= 3:
                    pads_net[(str(parts[1]), str(parts[2]))] = body.get("padNet") or ""
            except (json.JSONDecodeError, TypeError):
                pass

    return {
        "layers": layers,
        "components": components,
        "attrs": attrs_by_parent,
        "lines": lines,
        "vias": vias,
        "pad_nets": pads_net,
    }


def collect_footprints(documents: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Footprint uuid -> {name, pads} with pad offsets in mil, relative to the origin."""
    footprints: Dict[str, Dict[str, Any]] = {}
    for doc in documents:
        if doc["head"].get("docType") != "FOOTPRINT":
            continue
        uuid = doc["head"].get("uuid")
        if not uuid:
            continue
        name = ""
        pads: Dict[str, Dict[str, Any]] = {}
        for header, body in doc["records"]:
            rtype = header.get("type")
            if rtype == "ATTR" and body.get("key") == "Name" and not body.get("parentId"):
                name = str(body.get("value") or "")
            elif rtype == "PAD":
                pads[str(body.get("num", ""))] = {
                    "num": str(body.get("num", "")),
                    "x_mil": float(body.get("centerX", 0.0) or 0.0) + float(body.get("padOffsetX", 0.0) or 0.0),
                    "y_mil": float(body.get("centerY", 0.0) or 0.0) + float(body.get("padOffsetY", 0.0) or 0.0),
                    "width_mil": float((body.get("defaultPad") or {}).get("width", 0.0) or 0.0),
                    "height_mil": float((body.get("defaultPad") or {}).get("height", 0.0) or 0.0),
                }
        footprints[uuid] = {"name": name, "pads": pads}
    return footprints


def component_pads_mm(
    component: Dict[str, Any],
    footprint: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Place a footprint's pads on the board.

    Rotation is the component angle in degrees, applied to the pad offset, then translated
    by the component origin. Bottom-side components are mirrored in X on placement; the pad
    coordinates already carry the sign, so no extra flip is applied here. This reproduces
    line endpoints landing on pads to well under 0.15 mm on real boards - see PLAYBOOK.md
    for the measurement, and treat a sudden collapse of that agreement as a format change.
    """
    if not footprint:
        return []

    cx = float(component.get("x", 0.0) or 0.0)
    cy = float(component.get("y", 0.0) or 0.0)
    angle = math.radians(float(component.get("angle", 0.0) or 0.0))
    cos_a, sin_a = math.cos(angle), math.sin(angle)

    placed = []
    for pad in footprint["pads"].values():
        px, py = pad["x_mil"], pad["y_mil"]
        rx = px * cos_a - py * sin_a
        ry = px * sin_a + py * cos_a
        placed.append({
            "num": pad["num"],
            "x_mm": mm(cx + rx),
            "y_mm": mm(cy + ry),
            "width_mm": mm(pad["width_mil"]),
            "height_mm": mm(pad["height_mil"]),
        })
    return placed


def point_to_segment(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> Tuple[float, float]:
    """Distance from a point to a segment, plus the projection ratio t in [0, 1]."""
    dx, dy = x2 - x1, y2 - y1
    len_sq = dx * dx + dy * dy
    if len_sq < 1e-12:
        return math.hypot(px - x1, py - y1), 0.0
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)), t


def turn_angle(v1: Tuple[float, float], v2: Tuple[float, float]) -> float:
    m1, m2 = math.hypot(*v1), math.hypot(*v2)
    if m1 < 1e-9 or m2 < 1e-9:
        return 0.0
    cos_v = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (m1 * m2)))
    return math.degrees(math.acos(cos_v))


def audit(
    board: Dict[str, Any],
    footprints: Dict[str, Dict[str, Any]],
    angle_tol_deg: float = 1.0,
    long_diagonal_mm: float = 3.0,
    fragment_mm: float = 0.5,
    passthrough_mm: float = 0.35,
) -> Dict[str, Any]:
    lines = board["lines"]
    layers = board["layers"]

    def layer_name(layer_id: int) -> str:
        return layers.get(layer_id, {}).get("name") or "Layer_%d" % layer_id

    # --- angle, long diagonal, fragment --------------------------------------
    non_45: List[Dict[str, Any]] = []
    long_diagonals: List[Dict[str, Any]] = []
    fragments: List[Dict[str, Any]] = []

    for line in lines:
        angle = line["angle_deg"]
        on_standard = any(abs(angle - target) <= angle_tol_deg for target in STANDARD_ANGLES)
        if not on_standard:
            non_45.append({
                "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                "angle_deg": angle, "length_mm": line["length_mm"],
                "at_mm": list(line["start"]),
            })
        elif abs(angle - 45.0) <= angle_tol_deg and line["length_mm"] > long_diagonal_mm:
            long_diagonals.append({
                "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                "angle_deg": angle, "length_mm": line["length_mm"], "at_mm": list(line["start"]),
            })

        if line["length_mm"] < fragment_mm:
            fragments.append({
                "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                "length_mm": line["length_mm"], "at_mm": list(line["start"]),
            })

    # --- T junctions: one net, one layer, three or more segments at a point ---
    adjacency: Dict[Tuple[str, int], Dict[Tuple[float, float], int]] = defaultdict(lambda: defaultdict(int))
    for line in lines:
        if line["length_mm"] < 1e-6:
            continue
        key = (line["net"], line["layer"])
        adjacency[key][line["start"]] += 1
        adjacency[key][line["end"]] += 1

    t_junctions: List[Dict[str, Any]] = []
    for (net, layer_id), points in adjacency.items():
        for point, degree in points.items():
            if degree >= 3:
                t_junctions.append({
                    "net": net, "layer": layer_name(layer_id),
                    "at_mm": [point[0], point[1]], "degree": degree,
                })

    # --- traces crossing a component body on the component's own layer --------
    # Deliberately narrow: a trace counts only when it passes through the *middle* of the
    # part (within `passthrough_mm` of the body centre, and not merely clipping an end).
    # A rectangle-crossing test was tried first and flagged 21 spots on a board that passes
    # strict DRC and is in production - traces legitimately pass beside connectors, and
    # under the elevated body of a large diode. Narrow and quiet beats broad and ignored.
    passthroughs: List[Dict[str, Any]] = []
    seen: set = set()
    for comp_id, component in board["components"].items():
        footprint_uuid = board["attrs"].get(comp_id, {}).get("Footprint")
        footprint = footprints.get(footprint_uuid) if footprint_uuid else None
        pads = component_pads_mm(component, footprint)
        if not pads:
            continue

        xs = [p["x_mm"] for p in pads]
        ys = [p["y_mm"] for p in pads]
        cx = (max(xs) + min(xs)) / 2.0
        cy = (max(ys) + min(ys)) / 2.0

        # A trace on one of this component's own nets is a connection, not a passthrough.
        own_nets = {board["pad_nets"].get((comp_id, p["num"]), "") for p in pads}
        own_nets.discard("")

        comp_layer = int(component.get("layerId", 1) or 1)
        designator = board["attrs"].get(comp_id, {}).get("Designator", "")

        for line in lines:
            if line["layer"] != comp_layer or line["length_mm"] < 0.8:
                continue
            if line["net"] and line["net"] in own_nets:
                continue
            dist, t = point_to_segment(cx, cy, *line["start"], *line["end"])
            if dist > passthrough_mm or not (0.15 < t < 0.85):
                continue
            key = (comp_id, line["id"])
            if key in seen:
                continue
            seen.add(key)
            # A two-pad part is the case the rule is about: a trace through the gap between
            # a resistor's pads shorts past it and makes rework impossible. A connector or
            # a large IC has open space between its pins where a trace is normal, so those
            # are advisory only.
            severity = "violation" if len(pads) == 2 else "advisory"
            passthroughs.append({
                "component": designator or board["attrs"].get(comp_id, {}).get("Name", comp_id),
                "component_id": comp_id,
                "pads": len(pads),
                "severity": severity,
                "layer": layer_name(comp_layer),
                "line": line["id"],
                "net": line["net"],
                "center_distance_mm": round(dist, 3),
            })

    # --- net coverage facts worth reporting even when nothing is wrong -------
    gnd_nets = {"GND", "AGND", "PGND", "DGND", "SGND"}
    non_gnd_vias = [v for v in board["vias"] if v["net"].upper() not in gnd_nets]
    gnd_vias = [v for v in board["vias"] if v["net"].upper() in gnd_nets]
    return_vias_within_1mm = 0
    if gnd_vias:
        for via in non_gnd_vias:
            nearest = min(math.hypot(via["xy"][0] - g["xy"][0], via["xy"][1] - g["xy"][1])
                          for g in gnd_vias)
            if nearest <= 1.0:
                return_vias_within_1mm += 1

    return {
        "summary": {
            "lines": len(lines),
            "vias": len(board["vias"]),
            "components": len(board["components"]),
            "total_length_mm": round(sum(l["length_mm"] for l in lines), 2),
            "layer_usage": {
                layer_name(layer_id): {
                    "count": sum(1 for l in lines if l["layer"] == layer_id),
                    "length_mm": round(sum(l["length_mm"] for l in lines if l["layer"] == layer_id), 2),
                }
                for layer_id in sorted({l["layer"] for l in lines})
            },
            "return_via_within_1mm": return_vias_within_1mm,
            "non_gnd_vias": len(non_gnd_vias),
        },
        "findings": {
            "non_45": non_45,
            "long_diagonal": long_diagonals,
            "fragment": fragments,
            "t_junction": t_junctions,
            "passthrough": passthroughs,
        },
        "counts": {
            "non_45": len(non_45),
            "long_diagonal": len(long_diagonals),
            "fragment": len(fragments),
            "t_junction": len(t_junctions),
            "passthrough": len(passthroughs),
            "passthrough_violation": sum(1 for p in passthroughs if p["severity"] == "violation"),
            "passthrough_advisory": sum(1 for p in passthroughs if p["severity"] == "advisory"),
        },
        "thresholds": {
            "angle_tolerance_deg": angle_tol_deg,
            "long_diagonal_mm": long_diagonal_mm,
            "fragment_mm": fragment_mm,
            "passthrough_mm": passthrough_mm,
        },
    }


def diff_against(baseline: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two audits of the same board. Absolute counts are only meaningful as a delta."""
    before = baseline.get("counts", {})
    after = current.get("counts", {})
    return {
        "baseline": {
            "source": baseline.get("source"),
            "counts": before,
            "total_length_mm": baseline.get("summary", {}).get("total_length_mm"),
        },
        "current": {
            "source": current.get("source"),
            "counts": after,
            "total_length_mm": current.get("summary", {}).get("total_length_mm"),
        },
        "delta": {key: after.get(key, 0) - before.get(key, 0) for key in sorted(set(before) | set(after))},
        "regressed": sorted(k for k in after if after.get(k, 0) > before.get(k, 0)),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Geometry audit for an EasyEDA Pro .epcb2 file (no editor needed)."
    )
    parser.add_argument("--input", required=True, type=Path, help="PCB source file (.epcb2)")
    parser.add_argument("--out", default=None, type=Path, help="write the JSON report here")
    parser.add_argument("--baseline", default=None, type=Path,
                        help="a previous audit JSON to diff against (same board only)")
    parser.add_argument("--long-diagonal-mm", type=float, default=3.0)
    parser.add_argument("--fragment-mm", type=float, default=0.5)
    parser.add_argument("--passthrough-mm", type=float, default=0.35)
    parser.add_argument("--angle-tol", type=float, default=1.0)
    parser.add_argument("--quiet", action="store_true", help="print the one-line summary only")
    args = parser.parse_args(argv)

    if not args.input.exists():
        print("error: no such file: %s" % args.input, file=sys.stderr)
        return 2

    documents, bad_lines = parse_records(args.input)
    pcb_doc = pick_pcb_document(documents)
    if pcb_doc is None:
        print("error: no DOCHEAD with docType=PCB in %s (this is not a PCB source file)" % args.input,
              file=sys.stderr)
        return 2

    board = collect_board(pcb_doc)
    footprints = collect_footprints(documents)

    report = audit(
        board,
        footprints,
        angle_tol_deg=args.angle_tol,
        long_diagonal_mm=args.long_diagonal_mm,
        fragment_mm=args.fragment_mm,
        passthrough_mm=args.passthrough_mm,
    )
    report["source"] = args.input.name
    report["pcb_uuid"] = pcb_doc["head"].get("uuid")
    report["parse"] = {
        "documents": len(documents),
        "footprints": len(footprints),
        "bad_lines": bad_lines,
        "raw_records_in_pcb": pcb_doc.get("raw_record_count"),
        "live_records_in_pcb": len(pcb_doc["records"]),
    }

    if args.baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8-sig"))
        report["baseline_diff"] = diff_against(baseline, report)

    counts = report["counts"]
    summary = ("%s: lines=%d vias=%d comps=%d | non45=%d longDiag=%d fragment=%d "
               "tJunction=%d passthrough=%d(v%d/a%d)") % (
        args.input.name,
        report["summary"]["lines"], report["summary"]["vias"], report["summary"]["components"],
        counts["non_45"], counts["long_diagonal"], counts["fragment"],
        counts["t_junction"], counts["passthrough"],
        counts["passthrough_violation"], counts["passthrough_advisory"],
    )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(summary)
        print("wrote %s" % args.out)
    elif args.quiet:
        print(summary)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.baseline and report["baseline_diff"]["regressed"]:
        print("REGRESSED: %s" % ", ".join(report["baseline_diff"]["regressed"]), file=sys.stderr)

    # Advisory passthroughs alone do not fail the audit; a 2-pad body crossed by a trace does.
    blocking = (counts["non_45"] + counts["long_diagonal"] + counts["fragment"]
                + counts["t_junction"] + counts["passthrough_violation"])
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
