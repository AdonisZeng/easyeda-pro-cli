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

`scripts/audit_epcb2.py` reads a `.epcb2` file without opening the editor and reports five
counts:

| Check | What it catches | Threshold |
| --- | --- | --- |
| `non_45` | arbitrary-angle segments | 1 degree from 0/45/90/135/180 |
| `long_diagonal` | a 45-degree segment used as a shortcut instead of a chamfer | > 3.0 mm |
| `fragment` | drag residue | < 0.5 mm |
| `t_junction` | one net branching three ways at a point on one layer | degree >= 3 |
| `passthrough` | a trace through a two-pad part's centre | 0.35 mm |

**There is no weighted total.** A combined "cost score" is tempting and misleading: a dense
board legitimately has many 45-degree corners, so the number is not comparable between
boards, and weighting fragments at 200 and corners at 50 is a guess dressed up as a
measurement. The only honest comparison is the same board before and after a change, which
is what `--baseline` does. Report the five counts, and report the delta.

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

This is a discipline, not a script. There is no automation for "the count did not drop" -
you have to look at the two numbers you just produced.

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
shell string mangled. Install roots such as `D:/Software/嘉立创EDA/lceda-pro/` are common.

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
relative to the footprint origin. To get board coordinates: rotate the pad offset by the
component angle, then translate by the component origin. On the board in section 1 this
reproduces 124 of 133 components' pad-to-trace agreement on the first try, with the
remainder explained by bottom-side mirroring. If that agreement suddenly collapses after a
client update, the transform changed - probe before trusting any geometric conclusion.

**`format validate` is a cheap gate.** `lceda-pro format validate --file <path>` checks a
record stream you are about to open: structure, JSON, headers, required fields, cross-atom
references. Run it on generated or hand-edited source *before* opening it, so a write defect
surfaces as a line number and a hint instead of a project that will not load. `--lenient`
downgrades missing fields to warnings for legacy files.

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

verify_pcb.py   verdict=drc_passed  rebuildOk=29  drc.passed=true  ~26 s
audit_epcb2.py  non45=0 longDiag=0 fragment=0 tJunction=0 passthrough=0
tests           27 passed (offline; no client required)
```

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
