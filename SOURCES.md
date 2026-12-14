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
| `references/06-09` | The layout rule catalogue, per-module checklists, datasheet-to-layout conversion, and schematic-drawing mechanics | Written by this skill from IPC standards, fab capability pages, vendor datasheets and the official `easyeda` repositories listed below; every threshold is labelled 【官】 / 【测】 / 【惯】, and `09` adds 【官-S】 / 【官-E】 for the two official skills it draws on |
| `scripts/` | `verify_pcb.py` / `verify_pcb.js` (pour rebuild + strict DRC), `audit_epcb2.py` (offline geometry and connectivity audit), `triage_drc.py` (DRC root-cause clustering), `fab_gate.py` (Gerber-vs-project consistency), `export_fab.js` (Gerber/BOM/PnP) | Written against `doc api` signatures on the installed client, then exercised end to end against real boards |

When `PLAYBOOK.md` and the client disagree, the client wins and the playbook is the file
that needs fixing. When `references/` and the client disagree, the same is true - but the
fix there is to re-download the vendor document and regenerate the hashes, not to edit the
reproduced text.

### `references/06-09` are ours, and say so

The five vendor files and these four are deliberately distinguishable. `06-pcb-rules-core.md`,
`07-pcb-module-checklists.md`, `08-datasheet-layout.md` and `09-schematic-drawing.md` are
written by this skill. They carry a source label on every threshold:

| Label | Meaning | Citation duty |
| --- | --- | --- |
| 【官】 | Stated by the vendor or a standards body | the source is named inline |
| 【测】 | Measured by this skill on a named client version | reproducible with `scripts/`; the board and version are in `PLAYBOOK.md` section 10 |
| 【惯】 | Industry practice or fab process capability | true for common processes, not universal; check the specific fab's capability page |
| 【官-S】 | Stated by the official `easyeda/enhanced-schematic-skill` | official, but written for the WebSocket bridge, not for `invoke`; treat as strong evidence, not as a CLI contract |
| 【官-E】 | Stated by the official `easyeda/eprj3-skill` | official, MIT; covers the offline file route |

Do not cite these four files as vendor documentation, and do not treat a 【惯】 threshold as
a hard limit - the fab's own capability page wins, and it changes between processes and
between revisions of the same process.

### The official `easyeda` GitHub organisation

The vendor publishes a whole shelf of repositories, and they are not interchangeable: each
one is a different contract with a different licence. The ones this skill has read, and what
each contributed:

| Repository | Licence | Commit read | What it is | What this skill took |
| --- | --- | --- | --- | --- |
| [`easyeda/eprj3-skill`](https://github.com/easyeda/easyeda-eprj3-skill) | MIT | `acb1ed3` (v2.2.11, 2026-11-22) | Authoring `.eprj3` from a `design.json` **without** a client; five offline gates; a thin CLI bridge | The cross-page rule in `references/09` §6.6; the `--owner` hidden-boot technique, which is **not** in any other official document |
| [`easyeda/enhanced-schematic-skill`](https://github.com/easyeda/easyeda-enhanced-schematic-skill) | none stated | `0c4b9a0` (2026-07-31) | Placing parts on a sheet and fanning every pin out to a net flag/port | Nearly all of `references/09`: the Y-up rectangle semantics, the pin-rotation→flag-direction table, `createNetFlag` / `createNetPort`, and four of its seventeen pitfalls |
| [`easyeda/cli-skill`](https://github.com/easyeda/easyeda-cli-skill) | Apache-2.0 | `0bbcd31` (2026-12-09) | Cross-platform client **detector** plus a 794-line CLI workflow guide | The v4.1.79 version row, the `--search` 50-match cap and its mutual exclusion with narrowing flags, the `tmp/` escape hatch, the 900-second autoroute cap, the error-code list, the "probe, don't just stat" detector rule |
| [`easyeda/schematic-review-skill`](https://github.com/easyeda/easyeda-schematic-review-skill) | Apache-2.0 | `9158d0e` (2026-11-20) | Netlist-driven **schematic** review, 55 rules, HTML report | Three mechanisms: skipped checks reported by name instead of silently passing, severity driven by evidence quality (`confidence`), and paired positive/negative tests per rule. Its 55 pin-name rules are **not** portable - see the `.epcb2` note in `references/06`. Its self-contained HTML report is the model for `scripts/report_html.py`, but not its code |
| [`easyeda/api-skill`](https://github.com/easyeda/easyeda-api-skill) | none stated | `0a4d671` (2026-12-14) | Generated API reference: 184 classes, 136 enums, 514 interfaces, 47 types | Consulted as a second opinion on `doc api` output; **not vendored**, because `doc api` is the authority for the installed version and this repo is a snapshot |
| [`easyeda/client-cli`](https://github.com/easyeda/easyeda-client-cli) | none stated | `5452c63` (2026-11-02) | The three `.md` files that ship in the client's `docs/` folder | Confirmed that the shipped `docs/cli-for-ai.md` is byte-identical to this repo's copy (line endings aside) |
| [`easyeda/using-easyeda-cli-to-design-pcb-with-ai`](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai) | none stated | `84560a0` (2026-12-03) | A complete 294-part, 4-layer board built through the CLI, plus the prompts and a known-issues list | The known-issues list quoted in `SKILL.md` ("the CLI does not run SPICE", "no EM/thermal simulation"); the reference-board numbers used as a scale sanity check |

Two things worth stating plainly, because they are easy to get wrong:

1. **"Official" does not mean "authoritative for your client".** `api-skill` is a generated
   snapshot; `doc api` on the installed build is the contract. Where they differ, `doc api`
   wins - that is the whole premise of `SKILL.md`.
2. **Most of these repositories carry no licence file.** For the ones marked "none stated",
   nothing was copied - only facts were read and re-derived, in the same spirit as the
   third-party note below. `eprj3-skill` (MIT) and the two Apache-2.0 skills are the only ones
   where copying would even be permissible.
3. **A rule being official does not make it implementable.** `schematic-review-skill` keys most
   of its 55 rules on pin *names*, and a `.epcb2` `PAD` record carries only a `num`. What was
   absorbed from it is its mechanism, not its rule set; the reason is written down in
   `references/06` under "What is *not* decidable from a `.epcb2`".

### Third-party work consulted, and not copied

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
