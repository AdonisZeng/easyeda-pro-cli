# Reading a datasheet into layout constraints

A datasheet gives you a table of numbers and a picture labelled "layout guideline". Neither
turns into a board by itself. This file is the conversion: for each kind of constraint a
datasheet states, what it means in millimetres on the board, what it looks like when it is
violated, and which check detects it.

The habit worth building: **every number you place on a board should trace back to a line in
a document.** When someone asks why the input capacitor is 3 mm away and not 5 mm, the answer
is a page reference, not a preference.

---

## The five kinds of datasheet constraint

Almost every layout instruction in a datasheet falls into one of these. Recognising the kind
tells you how to check it.

| Kind | Looks like | Becomes | Checked by |
| --- | --- | --- | --- |
| **Proximity** | "place CIN close to VIN" | a maximum centre-to-centre distance | `audit_epcb2.py` pad distances |
| **Keep-out** | "no copper under the antenna" | a polygon with nothing in it | pour/copper containment query |
| **Clearance** | "keep FB away from SW" | a minimum spacing between two nets | official DRC with a custom rule |
| **Impedance / geometry** | "50 Ω ±10%, 0.3 mm wide" | a width for a given stackup | stackup calculation, not DRC |
| **Topology** | "star ground", "single-point ground" | a statement about which copper touches which | manual inspection |

The first three are mechanical and can be automated. The fourth needs the stackup. The fifth
needs judgement and is where reviews most often go wrong by pretending it was checked.

---

## Proximity constraints

### What the datasheet says

"Place the input capacitor as close as possible to the VIN and GND pins."

### What it means

A maximum distance, in millimetres, from the capacitor's pad to the pin's pad. The datasheet
usually gives a recommended layout that shows the answer — measure it. If it does not, the
number comes from the loop inductance you can tolerate, and the usual working figure is:

【惯】 ≤ 3 mm for a switching regulator's input capacitor; ≤ 5 mm is tolerable; above that the
input loop's inductance dominates and the part's ripple rejection is a datasheet fiction.

### How to check it

```
1. Find the regulator: a U with a SW/PH net on one pad.
2. Find its input net: the net on the pad labelled VIN or PVIN.
3. List capacitors on that net, sorted by distance to the VIN pad.
4. Report: nearest capacitor, its distance, and how many others are on the net.
```

Distance is centre-to-centre from `place_all_pads()`. Do not measure edge-to-edge: the
question is loop area, and loop area scales with centre distance.

### What it looks like when violated

The capacitor is on the far side of the board, or past a via, or the "input capacitor" is
actually a bulk capacitor 15 mm away with a 0.1 µF somewhere else. The tell is a VIN net
with several capacitors where the nearest one is not the smallest.

---

## Keep-out constraints

### What the datasheet says

"Keep all copper, traces and vias out of the area shown."

### What it means

A polygon, usually given in the datasheet's mechanical drawing with dimensions from the
module's edge. Nothing conductive inside it, on any layer.

### How to check it

```
1. Build the polygon from the module's origin and the drawing's dimensions.
2. For every pour, trace, via and pad, test whether it intersects the polygon.
3. Report anything that does.
```

`audit_epcb2.py` already parses pour rings and pad rectangles; the containment test is
`point_in_ring()` for a point and a rectangle-vs-polygon test for a pad. There is no
built-in keep-out check because the polygon comes from a document the script cannot read —
construct it by hand and check against it.

### What it looks like when violated

A ground pour that stops 1 mm short of where the keep-out starts, or a trace that clips the
corner. Both are invisible in the editor at normal zoom and obvious in a Gerber render.

---

## Clearance constraints

### What the datasheet says

"Keep the feedback trace away from the switch node."

### What it means

A minimum spacing between two specific nets, larger than the board's global clearance rule.
This is the one constraint the official DRC can enforce, but only if you add a custom rule —
the global rule is a manufacturing minimum, not a design requirement.

### How to check it

【官】 `pcb_Drc` supports per-net rules through the design rules, but adding them
programmatically is a design-rule edit, not a check. The offline equivalent is a direct
distance query: minimum distance between any segment of net A and any segment of net B.

```
min over all (a in A, b in B) of segment_to_segment_distance(a, b)
```

Report the minimum and the pair of coordinates where it occurs. 【惯】 A working figure for
FB-vs-SW is 1 mm, and never parallel for more than 3 mm — parallel runs couple capacitively
regardless of spacing.

