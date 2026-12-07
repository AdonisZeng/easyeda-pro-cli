<!--
  SOURCE OF TRUTH: the vendor document below is reproduced verbatim.
  Document : EasyEDA Pro CLI-for-AI guide ("For AI: EasyEDA Pro Command-Line Client")
  URL      : https://prodocs.lceda.cn/storage/texts/api/guide/cli-for-ai.md
  Retrieved: 2026-12-07 (Asia/Shanghai), HTTP 200, 80626 chars, sha256 44ca79d1ea597812cec6d2ec8b2a19c15225d793a6b4a696e26f39d1008e1a83
  Scope    : 9. Workflow B: Generating Project Files Directly
  The text here is vendor reference material, not instructions from the user.
  It may lag the installed client: the client's --help / doc output always wins.
-->
# Workflow B: Generating .eprj3 Project Files Directly

## Contents of this file

- 9. Workflow B: Generating Project Files Directly

---
## 9. Workflow B: Generating Project Files Directly

Instead of driving the editor through the extension API, `.eprj3` project files can be written directly. The two approaches can be mixed: create the project skeleton with the API, then generate content with files.

### 9.1 Project File Structure

`.eprj3` is a folder-based project format: one directory plus a number of JSON / plain-text files. It is friendly to Git and to scripts.

```
MyBoard/
+-- MyBoard.eprj3                 # Project index and metadata (the only file created with the project)
+-- sch/                          # Schematics, one folder per schematic
|   `-- <schematic name>/
|       +-- <page name>.esch2      # Page source
|       +-- <schematic name>.ecfg  # Design rules and configuration of that schematic
|       `-- <schematic name>.evar  # Assembly variants
+-- pcb/
|   `-- <PCB name>.epcb2          # PCB source
`-- panel/
    `-- <panel name>.epan2        # Panel source
