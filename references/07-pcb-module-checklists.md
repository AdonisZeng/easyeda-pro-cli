# PCB review — module checklists

The core rules in `06-pcb-rules-core.md` catch drafting and connectivity defects. They do not
catch the mistakes that come from a module being laid out in isolation: a buck converter
whose input capacitor is 8 mm from the switch, an I²C bus with no pull-ups, a USB pair with
no reference plane under it.

This file is per-module. Each checklist names the failure it prevents, the measurement that
detects it, and how to read that measurement off a board you did not design.

**Scope warning.** These are electrical-design checks. Most need information the board file
does not carry (the schematic's intent, the current budget, the stackup). Where a check can
be done from geometry alone, the method is given. Where it cannot, it says so — do not
report a check as "passed" when it was never performed.

---

## How to measure on an existing board

Three measurements are reused across every module below, so define them once.

**Distance between two pads.** Read both pad centres from `audit_epcb2.py --out audit.json`
(`place_all_pads()` gives `x_mm`, `y_mm`, `designator`, `num`, `net`). Euclidean distance,
not Manhattan — the copper goes in a straight line.

**Trace length between two pads.** Sum `length_mm` over the segments of the net that lie
between the two pads. On a net with branches this is ambiguous; say so in the report rather
than picking one branch silently.

**Copper area under a component.** Count pour polygons of the component's net whose rings
contain the component's bounding-box centre, on the layer the component sits on. A part with
no same-net pour under it is decoupling into the plane at whatever the via inductance is.

---

## Power — buck / boost converter

The classic layout failure is not the switch node. It is the input capacitor's loop.

| Check | Measurement | Passes when |
| --- | --- | --- |
| Input cap at the switch | centre-to-centre distance from the input cap's hot pad to the switch's input pad | ≤ 3 mm; ≤ 5 mm is tolerable |
| Input loop area | area enclosed by input cap GND pad → switch GND → switch SW → input cap hot pad | the loop should be a straight line, not a rectangle |
| Inductor close to the switch | switch node pad to inductor pad | ≤ 4 mm; a long SW node is a radiator |
| Feedback taken at the load | does the FB net route to the output cap, or back to the inductor? | it must reach the output capacitor, not the inductor |
| FB away from SW | minimum clearance between the FB trace and any SW-node copper | ≥ 1 mm, and never parallel for more than 3 mm |
| GND between SW and FB | is there ground copper separating them? | yes |
| Bootstrap cap | distance from BOOT to SW | ≤ 3 mm |
| Thermal relief on the thermal pad | does the pour connect the exposed pad with spokes, or solid? | spokes on a hand-soldered board; solid on a reflow board with a stencil |

**The one that actually kills boards.** 【惯】 A buck converter's high-side loop is the
input capacitor's loop: cap+ → switch drain → switch source → cap−. That loop carries a
square wave with nanosecond edges. Every millimetre of it is inductance, and that inductance
rings with the switch's output capacitance. At 3 mm it is usually fine; at 10 mm it is a
30 MHz radiator. If you can only check one thing, check this.

**Reading it off the board.** Find the regulator by designator (`U` with a `SW` or `PH`
net on one pad). The input capacitor is the part on the regulator's input net closest to it.
Distance is centre-to-centre from `audit.json`. If the input net has several capacitors,
report the closest one and the total count.

---

## Power — LDO

| Check | Measurement | Passes when |
| --- | --- | --- |
| Input and output caps present | count of capacitors on IN and OUT nets | at least one each, within 5 mm of the pins |
| Thermal path | copper area on the LDO's GND/thermal pad | ≥ 100 mm² per watt dissipated, 【惯】 as a rough rule |
| Dropout margin | input voltage − output voltage at the worst-case load | ≥ the datasheet's dropout plus 0.2 V |
| Reverse current path | is there a diode across IN/OUT when OUT can be back-fed? | present if the rail can be externally powered |

**Thermal check, concretely.** 【惯】 A SOT-23 LDO dissipating 0.5 W with 100 mm² of 1 oz
copper rises about 100 °C above ambient. That is already at the limit. The number to report
is the copper area on the part's ground pad, in mm², and the dissipation you were given. If
you were not given a dissipation, say the check is unperformed rather than guessing one.

---

## Digital — decoupling

| Check | Measurement | Passes when |
| --- | --- | --- |
| One capacitor per power pin | count of caps on the pin's rail within 5 mm | ≥ 1 |
| Via between cap and plane | does the cap's ground pad have a via within 1 mm? | yes |
| Cap on the same side as the pin | cap layer vs IC layer | same side is preferred |
| Bulk capacitance | total capacitance on the rail | per the datasheet; report what is there |

**What "close" means.** 【惯】 The capacitor's job is to supply the current the pin draws in
the first nanosecond. The inductance of the path from the cap to the pin sets how well it
does that: roughly 1 nH per millimetre of loop. At 1 mm the cap is useful to about 100 MHz;
at 10 mm it is not decoupling that pin at all, it is decoupling the plane. Report the
distance and let the reader judge against the part's edge rate.

---

## Digital — high-speed interfaces

### USB 2.0 / USB 3.x

| Check | Measurement | Passes when |
| --- | --- | --- |
| Pair routed as a pair | do D+ and D− share a layer and run parallel? | yes, with ≤ 5 mil spacing change |
| Pair length matched | length difference between the two | ≤ 1 mm for USB 2.0 full speed; ≤ 0.15 mm for high speed |
| Reference plane continuous | is there copper on the adjacent layer under the whole pair? | yes, no splits |
| ESD protection at the connector | distance from connector pad to the ESD array | ≤ 5 mm, and the pair must pass through it, not tap off it |
| Series resistors placed correctly | before or after the ESD part? | after the ESD part, close to the connector |

### I²C

| Check | Measurement | Passes when |
| --- | --- | --- |
| Pull-ups exist | resistors on SDA and SCL to the rail | exactly one set per bus |
| Pull-up value vs bus capacitance | R × C against the 300 ns rise-time limit | ≤ 400 pF total bus capacitance at 400 kHz |
| Address conflicts | two devices with the same 7-bit address | none |
| Bus length | total trace length | ≤ 1 m for standard mode; the spec allows more only with a buffer |

**The check people forget.** 【惯】 Two I²C devices on the same bus with the same address is
an electrical fault that no DRC and no layout review catches — it is a schematic error. It is
worth grepping the BOM for the address part numbers. If you cannot see the schematic, say the
check was not performed.

### SPI

| Check | Measurement | Passes when |
| --- | --- | --- |
| One CS per device | count of CS nets vs device count | equal |
| SCK length vs the slowest device | SCK trace length | ≤ the length that keeps the round trip under the setup budget |
| MISO shared correctly | are all MISO pins on one net, with only one device driving? | yes |

---

## Analog — op-amp and ADC front end

| Check | Measurement | Passes when |
| --- | --- | --- |
| Input trace short | length from the connector/sensor to the amplifier input | as short as the mechanics allow |
| Guarding | is there a same-net or ground trace beside the high-impedance input? | yes for anything above 1 MΩ |
| Kelvin sensing | for a current shunt, do the sense traces tap the pad's inner edge? | yes; tapping the outer edge adds the solder joint to the measurement |
| Reference decoupling | cap on the reference pin | present and within 5 mm |
| Analog ground separate | does AGND join DGND at exactly one point? | yes, and that point is under the ADC |

**Kelvin sensing, measured.** 【惯】 On a shunt, the sense traces must land on the pad, not on
the trace feeding the pad. If the sense trace taps the incoming trace, the measurement
includes the trace resistance and the solder joint. On the board this shows up as a sense
trace that ends on the same net's trace rather than on the shunt's pad — which is exactly
what `CN-02` (side kiss) flags, and it is one of the few cases where a side kiss is
deliberate.

---

## RF and antenna

| Check | Measurement | Passes when |
| --- | --- | --- |
| Antenna keep-out respected | copper within the antenna's keep-out region | none, on any layer |
| Matching network present | components between the radio pin and the antenna | as the module datasheet specifies |
| Ground plane under the feed | continuous reference under the feed line | yes |
| Module placed at the board edge | distance from the module to the nearest board edge | per the module's integration guide |

**Do not improvise.** 【惯】 RF layout rules are module-specific. An ESP32 module, a
nRF52 and a LoRa radio have different keep-outs, different matching requirements and
different ground-plane advice. The correct action is to read the module's integration guide
and follow it, not to apply a generic rule. If the guide is not available, report the check
as unperformed and say why.

---

## Connectors and mechanical

| Check | Measurement | Passes when |
| --- | --- | --- |
| Connector at the board edge | distance from the connector body to the edge | per the connector's datasheet; USB-C typically overhangs |
| Strain relief | copper or a mounting hole near the connector | present |
| Mounting holes grounded | net of each mounting hole | per the design's intent — floating is often correct |
| Fiducials | count of fiducial marks | ≥ 3 for automated assembly, asymmetric |
| Tooling holes | present for a panelised board | per the fab's requirement |

---

## Checklist for reviewing a board you did not design

When the schematic is unavailable — which is the normal case for a review of a `.epcb2` — the
order of operations that finds the most real problems per unit of effort:

1. **Strict DRC.** `python scripts/verify_pcb.py --project <board.eprj3>`. It exits non-zero
   unless the verdict is exactly `drc_passed`. If it fails, stop; the rest is noise on an
   unfinished board.
2. **Ratlines.** Non-zero means the board is not routed. Stop.
3. **Geometry audit.** `scripts/audit_epcb2.py --agreement`. Check the agreement is ≈99%
   before trusting anything else; a wrong pad transform poisons every pad-based finding.
4. **Dangling stubs and duplicate segments.** These are unambiguously wrong and cheap to fix.
5. **Power section.** Find the regulators and check the input capacitor distance. This is
   where the expensive mistakes live.
6. **Decoupling.** Count capacitors per power pin; report the count, not a verdict.
7. **High-speed pairs.** Check length matching and reference-plane continuity.
8. **DFM.** Run the fab gate against the actual Gerber package if one exists.
9. **Say what you did not check.** Schematic-dependent checks (pull-ups, address conflicts,
   current budget, reference-plane splits) cannot be done from the board alone.

Steps 1–4 are automated by the scripts in this skill. Steps 5–7 need a human's judgement about
what the board is for. Step 9 is not optional: a review that omits its scope is worse than one
that names its limits.
