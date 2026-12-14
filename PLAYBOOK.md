# Playbook: engineering practice around the CLI

**This file is not vendor text.** Everything under `references/` is the EasyEDA Pro guide
reproduced verbatim and carries a URL, a retrieval date and a SHA-256 in its header. This
file is the opposite: field notes from driving real boards through this CLI, plus a small
amount of PCB engineering judgement that the vendor document does not contain. If a
statement here disagrees with `--help`, `doc api` or the client itself, the client wins and
this file is wrong.

Read it when the task is "build, fix or review an actual board", not "learn the CLI".

---

## 1. A clean DRC is the floor, not the finish line

Official DRC answers exactly one question: *is this board electrically legal* - connectivity,
clearance, drill. It says nothing about whether a person can review, rework or manufacture
it.

Measured on a real 6-layer motor-drive board (`FOC_LL`, 62 x 42 mm, 133 components, 1352
segments) that passes strict DRC with `passed: true`:

| Check | Result |
| --- | --- |
| `pcb_Drc.check(true, false, false)` | `passed: true` |
| Copper pours rebuilt | 29 |
| Segments shorter than 0.5 mm | 0 |
| Non-45-degree segments | 0 |
| T junctions | 0 |
| Traces through a two-pad body centre | 0 |

That board is genuinely clean. But an earlier revision of the same board family - published
by the `lceda-layout-skill` project, also reported as passing strict DRC - audits at 725
sub-0.5 mm fragments, 48 right-angle corners, 12 acute fold-backs, 18 T junctions and 8
traces crossing component bodies, over 1834 segments. Those are not DRC errors. They are
the difference between "the netlist is right" and "someone can build this".

That figure set is a claim from that project's published `audit.json`, not something
measured here; the numbers in section 10 are the ones measured on this machine.

So: after a clean DRC, say "DRC passed". Do not say "the board is done". If the user asked
for something they intend to fabricate, run the geometry audit in section 3 as well, and
report both numbers.

---

## 2. The verification loop

```text
open (headless) -> wait for project tree -> open PCB document -> wait for document ready
    -> rebuild copper pours -> strict DRC -> [geometry audit on the .epcb2]
    -> close session -> report verdict + numbers
```

`scripts/verify_pcb.py` implements the editor half; `scripts/audit_epcb2.py` implements the
file half. The order matters, and every step below is a barrier, not a sleep.

1. **Wait for the project tree before reading it.** `DMT_Project.waitForReady()` blocks
   until the tree is built. A cold headless session can return zero PCBs for several
   seconds; polling `getAllPcbsInfo()` in a loop is how you ride that out without guessing
   a duration.
2. **Open the PCB document.** `DMT_EditorControl.openDocument(pcbUuid)` returns a tab id.
   DRC, pour rebuild and netlist reads act on the *open and active* document - without this
   step they fail with a message about the topic having no subscriber in that canvas.
3. **Wait for the document, not a fixed number of seconds.**
   `waitForDocumentReady(tabId)` returns a boolean; `false` means "not ready", and a lazy
   tab will never load until it is activated, so activate once and wait again. A
   `setTimeout(4000)` here is a bet that the machine is fast enough.
4. **Rebuild copper, tolerantly.** `pcb_PrimitivePour.rebuildAllCopperRegions()` is BETA
   (client >= 4.1.103) and *throws* - rather than returning an empty array - when the
   canvas is not active. Wrap it, report the error, and keep going: a stale pour makes the
   DRC numbers stale too, and the report needs to say so.
5. **Strict DRC.** `pcb_Drc.check(true, false, false)` is the boolean gate. On failure call
   `pcb_Drc.checkDetailed({ includeGroups: true })` for the violations.
6. **Close the session you opened.** `session close --session <id> --destroy`. If it does
   not close, `session abort --session <id>` is the only way to drop a stuck one - it loses
   unsaved edits, which is acceptable for a session you opened yourself and never acceptable
   for one the user opened.

Two details that are easy to get wrong:

- **`checkDetailed` can return an incomplete result.** `failedItems > 0` means some rules
  did not run. Treat that as "not checked", not "clean". The client throws
  `INCOMPLETE_RESULT` in the same situation.
