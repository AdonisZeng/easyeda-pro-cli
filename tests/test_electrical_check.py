"""Fault-injection tests for scripts/electrical_check.py.

Two questions, asked of every check:

1. **Does it fire on the defect it names?** A rule that never fires is not coverage, it is
   decoration. Each test below constructs the smallest board that exhibits one defect and
   asserts the specific finding appears.
2. **Does it stay quiet on a clean board?** A rule that fires on correct work is worse than
   no rule, because it teaches the reader to ignore the output. Every check has a negative
   case: the same board with the defect removed must produce nothing.

The boards here are synthetic and minimal on purpose. `audit_epcb2.py`'s own calibration was
done against real client-saved files (see PLAYBOOK.md section 10); these tests are the
regression net that stops a later edit from quietly widening a rule.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import electrical_check  # noqa: E402
import report_html  # noqa: E402


def pad(num: str, net: str, component: str = "c1", x: float = 0.0) -> dict:
    """One placed pad, in the shape `place_all_pads` produces."""
    return {
        "num": num, "net": net, "component_id": component,
        "x_mm": x, "y_mm": 0.0, "width_mm": 1.0, "height_mm": 1.0,
        "angle_deg": 0.0, "shape": "RECT", "has_hole": False, "layer": 1,
        "designator": component, "component_pads": 2,
    }


def board(lines=(), vias=(), pours=(), components=(), attrs=None) -> dict:
    return {
        "layers": {1: {"id": 1, "name": "Top Layer", "type": "TOP"},
                   2: {"id": 2, "name": "Bottom Layer", "type": "BOTTOM"}},
        "components": {cid: {} for cid in components},
        "attrs": attrs or {},
        "lines": list(lines),
        "vias": list(vias),
        "pours": list(pours),
        "teardrops": [],
        "pad_nets": {},
    }


# --------------------------------------------------------------------- net_alias


class TestNetAlias(unittest.TestCase):
    def test_fires_on_a_case_typo(self):
        pads = [pad("1", "VCC3V3", "c1"), pad("1", "vcc3v3", "c2")]
        found = electrical_check.check_net_alias(pads)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["nets"], ["VCC3V3", "vcc3v3"])

    def test_fires_on_a_punctuation_typo(self):
        pads = [pad("1", "MCU_ADC0", "c1"), pad("1", "MCUADC0", "c2")]
        self.assertEqual(len(electrical_check.check_net_alias(pads)), 1)

    def test_fires_on_a_trailing_index(self):
        pads = [pad("1", "SPI_MOSI", "c1"), pad("1", "SPI_MOSI2", "c2")]
        self.assertEqual(len(electrical_check.check_net_alias(pads)), 1)

    def test_quiet_on_deliberately_split_grounds(self):
        """GND / AGND / PGND fold apart, and GND1 / GND2 are excluded by the ground rule."""
        pads = [pad("1", "GND", "c1"), pad("1", "GND1", "c2"), pad("1", "GND2", "c3"),
                pad("1", "AGND", "c4")]
        self.assertEqual(electrical_check.check_net_alias(pads), [])

    def test_quiet_on_genuinely_different_rails(self):
        """3V3 and 5V must never be folded together - that would merge real rails."""
        pads = [pad("1", "3V3", "c1"), pad("1", "5V", "c2"), pad("1", "VCC_3V3", "c3")]
        self.assertEqual(electrical_check.check_net_alias(pads), [])

    def test_quiet_on_a_single_net(self):
        self.assertEqual(electrical_check.check_net_alias([pad("1", "GND", "c1")]), [])


# --------------------------------------------------------------------- single_pin_net


class TestSinglePinNet(unittest.TestCase):
    def test_fires_on_a_lonely_pad(self):
        pads = [pad("1", "ORPHAN", "c1"), pad("1", "GND", "c2"), pad("2", "GND", "c2")]
        found = electrical_check.check_single_pin_net(pads, [])
        self.assertEqual([f["net"] for f in found], ["ORPHAN"])

    def test_quiet_when_a_via_uses_the_net(self):
        """A net with one pad but a via is routed on another layer; not lonely."""
        pads = [pad("1", "TESTPOINT", "c1")]
        vias = [{"net": "TESTPOINT", "xy": (0.0, 0.0)}]
        self.assertEqual(electrical_check.check_single_pin_net(pads, vias), [])

    def test_quiet_when_every_net_has_two_pads(self):
        pads = [pad("1", "N1", "c1"), pad("1", "N1", "c2")]
        self.assertEqual(electrical_check.check_single_pin_net(pads, []), [])


# --------------------------------------------------------------------- zero_ohm_bridge


class TestZeroOhmBridge(unittest.TestCase):
    def _attrs(self, ref, value):
        return {"c1": {"Designator": ref, "Value": value}}

    def test_fires_when_both_pads_are_on_one_net(self):
        pads = [pad("1", "GND", "c1"), pad("2", "GND", "c1")]
        found = electrical_check.check_zero_ohm_bridge(
            board(components=["c1"], attrs=self._attrs("R9", "0R")), pads)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "violation")

    def test_advisory_when_bridging_two_ground_nets(self):
        pads = [pad("1", "GND", "c1"), pad("2", "AGND", "c1")]
        found = electrical_check.check_zero_ohm_bridge(
            board(components=["c1"], attrs=self._attrs("R9", "0R")), pads)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "advisory")

    def test_quiet_on_a_real_rail_bridge(self):
        """A 0R joining two different supply rails is the normal use of the part."""
        pads = [pad("1", "VDD24V", "c1"), pad("2", "VCC5V", "c1")]
        self.assertEqual(
            electrical_check.check_zero_ohm_bridge(
                board(components=["c1"], attrs=self._attrs("R9", "0R")), pads),
            [])

    def test_quiet_on_a_non_zero_resistor(self):
        pads = [pad("1", "GND", "c1"), pad("2", "GND", "c1")]
        self.assertEqual(
            electrical_check.check_zero_ohm_bridge(
                board(components=["c1"], attrs=self._attrs("R9", "10k")), pads),
            [])

    def test_half_ohm_is_not_zero_ohm(self):
        """`0R5` is 0.5 ohm. Treating it as a short would turn a sense resistor into a
        false 'your rails are shorted' finding - the exact false positive this test exists
        to prevent."""
        self.assertFalse(electrical_check._is_zero_ohm("R1", "0R5"))
        self.assertFalse(electrical_check._is_zero_ohm("R1", "0R05"))
        self.assertTrue(electrical_check._is_zero_ohm("R1", "0R"))
        self.assertTrue(electrical_check._is_zero_ohm("R1", "0R0"))
        self.assertTrue(electrical_check._is_zero_ohm("R1", "0"))
        self.assertTrue(electrical_check._is_zero_ohm("R1", "0Ω"))

    def test_quiet_on_a_three_pad_part(self):
        """A 3-terminal part is not a jumper, whatever its value says."""
        pads = [pad("1", "GND", "c1"), pad("2", "GND", "c1"), pad("3", "N1", "c1")]
        self.assertEqual(
            electrical_check.check_zero_ohm_bridge(
                board(components=["c1"], attrs=self._attrs("R9", "0R")), pads),
            [])


# --------------------------------------------------------------------- rail_not_poured


class TestRailNotPoured(unittest.TestCase):
    def test_skips_loudly_when_the_board_has_no_pours(self):
        """A board with no pours is a two-layer board that never wanted planes. Reporting
        'this rail is not poured' there would be noise, so the check must say it skipped."""
        result = electrical_check.check_rail_not_poured(
            board(lines=[{"net": "VCC3V3", "layer": 1}]), [pad("1", "VCC3V3", "c1")])
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].get("skipped"))
        self.assertIn("no POUR records", result[0]["reason"])

    def test_fires_on_an_unpoured_supply_rail(self):
        pads = [pad("1", "VCC3V3", "c1"), pad("1", "GND", "c2")]
        lines = [{"net": "VCC3V3", "layer": 1}, {"net": "GND", "layer": 1}]
        pours = [{"id": "P1", "net": "GND", "layer": 2, "area_mm2": 100.0}]
        found = electrical_check.check_rail_not_poured(board(lines=lines, pours=pours), pads)
        self.assertEqual([f["net"] for f in found], ["VCC3V3"])

    def test_quiet_when_the_rail_is_poured(self):
        pads = [pad("1", "VCC3V3", "c1")]
        lines = [{"net": "VCC3V3", "layer": 1}]
        pours = [{"id": "P1", "net": "VCC3V3", "layer": 2, "area_mm2": 100.0}]
        self.assertEqual(
            electrical_check.check_rail_not_poured(board(lines=lines, pours=pours), pads), [])

    def test_quiet_on_a_signal_net(self):
        """Only supply-looking names are judged; a signal net on traces is normal."""
        pads = [pad("1", "SPI_MOSI", "c1")]
        lines = [{"net": "SPI_MOSI", "layer": 1}]
        pours = [{"id": "P1", "net": "GND", "layer": 2, "area_mm2": 100.0}]
        self.assertEqual(
            electrical_check.check_rail_not_poured(board(lines=lines, pours=pours), pads), [])


# --------------------------------------------------------------------- floating_island


class TestFloatingIsland(unittest.TestCase):
    def test_fires_on_a_pour_with_no_pad(self):
        pours = [{"id": "P1", "net": "VCC5V", "layer": 2, "area_mm2": 50.0}]
        pads = [pad("1", "GND", "c1")]
        found = electrical_check.check_floating_island(board(pours=pours), pads)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["net"], "VCC5V")
        self.assertEqual(found[0]["severity"], "violation")

    def test_quiet_when_the_pour_net_has_a_pad(self):
        pours = [{"id": "P1", "net": "GND", "layer": 2, "area_mm2": 50.0}]
        self.assertEqual(
            electrical_check.check_floating_island(board(pours=pours), [pad("1", "GND", "c1")]),
            [])

    def test_quiet_when_a_trace_anchors_the_pour(self):
        """A ground plane on a bare board with no components yet is anchored by its traces.
        Comparing against pad nets only reported that as a floating island."""
        pours = [{"id": "P1", "net": "GND", "layer": 15, "area_mm2": 50.0}]
        lines = [{"net": "GND", "layer": 1}]
        self.assertEqual(
            electrical_check.check_floating_island(board(lines=lines, pours=pours), []), [])

    def test_quiet_when_a_via_anchors_the_pour(self):
        pours = [{"id": "P1", "net": "GND", "layer": 15, "area_mm2": 50.0}]
        vias = [{"net": "GND", "xy": (0.0, 0.0)}]
        self.assertEqual(
            electrical_check.check_floating_island(board(vias=vias, pours=pours), []), [])


# --------------------------------------------------------------------- the driver


class TestDriverContract(unittest.TestCase):
    """The result shape callers depend on, and the honesty rules around it."""

    def test_skipped_checks_are_named_not_hidden(self):
        result = electrical_check.audit_electrical(board(), [])
        self.assertIn("rail_not_poured", result["checks_skipped"])
        self.assertNotIn("rail_not_poured", result["checks_run"])
        self.assertIn("no POUR records", result["skipped"]["rail_not_poured"])

    def test_every_check_appears_in_counts(self):
        result = electrical_check.audit_electrical(board(), [])
        for name, _description in electrical_check.CHECKS:
            self.assertIn(name, result["counts"])

    def test_violations_and_advisories_partition_the_findings(self):
        pads = [pad("1", "GND", "c1"), pad("2", "GND", "c1"), pad("1", "ORPHAN", "c2")]
        attrs = {"c1": {"Designator": "R9", "Value": "0R"}}
        result = electrical_check.audit_electrical(board(components=["c1"], attrs=attrs), pads)
        total = sum(result["counts"].values())
        self.assertEqual(result["violations"] + result["advisories"], total)

    def test_a_clean_board_produces_no_findings(self):
        """The negative control. If this ever fails, a rule has widened too far."""
        # What "nothing wrong" looks like: every net has at least two pads, every pour
        # names a net that exists, and every supply net that is traced also has a pour.
        pads = [pad("1", "VCC3V3", "c1"), pad("2", "GND", "c1"),
                pad("1", "GND", "c2"), pad("2", "SPI_MOSI", "c2"),
                pad("1", "SPI_MOSI", "c3"), pad("2", "SPI_MISO", "c3"),
                pad("1", "SPI_MISO", "c4"), pad("2", "VDD24V", "c4"),
                pad("1", "VDD24V", "c5"), pad("2", "VCC3V3", "c5")]
        lines = [{"net": "SPI_MOSI", "layer": 1}, {"net": "SPI_MISO", "layer": 1}]
        pours = [{"id": "P1", "net": "VCC3V3", "layer": 2, "area_mm2": 100.0},
                 {"id": "P2", "net": "GND", "layer": 15, "area_mm2": 200.0},
                 {"id": "P3", "net": "VDD24V", "layer": 16, "area_mm2": 80.0}]
        result = electrical_check.audit_electrical(board(lines=lines, pours=pours), pads)
        self.assertEqual(result["violations"], 0, result["findings"])
        self.assertEqual(result["advisories"], 0, result["findings"])


class TestNetNameClassification(unittest.TestCase):
    def test_ground_recognised(self):
        for name in ("GND", "gnd", "AGND", "PGND", "DGND", "SGND", "VSS", "GND1", "EARTH"):
            self.assertTrue(electrical_check.is_ground(name), name)

    def test_ground_not_confused_with_a_rail(self):
        for name in ("VCC3V3", "VDD24V", "5V", "VBUS", "SPI_MOSI"):
            self.assertFalse(electrical_check.is_ground(name), name)

    def test_power_recognised(self):
        for name in ("VCC3V3", "VDD24V", "5V", "3V3", "VBUS", "VIN", "AVDD", "VREF"):
            self.assertTrue(electrical_check.is_power(name), name)

    def test_signal_not_mistaken_for_power(self):
        for name in ("SPI_MOSI", "MCU_ADC0", "USB_DP", "RESET", "ANT_FEED"):
            self.assertFalse(electrical_check.is_power(name), name)

    def test_normalize_keeps_rails_apart(self):
        self.assertNotEqual(electrical_check.normalize_net("3V3"),
                            electrical_check.normalize_net("5V"))
        self.assertEqual(electrical_check.normalize_net("VCC_3V3"),
                         electrical_check.normalize_net("VCC3V3"))
        self.assertEqual(electrical_check.normalize_net("SPI_MOSI"),
                         electrical_check.normalize_net("SPI-MOSI"))


# --------------------------------------------------------------------- severity contract


class TestSeverityContract(unittest.TestCase):
    """The report must agree with the script about what blocks a build.

    `audit_epcb2.main()` decides its exit code from a `blocking = (...)` tuple. The HTML
    report decides what to paint red from `report_html.RULES`. Those two lists drifted once
    already - the first draft of RULES marked CN-04 and CU-04 as violations while the script
    treated both as advisory, and marked CN-02/CN-03 as violations while `references/06`
    calls both advisory - which produced a report showing 7 rim stops as violations on a
    board that passes strict DRC.

    These tests read the tuple out of the source rather than restating it, so the contract
    cannot be "fixed" by editing the test.
    """

    @staticmethod
    def _blocking_from_source() -> set:
        import re
        source = (SKILL_ROOT / "scripts" / "audit_epcb2.py").read_text(encoding="utf-8")
        match = re.search(r"blocking = \((.*?)\)\n", source, re.S)
        assert match, "the blocking tuple moved or was renamed; update this test"
        return set(re.findall(r'counts\["(\w+)"\]', match.group(1)))

    def test_every_blocking_count_has_a_violation_rule(self):
        blocking = self._blocking_from_source()
        for count_key in sorted(blocking):
            # `passthrough_violation` is the 2-pad slice of the `passthrough` finding.
            kind = "passthrough" if count_key.startswith("passthrough") else count_key
            rule = report_html.RULES.get(kind)
            self.assertIsNotNone(rule, "%s has no rule in report_html.RULES" % kind)
            self.assertEqual(rule["severity"], "violation",
                             "%s blocks the build in audit_epcb2 but is %r in the report"
                             % (kind, rule["severity"]))

    def test_every_advisory_count_has_an_advisory_rule(self):
        blocking = self._blocking_from_source()
        all_counts = {
            "non_45", "long_diagonal", "fragment", "t_junction", "dangling", "side_kiss",
            "off_center", "duplicate", "via_in_pad", "buried_track", "nested_pour",
            "orphan_teardrop", "passthrough",
        }
        for kind in sorted(all_counts - blocking - {"passthrough"}):
            rule = report_html.RULES[kind]
            self.assertEqual(rule["severity"], "advisory",
                             "%s is advisory in audit_epcb2 but %r in the report"
                             % (kind, rule["severity"]))

    def test_every_rule_id_is_unique(self):
        ids = [rule["id"] for rule in report_html.RULES.values()]
        self.assertEqual(len(ids), len(set(ids)), "duplicate AREA-NN id in RULES")

    def test_every_rule_has_an_action(self):
        """A finding without an executable action is not actionable and must not be shown."""
        for kind, rule in report_html.RULES.items():
            self.assertTrue(rule.get("action"), "%s has no action" % kind)
            self.assertIn(rule.get("area"), report_html.AREA_LABEL, "%s has an unknown area" % kind)

    def test_every_electrical_check_kind_is_mapped(self):
        """A check the script emits but the report does not know would vanish silently."""
        for name, _description in electrical_check.CHECKS:
            self.assertIn(name, report_html.RULES,
                          "electrical_check emits %s but report_html has no rule for it" % name)


if __name__ == "__main__":
    unittest.main()
