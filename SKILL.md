---
name: easyeda-pro-cli
description: "Drive the EasyEDA Pro / 立创EDA专业版 desktop client from the command line: open editor sessions, run JavaScript through invoke against the extension API, place components and route wires on schematics, lay out PCBs, and export netlists, BOMs, Gerbers, STEP files and screenshots. Use this skill whenever the user mentions EasyEDA, 立创EDA, LCEDA, EDA Pro, .eprj3 / .esch2 / .epcb2 project files, the easyeda-pro or lceda-pro command, drawing schematics or PCBs by script, exporting Gerber / BOM / pick-and-place files, autorouting, or automating any PCB design workflow - even when they never say CLI or API, and even when they just hand over a project directory and ask what is in it."
---

# EasyEDA Pro CLI

The EasyEDA Pro desktop executable is both the GUI and the command-line client. One editor
window is one **session**; everything you do goes through `invoke`, which executes a JavaScript
async function body inside that session and gives you the whole extension API back. Everything
else in the CLI - `open`, `session`, `doc`, `format`, `doctor` - is plumbing around that one
primitive.

Two consequences worth internalising before you type anything:

- You are not coding against a documented library, you are coding against a **running editor**. Discovery (`--help`, `doc api`) is part of the work, not a preliminary.
- The editor holds the project in memory and syncs it to disk both ways. Reading or writing `.eprj3` files behind its back while it runs is how projects get corrupted.

`PLAYBOOK.md` is the other half of this skill and is **not** vendor text: it holds field
notes from driving real boards through this CLI (the verification loop, geometry auditing,
Windows traps, board-review output format). Read it when the task is to build, fix or review
an actual board.

## The client is the authority, not this skill

The vendor document these references reproduce says so in its own opening lines: it may lag
the installed client. Command names, options, API signatures and file fields change between
versions. When anything here conflicts with the installed client, the client wins:

```shell
easyeda-pro --help                 # version line first - know which client you face
easyeda-pro --search <keyword>     # fuzzy-find a command when you do not know its name
easyeda-pro <command> --help       # the options that actually exist
easyeda-pro doc api --search <kw>  # find classes / methods by keyword
easyeda-pro doc format --search <kw>
```

Resist reconstructing an API from memory or from an online example. A wrong method name costs
one failed invocation; a wrong record format costs a corrupted project. Query first.

**Climb the doc ladder; never dump a namespace.** A bare `easyeda-pro doc api` returned ~74 KB
of JSON on v4.1.128 and `doc format` ~120 KB: one such call can swallow the context window and
still leave you hunting for the signature you needed. Go `--search <keyword>` ->
`--class-name <Class>` -> `--class-name <Class> --method-name <method>`, and open a design
format the same way. Method entries usually carry a directly runnable `example` field, which
beats inferring a call from the parameter list - check for it before deriving anything.

Two limits make a naive search fail without telling you why:

- **`--search` returns at most 50 matches.** `total` in the envelope is the real count; when it
  exceeds 50 the list is truncated, so a class you know exists can appear to be missing. Narrow
  the keyword, or prefix it with a namespace (`SCH_`, `PCB_`, `DMT_`, `LIB_`, `SYS_`).
- **`--search` is mutually exclusive with the narrowing flags.** Combining it with
  `--class-name` or `--method-name` is rejected, not merged.

If a full listing is genuinely unavoidable, redirect it to a file under the project's `tmp/` and
read back only the lines you need. That is the escape hatch; it is not the first move.

Two other field facts that matter when you read the output: class entries expose `name`,
`comment`, `visibility` and `hasRemarks`; an enum's `values` carry a **`writeAs`** column, and
that spelling - not the member name - is what you type in code.

## Finding the executable

**One product, two regional names.** 嘉立创EDA专业版 (mainland) and EasyEDA Pro
(international) are the same application with the same CLI and the same file formats; only
the distribution name differs. The mainland binary is `lceda-pro.exe`, the international one
is `easyeda-pro.exe`, and the vendor's own `cli-for-ai.md` states exactly that. Either binary
answers to the same commands, so never branch on which one you found.

**Never hardcode an install path.** Installers let the user choose the directory, so the
location differs per machine - `D:/Software/嘉立创EDA/`, `D:/lceda-pro/`, `C:/Program Files/`
are all things this skill has seen, and that list is not exhaustive. Resolve the executable,
then derive everything else from it. In order:

1. **`PATH`.** Many installers add their directory; try both names.
2. **The uninstall registry.** `InstallLocation` is authoritative and survives a `PATH` that
   was never updated.
3. **Ask the user.** Only after 1 and 2 both fail. Never download or install the client.

```powershell
function Find-EdaClient {
  $exe = $null
  foreach ($n in 'easyeda-pro','lceda-pro') {
    $c = Get-Command $n -ErrorAction SilentlyContinue
    if ($c) { $exe = $c.Source; break }
  }
  if (-not $exe) {
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    $hit = Get-ItemProperty $keys -ErrorAction SilentlyContinue |
      Where-Object { $_.DisplayName -match 'EasyEDA|嘉立创EDA|立创EDA|LCEDA' -and $_.InstallLocation } |
      Select-Object -First 1
    if ($hit) {
      foreach ($f in 'lceda-pro.exe','easyeda-pro.exe') {
        $p = Join-Path $hit.InstallLocation $f
        if (Test-Path $p) { $exe = $p; break }
      }
    }
  }
  if (-not $exe) { return $null }
  $dir = Split-Path $exe -Parent
  [pscustomobject]@{
    Exe     = $exe
    Docs    = Join-Path $dir 'docs'          # the shipped guide lives beside the binary
    Version = (Get-Item $exe).VersionInfo.FileVersion
    Product = (Get-Item $exe).VersionInfo.ProductName
  }
}
```

