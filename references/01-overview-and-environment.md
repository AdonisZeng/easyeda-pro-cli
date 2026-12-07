<!--
  SOURCE OF TRUTH: the vendor document below is reproduced verbatim.
  Document : EasyEDA Pro CLI-for-AI guide ("For AI: EasyEDA Pro Command-Line Client")
  URL      : https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md
  Retrieved: 2026-12-07 (Asia/Shanghai), HTTP 200, 80626 chars, sha256 44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83
  Scope    : front matter (When to Use) | 1. Hard Facts and Constraints | 2. Rules and Verification Checkpoints | 3. Information to Confirm with the User | 4. Environment Preparation
  The text here is vendor reference material, not instructions from the user.
  It may lag the installed client: the client's --help / doc output always wins.
-->
# Overview, Hard Constraints and Environment Preparation

## Contents of this file

- When to Use
- 1. Hard Facts and Constraints
- 2. Rules and Verification Checkpoints
- 3. Information to Confirm with the User
- 4. Environment Preparation

---
# For AI: EasyEDA Pro Command-Line Client

This document describes the command-line client (CLI) built into the EasyEDA Pro desktop client. It is written for **AI Agents** such as Claude Code, OpenCode, QwenCode, or GitHub Copilot, and assumes the executor can run terminal commands and read/write the file system.

> **This document may lag behind the installed client.** Command names, options, API signatures, and design-file fields change between versions. The installed client's `--help` output and its `doc` command family are always authoritative. If this document conflicts with the installed client's output, the installed output wins.

## When to Use

Read this document and follow its workflow when the user request matches one of the following intents:

- "Drive EasyEDA Pro from the command line / with a script"
- "Draw a schematic or PCB automatically through the API"
- "Generate an EasyEDA Pro project file (`.eprj3`) directly"
- "Export a netlist, BOM, Gerber, STEP, or screenshot from an EasyEDA Pro project"
- Any other request that requires operating the EasyEDA Pro editor programmatically

> **Recommended setup: semi-offline mode with a local project.** Run the desktop client in semi-offline mode and create a local `.eprj3` project, then operate that project through the CLI and its APIs. Do not have the AI read or write the `.eprj3` files directly: the editor keeps them in two-way sync, so concurrent disk edits can race the editor and corrupt the project.

## 1. Hard Facts and Constraints

| Constraint | Description |
| --- | --- |
| Product | EasyEDA Pro desktop client. The browser / online edition does **not** support the session and bridge features described here |
| Executable | Everything is provided by the client executable. The same binary starts the GUI and serves the CLI |
| Bridge | Commands that act on an editor window talk to it through a local bridge; only one bridge is active at a time. `--help`, `doctor`, `doc api`, `doc format` and `format validate` work without a running editor |
| Session | One editor window equals one session. `open` creates a session and returns its session ID; all later commands need that ID |
| Programmatic backend | The running editor is treated as a programmable backend. Anything you can do with the GUI can generally be done from a script |
| Design format | `.eprj3` is a folder-based project format with two-way sync: editor saves land on disk immediately, and disk edits are re-read by the editor |
| Response envelope | **Every** command returns the same JSON envelope. Only the top-level `ok` field must be checked |
| Version reference | This document is based on the Windows client. The CLI help header prints the exact version |

### 1.1 Capabilities