- **The verbose form of `check` is grouped.** `check(true, false, true)` returns a tree
  whose top-level length is the number of *categories*, not the number of errors. Counting
  it as errors under-reports by an order of magnitude. Use `checkDetailed` when you need a
  count.

---

## 3. The geometry audit, and why it has no score

`scripts/audit_epcb2.py` reads a `.epcb2` file without opening the editor and reports counts.
The full rule catalogue, with the measurement behind each threshold, is
`references/06-pcb-rules-core.md`; this is the operational summary.

Drafting checks - they need only the trace geometry:

| Check | What it catches | Threshold | Blocks? |
| --- | --- | --- | --- |
| `non_45` | arbitrary-angle segments | 1 degree from 0/45/90/135/180 | yes |
| `long_diagonal` | a 45-degree segment used as a shortcut instead of a chamfer | > 3.0 mm | yes |
| `fragment` | drag residue | < 0.5 mm | yes |
| `t_junction` | one net branching three ways at a point on one layer | degree >= 3 | yes |
| `passthrough` | a trace through a two-pad part's centre | 0.35 mm | yes for 2-pad bodies, advisory otherwise |

Connectivity and copper checks - these need pads, vias and pours resolved to real geometry:

| Check | What it catches | Threshold | Blocks? |
| --- | --- | --- | --- |
| `dangling` | a trace end reaching no same-net copper | half-width + 0.5 mm | yes |
| `duplicate` | two segments with identical endpoints on one net and layer | exact | yes |
| `nested_pour` | a pour entirely inside a larger pour of the same net and layer | bbox + 0.05 mm | yes |
| `orphan_teardrop` | a teardrop whose refs no longer resolve | any | yes |
| `side_kiss` | copper overlap without a centreline connection | overlap <= 0.02 mm | no |
| `off_center` | a trace entering a pad and stopping within 0.12 mm of its edge | penetration < 0.12 mm | no |
| `via_in_pad` | a via in a non-plated pad of a two-pad passive <= 1.6 mm | containment | no |
| `buried_track` | a trace >= 0.45 mm wide entirely inside a same-net pour, not ending on a pad or via | containment | no |

The split between blocking and advisory is not timidity. The blocking list contains only
things that are unambiguously wrong or unambiguously leftover. The advisory list contains
things that depend on context the file cannot supply: a connector entry near a pad end is
correct, a via in a pad is legal when the process plugs vias, and a wide neck inside its own
pour can be deliberate. Reporting them is useful; failing a build over them is not.

**Every advisory threshold in that table was calibrated against a clean board, and the first
version of each rule was wrong.** The numbers are in `references/06-pcb-rules-core.md`; the
short version is that the obvious rule for each check produced 26 to 1715 false positives on
a board that passes strict DRC. If you change a threshold, re-run against a board you know
is clean before you believe the new number.

**There is no weighted total.** A combined "cost score" is tempting and misleading: a dense
board legitimately has many 45-degree corners, so the number is not comparable between
boards, and weighting fragments at 200 and corners at 50 is a guess dressed up as a
measurement. The only honest comparison is the same board before and after a change, which
is what `--baseline` does. Report the counts, and report the delta.

### Rules that look reasonable and are not

Learned the hard way, on the board in section 1:

- **"Any trace intersecting a component's pad bounding box is a violation."** This fired 21
  times on a board that passes strict DRC and ships. Traces legitimately pass beside
  connector pins and under the elevated body of a large diode. A rule that is wrong 21
  times out of 21 is worse than no rule, because it trains you to ignore the output.
- **Counting every 45-degree corner as a defect.** Chamfers are correct routing. Only a
  *long* 45-degree run is a shortcut, which is why the threshold exists.
- **Treating a T junction as always wrong.** It is wrong for a signal trunk, and normal for
  a power pour stitching point. Flag it, let the reviewer decide.