Two refinements the official `easyeda-cli-skill` detector makes, and that a hand-rolled probe
gets wrong:

- **"Exists" is not "speaks".** Probe with `--help` and require exit 0 plus a `Usage:` /
  `Commands:` line before treating a candidate as usable. A file that exists but cannot run is
  a broken install, not a client.
- **A bad `PATH` entry must not mask a good install.** If the `PATH` candidate fails its probe
  but another candidate succeeds, use the other one and say so, rather than reporting "not
  installed". This is the same failure as the PowerShell stdout trap below, wearing a different
  hat.

`FileVersion` is only a rough string - it is the installer's, not the editor's. For a gate,
read the version from `--help`'s first line (`JLCEDA Pro 4.1.128.eafc08c8`), or from the API
(see "Version floor").

On a POSIX shell the same order is `command -v easyeda-pro lceda-pro`, then the package
manager (`dpkg -L` / `rpm -ql`), then the user.

The shipped `docs/` folder is always a sibling of the executable, so derive it - do not look
for it at a remembered path. Its `cli-for-ai.md` is the version-floor authority.

Record the `Version` and `Product` you resolved: every later claim you make is caveated by
them, and `Product` is the only reliable way to tell which regional build you are driving.

**PowerShell swallows this program's stdout** on assignment and redirection:
`$x = & lceda-pro --help` yields an empty string, and `& lceda-pro --help > out.txt` writes
an empty file. Pipe through `| Out-String` instead. From Python,
`subprocess.run(..., capture_output=True)` works normally and the bytes are UTF-8 - that is
what `scripts/verify_pcb.py` does, and it is why the script exists instead of a one-liner.
Reporting "not installed" because PowerShell captured nothing is a self-inflicted dead end.

**Version floor.** The CLI needs client v4.1.70 or newer. Older builds have no `--mcp`, no
`doc` family and no session bridge. If `--help` works but the session or bridge commands are
missing, that is a version fact, not a syntax error in your command.

Individual APIs arrive later than the CLI itself, so a method that seems not to exist is often
just a younger client. The gates seen on v4.1.128:

| Feature | Since |
| --- | --- |
| CLI, sessions, bridge, `doc` family | v4.1.70 |
| `DMT_Project.waitForReady`, `DMT_EditorControl.waitForDocumentReady` | v4.1.79 |
| Schematic Source layer (`SCH_SourcePrimitiveComponent.add` and friends) | v4.1.83 |
| `SCH_SourcePin.getGeometry`, `LIB_Symbol.getGeometry` | v4.1.91 |
| `LIB_Device.batchSearchDevices` | v4.1.103 |
| `SCH_SourceDocument.waitForPersistReady` | v4.1.106 |
| `SCH_Document.waitForAllDocsConsistent` | v4.1.118 |

Read the gate off the `ADD since` line in `doc api --search <name>` rather than trusting this
table.

The v4.1.79 row is the one that bites: the two waits it gates are the ones `PLAYBOOK.md` §2
tells you to use, so on a client between 4.1.70 and 4.1.79 they are simply absent. **When a
barrier is missing, fall back to the canvas API and verify the artifact explicitly - do not
silently read stale data.** "The method does not exist" and "the data is not ready" look the
same downstream, and only one of them is safe to ignore.

**Read the version from the API, not from the install directory.** The `version` file next to
the executable is an installer build string (something like `v41.2.1-jlc-sa-win-x64.6`), not the
editor version - comparing it to a gate gives nonsense. Inside a session, ask the editor:

```javascript
return eda.sys_Environment.getEditorCurrentVersion();
```

`doctor` is the cheaper check and reports `bridgeVersion`; use it when you only need to know
whether the bridge is alive and whether `versionMatch` is true. A `versionMatch:false` means the
CLI and the running bridge disagree - tell the user to restart the editor, and to upgrade the
client if it persists. That is the usual cause of "it connects but behaves strangely".

**PowerShell cannot capture this program's stdout.** `$x = & easyeda-pro --help` and
`& easyeda-pro --help > out.txt` both come back empty, because the client writes through its own
channel. Use bash (Git Bash works directly on Windows), or in PowerShell pipe through
`| Out-String` or `Start-Process -Wait -RedirectStandardOutput`. Every example here assumes a
shell that can actually capture output.

## The client ships its own docs

`docs/` sits next to the executable and is written for the version you actually have:
`cli-for-ai.md`, `easyeda-cli.md`, `easyeda-format.md`. The AI-oriented one is deliberately
short - it teaches *how to discover* commands rather than listing them, because a listing
rots. Read it when you want the vendor's own framing; `SOURCES.md` explains how it relates
to the online guide reproduced under `references/`.

## Triage: open only the reference you need

The vendor document is ~80 KB. It is split by job in `references/`, verbatim, with provenance
headers. See `references/index.md` for the per-file map and `SOURCES.md` for the full citation.

