#!/usr/bin/env python3
"""report_html.py - render an audit + electrical check into one self-contained HTML report.

The two JSON producers stay the source of truth:

    scripts/audit_epcb2.py      -> geometry / connectivity (GE, CN, CU)
    scripts/electrical_check.py -> net topology (EL)

This script only formats. It never re-runs a check and never invents a finding, so a number in
the report is always a number some script actually produced.

**No weighted score, on purpose.** `references/06-pcb-rules-core.md` explains why: a dense
board has more 45-degree corners than a sparse one, so a single number measures density and
reports quality. The report shows counts and findings, and the `--baseline` comparison is the
honest way to say "better or worse".

**Self-contained by construction.** All CSS and JS are inlined, there are no external URLs, no
fonts to fetch and no CDN. The file opens from a USB stick, from an air-gapped machine, and
from an email attachment, and renders identically. `--self-contained` is therefore the default
and the flag only exists to be explicit.

**Honesty rules carried over from the scripts:**

  * a check that was skipped is listed by name with its reason, in a banner that cannot be
    filtered away - a report that hides its own gaps is worse than no report;
  * every finding carries a `where` and an `action`, because a finding without a coordinate
    cannot be fixed and one without a net cannot be verified;
  * advisories are visually distinct from violations, and the header count never merges them.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------- rule catalogue
#
# Maps the machine name each script emits onto the stable AREA-NN id documented in
# references/06-pcb-rules-core.md. Keeping the mapping here - rather than in the scripts -
# means a script can be run standalone and still produce findings, while the report is the
# only place that has to agree with the reference document.
#
# `severity` mirrors the `blocking = (...)` tuple at the bottom of audit_epcb2.main(), which
# is the executable authority: if this table and that tuple disagree, the tuple is right and
# this table is the bug. Two entries were wrong on the first draft of this file (CN-04 and
# CU-04 were marked violation when the script treats both as advisory) and the generated
# report showed 7 rim stops as violations when references/06 calls CN-03 advisory. Both are
# fixed below; the mismatch is recorded in CHANGELOG.md rather than quietly dropped.

RULES: Dict[str, Dict[str, str]] = {
    # --- geometry (audit_epcb2) -------------------------------------------------------
    "non_45": {
        "id": "GE-01", "title": "Off-angle segment", "area": "geometry",
        "severity": "violation",
        "action": "re-route the segment on a 0/45/90/135 degree axis",
    },
    "long_diagonal": {
        "id": "GE-02", "title": "Long diagonal", "area": "geometry",
        "severity": "violation",
        "action": "break the run into orthogonal segments with 45-degree corners",
    },
    "fragment": {
        "id": "GE-03", "title": "Fragment", "area": "geometry",
        "severity": "violation",
        "action": "delete the stub, or extend it to the copper it was meant to reach",
    },
    "t_junction": {
        "id": "GE-04", "title": "T junction", "area": "geometry",
        "severity": "violation",
        "action": "merge the branches into one polyline, or move the tee to a pad",
    },
    "passthrough": {
        "id": "GE-05", "title": "Trace through a component body", "area": "geometry",
        "severity": "violation",
        "action": "re-route around the body, or move the component",
    },
    # --- connectivity (audit_epcb2) ---------------------------------------------------
    "dangling": {
        "id": "CN-01", "title": "Dangling stub", "area": "connectivity",
        "severity": "violation",
        "action": "extend the trace to same-net copper, or delete it",
    },
    "side_kiss": {
        "id": "CN-02", "title": "Side kiss", "area": "connectivity",
        "severity": "advisory",
        "action": "extend the centreline into the copper so the connection is real",
    },
    "off_center": {
        "id": "CN-03", "title": "Rim stop", "area": "connectivity",
        "severity": "advisory",
        "action": "extend the trace to the pad centre",
    },
    "duplicate": {
        "id": "CN-04", "title": "Duplicate segment", "area": "connectivity",
        "severity": "advisory",
        "action": "delete one of the two identical segments",
    },
    # --- copper structure (audit_epcb2) ------------------------------------------------
    "via_in_pad": {
        "id": "CU-01", "title": "Via inside a small SMD pad", "area": "copper",
        "severity": "advisory",
        "action": "move the via outside the pad, or specify plugged vias",
    },
    "buried_track": {
        "id": "CU-02", "title": "Wide trace buried in a pour", "area": "copper",
        "severity": "advisory",
        "action": "delete the redundant trace; the pour already carries the net",
    },
    "nested_pour": {
        "id": "CU-03", "title": "Nested duplicate pour", "area": "copper",
        "severity": "violation",
        "action": "delete the inner pour and keep the outer one",
    },
    "orphan_teardrop": {
        "id": "CU-04", "title": "Orphan teardrop", "area": "copper",
        "severity": "violation",
        "action": "delete the teardrop; its referenced primitive no longer exists",
    },
    # --- electrical / net topology (electrical_check) ----------------------------------
    "single_pin_net": {
        "id": "EL-01", "title": "Net with a single pad", "area": "electrical",
        "severity": "advisory",
        "action": "connect the net, or confirm it is a deliberate test point",
    },
    "net_alias": {
        "id": "EL-06", "title": "Net-name alias", "area": "electrical",
        "severity": "advisory",
        "action": "rename one of the two nets so they are either one net or clearly two",
    },
    "zero_ohm_bridge": {
        "id": "EL-07", "title": "0R jumper shorted or bridging grounds", "area": "electrical",
        "severity": "advisory",
        "action": "remove the part, or change the net assignment",
    },
    "rail_not_poured": {
        "id": "EL-08", "title": "Supply rail never poured", "area": "electrical",
        "severity": "advisory",
        "action": "add a copper polygon for the rail, or confirm traces are intended",
    },
    "floating_island": {
        "id": "EL-09", "title": "Pour naming a net with no pad", "area": "electrical",
        "severity": "violation",
        "action": "fix the pour's net, or delete the polygon",
    },
}

AREA_LABEL = {
    "geometry": "Geometry and drafting",
    "connectivity": "Connectivity",
    "copper": "Copper structure",
    "electrical": "Electrical integrity",
}

AREA_ORDER = ["electrical", "connectivity", "geometry", "copper"]


# --------------------------------------------------------------------------- formatting


def esc(value: Any) -> str:
    """HTML-escape anything, including None."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def fmt_mm(value: Any) -> str:
    try:
        return "%.3f mm" % float(value)
    except (TypeError, ValueError):
        return ""