- **"A trace end that overlaps another trace is connected."** The netlist agrees, so the
  check agrees, and the board is still fragile. Two segments whose copper overlaps by less
  than a hair while their centrelines never meet is a joint that one drag will break. The
  naive rule for this ("cap overlaps another trace") reported 1715 findings on a clean board,
  because every parallel bus is a false positive; restricting it to mid-segment approaches
  brought it to 4.
- **"A trace inside a pad is connected, so its position in the pad does not matter."** On a
  SOIC pad measuring 0.28 x 1.1 mm, a normal entry near one end is 0.55 mm from the centre.
  A centre-offset rule therefore flagged 172 normal terminations on a clean board. The
  measurement that separates a landing from a rim stop is *penetration depth along the
  trace*, not distance from the pad centre: median 0.55 mm, 5th percentile 0.15 mm.
- **"Any via inside any pad is a via-in-pad defect."** 26 findings on a clean board, of which
  21 were QFN thermal pads and BGA fanout vias that are deliberate. Restricting to two-pad
  passives with a pad <= 1.6 mm gives 5 - and those 5 are still legal on a process that plugs
  vias, which is why the check is advisory.

The narrow centre-line test that survived has one real limitation: on a 0402 part the body
is about 1.0 x 0.5 mm, so a trace can pass through the *edge* of the body without coming
within 0.35 mm of its centre. That is a known false negative. It is the right trade: this
check exists to catch a trace routed straight through a part, not to be a DRC.

---

## 4. Before/after, and when to stop

Any repair round must produce both numbers:

```shell
python scripts/audit_epcb2.py --input before.epcb2 --out before.json
# ... edit ...
python scripts/audit_epcb2.py --input after.epcb2 --out after.json --baseline before.json
```

`baseline_diff.regressed` lists the checks that got worse. If that list is non-empty, revert
the change - do not keep the edit because it "looks better".

**Two-strike rule.** If two consecutive repair rounds do not reduce the count, stop
micro-adjusting. The next move is structural: rip up the whole run and re-route it, change
layers, or rotate the component that is in the way. Continuing to nudge is how a session
burns an hour and ends with a worse board.

`scripts/triage_drc.py` now enforces this part. Feed it the DRC report and the history of
previous totals:

```shell
python scripts/triage_drc.py --input drc.json --history 41,38,38 --out triage.json
```

Two attempts without a strict reduction trips the breaker (exit 2) and the advice changes
from "continue" to "rip up the area and change the structure". `--budget N` caps the attempts
regardless. The breaker is deliberately blunt: the third attempt after two flat rounds is not
a repair, it is a guess.

### Triage before you read the list

A 300-violation DRC report is not 300 problems. It is usually three mistakes repeated, and
fixing the three is the whole job. `triage_drc.py` folds the list into:

- **by rule** - which rule type dominates. One clearance rule firing 40 times is one rule to
  relax or one area to respace, not 40 edits.
- **by zone** - clusters of 3+ violations inside a 5 mm grid cell. A cluster means "rip up
  this area", not "nudge this pad". The zone's bounding box tells you what to rip up.
- **by net** - one net carrying a systemic problem (a power net with no return vias shows up
  as a net with 30 findings across the board).
- **singletons** - violations in no cluster. These are the ones worth a one-line fix.

It also preserves `failedItems` from the DRC report, because a triage that drops it hides the
fact that some rules never ran. A report with `failedItems > 0` is "not fully checked", and
saying "clean" about it is the single most misleading thing this tooling can do.

---

## 5. Windows and PowerShell traps

These cost real time and are not in the vendor document.

**PowerShell swallows this program's stdout on assignment and redirection.**

```powershell
$x = & lceda-pro --help              # $x is empty. Not an error - just empty.
& lceda-pro --help > out.txt         # out.txt is empty.
& lceda-pro --help | Out-String      # works: 3757 characters
```

The CLI prints this warning itself at the bottom of `--help`. Two consequences:

- To capture output from PowerShell, pipe through `Out-String`. To capture it from Python,
  `subprocess.run(..., capture_output=True)` works normally and the bytes are UTF-8 - that
  is what `scripts/verify_pcb.py` does, and it is the reason the script exists instead of a
  shell one-liner.
