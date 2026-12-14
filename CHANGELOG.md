# Changelog

Notable changes to this skill. Format loosely follows Keep a Changelog; versions are the
skill's own, not the client's.

## Unreleased

### Fixed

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
