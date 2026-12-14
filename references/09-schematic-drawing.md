<!--
  PROVENANCE: this file is NOT vendor text. It is written by this skill, and every
  section names which of three sources it rests on:

    [官-V]  the vendor CLI guide, reproduced verbatim in references/01-05
            (prodocs.lceda.cn, sha256 44ca79d1...e1a83, retrieved 2026-12-07)
    [官-S]  github.com/easyeda/easyeda-enhanced-schematic-skill @ main
            (SKILL.md, metadata.version 1.2.0), retrieved 2026-12-14
    [官-E]  github.com/easyeda/easyeda-eprj3-skill @ main (acb1ed3, v2.2.11),
            docs/ai-layout.md and docs/cli.md, retrieved 2026-12-14
    [测]    measured here on JLCEDA Pro 4.1.128.eafc08c8, Windows, 2026-12-14

  The [官-S] skill is an OFFICIAL EasyEDA repository, but it is written against the
  WebSocket bridge (`easyeda-api-skill` + `run-api-gateway.eext`), not against this
  CLI. Its API calls are the classic canvas family (`sch_Primitive*`), which reach
  the same editor through `invoke`. Where the two families differ, prefer the Source
  family for creation (references/03 §8.4-8.6) and use the canvas family only where
  the Source family has no equivalent - net flags and net ports are the main case.

  Thresholds and coordinates below are [官-S] unless marked [测]. Re-probe before
  relying on any of them: the client is the authority, this file is not.
-->

# Drawing a schematic through `invoke`

`SKILL.md` advertises "place components and route wires on schematics", and
`references/03-workflow-a-extension-api.md` §8.4-8.6 covers the Source-API half of that.
This file covers the half the vendor guide does not: **where the coordinates actually are,
which family of APIs to use for each kind of primitive, and the eight traps that cost an
hour each.**

Read it before authoring a sheet by script. If you only need to place a handful of parts
and wire them, §1 and §4 are enough.

---

## 1. Two API families, and which one to use

The editor exposes two families that both work through `invoke`. They are not
interchangeable.

| | Source family | Canvas family |
| --- | --- | --- |
| Classes | `SCH_SourcePrimitiveComponent`, `SCH_SourcePrimitiveWire`, `SCH_SourcePin`, `SCH_SourcePrimitiveAttribute`, `SCH_SourceDocument` | `sch_PrimitiveComponent`, `sch_PrimitiveWire`, `sch_PrimitiveRectangle`, `sch_PrimitiveText`, `sch_PrimitivePin` |
| Needs an open document | **No** - every call names `projectId` / `schematicName` / `pageName` | **Yes** - acts on the current page |
| Speed | Fast: no canvas re-render per call | Slower: each call goes through the rendered document |
| Merges / snaps endpoints | **No** - endpoints must match exactly | Yes - the canvas may snap or join |
| Has net flags / ports | `addNetFlag` only | **`createNetFlag` / `createNetPort`** |
| Read pin geometry | `SCH_SourcePin.getGeometry()` | `getAllPinsByPrimitiveId()` |

**【官-V】** `references/03` §8.4-8.6: prefer the Source family for creation and editing,
because it runs on the editor command space without rendering.

**【官-S】** The canvas family is the only documented way to place a **net port**
(`createNetPort`), and `createNetFlag` is the only documented way to place a power/ground
flag with a chosen orientation. The Source family has `addNetFlag` but not a port
equivalent.

**Working rule:** place parts and draw wires with the Source family; place flags and ports
with the canvas family, on a page you have opened. Mixing them on one sheet is normal - just
do the Source writes first, then open the page and add the flags.

---

## 2. Coordinates

**【官-V】** Schematic unit is **10 mil**; the origin is the **bottom-left** of the sheet with
**Y pointing up**; A4 is 1170 x 825 units.

**【官-S】** Confirmed independently, and it is the single most common source of a sheet that
looks mirrored:

- `sch_PrimitiveRectangle.create(topLeftX, topLeftY, width, height, ...)` - `topLeftY` is the
  **TOP** edge, i.e. the **larger** Y value, and `height` extends **downward** (Y decreases).
  A box whose visual top-left is at `(30, 30)` with size 540 x 360 is created with
  `topLeftX=30, topLeftY=390, width=540, height=360`.