| Situation | Read |
| --- | --- |
| Not sure the CLI can do this at all; checking `ok`/error semantics; locating the executable; where projects live | `references/01-overview-and-environment.md` |
| Building a command line, calling `invoke`, passing `--args`, discovering an API | `references/02-commands-invoke-docs.md` |
| "Build/export X in the editor" - schematic, PCB, DRC, netlist, BOM, Gerber | `references/03-workflow-a-extension-api.md` |
| Generating `.eprj3` directly, bulk generation, diff-reviewable projects | `references/04-workflow-b-eprj3-files.md` |
| Deciding between the two routes, or just needing a command name fast | `references/05-choosing-approach-and-cheatsheet.md` |
| What a rule means, its threshold, and the measurement behind the threshold | `references/06-pcb-rules-core.md` |
| The review must say something about design, not just geometry (power, decoupling, high-speed, analog, RF) | `references/07-pcb-module-checklists.md` |
| A datasheet says "keep it close" and you need to turn that into millimetres | `references/08-datasheet-layout.md` |
| Actually placing parts, net flags and net ports on a sheet by script; Y-axis, flag orientation, the traps | `references/09-schematic-drawing.md` |
| Verifying a board, auditing routing geometry, Windows traps, reviewing someone else's board | `PLAYBOOK.md` (field notes, **not** vendor text) |

`references/01`-`05` are verbatim vendor text. `06`-`09` are written by this skill and label
every threshold 【官】 (official), 【测】 (measured here, on a named client version) or 【惯】
(industry practice). Do not cite `06`-`09` as vendor documentation.

Ready-made payloads, runnable without the editor where possible:

| Script | Does |
| --- | --- |
| `scripts/verify_pcb.py` | open headless -> wait for tree -> open PCB -> rebuild pours -> strict DRC -> close session, one JSON verdict |
| `scripts/verify_pcb.js` | the same editor-side logic as an `invoke` payload, for use inside a session you already have |
| `scripts/audit_epcb2.py` | geometry and connectivity audit of a `.epcb2` with no editor: off-angle, fragments, T junctions, trace-through-body, dead stubs, side kisses, rim stops, duplicates, via-in-pad, buried tracks, nested pours, orphan teardrops |
| `scripts/electrical_check.py` | net-topology audit of a `.epcb2` with no editor: net-name aliases, single-pin nets, shorted or redundant 0R jumpers, unpoured supply rails, floating pour islands. Reports skipped checks by name rather than passing them silently |
| `scripts/report_html.py` | render the two JSON reports above into one self-contained HTML review: findings grouped by area, filterable, review marks per finding, exported minutes. No external URL, no CDN, opens offline |
| `scripts/triage_drc.py` | fold a DRC report into root causes: by rule, by 5 mm zone, by net, plus a repair-loop breaker |
| `scripts/fab_gate.py` | check a Gerber package against the project it claims to be from: outline size, drill sizes, copper layer count |
| `scripts/export_fab.js` | Gerber / BOM / pick-and-place export plus DRC for the open PCB |

`audit_epcb2.py --agreement` reports the fraction of trace ends that land on a *same-net* pad.
That number is a canary for the whole pad-placement convention: it is ≈99% on a board parsed
correctly and collapses toward 50-75% if a client update changes how bottom-side parts are
mirrored. Check it before trusting any pad-based finding.

## The working loop

### 1. Check the ground before claiming anything

```shell
easyeda-pro --help      # present? which version? (domestic build is lceda-pro)
easyeda-pro doctor      # connected:false means no editor is running
easyeda-pro mode query  # ONLINE / HALF_OFFLINE / OFFLINE
```

`doctor` returns `connected:false` until an editor window exists. If it never turns true, the
user has to launch the client - say so instead of downloading or installing anything yourself.
**You can start the resident bridge without a GUI**, which is the right move for a headless
batch and the wrong move if the user is watching the screen expecting a window:

```shell
lceda-pro --owner        # resident bridge, hidden/tray mode, no editor window
```

Measured on 4.1.128 (Windows): `--owner` is **not** in `--help` and not in `--search owner`, it
exits 0 silently, and it takes **30-40 s** on a cold client - so wait for `doctor` to report
`connected:true` instead of sleeping a fixed time. Afterwards a plain `open` (even without
`--headless`) opens no window either, because the bridge is already resident. Compare that with
a cold `open` **without** `--headless`, which does raise the full GUI in about 4 s. On this
build a cold `open --headless true` also stayed windowless at t=3/8/20/40 s, which contradicts
the claim in the official eprj3 skill that `--headless` only hides the render - treat
"`--headless` is enough" as unverified, and prefer `--owner` when you need a guarantee.

Not every build ships every command; if `doctor` or `doc` is absent, fall back to `--help` and
treat the gap as a version fact rather than a mistake in your syntax.

**Check the run mode before blaming the API.** `mode query` reports `ONLINE`, `HALF_OFFLINE` or
`OFFLINE`; `mode switch --target half_offline|offline` changes it. The switch is global and
immediate - every open window changes at once, in-flight invocations keep running - and it
persists into `config.json`. Online is fixed: it can be neither entered nor left. Mode decides
what exists. The system library is populated in half-offline mode; `lib_Device.search` and
`batchSearchDevices` return `UNSUPPORTED` on a fully offline client because they need the
network. That is why the vendor's recommended setup is half-offline plus a local `.eprj3`
project. A library lookup failing there is a mode fact, not a misspelt part number.

