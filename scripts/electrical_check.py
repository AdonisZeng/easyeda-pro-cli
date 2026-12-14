#!/usr/bin/env python3
"""electrical_check.py - netlist-topology checks on an EasyEDA Pro PCB, without the editor.

`audit_epcb2.py` asks "is this copper readable and manufacturable". This script asks a
different question: **does the net topology say something the board is going to regret.**
Both read the same `.epcb2` record stream and neither needs a running client.

The checks here are deliberately the ones that are *decidable from the PCB file alone*. The
tempting ones that are not - "is the EN pin pulled up", "is that electrolytic reversed", "is
the flyback diode the right way round" - all need the pin *name*, and a `.epcb2` PAD record
carries only `num`, never a name. Anything that guessed a pin function from its number would
be inventing evidence. Those checks belong on the schematic side, where `sch_SourcePin` knows
the name, and this script says so rather than approximating.

Checks (all advisory unless stated):

    net_alias        two net names that differ only by case, punctuation or a trailing index
                     - almost always a typo, and it silently splits one net into two
    single_pin_net   a net with exactly one pad and no via: a stub that connects nothing.
                     Usually a renamed net whose other end kept the old name
    zero_ohm_bridge  a 0R / jumper whose two pads sit on nets that are already the same
                     electrical net by another path - the resistor is redundant, or worse,
                     it is masking two rails that were never meant to be joined
    rail_not_poured  a power net that exists only as traces and never reaches a pour: on a
                     plane-capable stackup this is usually a missing polygon, not a design
    floating_island  a copper island of one net that reaches no pad at all (pour debris)

Severity model. Every finding carries `severity` and `confidence`, and `confidence` is what
decides whether the finding is reported as `violation` or `advisory`. A check whose input is
missing (no pour data, no footprint geometry) reports `skipped`, with a reason, instead of
silently passing - a check that did not run must never look like a check that passed.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from audit_epcb2 import (
        collect_board,
        collect_footprints,
        parse_records,
        pick_pcb_document,
        place_all_pads,
    )
except ImportError:  # pragma: no cover - only when run from another directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from audit_epcb2 import (  # type: ignore
        collect_board,
        collect_footprints,
        parse_records,
        pick_pcb_document,
        place_all_pads,
    )


# Net names that mean "ground" in some spelling. Used only to classify, never to decide.
GROUND_RE = re.compile(r"^(?:[ADPS]?GND|VSS|0V|EARTH|CHASSIS)(?:\d+)?$", re.IGNORECASE)
# Net names that look like a supply rail.
POWER_RE = re.compile(
    r"^(?:V(?:CC|DD|BUS|IN|OUT|BAT|MOT|SYS|REF|CORE|IO)|"
    r"[+-]?\d+V\d*|\d+V\d*|VBUS|VBAT|VIN|VOUT|AVDD|DVDD|PVDD|VDDIO|VREF|3V3|5V|12V|24V)",
    re.IGNORECASE,
)
# Values that mean exactly zero ohm, in the ways libraries spell it.
#
# `0R5` is deliberately NOT here: it is 0.5 ohm, and treating it as a short would turn a
# current-sense resistor into a false "your rails are shorted" finding. The same goes for
# `0R05`. Only forms that are unambiguously zero are accepted.
ZERO_OHM_VALUES = {"0", "0R", "0R0", "0.0", "0.00", "0Ω", "0 OHM", "0OHM", "0OHMS",
                   "000", "JUMPER", "JMP", "LINK", "SOLDER BRIDGE", "SB", "0R00"}
# A footprint whose designator starts with one of these is a 0R candidate worth inspecting.
JUMPER_DESIGNATOR_PREFIXES = ("R", "JP", "SB", "L", "W")

NORMALIZE_RE = re.compile(r"[^0-9A-Za-z]+")


def normalize_net(name: str) -> str:
    """Fold a net name to the form two typos of the same net would share.

    `3V3`, `3v3`, `3.3V`, `+3V3` and `VCC_3V3` are *not* folded to each other - that would
    merge nets that are genuinely different on purpose. Only case, punctuation and a
    trailing index are removed, which is where the actual typos live.
    """
    folded = NORMALIZE_RE.sub("", name).lower()
    return re.sub(r"\d+$", "", folded)


def is_ground(name: str) -> bool:
    return bool(GROUND_RE.match(name.strip()))


def is_power(name: str) -> bool:
    return bool(POWER_RE.match(name.strip())) and not is_ground(name)


def _component_label(board: Dict[str, Any], component_id: str) -> str:
    attrs = board["attrs"].get(component_id, {})
    return attrs.get("Designator") or attrs.get("Name") or component_id


def _component_value(board: Dict[str, Any], component_id: str) -> str:
    return str(board["attrs"].get(component_id, {}).get("Value") or "")


def _is_zero_ohm(designator: str, value: str) -> bool:
    if not designator.upper().startswith(JUMPER_DESIGNATOR_PREFIXES):
        return False
    cleaned = value.strip().upper().replace(" ", "")
    return cleaned in ZERO_OHM_VALUES


# --------------------------------------------------------------------------- checks


def check_net_alias(pads: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Two net names that differ only in case, punctuation or a trailing index."""
    by_fold: Dict[str, set] = defaultdict(set)
    for pad in pads:
        net = (pad.get("net") or "").strip()
        if not net:
            continue
        by_fold[normalize_net(net)].add(net)

    findings: List[Dict[str, Any]] = []
    for folded, names in sorted(by_fold.items()):
        if len(names) < 2:
            continue
        # A pair that differs only by a numeric index (`GND1` / `GND2`) is intentional on a
        # board with split grounds; it is only suspicious when neither name is a ground.
        ordered = sorted(names)
        if all(is_ground(n) for n in ordered):
            continue
        findings.append({
            "kind": "net_alias",
            "severity": "advisory",
            "confidence": "high",
            "folded": folded,
            "nets": ordered,
            "why": "these names fold to the same string; if they are meant to be one net, "
                   "the copper is split and only DRC's connectivity check will notice",
        })
    return findings


