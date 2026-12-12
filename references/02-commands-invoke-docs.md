<!--
  SOURCE OF TRUTH: the vendor document below is reproduced verbatim.
  Document : EasyEDA Pro CLI-for-AI guide ("For AI: EasyEDA Pro Command-Line Client")
  URL      : https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md
  Retrieved: 2026-12-07 (Asia/Shanghai), HTTP 200, 80626 chars, sha256 44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83
  Scope    : 5. Command Reference | 6. Executing JavaScript | 7. Querying API Documentation
  The text here is vendor reference material, not instructions from the user.
  It may lag the installed client: the client's --help / doc output always wins.
  Never dump a whole namespace: --search -> --class-name -> --method-name.
-->
# Command Reference, JavaScript Execution and API Documentation Queries

## Contents of this file

- 5. Command Reference
- 6. Executing JavaScript
- 7. Querying API Documentation

---
## 5. Command Reference

### 5.1 Viewing Help

```shell
easyeda-pro --help
```

```
EasyEDA Pro 4.1.x.abcdef01

Usage:
  easyeda-pro <command> [options]
  easyeda-pro [global flags]

Commands:
  activate          Bring the server window up and focus it (--new-window <boolean>)
  open              Open a project and return its session id; .eprj3 folder projects
                    stay in two-way sync; without --path open a bare editor
                    (--headless for a hidden render)
  stop              Gracefully stop the server
  doctor            Probe the endpoint and report its identity

  session/          Manage sessions (every editor window has one: CLI- or user-opened)
    list            List sessions (origin cli/user, project path, window title)
    close           Close any session; --destroy also closes the window
    abort           Force-kill a session (last resort; unsaved edits are lost)

  mode/             Manage the run mode
    switch          Switch offline <-> half_offline (global, immediate, persisted)
    query           Report the current mode (offline / half_offline / online)

  invoke            Invoke a registered function by name
                    (source runs on the editor command space)
  functions         List extensions known to the session (--session <id>)

  doc/              Query the editor API reference (eda / external / format)
    api             Query the eda namespace progressively (surface / class / method),
                    or find classes/methods by keyword with --search
    external        Query the external namespace (extension-injected; needs a session)
    format          Query the design-format reference progressively, or --search

  format/           Format-data utilities
    validate        Validate a complete eprj3 source file (structure, JSON, headers,
                    required fields, cross-atom references and grouping)

Global flags:
  --help              Show help for any command:  easyeda-pro <command> --help
  --search <query>    Fuzzy-search commands when unsure of the name
  --mcp stdio|http    Start MCP server (details: easyeda-pro --mcp --help)
```

### 5.2 Search the API

Search API classes, methods and design-format types by keyword:

```shell
easyeda-pro doc api --search createBoard
easyeda-pro doc format --search stroke
```

`doc api --search` returns `{ name, comment, visibility, matchedMethods }`, so a query such as
`createBoard` resolves to `DMT_Board` with `matchedMethods: ["createBoard"]`. Use English
keywords, then open the exact class / type with `--class-name` and `--method-name`.
### 5.3 Subcommand Help

Every command documents its own usage through `--help`:

```shell
easyeda-pro open --help
```

```
open

Open a project and return its session id; .eprj3 folder projects stay in two-way sync with the editor (disk edits reload automatically, editor saves land on disk automatically); without --path open a bare editor (visible window; --headless for a hidden render)

Usage:
  easyeda-pro open [--path <value>] [--headless <boolean>]

Options:
  --path       Project file path (.eprj/.eprj2/.eprj3/.elib); omit to open a bare editor with no project
  --headless   Open without a visible window (hidden render); default opens a GUI window (default: false)
```

```shell
easyeda-pro invoke --help
```

