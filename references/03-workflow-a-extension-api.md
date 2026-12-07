<!--
  SOURCE OF TRUTH: the vendor document below is reproduced verbatim.
  Document : EasyEDA Pro CLI-for-AI guide ("For AI: EasyEDA Pro Command-Line Client")
  URL      : https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md
  Retrieved: 2026-12-07 (Asia/Shanghai), HTTP 200, 80626 chars, sha256 44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83
  Scope    : 8. Workflow A: Drawing a Schematic with the Extension API
  The text here is vendor reference material, not instructions from the user.
  It may lag the installed client: the client's --help / doc output always wins.
-->
# Workflow A: Drawing a Schematic and PCB through the Extension API

## Contents of this file

- 8. Workflow A: Drawing a Schematic with the Extension API

---
## 8. Workflow A: Drawing a Schematic with the Extension API

This workflow builds a voltage-divider and filter circuit from scratch with the Source APIs
(section 1.3), then exports the netlist, the BOM, and a screenshot.

Typical flow: **check the CLI -> create/open a project -> draw the schematic -> PCB layout and
routing -> clear DRC -> export Gerber / BOM / pick-and-place -> place the order (or hand the
files off for ordering).** Section 8.1-8.6 cover the schematic, 8.7-8.11 the checks and
schematic exports, 8.12 the PCB, 8.13 the manufacturing exports, and 8.14 ordering.

```text
VCC --+-- R1(1kOhm) --+-- MID -- R2(10kOhm) --+-- GND
      |               |                       |
      |               +-- C1(100nF) ----------+   (C1 in parallel with R2)
      |
      +-- R3(1kOhm) --------------------------+   (R3 shunts VCC to GND)
```

### 8.1 Create a Session

```shell
easyeda-pro open
export S=9aca2242-79bb-4e2b-9d03-754316927f96
```

### 8.2 Create a Project

`DMT_Project.createProject()` creates an empty project and `DMT_Project.openProject()` opens it.
Create the schematic, its page, the PCB and the board explicitly, then wait for the project tree
before reading it back:

```javascript
// step1_create_proj.js
const uuid = await eda.dmt_Project.createProject(
	'MyBoard', // friendly name
	'my-board', // project name (letters / digits / hyphens)
	undefined, // team, empty means personal
	undefined, // folder, empty means root
	'Tutorial sample project', // description
	undefined, // collaboration mode
	EDMT_ProjectFileFormat.EPRJ3 // folder project format
);
await eda.dmt_Project.openProject(uuid);
await eda.dmt_Project.waitForReady();

const schUuid = await eda.dmt_Schematic.createSchematic();
const pageUuid = await eda.dmt_Schematic.createSchematicPage(schUuid);
const pcbUuid = await eda.dmt_Pcb.createPcb();
const boardName = await eda.dmt_Board.createBoard(schUuid, pcbUuid);
await eda.dmt_Project.waitForReady();

return { uuid, board: boardName, schematic: schUuid, page: pageUuid, pcb: pcbUuid };
```
```shell
easyeda-pro invoke --session $S --code-file step1_create_proj.js
```

```json
{
	"ok": true,
	"value": {
		"uuid": "5d3ca5e2...",
		"board": "Board1",
		"schematic": "7a1c9e3b4d82f506",
		"page": "429e4af1f4a665c3",
		"pcb": "509258b8ebfffb42"
	},
	"logs": [],
	"durationMs": 2611
}
```

Saving the documents writes their source files under `projects/MyBoard/`. Read the actual file names from disk.

### 8.3 Search for Devices

`LIB_LibrariesList.getSystemLibraryUuid()` returns the system library UUID, and `LIB_Device.search()` searches for devices in a library:

```javascript
// step2_search.js
const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const items = await eda.lib_Device.search('0603WAF1001T5E');
return {
	systemLibrary: sysLib,
	first: {
		name: items[0].name,
		uuid: items[0].uuid,
		lcsc: items[0].otherProperty?.supplierId, // see getByLcscIds for exact LCSC lookup
		libraryUuid: items[0].libraryUuid
	}
};
```

