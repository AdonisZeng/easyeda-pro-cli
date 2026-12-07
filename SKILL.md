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
easyeda-pro <command> --help       # the options that actually exist
easyeda-pro doc api                # classes actually shipped
easyeda-pro doc format             # design-format types actually shipped
```

Resist reconstructing an API from memory or from an online example. A wrong method name costs
one failed invocation; a wrong record format costs a corrupted project. Query first.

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
```

`doctor` returns `connected:false` until an editor window exists. If it never turns true, the
user has to launch the client - say so instead of downloading or installing anything yourself.
Not every build ships every command; if `doctor` or `doc` is absent, fall back to `--help` and
treat the gap as a version fact rather than a mistake in your syntax.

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

## Rules that keep projects alive

**Build with the Source API, not the canvas API.** `SCH_SourcePrimitiveComponent`,
`SCH_SourcePrimitiveWire`, `SCH_SourcePin`, `SCH_SourceDocument` write to the model without
re-rendering every change, give exact geometry, and do not merge or snap endpoints. The tradeoff
is that endpoints must match exactly, so route from real pin geometry.

**Never compute pin coordinates yourself.** `SCH_SourcePin.getGeometry()` returns `side`, `length`,
`direction` and `bodyBBox`. Hand-derived offsets drift silently as symbols change, and a wire that
looks connected but is 1 mil off produces a netlist nobody can debug.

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
is already whitelisted.

**Confirm what only the user can decide.** Target project directory, what to build or export,
new project versus modify existing, and naming values such as the project friend name. Inventing
those is how a generated project ends up unusable. Also tell the user up front about steps that
are GUI-only (importing an `.eext` extension, for example) and that the browser/online edition
does not support any of this.

**Announce long operations** before starting them, and give the user the resume point rather than
leaving them staring at a silent terminal.

## Verified against a live client (v4.1.123)

These were measured on a running editor, not copied from a document. They are the places where
the reproduced guide and the shipped client disagree, so the working rule is: probe, then
code.

**Device search is `eda.lib_Device`, and the results are not components.**

```javascript
const r = await eda.lib_Device.batchSearchDevices({ queries: [{ wd: 'ESP32-C3', limit: 1 }] });
// r is an array of per-query groups: { wd, total, devices: [...] }
// device keys: uuid, title, displayTitle, description, attributes, symbol, footprint
```

`eda.device` and `eda.sys_Device` do not exist. The item field is `title`, not `name`;
`libraryUuid` lives under `symbol`, not at the top level; `designator` does not exist until the
component is placed. Reading `dev.name` returns `undefined` and corrupts everything downstream
without an error - the worst kind of failure, because the script keeps going.

**`invoke` accepts `--ext-uuid`** (default `eda`), which the online guide predates. Only useful
for calling a loaded extension's registered function.

**The command-line ceiling is real and measurable:** `--code` dies at 32,601 bytes on this
host (exit 126, no JSON at all), while `--code-file` handled 65 KB without complaint. Through
`cmd.exe` the limit drops to 8,191. No environment variable changes any of this.

**Session IDs in documentation are specimens.** `9aca2242-...` is printed in the vendor guide;
passing it returns `SESSION_NOT_FOUND`. Get live IDs from `session list`.

When in doubt, write a throwaway probe script, run it with `--code-file`, and read the real
shape back. A probe costs one invocation; a wrong assumption costs a silent corruption.
## Failure signatures worth recognising

| Symptom | Likely cause |
| --- | --- |
| `ENAMETOOLONG`, no JSON at all | `--code` over the OS limit - move it to `--code-file` |
| `ok:true` but nothing changed | inspected `ok` instead of `value`; or read state before an async refresh landed |
| `doctor` never connects | client not launched; `open` a bare editor or ask the user |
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
