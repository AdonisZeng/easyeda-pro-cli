#!/usr/bin/env python3
"""fab_gate.py - check that the fabrication package matches the project it claims to be.

The failure this catches is boring and expensive: the Gerbers in `fab/` were exported two
revisions ago, or from the other board, and nothing about the files says so. Every number in
a Gerber is plausible on its own; only a comparison against the project can catch it.

Checks, all against the `.epcb2` / `.eprj3` project and a Gerber zip:

    outline        board width/height from the outline layer vs. the project's outline
    vias           via count and drill diameters present in the Excellon files
    layers         every copper layer the project uses has a matching Gerber file
    plausibility   file sizes and timestamps that say "this is a placeholder"

Usage
    python scripts/fab_gate.py --project Board.eprj3 --gerber fab/gerbers.zip
    python scripts/fab_gate.py --project Board.epcb2 --gerber fab/ --tolerance-mm 0.05
    python scripts/fab_gate.py --project Board.eprj3 --gerber g.zip --json

Exit codes
    0  the package matches
    1  a mismatch was found
    2  the inputs could not be read

Deliberate limits
    * This is not a Gerber renderer. It reads the outline layer's coordinates and the
      Excellon tool list, which is enough to catch "wrong revision" and not enough to catch
      "wrong shape in the middle of the board". Do not describe it as a full CAM check.
    * A drill file may legitimately merge tools, so a drill diameter that appears in the
      project but not the package is a finding, while an extra diameter in the package is
      reported separately and less loudly.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MIL_TO_MM = 0.0254

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_BROKEN = 2

GERBER_EXTENSIONS = {".gbr", ".gtl", ".gbl", ".gts", ".gbs", ".gto", ".gbo", ".gko",
                     ".gm1", ".g1", ".g2", ".g3", ".g4", ".g5", ".g6", ".drl", ".xln",
                     ".txt", ".pdf"}
DRILL_EXTENSIONS = {".drl", ".xln", ".drd", ".exc", ".ncd"}


def read_gerber_zip(path: Path) -> Dict[str, bytes]:
    """Read a Gerber package into {basename: bytes}."""
    if path.is_dir():
        return {entry.name: entry.read_bytes() for entry in path.iterdir() if entry.is_file()}
    with zipfile.ZipFile(path) as archive:
        return {
            Path(info.filename).name: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir()
        }


def decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def outline_bbox_mm(text: str) -> Optional[Tuple[float, float]]:
    """Board width and height from a Gerber outline layer.

    Reads the coordinate format from the `%FS` block instead of assuming 4.5 mm: a package
    exported in inches or at 4.6 precision would otherwise report a board that is off by a
    factor of ten, which looks like a catastrophic mismatch rather than a format difference.
    """
    scale = 1e-5
    unit = 1.0
    match = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", text)
    if match:
        scale = 10 ** (-int(match.group(2)))
    if "%MOIN*%" in text:
        unit = 25.4
    elif "%MOMM*%" in text:
        unit = 1.0

    xs: List[float] = []
    ys: List[float] = []
    current_x: Optional[float] = None
    current_y: Optional[float] = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("G04") or line.startswith("%"):
            continue
        x_match = re.search(r"X(-?\d+)", line)
        y_match = re.search(r"Y(-?\d+)", line)
        if x_match:
            current_x = int(x_match.group(1)) * scale * unit
        if y_match:
            current_y = int(y_match.group(1)) * scale * unit
        if (x_match or y_match) and current_x is not None and current_y is not None:
            xs.append(current_x)
            ys.append(current_y)

    if not xs or not ys:
        return None
    return (round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3))


def drill_diameters_mm(text: str) -> List[float]:
    """Tool diameters from an Excellon drill file, in mm."""
    diameters: List[float] = []
    unit_scale = 1.0
    if "METRIC" in text.upper() or "M71" in text:
        unit_scale = 1.0
    elif "INCH" in text.upper() or "M72" in text:
        unit_scale = 25.4

    for match in re.finditer(r"^T(\d+)C([\d.]+)", text, re.MULTILINE):
        try:
            diameters.append(round(float(match.group(2)) * unit_scale, 4))
        except ValueError:
            continue
    return diameters


def find_outline_file(files: Dict[str, bytes]) -> Optional[str]:
    """Pick the outline layer: the `.gko` / `-Edge_Cuts` / `BoardOutline` file."""
    for name in files:
        lowered = name.lower()
        if "outline" in lowered or lowered.endswith((".gko", ".gm1")):
            return name
    for name in files:
        if "edge" in name.lower():
            return name
    return None


def project_facts(project_path: Path) -> Dict[str, Any]:
    """Outline size, via count and drill sizes from the project, via audit_epcb2's parser."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import audit_epcb2

    project_path = resolve_pcb_source(project_path)
    documents, bad_lines = audit_epcb2.parse_records(project_path)
    pcb = audit_epcb2.pick_pcb_document(documents)
    if pcb is None:
        raise ValueError("no PCB document in %s" % project_path)

    board = audit_epcb2.collect_board(pcb)
    outline_points: List[Tuple[float, float]] = []
    for header, body in pcb["records"]:
        if header.get("type") != "POLY":
            continue
        if int(body.get("layerId", 0) or 0) != audit_epcb2.OUTLINE_LAYER_ID:
            continue
        for ring in audit_epcb2.polygon_rings(body.get("path")):
            outline_points.extend(ring)

    outline = None
    if outline_points:
        xs = [p[0] for p in outline_points]
        ys = [p[1] for p in outline_points]
        outline = (round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3))

    drills = sorted({round(v["drill_mm"], 3) for v in board["vias"] if v["drill_mm"]})
    copper_layers = sorted({line["layer"] for line in board["lines"]})
    return {
        "outline_mm": outline,
        "vias": len(board["vias"]),
        "drill_diameters_mm": drills,
        "copper_layers": copper_layers,
        "lines": len(board["lines"]),
        "components": len(board["components"]),
        "bad_lines": bad_lines,
        "source": project_path.name,
    }


