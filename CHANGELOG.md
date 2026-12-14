# Changelog

Notable changes to this skill. Format loosely follows Keep a Changelog; versions are the
skill's own, not the client's.

## Unreleased

### Added

- **`scripts/report_html.py` — one self-contained HTML review.** Takes the JSON from
  `audit_epcb2.py` and `electrical_check.py` and renders findings grouped by area
  (electrical / connectivity / geometry / copper), each with its `where` and `action`,
  filterable by severity, area and free text, with per-finding confirmed/waived marks kept in
  `localStorage` and exportable as Markdown minutes. No external URL, no CDN, no font fetch:
  the file opens from an email attachment or an air-gapped machine. Skipped checks appear in a
  banner that cannot be filtered away.
- **`tests/test_report_html.py` — 30 tests**, including a mutation-checked XSS guard: a board
  named `</script><img onerror=...>` must not escape the `<script>` block, and the test was
  verified to fail when the escaping is removed. Also pins self-containment (no `http://`,
  `src=`, `@import` anywhere in the output) and the "no weighted score" rule.
- **`TestSeverityContract`** — reads the `blocking = (...)` tuple out of `audit_epcb2.py`'s
  source and asserts `report_html.RULES` agrees with it, so the report and the script's exit
  code cannot drift apart again.

- **`scripts/electrical_check.py` — the net-topology half of the review.** `audit_epcb2.py`
  answers "is this copper readable and manufacturable"; this answers "does the net topology
  say something the board will regret". Five checks, all decidable from the `.epcb2` alone:
  `net_alias` (two names that fold to the same string), `single_pin_net`, `zero_ohm_bridge`
  (shorted or bridging two grounds), `rail_not_poured`, `floating_island` (a pour naming a net
  no pad uses). Fills `EL-01` and adds `EL-06`–`EL-09` to the `references/06` catalogue.
- **`tests/test_electrical_check.py` — 30 fault-injection tests.** Every rule has a positive
  case (a synthetic board exhibiting exactly that defect) and a negative control (the same
  board with the defect removed must produce nothing), plus one whole-board "clean board
  produces no findings" test. The suite is the regression net that stops a later edit from
  quietly widening a rule. Total suite: 63 → 93 tests.
- **`--strict`** on `electrical_check.py`: exit 1 when any `violation` is present. Advisories
  never fail a run, because most of them need a human to look at a schematic.
- **CI now asserts both scripts reject unreadable input with exit 2.** A check that silently
  passes on garbage is worse than no check.

- **`references/09-schematic-drawing.md`** — the skill advertised "place components and route
  wires on schematics" but no reference covered *how*. New file: the two API families and which
  to use for what, the Y-up coordinate semantics (a rectangle's `topLeftY` is the **top** edge
  and `height` extends **downward**), the pin-rotation → net-flag direction table, module boxes,
  and eight traps. Sources are labelled 【官-V】 / 【官-S】 / 【官-E】 / 【测】 because they come
  from three different official documents plus local measurement.
- **`--owner`: the hidden, undocumented resident-bridge boot.** `lceda-pro --owner` starts the
  bridge in tray mode with no editor window. Measured on 4.1.128: absent from `--help` and from
  `--search owner`, exits 0 silently, 30-40 s cold. Afterwards even a plain `open` opens no
  window. A cold `open` **without** `--headless` does raise the GUI in ~4 s, which is the
  contrast that makes the flag useful.
- **`--search` limits.** It returns at most 50 matches (`total` is the real count) and is
  mutually exclusive with `--class-name` / `--method-name`. Both make a class look missing when
  it exists. Plus: enum `values` carry a `writeAs` column, and that spelling is what you type.
- **The 900-second autoroute cap.** `PCB_Document.autoRouting()` blocks and ignores `--timeout`
  beyond 900 s; use `startAutoRouting` + `getAutoJobStatus` instead.
- **The v4.1.79 version row** for `DMT_Project.waitForReady` and
  `DMT_EditorControl.waitForDocumentReady` — the two barriers the playbook depends on, on a
  build range where they do not exist yet.
