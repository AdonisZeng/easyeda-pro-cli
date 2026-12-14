#!/usr/bin/env python3
"""triage_drc.py - fold a DRC report down to root causes before feeding it to an agent.

A real board's `pcb_Drc.checkDetailed()` returns hundreds of violations that are mostly the
same three mistakes repeated: one too-tight clearance rule applied at forty pads, one net
with no return via, one silk layer overlapping everything. Pasting the raw list into a
context window costs thousands of tokens and teaches nothing, because the model then tries
to fix them one at a time - the loop that never converges.

This script clusters instead. It reads the JSON that `verify_pcb.py` wrote (or a bare
violation array), and reports:

    by_rule        how many of each rule type, most common first
    by_zone        clusters of 3+ violations inside a 5 mm grid cell, which mean "rip up
                   this area", not "nudge this pad"
    by_net         how many of each net, which finds a single net with a systemic problem
    singleton      violations that belong to no cluster, which are the ones worth a
                   one-line fix

It also carries the two rules that stop a repair loop from running forever:

    `--history`   previous total counts; two attempts without a drop triggers the breaker
    `--budget`    a hard cap on how many attempts the report allows

Usage
    python scripts/triage_drc.py --input drc.json
    python scripts/triage_drc.py --input drc.json --history 41,38,38 --out triage.json
    python scripts/triage_drc.py --input drc.json --grid-mm 8 --min-zone 2

Exit codes
    0  no violations
    1  violations present, no breaker
    2  the breaker tripped (two attempts without a drop, or the budget is spent)
    3  the input could not be read

Input shapes accepted
    * the full report from `verify_pcb.py` (`{"drc": {...}}`, `{"drc_detail": {...}}`)
    * a raw `{"violations": [...]}` or a bare `[...]`
    * each violation is an object or a string; a string is kept whole as the message
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_BREAKER = 2
EXIT_BROKEN = 3

# Two repair attempts in a row that do not reduce the count is the point where a repair loop
# stops being productive: the third attempt is guessing. This is the same number the
# published EasyEDA layout rules use for their circuit breaker.
BREAKER_ATTEMPTS = 2

COORD_PATTERN = re.compile(r"\(?\s*(-?\d+(?:\.\d+)?)\s*(?:mm)?\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*\)?")


def load_violations(path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Pull the violation list out of whatever shape the input has.

    Returns (violations, context) where context carries the surrounding DRC verdict fields
    so the triage report can repeat them - a triage that drops `failedItems` hides the fact
    that some rules never ran.
    """
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    context: Dict[str, Any] = {}

    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        items = None
        for key in ("violations", "items", "errors", "results"):
            if isinstance(raw.get(key), list):
                items = raw[key]
                break
        if items is None:
            for key in ("drc", "drc_detail", "detail", "value"):
                nested = raw.get(key)
                if isinstance(nested, dict):
                    for inner_key in ("violations", "items", "errors"):
                        if isinstance(nested.get(inner_key), list):
                            items = nested[inner_key]
                            context = {k: v for k, v in nested.items() if k not in ("violations", "items", "errors")}
                            break
                if items is not None:
                    break
        if items is None:
            items = []
            context = {k: v for k, v in raw.items() if not isinstance(v, (dict, list))}
    else:
        raise ValueError("unrecognised DRC report shape")

    violations = [normalise(item, index) for index, item in enumerate(items)]
    return violations, context


def normalise(item: Any, index: int) -> Dict[str, Any]:
    """Reduce one violation to the fields that matter for clustering."""
    if isinstance(item, str):
        # A rule that reports only a sentence still usually carries its coordinates in that
        # sentence, and an unclustered violation is nearly useless to a triage report.
        match = COORD_PATTERN.search(item)
        return {"index": index, "rule": "UNKNOWN", "message": item,
                "x_mm": round(float(match.group(1)), 3) if match else None,
                "y_mm": round(float(match.group(2)), 3) if match else None,
                "net": "", "layer": ""}
    if not isinstance(item, dict):
        return {"index": index, "rule": "UNKNOWN", "message": str(item),
                "x_mm": None, "y_mm": None, "net": "", "layer": ""}

    rule = str(
        item.get("rule")
        or item.get("ruleName")
        or item.get("type")
        or item.get("category")
        or item.get("name")
        or "UNKNOWN"
    )
    message = str(item.get("message") or item.get("description") or item.get("detail") or "")

    x_mm = first_number(item, ("x_mm", "x", "X", "px"))
    y_mm = first_number(item, ("y_mm", "y", "Y", "py"))
    if (x_mm is None or y_mm is None) and message:
        match = COORD_PATTERN.search(message)
        if match:
            x_mm = x_mm if x_mm is not None else float(match.group(1))
            y_mm = y_mm if y_mm is not None else float(match.group(2))

    return {
        "index": index,
        "rule": rule,
        "message": message,
        "x_mm": round(x_mm, 3) if x_mm is not None else None,
        "y_mm": round(y_mm, 3) if y_mm is not None else None,
        "net": str(item.get("net") or item.get("netName") or ""),
        "layer": str(item.get("layer") or item.get("layerName") or ""),
    }