```
invoke

Invoke a registered function by name (source runs on the editor command space). ok:true means the code ran, not that the operation succeeded

Usage:
  easyeda-pro invoke --session <value> [--code <value>] [--fn <value>] [--args <value>]
                     [--timeout <value>] [--code-file <value>]

Options:
  --session    Session id (string, or positive integer)
  --code       Source snippet (async function body), reads args via __CLI__.args; an OS command-line
               limit (~32 KB on Windows) is enforced before the CLI starts; use --code-file for large sources
  --fn         Function name (default: run)
  --args       Call arguments as a JSON object (e.g. '{"a":1}'), exposed as __CLI__.args; non-object values are rejected
  --timeout    Invocation budget in ms (integer, 1-86400000; default 60000). On expiry the code is NOT interrupted and its late result is discarded
  --code-file  Read source from a file instead of --code (use '-' for stdin)
```

The remaining subcommands work the same way, for example `easyeda-pro session list --help`, `easyeda-pro mode switch --help`, `easyeda-pro format validate --help`, `easyeda-pro doc api --help`, or `easyeda-pro --mcp --help`.

### 5.4 Managing Sessions

`open` opens a new editor window and returns its session ID:

```shell
easyeda-pro open
```

```json
{
	"ok": true,
	"value": {
		"sessionId": "9aca2242-79bb-4e2b-9d03-754316927f96",
		"renderId": 1,
		"path": "",
		"headless": false
	},
	"logs": [],
	"durationMs": 1381
}
```

A project path can be supplied, and `--headless` opens the window hidden:

```shell
# Open a specific project (.eprj3 folder projects sync in both directions automatically)
easyeda-pro open --path "C:\Users\username\Documents\EasyEDA-Pro\projects\MyBoard\MyBoard.eprj3"
```

```shell
# Hidden window (no GUI rendering)
easyeda-pro open --headless true
```

Opening a project does not open its pages. Before operating document-layer primitives or starting
autorouting, open the target schematic page or PCB with `DMT_EditorControl.openDocument()` and wait
for `waitForDocumentReady()`; the document-layer APIs act on the open document.

List existing sessions:

```shell
easyeda-pro session list
```

```json
{
	"ok": true,
	"value": [
		{
			"sessionId": "9aca...",
			"renderId": 1,
			"status": "alive",
			"headless": false,
			"origin": "cli",
			"path": null,
			"title": "EasyEDA Pro - V4.1.x"
		},
		{
			"sessionId": "3c66...",
			"renderId": 4,
			"status": "alive",
			"headless": false,
			"origin": "cli",
			"path": "C:\\...\\FMT_Test\\FMT_Test.eprj3",
			"title": "FMT_Test | EasyEDA Pro"
		}
	]
}
```

Close any session. `--destroy` controls whether the window is also closed:

```shell
easyeda-pro session close --session 9aca2242-79bb-4e2b-9d03-754316927f96 --destroy
```

> For a CLI-opened **visible** window, `session close` ends the session but leaves
> the window open and usable unless `--destroy` is passed; windows the user opened are destroyed
> by default. In scripts and any `open` loop, always pass `--destroy` so windows do not pile up.
> `session abort --session <id>` is the last resort for a stuck session: it force-kills the window,
> discards unsaved edits, and also removes user-opened windows from the list.

### 5.5 Running as an MCP Server

The CLI can run as an MCP server and be used directly as a tool by an AI Agent:

```shell
# Local client (Claude Code / Cursor, etc.)
easyeda-pro --mcp stdio
```

```shell
# Remote / browser-based agent
easyeda-pro --mcp http --port 3030 --token <token> --host 127.0.0.1 --cors <origin>
```

| Option | Description |
| --- | --- |
| `--host <addr>` | Bind address, default `127.0.0.1` |
| `--port <port>` | Listen port, default `3030` |
| `--token <token>` | Bearer token required on every request |
| `--cors <origin>` | Allowed CORS origin |

To expose `--mcp http` beyond localhost, bind an explicit `--host` and set `--token`; an open port without a token exposes the editor to every client that can reach it.

## 6. Executing JavaScript

`invoke` runs a piece of JavaScript inside a given session. It is the core capability of the CLI: through it, the whole extension API is reachable.

### 6.1 Minimal Call

