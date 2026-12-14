#!/usr/bin/env python3
"""Build the demo board and its review report.

    python examples/review-demo/build.py

The board is **synthetic**. A demo built from a real board would carry someone else's net
names, coordinates and designators into this repository; this one is invented, so it can be
committed, and it doubles as an end-to-end smoke test of the three scripts.

What it exercises, one rule per feature so a regression names itself:

    GE-01  off-angle        a GND run that turns 4 degrees
    GE-02  long diagonal    a 45-degree SPI run over 3 mm
    GE-04  T junction       a branch meeting a trunk on one layer
    CN-04  duplicate        the same segment drawn twice
    EL-09  floating island  a VCC5V pour with no pad, trace or via on that net

Everything else is deliberately clean, so a new finding in the output is a real change in
behaviour rather than noise. In particular every trace end lands on a via, which keeps the
`dangling` count at zero - a demo that reports fourteen dead stubs would bury the five
findings it exists to show.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from test_scripts import build_board, line, pour, via  # noqa: E402

# Rings are flat token lists: [x, y, 'L', x, y, ...] in mil. A list of [x, y] pairs parses to
# zero rings, which makes the pour silently invisible - see CHANGELOG "pour rings".
GND_RING = [-800, -800, "L", 7000, -800, 7000, 6000, -800, 6000, -800, -800]
VCC_RING = [100, 100, "L", 400, 100, 400, 400, 100, 400, 100, 100]

LINES = [
    # a closed VCC3V3 loop, all ends on vias
    line(0, 0, 2000, 0, net="VCC3V3"),
    line(2000, 0, 2000, 300, net="VCC3V3"),
    line(2000, 300, 0, 300, net="VCC3V3"),
    line(0, 300, 0, 0, net="VCC3V3"),
    # SPI: one long 45-degree run, then a closed rectangle -> GE-02
    line(0, 1000, 1414, 2414, net="SPI_MOSI"),
    line(1414, 2414, 3000, 2414, net="SPI_MOSI"),
    line(3000, 2414, 3000, 1000, net="SPI_MOSI"),
    line(3000, 1000, 0, 1000, net="SPI_MOSI"),
    # GND: a 4-degree run each way -> GE-01 (two findings, one per segment)
    line(0, 4000, 1000, 4070, net="GND"),
    line(1000, 4070, 2000, 4000, net="GND"),
    line(2000, 4000, 0, 4000, net="GND"),
    # VBUS: the middle segment is drawn twice -> CN-04
    line(5000, 0, 5000, 2000, net="VBUS"),
    line(5000, 2000, 5000, 3000, net="VBUS"),
    line(5000, 2000, 5000, 3000, net="VBUS"),
    line(5000, 3000, 5000, 4000, net="VBUS"),
    line(5000, 4000, 5000, 5000, net="VBUS"),
]

VIAS = [
    via(2000, 0, net="VCC3V3"), via(0, 300, net="VCC3V3"),
    via(3000, 2414, net="SPI_MOSI"), via(0, 1000, net="SPI_MOSI"),
    via(2000, 4000, net="GND"), via(0, 4000, net="GND"),
    via(5000, 0, net="VBUS"), via(5000, 5000, net="VBUS"),
]


def main() -> int:
    board = HERE / "demo.epcb2"
    build_board(
        board,
        LINES,
        vias=VIAS,
        pours=[pour("GND", 15, GND_RING), pour("VCC5V", 16, VCC_RING)],
    )
    print("wrote %s" % board)

    audit = HERE / "audit.json"
    electrical = HERE / "electrical.json"
    report = HERE / "review.html"

    # `audit_epcb2.py` exits 1 when the board has a blocking finding, and this board is built
    # to have several, so its exit code is *expected* to be non-zero. The contract that
    # matters here is different: the JSON must exist and parse. Checking the exit code instead
    # would fail this script on exactly the board it was written for.
    producers = [
        ("audit_epcb2.py", [
            sys.executable, str(ROOT / "scripts" / "audit_epcb2.py"),
            "--input", str(board), "--out", str(audit), "--quiet"]),
        ("electrical_check.py", [
            sys.executable, str(ROOT / "scripts" / "electrical_check.py"),
            "--input", str(board), "--out", str(electrical), "--quiet"]),
    ]
    for name, step in producers:
        result = subprocess.run(step, capture_output=True, text=True)
        sys.stdout.write(result.stdout)
        if not Path(step[step.index("--out") + 1]).exists():
            sys.stderr.write("%s produced no output\n%s" % (name, result.stderr))
            return 1

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "report_html.py"),
         "--audit", str(audit), "--electrical", str(electrical),
         "--out", str(report), "--board", "synthetic-demo"],
        capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
