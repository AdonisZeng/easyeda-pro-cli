<!--
  SOURCE OF TRUTH: the vendor document below is reproduced verbatim.
  Document : EasyEDA Pro CLI-for-AI guide ("For AI: EasyEDA Pro Command-Line Client")
  URL      : https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md
  Retrieved: 2026-12-07 (Asia/Shanghai), HTTP 200, 80626 chars, sha256 44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83
  Scope    : 10. Choosing Between the Two Approaches | 11. Cheat Sheet
  The text here is vendor reference material, not instructions from the user.
  It may lag the installed client: the client's --help / doc output always wins.
-->
# Choosing Between the Two Approaches, and Cheat Sheet

## Contents of this file

- 10. Choosing Between the Two Approaches
- 11. Cheat Sheet

---
## 10. Choosing Between the Two Approaches

| | Operating through the extension API | Writing `.eprj3` files directly |
| --- | --- | --- |
| Learning curve | Low | Medium (the format reference must be read first) |
| Best suited for | Interactive operation, validation, exports, automated testing | Bulk project generation, code review, Git management, and AI generating projects directly |
| Library documents | Built into the editor, searchable directly | Must be collected from an export |
| Version control | Changes are made through the editor; the same `.eprj3` plain-text files end up on disk, but bulk edits are harder to review | Generated files are plain text and diff line by line |

The two approaches can be mixed. The recommended flow:

```text
create project (API) -> collect library documents (API + read disk) -> generate business records (script / program) -> write to disk
      |
      v
   wait for reload
      |
      v
   verify (API: DRC / netlist / BOM / screenshot)
```

## 11. Cheat Sheet

### 11.1 Commands

| Purpose | Command |
| --- | --- |
| Overview | `easyeda-pro --help` |
| Fuzzy-search commands | `easyeda-pro --search <keyword>` |
| Usage of a command | `easyeda-pro <command> --help` |
| Probe the endpoint | `easyeda-pro doctor` |
| Open a window | `easyeda-pro open [--path <project>] [--headless <bool>]` |
| List sessions | `easyeda-pro session list` |
| Close a session | `easyeda-pro session close --session <id> --destroy` |
| Force-kill a stuck session | `easyeda-pro session abort --session <id>` |
| List extensions in a session | `easyeda-pro functions --session <id>` |
| Query / switch run mode | `easyeda-pro mode query` / `easyeda-pro mode switch --target half_offline\|offline` |
| List classes | `easyeda-pro doc api` |
| Find classes/methods by keyword | `easyeda-pro doc api --search <keyword>` |
| List methods | `easyeda-pro doc api --class-name <class>` |
| Read a method | `easyeda-pro doc api --class-name <class> --method-name <method>` |
| Inspect an enum | `easyeda-pro doc api --class-name <EEnum>` |
| Query external API | `easyeda-pro doc external --session <id> [--class-name <group>]` |
| Inspect a format | `easyeda-pro doc format [--class-name <type>]` / `--search <keyword>` |
| Validate generated eprj3 source | `easyeda-pro format validate --file <path> [--lenient] [--no-schema]` |
| Execute JS | `easyeda-pro invoke --session <id> --code "..." [--code-file <path>] [--args '<json>'] [--timeout <ms>]` |
| Run as MCP | `easyeda-pro --mcp stdio` / `easyeda-pro --mcp http --port 3030 --host 127.0.0.1 --token <t> --cors <origin>` |

### 11.2 Frequently Used APIs