**Cold start is a real state.** For roughly two seconds after the client launches the library
list is still initialising and `lib_Device.search` throws `DOCUMENT_NOT_READY`. Retry rather
than concluding the part does not exist.

### 2. Open or attach to a session

```shell
easyeda-pro open --path "C:/Users/me/Documents/EasyEDA-Pro/projects/MyBoard/MyBoard.eprj3"
```

`open` returns a `sessionId`; every later command needs it. Opening a project does not open its
pages - document-layer primitives need `DMT_EditorControl.openDocument()` plus
`waitForDocumentReady(tabId)` first.

`--path` accepts `.eprj`, `.eprj2`, `.eprj3` and `.elib`, and **not `.epro2`**. An `.epro2`
export has to be imported through the GUI and re-saved as `.eprj3` before the CLI can open
it; the same file can still be *read* as an archive for a read-only audit.

`--headless true` gives you a session with the project loaded and **no document open**, which
is why pour rebuild and DRC fail there with a message about the topic having no subscriber
in that canvas. Open the PCB document first.

`open` returning a `sessionId` does **not** mean the project is readable yet. The project tree
is still building; the first `getAllPcbsInfo()` can legitimately return an empty list. Wait on
`DMT_Project.waitForReady()` (v4.1.79+, returns `false` on timeout, accepts an optional
`projectUuid` and `timeoutMs`, default 60000) rather than on a fixed sleep. A 1-2 s settle after
`open` is fine as a courtesy, not as the barrier.

### 3. Do the work in batched invocations

Keep sources in `.js` files and pass `--code-file`. Two different ceilings apply, and only one
of them is the operating system's:

| Path | Ceiling | What you see when you cross it |
| --- | --- | --- |
| `--code` | ~32,601 bytes on Windows, 8,191 through `cmd.exe` | `ENAMETOOLONG` at spawn, no JSON envelope at all |
| `--code-file` | **1,048,576 bytes (1 MiB)** - enforced by the CLI itself | `{"ok":false,"error":{"code":"CODE_TOO_LARGE","message":"code exceeds 1048576 bytes"}}` |

The 1 MiB limit is not in the vendor guide and is not an OS limit: it was measured by feeding
`--code-file` a 1,224,010-byte payload, which the CLI rejected with `CODE_TOO_LARGE` before
executing anything. A 1 MiB script is unusual but reachable when you generate a large batch
from a data table, so split the batch rather than discovering the ceiling in production.

Batch large component sets at 20-25 per call so the timeout budget stays honest, and raise
`--timeout` for long exports.

A `--timeout` expiry is not a cancellation. The CLI stops waiting and returns `REQUEST_TIMEOUT`,
but the code inside the editor keeps running and its late result is thrown away. So after a
timeout you cannot assume the work did not happen - re-read the actual state (`get`,
`getGeometry`, `session list`) before retrying, or you will apply the same change twice.

**One exception has its own fixed cap.** `PCB_Document.autoRouting()` blocks and has a hard
900-second ceiling that `--timeout` cannot override. For anything but a toy board use the job
model instead: `startAutoRouting()`, then poll `getAutoJobStatus` / `getAutoJobLog`, and
`cancelAutoJob` if it needs to stop.

**Errors carry a `code`, so branch on that rather than on the message.** The set seen so far
includes `DOC_QUERY_FAILED`, `INVALID_ARGS`, `REQUEST_TIMEOUT`, `VALIDATION_ERROR`,
`CODE_TOO_LARGE`, `SESSION_NOT_FOUND`, `PARAM_INVALID`, `DOCUMENT_NOT_READY` and
`UNSUPPORTED`. The message text changes between builds; the code is the contract.

### 4. Verify, then report

`ok:true` means the code ran. It does not mean the board got built. Check `value`, and check that
the artifact exists on disk with a plausible size before you tell the user it worked. Persist the
JSON of each step - when a design later looks wrong, that log is the only record of what was
actually asked of the editor.

For a board, the verification is `scripts/verify_pcb.py`, which rebuilds the copper pours and
runs strict DRC in one session and returns a verdict rather than a pile of JSON.

**A clean DRC is the floor, not the finish line.** Official DRC answers "is this board
electrically legal" - connectivity, clearance, drill. It does not answer "can this be
reviewed, reworked or manufactured". A board can pass strict DRC while carrying hundreds of
sub-0.5 mm fragments and right-angle stubs. If the user asked for something they intend to
fabricate, also run `scripts/audit_epcb2.py` and report both numbers; the reasoning and the
measured examples are in `PLAYBOOK.md` section 1.

Never upgrade "DRC passed" into "the board is done". Say which checks you ran.

#### The review-output contract

When the task is to review a board, the output is a list of findings, not prose. Every
finding carries four fields, and a finding missing one of them is not actionable and should
be dropped rather than padded:

```
rule        CN-01                     a stable id from references/06-pcb-rules-core.md
severity    P0 | P1 | P2              see the table below
where       net GND, U8.3, (52.53, 15.72) mm, Top Layer
action      delete the 1.04 mm stub from (52.53, 15.72) to (53.57, 15.72)
```