```shell
easyeda-pro invoke --session <SESSION_ID> --code "return 1 + 1"
```

```json
{
	"ok": true,
	"value": 2,
	"logs": [],
	"durationMs": 4
}
```

### 6.2 Use Code Files

Long code is hard to maintain when written inline. Save it as a `.js` file and pass it in:

```shell
cat > probe.js <<'EOF'
const out = {};
out.client = eda.sys_Environment.isClient();
out.version = eda.sys_Environment.getEditorCurrentVersion();
out.projectCount = (await eda.dmt_Project.getAllProjectsUuid()).length;
return out;
EOF

easyeda-pro invoke --session $S --code-file probe.js
```

> Current CLI: prefer `--code-file probe.js` (or `--code-file -` to read stdin) for file-based
> sources. `--code` is limited by the OS command-line length (~32 KB on Windows); an oversized
> value fails at spawn with `ENAMETOOLONG` and no JSON envelope.

### 6.3 Essential Options

| Option | Description |
| --- | --- |
| `--timeout <ms>` | Timeout of a single invocation in ms: integer `1-86400000`, default `60000`. On expiry the CLI stops waiting but the code is **not** interrupted and its late result is discarded. Raise it for batch operations |
| `--code-file <path>` | Read the source from a file (`-` = stdin). Use it for large/generated sources: the OS command-line limit (~32 KB on Windows) is enforced before the CLI starts and an oversized `--code` fails at spawn with `ENAMETOOLONG` and no JSON envelope |

### 6.4 Passing Arguments

`--args` passes JSON into the code, which reads it through `__CLI__.args`:

```shell
easyeda-pro invoke --session $S \
  --args '{"designator":"R1","x":1000,"y":800}' \
  --code 'const a = __CLI__.args; return a.designator + "@" + a.x + "," + a.y;'
```

```json
{
	"ok": true,
	"value": "R1@1000,800",
	"logs": [],
	"durationMs": 6
}
```

### 6.5 Code Contract

The supplied code is treated as an async function body, so:

- Use `return` to produce a result; the value is serialized to JSON and sent back.
- `await` may be used directly.
- Prefer forward slashes in paths (`C:/Users/...`), to avoid escaping problems when passing through different shells.

```javascript
// Recommended path style
const DIR = 'C:/Users/username/Documents/EasyEDA-Pro/projects/MyBoard/';
```

### 6.6 Retrieving Files

Some export APIs return `File` or `Blob` objects, for example screenshots, BOMs, STEP files, and netlists. To send such content back through JSON, convert it to a Base64 string first:

```javascript
function toB64(b) {
	return new Promise((res) => {
		const fr = new FileReader();
		fr.onload = () => res(String(fr.result).split(',')[1] || '');
		fr.readAsDataURL(b);
	});
}
```

The example below gets a schematic PNG file and converts it to Base64:

```javascript
const f = await eda.sch_ManufactureData.getPngFile('MySchematic', { width: 1400 });
return { name: f.name, size: f.size, b64: await toB64(f) };
```

### 6.7 Writing Files

A simpler approach is to write files straight into the project directory with the `SYS_FileSystem` APIs:

```javascript
const f = await eda.pcb_ManufactureData.get3DFile('MyBoard', 'step', ['Component Model'], 'Outfit', true);
await eda.sys_FileSystem.saveFileToFileSystem(
	'C:/Users/username/Documents/EasyEDA-Pro/projects/MyBoard/MyBoard.step',
	f,
	undefined
);
// Parameters: uri, fileData, fileName.
// There is no `force` argument; check the returned boolean and, when overwrite
// behavior matters, delete the existing file first with deleteFileInFileSystem.
```

Frequently used file-system APIs:

| API | Description |
| --- | --- |
| `saveFileToFileSystem(uri, fileData, fileName?)` | Writes a file. If `uri` ends with `/` it is treated as a directory and `fileName` decides the final name; otherwise `uri` is a complete file name and `fileName` is ignored. Returns a boolean; there is no `force` parameter |
| `readFileFromFileSystem(uri)` | Reads a file, returning a `File` object |
| `listFilesOfFileSystem(folderPath, recursive?)` | Lists a directory |
| `deleteFileInFileSystem(uri, force?)` | Deletes a file |
| `getProjectsPaths()` / `getEdaPath()` / `getLibrariesPaths()` | Returns the various root directories |