- **Error codes are the contract**, not the message text: `DOC_QUERY_FAILED`, `INVALID_ARGS`,
  `REQUEST_TIMEOUT`, `VALIDATION_ERROR`, `CODE_TOO_LARGE`, `SESSION_NOT_FOUND`,
  `PARAM_INVALID`, `DOCUMENT_NOT_READY`, `UNSUPPORTED`.
- **`SOURCES.md`: an official-repository provenance table** with commit hashes and licences,
  because "official" spans eight repositories with three different licensing states and only
  one of them is authoritative for a given question.

### Changed

- **Fixed a three-way severity disagreement between the docs, the script and the new report.**
  The HTML report's first render showed **7 rim stops as violations** on a board that passes
  strict DRC. The cause was not the rim-stop rule: `SKILL.md`'s P0/P1/P2 table listed a side
  kiss and a rim stop as P1 and a nested pour as P1, `references/06` called CN-04 and CU-04
  blocking while the script treats both as advisory, and the report's rule table was written
  from the stale prose. `audit_epcb2.py`'s `blocking` tuple is now named as the single
  authority in all three places, `references/06` was corrected for CN-04, `SKILL.md`'s table
  was corrected for CN-02/CN-03/CU-03, and `TestSeverityContract` makes the next drift a test
  failure instead of a wrong report.

- **The `EL` rule family is no longer a list of things we do not do.** `references/06` said
  "EL-01 through EL-05 are not automated here"; EL-01 is now automated and EL-06–EL-09 are new
  and automated. The file also gained a section stating **what is not decidable from a
  `.epcb2` at all** — every rule keyed on a pin *name* (EN pull-up, electrolytic polarity,
  flyback diode direction, connector power pins). A `.epcb2` PAD record carries `num` and never
  a name, so those checks would be inventing evidence; they belong on the schematic side.

- **Version gates now say to read the version from the API**, not from the install directory:
  the `version` file is an installer build string (`v41.2.1-jlc-sa-win-x64.6`), not the editor
  version. Use `eda.sys_Environment.getEditorCurrentVersion()` in a session, or `--help`'s first
  line, or `doctor`'s `bridgeVersion`.
- **`open` returning a `sessionId` is not "the project is readable".** Added the
  `DMT_Project.waitForReady()` barrier, its `false` return, and its 60 s default.
- **The client detector gains two rules**: "exists is not speaks" (probe `--help` and require
  exit 0 plus a `Usage:`/`Commands:` line) and "a bad `PATH` entry must not mask a good install".

### Fixed

- **`floating_island` reported a ground plane as floating on any board without components.**
  The check compared the pour's net against *pad* nets only, so a bare outline carrying a GND
  plane — a normal intermediate state while laying a board out — came back as a `violation`
  with `confidence: high`. A pour is anchored by any copper on its net: a pad, a trace or a
  via. Found while building the HTML demo on a component-free board, which is exactly the case
  the check had never been run against.
- **The demo board's pour rings were in the wrong format**, which is why the bug above became
  visible at all. `polygon_rings` expects a flat token list (`[x, y, 'L', x, y, ...]`, in mil);
  a list of `[x, y]` pairs parses to *zero* rings, which silently makes every pour invisible
  with `area_mm2: 0`. The renderer showing `0.00 mm²` for a polygon 200 mm across is what
  surfaced it. Both formats are now exercised by tests.

- **Bottom-side pad placement mirrored the wrong axis.** `component_pads_mm()` applied no
  mirror at all; the correct transform mirrors the pad offset in **Y** before rotation.
  Measured on a 6-layer board that passes strict DRC, trace ends landing on a *same-net* pad:
  99.3% with mirror-Y, 72.5% with no mirror, 53.5% with mirror-X. Nothing depended on this
  before, so no previous finding was wrong — but every pad-based check would have been.
- **`POLY` and `POUR` paths were parsed as flat coordinate pairs.** Both carry drawing
  tokens (`'L'`, `'ARC'`), so slicing `range(0, len, 2)` desynchronised every coordinate after
  the first token. Arcs are now tessellated instead of collapsed to their endpoints, which
  also fixes the measured board size on a board with rounded corners.
- **Teardrop `refs` were resolved against record ids only.** A pad reference is a composite
  `<componentId><localPadId>`, so every pad teardrop looked like an orphan.

### Added