| Priority | Meaning | Response |
| --- | --- | --- |
| **P0** | The board is wrong: fails strict DRC, has ratlines, a dead stub, a nested pour, an orphan teardrop | Block the export. Fix before anything else. |
| **P1** | The board works but is fragile: side kiss, rim stop, via in a small passive pad, a wide trace buried in its own pour, a duplicate segment | Fix in this revision if the change is local; otherwise record it as accepted risk. |
| **P2** | Readability and consistency: off-angle segments, long diagonals, fragments, T junctions | Fix when touching that area; do not hold the board for these. |

> **P0/P1/P2 is a presentation scale, not a fourth rule set.** The authority is the
> `blocking` tuple at the bottom of `audit_epcb2.main()` — eight counts that make the script
> exit non-zero — and `references/06-pcb-rules-core.md` documents each rule against it.
> Every `blocking` rule is P0; every `advisory` rule is P1 or P2, split by whether a human
> can read the board past it. If this table and the script ever disagree again, the script is
> right and this table is the bug.
>
> This table previously disagreed in three places — it listed a side kiss and a rim stop as
> P1 when both are advisory, and a nested pour as P1 when the script blocks on it. That is
> how the HTML report first showed 7 rim stops as violations: the report's rule table was
> written from this table instead of from the script. `tests/test_electrical_check.py::
> TestSeverityContract` now reads the `blocking` tuple out of the source and fails the build
> if the two drift apart.

The `action` must be executable without further questions. "Check the ground plane" is not an
action; "move C14.2 by 0.4 mm toward U3.5" is. If you cannot state the action, you have not
diagnosed the finding yet - go back and measure, or drop it.

Sort the list P0 first. Do not compute a weighted total score: it is not comparable between
boards, and `references/06-pcb-rules-core.md` records a published rule set where the same
45-degree corner was charged under two different rule IDs and became 69% of the total.
Report counts and findings; compare the same board before and after (`--baseline`).

To hand the review to someone who will not run any of these scripts, render it:

```shell
python scripts/audit_epcb2.py      --input PCB1.epcb2 --out audit.json      --quiet
python scripts/electrical_check.py --input PCB1.epcb2 --out electrical.json --quiet
python scripts/report_html.py --audit audit.json --electrical electrical.json \
                              --out review.html --board <name>
```

The HTML is one file with no external URL, so it opens from an email attachment or an
air-gapped machine. It groups findings by area, carries the `where` and `action` for each,
lets a reviewer mark each one confirmed/waived with a note, exports those marks as Markdown,
and prints the skipped checks in a banner that cannot be filtered away.

`examples/review-demo/` is a runnable version of the three commands above: `build.py` writes a
synthetic board with five known findings, runs the pipeline, and leaves `review.html` behind.
Run it to see what a report looks like before pointing the tools at a real project.

**Say what you did not check.** Schematic-dependent checks - pull-up values, I2C address
conflicts, current budget, reference-plane splits - cannot be done from a `.epcb2` alone.
A review that names its limits is usable; one that implies full coverage is not.

### 5. Close what you opened

```shell
easyeda-pro session close --session <id> --destroy
```

Always pass `--destroy` for CLI-opened windows or they pile up invisibly. Never close or abort a
session the user opened unless they asked: it destroys their window and may discard unsaved edits.
`session abort` is the last resort for a wedged session: it force-kills the window, discards its
unsaved edits, and is the only way to drop a stuck user-opened window from `session list`.

## Rules that keep projects alive

**Build with the Source API, not the canvas API.** `SCH_SourcePrimitiveComponent`,
`SCH_SourcePrimitiveWire`, `SCH_SourcePin`, `SCH_SourceDocument` write to the model without
re-rendering every change, give exact geometry, and do not merge or snap endpoints. The tradeoff
is that endpoints must match exactly, so route from real pin geometry.

**Never compute pin coordinates yourself.** `SCH_SourcePin.getGeometry()` returns `side`, `length`,
`direction` and `bodyBBox`. Hand-derived offsets drift silently as symbols change, and a wire that
looks connected but is 1 mil off produces a netlist nobody can debug.

**Write back only business properties.** `SCH_SourcePrimitiveComponent.add` rejects the whole
call (`PARAM_INVALID`, every offending key listed at once) when `Symbol`, `SymbolName`, `Device`,
`DeviceName`, `Devices`, `Footprint`, `FootprintName`, `Footprints` or `Unique ID` appear inside
`properties` - and `get` returns exactly those keys, so a read-modify-write loop fails on its
second pass while the first one looked perfect. Strip them before writing. `Unique ID` is minted
at placement (`gge<N>`): deleting and re-placing a component assigns a new one and breaks the link
to its existing PCB part, so use `replace` when identity has to survive an edit.

**Gate generated files on `format validate`.** Before a generated `.esch2` / `.epcb2` reaches the
project, run `easyeda-pro format validate --file <path>` - it checks record structure, JSON,
document headers, required fields, cross-record references and grouping, and reports each problem
with its record, file line, field and a fix hint. In a script add `--fail-on-problem`, which makes
the command exit non-zero when ERRORS remain (the JSON envelope still describes them); that exit
code is what a build step can actually gate on. `--lenient` downgrades missing required fields to
warnings for legacy files, `--no-schema` skips per-record field checks, and `--max-problems <n>`
caps the output while keeping the summary counts.

