# Reference index

Read only the file that matches the job in front of you. All five are verbatim vendor
text (see `../SOURCES.md`); the tables below say which one answers which question.

| File | Covers | Read it when |
| --- | --- | --- |
| `01-overview-and-environment.md` | Preface, chapters 1-4: hard facts, Source API, verification rules, what to confirm with the user, locating the executable, `doctor`, project storage, response envelope | Before any work, when you are unsure whether the CLI can do something, or when you need to check `ok`/error semantics |
| `02-commands-invoke-docs.md` | Chapters 5-7: command reference, sessions, MCP server, `invoke` and the code contract, file retrieval/writing, `doc api` / `doc format` queries | When constructing a command line, calling `invoke`, or discovering an API you do not know |
| `03-workflow-a-extension-api.md` | Chapter 8: the full end-to-end editor workflow — project creation, component search, Source-API placement and wiring, barriers, DRC, netlist, BOM, screenshots, PCB, Gerber, ordering | When the task is "build or export something in an existing editor session" |
| `04-workflow-b-eprj3-files.md` | Chapter 9: `.eprj3` structure, record format, multi-document layout, format reference queries, writing page and PCB content | When the task is "generate a project file directly" or "bulk-generate / diff-review a project" |
| `05-choosing-approach-and-cheatsheet.md` | Chapters 10-11: comparison table, the mixed recommended flow, command cheat sheet, frequently used APIs | When deciding between A and B, or when you just need a command name fast |

## Fast lookup

- Do not know what a command is called -> `easyeda-pro --search <keyword>` first, then section 11.1 of `05-choosing-approach-and-cheatsheet.md`
- Need the exact JSON envelope fields -> `01-overview-and-environment.md` section 4.4
- Unsure which barrier to await -> `01-overview-and-environment.md` section 1.3 table
- Writing an `invoke` payload -> `02-commands-invoke-docs.md` chapter 6
- Unknown API class or method -> `02-commands-invoke-docs.md` chapter 7, and climb the ladder cheaply: `doc api --search <kw>` -> `--class-name` -> `--method-name`
- Behaviour the vendor text does not cover (run modes, version gates, verified API shapes) -> `../SKILL.md`, "Verified against a live client"
- Where the vendor text and the installed client disagree -> the client wins; the annotations in `../SKILL.md` record the known divergences