- `sch_PrimitiveComponent.create(x, y, ...)` and `sch_PrimitiveText.create(x, y, ...)` -
  larger `y` is higher on the screen.

**【测】** PCB coordinates are mil with Y up as well, but **the two scales are not the same
number**: 1 schematic unit = 10 mil, while 1 PCB unit = 1 mil. A coordinate copied from a
schematic to a PCB is off by 10x.

---

## 3. Placing components

### 3.1 Source family (preferred)

**【官-V】** `references/03` §8.4. `SCH_SourcePrimitiveComponent.add` takes the device by
`{ libraryUuid, uuid }` from `lib_Device.search()`, plus `projectId` / `schematicName` /
`pageName` and the placement.

Never compute a pin coordinate yourself. `SCH_SourcePin.getGeometry()` returns `side`,
`length`, `direction` and `bodyBBox`; derive the hotspot from that. Hand-derived offsets drift
silently as symbols change, and a wire that looks connected but is 1 mil off produces a netlist
nobody can debug.

`add` rejects the whole call (`PARAM_INVALID`, every offending key listed at once) when
`Symbol`, `SymbolName`, `Device`, `DeviceName`, `Devices`, `Footprint`, `FootprintName`,
`Footprints` or `Unique ID` appear inside `properties`. `get` returns exactly those keys, so a
read-modify-write loop fails on its second pass while the first one looked perfect. Strip them
before writing back.

### 3.2 Canvas family, and the designator trap

**【官-S】** When placing through `sch_PrimitiveComponent.create`, the designator is **not** a
parameter. It is set asynchronously after creation:

```javascript
const created = await eda.sch_PrimitiveComponent.create(
  { libraryUuid: libUuid, uuid: devUuid },
  x, y, "", rot, false, true, true
);
const asyncComp = created.toAsync();
asyncComp.setState_Designator("U3");
await asyncComp.done();          // must be awaited before reading the designator back
```

**【官-S】** Device lookup in bulk: `lib_Device.getByLcscIds(lcscIds, undefined, true)` with
`allowMultiMatch = true` returns `uuid`, `libraryUuid`, `name`, `footprintName` for every
part in one call. Its `otherProperty` keys are **English strings** ("Supplier Part",
"Manufacturer"); passing Chinese keys throws `is not defined`.

---

## 4. Net flags and net ports

This is the part `references/03` does not cover, and it is where most generated sheets fail.

**【官-S】** Classification, and the API each class uses:

| Net kind | API | Notes |
| --- | --- | --- |
| Power (`3V3`, `5V`, `VBUS`, ...) | `sch_PrimitiveComponent.createNetFlag("Power", net, x, y, rot, false)` | |
| Ground (`GND`) | `sch_PrimitiveComponent.createNetFlag("Ground", net, x, y, rot, false)` | |
| Signal (everything else) | `sch_PrimitiveComponent.createNetPort("BI", net, x, y, rot, false)` | `"BI"` = bidirectional; `"IN"` / `"OUT"` also exist |
| No-connect | skip the pin entirely, then mark it with `noConnected` | see §6.3 |

Place the flag **10 units** from the pin endpoint, in the direction the pin points, then join
with a short wire. The direction comes from the pin's own rotation:

**【官-S】** pin rotation → flag direction:

| Pin `rotation` | Pin points | Flag at | Flag `rot` | Wire |
| --- | --- | --- | --- | --- |
| 0 | right | `(pinX + 10, pinY)` | 0 | `[pinX, pinY, pinX + 10, pinY]` |
| 180 | left | `(pinX - 10, pinY)` | 180 | `[pinX, pinY, pinX - 10, pinY]` |
| 270 | up | `(pinX, pinY - 10)` | 270 | `[pinX, pinY, pinX, pinY - 10]` |
| 90 | down | `(pinX, pinY + 10)` | 90 | `[pinX, pinY, pinX, pinY + 10]` |

Note the asymmetry, which is not a typo: rotation **270** puts the flag at **lower** Y, and
rotation **90** puts it at **higher** Y. Getting this backwards places flags inside the
component body.