**Wait on barriers, not on sleeps.** Four different waits exist and they are not
interchangeable: `waitForPersistReady` for disk flush, `waitForAllDocsConsistent` for the canvas
rebuild before DRC/netlist/render, `DMT_Project.waitForReady` for the project tree,
`waitForDocumentReady(tabId)` for a tab. Source writes refresh netlist/DRC asynchronously (~1 s);
a stale snapshot right after a write is not a failed write. The full table is in
`references/01-overview-and-environment.md`, section 1.3.

`waitForDocumentReady(tabId)` returns a boolean: `false` means "not ready", and a lazily opened
tab never loads until it is activated, so activate once and wait again. A fixed
`setTimeout(4000)` in its place is a bet that this machine is fast enough.

**Do not hand-edit `.eprj3` files while the editor has the project open.** The folder format syncs
both ways; concurrent edits race the editor. If you must write files directly, either close the
project first or work the Workflow B route deliberately (see the choosing-approach reference).

**Use forward slashes** in every path (`C:/Users/...`). Backslashes get mangled through shells,
JSON and JavaScript string literals in ways that are tedious to diagnose.

**Write only inside `APP_PROJECT_DIR`.** Read the roots from `config.json` in the client data
directory (or `SYS_FileSystem.getProjectsPaths()` from inside a script) rather than assuming the
default. Landing exports in `projects/<project name>/` is the path of least resistance because it
is already whitelisted. The data directory differs by edition - `%USERPROFILE%/Documents/LCEDA-Pro`
for the mainland client, `%USERPROFILE%/Documents/EasyEDA-Pro` for the international one - and
that same `config.json` also carries `LIB_DIR`, `ONLINE_BACKUP_DIR` and `exportFilePath`, so read
it before inventing a destination.

**Use `format validate` before opening generated source.** `lceda-pro format validate --file
<path>` checks structure, JSON, document headers, required fields and cross-atom references,
and reports each problem with a line number, a field and a hint. A write defect caught this way
costs one command; the same defect caught by the editor costs a project that will not load.
`--lenient` downgrades missing fields to warnings for legacy files.

**Back up before the first write, and gate `save()` on the board being legal.** Two habits,
both cheap, both of which have already saved a real board:

1. **Copy the project directory before any scripted write.** `.eprj3` is a folder of records
   the editor rewrites in place; there is no undo across a session boundary. A dated copy
   (`MyBoard.backup-20261214/`) costs a second and is the only rollback that works.
2. **Do not let a script end in `save()` unconditionally.** Gate it:

   ```javascript
   const drc = await eda.pcb_Drc.check(true, false, true);   // strict
   const ratlines = await eda.pcb_Document.getRatlines({});
   if (!drc.passed || (ratlines?.length ?? 0) > 0) {
     return { saved: false, drc: drc.passed, ratlines: ratlines?.length ?? 0 };
   }
   await eda.pcb_Document.save();
   ```

   An unconditional save turns a failed experiment into the project's current state. The
   gate makes "the script ran" and "the board is now worse" different outcomes, which is the
   whole point of running a script instead of clicking.

**Confirm what only the user can decide.** Target project directory, what to build or export,
new project versus modify existing, and naming values such as the project friend name. Inventing
those is how a generated project ends up unusable. Also tell the user up front about steps that
are GUI-only (importing an `.eext` extension, for example) and that the browser/online edition
does not support any of this.

**Announce long operations** before starting them, and give the user the resume point rather than
leaving them staring at a silent terminal.

## Verified against a live client (v4.1.123, re-checked on v4.1.128)

These were measured on a running editor, not copied from a document. They are the places where
the reproduced guide and the shipped client disagree, so the working rule is: probe, then
code.

**Device search is `eda.lib_Device`, and the results are not components.**

```javascript
const r = await eda.lib_Device.batchSearchDevices({ queries: [{ wd: 'ESP32-C3', limit: 1 }] });
// r is an array of per-query groups: { wd, total, devices: [...] }; a query with no hit is
// omitted from the array entirely, so do not index by position - look the group up by `wd`.
// device keys: uuid, title, displayTitle, description, attributes, symbol, footprint
// symbol: { uuid, title, displayTitle } | null - the library UUID of a placed device comes from
// LIB_Device.search()'s items (libraryUuid), not from a batch hit.
```

`eda.device` and `eda.sys_Device` do not exist. The batch-search item field is `title`, not
`name`; `designator` does not exist until the component is placed. Reading `dev.name` returns
`undefined` and corrupts everything downstream without an error - the worst kind of failure,
because the script keeps going.

The two search APIs do not return the same shape, and swapping them silently breaks placement:
`lib_Device.search()` returns `ILIB_DeviceItem` with `{ name, uuid, libraryUuid, ... }`, which is
what the Source `add` call wants, while `batchSearchDevices()` returns `ILIB_DeviceBatchSearchItem`
with `title` / `displayTitle` and a nested `symbol` that carries no library UUID. Use
`batchSearchDevices` to shortlist parts, then take `{ libraryUuid, name }` from `search()` (or
`searchByProperties({ supplierId })` for an exact LCSC number) to place them.

Batch search also documents its own caveats: an anonymous call only reaches the system library
(`uid` accepts `lcsc` / `mine` / `user`), results cover non-project libraries only, and a hit's
`symbol` / `footprint` is `null` when the device is unlinked or lives in a project library.

