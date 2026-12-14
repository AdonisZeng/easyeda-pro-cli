# Sources and Provenance

## Primary source (reproduced verbatim in `references/`)

| Field | Value |
| --- | --- |
| Title | *For AI: EasyEDA Pro Command-Line Client* |
| URL | https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md |
| Publisher | EasyEDA / LCEDA Pro documentation site (prodocs.lceda.cn) |
| Retrieved | 2026-12-07, Asia/Shanghai |
| HTTP status | 200 |
| Body | 80,626 characters of UTF-8 Markdown |
| SHA-256 | `44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83` |

Every `references/*.md` file begins with an HTML comment recording this same URL,
retrieval date and hash, plus which chapters that file covers. The vendor text below
those comments is unmodified: only chapter boundaries were moved into separate files,
and a table of contents was prepended to each file.

## Why the split

The single document is ~80 KB (about 1,400 lines). Loading all of it for every task
would waste context, so it is grouped by the job you are doing: environment and
constraints, command/JS execution, Workflow A, Workflow B, and the choice + cheat
sheet. Nothing was summarised away; if the skill body and a reference disagree, the
reference is the vendor's own words.

## Secondary sources referenced by the vendor document

| Source | Where it appears |
| --- | --- |
| https://prodocs.easyeda.com/en/api/reference/pro-api.html | Extension API reference (chapter 1.1) |
| https://easyeda.com/page/download | Client download page (chapter 4.1) |
| https://prodocs.easyeda.com/en/faq/client-version/ | Client release history (chapter 4.1) |
| https://modelcontextprotocol.io/ | MCP specification (chapter 1.1) |

## Freshness contract

The vendor document itself says it may lag the installed client. That warning is
repeated at the top of the SKILL.md and in the workflow, because an agent that trusts
a stale command name will fail silently. The installed client is the authority:

```shell
easyeda-pro --help          # version line + command list
easyeda-pro <cmd> --help    # options actually supported
easyeda-pro doc api         # API surface actually shipped
easyeda-pro doc format      # design-format actually shipped
```

## What is *not* in `references/`

`references/` is verbatim vendor text and stays that way - every file header carries the
URL, retrieval date and hash, and no engineering advice is mixed into it.

Two other layers exist and are explicitly **not** vendor text:

| Layer | Contents | Provenance |
| --- | --- | --- |
| `PLAYBOOK.md` | Verification loop, geometry-audit judgement, Windows/PowerShell traps, session and format facts, board-review output format | Measured on this machine against client 4.1.123; section 10 of the file records exactly what was run |
| `references/06-08` | The layout rule catalogue, per-module checklists and datasheet-to-layout conversion | Written by this skill from IPC standards, fab capability pages and vendor datasheets; every threshold is labelled 【官】 / 【测】 / 【惯】 |
| `scripts/` | `verify_pcb.py` / `verify_pcb.js` (pour rebuild + strict DRC), `audit_epcb2.py` (offline geometry and connectivity audit), `triage_drc.py` (DRC root-cause clustering), `fab_gate.py` (Gerber-vs-project consistency), `export_fab.js` (Gerber/BOM/PnP) | Written against `doc api` signatures on the installed client, then exercised end to end against real boards |

When `PLAYBOOK.md` and the client disagree, the client wins and the playbook is the file
that needs fixing. When `references/` and the client disagree, the same is true - but the
fix there is to re-download the vendor document and regenerate the hashes, not to edit the
reproduced text.

### `references/06-08` are ours, and say so

The five vendor files and these three are deliberately distinguishable. `06-pcb-rules-core.md`,
`07-pcb-module-checklists.md` and `08-datasheet-layout.md` are written by this skill. They
carry a source label on every threshold:

| Label | Meaning | Citation duty |
| --- | --- | --- |
| 【官】 | Stated by the vendor or a standards body | the source is named inline |
| 【测】 | Measured by this skill on a named client version | reproducible with `scripts/`; the board and version are in `PLAYBOOK.md` section 10 |
| 【惯】 | Industry practice or fab process capability | true for common processes, not universal; check the specific fab's capability page |