```json
{
	"ok": true,
	"value": {
		"systemLibrary": "0819f05c4eef4c71ace90d822a990e87",
		"first": {
			"name": "0603WAF1001T5E",
			"uuid": "18db11499a04403ba8c98e2f7a687fbc",
			"lcsc": "C21190",
			"libraryUuid": "0819f05c4eef4c71ace90d822a990e87"
		}
	},
	"durationMs": 7282
}
```

> In half-offline mode the system library's queries go online and it contains many real devices
> with LCSC numbers, footprints and 3D models. `search()` is fuzzy and can return near matches or
> community pseudo-numbers, so do not assume every hit is an exact part: use `getByLcscIds()` /
> `searchByProperties()` for exact LCSC parts and `batchSearchDevices()` for bulk selection before
> feeding results into placement APIs.

The devices used in this example:

| Device | LCSC part number | Description |
| --- | --- | --- |
| `0603WAF1001T5E` | C21190 | 1kOhm 0603 |
| `0603WAF1002T5E` | C25804 | 10kOhm 0603 |
| `CC0603KRX7R9BB104` | C14663 | 100nF 0603 |

### 8.4 Place Components and Net Flags with Source APIs (Preferred)

Source writes address documents by name, so you do not have to open a page first. Read
`projectId`, `schematicName` and `pageName` from `getCurrentProjectInfo()` (note that
`pageName` is a name, not the page UUID) and pass them to every call. Each `invoke` is a
fresh JavaScript function body, so re-derive this context (or pass ids with `--args`) in
every snippet; variables do not persist between invocations.

```javascript
// step3_place_source.js
const p = await eda.dmt_Project.getCurrentProjectInfo();
const ctx = {
  projectId: p.uuid,
  schematicName: p.data[0].schematic.name,
  pageName: p.data[0].schematic.page[0].name
};
const LIB = '0819f05c4eef4c71ace90d822a990e87';
const R1K = { libraryUuid: LIB, name: '0603WAF1001T5E' };
const R10K = { libraryUuid: LIB, name: '0603WAF1002T5E' };
const C100 = { libraryUuid: LIB, name: 'CC0603KRX7R9BB104' };

const placed = [];
for (const [ref, dev, x, y] of [
  ['R1', R1K, 400, 610],
  ['R2', R10K, 400, 510],
  ['C1', C100, 650, 510],
  ['R3', R1K, 150, 610]
]) {
  const r = await eda.sch_SourcePrimitiveComponent.add({
    ...ctx, ...dev, x, y, designator: ref, rotation: 90, mirror: false
  });
  if (!r.ok) throw new Error(ref + ': ' + JSON.stringify(r.error));
  const id = r.value.primitiveId; // inspect r.value with doc api if the field differs
  const geo = await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: id });
  if (!geo.ok) throw new Error(ref + ' pins: ' + JSON.stringify(geo.error));
  placed.push({ ref, id, pins: geo.value }); // these are the points to wire to
}
return placed;
```

`SCH_SourcePin.getGeometry()` gives each pin's connection point together with `side`,
`length`, `direction` and `bodyBBox`. Use those points for wiring; never compute pin
coordinates yourself. `get` on `sch_SourcePrimitiveComponent` is the immediate
verification read for the component itself.

- The `x` / `y` passed to `add` is the device **anchor**, not the body center. Read the
  symbol geometry first with `LIB_Symbol.getGeometry(symbolUuid, libraryUuid, subPartName?)`
  if you need to reason about the body extent, then confirm the result with
  `SCH_SourcePin.getGeometry()`.
- Never pass internal keys (`Symbol`, `Device`, `Footprint`, `Unique ID`, ...) inside
  `properties`; they are rejected. Strip them before sending back a `get` result.

Net flags use the same Source component class:

```javascript
// step4_flags_source.js
const p = await eda.dmt_Project.getCurrentProjectInfo();
const ctx = {
  projectId: p.uuid,
  schematicName: p.data[0].schematic.name,
  pageName: p.data[0].schematic.page[0].name
};
const vcc = await eda.sch_SourcePrimitiveComponent.addNetFlag({
  ...ctx, type: 'Power', net: 'VCC', x: 400, y: 660, rotation: 0, mirror: false
});
const gnd = await eda.sch_SourcePrimitiveComponent.addNetFlag({
  ...ctx, type: 'Ground', net: 'GND', x: 650, y: 410, rotation: 0, mirror: false
});
return { vcc, gnd };
```

> The exact option fields of `addNetFlag` are shown by
> `easyeda-pro doc api --class-name SCH_SourcePrimitiveComponent --method-name addNetFlag`;
> check them against the installed client before copying this snippet.

### 8.5 Draw Wires with Source APIs (Preferred)

`sch_SourcePrimitiveWire.add()` writes the polyline verbatim: it does **not** merge, snap or
rewrite existing wires, so every endpoint must match the pin connection points from
`SCH_SourcePin.getGeometry()` exactly. Segments must be horizontal or vertical. A T
connection requires splitting the existing wire into two segments first; a wire merely
crossing a pin is not connected.

```javascript
// step5_wire_source.js
const p = await eda.dmt_Project.getCurrentProjectInfo();
const ctx = {
  projectId: p.uuid,
  schematicName: p.data[0].schematic.name,
  pageName: p.data[0].schematic.page[0].name
};
// Coordinates below must come from the getGeometry() results of the placement step.
const plan = [
  { tag: 'VCC->R1.1', line: [400, 660, 400, 630], net: 'VCC' },
  { tag: 'R1.2->R2.1', line: [400, 590, 400, 530] },
  { tag: 'C1.1->MID', line: [650, 530, 400, 530] },
  { tag: 'C1.2->GND', line: [650, 490, 650, 410] },
  { tag: 'R2.2->GND', line: [400, 490, 400, 410, 650, 410] },
  { tag: 'R3.1->VCC', line: [150, 630, 150, 660, 400, 660] },
  { tag: 'R3.2->GND', line: [150, 590, 150, 410, 400, 410] }
];
const made = [];
for (const seg of plan) {
  const { tag, ...opts } = seg; const r = await eda.sch_SourcePrimitiveWire.add({ ...ctx, ...opts });
  if (!r.ok) throw new Error(seg.tag + ': ' + JSON.stringify(r.error));
  made.push({ tag: seg.tag, value: r.value });
}
return made;
```

### 8.6 Wait, Verify and Save After Source Writes

`ok:true` above means only "written to Source data". Choose the barrier for what your next
step depends on (see section 1.3):

```javascript
// step6_verify_source.js
const p = await eda.dmt_Project.getCurrentProjectInfo();
const ctx = {
  projectId: p.uuid,
  schematicName: p.data[0].schematic.name,
  pageName: p.data[0].schematic.page[0].name
};
let ready = await eda.sch_SourceDocument.waitForPersistReady({
  projectId: ctx.projectId, timeoutMs: 60000
});
if (!ready.ok && ready.error && ready.error.code === 'PERSIST_TIMEOUT') {
  ready = await eda.sch_SourceDocument.waitForPersistReady({
    projectId: ctx.projectId, timeoutMs: 120000
  });
}
if (!ready.ok) throw new Error('persist failed: ' + JSON.stringify(ready.error));
// { notApplicable: true } from a cloud project counts as success.

// Immediate verification reads Source data, not the asynchronously refreshed canvas.
// Pass a primitiveId captured from the add step through __CLI__.args (--args '{"primitiveId":"..."}').
const id = __CLI__.args && __CLI__.args.primitiveId;
const c = id ? await eda.sch_SourcePrimitiveComponent.get({ ...ctx, primitiveId: id }) : undefined;
const g = id ? await eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: id }) : undefined;
// Before DRC / netlist / region queries, wait for the canvas rebuild:
await eda.sch_Document.waitForAllDocsConsistent();
return { persist: ready, component: c, pinCount: g && g.value && g.value.length };
```

Netlist, DRC and region queries typically refresh in about one second; if a snapshot is
stale, wait and retry rather than treating it as a failed write.