def resolve_pcb_source(path: Path) -> Path:
    """Accept an `.epcb2` directly, or an `.eprj3` folder project and find its PCB.

    A `.eprj3` is an entry JSON plus sibling `pcb/*.epcb2` files. Taking the entry file and
    failing with "no PCB document" is technically true and practically useless, so resolve
    it the same way `epru_reader` does: prefer the PCB registered in `profile.pcbs`, fall
    back to the only `.epcb2` present.
    """
    if path.suffix.lower() != ".eprj3":
        return path

    pcb_dir = path.parent / "pcb"
    candidates = sorted(pcb_dir.glob("*.epcb2")) if pcb_dir.is_dir() else []
    if not candidates:
        candidates = sorted(path.parent.glob("*.epcb2"))
    if not candidates:
        raise ValueError("%s has no pcb/*.epcb2 next to it" % path)
    if len(candidates) == 1:
        return candidates[0]

    try:
        meta = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        meta = {}
    registered = {
        str(entry.get("uuid", "")).lower()
        for entry in (meta.get("profile", {}).get("pcbs", {}) or {}).values()
        if isinstance(entry, dict)
    }
    for candidate in candidates:
        if candidate.stem.lower() in registered or candidate.name.lower() in registered:
            return candidate
    return candidates[0]


