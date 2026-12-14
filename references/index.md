# Reference index

Read only the file that matches the job in front of you.

Two kinds of file live here, and they carry different authority:

- **`01`–`05`** are verbatim vendor text (see `../SOURCES.md`). If the skill body and one of
  these disagree, the vendor's own words win.
- **`06`–`09`** are written by this skill. They are our reading of IPC standards, fab
  capability pages and vendor datasheets, with every threshold labelled 【官】 (official),
  【测】 (measured by us, on a named client version) or 【惯】 (industry practice). They are
  not vendor documentation and should not be cited as such.

## Vendor documentation

| File | Covers | Read it when |
| --- | --- | --- |
| `01-overview-and-environment.md` | Preface, chapters 1-4: hard facts, Source API, verification rules, what to confirm with the user, locating the executable, `doctor`, project storage, response envelope | Before any work, when you are unsure whether the CLI can do something, or when you need to check `ok`/error semantics |
| `02-commands-invoke-docs.md` | Chapters 5-7: command reference, sessions, MCP server, `invoke` and the code contract, file retrieval/writing, `doc api` / `doc format` queries | When constructing a command line, calling `invoke`, or discovering an API you do not know |
| `03-workflow-a-extension-api.md` | Chapter 8: the full end-to-end editor workflow — project creation, component search, Source-API placement and wiring, barriers, DRC, netlist, BOM, screenshots, PCB, Gerber, ordering | When the task is "build or export something in an existing editor session" |
| `04-workflow-b-eprj3-files.md` | Chapter 9: `.eprj3` structure, record format, multi-document layout, format reference queries, writing page and PCB content | When the task is "generate a project file directly" or "bulk-generate / diff-review a project" |
| `05-choosing-approach-and-cheatsheet.md` | Chapters 10-11: comparison table, the mixed recommended flow, command cheat sheet, frequently used APIs | When deciding between A and B, or when you just need a command name fast |

## Layout review material (written by this skill)

| File | Covers | Read it when |
| --- | --- | --- |
| `06-pcb-rules-core.md` | The rule catalogue: IDs, thresholds, severities, what each check detects, and the measured numbers behind each threshold | Reviewing a board, writing a review, or changing a threshold in `audit_epcb2.py` |
| `07-pcb-module-checklists.md` | Per-module checklists: buck/boost, LDO, decoupling, USB, I²C, SPI, analog front end, RF, connectors — plus the order of operations for reviewing a board you did not design | The review needs to say something about *design*, not just geometry |
| `08-datasheet-layout.md` | Turning a datasheet's layout guidance into board constraints: the five kinds of constraint, how each converts, which are checkable and which are not | The board has a datasheet-governed part (regulator, radio module, ADC) and you need to check its placement |
| `09-schematic-drawing.md` | Placing components, net flags and net ports by script: the two API families, the Y-up coordinate system, flag orientation from pin rotation, module boxes, and eight traps | You are authoring a sheet rather than reviewing one |

## Fast lookup

- Do not know what a command is called -> `easyeda-pro --search <keyword>` first, then section 11.1 of `05-choosing-approach-and-cheatsheet.md`
- Need the exact JSON envelope fields -> `01-overview-and-environment.md` section 4.4
- Unsure which barrier to await -> `01-overview-and-environment.md` section 1.3 table
- Writing an `invoke` payload -> `02-commands-invoke-docs.md` chapter 6
- Unknown API class or method -> `02-commands-invoke-docs.md` chapter 7, and climb the ladder cheaply: `doc api --search <kw>` -> `--class-name` -> `--method-name`
- Behaviour the vendor text does not cover (run modes, version gates, verified API shapes) -> `../SKILL.md`, "Verified against a live client"
- Where the vendor text and the installed client disagree -> the client wins; the annotations in `../SKILL.md` record the known divergences
- What does `CN-01` mean and what threshold does it use -> `06-pcb-rules-core.md`
- Is the input capacitor close enough -> `07-pcb-module-checklists.md`, "Power - buck / boost"
- The datasheet says "keep it close" - how close -> `08-datasheet-layout.md`
- Where does the net flag go, and which way does it point -> `09-schematic-drawing.md` §4

## Which script answers which question

| Question | Script |
| --- | --- |
| Does the board pass strict DRC, and are there ratlines left? | `scripts/verify_pcb.py` |
| Is the copper geometry readable — fragments, off-angle segments, dead stubs? | `scripts/audit_epcb2.py` |
| Are the pads being placed correctly at all? | `scripts/audit_epcb2.py --agreement` |
| Does the net topology say something the board will regret — split names, lonely nets, shorted 0R, unpoured rails? | `scripts/electrical_check.py` |
| I need to hand this review to someone who will not run any of these scripts | `scripts/report_html.py` |
| Where do I start with 300 DRC violations? | `scripts/triage_drc.py` |
| Is this Gerber package actually from this board? | `scripts/fab_gate.py` |