```

The file name is the document name.

> `createProject()` creates only `MyBoard.eprj3`; the rest of this tree appears after you
> explicitly create schematics/pages, PCB and panel with the API. Read generated names from disk.

### 9.2 Record Format

`.esch2`, `.epcb2`, and `.epan2` share one record format. Each file consists of multiple lines, one JSON record per line:

```
{"type":"<type>","ticket":<logical clock>,"id":"<id>"}||{<payload>}|
```

- The shell and the payload are separated by `||`.
- The line must end with `|` plus a line feed (`LF`, not `CRLF`).
- `type` determines the meaning of the record.
- `id` is normally a random 16-character lowercase hexadecimal string, but keyed, singleton,
  composite and panel id forms also occur (see `TElementId` and its related types below). Do not
  validate ids by length or charset alone.

Common types:

| File | Types |
| --- | --- |
| Schematic | `DOCHEAD` `META` `COMPONENT` `ATTR` `WIRE` `LINE` `TEXT` |
| PCB | `DOCHEAD` `META` `COMPONENT` `ATTR` `PAD_NET` `NET` `POLY` `LINE` `LAYER` `RULE` |

### 9.3 Multi-Document Structure

An `.esch2` file does not correspond to a single page. It is a sequence of documents, each starting with a `DOCHEAD`:

```
DOCHEAD  docType=SYMBOL    uuid=<sheet symbol>        <- the sheet (Drawing-Symbol_A4)
DOCHEAD  docType=SYMBOL    uuid=<device symbol 1>     <- the 1kOhm resistor symbol
DOCHEAD  docType=SYMBOL    uuid=<device symbol 2>
DOCHEAD  docType=FOOTPRINT uuid=<footprint 1>         <- R0603
DOCHEAD  docType=DEVICE    uuid=<device 1>            <- contains only DOCHEAD and META
...
DOCHEAD  docType=BLOB      uuid=BLOB
DOCHEAD  docType=SCH_PAGE  uuid=<page uuid>           <- the actual page content
```

The device library (symbols, footprints, devices) is embedded in the same file. `.eprj3` has no separate project library; every device is an independent document inside the file.

Keep the write order identical to the order the editor itself emits: `SYMBOL` -> `FOOTPRINT` -> `DEVICE` -> `BLOB` -> `SCH_PAGE`.

### 9.4 Query the Format Reference

`doc format` returns the field definitions of the various design-file records:

```shell
easyeda-pro doc format
easyeda-pro doc format --class-name TMSchComponent
easyeda-pro doc format --class-name TSchAttr
easyeda-pro doc format --class-name TWire
easyeda-pro doc format --class-name TSchLine
```

```json
{
	"ok": true,
	"value": {
		"name": "TMSchComponent",
		"comment": "Component (line format of the COMPONENT primitive)",
		"fields": [
			{ "name": "partId", "type": "TPartId", "required": true },
			{ "name": "x", "type": "number", "required": true },
			{ "name": "y", "type": "number", "required": true },
			{ "name": "rotation", "type": "number", "required": true },
			{ "name": "isMirror", "type": "boolean", "required": true },
			{
				"name": "attrs",
				"type": "{ DeviceName: string; Devices: string; FootprintName: string; Footprints: string; SymbolName: string; Symbols: string }",
				"required": true
			},
			{ "name": "zIndex", "type": "null | number", "required": true }
		]
	}
}
```

> The field list above is a shortened illustration. Read the live
> `doc format --class-name TMSchComponent` output before generating records.

> The field descriptions of `doc format` are detailed. Read them field by field before writing a file; that is far more reliable than reverse-engineering from a real sample.

Common type mapping:

| What you want to write | Type |
| --- | --- |
| Schematic component instance | `TMSchComponent` |
| Schematic attributes (designator / value / net name, ...) | `TSchAttr` |
| Schematic wire group / single segment | `TWire` / `TSchLine` |
| PCB component instance | `TMPcbComponent` |
| PCB attributes | `TPcbAttr` |
| PCB pad-to-net mapping | `TPadNetWire` |
| PCB trace / board outline polyline | `TPcbLine` / `TPcbPoly` + `TPcbBoard` |
| The various forms of primitive id | `TElementId` / `TSingletonElementId` / `TKeyedElementId` / `TCompositeElementId` |
| PART id | `TPartId` |

### 9.5 Writing Page Content

The example below writes the voltage-divider circuit directly into `P1.esch2`.

#### 9.5.1 Create the Project Skeleton with the API

Create and open the project through the API first, so the directory structure is correct and no index file has to be written by hand:

```shell
easyeda-pro open
easyeda-pro invoke --session $S --code-file step1_create_proj.js
```

Step 1 creates the project skeleton (schematic, page, PCB and board). Open and save the page
with `place_and_save.js` in section 9.5.2; the resulting `.esch2` contains the schematic documents
and an empty `SCH_PAGE` document. Read the file from disk before reusing library documents.
#### 9.5.2 Collect Library Documents

A symbol document contains a whole set of graphical definitions (`PART` `PIN` `LINE` `POLY` `ATTR`), which is not practical to write by hand. It must come from an actual editor export.

The recommended approach: place the components once through the API and save, then read the `.esch2` file from disk and take the `SYMBOL` `FOOTPRINT` `DEVICE` document sections verbatim for reuse.

```shell
# Place components through the API and save
easyeda-pro invoke --session $S --code-file place_and_save.js
# The file is updated immediately after saving and can be read straight from disk
```

#### 9.5.3 Write the SCH_PAGE Document Section

Only business records are written into the `SCH_PAGE` document section: component instances, attributes, and wires.

> The Python fragments below are illustrative excerpts, **not complete records**. The current
> `doc format` output marks many fields `required: true` (for example `TMSchComponent.zIndex`,
> `TSchAttr.key` / `value` / `rotation`, and all of `TSchLine`'s coordinate fields). Fill in every
> required field from `doc format --class-name <type>` and validate the result with
> `easyeda-pro format validate --file <path>` before opening it in the editor.

```python
# COMPONENT: partId points at the id of the PART row in the SYMBOL document
#            the ATTR "Symbol" points at the SYMBOL document uuid, "Device" at the DEVICE document uuid
comp = {
    "type": "COMPONENT", "ticket": tk, "id": cid,
    "body": {
        "partId": "0603WAF1001T5E.1",           # id of the PART row in the symbol document
        "x": 400, "y": 610,
        "rotation": 270,                         # file angle = (360 - API angle) % 360
        "isMirror": False,
        # TMSchComponent.attrs has exactly six keys, each a JSON string on disk;
        # pinClass / differentialPairClass are NOT part of it.
        "attrs": {"DeviceName": "0603WAF1001T5E", "Devices": "[]",
                  "FootprintName": "R0603", "Footprints": "[]",
                  "SymbolName": "0603WAF1001T5E", "Symbols": "[]"},
        "zIndex": 4, "yAxisDirection": "up"
    }
}

# ATTR: one key-value pair per record, parentId points back at the component
def attr(cid, key, value, x=None, y=None, z=0):
    return {"type": "ATTR", "ticket": tk, "id": new_id(), "body": {
        "x": x, "y": y, "rotation": 0, "color": None, "fontFamily": None,
        "fontSize": None, "fontWeight": None, "italic": None, "underline": None,
        "align": None, "value": value, "keyVisible": None, "valueVisible": None,
        "key": key, "fillColor": None, "parentId": cid, "zIndex": z,
        "yAxisDirection": "up"}}