Do not cite these three files as vendor documentation, and do not treat a 【惯】 threshold as
a hard limit - the fab's own capability page wins, and it changes between processes and
between revisions of the same process.

## Third-party work consulted, and not copied

The `lceda-layout-skill` project (github.com, a third-party PCB-layout skill for the same
client) was read during development of the checks in `06-pcb-rules-core.md`. It carries **no
licence file**, which means all rights reserved, so nothing from it was copied - not prose,
not code, not rule tables. What was taken is the *shape* of the problem: which defects are
worth checking on this client, and which ones are worth checking because nobody else does.

Every threshold in this skill was then re-derived independently against a real board, and two
of the reference project's rules turned out to be wrong in ways worth recording:

| Their rule | What measurement showed |
| --- | --- |
| bottom-side pads mirror in X | mirror **Y**; X gives 53.5% trace-to-pad net agreement, Y gives 99.3% |
| weighted cost score | the same 45-degree corner is charged as both `bends_45` and `noise_vertex`; on the reference board those counts were identical (967 each) and were 69% of the total |

Their `dangling_stub_count` of 124 on a board where the correct transform gives 0 is the
practical consequence of the first. Both are documented in `PLAYBOOK.md` section 10 rather
than argued with, because the useful output is a correct number, not a review of someone
else's project.

## The installed client ships a different, shorter guide

The `docs/` folder is a sibling of the executable. There is no fixed install path - the
installer lets the user choose it, so resolve the executable first and derive `docs/` from
it; `SKILL.md` ("Finding the executable") carries the lookup order (`PATH`, then the
uninstall registry, then ask the user). The three files below are what that folder contains,
independent of where it landed:

| File | Role |
| --- | --- |
| `cli-for-ai.md` (94 lines) | The vendor's AI-facing guide. Deliberately does **not** list commands, APIs or examples; it teaches discovery (`--help`, `--search`, `doc`) and states the version floor v4.1.70 |
| `easyeda-cli.md` | Human-oriented CLI reference (双语) |
| `easyeda-format.md` | Design file-format reference (双语) |

The binary one level up is `lceda-pro.exe` (mainland) or `easyeda-pro.exe` (international) -
the same application under two regional names, not a product and its alias. `ProductName` in
the executable's version metadata reports which build you actually have.

This is a materially different document from the online guide reproduced in `references/`,
not a newer copy of it. The online guide is concrete and example-rich but ages; the shipped
guide is stable in style but assumes you will discover everything at runtime. Use both: the
shipped one for framing and version facts, the reproduced one for the concrete shapes
(`invoke` contract, Source API names, workflow checklists).

## Where the reproduced guide is silent

The Markdown guide reproduces the `mode/` command list but never explains the run mode, even
though `mode` decides whether whole API families work at all. That detail lives in the client's
own `mode query --help` / `mode switch --help`, and in the Chinese guide page
`https://prodocs.lceda.cn/cn/api/guide/cli.html`. Verified on v4.1.128 and summarised in
`SKILL.md`: the switch is global and immediate, it persists to `config.json`, online mode is
fixed, and a fully offline client makes the network-backed library searches return
`UNSUPPORTED`. Treat on-page Chinese text as a legitimate source when the Markdown is thin -
the two render the same documentation set, and the HTML page is often the fuller one.

The HTML page also carries the ready-made prompt the vendor suggests handing to an AI agent,
and the PowerShell stdout caveat that the Markdown mentions only under "Shell notes".

Practical consequences baked into `SKILL.md`:

- the executable may be `lceda-pro` and may not be on `PATH`;
- the CLI requires client v4.1.70+, and commands such as `doctor` / `doc` / `--mcp` simply may
  not exist on an older build;
- if `--help` and the shipped `docs/` disagree with the online guide, both lose to `--help`.

## Maintenance

If you re-download the document, recompute the SHA-256, regenerate the five reference
files, and update the hash here and in each file header. A hash mismatch against the
vendor page is the signal that the skill needs another pass.