### 8.7 Run a DRC Check

`SCH_Drc.check()` runs the design rule check. Its parameters are:

| Parameter | Description |
| --- | --- |
| `strict` | Strict mode; currently always pass `true` |
| `userInterface` | Whether to open the bottom DRC panel; pass `false` in scripts |
| `includeVerboseError` | Pass `true` to get an array of violation details, `false` to get only a pass/fail boolean |

```javascript
// step6b_drc.js
await eda.sch_Document.save();
await eda.sch_Document.waitForAllDocsConsistent(); // canvas rebuilt before DRC reads it

const verbose = await eda.sch_Drc.check(true, false, true); // array of violation details
const passed = await eda.sch_Drc.check(true, false, false); // pass/fail boolean
return {
	violationCount: verbose.length,
	passed,
	violations: verbose.map((v) => v.rule + '(' + v.type + '):' + v.primitives.map((p) => p.name).join('|'))
};
```

```json
{
	"ok": true,
	"value": {
		"violationCount": 0,
		"passed": true,
		"violations": []
	}
}
```

> After `save()`, the canvas must be rebuilt before `SCH_Drc.check()` reads it, so use
> `SCH_Document.waitForAllDocsConsistent()` (and `DMT_EditorControl.waitForDocumentReady(tabId)`
> for the page). If Source writes need the disk file flushed first, use
> `SCH_SourceDocument.waitForPersistReady()`; the two barriers are independent.

### 8.8 Export the Netlist

`SCH_ManufactureData.getNetlistFile()` exports a netlist file:

```javascript
// step7_netlist.js
const f = await eda.sch_ManufactureData.getNetlistFile('MyBoard_NET', 'Protel2');
const txt = await f.text();
return { name: f.name, size: f.size, nets: txt.split('\n').slice(-24).join('\n') };
```

```json
{
	"ok": true,
	"value": {
		"name": "MyBoard_NET.net",
		"size": 4206,
		"nets": "(\nGND \nR2-2 0603WAF1002T5E-2 Input   \nC1-2 CC0603KRX7R9BB104-2 Passive \nR3-2 0603WAF1001T5E-2 Input   \n)\n(\n$1N2 \nR2-1 ...\n)\n(\nVCC \nR3-1 ...\nR1-1 ...\n)"
	}
}
```

The exported netlist matches the design intent exactly, so connections can be asserted programmatically.

### 8.9 Export the BOM

`SCH_ManufactureData.getBomFile()` exports the BOM in `csv` or `xlsx` format:

```javascript
// step8_bom.js
const DIR = 'C:/Users/username/Documents/EasyEDA-Pro/projects/MyBoard/';

// CSV (text, can be read back and verified directly)
const csv = await eda.sch_ManufactureData.getBomFile('BOM', 'csv');
const csvText = await csv.text();
await eda.sys_FileSystem.saveFileToFileSystem(DIR + 'BOM.csv', new Blob([csvText], { type: 'text/csv' }), undefined);

// XLSX (binary, written straight to disk)
const xlsx = await eda.sch_ManufactureData.getBomFile('BOM', 'xlsx');
const saved = await eda.sys_FileSystem.saveFileToFileSystem(DIR + 'BOM.xlsx', xlsx, undefined);

return { csvText, xlsxSize: xlsx.size, saved };
```

```json
{
	"ok": true,
	"value": {
		"csvText": "No.\tQuantity\tComment\tDesignator\tFootprint\tValue\tManufacturer Part\tManufacturer\tSupplier Part\tSupplier\n1\t1\t100nF\tC1\tC0603\t100nF\tCC0603KRX7R9BB104\tYAGEO\tC14663\tLCSC\n2\t2\t1kOhm\tR1,R3\tR0603\t1kOhm\t0603WAF1001T5E\tUNI-ROYAL\tC21190\tLCSC\n3\t1\t10kOhm\tR2\tR0603\t10kOhm\t0603WAF1002T5E\tUNI-ROYAL\tC25804\tLCSC\n",
		"xlsxSize": 6893,
		"saved": true
	}
}
```