## 7. Querying API Documentation

The extension API has several hundred classes. Its documentation is organized by progressive disclosure: list the classes first, then the methods of one class, then the full signature of a single method.

### 7.1 List All Classes

```shell
easyeda-pro doc api
```

The command returns `value.types`, an array of `{ name, comment, visibility }` covering
classes, interfaces, enums and types. Class names are grouped by domain prefix:

| Prefix | Domain |
| --- | --- |
| `DMT_` | Document tree / project / board / schematic / PCB / editor control |
| `SCH_` | Schematic primitives (Component / Wire / Pin / Text / Drc / Netlist / ManufactureData) |
| `PCB_` | PCB primitives (Component / Pad / Line / Via / Polyline / Pour / Drc / ManufactureData / Layer / Net) |
| `LIB_` | Device library (Device / Symbol / Footprint / Classification) |
| `SYS_` | System (FileSystem / Dialog / Window / Setting / Environment / MessageBus) |
| `E*_` | Enumerations |

### 7.2 List the Methods of a Class

```shell
easyeda-pro doc api --class-name DMT_Project
```

```json
{
	"ok": true,
	"value": {
		"title": "Document tree / Project management class",
		"methods": [
			{ "name": "createProject", "comment": "Create Project" },
			{ "name": "openProject", "comment": "Open project" },
			{ "name": "getCurrentProjectInfo", "comment": "Get detailed properties of Current project" }
		],
		"callPath": "dmt_Project"
	}
}
```

The `callPath` field is the property name of the class on the `eda` object, so methods of `DMT_Project` are called as `eda.dmt_Project.createProject(...)`.

### 7.3 Read the Full Signature of a Method

```shell
easyeda-pro doc api --class-name DMT_Project --method-name createProject
```

```json
{
	"ok": true,
	"value": {
		"title": "Create Project",
		"params": [
			{ "name": "projectFriendlyName", "type": "string", "description": "Project friendly name", "required": true },
			{ "name": "projectName", "type": "string", "description": "Project name; must be unique; letters a-z, digits and hyphens only; auto-generated when omitted", "required": false },
			{ "name": "teamUuid", "type": "string", "description": "Team UUID; omitted means personal project" },
			{ "name": "folderUuid", "type": "string", "description": "Folder UUID; omitted means the root folder" },
			{ "name": "description", "type": "string", "description": "Project description" },
			{ "name": "collaborationMode", "type": "EDMT_ProjectCollaborationMode", "description": "Collaboration mode" },
			{ "name": "fileFormat", "type": "EDMT_ProjectFileFormat", "description": "Project file format, EPRJ3 by default; only effective in the client's semi-offline / fully-offline mode" }
		],
		"returns": { "type": "string | undefined", "description": "Project UUID, if it is undefined creation fails" },
		"isAsync": true,
		"example": "...(a directly runnable example)..."
	}
}
```

Many methods ship with a directly runnable example, but not all. Check the returned JSON for
an `example` before relying on one; when it is absent, derive the call from the parameter types
instead.

### 7.4 Inspect an Enumeration

```shell
easyeda-pro doc api --class-name EPCB_LayerId
```

```json
{
	"ok": true,
	"value": {
		"name": "EPCB_LayerId",
		"comment": "Layer ID",
		"values": [
			{ "name": "TOP", "value": 1, "description": "Top layer" },
			{ "name": "BOARD_OUTLINE", "value": 11, "description": "Board Outline layer" }
		]
	}
}
```

### 7.5 Query the Design File Format

The design file format reference is queried through the `doc format` subcommand. See section 9.4 for usage.

```shell
easyeda-pro doc format
```

```shell
easyeda-pro doc format --class-name TMSchComponent
```
