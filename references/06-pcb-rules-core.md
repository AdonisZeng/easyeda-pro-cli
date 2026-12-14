# PCB review rules — core geometry and connectivity

A rule set you can act on, not a style guide. Every rule here is written so that a finding
can be turned into one sentence with a net, a designator and a coordinate in millimetres —
because "improve the ground plane" is not a task an agent can execute, and "move C14.2 from
(21.97, 22.99) by 0.4 mm" is.

## How to read the labels

| Label | Meaning |
| --- | --- |
| 【官】 | Stated by the vendor or a standards body. Source named inline. |
| 【测】 | Measured by this skill against real boards on a named client version. The number is reproducible with the scripts in `scripts/`. |
| 【惯】 | Industry practice or fab-house process capability. True for common processes, not universal — check the specific fab's capability page before treating it as a hard limit. |

Where a threshold is 【惯】, it is a starting point, not a verdict. Where it is 【测】, the
distribution was actually sampled and the number in the rule is where the population
separates, not where it looked round.

## Rule IDs

Stable IDs matter more than they look. A finding that says `CN-01` can be referenced in a
review, a commit message and a re-run report; a finding that says "there is a dangling trace"
cannot be diffed. The scheme is `AREA-NN`:

| Prefix | Area | Checked by |
| --- | --- | --- |
| `GE` | geometry / drafting | `scripts/audit_epcb2.py` (offline) |
| `CN` | connectivity | `scripts/audit_epcb2.py` (offline) |
| `CU` | copper structure | `scripts/audit_epcb2.py` (offline) |
| `DF` | design for manufacture | `scripts/audit_epcb2.py` + official DRC |
| `EL` | electrical integrity / net topology | `scripts/electrical_check.py` (offline) + official DRC + `scripts/verify_pcb.js` |

## The two gates

Before any rule below matters, two gates decide whether a board is even in scope.

**Gate 1 — strict DRC passes.** 【官】 `pcb_Drc.check(true, false, true)` with
`strict: true`. A board that fails strict DRC has a real clearance, width or hole problem,
and reviewing its 45-degree corners is a waste of everyone's time. Run
`python scripts/verify_pcb.py --project <board.eprj3>` and stop if it exits non-zero: that
script exits 0 only for the verdict `drc_passed`, so a zero exit already means the gate held.

**Gate 2 — no unrouted ratlines.** 【官】 `PCB_Document.getRatlines()` returns the remaining
airwires. A non-zero count means the netlist is not implemented, and every connectivity
finding below is noise on top of a board that is not finished. `save()` should refuse to run
until this is zero; see the hard gate in `SKILL.md`.

Only then do the geometry rules produce signal.

---

## GE — geometry and drafting

These are drafting hygiene. None of them affects whether the board works; all of them affect
whether a human can read it, and unreadable copper is where mistakes hide.

### GE-01 · Off-angle segment
**Catches** a trace whose angle is not a multiple of 45°.
**Why** 【惯】 Every PCB house etches at some angle; a 7° segment is what happens when
someone drags a vertex with the grid off. It also makes length matching meaningless and
turns every subsequent edit into a re-route.
**Threshold** 1° tolerance.
**Severity** blocking.
**Check** `audit_epcb2.py` → `non_45`.

### GE-02 · Long diagonal
**Catches** a 45° segment longer than 3 mm.
**Why** 【惯】 A 45° segment is a corner, not a routing strategy. Anything longer is usually
a lazy shortcut that ignores the return path and blocks the layer underneath.
**Threshold** 3.0 mm (`--long-diagonal-mm`).
**Severity** blocking.
**Check** `audit_epcb2.py` → `long_diagonal`.

### GE-03 · Fragment
**Catches** a segment shorter than 0.5 mm.
**Why** 【惯】 Drag residue. A 0.2 mm stub is invisible in the editor, is a DRC risk at every
clearance rule, and carries no current worth modelling.
**Threshold** 0.5 mm (`--fragment-mm`).
**Severity** blocking.
**Check** `audit_epcb2.py` → `fragment`.

### GE-04 · T-junction
**Catches** a point where one net branches three ways on one layer.
**Why** 【惯】 Three copper paths meeting at one point is a current-crowding node and, on a
high-speed net, an impedance discontinuity that no simulator will show you because the model
has two ports.
**Severity** blocking.
**Check** `audit_epcb2.py` → `t_junction`.