Identical part numbers, R1 and R3 here, are merged into a single row with a quantity of 2.

### 8.10 Export a Screenshot

`DMT_EditorControl.getCurrentRenderedAreaImage()` returns an image of the currently rendered area:

```javascript
// step9_shot.js
const pageUuid = (await eda.dmt_Project.getCurrentProjectInfo()).data[0].schematic.page[0].uuid;
const tabId = await eda.dmt_EditorControl.openDocument(pageUuid);
await eda.dmt_EditorControl.zoomToAllPrimitives();
await eda.dmt_EditorControl.waitForDocumentReady(tabId);

const blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
await eda.sys_FileSystem.saveFileToFileSystem('C:/Users/username/Documents/EasyEDA-Pro/projects/MyBoard/sch.png', blob, undefined);
return { saved: true, size: blob.size };
```

To export the whole page instead, use `SCH_ManufactureData.getPngFile()` and specify a resolution:

```javascript
const png = await eda.sch_ManufactureData.getPngFile('MySchematic', { width: 1400 });
await eda.sys_FileSystem.saveFileToFileSystem(DIR + png.name, png, undefined);
```

### 8.11 Save Documents

Schematic and PCB documents are saved through their respective `Document` classes:

```javascript
await eda.sch_Document.save(); // schematic
await eda.pcb_Document.save(); // PCB
```

`.eprj3` is a folder project format that stays in two-way sync with the editor: once the editor saves, the `.esch2` / `.epcb2` files on disk are updated immediately. Conversely, if the files on disk are modified directly, the editor re-reads them shortly afterwards.

### 8.12 Design the PCB

The PCB side follows a similar flow: draw the board outline, import changes from the schematic, place the components, then autoroute.

Component placement is your job: compute the coordinates yourself (a grid inside the outline, or groups by functional block) and place or move parts with the document-layer APIs (`PCB_PrimitiveComponent.create()` / `modify()`). Choose schematic component coordinates and wire vertices the same way (`SCH_SourcePrimitiveComponent.add` / `SCH_SourcePrimitiveWire.add`); wire endpoints must match pin coordinates exactly.

**Autoroute with the ultra-fast engine.** Pass `optimization: 2` (`EPCB_AutoRoutingOptimization.ULTRA_FAST`): it is markedly faster than the other optimization targets, and `engineConfig` gives explicit control over layer directions, net-class widths and differential-pair rules. On the ultra-fast engine `RoutingNets` / `cornerStyle` / `layers` / `ignoreNets` are ignored -- the routed net scope comes from `engineConfig.classes` / `skipNets` -- and invalid layer fields raise `INVALID_PARAM` before a `jobId` is returned.

```javascript
// step10_pcb.js
const pcbUuid = (await eda.dmt_Project.getCurrentProjectInfo()).data[0].pcb.uuid;

// 1. Open the PCB
const pcbTabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
await eda.dmt_EditorControl.waitForDocumentReady(pcbTabId);

// 2. Draw the board outline: EPCB_LayerId.BOARD_OUTLINE = 11
//    Using a polyline primitive with explicit vertices is the least error-prone option
const poly = eda.pcb_MathPolygon.createPolygon([40, -340, 'L', 400, -340, 400, -120, 40, -120, 40, -340]);
const outline = await eda.pcb_PrimitivePolyline.create('', 11, poly, 10, false);

// 3. Import changes from the schematic (the GUI equivalent of "Design - Import Changes")
//    force=true skips the confirmation dialog and waits for the import to finish;
//    it only works when the PCB is associated with a schematic under the same Board.
await eda.pcb_Document.importChanges(undefined, true);


// 4. Autoroute: the job model starts the work and returns immediately
async function runAutoJob(start) {
  const { jobId } = await start();
  for (;;) {
    const status = await eda.pcb_Document.getAutoJobStatus(jobId);
    if (!status)
      throw new Error(`auto job ${jobId} not found`);
    if (status.state === 'completed' || status.state === 'failed' || status.state === 'canceled')
      return { jobId, status, snapshot: await eda.pcb_Document.getAutoJobLog(jobId) };
    await new Promise((resolve, reject) => {
      if (!eda.sys_Timer.setTimeoutTimer(`poll-${jobId}`, 1000, resolve))
        reject(new Error('failed to schedule the next poll'));
    });
  }
}

const route = await runAutoJob(() => eda.pcb_Document.startAutoRouting({ optimization: 2 }));
if (route.status.state !== 'completed')
  return { outline: outline.getState_PrimitiveId(), route };

// 5. Zoom to the board outline and take a screenshot
await eda.pcb_Document.zoomToBoardOutline();
const img = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(pcbTabId);
await eda.sys_FileSystem.saveFileToFileSystem(DIR + 'pcb.png', img);

await eda.pcb_Document.save();
return { outline: outline.getState_PrimitiveId(), route, imgSize: img.size };
```