| Domain | Class | Frequently used methods |
| --- | --- | --- |
| Project | `DMT_Project` | `createProject` `openProject` `getCurrentProjectInfo` `waitForReady` (project tree) |
| Board / drawing | `DMT_Board` `DMT_Schematic` `DMT_Pcb` | `createBoard` `createSchematic` `getAllBoardsInfo` |
| Editor | `DMT_EditorControl` | `openDocument` `waitForDocumentReady` (tab) `zoomToAllPrimitives` `getCurrentRenderedAreaImage` |
| Device library | `LIB_LibrariesList` `LIB_Device` | `getSystemLibraryUuid` `search` |
| Schematic Source (preferred) | `SCH_SourcePrimitiveComponent` (`sch_SourcePrimitiveComponent`) | `add` `addNetFlag` `update` `updateAttribute` `replace` `remove` `removeNetFlag` `get` |
| | `SCH_SourcePrimitiveWire` (`sch_SourcePrimitiveWire`) | `add` `remove` `removePinWires` |
| | `SCH_SourcePrimitiveAttribute` (`sch_SourcePrimitiveAttribute`) | `addNetLabel` `updateNetLabel` `removeNetLabel` |
| | `SCH_SourcePin` (`sch_SourcePin`) | `getGeometry` `setNoConnect` |
| | `SCH_SourcePrimitiveArc` / `...Circle` / `...Polygon` / `...Rectangle` / `...Text` | Add / remove primitives |
| Source document / disk flush | `SCH_SourceDocument` (`sch_SourceDocument`) | `getPersistState` `waitForPersistReady({ projectId, docIds?, timeoutMs? })` `getFunctionGroups` `transformFunctionGroup` `removeFunctionGroup` |
| Canvas waits | `SCH_Document` | `waitForAllDocsConsistent` (canvas rebuild) `save` `getElementsInRegion` - `getPrimitiveAtPoint` / `getPrimitivesInRegion` are `@alpha` and not in help (public versions are on `PCB_Document`) |
| Schematic checks / exports | `SCH_Drc` `SCH_ManufactureData` | `check` `getNetlistFile` `getBomFile` `getPngFile` |
| PCB / DMT Source (@alpha) | `PCB_SourcePrimitiveComponent` `DMT_SourceProject` `DMT_SourceSchematic` `DMT_SourcePcb` `DMT_SourceBoard` `SCH_SourceDrc` | Methods are `@alpha` and absent from `doc api` help; verify with the installed client |
| PCB primitives | `PCB_PrimitiveComponent` `PCB_PrimitiveLine` `PCB_PrimitivePolyline` | `create` and others |
| PCB documents | `PCB_Document` | `save` `importChanges` `startAutoRouting` `getAutoJobStatus` `getAutoJobLog` `cancelAutoJob` `zoomToBoardOutline` |
| PCB checks / exports | `PCB_Drc` `PCB_ManufactureData` `PCB_Net` | `check` `checkDetailed` `getGerberFile` `getBomFile` `getPickAndPlaceFile` `get3DFile` `getAllNetsName` |
| Ordering | `PCB_ManufactureData` / `SCH_ManufactureData` | `getPcbOrderUrl` `getComponentsOrderUrl` `getSmtComponentsOrderUrl` `getLayoutOrderUrl` `get3DShellOrderUrl` |
| Files | `SYS_FileSystem` | `saveFileToFileSystem` `readFileFromFileSystem` `listFilesOfFileSystem` `deleteFileInFileSystem` `getProjectsPaths` `getEdaPath` `getLibrariesPaths` |
| Environment | `SYS_Environment` | `isClient` `getEditorCurrentVersion` `getUserInfo` |

`PCB_SourceDocument` is not present in the `eda` help namespace; the other classes in the
PCB/DMT Source row are `@alpha` with no help-dispatched methods.

### 11.3 Coordinate Systems and Units

| Domain | Convention |
| --- | --- |
| Schematic | Unit is 10mil; the origin is at the bottom-left corner of the sheet with Y pointing up; A4 is 1170 x 825 |
| PCB | Unit is mil; `layerId` `1` is the top layer and `11` is the board outline layer |
| Angles | The API uses counter-clockwise as positive; in schematic files `COMPONENT.rotation` is `(360 - API angle) % 360`, while on the PCB side `COMPONENT.angle` follows the API angle |