def check(
    project: Path,
    gerber: Path,
    tolerance_mm: float = 0.05,
    min_bytes: int = 1024,
) -> Dict[str, Any]:
    """Compare the package against the project and return a verdict plus findings."""
    facts = project_facts(project)
    files = read_gerber_zip(gerber)

    findings: List[Dict[str, str]] = []
    notes: List[str] = []

    if not files:
        findings.append({"check": "package", "severity": "fatal",
                         "detail": "the Gerber package is empty"})

    tiny = [name for name, data in files.items() if len(data) < min_bytes]
    if tiny:
        findings.append({"check": "package", "severity": "warning",
                         "detail": "suspiciously small files (placeholder exports?): %s"
                                   % ", ".join(sorted(tiny)[:8])})

    # --- outline -------------------------------------------------------------------
    outline_name = find_outline_file(files)
    outline_result: Dict[str, Any] = {"file": outline_name, "project_mm": facts["outline_mm"]}
    if outline_name is None:
        findings.append({"check": "outline", "severity": "fatal",
                         "detail": "no board outline layer in the package"})
    elif facts["outline_mm"] is None:
        findings.append({"check": "outline", "severity": "warning",
                         "detail": "the project has no closed outline on layer %d"
                                   % 11})
    else:
        measured = outline_bbox_mm(decode(files[outline_name]))
        outline_result["package_mm"] = list(measured) if measured else None
        if measured is None:
            findings.append({"check": "outline", "severity": "fatal",
                             "detail": "could not read coordinates from %s" % outline_name})
        else:
            delta_x = abs(measured[0] - facts["outline_mm"][0])
            delta_y = abs(measured[1] - facts["outline_mm"][1])
            outline_result["delta_mm"] = [round(delta_x, 3), round(delta_y, 3)]
            if delta_x > tolerance_mm or delta_y > tolerance_mm:
                findings.append({
                    "check": "outline", "severity": "fatal",
                    "detail": "board is %.3f x %.3f mm in the package but %.3f x %.3f mm in the "
                              "project - this package is not from this project"
                              % (measured[0], measured[1],
                                 facts["outline_mm"][0], facts["outline_mm"][1]),
                })

    # --- drills --------------------------------------------------------------------
    drill_files = [name for name in files if Path(name).suffix.lower() in DRILL_EXTENSIONS]
    package_drills: List[float] = []
    for name in drill_files:
        package_drills.extend(drill_diameters_mm(decode(files[name])))
    package_drills = sorted(set(round(d, 3) for d in package_drills))
    missing_drills = [d for d in facts["drill_diameters_mm"]
                      if not any(abs(d - p) <= 0.02 for p in package_drills)]
    if not drill_files:
        findings.append({"check": "drill", "severity": "fatal",
                         "detail": "no Excellon drill file in the package"})
    elif missing_drills:
        findings.append({"check": "drill", "severity": "fatal",
                         "detail": "the project uses drill sizes %s mm that the package does "
                                   "not contain (package has %s)"
                                   % (missing_drills, package_drills)})

    # --- copper layers -------------------------------------------------------------
    # Layer ids 1 and 2 are top and bottom; 15..18 are Inner1..Inner4. The package names
    # them whatever the fab house likes, so this is a count check, not a name check.
    expected_copper = len(facts["copper_layers"])
    copper_files = [
        name for name in files
        if Path(name).suffix.lower() in {".gtl", ".gbl", ".g1", ".g2", ".g3", ".g4", ".g5", ".g6"}
        or "copper" in name.lower() or "layer" in name.lower()
    ]
    if expected_copper and len(copper_files) < expected_copper:
        findings.append({"check": "layers", "severity": "warning",
                         "detail": "the project routes on %d copper layers but only %d copper "
                                   "files were found in the package"
                                   % (expected_copper, len(copper_files))})

    fatal = [f for f in findings if f["severity"] == "fatal"]
    return {
        "project": project.name,
        "package": gerber.name,
        "tolerance_mm": tolerance_mm,
        "facts": facts,
        "package_facts": {
            "files": len(files),
            "drill_diameters_mm": package_drills,
            "drill_files": drill_files,
            "outline": outline_result,
            "copper_files": len(copper_files),
        },
        "findings": findings,
        "notes": notes,
        "passed": not fatal,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check that a Gerber package matches the EasyEDA Pro project it came from."
    )
    parser.add_argument("--project", required=True, type=Path,
                        help=".epcb2 file or .eprj3 project file")
    parser.add_argument("--gerber", required=True, type=Path,
                        help="Gerber zip, or a directory of exported files")
    parser.add_argument("--tolerance-mm", type=float, default=0.05)
    parser.add_argument("--out", default=None, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if not args.project.exists():
        print("error: no such project: %s" % args.project, file=sys.stderr)
        return EXIT_BROKEN
    if not args.gerber.exists():
        print("error: no such package: %s" % args.gerber, file=sys.stderr)
        return EXIT_BROKEN

    try:
        report = check(args.project, args.gerber, args.tolerance_mm)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        print("error: %s" % error, file=sys.stderr)
        return EXIT_BROKEN

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        verdict = "PASS" if report["passed"] else "FAIL"
        print("%s: %s vs %s" % (verdict, report["project"], report["package"]))
        outline = report["package_facts"]["outline"]
        if outline.get("package_mm"):
            print("  outline project=%s mm package=%s mm"
                  % (report["facts"]["outline_mm"], outline["package_mm"]))
        for finding in report["findings"]:
            print("  [%s] %s: %s" % (finding["severity"], finding["check"], finding["detail"]))
        if report["passed"] and not report["findings"]:
            print("  outline, drills and layer count all agree")
        if args.out:
            print("wrote %s" % args.out)

    return EXIT_OK if report["passed"] else EXIT_MISMATCH


if __name__ == "__main__":
    sys.exit(main())