**【官-S】** Read pins with
`sch_PrimitiveComponent.getAllPinsByPrimitiveId(primitiveId)`, then
`getState_PinNumber()`, `getState_PinName()`, `getState_X()`, `getState_Y()`,
`getState_Rotation()`.

**【官-S】** Draw the wire with `sch_PrimitiveWire.create([pinX, pinY, flagX, flagY], net)` -
the second argument names the net and creates it.

**【官-S】** Batch all flag + wire creations into one `invoke`. 127 flags + 127 wires (254
operations) complete in about 38 s in a single call; one call per primitive is far slower.

---

## 5. Module boxes and labels

**【官-S】** For a multi-block design, draw the coloured module rectangles **first**, then
place components inside them. This is the difference between a readable sheet and a pile.

```javascript
// create(topLeftX, topLeftY, width, height, cornerRadius, rotation,
//        color, fillColor, lineWidth, lineType, fillStyle)
await eda.sch_PrimitiveRectangle.create(x, topY, w, h, 10, 0, "#0066CC", "none", 2, null, null);

// create(x, y, content, rotation, textColor, fontName, fontSize, bold, italic,
//        underLine, alignMode)
await eda.sch_PrimitiveText.create(centerX, topY - 15, "USB & Power", 0, "#0066CC",
                                   null, 16, true, false, false, 4);
```

- `fillColor: "none"` makes the box transparent. `null` gives the **default** fill, which
  paints over components placed behind it. Use `"none"` explicitly.
- Place the module label about **15 units below the top edge** (inside the box, Y decreasing).
- Size each box with about **100 units of interior margin** so flags and wires stay inside.
  A 41-pin MCU needs roughly 700 x 900 units.

**【官-S】** Spacing, in schematic units (10 mil each):

| Part class | Minimum gap |
| --- | --- |
| 2-pin passives (R / C) | 100 X |
| Small IC (SOT-23, SOT-23-6) | 200 X, 250 Y between rows |
| Medium IC (SOT-223, SMA) | 250 X |
| Buttons | 200 X |
| Large module (MCU module, LCD, TF card) | 350-400 X, 350 Y |

These are a starting point, not a rule: the real constraint is that the **bounding boxes** do
not overlap once rotation is applied. Check the body extents before placing, not after.

---

## 6. Eight traps

Each of these cost real time. The first four are 【官-S】; the last four are 【官-V】 or 【测】.

### 6.1 The text-alignment enum is not injected

**【官-S】** `ESCH_PrimitiveTextAlignMode` is **not available as a global** in the `invoke`
execution context. `ESCH_PrimitiveTextAlignMode.CENTER_TOP` throws `is not defined`. Pass the
**numeric** value: `1` = LEFT_TOP, `2` = LEFT_MIDDLE, `4` = CENTER_TOP, `5` = CENTER,
`6` = CENTER_BOTTOM, `8` = RIGHT_MIDDLE.

This contradicts the usual rule "always use enum members". For schematic text alignment the
enum is simply not there. Note that `doc api --class-name ESCH_PrimitiveTextAlignMode` will
happily list it - listing it does not mean it is injected at runtime.

### 6.2 `getAll()` returns net flags as components

**【官-S】** `sch_PrimitiveComponent.getAll()` returns net flags and net ports **as
components**, with `designator === null`. There is **no** `isNetFlag` / `isNetPort` boolean.
A 30-component design with a 127-pin fanout yields **157** component objects. Filter with
`getState_Designator() != null` to count real parts, and wrap the call in `try/catch` - some
objects throw instead of returning null.

### 6.3 Wire objects expose `.line`, not `getState_Coordinates()`

**【官-S】** A wire object carries `.line` = `[x1, y1, x2, y2]` and `.net`. Calling
`getState_Coordinates()` on a wire **throws**. Use `w.line` and `w.net`.

### 6.4 Deleting a component leaves its flags and wires behind

**【官-S】** `sch_PrimitiveComponent.delete(pid)` does **not** delete the net flags, net ports
or wires attached to that component. They stay on the canvas as orphaned labels, and the
netlist keeps the net alive. Delete all three, in this order: flags/ports
(`sch_PrimitiveComponent.delete`), wires (`sch_PrimitiveWire.delete`), then the component.