def check_single_pin_net(
    pads: Sequence[Dict[str, Any]], vias: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """A net with exactly one pad and no via connects nothing."""
    pad_count: Dict[str, int] = defaultdict(int)
    for pad in pads:
        net = (pad.get("net") or "").strip()
        if net:
            pad_count[net] += 1
    via_nets = {(via.get("net") or "").strip() for via in vias}

    findings: List[Dict[str, Any]] = []
    for net, count in sorted(pad_count.items()):
        if count != 1 or net in via_nets:
            continue
        # A net whose only pad is a test point or a mechanical pad is legitimate; without a
        # designator-prefix rule we cannot tell, so this stays advisory and says why.
        findings.append({
            "kind": "single_pin_net",
            "severity": "advisory",
            "confidence": "medium",
            "net": net,
            "why": "one pad, no via: this net connects nothing on the PCB. Either it is a "
                   "deliberate test point or the other end was renamed",
        })
    return findings


def check_zero_ohm_bridge(
    board: Dict[str, Any], pads: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """A 0R whose two pads sit on the same net, or that bridges two ground symbols.

    The first version of this check tried to detect a *redundant* 0R by building a
    copper-only union-find and asking whether the two nets were already joined. That version
    could essentially never fire: a `.epcb2` does not record trace-to-trace junctions, so the
    only edges available were vias, and a via joins one net to itself. A check that cannot
    fire is worse than no check, because it reads as coverage.

    What *is* decidable from the file:

      * both pads on the same net - the part is shorted out, which is always a mistake;
      * the two pads on two different *ground* nets - that is the classic split-plane
        bridge, and it is correct as often as it is wrong, so it is advisory only.
    """
    pads_by_component: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for pad in pads:
        pads_by_component[pad["component_id"]].append(pad)

    findings: List[Dict[str, Any]] = []
    for component_id, component_pads in pads_by_component.items():
        if len(component_pads) != 2:
            continue
        designator = _component_label(board, component_id)
        value = _component_value(board, component_id)
        if not _is_zero_ohm(designator, value):
            continue
        nets = [(p.get("net") or "").strip() for p in component_pads]
        if not all(nets):
            continue
        if nets[0] == nets[1]:
            findings.append({
                "kind": "zero_ohm_bridge",
                "severity": "violation",
                "confidence": "high",
                "component": designator,
                "value": value,
                "nets": nets,
                "why": "both pads are on the same net - the part is shorted out and does "
                       "nothing except add a footprint",
            })
            continue
        if is_ground(nets[0]) and is_ground(nets[1]):
            findings.append({
                "kind": "zero_ohm_bridge",
                "severity": "advisory",
                "confidence": "medium",
                "component": designator,
                "value": value,
                "nets": nets,
                "why": "a 0R bridging two ground nets; correct on a deliberately split "
                       "plane, a mistake when the split was accidental",
            })
    return findings


def check_rail_not_poured(
    board: Dict[str, Any], pads: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """A power net carried only by traces, on a board that does use pours."""
    pours = board["pours"]
    if not pours:
        return [{
            "kind": "rail_not_poured",
            "skipped": True,
            "reason": "the board has no POUR records, so 'should this rail be poured' "
                      "is not answerable from the file",
        }]

    poured_nets = {(p.get("net") or "").strip() for p in pours}
    trace_nets = {(line.get("net") or "").strip() for line in board["lines"]}
    pad_nets = {(p.get("net") or "").strip() for p in pads}

    findings: List[Dict[str, Any]] = []
    for net in sorted(pad_nets & trace_nets):
        if not is_power(net) or net in poured_nets:
            continue
        findings.append({
            "kind": "rail_not_poured",
            "severity": "advisory",
            "confidence": "low",
            "net": net,
            "why": "a supply-looking net that never reaches a pour while other nets do; "
                   "check whether a polygon was meant to cover it",
        })
    return findings


def check_floating_island(
    board: Dict[str, Any], pads: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """A pour whose net touches nothing else on the board.

    The first version of this check compared against pad nets only, which reported a ground
    pour as a floating island on any board that had no components yet - a bare outline with a
    plane on it, which is a normal intermediate state. A pour is anchored by *any* copper on
    its net: a pad, a trace or a via. Only a pour whose net appears nowhere else is actually
    floating.
    """
    anchor_nets = {(p.get("net") or "").strip() for p in pads if p.get("net")}
    anchor_nets |= {(line.get("net") or "").strip() for line in board["lines"] if line.get("net")}
    anchor_nets |= {(via.get("net") or "").strip() for via in board["vias"] if via.get("net")}

    findings: List[Dict[str, Any]] = []
    for pour in board["pours"]:
        net = (pour.get("net") or "").strip()
        if not net or net in anchor_nets:
            continue
        findings.append({
            "kind": "floating_island",
            "severity": "violation",
            "confidence": "high",
            "pour": pour.get("id"),
            "net": net,
            "layer": board["layers"].get(pour.get("layer"), {}).get("name"),
            "area_mm2": pour.get("area_mm2"),
            "why": "no pad, trace or via on the board uses this pour's net - the polygon is "
                   "connected to nothing and will be a floating copper island",
        })
    return findings


# --------------------------------------------------------------------------- driver


CHECKS = (
    ("net_alias", "two net names that fold to the same string"),
    ("single_pin_net", "a net with one pad and no via"),
    ("zero_ohm_bridge", "a 0R jumper that is redundant or shorted"),
    ("rail_not_poured", "a supply net that never reaches a pour"),
    ("floating_island", "a pour whose net has no pad"),
)


def audit_electrical(board: Dict[str, Any], pads: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Run every check, keeping skipped checks visible in the result."""
    raw: Dict[str, List[Dict[str, Any]]] = {
        "net_alias": check_net_alias(pads),
        "single_pin_net": check_single_pin_net(pads, board["vias"]),
        "zero_ohm_bridge": check_zero_ohm_bridge(board, pads),
        "rail_not_poured": check_rail_not_poured(board, pads),
        "floating_island": check_floating_island(board, pads),
    }

    findings: Dict[str, List[Dict[str, Any]]] = {}
    skipped: Dict[str, str] = {}
    for name, _description in CHECKS:
        items = raw[name]
        if len(items) == 1 and items[0].get("skipped"):
            skipped[name] = items[0]["reason"]
            findings[name] = []
        else:
            findings[name] = items

    counts = {name: len(findings[name]) for name, _ in CHECKS}
    violations = sum(
        1 for name, _ in CHECKS for item in findings[name] if item.get("severity") == "violation"
    )
    return {
        "findings": findings,
        "counts": counts,
        "violations": violations,
        "advisories": sum(counts.values()) - violations,
        "skipped": skipped,
        "checks_run": [name for name, _ in CHECKS if name not in skipped],
        "checks_skipped": sorted(skipped),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Net-topology checks for an EasyEDA Pro .epcb2 file (no editor needed)."
    )
    parser.add_argument("--input", required=True, type=Path, help="PCB source file (.epcb2)")
    parser.add_argument("--out", default=None, type=Path, help="write the JSON report here")
    parser.add_argument("--quiet", action="store_true", help="print the one-line summary only")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 on any violation (advisories never fail the run)")
    args = parser.parse_args(argv)

    if not args.input.exists():
        print("error: no such file: %s" % args.input, file=sys.stderr)
        return 2

    documents, bad_lines = parse_records(args.input)
    pcb_doc = pick_pcb_document(documents)
    if pcb_doc is None:
        print("error: no DOCHEAD with docType=PCB in %s (this is not a PCB source file)"
              % args.input, file=sys.stderr)
        return 2

    board = collect_board(pcb_doc)
    footprints = collect_footprints(documents)
    pads = place_all_pads(board, footprints)

    report = audit_electrical(board, pads)
    report["source"] = args.input.name
    report["summary"] = {
        "components": len(board["components"]),
        "pads": len(pads),
        "nets": len({(p.get("net") or "").strip() for p in pads if p.get("net")}),
        "pours": len(board["pours"]),
        "vias": len(board["vias"]),
        "bad_lines": bad_lines,
        "pad_checks_enabled": bool(pads),
    }

    if args.out:
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if not args.quiet:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        counts = report["counts"]
        print("%s: violations=%d advisories=%d | %s | skipped=%s" % (
            args.input.name, report["violations"], report["advisories"],
            " ".join("%s=%d" % (name, counts[name]) for name, _ in CHECKS),
            ",".join(report["checks_skipped"]) or "none",
        ))

    if args.strict and report["violations"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