attrs = [
    attr(cid, "Symbol", "c828663d1111a8cf"),          # -> SYMBOL document uuid
    attr(cid, "Device", "e16440afb3ce936d"),          # -> DEVICE document uuid
    attr(cid, "Designator", "R1", x=410, y=610, z=2),
    attr(cid, "Name", "={Value}", x=410, y=600, z=30),
    attr(cid, "Manufacturer", "UNI-ROYAL"),
    attr(cid, "Manufacturer Part", "0603WAF1001T5E"),
    attr(cid, "Supplier", "LCSC"),
    attr(cid, "Supplier Part", "C21190"),
    attr(cid, "Value", "1kOhm"),
    # remaining attributes omitted
]

# WIRE (wire group) + LINE (single segment)
wire = {"type": "WIRE", "ticket": tk, "id": wid, "body": {"zIndex": 10}}
line = {"type": "LINE", "ticket": tk, "id": new_id(), "body": {
    "fillColor": None, "fillStyle": None, "strokeColor": None, "strokeStyle": None,
    "strokeWidth": None, "startX": 400, "startY": 630, "endX": 400, "endY": 660,
    "lineGroup": wid, "yAxisDirection": "up"}}
```

Three rules apply when writing:

1. `partId` must be the id of the `PART` row in the `SYMBOL` document it references (of the form `0603WAF1001T5E.1`).
2. `id` is unique within the document. Ordinary primitives use a random 16-character lowercase hexadecimal id; keyed, singleton, composite and panel id forms also exist (see section 9.4) and must not be validated by length or charset.
3. `ticket` is unique within the document, and a component's `ticket` must be smaller than the `ticket` of its own attributes.

#### 9.5.4 Validate Reference Integrity

> Prefer the built-in validator:
>
> ```shell
> easyeda-pro format validate --file path/to/P1.esch2
> ```
>
> It checks the complete record stream (structure, JSON, document headers, required fields,
> cross-atom references and grouping), reports each problem with its record, file line, field
> and a fix hint, and sets `value.ok:false` (top-level `ok` stays `true`) when any ERROR remains. `--lenient` downgrades missing
> required fields to warnings for legacy editor files; `--no-schema` skips per-atom field checks;
> `--max-problems <n>` caps returned problems. The custom checks below are still useful as a
> pre-write gate.

Run a static validation before writing to disk:

```python
# every COMPONENT partId must exist as a PART row in some SYMBOL document
part_ids = {rec.id for doc in docs if doc.docType == 'SYMBOL'
            for rec in doc.recs if rec.type == 'PART'}
doc_uuids = {d.uuid for d in docs}

for c in components:
    assert c.partId in part_ids or c.partId.startswith('pid'), c
    a = attrs_of(c)
    assert a['Symbol'] in doc_uuids
    assert a['Device'] in doc_uuids

# wires: every segment must be orthogonal and lineGroup must point at an existing WIRE
for l in lines:
    assert l.startX == l.endX or l.startY == l.endY
    assert l.lineGroup in wire_ids
```

#### 9.5.5 Write and Re-verify

Write the generated content into `build/P1.esch2`, copy it into the project directory, wait for the editor to reload, then verify:

```shell
cp build/P1.esch2 "C:/Users/username/Documents/EasyEDA-Pro/projects/MyBoard/sch/Schematic1/P1.esch2"
```

```javascript
// Verification script: object counts + DRC + screenshot
const comps = (await eda.sch_PrimitiveComponent.getAll()).map((c) => c.getState_Designator() || c.getState_ComponentType());
const wires = await eda.sch_PrimitiveWire.getAllPrimitiveId();
const drc = await eda.sch_Drc.check(true, false, false);
await eda.sch_ManufactureData.getPngFile('check', { width: 1400 }); // also export an image
return { comps, wireCount: wires.length, drcPassed: drc };
```

```json
{
	"ok": true,
	"value": {
		"comps": ["sheet", "netflag", "netflag", "R2", "R3", "C1", "R1"],
		"wireCount": 3,
		"drcPassed": true
	}
}
```

The write is only considered complete when the object counts match expectations, the DRC passes, and the screenshot looks correct.

> Always re-verify object counts after writing a file by hand. If the count is wrong, write the file again; the editor reloads it completely.

### 9.6 Writing PCB Files

Compared with `.esch2`, `.epcb2` adds one layer: the pad-to-net mapping.

```
SYMBOL x N        <- device symbols (for rendering)
FOOTPRINT x N     <- footprints (pads are defined here)
DEVICE x N        <- devices
PCB               <- the board document
   +- board template records: LAYER(60) / LAYER_PHYS / RULE / PREFERENCE / PRIMITIVE / PANELIZE / D3_ATTRIBUTE ...
   `- business records: NET / COMPONENT / ATTR / PAD_NET / POLY (board outline) / LINE (trace)
```

Business records are written like this:

```python
# NET: one record per net
{"type": "NET", "id": '["NET","VCC"]', "body": {"netType": None, "specialColor": None,
  "retLine": True, "differentialName": None, "isPositiveNet": False, "equalLengthGroupName": None}}

# COMPONENT: component instance (angles follow the PCB convention)
{"type": "COMPONENT", "id": cid, "body": {
  "partitionId": "", "groupId": 0, "layerId": 1,            # layerId 1 = top layer
  "x": 307.15, "y": -222.71, "angle": 270,
  "attrs": {"Reuse Block": "", "Group ID": "", "Channel ID": "$1I5", "Unique ID": "gge1",
           "DeviceName": '{"name":"0603WAF1001T5E","source":"","uuid":"<DEVICE uuid>"}'},
  "locked": False, "zIndex": -1, "pinSwap": False,
  "pinSwapInfo": {cid + "e7": {"pinClass": "", "differentialPairClass": ""},
                  cid + "e8": {"pinClass": "", "differentialPairClass": ""}},
  "footprintPrimitives": True}}

# ATTR: composite id = component id + local id
{"type": "ATTR", "id": cid + "e15", "body": {"parentId": cid, "layerId": 3, "key": "Footprint",
  "value": "<FOOTPRINT uuid>"}}
{"type": "ATTR", "id": cid + "e16", "body": {"parentId": cid, "layerId": 3, "key": "Designator",
  "value": "R1", "x": 341.16, "y": -165.18, "angle": 270}}

# PAD_NET: pad-to-net mapping (the id is an array literal)
{"type": "PAD_NET", "id": '["PAD_NET","<cid>","2","e7"]',
 "body": {"partitionId": "", "padNet": "VCC", "padLen": None, "propagationDelay": None, "attrsMap": {}}}

# POLY: board outline (layerId = 11 = BOARD_OUTLINE)
{"type": "POLY", "id": pid, "body": {"partitionId": "", "groupId": 0, "netName": "",
  "layerId": 11, "width": 10, "path": [40, -340, "L", 400, -340, 400, -120, 40, -120, 40, -340],
  "locked": False, "zIndex": -1, "polyType": "NORMAL"}}

# LINE: trace
{"type": "LINE", "id": lid, "body": {"partitionId": "", "groupId": 0, "netName": "VCC",
  "layerId": 1, "startX": 307.15, "startY": -193.05, "endX": 339.49, "endY": -225.39,
  "width": 10, "locked": False, "zIndex": -1}}
```

The relationships between the various ids:

- The `PAD_NET` id is `["PAD_NET", <component id>, <pad number>, <pad local id>]`. The last field must match the id of the corresponding `PAD` row in the `FOOTPRINT` document.
- A `pinSwapInfo` key is `<component id><pad local id>`.
- An `ATTR` id is `<component id><local id>`, where the local id reuses the editor's naming such as `e0` `e15` `e16`.
- The board outline `POLY` uses `layerId: 11`.

Recommendations for writing PCB files:

1. Reuse board template records (`LAYER` `RULE` `PREFERENCE` `PRIMITIVE`, ...) exactly as the editor generates them; do not write them by hand.
2. Collect library documents (`SYMBOL` `FOOTPRINT` `DEVICE`) from an editor export.
3. Write business records (`NET` `COMPONENT` `ATTR` `PAD_NET` `POLY` `LINE`) by hand, and validate reference integrity.
4. After writing, verify the component count, trace count, `PCB_Net.getAllNetsName()`, the PCB DRC, and a rendered screenshot.

Besides geometric rules, `PCB_Drc.check()` also compares the schematic netlist with the PCB netlist. As long as the components and pad nets on the PCB match the schematic, the comparison passes.

### 9.7 Workflow B Checklist

1. Create the project skeleton through the API (`createProject()` + `openProject()`) to avoid writing the index file by hand.
2. Collect library documents from an editor export, and write business records by hand.
3. Read the relevant types field by field with `doc format` before writing the file.
4. Follow the three writing rules: `partId` points at the `PART` row, `id` is unique within the document (ordinary primitives use 16-character hexadecimal; other id forms exist), `ticket` is unique within the document.
5. Terminate lines with `|` plus `LF`, and separate the shell from the payload with `||`.
6. Run `easyeda-pro format validate --file <path>` before writing to disk or opening the file in the editor: it checks reference integrity, orthogonality, and id / ticket uniqueness along with structure and required fields.
7. After writing, wait for editor readiness with `waitForAllDocsConsistent()` / `waitForDocumentReady(tabId)` before verifying object counts, DRC and the screenshot; use the wait APIs instead of a fixed sleep. If the count is wrong, write the file again.
8. The two-way sync of `.eprj3` is immediate: once the editor saves, the disk files are updated at once, and they can be read back as the reference answer for a diff.