**【测】** This is the same class of behaviour as `PLAYBOOK.md` §6b: the editor's primitive ids
do not survive a structural edit. Re-read the page after any delete before acting on ids you
captured earlier.

### 6.5 Never compute a pin coordinate by hand

**【官-V】** `references/03` §8.4. Use `SCH_SourcePin.getGeometry()` or
`getAllPinsByPrimitiveId()`. This is the single highest-value rule in this file: a wire whose
endpoint is 1 mil off looks connected, renders connected, and is not connected.

### 6.6 Cross-page signals need a port on *every* page

**【官-E】** (`github.com/easyeda/easyeda-eprj3-skill`, `docs/ai-layout.md` §1, retrieved
2026-12-14): *"a net with pins on more than one sheet needs a **net port or power flag on
every one of those sheets** — a wire name alone does not cross pages."* A net with pins on two
sheets and a port on only one of them is two nets that happen to share a name.

**【官-S】** On the canvas this is one `createNetPort` per page; on the Source side it is one
`addNetFlag` per page. Neither is automatic, and the netlist will not tell you which one you
forgot — it will simply show two nets.

This rule is absent from the vendor CLI guide reproduced in `references/01-05`. It comes from
the official eprj3 skill, which is a different official repository.

### 6.7 Same-pole pins on a 4-pin tactile switch must share a net

**【官-S】** On TS-1187A and similar 4-pin buttons, pin 1 and pin 2 are internally the same
pole (A = B), and pin 3 and pin 4 are the other pole (C = D). Assigning `pin1 = BOOT` and
`pin2 = GND` is a **hard electrical error** - they are shorted inside the part. The usual
wiring is `1+2 -> signal`, `3+4 -> GND`.

This generalises: any part whose datasheet shows internally-bridged pins will silently
short two nets if you assign them independently. The netlist will not complain.

### 6.8 Windows temp files are not under `/tmp`

**【官-S】** `execute_code` on Windows writes to `tempfile.gettempdir()`, not `/tmp/`. Use
`os.path.join(tempfile.gettempdir(), "payload.json")`. This is the same Windows trap as
`PLAYBOOK.md` §5, in a different place.

---

## 7. Verifying a sheet you generated

The order matters, and each step is a barrier, not a sleep.

1. **Wait for the write to land.** `SCH_SourceDocument.waitForPersistReady({ projectId })`
   before reading the file from disk, closing the project, or handing it to another process.
2. **Wait for the canvas to rebuild.** `SCH_Document.waitForAllDocsConsistent` before reading
   the netlist, running DRC, or querying primitives by region. Source writes refresh
   netlist/DRC asynchronously (~1 s); a stale snapshot right after a write is not a failed
   write.
3. **Count what you made.** Re-run the `getAll()` counts from §6.2 and compare against the
   placement list. `realComponents` must equal the number of parts you placed. A shortfall
   means a placement silently failed.
4. **Read the netlist, not the picture.** `sch_ManufactureData.getNetlistFile` and diff it
   against the design intent, pin by pin. A screenshot proves the sheet renders; it does not
   prove it is wired.
5. **Run schematic DRC.** `sch_Drc.check(true, false, true)` - see `SKILL.md` for the
   incomplete-result caveat on `checkDetailed`.
6. **Say what you did not check.** ERC is not DRC. Neither one knows whether the circuit is
   correct, only whether the sheet is internally consistent.

---

## 8. What this file does not cover

- **The PCB side.** That is `PLAYBOOK.md` §2 and `references/06`.
- **Symbol and footprint authoring.** `references/04` covers writing records directly; the
  vendor guide has no symbol editor workflow.
- **The bridge transport.** `[官-S]` reaches the editor over WebSocket
  (`http://localhost:49620/execute`). This skill uses `invoke` instead, which needs no
  extension and no open port. Do not mix the two on one project.
- **Exact enum spellings.** Query them: `easyeda-pro doc api --class-name <EEnum>`. The
  `writeAs` column is the spelling you type.