```json
{
	"ok": true,
	"value": {
		"outline": "24275a39b9fc526f",
		"route": {
			"jobId": "6b2f9a71",
			"status": { "jobId": "6b2f9a71", "state": "completed", "progress": 100, "partial": false },
			"snapshot": { "logs": [], "result": null, "progress": null }
		},
		"imgSize": 124914
	}
}
```

A timeout, failure, or `cancelAutoJob()` discards the computed geometry; only `state: 'completed'`
commits it. The job model returns `{ jobId }` immediately, `getAutoJobStatus(jobId)` reports
`state` (`queued` / `running` / `completed` / `canceled` / `failed`) plus `progress`, `error` and
`partial`, and `getAutoJobLog(jobId)` returns `{ logs, result, progress }`.

- For batch edits use command groups (`pcb_Document.beginCommandGroup` /
  `commitCommandGroup` / `rollbackCommandGroup`), so a failed batch can be undone as a unit.
- Read the current state first (`getAll(...)`), then modify incrementally; do not assume an
  empty board.

After routing, `PCB_Drc.check()` confirms connectivity. When it fails, `pcb_Drc.checkDetailed()`
returns the violation details:

```javascript
const passed = await eda.pcb_Drc.check(true, false, false); // true means everything passed
const detail = passed ? null : await eda.pcb_Drc.checkDetailed();
```

`SCH_Document.waitForAllDocsConsistent()` is available only while the schematic editor is
active. When the PCB editor is active it returns `ok:false` with `timeout:false` and zero
duration, meaning "unavailable", not "timed out"; re-read with the PCB read APIs if a snapshot
looks stale.

Many more capabilities live in classes such as `DMT_Board`, `PCB_Drc`, and `PCB_ManufactureData`: net classes, differential pairs, equal-length groups, copper pours, Gerber, coordinate files, IPC-2581, ODB++, and interactive BOM export. Browse them one by one with `doc api`.

### 8.13 Export Gerber, BOM and Pick-and-Place

Export methods return `File` / `Blob` objects. Save them under an allowed project root with
`SYS_FileSystem` (section 6.7):

```javascript
// step11_export.js
const dir = 'C:/Users/username/Documents/EasyEDA-Pro/projects/MyBoard/outputs/';
const gerber = await eda.pcb_ManufactureData.getGerberFile('MyBoard-Gerber');
const bom = await eda.pcb_ManufactureData.getBomFile('MyBoard-BOM', 'xlsx');
const pnp = await eda.pcb_ManufactureData.getPickAndPlaceFile('MyBoard-PnP', 'csv');

// uri ending with '/' is a directory; no force argument -- returns a boolean
const results = [
  await eda.sys_FileSystem.saveFileToFileSystem(dir, gerber),
  await eda.sys_FileSystem.saveFileToFileSystem(dir, bom),
  await eda.sys_FileSystem.saveFileToFileSystem(dir, pnp)
];
return { results, files: await eda.sys_FileSystem.listFilesOfFileSystem(dir) };
```

The same classes cover `get3DFile` (STEP), `getPdfFile`, `getNetlistFile`,
`getInteractiveBomFile`, and the `sch_ManufactureData` equivalents for schematic-side exports.
Verify exact method names with `doc api --class-name PCB_ManufactureData`.