### GE-05 · Trace through a component body
**Catches** a trace crossing a component's own footprint centre on the component's layer.
**Why** 【惯】 Under a two-pad passive this is fine (the part is flat). Under a body with a
metal can, a shield or a thermal pad it is a short waiting to happen.
**Threshold** 0.35 mm from the body centre (`--passthrough-mm`).
**Severity** blocking for 2-pad bodies, advisory otherwise.
**Check** `audit_epcb2.py` → `passthrough` (`passthrough_violation` / `passthrough_advisory`).

---

## CN — connectivity

These are the checks official DRC cannot do, because the netlist is satisfied while the
copper is not. They are the reason this skill exists.

### CN-01 · Dangling stub
**Catches** a trace end whose copper reaches no same-net copper at all.
**Why** An antenna. It couples noise, it fails EMC, and it is invisible in a schematic. It
is also the most common residue of a deleted component: the part goes, the trace stays.
**Threshold** an endpoint counts as connected when it reaches a same-net pad, via, trace or
pour within the trace's half-width plus 0.5 mm.
**Severity** blocking.
**Check** `audit_epcb2.py` → `dangling`.

> **Measured.** 【测】 On a 6-layer, 1352-segment, 133-component board that passes strict
> DRC, this check reports **0** when the pad transform is right and **124** when the
> bottom-side pads are mirrored on the wrong axis. If you ever see a sudden jump here,
> suspect the transform before you suspect the board — run `--agreement` and check it is
> ≈99%.

### CN-02 · Side kiss
**Catches** a trace end that overlaps another trace's copper but whose centreline stops short
of the other centreline.
**Why** The netlist says connected because the copper touches. One drag of either segment
breaks it, the joint is unreadable, and the current path has a notch that no one modelled.
**Threshold** copper overlap ≤ 0.02 mm beyond the two half-widths, and only when the
approach lands mid-segment (projection 0.05–0.95). An end-to-end approach is a corner, not
a kiss.
**Severity** advisory.
**Check** `audit_epcb2.py` → `side_kiss`.

> **Measured.** 【测】 The naive version of this rule ("cap overlaps another trace") reports
> **1715** findings on a clean board — every parallel bus is a false positive. Restricting to
> mid-segment approaches takes it to **4**. Anything above ~20 on a dense board means the
> rule is firing on bus routing again.

### CN-03 · Rim stop
**Catches** a trace that enters a pad and stops within 0.12 mm of the pad edge.
**Why** 【惯】 A trace that grazes a pad's rim has an electrical connection and a marginal
mechanical one. It also means the designer was routing to the pad's edge, not its centre,
which is the signature of a hand-placed part that was later rotated.
**Threshold** penetration depth < 0.12 mm.
**Severity** advisory.
**Check** `audit_epcb2.py` → `off_center`.

> **Measured.** 【测】 Penetration depth, not centre offset, is the discriminator. On a clean
> board, 428 terminations inside same-net pads have a median penetration of 0.55 mm and a 5th
> percentile of 0.15 mm. A centre-offset rule was tried first and reported **172** findings
> on that same board, because a SOIC pad is 0.28 × 1.1 mm — a perfectly normal entry near one
> end is 0.55 mm from the centre. The rim rule reports 16.

> **Vias are excluded on purpose.** A via is a plated barrel with an annular ring; entering
> it anywhere in the ring is a full connection. Flagging vias added 16 more findings on a
> clean board, all of them normal routing.

### CN-04 · Duplicate segment
**Catches** two segments with identical endpoints on the same net and layer.
**Why** Double copper. It doubles the effective width on that span, breaks any impedance
target silently, and usually means an edit was applied twice.
**Severity** advisory.
> **Why not blocking.** Doubling the width on a power neck is a legitimate, if ugly, way to
> meet a current target, and a duplicated segment is never a connectivity risk — the netlist
> is right either way. It is reported because it is usually an accident, not because it is
> always wrong. The script's `blocking` list is the authority; this paragraph explains it.
**Check** `audit_epcb2.py` → `duplicate`.

### CN-05 · Unrouted ratline
**Catches** a net in the netlist with no copper path.
**Why** The board is not finished.
**Severity** blocking.
**Check** 【官】 `PCB_Document.getRatlines({net, cursor, limit})` (client ≥ 4.1.93), or
`pcb_Drc.check` with the unrouted rule enabled. `scripts/verify_pcb.js` reports the count.