- `command -v` is a POSIX shell builtin. On Windows the equivalent is `Get-Command
  lceda-pro, easyeda-pro`. Telling a Windows user to run `command -v` and reporting "not
  installed" from the failure is a self-inflicted dead end.

**Path quoting.** Build argument lists, not command strings. A path containing CJK
characters or spaces goes through `subprocess.run([cli, ...])` untouched and through a
shell string mangled. This bites immediately here, because mainland installs routinely land
under a CJK directory (`.../嘉立创EDA/lceda-pro/`), and the installer lets the user pick the
root - so treat the path as unknown input, never as a constant. Resolve it at runtime
(`SKILL.md`, "Finding the executable") and pass it as a list element.

**Console encoding.** Writing JSON with `encoding="utf-8"` and then printing it to a GBK
console raises `UnicodeEncodeError` *after* the work succeeded. `verify_pcb.py` writes files
as `utf-8-sig` (so PowerShell 5.1 and Excel read CJK correctly) and sets
`sys.stdout.reconfigure(errors="replace")` for console output.

---

## 6. Session and format facts worth knowing

**Headless sessions have no active canvas.** `open --headless true` gives you a session with
the project loaded and no document open. Pour rebuild and DRC then fail with "the specified
topic message has no related subscriber in the corresponding canvas". The fix is step 2 of
section 2, not a retry.

**`open --path` does not accept `.epro2`.** The accepted set is `.eprj`, `.eprj2`, `.eprj3`,
`.elib`. An `.epro2` export must be imported through the GUI (offline / half-offline mode)
and re-saved as `.eprj3` before the CLI can touch it. `.epro2` and `.epru` *can* be read as
files - they are zip archives containing the same record stream - so a read-only audit is
possible without conversion.

**Offline vs online changes what is reachable.** `mode query` reports `ONLINE`,
`HALF_OFFLINE` or `OFFLINE`; `mode switch --target half_offline|offline` changes it globally
for every open window and persists. In online mode, device search hits the cloud and local
project paths may not resolve. A search that returns nothing is a mode question before it is
a syntax question.

**Coordinates are mil, and `RULE` records lie about their unit.** Every PCB coordinate,
width and drill size is in mil (1 mil = 0.0254 mm). Worse, `RULE` records carry
`"unit": "mm"` while the numbers inside are mil:

```json
{"type":"RULE","id":"[\"RULE\",\"OTHER\",\"otherClearance\"]"}
|| {"ruleContext":{"unit":"mm","holeClearance":11.811}}
```

11.811 is 0.300 mm. Reading it as millimetres gives a hole clearance of 11.8 mm - absurd,
and silently wrong. Any rule value you read from a file needs the mil conversion regardless
of what `unit` says.

**One file holds several documents.** `.epcb2`, `.esch2` and `.epan2` are streams of
`{header}||{body}|` records, LF terminated. A `DOCHEAD` opens a document and everything
until the next `DOCHEAD` belongs to it. A PCB file typically contains the PCB plus every
footprint it uses (`docType: FOOTPRINT`), every symbol and every device. Parsing records
without tracking the current document silently mixes footprint pads into the board - which
looks like thousands of phantom components.

**The record stream is an append-only log, not a snapshot.** Every edit appends a new
record with the same `(type, id)` and a higher `ticket`; the highest ticket wins. A deletion
is a record whose body is the empty string (`||""`), or a `DELETE_DOC` marker for a whole
document. Counting lines therefore double-counts every primitive that was ever edited and
resurrects every primitive that was ever deleted. A project that has been edited heavily in
the GUI can carry several times more records than it has live primitives. `audit_epcb2.py`
folds the log before counting for exactly this reason; a hand-rolled parser that does not
will report a board that does not exist.

**Designators are not on the component.** `COMPONENT.attrs` has `Name` and `Device`, but the
reference designator (`R1`, `U5`) is a separate `ATTR` record whose `parentId` is the
component id. Reading `attrs["Designator"]` returns nothing, for every component, without an
error.

**Pad geometry lives in the footprint document.** A component carries a `Footprint` ATTR
holding a footprint uuid; the pads are `PAD` records inside that footprint's document,
relative to the footprint origin. To get board coordinates:

1. mirror the pad offset in **Y** if the component is on the bottom side (`layerId == 2`)
2. rotate by the component angle
3. translate by the component origin

and the placed pad's own rotation is `angle + padAngle` on top, `angle - padAngle` on the
bottom.

**Mirror Y, not X.** This is worth stating twice because the wrong choice is silent. On the
board in section 1, checking whether trace ends land on a *same-net* pad:

| Transform | Agreement |
| --- | --- |
| mirror Y | 274 / 276 = **99.3%** |
| no mirror | 200 / 276 = 72.5% |
| mirror X | 147 / 275 = 53.5% |

`audit_epcb2.py --agreement` prints this number. If it drops after a client update, the
transform changed - probe before trusting any geometric conclusion. A pad check built on a
wrong transform reports hundreds of defects that do not exist, and looks exactly like a
working check.

**Pad containment needs the rotated rectangle.** A SOIC-8 pad is 0.28 x 1.1 mm. Testing an
axis-aligned bounding box instead of the rotated rectangle marked 172 normal terminations as
"off centre" on a clean board.

**`format validate` is a cheap gate.** `lceda-pro format validate --file <path>` checks a
record stream you are about to open: structure, JSON, headers, required fields, cross-atom
references. Run it on generated or hand-edited source *before* opening it, so a write defect
surfaces as a line number and a hint instead of a project that will not load. `--lenient`
downgrades missing fields to warnings for legacy files.

**`path` is not a flat list of coordinate pairs.** Two shapes occur:

| Record | `path` shape |
| --- | --- |
| `POUR`, `REGION` | a list of rings; each ring is `[x, y, 'L', x, y, ...]` |
| `POLY` (board outline) | one flat list, `[x, y, 'ARC', sweep, x, y, 'L', ...]` |

Slicing either as `range(0, len, 2)` desynchronises every coordinate after the first token,
because `'L'` and `'ARC'` are tokens with arity. An `'ARC'` is followed by a sweep angle and
an end point, so the numbers after it are not a coordinate pair. Tessellate arcs rather than
treating them as chords: the board in section 1 has rounded corners, and sampling only their
endpoints reports the board 0.4 mm smaller than it is.

**A teardrop's `refs` are mixed.** Some are record ids; a pad reference is a composite
`<componentId><localPadId>` string. Resolving refs against record ids alone reports every
pad teardrop as an orphan - on the board in section 1 that is 679 false findings.

---

## 6b. The editor rewrites your ids, and that is not a bug

The real-time engine is not a database with a stable schema. It normalises geometry as you
work, and a script that assumes its ids survive an edit will corrupt the board. Four
behaviours, all observed on 4.1.123:

**Deleting a segment can merge its neighbours.** Remove the middle of three collinear
segments and the engine merges the remaining two into one new primitive with a new id. Your
captured `lineId` is now dangling. Never hold an id across a deletion and reuse it - re-read
the net's geometry after any structural edit.

**Placing a via on a trace can split it.** The via becomes a junction and the trace is split
into two primitives with new ids. Again: capture, edit, re-read. Do not apply a second edit
using ids captured before the first.

**Locked primitives refuse to be deleted.** `setState_PrimitiveLock(true)` on any of the 14
`IPCB_*` types makes the primitive immune to deletion, and the delete call fails quietly
rather than throwing. If a delete appears to do nothing, check the lock before checking your
logic:

```javascript
await eda.pcb_PrimitiveLine.setState_PrimitiveLock(lineId, false);
await eda.pcb_PrimitiveLine.delete(lineId);
```

**`.eprj2` is SQLite and commits on its own schedule.** The older folder format is a
SQLite database, not a record stream, and writes are committed by the engine rather than by
your script. There is no transaction you can roll back. Back up the directory before any
scripted write - `MyBoard.backup-YYYYMMDD/` next to the project - and treat "it saved" as
"the change is now permanent".

The general rule that covers all four: **treat every id as valid only until your next write.**
Read, write, re-read. A script that builds a list of ids, edits them in a loop, and saves at
the end is the shape that produces a corrupted board.