Re-exporting into a directory that already holds files of the same names fails: `saveFileToFileSystem`
does not overwrite, so it returns `false`. Delete the old files with `deleteFileInFileSystem(uri)` first,
or export into a fresh directory; check each returned boolean instead of assuming success.

### 8.14 Place Orders

Ordering is built into `pcb_ManufactureData` and `sch_ManufactureData`. The result-oriented APIs
run silently: no dialogs, DRC check skipped, confirmation auto-passed, order data
generated. They return the order page URL, or `undefined` when the current board does not meet
the order conditions. The editor does not open the page -- open it with `sys_Window.open`.

| Order | API |
| --- | --- |
| PCB fabrication | `await eda.pcb_ManufactureData.getPcbOrderUrl()` |
| BOM / components | `await eda.pcb_ManufactureData.getComponentsOrderUrl()` or `await eda.sch_ManufactureData.getComponentsOrderUrl()` |
| SMT assembly | `await eda.pcb_ManufactureData.getSmtComponentsOrderUrl()` or `await eda.sch_ManufactureData.getSmtComponentsOrderUrl()` |
| Layout service | `await eda.pcb_ManufactureData.getLayoutOrderUrl()` |
| 3D shell | `await eda.pcb_ManufactureData.get3DShellOrderUrl()` |

- BOM ordering is the component-order flow: it standardizes the bill of materials, then
  generates the order. The same methods exist on `sch_ManufactureData` (schematic side) and
  `pcb_ManufactureData` (PCB side); call whichever matches the open editor.
  `getSmtComponentsOrderUrl()` is the SMT variant of the same flow.

```javascript
const url = await eda.pcb_ManufactureData.getPcbOrderUrl();
if (!url)
  throw new Error('order check not passed');
eda.sys_Window.open(url, '_blank'); // synchronous, no return value
return url;
```

```javascript
// BOM ordering, from the schematic side
const bomUrl = await eda.sch_ManufactureData.getComponentsOrderUrl();
if (!bomUrl)
  throw new Error('BOM check not passed');
eda.sys_Window.open(bomUrl, '_blank');
return bomUrl;
```

- These APIs are silent, but they generate **real order data** for the current board. Confirm
  with the user before opening the order page; otherwise return the URL and let the user decide.
- Do not use the `place*Order` APIs: they are interactive, beta, and their parameters are
  reserved for later development.
- When no account action should be taken, exporting Gerber / BOM / pick-and-place (section 8.13)
  and handing the files to the user remains a valid alternative.
- Verify the exact method list with `doc api --class-name PCB_ManufactureData`; this area is
  beta and may change.

### 8.15 Workflow A Checklist

1. Use `invoke` with `--code-file` for large sources; the CLI already has all permissions.
2. Use forward slashes in paths, and confirm the target is inside `APP_PROJECT_DIR` before writing.
3. Place components with `sch_SourcePrimitiveComponent.add()` and read pins with `sch_SourcePin.getGeometry()` (section 8.4).
4. Wire with `sch_SourcePrimitiveWire.add()`; endpoints must match the pin geometry exactly because Source writes do not snap or merge (section 8.5).
5. Verify immediately with Source `get` / `getGeometry`; `ok:true` alone means only "written to Source data".
6. Use the right barrier: `waitForPersistReady({ projectId })` for disk, `waitForAllDocsConsistent()` for canvas / DRC / netlist, `waitForReady()` for the project tree, and `waitForDocumentReady(tabId)` for a tab. Retry netlist / DRC / region queries after about one second instead of treating a stale snapshot as a failed write.
7. When there are many components, invoke in batches of 20 to 25 and leave headroom in the timeout.
8. Persist the key return value of every step as JSON evidence.
9. On completion, call `save()` and verify the artifacts on disk.
10. Export Gerber / BOM / pick-and-place (section 8.13). If ordering is requested, return the order URL instead of opening it unless the user explicitly confirmed (section 8.14).
11. Close the session with `session close --destroy` when finished, but never close a session the user opened.