### What it looks like when violated

The feedback trace runs alongside the inductor for 8 mm. The board works on the bench and
has 40 mV of switching noise on the output. Nothing in DRC mentions it.

---

## Impedance and geometry constraints

### What the datasheet says

"Route the differential pair as 90 Ω differential, 0.2 mm width, 0.2 mm gap."

### What it means

A width and gap that produce that impedance **on a specific stackup**. The datasheet's
numbers assume its reference stackup; yours is different, so the numbers are a starting
point, not a target.

### How to check it

You cannot check impedance from the board file alone — the board file does not know the
dielectric thickness. What you *can* check:

| Checkable | How |
| --- | --- |
| the pair has the stated width | `line["width_mm"]` for both nets |
| the pair has the stated gap | minimum distance between the two nets' segments |
| the pair runs on one layer | both nets' layer ids are equal |
| the pair's length matches | sum of `length_mm` per net, difference reported |
| the reference plane is continuous | no pour splits or voids under the pair |

Report the width, gap and length difference you measured. Say explicitly that the impedance
was **not** verified, because it depends on the stackup.

### What it looks like when violated

The pair changes layer mid-route without a matching via pair, or the reference plane under it
is a pour that stops for a connector. Both show up as a length or continuity finding, not an
impedance finding.

---

## Topology constraints

### What the datasheet says

"Use a star ground configuration." / "Connect AGND and DGND at a single point."

### What it means

A statement about the copper graph: which grounds touch which, and where. It is not a
distance, so it cannot be checked by measuring one.

### How to check it

Build the graph and count the joins:

```
1. Group ground copper by net name (GND, AGND, DGND, PGND).
2. For each pair of ground nets, find every place their copper touches:
   a shared pour, a shared via, a shared pad, a 0 Ω link.
3. A star ground has exactly one join per pair. Two joins is a loop.
```

`audit_epcb2.py` gives you the copper per net; the join count is a containment query between
pours and pads of different nets. Report the number of joins and where they are.

### What it looks like when violated

AGND and DGND both pour under the ADC and both connect to the main ground plane at opposite
corners. The result is a ground loop the size of the board, which picks up whatever magnetic
field is nearby. This is the single most common "it works but the readings are noisy" cause.

---

## The conversion, worked through

A datasheet page says:

> The input capacitor C1 must be placed within 3 mm of the VIN pin. The feedback divider
> should be taken from the output capacitor. Keep the SW node copper to a minimum.

Turn that into three board statements:

| Datasheet sentence | Board statement | Detected by |
| --- | --- | --- |
| C1 within 3 mm of VIN | distance(C1.hot, U1.VIN) ≤ 3.0 mm | pad distance query |
| FB from the output capacitor | the FB net's copper must reach C_out's pad, and must not reach L1's pad | net-to-pad adjacency |
| SW copper minimal | the SW net's total copper area is below X mm², and its longest segment is below Y mm | net area / length from `audit.json` |

Note what happened: the first became a number, the second became a topology statement, the
third became a soft target. Only the first is a pass/fail check. The other two need a human
to look at the result and decide.

**That ratio is normal.** Most datasheet layout guidance does not convert into a check. The
value of doing the conversion is that it makes explicit which parts of the review are
mechanical and which need judgement — and stops a report from implying the second kind was
done when it was not.

---

## Where to get the numbers when the datasheet does not say

| Constraint | Source |
| --- | --- |
| Minimum trace width for a current | IPC-2221 charts, or a calculator; do not guess |
| Clearance for a voltage | IPC-2221 table by voltage and coating; a 30 V board needs 0.1 mm, a 300 V board needs far more |
| Annular ring | the fab's capability page, not a generic number |
| Minimum drill | the fab's capability page |
| Impedance for a given width | a field solver against your actual stackup |
| Thermal via count under a pad | the thermal resistance you need, divided by one via's resistance |

【惯】 For anything a fab house controls — annular ring, drill size, mask web, board edge
clearance — the fab's capability page beats any general rule, and it changes. JLCPCB's
2-layer and 4-layer capabilities differ from each other and from their 6-layer process. Read
the page for the process you are actually ordering.

---

## The habit

Before placing a component, find the sentence in the document that says where it goes. If
there is no such sentence, you are making a decision — write down that you made it and why.

That is the whole method. It sounds obvious and it is routinely skipped, which is why boards
arrive with the input capacitor 12 mm from the switch and no one can say who decided that.