- **Eight connectivity and copper checks in `audit_epcb2.py`**, each calibrated against a
  board that passes strict DRC: `dangling`, `duplicate`, `nested_pour`, `orphan_teardrop`
  (blocking) and `side_kiss`, `off_center`, `via_in_pad`, `buried_track` (advisory).
- **`--agreement`**, which reports the fraction of trace ends landing on a same-net pad. It
  is a canary for the pad-placement convention: a client update that changes the transform
  shows up as a number instead of as hundreds of phantom violations.
- **`scripts/triage_drc.py`** — clusters a DRC report by rule, 5 mm zone and net, separates
  singletons, preserves `failedItems`, and trips a breaker after two attempts that did not
  reduce the count.
- **`scripts/fab_gate.py`** — compares a Gerber package against the project: outline size,
  drill diameters, copper layer count. Catches "this package is from the wrong revision",
  which no other check does.
- **`references/06-pcb-rules-core.md`** — the rule catalogue with stable IDs, severities and
  the measurement behind every threshold.
- **`references/07-pcb-module-checklists.md`** — per-module review checklists (buck/boost,
  LDO, decoupling, USB, I²C, SPI, analog, RF, connectors) and the order of operations for
  reviewing a board you did not design.
- **`references/08-datasheet-layout.md`** — converting a datasheet's layout guidance into
  board constraints, including which constraints cannot be checked from a board file.
- **Review-output contract** in `SKILL.md`: rule id, P0/P1/P2 severity, net + designator +
  coordinates in mm, and an action executable without further questions.
- **1 MiB `--code-file` ceiling** documented. Measured by experiment: a 1,224,010-byte payload
  is rejected with `CODE_TOO_LARGE` before executing. It is the CLI's own limit, not the OS's.
- **Save gate** in `SKILL.md`: back up the project directory before the first scripted write,
  and gate `save()` on strict DRC passing and zero ratlines.
- **Real-time engine behaviour** in `PLAYBOOK.md`: collinear auto-merge on delete, trace split
  when a via lands on it, locked primitives that silently refuse deletion, and `.eprj2`'s
  SQLite auto-commit.
- **`tests/` grew from 27 to 61**, covering every new check, the pad transform (including an
  explicit mirror-Y unit test), the triage clustering and breaker, and the fab gate.
- **`.github/workflows/ci.yml`** — offline test suite on Linux and Windows, Python 3.9 and
  3.12, plus a check that an unparseable file exits 2 rather than reporting zero findings.
  Green on all four cells as of `e613ea9`. Two things had to be fixed to get there, both
  recorded in the workflow file: this repository is **SHA-256**, so `actions/checkout` below
  v6.0.3 dies at the fetch step with `couldn't find remote ref <64-hex sha>` before a single
  test runs; and `ubuntu-latest` is now 26.04, which has no Python 3.9 build, so that one
  cell is pinned to `ubuntu-22.04`.

### Changed

- `audit_epcb2.py` now reports `pad_checks_enabled` and skips every pad-dependent check when
  a file carries no footprint documents, instead of reporting every trace end as a dead stub.
- The exit code now reflects blocking findings only. Advisory findings are reported and
  counted but do not fail a build — each depends on context the file cannot supply (process
  capability, connector geometry, deliberate necks).
- `references/index.md` distinguishes vendor text (`01`-`05`) from material written by this
  skill (`06`-`08`), which labels every threshold 【官】 / 【测】 / 【惯】.
- `SOURCES.md` records the third-party project consulted, that it carries no licence, that
  nothing was copied from it, and which two of its rules measurement contradicted.

### Not done, on purpose

- **No weighted cost score.** A published rule set in this space weights "noise vertices" at
  300 and "45° bends" at 50; on a real board those two counts were identical (967 and 967),
  so one corner was charged twice and the two weights were 69% of the total. Counts and
  before/after deltas are honest; a single score is not.
- **No automatic score-driven repair loop.** Two attempts without a strict reduction is
  evidence that the next attempt is a guess, and a guess applied automatically to a board is
  worse than a stop.
- **No copied rule text.** The third-party project consulted has no licence file, so it is
  all rights reserved. Rule shapes were re-derived and thresholds re-measured independently.