---

## 7. Datasheet first, and say "blocked" when you cannot

For any power converter, motor driver, high-speed interface or RF part, the layout is
specified by the vendor's datasheet, not by general taste. Extract the *Layout Guidelines* /
*Layout Example* section before placing parts, and turn each sentence into a measurable
criterion (distance in mm, layer, copper area).

When the datasheet has no layout section, say so and stop:

```json
{"status": "blocked", "reason": "vendor provides no layout guidance; do not invent one"}
```

A `blocked` result is a correct answer. An invented clearance is not: it reads exactly like a
measured one, and nobody re-checks it.

`references/08-datasheet-layout.md` is the conversion procedure: the five kinds of constraint
a datasheet states, which of them become a number, which become a topology statement, and
which cannot be checked from a board file at all. Most datasheet layout guidance does not
convert into a check, and the value of doing the conversion is that it makes the untested
part of the review explicit.

---

## 8. Reviewing a board someone else drew

Read-only. Do not modify the project, and do not open it for editing if the user only asked
for an opinion.

Produce findings in three tiers, each with the concrete handle a person needs to act:

| Tier | Contents | Required fields |
| --- | --- | --- |
| **P0 fatal** | DRC violations, shorts, opens, pin-order or footprint mismatch, insufficient creepage, a trace through a part body | net, designator, coordinates in mm, what to change |
| **P1 process/EMI** | undersized power copper, missing return vias, fragments, a trace cutting a pour, a part that adds a fabrication surcharge | same |
| **P2 polish** | long 45-degree runs, T junctions, silkscreen overlap, inconsistent orientation | same |

"Net, designator, coordinate, action" is not decoration. A finding without a coordinate
cannot be fixed, and a finding without a net cannot be verified.

### 8b. Check the package before you check the board

If a Gerber package exists next to the project, check that it belongs to this project before
reviewing anything. A package from two revisions ago is internally consistent, passes every
geometry check, and describes a different board.

```shell
python scripts/fab_gate.py --project Board.eprj3 --gerber fab/gerbers.zip
```

It compares the outline size, the drill diameters and the copper layer count between the
package and the project, and exits non-zero on a mismatch. Three things it catches that
nothing else does:

- the outline is 55 mm wide and the project's board is 62 mm - wrong revision, or the
  neighbouring board;
- the project uses a 0.3 mm drill the package does not contain - the drill file is from
  before the via change;
- the project routes on 4 copper layers and the package has 2 - the export was made before
  the inner layers were added.

It is not a CAM check. It reads the outline layer's coordinates and the Excellon tool list,
which is enough to catch "wrong package" and not enough to catch "wrong shape in the middle
of the board". Do not describe it as a Gerber verification.

### 8c. Order of operations

For a board you did not design, the order that finds the most real problems per unit of
effort:

1. **Strict DRC** (`python scripts/verify_pcb.py --project <p.eprj3>`). It exits non-zero
   unless the verdict is exactly `drc_passed`, so "it exited 0" already means "strict DRC
   passed". If it fails, stop - everything else is noise on an unfinished board.
2. **Ratlines.** Non-zero means the board is not routed. Stop.
3. **Pad transform canary** (`audit_epcb2.py --agreement`). If it is not ~99%, every
   pad-based finding below is suspect.
4. **Dead stubs and duplicates.** Unambiguously wrong, cheap to fix.
5. **Triage the DRC report** if there were violations but not enough to stop
   (`triage_drc.py`). Fix zones, not individual violations.
6. **Power section.** Find the regulators, measure the input capacitor distance. This is
   where the expensive mistakes live.
7. **Decoupling.** Count capacitors per power pin and report the count.
8. **High-speed pairs.** Length matching and reference-plane continuity.
9. **Fab gate** if a package exists.
10. **Say what you did not check.** Pull-up values, I2C addresses, current budget and
    reference-plane splits need the schematic.

---

## 9. What this playbook deliberately does not do

- **No combined cost score.** See section 3.
- **No automatic repair loop.** The two-strike rule in section 4 is a decision you make
  while looking at two numbers. Scripting "keep trying until the count drops" produces a
  board that satisfies a metric.