---

## CU — copper structure

### CU-01 · Via inside a small SMD passive pad
**Catches** a via inside a non-plated pad of a two-pad passive whose pad is ≤ 1.6 mm on its
long side.
**Why** 【惯】 The via barrel is a hole in the middle of the solder joint. Unless the via is
plugged and capped, solder wicks through it and the joint starves. On a 0402 the whole pad
is 0.8 mm; the via leaves almost no joint area.
**Severity** advisory. 【惯】 JLCPCB plugs vias free of charge at 6 layers and above, and as a
paid option below that — so this is a process question, not a defect.
**Check** `audit_epcb2.py` → `via_in_pad`.

> **Measured.** 【测】 Restricting to `npads == 2` and pad ≤ 1.6 mm gives **5** findings on a
> clean board. The unrestricted version ("any via inside any pad") gives **26**, and 21 of
> those are QFN thermal pads and BGA fanout vias, which are deliberate. Always restrict this
> rule to passives.

### CU-02 · Wide trace buried in a pour
**Catches** a trace ≥ 0.45 mm wide whose centreline is entirely inside a same-net solid pour,
with neither end on a pad or via.
**Why** 【惯】 Redundant copper that adds nothing, blocks the pour's thermal relief, and makes
the pour's actual current path impossible to read.
**Severity** advisory.
**Check** `audit_epcb2.py` → `buried_track`.

> **Measured.** 【测】 The end-on-a-pad-or-via exclusion is essential: without it, the clean
> board reports 8 findings, and all 8 turn out to be necks between a pad and a via that the
> pour does not actually bridge. With the exclusion the count is 0. A wide trace inside its
> own pour is only redundant when the pour carries the connection by itself.

### CU-03 · Nested duplicate pour
**Catches** a pour entirely contained by a larger pour of the same net and layer.
**Why** Two pours on one net in one region fight over the same copper. The renderer shows one
of them; the DRC may check the other. The result is a board that looks different in the
editor and in the Gerber.
**Threshold** bounding box contained within 0.05 mm and area strictly smaller.
**Severity** blocking.
**Check** `audit_epcb2.py` → `nested_pour`.

### CU-04 · Orphan teardrop
**Catches** a teardrop whose `refs` no longer resolve to a live primitive.
**Why** 【官】 The API documentation for `TPcbTeardrop` states the editor removes teardrops
automatically when the primitives they reference are deleted, `keepTear` excepted — so an
orphan means either a file edited outside the editor or a `keepTear` primitive whose anchor
is gone.
**Resolution** a ref is live if it is a record id, **or** if it is a composite
`<componentId><localPadId>` whose owning component still exists. Checking only record ids
reports every pad teardrop as an orphan.
**Severity** blocking.
> **Why blocking.** An orphan teardrop means the file was edited outside the editor, or a
> `keepTear` primitive outlived its anchor. Either way the file no longer describes what the
> editor would have produced, and every later check is reading a state the editor cannot
> reproduce. The defect is cheap to fix but expensive to *trust past*.
**Check** `audit_epcb2.py` → `orphan_teardrop`.

### CU-05 · Return via distance
**Catches** a ground via more than 1 mm from the nearest other ground via.
**Why** 【惯】 Return current follows the path of least impedance, which at high frequency is
directly under the signal. A ground pour with one via in the corner is an antenna, not a
reference plane.
**Threshold** 1.0 mm, reported as a count and a ratio, not a violation list.
**Check** `audit_epcb2.py` → `summary.return_via_within_1mm` / `summary.non_gnd_vias`.

---

## DF — design for manufacture

Official DRC covers clearance, width and hole rules. These are the ones it does not.

| ID | Catches | Threshold 【惯】 | Severity |
| --- | --- | --- | --- |
| DF-01 | Annular ring below the fab's minimum | ≥ 0.13 mm for a 1 oz 2-layer board; ≥ 0.10 mm at 4+ layers with a good fab | blocking |
| DF-02 | Drill aspect ratio too deep | depth : diameter ≤ 8:1 standard, ≤ 10:1 with a premium fab | blocking |
| DF-03 | Solder mask web too thin between pads | ≥ 0.10 mm; below that the fab merges the openings | advisory |
| DF-04 | Silkscreen over an exposed pad | any overlap | advisory |
| DF-05 | Copper closer to the board edge than the route tolerance | ≥ 0.20 mm to a routed edge, ≥ 0.30 mm to a V-score | blocking |
| DF-06 | Via in a thermal pad without plugging | any | advisory (process question) |