**`invoke` accepts `--ext-uuid`** (default `eda`), which the online guide predates. Only useful
for calling a loaded extension's registered function; `functions --session <id>` lists what that
session actually has registered, and `doc external --session <id>` describes the interfaces those
extensions inject.

**The command-line ceiling is real and measurable:** `--code` dies at 32,601 bytes on this
host (exit 126, no JSON at all), while `--code-file` handled 65 KB without complaint. Through
`cmd.exe` the limit drops to 8,191. No environment variable changes any of this.

**Session IDs in documentation are specimens.** `9aca2242-...` is printed in the vendor guide;
passing it returns `SESSION_NOT_FOUND`. Get live IDs from `session list`.

**A timeout carries its own diagnosis.** Besides `REQUEST_TIMEOUT`, the error may contain
`cause.executionState`, which distinguishes "the code never started" from "it is still running
in the editor". Read it before deciding whether a retry would duplicate work.

**`format validate` exit codes are scriptable.** With `--fail-on-problem` it exited `1` on a
deliberately broken page (measured on v4.1.128), so a build step can gate on the exit code
instead of parsing `ok` out of the envelope - and note that plain `validate` keeps exit `0` while
still reporting `FORMAT_INVALID` inside `value.ok`.

**A headless session has no active canvas.** `open --headless true` loads the project but opens
no document, so `pcb_PrimitivePour.rebuildAllCopperRegions()` and `pcb_Drc.check()` fail with a
message about the topic having no subscriber in that canvas. Call
`DMT_EditorControl.openDocument(pcbUuid)`, then `waitForDocumentReady(tabId)`. Measured on
4.1.123: with the document open, a 6-layer board rebuilds 29 pours and passes strict DRC in
about 26 s.

**`rebuildAllCopperRegions` is BETA and throws.** Since 4.1.103, and only meaningful on the
active canvas. Wrap it in `try/catch` and report the failure rather than letting it abort the
DRC run - but do not hide it either, because a stale pour makes the DRC numbers stale too.

**`checkDetailed` can return an incomplete result.** `failedItems > 0` means some rules did not
run; that is "not checked", not "clean". The verbose form of `check(true, false, true)` returns
a *grouped* tree whose top-level length is the number of categories, not the number of errors -
counting it as errors under-reports by an order of magnitude.

**`RULE` records declare `"unit": "mm"` and store mil.** Measured on a 4.1.128 file:
`{"ruleContext":{"unit":"mm","holeClearance":11.811}}` - 11.811 mil, i.e. 0.300 mm. Reading it
as millimetres gives a hole clearance of 11.8 mm, silently.

**One `.epcb2` file holds several documents.** A `DOCHEAD` opens a document (`PCB`, `FOOTPRINT`,
`SYMBOL`, `DEVICE`) and every record until the next `DOCHEAD` belongs to it. Parsing records
without tracking the current document mixes footprint pads into the board and invents thousands
of phantom components. Designators are separate `ATTR` records keyed by `parentId`, not fields
on `COMPONENT`.

**That stream is an append-only log, not a snapshot.** Edits append a record with the same
`(type, id)` and a higher `ticket` - highest wins - and a deletion is a record whose body is
the empty string, or a `DELETE_DOC` marker. Counting lines instead of folding the log
double-counts every edited primitive and resurrects every deleted one. A heavily edited
project carries several times more records than it has live primitives.

**A bottom-side footprint is mirrored in Y, not X.** Getting this wrong is silent: the pads
land on plausible coordinates, so nothing errors, and every pad-based check then reports
phantom defects. Measured on a 6-layer board that passes strict DRC, checking whether trace
ends land on a *same-net* pad:

| Transform | Agreement |
| --- | --- |
| mirror Y (correct) | 274 / 276 = **99.3%** |
| no mirror | 200 / 276 = 72.5% |
| mirror X (a plausible-looking mistake) | 147 / 275 = 53.5% |

The order of operations is: mirror the pad offset in Y for bottom-side parts, rotate by the
component angle, translate to the component origin. The pad's own `padAngle` becomes
`angle + padAngle` on the top side and `angle - padAngle` on the bottom. Containment must use
the rotated rectangle - an axis-aligned bounding box marks hundreds of normal terminations as
"off centre" on a clean board.

`scripts/audit_epcb2.py --agreement` reports this number on any file. Run it first after a
client update: it turns a silent format change into a number you can see.

**A `POUR.path` is rings of tokens, and a `POLY` path is flat with `ARC` commands.** A pour's
`path` is a list of rings, each ring `[x, y, 'L', x, y, ...]`; an outline `POLY` is one flat
list that also contains `'ARC'` tokens followed by a sweep angle and an end point. Slicing
either as `range(0, len, 2)` desynchronises every coordinate after the first token, and a
rounded board corner sampled only at its endpoints shrinks the measured board. Tessellate
arcs; do not treat them as chords.

**A teardrop's `refs` are not all record ids.** A pad reference is a composite
`<componentId><localPadId>` string, so resolving refs against record ids alone reports every
pad teardrop as an orphan. Check both.

When in doubt, write a throwaway probe script, run it with `--code-file`, and read the real
shape back. A probe costs one invocation; a wrong assumption costs a silent corruption.

