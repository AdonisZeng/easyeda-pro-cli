#!/usr/bin/env python3
"""audit_epcb2.py - geometry audit for EasyEDA Pro PCB source, without opening the editor.

Official DRC answers "is this board electrically legal". It does not answer "is this board
reviewable or manufacturable": a board can pass strict DRC while carrying hundreds of
sub-millimetre fragments, right-angle stubs, traces under component bodies, traces that
terminate on the *rim* of a pad instead of its centre, and wide stubs buried inside a pour.

This script reads a `.epcb2` record stream directly and reports geometry facts. The first
five are the original core:

    non_45        segments whose angle is not 0/45/90/135/180 degrees
    long_diagonal 45-degree segments longer than a threshold (a lazy shortcut, not a corner)
    fragment      segments shorter than a threshold (drag residue)
    t_junction    points where one net branches three ways on one layer
    passthrough   traces crossing a component body centre on the component's own layer

and the rest are the checks that need pads / pours / vias resolved to real geometry:

    dangling      a trace end that reaches no same-net copper at all (dead stub)
    side_kiss     a trace end whose copper overlaps another trace but whose centreline
                  never reaches it - "the copper got there, so it must be connected"
    off_center    a trace end inside a pad / via that stops far from its centre
    duplicate     two segments with identical endpoints on the same net and layer
    via_in_pad    a via inside a small SMD passive pad (needs plugged vias to be legal)
    buried_track  a wide trace whose centreline is entirely covered by a solid pour
    nested_pour   a pour entirely contained by a larger pour of the same net and layer
    orphan_teardrop  a teardrop whose `refs` no longer resolve to a live primitive

It deliberately does NOT produce a weighted "cost score". Those numbers are not comparable
between boards - a dense board legitimately has many 45-degree corners, and weighting a
fragment at 200 and a corner at 50 is a guess dressed up as a measurement. The only honest
comparison is the same board before and after a change, which `--baseline` does.

Usage
    python scripts/audit_epcb2.py --input Board.epcb2
    python scripts/audit_epcb2.py --input Board.epcb2 --out audit.json
    python scripts/audit_epcb2.py --input after.epcb2 --baseline before.json

Exit codes
    0  no blocking findings
    1  blocking findings present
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
    * a **bottom-side** component's footprint coordinates are mirrored in **Y** before the
      component rotation is applied (measured: 274/276 trace ends land on the matching-net
      pad this way, versus 147/275 when mirroring X and 200/276 when not mirroring at all).
      `scripts/audit_epcb2.py --agreement` reports this number so a format change that
      breaks it is visible instead of silently poisoning every pad-based check.
    * a `PAD.padAngle` is the pad's own rotation; the placed rotation is
      `component.angle + padAngle` on the top side and `component.angle - padAngle` on the
      bottom side. Using the axis-aligned bounding box instead marks hundreds of pads as
      "reached off centre" on a clean board.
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


def polygon_rings(path: Any, arc_step_deg: float = 5.0) -> List[List[Tuple[float, float]]]:
    """Turn a PCB `path` into world-coordinate rings in mm.

    Two shapes occur in real files and both must be handled:

        POUR / REGION   `path` is a list of rings, each ring `[x, y, 'L', x, y, ...]`
        POLY (outline)  `path` is one flat token list, `[x, y, 'ARC', sweep, x, y, 'L', ...]`

    The tokens matter, which is why a naive `range(0, len, 2)` slice is wrong: after an
    `'ARC'` token the next three numbers are a sweep angle and an end point, so pairing them
    up as coordinates desynchronises everything that follows and the outline comes out as
    nonsense. Arcs are also tessellated rather than reduced to their end point - a rounded
    board corner that is only sampled at its endpoints shrinks the measured board.

    The first ring is the outline and any further rings are holes.
    """
    rings: List[List[Tuple[float, float]]] = []
    if not isinstance(path, list) or not path:
        return rings

    # A ring is a list whose entries are tokens; a ring *list* is a list of those.
    candidates = path if isinstance(path[0], list) else [path]
    for ring in candidates:
        if not isinstance(ring, list):
            continue
        points: List[Tuple[float, float]] = []
        index = 0
        while index < len(ring):
            token = ring[index]
            if isinstance(token, (int, float)):
                if index + 1 < len(ring) and isinstance(ring[index + 1], (int, float)):
                    points.append((mm(token), mm(ring[index + 1])))
                    index += 2
                    continue
                index += 1
                continue

            if token == "ARC" and index + 3 < len(ring):
                sweep = float(ring[index + 1])
                end_x = mm(ring[index + 2])
                end_y = mm(ring[index + 3])
                if points:
                    points.extend(_arc_points(points[-1], (end_x, end_y), sweep, arc_step_deg))
                else:
                    points.append((end_x, end_y))
                index += 4
                continue

            # 'L' is a line marker that precedes either one point or a run of them; both
            # fall through to the numeric branch on the next iteration.
            index += 1

        if len(points) >= 3:
            rings.append(points)
    return rings


def _arc_points(
    start: Tuple[float, float],
    end: Tuple[float, float],
    sweep_deg: float,
    step_deg: float,
) -> List[Tuple[float, float]]:
    """Sample an arc from `start` to `end` that turns by `sweep_deg`.

    The centre is recovered from the chord and the sweep, which is the only information the
    file carries. A zero-length chord or a zero sweep degrades to the straight end point.
    """
    chord = math.hypot(end[0] - start[0], end[1] - start[1])
    sweep = math.radians(sweep_deg)
    if chord < 1e-9 or abs(math.sin(sweep / 2.0)) < 1e-9:
        return [end]

    radius = chord / (2.0 * abs(math.sin(sweep / 2.0)))
    # Centre lies on the perpendicular bisector, at distance d from the chord midpoint.
    mid_x = (start[0] + end[0]) / 2.0
    mid_y = (start[1] + end[1]) / 2.0
    height = radius * math.cos(sweep / 2.0)
    ux = (end[0] - start[0]) / chord
    uy = (end[1] - start[1]) / chord
    normal_x, normal_y = -uy, ux
    sign = 1.0 if sweep > 0 else -1.0
    centre_x = mid_x + normal_x * height * sign
    centre_y = mid_y + normal_y * height * sign

    start_angle = math.atan2(start[1] - centre_y, start[0] - centre_x)
    steps = max(2, int(abs(sweep_deg) / max(step_deg, 0.5)))
    points: List[Tuple[float, float]] = []
    for step in range(1, steps + 1):
        angle = start_angle + sweep * step / steps
        points.append((centre_x + radius * math.cos(angle), centre_y + radius * math.sin(angle)))
    points[-1] = end
    return points


def ring_area(ring: Sequence[Tuple[float, float]]) -> float:
    """Shoelace area of one closed ring in mm^2 (sign discarded)."""
    total = 0.0
    count = len(ring)
    for index in range(count):
        x1, y1 = ring[index]
        x2, y2 = ring[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def point_in_ring(px: float, py: float, ring: Sequence[Tuple[float, float]]) -> bool:
    """Even-odd point-in-polygon test, which is also what a pour outline needs."""
    inside = False
    count = len(ring)
    for index in range(count):
        x1, y1 = ring[index]
        x2, y2 = ring[(index + 1) % count]
        if (y1 > py) != (y2 > py):
            crossing = (x2 - x1) * (py - y1) / (y2 - y1) + x1
            if px < crossing:
                inside = not inside
    return inside


def point_in_pour(px: float, py: float, pour: Dict[str, Any]) -> bool:
    """True when the point is inside the pour outline and not inside one of its holes."""
    rings = pour.get("rings") or []
    if not rings or not point_in_ring(px, py, rings[0]):
        return False
    return not any(point_in_ring(px, py, hole) for hole in rings[1:])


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
    pours: List[Dict[str, Any]] = []
    teardrops: List[Dict[str, Any]] = []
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

        elif rtype == "POUR":
            rings = polygon_rings(body.get("path"))
            xs = [p[0] for ring in rings for p in ring]
            ys = [p[1] for ring in rings for p in ring]
            pours.append({
                "id": header.get("id", ""),
                "net": body.get("netName", "") or "",
                "layer": int(body.get("layerId", 0)),
                "name": body.get("name", "") or "",
                "pour_type": str((body.get("pourType") or {}).get("pourType", "")
                                 if isinstance(body.get("pourType"), dict) else body.get("pourType") or ""),
                "rings": rings,
                "bbox": (min(xs), min(ys), max(xs), max(ys)) if xs and ys else None,
                "area_mm2": round(sum(ring_area(ring) for ring in rings), 4),
            })

        elif rtype == "TEARDROP":
            teardrops.append({
                "id": header.get("id", ""),
                "net": body.get("netName", "") or "",
                "layer": int(body.get("layerId", 0)),
                "refs": [str(r) for r in (body.get("refs") or [])],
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
        "pours": pours,
        "teardrops": teardrops,
        "pad_nets": pads_net,
        "_records": pcb_doc["records"],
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
                hole = body.get("hole") or {}
                pads[str(body.get("num", ""))] = {
                    "num": str(body.get("num", "")),
                    "x_mil": float(body.get("centerX", 0.0) or 0.0) + float(body.get("padOffsetX", 0.0) or 0.0),
                    "y_mil": float(body.get("centerY", 0.0) or 0.0) + float(body.get("padOffsetY", 0.0) or 0.0),
                    "width_mil": float((body.get("defaultPad") or {}).get("width", 0.0) or 0.0),
                    "height_mil": float((body.get("defaultPad") or {}).get("height", 0.0) or 0.0),
                    "pad_angle_deg": float(body.get("padAngle", 0.0) or 0.0),
                    "shape": str((body.get("defaultPad") or {}).get("padType", "") or "").upper(),
                    "has_hole": bool(float(hole.get("width", 0.0) or 0.0) or float(hole.get("height", 0.0) or 0.0)),
                }
        footprints[uuid] = {"name": name, "pads": pads}
    return footprints


def component_pads_mm(
    component: Dict[str, Any],
    footprint: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Place a footprint's pads on the board.

    Order of operations, measured rather than assumed:

      1. mirror the pad offset in **Y** when the component sits on the bottom side
      2. rotate by the component angle (counter-clockwise, as the API defines it)
      3. translate to the component origin
      4. place the pad's own rotation as `angle + padAngle` on top and
         `angle - padAngle` on the bottom

    This is the difference between a usable audit and a pile of false positives. On a real
    6-layer board that passes strict DRC, mirroring X instead of Y reports 124 "dangling
    stubs" that do not exist, and testing pad containment with the axis-aligned bounding
    box instead of the rotated rectangle reports 133 "off-centre" terminations on a board
    where every one of them is a normal entry. `pad_agreement()` measures the first half of
    that claim on any board, so a client update that changes the convention shows up as a
    number instead of as phantom violations.
    """
    if not footprint:
        return []

    cx = float(component.get("x", 0.0) or 0.0)
    cy = float(component.get("y", 0.0) or 0.0)
    angle_deg = float(component.get("angle", 0.0) or 0.0)
    angle = math.radians(angle_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    is_bottom = int(component.get("layerId", 1) or 1) == 2

    placed = []
    for pad in footprint["pads"].values():
        px, py = pad["x_mil"], pad["y_mil"]
        if is_bottom:
            py = -py
        rx = px * cos_a - py * sin_a
        ry = px * sin_a + py * cos_a
        pad_rotation = float(pad.get("pad_angle_deg", 0.0) or 0.0)
        pad_angle = angle_deg - pad_rotation if is_bottom else angle_deg + pad_rotation
        placed.append({
            "num": pad["num"],
            "x_mm": mm(cx + rx),
            "y_mm": mm(cy + ry),
            "width_mm": mm(pad.get("width_mil", 0.0) or 0.0),
            "height_mm": mm(pad.get("height_mil", 0.0) or 0.0),
            "angle_deg": pad_angle % 360.0,
            "shape": pad.get("shape", ""),
            "has_hole": bool(pad.get("has_hole")),
            "layer": 2 if is_bottom else 1,
        })
    return placed


def point_to_pad_distance(px: float, py: float, pad: Dict[str, Any]) -> float:
    """Distance from a point to a pad's copper, honouring the pad's own rotation.

    Returns 0 when the point is inside the pad. The rotated-rectangle test matters: a
    SOIC-8 pad is 0.28 x 1.1 mm and an axis-aligned test either misses a real entry or
    invents one depending on how the part happens to be rotated.
    """
    dx = px - pad["x_mm"]
    dy = py - pad["y_mm"]
    radians = -math.radians(pad.get("angle_deg", 0.0) or 0.0)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    local_x = abs(dx * cos_a - dy * sin_a) - pad["width_mm"] / 2.0
    local_y = abs(dx * sin_a + dy * cos_a) - pad["height_mm"] / 2.0
    if local_x <= 0.0 and local_y <= 0.0:
        return 0.0
    return math.hypot(max(0.0, local_x), max(0.0, local_y))


def point_inside_pad(px: float, py: float, pad: Dict[str, Any]) -> bool:
    """Strict containment in the pad's rotated rectangle."""
    return point_to_pad_distance(px, py, pad) == 0.0


def penetration_depth(
    point: Tuple[float, float],
    line: Dict[str, Any],
    pad: Dict[str, Any],
    step_mm: float = 0.01,
    limit_mm: float = 5.0,
) -> float:
    """How far the trace runs inside the pad, walking back from the end point.

    A trace that lands on a pad properly drives into it; one that stops at the rim touches
    the copper and turns around. The distance travelled along the trace before it leaves
    the pad is the discriminator, and unlike "distance from the pad centre" it does not
    depend on the pad's aspect ratio.
    """
    length = line["length_mm"]
    if length < 1e-9:
        return 0.0
    if point == line["start"]:
        direction = ((line["end"][0] - line["start"][0]) / length,
                     (line["end"][1] - line["start"][1]) / length)
    else:
        direction = ((line["start"][0] - line["end"][0]) / length,
                     (line["start"][1] - line["end"][1]) / length)
    travelled = 0.0
    while travelled < limit_mm:
        travelled += step_mm
        probe = (point[0] + direction[0] * travelled, point[1] + direction[1] * travelled)
        if not point_inside_pad(probe[0], probe[1], pad):
            return travelled
    return limit_mm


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


def place_all_pads(
    board: Dict[str, Any],
    footprints: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Every component pad on the board, in mm, with its net and designator attached."""
    placed: List[Dict[str, Any]] = []
    for comp_id, component in board["components"].items():
        attrs = board["attrs"].get(comp_id, {})
        footprint = footprints.get(attrs.get("Footprint", ""))
        if not footprint:
            continue
        designator = attrs.get("Designator", "") or attrs.get("Name", "")
        pads = component_pads_mm(component, footprint)
        for pad in pads:
            pad["component_id"] = comp_id
            pad["designator"] = designator
            pad["net"] = board["pad_nets"].get((comp_id, pad["num"]), "")
            pad["component_pads"] = len(pads)
            placed.append(pad)
    return placed


def pad_agreement(
    board: Dict[str, Any],
    footprints: Dict[str, Dict[str, Any]],
    tolerance_mm: float = 0.02,
) -> Dict[str, Any]:
    """How often a trace endpoint that lands on a pad lands on a *same-net* pad.

    This is the canary for the whole pad-placement convention. It has nothing to do with
    board quality: a clean board and a broken board both score 100% when the transform is
    right, and a wrong transform drags it to roughly 50-75% because every bottom-side part
    is mirrored onto the wrong pad. Run it after a client update before trusting any check
    that needs pad geometry.
    """
    pads = place_all_pads(board, footprints)
    if not pads:
        return {"hits": 0, "agree": 0, "disagree": 0, "agreement_pct": None,
                "tolerance_mm": tolerance_mm, "note": "no pads resolved"}

    agree = 0
    disagree = 0
    examples: List[Dict[str, Any]] = []
    for line in board["lines"]:
        for point in (line["start"], line["end"]):
            nearest = min(
                pads,
                key=lambda pad: math.hypot(pad["x_mm"] - point[0], pad["y_mm"] - point[1]),
            )
            distance = math.hypot(nearest["x_mm"] - point[0], nearest["y_mm"] - point[1])
            if distance > tolerance_mm:
                continue
            if nearest["net"] == line["net"]:
                agree += 1
            else:
                disagree += 1
                if len(examples) < 5:
                    examples.append({
                        "line_net": line["net"],
                        "pad": "%s.%s" % (nearest["designator"], nearest["num"]),
                        "pad_net": nearest["net"],
                    })

    hits = agree + disagree
    return {
        "hits": hits,
        "agree": agree,
        "disagree": disagree,
        "agreement_pct": round(100.0 * agree / hits, 2) if hits else None,
        "tolerance_mm": tolerance_mm,
        "examples": examples,
    }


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
    stub_mm: float = 0.5,
    rim_mm: float = 0.12,
    via_in_pad_mm: float = 1.6,
    buried_width_mm: float = 0.45,
    kiss_tol_mm: float = 0.02,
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
    all_pads = place_all_pads(board, footprints)
    pads_by_component: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for pad in all_pads:
        pads_by_component[pad["component_id"]].append(pad)

    for comp_id, component in board["components"].items():
        pads = pads_by_component.get(comp_id, [])
        if not pads:
            continue

        xs = [p["x_mm"] for p in pads]
        ys = [p["y_mm"] for p in pads]
        cx = (max(xs) + min(xs)) / 2.0
        cy = (max(ys) + min(ys)) / 2.0

        # A trace on one of this component's own nets is a connection, not a passthrough.
        own_nets = {p["net"] for p in pads}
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

    # --- endpoint connectivity: dead stubs, side kisses, off-centre stops -----------
    #
    # All three checks answer the same question - "what does this trace end actually touch?"
    # - so they share one resolver. A trace end is connected when its copper reaches
    # same-net copper: a pad, a via, another trace, or a pour. Anything less is a defect,
    # and official DRC does not report any of them because the netlist still looks right.
    pours = board["pours"]
    vias = board["vias"]
    lines_by_net_layer: Dict[Tuple[str, int], List[Dict[str, Any]]] = defaultdict(list)
    for line in lines:
        lines_by_net_layer[(line["net"], line["layer"])].append(line)
    pads_by_net: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for pad in all_pads:
        pads_by_net[pad["net"]].append(pad)
    vias_by_net: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for via in vias:
        vias_by_net[via["net"]].append(via)
    pours_by_net_layer: Dict[Tuple[str, int], List[Dict[str, Any]]] = defaultdict(list)
    for pour in pours:
        pours_by_net_layer[(pour["net"], pour["layer"])].append(pour)

    def pad_reach(point: Tuple[float, float], net: str, layer: int,
                  extra_mm: float = 0.0) -> Optional[Dict[str, Any]]:
        """Nearest same-net pad whose copper the point reaches within `extra_mm`."""
        best = None
        best_distance = float("inf")
        for pad in pads_by_net.get(net, ()):
            # A plated through-hole pad exists on every layer; an SMD pad only on its own.
            if not pad["has_hole"] and pad["layer"] != layer:
                continue
            distance = point_to_pad_distance(point[0], point[1], pad)
            if distance <= extra_mm and distance < best_distance:
                best, best_distance = pad, distance
        return best

    def via_reach(point: Tuple[float, float], net: str, extra_mm: float = 0.0) -> Optional[Dict[str, Any]]:
        for via in vias_by_net.get(net, ()):
            if math.hypot(via["xy"][0] - point[0], via["xy"][1] - point[1]) <= via["diameter_mm"] / 2.0 + extra_mm:
                return via
        return None

    def other_track_reach(line: Dict[str, Any], point: Tuple[float, float],
                          extra_mm: float = 0.0) -> Optional[Dict[str, Any]]:
        for other in lines_by_net_layer.get((line["net"], line["layer"]), ()):
            if other["id"] == line["id"]:
                continue
            distance, _t = point_to_segment(point[0], point[1], *other["start"], *other["end"])
            if distance <= other["width_mm"] / 2.0 + extra_mm:
                return other
        return None

    def pour_reach(point: Tuple[float, float], net: str, layer: int) -> Optional[Dict[str, Any]]:
        for pour in pours_by_net_layer.get((net, layer), ()):
            if point_in_pour(point[0], point[1], pour):
                return pour
        return None

    dangling: List[Dict[str, Any]] = []
    side_kisses: List[Dict[str, Any]] = []
    off_center: List[Dict[str, Any]] = []

    # Without pad geometry there is nothing to be connected to, so every endpoint would look
    # dead. A file that carries only the PCB document (no FOOTPRINT documents) is a legal
    # input - report the check as skipped instead of inventing hundreds of findings.
    pad_checks_enabled = bool(all_pads)

    for line in lines if pad_checks_enabled else ():
        half_width = line["width_mm"] / 2.0
        for end_name, point in (("start", line["start"]), ("end", line["end"])):
            # Dead stub: the copper cap does not reach any same-net copper at all.
            reaches_something = (
                pad_reach(point, line["net"], line["layer"], half_width + stub_mm) is not None
                or via_reach(point, line["net"], half_width + stub_mm) is not None
                or other_track_reach(line, point, half_width + stub_mm) is not None
                or pour_reach(point, line["net"], line["layer"]) is not None
            )
            if not reaches_something:
                dangling.append({
                    "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                    "end": end_name, "at_mm": [point[0], point[1]],
                    "length_mm": line["length_mm"], "width_mm": line["width_mm"],
                })
                continue

            # Rim stop: the end is inside a pad, but only just - the trace enters the copper
            # and stops within `rim_mm` of the edge instead of landing on the pad.
            #
            # Measured on a clean 6-layer board (428 terminations inside same-net pads):
            # median penetration is 0.55 mm, the 5th percentile is 0.15 mm. So the threshold
            # is not a matter of taste - anything shallower than 0.15 mm is in the bottom 5%
            # of legitimate entries, which makes it worth a human look and not worth a gate.
            # A centre-offset rule (the obvious alternative) was tried and rejected: a SOIC
            # pad is 0.28 x 1.1 mm, so a perfectly normal entry near one end is 0.55 mm from
            # the centre and gets flagged. That version reported 172 findings here.
            landed_pad = pad_reach(point, line["net"], line["layer"], 0.0)
            if landed_pad is not None:
                penetration = penetration_depth(point, line, landed_pad)
                if penetration < rim_mm:
                    off_center.append({
                        "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                        "end": end_name, "at_mm": [point[0], point[1]],
                        "kind": "pad", "target": "%s.%s" % (landed_pad["designator"], landed_pad["num"]),
                        "penetration_mm": round(penetration, 4),
                    })
                continue
            # Vias are deliberately not checked here. A via is a plated barrel with an
            # annular ring, so a trace that enters it anywhere in the ring is a full
            # electrical and mechanical connection - there is no "wrong part of the via" the
            # way there is a wrong part of a rectangular SMD pad. Flagging them produced 16
            # findings on a board that passes strict DRC, all of them normal routing.
            if via_reach(point, line["net"], 0.0) is not None:
                continue

            # Side kiss: the centreline stops short of the other trace's centreline, so the
            # copper only overlaps because of the two widths. The netlist says connected;
            # one drag of either segment breaks it, and the joint is unreadable.
            #
            # Two exclusions keep this from becoming noise, and both were measured rather
            # than guessed. A corner join - two segments meeting end to end - lands at
            # projection t ~ 0 or ~ 1 on the neighbour and is a legitimate corner, so only
            # a mid-segment (t in 0.05..0.95) side approach counts. And an end that already
            # reaches a same-net pour is connected regardless of which trace it grazes.
            if pour_reach(point, line["net"], line["layer"]) is not None:
                continue
            for other in lines_by_net_layer.get((line["net"], line["layer"]), ()):
                if other["id"] == line["id"]:
                    continue
                distance, t = point_to_segment(point[0], point[1], *other["start"], *other["end"])
                if not (0.05 < t < 0.95):
                    continue
                other_half = other["width_mm"] / 2.0
                if other_half + kiss_tol_mm < distance <= other_half + half_width + kiss_tol_mm:
                    side_kisses.append({
                        "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                        "end": end_name, "at_mm": [point[0], point[1]],
                        "centreline_gap_mm": round(distance, 4),
                        "against_line": other["id"],
                    })
                    break

    # --- duplicate segments: same endpoints, same net, same layer ------------------
    duplicates: List[Dict[str, Any]] = []
    seen_tracks: Dict[Tuple[Any, ...], str] = {}
    for line in lines:
        if line["length_mm"] < 1e-6:
            continue
        first = (round(line["start"][0], 3), round(line["start"][1], 3))
        second = (round(line["end"][0], 3), round(line["end"][1], 3))
        key = (line["net"], line["layer"], min(first, second), max(first, second))
        if key in seen_tracks:
            duplicates.append({
                "line": line["id"], "duplicate_of": seen_tracks[key], "net": line["net"],
                "layer": layer_name(line["layer"]), "at_mm": [line["start"][0], line["start"][1]],
                "length_mm": line["length_mm"],
            })
        else:
            seen_tracks[key] = line["id"]

    # --- via in a small SMD passive pad (DFM) --------------------------------------
    # Restricted to two-pad passives: a via inside a QFN thermal pad or a BGA pad is a
    # design decision that needs plugged vias, but it is not the "0402 with a hole through
    # it" defect this check exists for, and flagging those buries the signal.
    via_in_pad: List[Dict[str, Any]] = []
    for via in vias if pad_checks_enabled else ():
        for pad in pads_by_net.get(via["net"], ()):
            if pad["has_hole"] or pad["component_pads"] != 2:
                continue
            if max(pad["width_mm"], pad["height_mm"]) > via_in_pad_mm:
                continue
            if point_to_pad_distance(via["xy"][0], via["xy"][1], pad) == 0.0:
                via_in_pad.append({
                    "via": via["id"], "net": via["net"],
                    "pad": "%s.%s" % (pad["designator"], pad["num"]),
                    "at_mm": [via["xy"][0], via["xy"][1]],
                    "pad_size_mm": [round(pad["width_mm"], 2), round(pad["height_mm"], 2)],
                })

    # --- wide traces buried inside a solid pour ------------------------------------
    # A wide trace inside its own pour is only redundant when the pour already carries the
    # connection. A segment whose end lands on a via or a pad is a real neck between copper
    # shapes and must stay, so those are excluded rather than reported.
    buried_tracks: List[Dict[str, Any]] = []
    for line in lines if pad_checks_enabled else ():
        if line["width_mm"] < buried_width_mm:
            continue
        if (pad_reach(line["start"], line["net"], line["layer"], 0.05) is not None
                or pad_reach(line["end"], line["net"], line["layer"], 0.05) is not None
                or via_reach(line["start"], line["net"], 0.05) is not None
                or via_reach(line["end"], line["net"], 0.05) is not None):
            continue
        if (pour_reach(line["start"], line["net"], line["layer"]) is not None
                and pour_reach(line["end"], line["net"], line["layer"]) is not None):
            buried_tracks.append({
                "line": line["id"], "net": line["net"], "layer": layer_name(line["layer"]),
                "width_mm": line["width_mm"], "length_mm": line["length_mm"],
                "at_mm": [line["start"][0], line["start"][1]],
            })

    # --- nested duplicate pours -----------------------------------------------------
    nested_pours: List[Dict[str, Any]] = []
    for index, inner in enumerate(pours):
        if inner["bbox"] is None:
            continue
        for other_index, outer in enumerate(pours):
            if index == other_index or outer["bbox"] is None:
                continue
            if inner["net"] != outer["net"] or inner["layer"] != outer["layer"]:
                continue
            if outer["area_mm2"] <= inner["area_mm2"]:
                continue
            if (outer["bbox"][0] <= inner["bbox"][0] + 0.05
                    and outer["bbox"][1] <= inner["bbox"][1] + 0.05
                    and outer["bbox"][2] >= inner["bbox"][2] - 0.05
                    and outer["bbox"][3] >= inner["bbox"][3] - 0.05):
                nested_pours.append({
                    "pour": inner["id"], "contained_by": outer["id"],
                    "net": inner["net"], "layer": layer_name(inner["layer"]),
                    "area_mm2": inner["area_mm2"], "container_area_mm2": outer["area_mm2"],
                })
                break

    # --- teardrops whose refs no longer resolve -------------------------------------
    live_ids = {record_id for record_id in
                (header.get("id") for header, _body in board["_records"]) if record_id}
    component_ids = set(board["components"])
    orphan_teardrops: List[Dict[str, Any]] = []
    for teardrop in board["teardrops"]:
        unresolved = []
        for reference in teardrop["refs"]:
            if reference in live_ids:
                continue
            # A pad id is `<component id><local id>`, so a composite ref is live when its
            # owning component is.
            if any(reference.startswith(component) and len(reference) > len(component)
                   for component in component_ids):
                continue
            unresolved.append(reference)
        if unresolved:
            orphan_teardrops.append({
                "teardrop": teardrop["id"], "net": teardrop["net"],
                "layer": layer_name(teardrop["layer"]), "unresolved_refs": unresolved,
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

    findings = {
        "non_45": non_45,
        "long_diagonal": long_diagonals,
        "fragment": fragments,
        "t_junction": t_junctions,
        "passthrough": passthroughs,
        "dangling": dangling,
        "side_kiss": side_kisses,
        "off_center": off_center,
        "duplicate": duplicates,
        "via_in_pad": via_in_pad,
        "buried_track": buried_tracks,
        "nested_pour": nested_pours,
        "orphan_teardrop": orphan_teardrops,
    }
    counts = {
        "non_45": len(non_45),
        "long_diagonal": len(long_diagonals),
        "fragment": len(fragments),
        "t_junction": len(t_junctions),
        "passthrough": len(passthroughs),
        "passthrough_violation": sum(1 for p in passthroughs if p["severity"] == "violation"),
        "passthrough_advisory": sum(1 for p in passthroughs if p["severity"] == "advisory"),
        "dangling": len(dangling),
        "side_kiss": len(side_kisses),
        "off_center": len(off_center),
        "duplicate": len(duplicates),
        "via_in_pad": len(via_in_pad),
        "buried_track": len(buried_tracks),
        "nested_pour": len(nested_pours),
        "orphan_teardrop": len(orphan_teardrops),
    }
    return {
        "summary": {
            "lines": len(lines),
            "vias": len(vias),
            "components": len(board["components"]),
            "pads": len(all_pads),
            "pours": len(pours),
            "teardrops": len(board["teardrops"]),
            "pad_checks_enabled": pad_checks_enabled,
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
        "findings": findings,
        "counts": counts,
        "thresholds": {
            "angle_tolerance_deg": angle_tol_deg,
            "long_diagonal_mm": long_diagonal_mm,
            "fragment_mm": fragment_mm,
            "passthrough_mm": passthrough_mm,
            "stub_mm": stub_mm,
            "rim_mm": rim_mm,
            "via_in_pad_mm": via_in_pad_mm,
            "buried_width_mm": buried_width_mm,
            "kiss_tol_mm": kiss_tol_mm,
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
    parser.add_argument("--stub-mm", type=float, default=0.5,
                        help="how far past the copper cap a trace end may stop and still count as connected")
    parser.add_argument("--rim-mm", type=float, default=0.12,
                        help="how far a trace must run into a pad to count as landed, not a rim stop")
    parser.add_argument("--buried-width-mm", type=float, default=0.45)
    parser.add_argument("--agreement", action="store_true",
                        help="also report trace-end-to-pad net agreement (pad transform canary)")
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
    if args.agreement:
        report["pad_agreement"] = pad_agreement(board, footprints)

    if args.baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8-sig"))
        report["baseline_diff"] = diff_against(baseline, report)

    counts = report["counts"]
    summary = ("%s: lines=%d vias=%d comps=%d pads=%d pours=%d | non45=%d longDiag=%d "
               "fragment=%d tJunction=%d passthrough=%d(v%d/a%d)") % (
        args.input.name,
        report["summary"]["lines"], report["summary"]["vias"], report["summary"]["components"],
        report["summary"]["pads"], report["summary"]["pours"],
        counts["non_45"], counts["long_diagonal"], counts["fragment"],
        counts["t_junction"], counts["passthrough"],
        counts["passthrough_violation"], counts["passthrough_advisory"],
    )
    summary += (" | dangling=%d kiss=%d offCenter=%d dup=%d viaInPad=%d buried=%d "
                "nestedPour=%d orphanTear=%d") % (
        counts["dangling"], counts["side_kiss"], counts["off_center"], counts["duplicate"],
        counts["via_in_pad"], counts["buried_track"], counts["nested_pour"],
        counts["orphan_teardrop"],
    )
    agreement = report.get("pad_agreement")
    if agreement and agreement.get("agreement_pct") is not None:
        summary += " | padAgreement=%.1f%%(%d/%d)" % (
            agreement["agreement_pct"], agreement["agree"], agreement["hits"])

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

    # What blocks, and why the rest does not:
    #
    #   blocking   non-45, long diagonal, fragment, T junction, a 2-pad body crossed by a
    #              trace, dead stubs, orphan teardrops, nested pours. Every one of these is
    #              unambiguously wrong or unambiguously leftover, and official DRC reports
    #              none of them.
    #   advisory   side kisses, rim stops, via-in-pad, buried tracks. Each depends on context
    #              the file cannot supply: a connector entry near a pad end is correct, a
    #              via in a pad is legal when the process plugs vias (free resin plugging at
    #              6 layers and up on JLCPCB), and a wide neck inside its own pour can be
    #              deliberate. Reporting them is useful; failing a build over them is not.
    #
    # The counts that matter are printed either way, so a human sees them without the tool
    # pretending to know the manufacturing process.
    blocking = (
        counts["non_45"] + counts["long_diagonal"] + counts["fragment"]
        + counts["t_junction"] + counts["passthrough_violation"]
        + counts["dangling"] + counts["orphan_teardrop"] + counts["nested_pour"]
    )
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