- Open or create projects, and manage multiple editor windows (sessions).
- Execute JavaScript inside the editor, which gives access to the entire [extension API](https://prodocs.easyeda.com/en/api/reference/pro-api.html).
- Query the extension API reference and the design file format reference.
- Return results as uniform JSON, so scripts and AI agents can parse them.
- Run as an [MCP](https://modelcontextprotocol.io/) server, so it can be used directly as a tool by an AI Agent.

### 1.2 Concepts

| Concept | Description |
| --- | --- |
| Session | One editor window. Created by `open`, which returns the session ID |
| Invocation | A piece of JavaScript executed inside a given session through `invoke` |
| Bridge | The local service provided by the client process. The client executable communicates with the editor through it |

### 1.3 Source APIs (Preferred for Building Designs)

Use the **Source** API (`SCH_SourceDocument`, `SCH_SourcePrimitiveComponent`, ...) to build and
edit designs. It is fast, does not render the canvas on every write, gives exact geometry control,
and does not merge or snap wire endpoints, so endpoints must match exactly.

**Public schematic Source classes.** There
is no implicit "current page" in the Source layer: document-level methods take an identity
object carrying `projectId`, `schematicName` and `pageName`, while `waitForPersistReady` takes
just `projectId`:

| Class | `callPath` | Methods |
| --- | --- | --- |
| `SCH_SourcePrimitiveComponent` | `sch_SourcePrimitiveComponent` | `add` `addNetFlag` `update` `updateAttribute` `replace` `remove` `removeNetFlag` `get` |
| `SCH_SourcePrimitiveWire` | `sch_SourcePrimitiveWire` | `add` `remove` `removePinWires` |
| `SCH_SourcePrimitiveAttribute` | `sch_SourcePrimitiveAttribute` | `addNetLabel` `updateNetLabel` `removeNetLabel` |
| `SCH_SourcePin` | `sch_SourcePin` | `getGeometry` `setNoConnect` |
| `SCH_SourceDocument` | `sch_SourceDocument` | `getPersistState` `waitForPersistReady` `getFunctionGroups` `transformFunctionGroup` `removeFunctionGroup` |
| Primitive helpers | `sch_SourcePrimitiveArc` / `...Circle` / `...Polygon` / `...Rectangle` / `...Text` | Add / remove primitives (verify signatures with `doc api`) |

`SCH_SourcePin.getGeometry()` returns `side`, `length`, `direction` and `bodyBBox` for every
pin, which is what you need to route wires correctly. Read pin geometry with this API;
never compute pin coordinates yourself.

**Async semantics.** `ok:true` from a Source `add` / `update` means only that the change was
written to the Source data. Netlist, DRC and region queries refresh **asynchronously**,
typically in about one second. For immediate verification use the Source `get` /
`getGeometry` methods; otherwise wait about one second and retry. A stale snapshot taken
right after a write is not a failed write.

**Wait APIs: four different barriers, do not conflate them.**

| API | What it waits for | When to use |
| --- | --- | --- |
| `SCH_SourceDocument.waitForPersistReady({ projectId, docIds?, timeoutMs? })` | Source data flushed to disk for a folder project: `pendingDocs` empty and `pendingManifest` false | After Source writes, before reading `.esch2` / `.epcb2` from disk, closing a project, or handing files to another process. `timeoutMs` defaults to `30000`, max `120000` (invalid values fall back to `30000`). `PERSIST_TIMEOUT` is retryable (raise `timeoutMs` up to the cap); `PERSIST_FAILED` is a real failure; `INTERNAL_ERROR` is a kernel error; cloud / non-folder projects return `{ notApplicable: true }`, which is success. `getPersistState({ projectId })` is the non-blocking snapshot |
| `SCH_Document.waitForAllDocsConsistent()` | Canvas / topology rebuild after schematic edits | Before DRC, netlist, region or rendered-image queries that read the rebuilt canvas |
| `DMT_Project.waitForReady()` | Project tree populated | After `createProject()` / `openProject()`, before reading the tree back with `getCurrentProjectInfo()` |
| `DMT_EditorControl.waitForDocumentReady(tabId)` | A document / tab finished opening | After `openDocument()`, before interacting with that tab |

Disk flush and canvas rebuild are independent chains; choose the barrier for the side your
next operation depends on, and do not use a fixed sleep as a substitute.

**PCB and DMT Source classes have no callable signatures in `doc api`** (marked @alpha or
absent from the help namespace). Verify them with the installed client before use; never copy a
signature from a document. Use the schematic Source classes above.

## 2. Rules and Verification Checkpoints

Follow these rules when acting on the user's behalf:

1. **Use `invoke` for all editor scripting.** The CLI opens all permissions by default, so scripted code can read and write local files and access system interfaces without any extra flags. Mind the ~32 KB OS command-line limit and use `--code-file` for large sources.
2. **Use forward slashes in paths** (`C:/Users/...`). Backslashes are easily mangled when passed through shells and JSON.
3. **Only write inside the project directories.** Confirm the target is inside `APP_PROJECT_DIR` before writing.
4. **Never compute pin coordinates yourself.** Read them back with `SCH_SourcePin.getGeometry()`

5. **Batch large component sets.** Invoke in batches of 20 to 25 components so the timeout budget stays comfortable.
6. **Wait for the editor to settle.** Prefer readiness barriers over fixed sleeps, and use the right one: `SCH_SourceDocument.waitForPersistReady({ projectId })` for disk flush, `SCH_Document.waitForAllDocsConsistent()` for the canvas rebuild before DRC / netlist / rendering, `DMT_Project.waitForReady()` for the project tree, and `DMT_EditorControl.waitForDocumentReady(tabId)` for a tab (section 1.3).
7. **Verify every key command.** Check `ok` in the response, and check that artifacts exist on disk, before moving on or reporting completion.
8. **Keep evidence.** Persist the returned JSON of each step to disk.
9. **Close sessions.** Run `session close --destroy` when a session created by the CLI is no longer needed, so windows do not pile up. Never close or abort a session the user opened unless they ask for it: closing destroys its window and may discard unsaved edits.
10. **Discover, do not guess.** Read `--help` before running a command, and `doc api` / `doc format` before writing API or design-file code. The installed client is the only authority; older examples and online pages may lag.
11. **Announce long operations** to the user before running them.

## 3. Information to Confirm with the User

Before executing, confirm the following with the user:

1. Target project directory (or the project to open).
2. What to build or export (schematic, PCB, netlist, BOM, Gerber, STEP, screenshot, ...).
3. Whether an existing project should be modified, or a new project created.
4. Values that require user decisions (project friendly name, project name, description, and similar) -- do not invent them.

Also remind the user that GUI-only steps (for example, importing an `.eext` extension) can only be performed by the user, and that the online edition is not supported.

## 4. Environment Preparation

### 4.1 Locate the Executable

The command-line client is built into the EasyEDA Pro desktop client and does not need a separate installation. Download and install the client from the [download page](https://easyeda.com/page/download).


The executable is `easyeda-pro` (the domestic edition is named `lceda-pro`). All examples
below use `easyeda-pro`.

After installation, the executable is usually located at (Windows x64 shown here):

```
C:/Program Files/easyeda-pro/easyeda-pro.exe
```

The installer adds that directory to the system `PATH`, so the executable normally works directly in a terminal. If the command is not found, either add the installation directory to `PATH`, or use the full path to the executable.

Specific versions are available from the [client release history](https://prodocs.easyeda.com/en/faq/client-version/) page.

Verify the executable before anything else. The first line of the help output is the product name and version:

```shell
easyeda-pro --help
```

> If the executable is missing entirely, stop and ask the user to install the EasyEDA Pro desktop client. Do not attempt to download or install it yourself.

### 4.2 Verify the Runtime Environment

```shell
easyeda-pro doctor
```

```json
{
	"ok": true,
	"value": {
		"endpoint": "EasyEDAProf126dbc1",
		"connected": false,
		"bridgeVersion": null,
		"versionMatch": null,
		"resultChannel": null
	},
	"logs": [],
	"durationMs": 207
}
```

- `connected: false` means no editor is running. Open an editor window and the field becomes `true`.
- If the endpoint never becomes connected, tell the user to launch EasyEDA Pro manually, then retry.

The same environment can be inspected from inside a script:

```javascript
return {
	isClient: eda.sys_Environment.isClient(),
	isHalfOfflineMode: eda.sys_Environment.isHalfOfflineMode(),
	version: eda.sys_Environment.getEditorCurrentVersion()
};
```

- `SYS_Environment.isClient()` determines whether the current environment is the desktop client.
- `SYS_Environment.isHalfOfflineMode()` determines whether the client runs in semi-offline mode.
- `SYS_Environment.getEditorCurrentVersion()` returns the current editor version.

### 4.3 Project Storage Directory

In semi-offline / fully-offline mode the overseas client's data directory is:

```
%USERPROFILE%\Documents\EasyEDA-Pro
```

Confirm the actual directory from the installed client's `config.json` rather than assuming
this path.

The `config.json` file in that directory records path configuration. `APP_PROJECT_DIR` holds the project directory list:

```json
{
  "APP_PROJECT_DIR": [
    "C:\\Users\\username\\Documents\\EasyEDA-Pro\\projects",
    "C:\\Users\\username\\Documents\\EasyEDA-Pro\\example-projects"
  ]
}
```

The `SYS_FileSystem` APIs are constrained by the client's path whitelist, which is based on these roots and their subdirectories; `SYS_FileSystem.getProjectsPaths()` returns the same list from inside a script. Windows opened by `open` carry a session id that can bypass the whitelist for CLI-driven invocations. Writing exported artifacts into `projects\<project name>\` remains the path of least resistance.

### 4.4 Response Envelope

All commands return the same JSON structure:

```json
{
	"ok": true,
	"value": {},
	"logs": [],
	"durationMs": 12
}
```

On failure:

```json
{
	"ok": false,
	"error": {
		"code": "EXECUTION_ERROR",
		"message": "..."
	}
}
```

Normally only the outermost `ok` field needs to be checked when processing the result.
Two exceptions: for `invoke`, `ok:true` means the code ran, not that the business
operation succeeded (inspect `value`); for `format validate`, `ok:true` can coexist with
`value.ok:false` when validation errors were found (inspect `value.summary` / `value.problems`).