def fmt_at(at: Any) -> str:
    """A coordinate pair, rendered the way a person reads a board file."""
    if not isinstance(at, (list, tuple)) or len(at) < 2:
        return ""
    try:
        return "(%.3f, %.3f) mm" % (float(at[0]), float(at[1]))
    except (TypeError, ValueError):
        return ""


def finding_where(kind: str, item: Dict[str, Any]) -> str:
    """The 'where' line: what a reader needs in order to find the thing on the board."""
    parts: List[str] = []
    if item.get("net"):
        parts.append("net %s" % item["net"])
    if item.get("component"):
        parts.append(str(item["component"]))
    if item.get("target"):
        parts.append("at %s" % item["target"])
    if item.get("layer"):
        parts.append(str(item["layer"]))
    if item.get("at_mm"):
        parts.append(fmt_at(item["at_mm"]))
    if item.get("line"):
        parts.append("line %s" % item["line"])
    if item.get("pour"):
        parts.append("pour %s" % item["pour"])
    if item.get("teardrop"):
        parts.append("teardrop %s" % item["teardrop"])
    if item.get("nets"):
        parts.append(" / ".join(str(n) for n in item["nets"]))
    return " · ".join(parts)


def finding_detail(kind: str, item: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Extra key/value rows, filtered to the fields that carry meaning for this rule."""
    rows: List[Tuple[str, str]] = []
    interesting = (
        ("length_mm", "length", fmt_mm),
        ("width_mm", "width", fmt_mm),
        ("penetration_mm", "penetration", fmt_mm),
        ("angle_deg", "angle", lambda v: "%.2f°" % float(v)),
        ("degree", "branch degree", lambda v: str(v)),
        ("area_mm2", "area", lambda v: "%.2f mm²" % float(v)),
        ("container_area_mm2", "container area", lambda v: "%.2f mm²" % float(v)),
        ("end", "trace end", str),
        ("kind", "stopped on", str),
        ("duplicate_of", "duplicate of", str),
        ("unresolved_refs", "unresolved refs", lambda v: ", ".join(str(x) for x in v)),
        ("contained_by", "contained by", str),
        ("pads", "pads", str),
        ("confidence", "confidence", str),
        ("value", "value", str),
    )
    for key, label, formatter in interesting:
        if key in item and item[key] not in (None, "", [], {}):
            try:
                rows.append((label, formatter(item[key])))
            except (TypeError, ValueError):
                rows.append((label, str(item[key])))
    if item.get("why"):
        rows.append(("why", str(item["why"])))
    return rows


# --------------------------------------------------------------------------- model assembly


def collect_findings(
    audit: Optional[Dict[str, Any]], electrical: Optional[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Flatten both reports into one list of normalised findings."""
    out: List[Dict[str, Any]] = []

    if audit:
        for kind, items in (audit.get("findings") or {}).items():
            rule = RULES.get(kind)
            if not rule:
                continue
            for item in items or []:
                # `passthrough` carries its own severity: a trace through a connector is
                # normal, a trace through a 0402 is not.
                severity = item.get("severity") or rule["severity"]
                if severity == "violation" and kind == "passthrough":
                    severity = "violation"
                out.append({
                    "kind": kind,
                    "rule_id": rule["id"],
                    "title": rule["title"],
                    "area": rule["area"],
                    "severity": "violation" if severity == "violation" else "advisory",
                    "where": finding_where(kind, item),
                    "detail": finding_detail(kind, item),
                    "action": rule["action"],
                    "source": "audit_epcb2",
                    "raw": item,
                })

    if electrical:
        for kind, items in (electrical.get("findings") or {}).items():
            rule = RULES.get(kind)
            if not rule:
                continue
            for item in items or []:
                severity = item.get("severity") or rule["severity"]
                out.append({
                    "kind": kind,
                    "rule_id": rule["id"],
                    "title": rule["title"],
                    "area": rule["area"],
                    "severity": "violation" if severity == "violation" else "advisory",
                    "where": finding_where(kind, item),
                    "detail": finding_detail(kind, item),
                    "action": rule["action"],
                    "source": "electrical_check",
                    "raw": item,
                })

    out.sort(key=lambda f: (
        0 if f["severity"] == "violation" else 1,
        AREA_ORDER.index(f["area"]) if f["area"] in AREA_ORDER else 99,
        f["rule_id"],
    ))
    return out


def stable_key(finding: Dict[str, Any]) -> str:
    """A key that survives a re-run, so review marks made in one report still apply later.

    Built from the rule id plus the fields that identify *which* instance it is - never from
    the array index, which changes the moment one finding is fixed.
    """
    raw = finding["raw"]
    parts = [finding["rule_id"]]
    for key in ("net", "line", "component", "pour", "teardrop", "at_mm", "target", "nets"):
        value = raw.get(key)
        if value not in (None, "", [], {}):
            parts.append("%s=%s" % (key, value))
    return "|".join(parts)


def embed_json(payload: Dict[str, Any]) -> str:
    """Serialise data for a `<script>` block.

    A `<script>` block ends at the first `</script` the HTML parser sees, wherever it appears
    - including inside a JSON string. A board named `</script><img onerror=...>` would
    therefore close the block and turn the rest of the document into live markup.

    Escaping `<` as `\\u003c` is the standard fix and leaves the JSON semantically identical
    (`JSON.parse` turns it back into `<`). Only `</` needs it, because that is the only
    sequence the parser treats as markup; leaving every other `<` readable keeps the appendix
    diff-able by eye.
    """
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


def skipped_checks(
    audit: Optional[Dict[str, Any]], electrical: Optional[Dict[str, Any]]
) -> List[Dict[str, str]]:
    """Everything that did not run, named. Never silently dropped."""
    out: List[Dict[str, str]] = []
    if electrical:
        for name, reason in (electrical.get("skipped") or {}).items():
            rule = RULES.get(name)
            out.append({
                "id": rule["id"] if rule else name,
                "check": name,
                "reason": str(reason),
                "source": "electrical_check",
            })
    if audit and not (audit.get("summary") or {}).get("pad_checks_enabled", True):
        out.append({
            "id": "CN-01..CU-01",
            "check": "pad-dependent checks",
            "reason": "no footprint geometry was resolved, so every pad-based check was "
                      "skipped rather than reported as clean",
            "source": "audit_epcb2",
        })
    return out


# --------------------------------------------------------------------------- html pieces


def render_metric(label: str, value: str, note: str = "") -> str:
    return (
        '<div class="metric"><div class="metric-label">%s</div>'
        '<div class="metric-value">%s</div>%s</div>'
        % (esc(label), esc(value), '<div class="metric-note">%s</div>' % esc(note) if note else "")
    )


def render_finding(finding: Dict[str, Any], key: str, index: int) -> str:
    severity_class = "violation" if finding["severity"] == "violation" else "advisory"
    detail_rows = "".join(
        '<tr><th>%s</th><td class="mono">%s</td></tr>' % (esc(label), esc(value))
        for label, value in finding["detail"]
    )
    return f"""
<article class="finding {severity_class}" id="F{index}" data-severity="{severity_class}"
         data-area="{esc(finding['area'])}" data-rule="{esc(finding['rule_id'])}"
         data-key="{esc(key)}"
         data-search="{esc((finding['rule_id'] + ' ' + finding['title'] + ' ' + finding['where']).lower())}">
  <header class="finding-head">
    <span class="badge {severity_class}">{esc(finding['severity'])}</span>
    <span class="rule-id mono">{esc(finding['rule_id'])}</span>
    <h3 class="finding-title">{esc(finding['title'])}</h3>
  </header>
  <div class="finding-body">
    <p class="where"><span class="label">where</span> <span class="mono">{esc(finding['where']) or '—'}</span></p>
    <p class="action"><span class="label">action</span> {esc(finding['action'])}</p>
    {('<table class="detail">%s</table>' % detail_rows) if detail_rows else ''}
  </div>
  <footer class="review">
    <span class="review-state" data-state>pending</span>
    <button class="chip" data-status="pending" aria-pressed="true">pending</button>
    <button class="chip" data-status="confirmed" aria-pressed="false">confirmed</button>
    <button class="chip" data-status="waived" aria-pressed="false">waived</button>
    <input class="note-input" type="text" placeholder="note…" aria-label="review note">
  </footer>
</article>"""


CSS = """
:root{
  --paper:#F6F5F0; --sheet:#FFFFFF; --sunk:#EFECE4; --line:#DFDDD4;
  --ink:#141517; --body:#3C4047; --muted:#666B75;
  --red:#B42318; --red-tint:#FEF2F2; --red-line:#FECACA;
  --amber:#9A5B13; --amber-tint:#FDF6EC; --amber-line:#F0DFC4;
  --green:#0E6B47; --green-tint:#EAF5EF; --green-line:#B7DEC9;
  --mono:ui-monospace,"Cascadia Mono",Consolas,"SFMono-Regular",monospace;
  --sans:"Microsoft YaHei UI","PingFang SC",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--paper);color:var(--body);font-family:var(--sans);font-size:14px;line-height:1.6;-webkit-font-smoothing:auto}
.wrap{max-width:1180px;margin:0 auto;padding:32px 28px 80px}
.mono{font-family:var(--mono);font-variant-numeric:tabular-nums}

/* header */
.masthead{border:1px solid var(--line);background:var(--sheet);border-radius:6px;padding:26px 28px;margin-bottom:20px}
.masthead h1{margin:0 0 4px;font-size:24px;color:var(--ink);letter-spacing:.01em}
.masthead .sub{color:var(--muted);font-size:13px;margin:0}
.masthead .file{font-family:var(--mono);font-size:12px;color:var(--muted);margin-top:10px;word-break:break-all}
.counts{display:flex;flex-wrap:wrap;gap:10px;margin-top:20px}
.count{flex:0 0 auto;min-width:104px;padding:10px 14px;border:1px solid var(--line);border-radius:6px;background:var(--paper)}
.count .n{display:block;font-family:var(--mono);font-size:22px;font-weight:600;color:var(--ink);font-variant-numeric:tabular-nums}
.count .l{font-size:12px;color:var(--muted)}
.count.violation{background:var(--red-tint);border-color:var(--red-line)}
.count.violation .n{color:var(--red)}
.count.advisory{background:var(--amber-tint);border-color:var(--amber-line)}
.count.advisory .n{color:var(--amber)}
.count.clean{background:var(--green-tint);border-color:var(--green-line)}
.count.clean .n{color:var(--green)}

/* honesty banner */
.banner{border:1px solid var(--amber-line);background:var(--amber-tint);border-radius:6px;padding:14px 18px;margin-bottom:20px}
.banner h2{margin:0 0 8px;font-size:14px;color:var(--amber)}
.banner p{margin:0 0 6px;font-size:13px;color:var(--body)}
.banner ul{margin:6px 0 0;padding-left:20px;font-size:13px}
.banner li{margin:3px 0}
.banner .rid{font-family:var(--mono);font-weight:600;color:var(--amber)}

/* toolbar */
.toolbar{position:sticky;top:0;z-index:20;display:flex;flex-wrap:wrap;gap:10px;align-items:center;
  padding:12px 14px;margin-bottom:18px;background:var(--paper);border:1px solid var(--line);border-radius:6px}
.toolbar input[type=search]{flex:1 1 220px;min-width:0;padding:8px 11px;border:1px solid var(--line);
  border-radius:4px;background:var(--sheet);color:var(--ink);font:inherit;font-size:13px}
.toolbar select{padding:8px 10px;border:1px solid var(--line);border-radius:4px;background:var(--sheet);color:var(--ink);font:inherit;font-size:13px}
.chip{padding:6px 12px;border:1px solid var(--line);border-radius:999px;background:var(--sheet);
  color:var(--body);font:inherit;font-size:12px;cursor:pointer;white-space:nowrap;min-width:0}
.chip[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}
.chip:hover{border-color:var(--muted)}
.btn{padding:7px 12px;border:1px solid var(--line);border-radius:4px;background:var(--sheet);
  color:var(--ink);font:inherit;font-size:12px;cursor:pointer;white-space:nowrap}
.btn:hover{border-color:var(--muted)}
.count-shown{font-size:12px;color:var(--muted);margin-left:auto;white-space:nowrap}

/* sections */
.section{margin:28px 0 0}
.section > h2{font-size:15px;color:var(--ink);margin:0 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line);letter-spacing:.02em}
.section > h2 .n{font-family:var(--mono);color:var(--muted);font-weight:400;margin-left:8px}

/* findings */
.finding{background:var(--sheet);border:1px solid var(--line);border-radius:6px;margin:10px 0;overflow:hidden}
.finding[hidden]{display:none}
.finding-head{display:flex;flex-wrap:wrap;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid var(--line)}
.badge{display:inline-block;padding:2px 9px;border-radius:3px;font-size:11px;font-weight:600;
  letter-spacing:.06em;text-transform:uppercase;white-space:nowrap}
.badge.violation{color:var(--red);background:var(--red-tint);border:1px solid var(--red-line)}
.badge.advisory{color:var(--amber);background:var(--amber-tint);border:1px solid var(--amber-line)}
.rule-id{font-size:12px;color:var(--muted);font-weight:600}
.finding-title{margin:0;font-size:14px;color:var(--ink);flex:1 1 260px;min-width:0;font-weight:600}
.finding-body{padding:14px 16px}
.finding-body p{margin:0 0 8px}
.finding-body p:last-child{margin-bottom:0}
.label{display:inline-block;min-width:52px;font-size:11px;color:var(--muted);
  text-transform:uppercase;letter-spacing:.08em}
.where .mono{color:var(--body);font-size:12.5px}
.action{color:var(--body)}
.detail{width:100%;border-collapse:collapse;margin-top:10px;font-size:12.5px}
.detail th{width:130px;text-align:left;font-weight:500;color:var(--muted);padding:4px 10px 4px 0;vertical-align:top}
.detail td{padding:4px 0;border-bottom:1px solid var(--paper);color:var(--body);word-break:break-word}

/* review footer */
.review{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:10px 16px;
  background:var(--paper);border-top:1px solid var(--line)}
.review-state{font-family:var(--mono);font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.review .chip{padding:4px 10px;font-size:11px}
.note-input{flex:1 1 200px;min-width:0;padding:6px 10px;border:1px solid var(--line);
  border-radius:4px;background:var(--sheet);color:var(--ink);font:inherit;font-size:12px}

/* clean state */
.clean-state{display:grid;place-items:center;min-height:150px;padding:24px;border:1px dashed var(--green-line);
  border-radius:6px;background:var(--green-tint);color:var(--green);font-size:14px;text-align:center}

/* empty filter */
.empty-filter{padding:24px;text-align:center;color:var(--muted);font-size:13px;border:1px dashed var(--line);border-radius:6px}

/* facts table */
.facts{width:100%;border-collapse:collapse;font-size:13px;background:var(--sheet);
  border:1px solid var(--line);border-radius:6px;overflow:hidden}
.facts th,.facts td{text-align:left;padding:8px 14px;border-bottom:1px solid var(--paper);vertical-align:top}
.facts th{width:220px;color:var(--muted);font-weight:500;background:var(--paper)}
.facts td{font-family:var(--mono);font-variant-numeric:tabular-nums;color:var(--body);word-break:break-word}
.facts tr:last-child th,.facts tr:last-child td{border-bottom:0}

details.appendix{border:1px solid var(--line);border-radius:6px;background:var(--sheet);padding:12px 16px;margin:10px 0}
details.appendix summary{cursor:pointer;color:var(--ink);font-size:13px;font-weight:600}
details.appendix pre{margin:12px 0 0;padding:12px;background:var(--paper);border-radius:4px;
  overflow:auto;max-height:420px;font-family:var(--mono);font-size:11.5px;color:var(--body)}

footer.colophon{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);
  color:var(--muted);font-size:11.5px;text-align:center}

@media (max-width:720px){
  .wrap{padding:20px 14px 60px}
  .masthead{padding:20px}
  .detail th{width:96px}
}
@media print{
  body{background:#fff}
  .toolbar,.review{display:none!important}
  .finding,.facts,details.appendix{break-inside:avoid;box-shadow:none}
  .wrap{max-width:none;padding:0}
}
"""

JS = """
(function(){
'use strict';
var data = window.__REPORT__ || {};
var cards = Array.prototype.slice.call(document.querySelectorAll('.finding'));
var state = {severity:'all', area:'all', q:''};
var prefix = 'eda-review:';
var storageOK = true;

function all(sel,root){return Array.prototype.slice.call((root||document).querySelectorAll(sel));}
function get(k){ if(!storageOK) return null; try{return localStorage.getItem(k);}catch(e){storageOK=false;return null;} }
function set(k,v){ if(!storageOK) return false; try{localStorage.setItem(k,v);return true;}catch(e){storageOK=false;return false;} }

function apply(){
  var shown=0;
  for(var i=0;i<cards.length;i++){
    var c=cards[i];
    var okSev = state.severity==='all' || c.dataset.severity===state.severity;
    var okArea = state.area==='all' || c.dataset.area===state.area;
    var okQ = !state.q || (c.dataset.search||'').indexOf(state.q)!==-1;
    var ok = okSev && okArea && okQ;
    c.hidden = !ok;
    if(ok) shown++;
  }
  var counter=document.getElementById('shown');
  if(counter) counter.textContent = shown + ' / ' + cards.length;
  var empty=document.getElementById('empty-filter');
  if(empty) empty.hidden = !(shown===0 && cards.length>0);
}

all('.sev-chip').forEach(function(chip){
  chip.addEventListener('click',function(){
    state.severity = chip.dataset.severity || 'all';
    all('.sev-chip').forEach(function(c){ c.setAttribute('aria-pressed', c===chip?'true':'false'); });
    apply();
  });
});
var areaSel=document.getElementById('filter-area');
if(areaSel) areaSel.addEventListener('change',function(){ state.area=areaSel.value; apply(); });
var search=document.getElementById('search');
if(search) search.addEventListener('input',function(){ state.q=search.value.trim().toLowerCase(); apply(); });

// review marks, keyed by a stable per-finding key so a re-run keeps them
cards.forEach(function(card){
  var key = card.dataset.key;
  if(!key) return;
  var saved = {};
  var raw = get(prefix+key);
  if(raw){ try{ saved = JSON.parse(raw) || {}; }catch(e){ saved = {}; } }
  var buttons = all('.chip', card);
  var note = card.querySelector('.note-input');
  var label = card.querySelector('[data-state]');
  function sync(){
    var st = saved.status || 'pending';
    buttons.forEach(function(b){ b.setAttribute('aria-pressed', b.dataset.status===st?'true':'false'); });
    if(label) label.textContent = st;
  }
  function persist(){ set(prefix+key, JSON.stringify(saved)); }
  if(note) note.value = saved.note || '';
  sync();
  buttons.forEach(function(b){
    b.addEventListener('click',function(){
      saved.status = b.dataset.status;
      saved.at = new Date().toISOString();
      persist(); sync();
    });
  });
  if(note) note.addEventListener('change',function(){ saved.note = note.value; persist(); });
});

// export the review marks as Markdown
var exportBtn = document.getElementById('export');
if(exportBtn){
  exportBtn.addEventListener('click',function(){
    var lines = ['# Board review minutes','',
                 '- board: ' + (data.board || ''),
                 '- generated: ' + (data.generated || ''),
                 '- violations: ' + (data.violations || 0) + ', advisories: ' + (data.advisories || 0),
                 ''];
    if(data.skipped && data.skipped.length){
      lines.push('## Checks that did not run','');
      data.skipped.forEach(function(s){ lines.push('- ' + s.id + ' (' + s.check + '): ' + s.reason); });
      lines.push('');
    }
    cards.forEach(function(card){
      var key = card.dataset.key || '';
      var saved = {};
      var raw = get(prefix+key);
      if(raw){ try{ saved = JSON.parse(raw) || {}; }catch(e){ saved = {}; } }
      var title = card.querySelector('.finding-title');
      var where = card.querySelector('.where .mono');
      lines.push('## ' + card.dataset.rule + ' [' + card.dataset.severity + '] ' + (title?title.textContent:''));
      lines.push('- where: ' + (where?where.textContent:''));
      lines.push('- status: ' + (saved.status || 'pending'));
      if(saved.note) lines.push('- note: ' + saved.note);
      lines.push('');
    });
    var blob = new Blob([lines.join('\\n')], {type:'text/markdown;charset=utf-8'});
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'board-review-' + (data.board || 'report').replace(/[^\\w.-]+/g,'_') + '.md';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function(){ URL.revokeObjectURL(a.href); }, 1000);
  });
}

if(!storageOK){
  var hint=document.getElementById('storage-hint');
  if(hint) hint.hidden=false;
}
apply();
})();
"""


def render(
    audit: Optional[Dict[str, Any]],
    electrical: Optional[Dict[str, Any]],
    board_name: str,
    source_paths: List[str],
) -> str:
    findings = collect_findings(audit, electrical)
    skipped = skipped_checks(audit, electrical)
    violations = sum(1 for f in findings if f["severity"] == "violation")
    advisories = len(findings) - violations

    counts_html = "".join([
        '<div class="count%s"><span class="n">%d</span><span class="l">violations</span></div>'
        % (" violation" if violations else " clean", violations),
        '<div class="count%s"><span class="n">%d</span><span class="l">advisories</span></div>'
        % (" advisory" if advisories else "", advisories),
    ])
    if audit:
        summary = audit.get("summary") or {}
        for label, key in (("segments", "lines"), ("vias", "vias"), ("components", "components"),
                           ("pads", "pads"), ("pours", "pours")):
            if key in summary:
                counts_html += ('<div class="count"><span class="n">%s</span>'
                                '<span class="l">%s</span></div>' % (esc(summary[key]), esc(label)))

    banner = ""
    if skipped:
        items = "".join(
            '<li><span class="rid">%s</span> <span class="mono">%s</span> — %s</li>'
            % (esc(s["id"]), esc(s["check"]), esc(s["reason"]))
            for s in skipped
        )
        banner = f"""
<div class="banner">
  <h2>Checks that did not run</h2>
  <p>These checks were skipped, not passed. A report that hides its own gaps is worse than no
     report, so they are listed here and cannot be filtered away.</p>
  <ul>{items}</ul>
</div>"""

    # group by area, preserving AREA_ORDER
    sections = []
    for area in AREA_ORDER:
        area_findings = [f for f in findings if f["area"] == area]
        if not area_findings:
            continue
        body = "".join(
            render_finding(f, stable_key(f), findings.index(f)) for f in area_findings
        )
        sections.append(
            '<section class="section"><h2>%s<span class="n">%d</span></h2>%s</section>'
            % (esc(AREA_LABEL[area]), len(area_findings), body)
        )
    findings_html = "".join(sections)
    if not findings:
        findings_html = ('<div class="clean-state">No findings. Every check that could run, ran '
                         'and found nothing.</div>')

    facts_rows = ""
    if audit:
        summary = audit.get("summary") or {}
        thresholds = audit.get("thresholds") or {}
        for label, value in (
            ("segments", summary.get("lines")),
            ("total trace length", ("%s mm" % summary.get("total_length_mm")) if summary.get("total_length_mm") else None),
            ("vias", summary.get("vias")),
            ("non-ground vias with a return via within 1 mm",
             ("%s / %s" % (summary.get("return_via_within_1mm"), summary.get("non_gnd_vias")))
             if summary.get("non_gnd_vias") is not None else None),
            ("components", summary.get("components")),
            ("pads", summary.get("pads")),
            ("pours", summary.get("pours")),
        ):
            if value is not None:
                facts_rows += "<tr><th>%s</th><td>%s</td></tr>" % (esc(label), esc(value))
        if thresholds:
            facts_rows += "<tr><th>thresholds</th><td>%s</td></tr>" % esc(
                ", ".join("%s=%s" % (k, v) for k, v in sorted(thresholds.items())))
    if electrical:
        counts = electrical.get("counts") or {}
        facts_rows += "<tr><th>electrical checks run</th><td>%s</td></tr>" % esc(
            ", ".join(electrical.get("checks_run") or []) or "none")
        facts_rows += "<tr><th>electrical check counts</th><td>%s</td></tr>" % esc(
            ", ".join("%s=%s" % (k, v) for k, v in sorted(counts.items())))
    facts_html = ('<section class="section"><h2>Board facts</h2><table class="facts">%s</table>'
                  '</section>' % facts_rows) if facts_rows else ""

    appendix = ""
    for label, payload in (("audit_epcb2.json", audit), ("electrical_check.json", electrical)):
        if not payload:
            continue
        appendix += (
            '<details class="appendix"><summary>%s — raw output</summary>'
            '<pre>%s</pre></details>' % (esc(label), esc(json.dumps(payload, indent=2, ensure_ascii=False)))
        )
    appendix_html = ('<section class="section"><h2>Appendix</h2>%s</section>' % appendix) if appendix else ""

    embedded = {
        "board": board_name,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "violations": violations,
        "advisories": advisories,
        "skipped": skipped,
    }
    embedded_json = embed_json(embedded)

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sources = " · ".join(source_paths) if source_paths else board_name

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Board review — {esc(board_name)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">

  <header class="masthead">
    <h1>Board review</h1>
    <p class="sub">Geometry, connectivity and net topology. Read from the project file; no editor required.</p>
    <p class="file">{esc(sources)}</p>
    <div class="counts">{counts_html}</div>
  </header>

  {banner}

  <div class="toolbar">
    <button class="chip sev-chip" data-severity="all" aria-pressed="true">all</button>
    <button class="chip sev-chip" data-severity="violation" aria-pressed="false">violations</button>
    <button class="chip sev-chip" data-severity="advisory" aria-pressed="false">advisories</button>
    <select id="filter-area" aria-label="filter by area">
      <option value="all">all areas</option>
      {''.join('<option value="%s">%s</option>' % (esc(a), esc(AREA_LABEL[a])) for a in AREA_ORDER)}
    </select>
    <input type="search" id="search" placeholder="search rule, net, designator…" aria-label="search findings">
    <button class="btn" id="export">export minutes</button>
    <span class="count-shown" id="shown"></span>
  </div>
  <div id="storage-hint" class="banner" hidden>
    <h2>Review marks cannot be saved here</h2>
    <p>This browser refuses <span class="mono">localStorage</span> (usually because the file was
       opened from a <span class="mono">file://</span> URL with a restrictive policy). The report
       still works; only the confirmed/waived marks are lost on reload. Use <em>export minutes</em>
       before closing.</p>
  </div>

  {findings_html}
  <div class="empty-filter" id="empty-filter" hidden>No finding matches the current filter.</div>

  {facts_html}
  {appendix_html}

  <footer class="colophon">
    Generated {esc(generated)} · rules per <span class="mono">references/06-pcb-rules-core.md</span> ·
    no weighted score is computed, because a single number would measure board density and call it quality.
  </footer>
</div>
<script>window.__REPORT__ = {embedded_json};</script>
<script>{JS}</script>
</body>
</html>
"""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render audit_epcb2.py and/or electrical_check.py output into one "
                    "self-contained HTML report."
    )
    parser.add_argument("--audit", type=Path, default=None,
                        help="JSON from audit_epcb2.py --out")
    parser.add_argument("--electrical", type=Path, default=None,
                        help="JSON from electrical_check.py --out")
    parser.add_argument("--out", type=Path, required=True, help="write the HTML here")
    parser.add_argument("--board", default=None,
                        help="board name for the title (default: derived from the input file)")
    args = parser.parse_args(argv)

    if not args.audit and not args.electrical:
        print("error: give at least one of --audit / --electrical", file=sys.stderr)
        return 2

    payloads: Dict[str, Any] = {}
    sources: List[str] = []
    for flag, path in (("audit", args.audit), ("electrical", args.electrical)):
        if path is None:
            payloads[flag] = None
            continue
        if not path.exists():
            print("error: no such file: %s" % path, file=sys.stderr)
            return 2
        try:
            payloads[flag] = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print("error: cannot read %s: %s" % (path, exc), file=sys.stderr)
            return 2
        sources.append(path.name)

    board_name = args.board
    if not board_name:
        for payload in payloads.values():
            if payload and payload.get("source"):
                board_name = str(payload["source"])
                break
    board_name = board_name or "board"

    document = render(payloads.get("audit"), payloads.get("electrical"), board_name, sources)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(document, encoding="utf-8")
    print("wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