def first_number(item: Dict[str, Any], keys: Iterable[str]) -> Optional[float]:
    for key in keys:
        value = item.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def cluster(
    violations: List[Dict[str, Any]],
    grid_mm: float = 5.0,
    min_zone: int = 3,
) -> Dict[str, Any]:
    """Group violations by rule, net and spatial cell, then separate the singletons."""
    by_rule: Counter = Counter()
    by_net: Counter = Counter()
    by_zone: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)
    unlocated: List[Dict[str, Any]] = []

    for violation in violations:
        by_rule[violation["rule"]] += 1
        if violation["net"]:
            by_net[violation["net"]] += 1
        if violation["x_mm"] is None or violation["y_mm"] is None:
            unlocated.append(violation)
            continue
        cell = (int(violation["x_mm"] // grid_mm), int(violation["y_mm"] // grid_mm))
        by_zone[cell].append(violation)

    zones = [
        {
            "zone": "%.0f_%.0f" % (cell[0] * grid_mm, cell[1] * grid_mm),
            "count": len(items),
            "rules": dict(Counter(item["rule"] for item in items)),
            "nets": dict(Counter(item["net"] for item in items if item["net"])),
            "bbox_mm": [
                round(min(item["x_mm"] for item in items), 2),
                round(min(item["y_mm"] for item in items), 2),
                round(max(item["x_mm"] for item in items), 2),
                round(max(item["y_mm"] for item in items), 2),
            ],
            "advice": "rip_up_area",
        }
        for cell, items in by_zone.items()
        if len(items) >= min_zone
    ]
    zones.sort(key=lambda zone: -zone["count"])

    clustered_indices = set()
    for cell, items in by_zone.items():
        if len(items) >= min_zone:
            clustered_indices.update(item["index"] for item in items)

    singletons = [v for v in violations if v["index"] not in clustered_indices]

    return {
        "total": len(violations),
        "by_rule": dict(by_rule.most_common()),
        "by_net": dict(by_net.most_common(15)),
        "zones": zones,
        "zone_count": len(zones),
        "violations_in_zones": len(clustered_indices),
        "singletons": singletons,
        "singleton_count": len(singletons),
        "unlocated": unlocated,
        "unlocated_count": len(unlocated),
        "grid_mm": grid_mm,
        "min_zone": min_zone,
    }


def breaker(
    history: List[int],
    budget: Optional[int] = None,
) -> Dict[str, Any]:
    """Decide whether the repair loop must stop instead of trying again.

    The rule is deliberately blunt: if the last `BREAKER_ATTEMPTS` attempts did not strictly
    reduce the count, the next attempt is not a repair, it is a guess. The correct response
    is a structural change - rip up the area, move the part, change the layer - and that is
    a decision for the operator, not for another round of coordinate nudging.
    """
    attempts = len(history)
    tripped = False
    reason = ""

    if attempts >= BREAKER_ATTEMPTS:
        recent = history[-BREAKER_ATTEMPTS:]
        if recent[-1] >= recent[0]:
            tripped = True
            reason = ("last %d attempts did not reduce the violation count (%s); "
                      "stop nudging coordinates and change the structure"
                      % (BREAKER_ATTEMPTS, " -> ".join(str(v) for v in recent)))

    if budget is not None and attempts >= budget:
        tripped = True
        reason = "attempt budget of %d is spent" % budget

    return {
        "history": history,
        "attempts": attempts,
        "tripped": tripped,
        "reason": reason,
        "breaker_attempts": BREAKER_ATTEMPTS,
        "advice": ("rip up the clustered zones, move or rotate the parts, change layer, "
                   "then re-run - do not adjust single coordinates"
                   if tripped else "continue"),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cluster an EasyEDA Pro DRC report down to root causes."
    )
    parser.add_argument("--input", required=True, type=Path, help="DRC report JSON")
    parser.add_argument("--out", default=None, type=Path, help="write the triage JSON here")
    parser.add_argument("--grid-mm", type=float, default=5.0)
    parser.add_argument("--min-zone", type=int, default=3,
                        help="violations in one grid cell before it counts as a congested zone")
    parser.add_argument("--history", default=None,
                        help="comma-separated previous total counts, oldest first, e.g. 41,38,38")
    parser.add_argument("--budget", type=int, default=None,
                        help="maximum repair attempts this report allows")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a summary")
    args = parser.parse_args(argv)

    if not args.input.exists():
        print("error: no such file: %s" % args.input, file=sys.stderr)
        return EXIT_BROKEN

    try:
        violations, context = load_violations(args.input)
    except (ValueError, json.JSONDecodeError) as error:
        print("error: cannot read %s: %s" % (args.input, error), file=sys.stderr)
        return EXIT_BROKEN

    report = cluster(violations, grid_mm=args.grid_mm, min_zone=args.min_zone)
    report["source"] = args.input.name
    report["context"] = context

    history: List[int] = []
    if args.history:
        for part in args.history.split(","):
            part = part.strip()
            if part:
                history.append(int(part))
    history.append(report["total"])
    report["breaker"] = breaker(history, args.budget)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("%s: %d violation(s), %d rule type(s), %d congested zone(s), %d singleton(s)"
              % (args.input.name, report["total"], len(report["by_rule"]),
                 report["zone_count"], report["singleton_count"]))
        for rule, count in list(report["by_rule"].items())[:8]:
            print("  rule %-24s %d" % (rule, count))
        for zone in report["zones"][:5]:
            print("  zone %-12s %2d violation(s) in %s  rules=%s"
                  % (zone["zone"], zone["count"], zone["bbox_mm"], zone["rules"]))
        if report["unlocated_count"]:
            print("  %d violation(s) carried no coordinates and are listed unclustered"
                  % report["unlocated_count"])
        if report["breaker"]["tripped"]:
            print("BREAKER: %s" % report["breaker"]["reason"])
        if args.out:
            print("wrote %s" % args.out)

    if report["total"] == 0:
        return EXIT_CLEAN
    if report["breaker"]["tripped"]:
        return EXIT_BREAKER
    return EXIT_FINDINGS


if __name__ == "__main__":
    sys.exit(main())