- **No copied rule tables.** The engineering limits themselves (trace width for a given
  current, stackup for a given layer count, creepage for a given voltage) belong to IPC
  standards and the fabricator's process sheet, not to this skill. Cite them; do not
  restate them from memory.
- **No claims about boards this skill has not seen.** Every number in this file was measured
  on the machine described below.

---

## 10. Verification record

What was actually run, so a later reader can tell measurement from memory.

```text
Client     JLCEDA Pro 4.1.123.e61f456f
Platform   Windows, PowerShell 7
Board      FOC_LL_Board2, 6 layer, 62 x 42 mm, 133 components, 1352 segments, 432 vias
           29 pours, 679 teardrops, 488 pads, strict DRC passed

verify_pcb.py   verdict=drc_passed  rebuildOk=29  drc.passed=true  ~26 s
audit_epcb2.py  non45=0 longDiag=0 fragment=0 tJunction=0 passthrough=0
                dangling=0 kiss=4 offCenter=16 dup=0 viaInPad=5 buried=0
                nestedPour=0 orphanTear=0  padAgreement=99.3% (274/276)
tests           61 passed (offline; no client required)
```

Every threshold in the audit was calibrated against this board, and the calibration record is
the point: the first version of each connectivity rule produced false positives on a board
that passes strict DRC, and the fix in each case was a measurement, not a preference.

| Rule | Naive version | Calibrated | What the measurement showed |
| --- | ---: | ---: | --- |
| dead stub | 124 | **0** | the pad transform was mirroring the wrong axis |
| side kiss | 1715 | **4** | parallel bus routing overlaps caps by construction |
| rim stop (centre offset) | 172 | 16 | a 0.28 x 1.1 mm pad makes centre distance meaningless |
| rim stop (penetration) | - | **16** | median penetration 0.55 mm, 5th percentile 0.15 mm |
| via in pad | 26 | **5** | QFN thermal pads and BGA fanout are deliberate |
| buried track | 8 | **0** | all 8 were necks between a pad and a via |

Two of those calibrations changed the rule rather than the threshold. "Off-centre" was
replaced by "penetration depth" because no threshold on centre distance can separate a normal
SOIC entry from a rim stop. "Buried track" gained a pad/via endpoint exclusion because a wide
trace inside its own pour is only redundant when the pour bridges the connection by itself.

### Cross-check against an independent implementation (2)

The same board was parsed with the published `epru_reader.py` from the `lceda-layout-skill`
project and with `audit_epcb2.py`, then the two pad transforms were compared directly. Their
reader mirrors X for bottom-side components; the measurement above says mirror Y. The
consequence is visible in their own published output: their `dangling_stub_count` is 124 on
a board where the correct transform gives 0, and their weighted `cost` of 417,801.22 is
mostly that artifact plus a second double-count (below).

Their rule set also charges the same 45-degree corner twice: `bends_45_count` and
`noise_vertex_count` were both 967 on this board, weighted at 50 and 300 respectively, so
69% of the total score came from one geometric feature counted under two names. This is the
concrete argument against a weighted score, and it is why section 3 reports counts.

`verify_pcb.py` was also exercised against a missing project, an `.epro2` path and a
deliberately broken payload, to confirm it reports a verdict instead of a traceback, and
closes the session on every path.

### Cross-check against an independent implementation

`audit_epcb2.py` was validated against the published `audit.json` of the
`lceda-layout-skill` project, which ships its own parser. Their case-1 board was
reconstructed as a `.epcb2` record stream from their `board.json` (1834 segments) and
audited here:

| Check | Their published value | This tool |
| --- | ---: | ---: |
| `fragment` (< 0.5 mm) | 725 | 725 |
| `long_diagonal` (> 3 mm) | 1 | 1 |
| `t_junction` | 18 | 18 |
| `non_45` | 0 | 0 |

Two independent parsers agreeing on the same board is the useful signal. It does not make
either one right about the *thresholds* - only about the geometry.

That board is also the illustration for section 1: it passes strict DRC and carries 725
fragments. Both facts are true at once.