## Failure signatures worth recognising

| Symptom | Likely cause |
| --- | --- |
| `ENAMETOOLONG`, no JSON at all | `--code` over the OS limit - move it to `--code-file` |
| Help or JSON prints nothing in PowerShell | this program's stdout is not capturable there - use bash, `| Out-String`, or `Start-Process -RedirectStandardOutput` |
| `ok:true` but nothing changed | inspected `ok` instead of `value`; or read state before an async refresh landed |
| `doctor` never connects | client not launched; `open` a bare editor or ask the user |
| `PARAM_INVALID` listing reserved keys | `properties` still contains `Symbol` / `Device` / `Unique ID` ... - strip them before writing back |
| Library search fails or returns nothing | fully offline mode (`mode query`), or the 2 s cold-start window (`DOCUMENT_NOT_READY`) - check the mode, then retry |
| Wires that look connected but netlist disagrees | coordinates computed, not read from `getGeometry()` |
| Project corrupt after a script | files edited on disk while the editor had the project open |
| Exports land nowhere | wrote outside `APP_PROJECT_DIR`, blocked by the path whitelist |
| `--timeout` expiry | code was not interrupted; the late result is discarded - re-query state before retrying |
| Pour rebuild / DRC fails with "no subscriber ... in the corresponding canvas" | headless session with no document open - `openDocument(pcbUuid)` then `waitForDocumentReady(tabId)` |
| Device search returns nothing | check `mode query`; in online mode local paths and library access differ, and `mode switch --target half_offline` changes it globally |
| `open --path` rejects the project | `.epro2` is not in the accepted set (`.eprj`/`.eprj2`/`.eprj3`/`.elib`); import and re-save as `.eprj3` |
| `session close` leaves a stuck window | `session abort --session <id>` - last resort, loses unsaved edits, works even on user-opened windows |
| `$x = & lceda-pro ...` yields nothing | PowerShell stdout trap; pipe through `Out-String`, or call from Python |
| `UnicodeEncodeError` after a successful run | printing UTF-8 JSON to a GBK console; write files as `utf-8-sig`, set `sys.stdout.reconfigure(errors="replace")` |
| `checkDetailed` says 0 but `failedItems > 0` | the DRC result is incomplete; some rules never ran - not a clean board |
| `CODE_TOO_LARGE` with `--code-file` | the CLI's own 1 MiB payload ceiling, not the OS limit - split the batch |
| Audit reports hundreds of dead stubs on a board that passes DRC | the pad transform is wrong (mirror Y, not X) - check `--agreement`, expect ≈99% |
| Every teardrop reported as an orphan | refs resolved against record ids only; pad refs are `<componentId><localPadId>` |
| Pour or outline geometry comes out as nonsense coordinates | `path` sliced as flat pairs; it carries `'L'` / `'ARC'` tokens |
| A deleted primitive reappears | reading the append-only record log as a snapshot; fold by highest `ticket` |
| A `save()` turned a failed experiment into the current state | no DRC/ratline gate before saving, and no backup taken first |

## Provenance

All reference content is the vendor guide *For AI: EasyEDA Pro Command-Line Client*,
`https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md`, retrieved 2026-12-07,
SHA-256 `44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83`.
Each `references/*.md` file carries its own header with URL, date, hash and chapter scope.
Full citation and maintenance notes: `SOURCES.md`.

The same guide is served under a shorter alias, `https://prodocs.lceda.cn/docs/cli-for-ai.md`
(byte-identical, same SHA-256 - verified 2026-12-12), and the guide's parent page
`https://prodocs.lceda.cn/cn/api/guide/cli.html` is the Chinese rendering of the same guide plus a
ready-made prompt for AI agents. The Markdown stays the primary source, but the page is the
fuller document in two places: it explains the run mode (`mode/`), which the Markdown only
lists, and it carries the PowerShell stdout caveat as a callout rather than an appendix note.
That page sits in the *开发指南* (developer guide) section next to `stability.html`,
`error-handling.html`, `invoke-apis.html` and the `easyeda-api-sdk` / `easyeda-format-skill`
projects - the right place to look when a question moves from driving the CLI to writing an
extension.

**The vendor publishes a shelf of skills, and they are not the same skill.** The one whose
scope overlaps this file most is `github.com/easyeda/easyeda-cli-skill` (Apache-2.0): a
cross-platform client detector plus a 794-line guide to the same CLI. It is thinner on domain
knowledge than this skill and stricter on process discipline, and several facts in this file
were corrected against it - the `--search` caps, the 900-second autoroute limit, the v4.1.79
version row, the error-code list. Two others matter for different jobs:
`easyeda-eprj3-skill` (MIT) for authoring a project without a client, and
`easyeda-enhanced-schematic-skill` for placing parts and net flags on a sheet, which is what
`references/09` is built on. `SOURCES.md` has the full table with commit hashes and licences -
check it before assuming "official" means "authoritative for your question", because it does
not: `doc api` on the installed build always wins.

`references/01`-`05` are verbatim vendor text; nothing is added to them. `references/06`-`09`,
`PLAYBOOK.md` and `scripts/` are **not** vendor text: they are measurements and engineering
judgement from this machine, and `PLAYBOOK.md` section 10 records what was actually run and on
which client version. When the two disagree, the client wins and `PLAYBOOK.md` is what needs
fixing.
