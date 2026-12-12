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

## Finding the executable

The binary is `easyeda-pro` (international) or `lceda-pro` (mainland). Installers do not
reliably put it on `PATH`, so "command not found" usually means "not on PATH", not "not
installed". Before concluding anything:

```shell
command -v easyeda-pro lceda-pro
lceda-pro --help 2>/dev/null | head -1      # prints product name and version
ls "D:/Software/嘉立创EDA/lceda-pro"          # a common mainland install location
```

If all three come up empty, stop and ask the user to install or locate the client - never
download or install it yourself. Either way, record the version you found: every later claim
you make is caveated by it.

**Version floor.** The CLI needs client v4.1.70 or newer. Older builds have no `--mcp`, no
`doc` family and no session bridge. If `--help` works but the session or bridge commands are
missing, that is a version fact, not a syntax error in your command.

Individual APIs arrive later than the CLI itself, so a method that seems not to exist is often
just a younger client. The gates seen on v4.1.128:

| Feature | Since |
| --- | --- |
| CLI, sessions, bridge, `doc` family | v4.1.70 |
| Schematic Source layer (`SCH_SourcePrimitiveComponent.add` and friends) | v4.1.83 |
| `SCH_SourcePin.getGeometry`, `LIB_Symbol.getGeometry` | v4.1.91 |
| `LIB_Device.batchSearchDevices` | v4.1.103 |
| `SCH_SourceDocument.waitForPersistReady` | v4.1.106 |
| `SCH_Document.waitForAllDocsConsistent` | v4.1.118 |

Read the gate off the `ADD since` line in `doc api --search <name>` rather than trusting this
table.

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

## The working loop

### 1. Check the ground before claiming anything

```shell
easyeda-pro --help      # present? which version? (domestic build is lceda-pro)
easyeda-pro doctor      # connected:false means no editor is running
easyeda-pro mode query  # ONLINE / HALF_OFFLINE / OFFLINE
```

`doctor` returns `connected:false` until an editor window exists. If it never turns true, the
user has to launch the client - say so instead of downloading or installing anything yourself.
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

### 3. Do the work in batched invocations

Keep sources in `.js` files and pass `--code-file`. The OS command-line limit (~32 KB on Windows)
is checked before the CLI starts, so an oversized `--code` dies at spawn with `ENAMETOOLONG` and
no JSON envelope - an unhelpful failure that is easy to avoid. Batch large component sets at
20-25 per call so the timeout budget stays honest, and raise `--timeout` for long exports.

A `--timeout` expiry is not a cancellation. The CLI stops waiting and returns `REQUEST_TIMEOUT`,
but the code inside the editor keeps running and its late result is thrown away. So after a
timeout you cannot assume the work did not happen - re-read the actual state (`get`,
`getGeometry`, `session list`) before retrying, or you will apply the same change twice.

### 4. Verify, then report

`ok:true` means the code ran. It does not mean the board got built. Check `value`, and check that
the artifact exists on disk with a plausible size before you tell the user it worked. Persist the
JSON of each step - when a design later looks wrong, that log is the only record of what was
actually asked of the editor.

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
extension. The vendor also publishes its own skill at `github.com/easyeda/easyeda-cli-skill`;
this skill covers the same ground with the full vendor guide reproduced under `references/`.