DF-01 through DF-06 are all answered by the official DRC on a current client except DF-04,
DF-06 and the edge rule, which depend on the fab's process. 【官】 `pcb_Drc.check` with
`strict: true` covers annular ring, drill size and clearance; use it first and use these only
for what it does not report.

---

## EL — electrical integrity

These need a netlist-aware check rather than a geometry check, and are the boundary of what
this skill does offline. Listed so the boundary is explicit rather than implied.

| ID | Catches | Where |
| --- | --- | --- |
| EL-01 | Net with a single pin (a net that goes nowhere) | **`scripts/electrical_check.py`** — automated |
| EL-02 | Differential pair length mismatch | `PCB_Document` net length + manual |
| EL-03 | Reference plane split under a signal | requires stackup + pour inspection |
| EL-04 | Decoupling capacitor too far from its pin | requires the schematic's intent |
| EL-05 | Current density above the trace's rating | requires a current estimate you do not have |
| EL-06 | Two net names that fold to the same string | **`scripts/electrical_check.py`** — automated |
| EL-07 | A 0R jumper that is shorted or bridges two grounds | **`scripts/electrical_check.py`** — automated |
| EL-08 | A supply net carried only by traces while other nets are poured | **`scripts/electrical_check.py`** — automated |
| EL-09 | A pour whose net no pad on the board uses | **`scripts/electrical_check.py`** — automated |

**EL-01 and EL-06 through EL-09 are automated** in `scripts/electrical_check.py`; it reads the
same `.epcb2` as `audit_epcb2.py` and needs no editor. Run it before the geometry audit: a
topology finding usually explains a cluster of geometry findings, not the other way round.

**EL-02 through EL-05 are not automated here.** Do not claim they were checked. If a review
needs them, say which ones were skipped and why — a review that quietly omits half its scope
is worse than one that names its limits. `electrical_check.py` follows the same discipline
internally: a check whose input is missing reports `skipped` with a reason and never appears
in `checks_run`.

### What is *not* decidable from a `.epcb2`

The review skill published by the vendor (`easyeda-schematic-review-skill`) carries 55 rules
keyed on **pin names** — "is EN pulled to a default level", "is that electrolytic reversed",
"does the flyback diode point the right way", "are the connector's power pins all wired".
Those are good rules and they cannot run here: a `.epcb2` `PAD` record carries `num` and never
a name, so a pin's *function* is simply absent from the file. Any check that inferred "pin 5
is EN" from the number would be inventing evidence, and it would be right just often enough
to be trusted and wrong often enough to hurt.

Those checks belong on the schematic side, where `sch_SourcePin.getGeometry()` and the symbol
carry the name, or on a netlist exported from the editor
(`sch_ManufactureData.getNetlistFile`). Say so when a review is asked for one of them; do not
approximate it from pad numbers.

---

## Reporting a finding

Every finding, from any rule, carries the same four fields. This is the contract; a finding
missing one of them is not actionable and should not be reported.

```
rule        CN-01
severity    blocking
where       net GND, U8.3, (52.53, 15.72) mm, Top Layer
action      delete the 1.04 mm stub from (52.53, 15.72) to (53.57, 15.72)
```

The `action` must be executable without further questions. "Check the ground plane" is not
an action. "Move C14.2 by 0.4 mm toward the IC" is.

## What not to do

**Do not compute a weighted score.** It is tempting — one number, easy to compare, easy to
put in a report. It is also meaningless: a dense board has more 45° corners than a sparse
one, so the score measures density, not quality. Worse, it invites optimising the score
instead of the board. A published rule set in this space weights "noise vertices" at 300
and "45° bends" at 50; on a real board those two counts were identical (967 and 967), so the
same corner was charged twice and the two weights together were 69% of the total. The score
was measuring one thing and reporting another.

Report counts, report findings, and compare the same board before and after a change
(`--baseline`). That comparison is honest because both sides use the same rules.

**Do not repair by nudging coordinates.** If a repair attempt does not reduce the violation
count, the next attempt is a guess. `scripts/triage_drc.py` enforces this: two attempts
without a strict reduction trips the breaker and the advice changes from "continue" to "rip
up the area and change the structure". Structural changes are decisions; coordinate nudges
are not.
