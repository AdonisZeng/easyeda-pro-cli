"""Tests for scripts/report_html.py.

The report is the one artefact a human actually reads, so the failure modes that matter are
not "does it crash" but:

  * **does it invent a finding?** A number in the report must be a number a script produced.
  * **does it hide a gap?** A skipped check must appear, by name, and must not be filterable.
  * **does it break on hostile input?** A net named `</script>` must not end the script block.
  * **is it actually self-contained?** No external URL, no CDN, no font fetch.

The severity table is pinned to the script's `blocking` tuple in test_electrical_check.py
rather than here, so that contract has exactly one home.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import report_html  # noqa: E402


def audit_payload(**overrides) -> dict:
    base = {
        "summary": {"lines": 12, "vias": 3, "components": 4, "pads": 9, "pours": 1,
                    "total_length_mm": 88.5, "pad_checks_enabled": True},
        "findings": {},
        "counts": {},
        "thresholds": {"fragment_mm": 0.5},
        "source": "PCB1.epcb2",
    }
    base.update(overrides)
    return base


def electrical_payload(**overrides) -> dict:
    base = {
        "findings": {},
        "counts": {"net_alias": 0},
        "checks_run": ["net_alias"],
        "checks_skipped": [],
        "skipped": {},
        "source": "PCB1.epcb2",
    }
    base.update(overrides)
    return base


class TestFindingCollection(unittest.TestCase):
    def test_geometry_finding_is_normalised(self):
        audit = audit_payload(findings={"fragment": [
            {"line": "L1", "net": "GND", "layer": "Top Layer", "length_mm": 0.127,
             "at_mm": [40.64, 17.78]}]})
        found = report_html.collect_findings(audit, None)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["rule_id"], "GE-03")
        self.assertEqual(found[0]["severity"], "violation")
        self.assertIn("GND", found[0]["where"])
        self.assertIn("40.640", found[0]["where"])

    def test_electrical_finding_is_normalised(self):
        electrical = electrical_payload(findings={"single_pin_net": [
            {"net": "VCC3V3", "severity": "advisory", "confidence": "medium",
             "why": "one pad, no via"}]})
        found = report_html.collect_findings(None, electrical)
        self.assertEqual(found[0]["rule_id"], "EL-01")
        self.assertEqual(found[0]["severity"], "advisory")

    def test_violations_sort_before_advisories(self):
        audit = audit_payload(findings={
            "fragment": [{"line": "L1", "net": "N", "at_mm": [0, 0], "length_mm": 0.1}],
            "off_center": [{"line": "L2", "net": "N", "at_mm": [0, 0],
                            "penetration_mm": 0.1, "target": "U1.1"}],
        })
        found = report_html.collect_findings(audit, None)
        self.assertEqual([f["severity"] for f in found], ["violation", "advisory"])

    def test_unknown_finding_kind_is_dropped_not_guessed(self):
        """A kind with no rule has no title, no action and no id. Inventing one would put a
        finding in the report that no reference document describes."""
        audit = audit_payload(findings={"some_future_check": [{"net": "N", "at_mm": [0, 0]}]})
        self.assertEqual(report_html.collect_findings(audit, None), [])

    def test_passthrough_keeps_the_severity_the_script_assigned(self):
        """A trace through a 0402 is a violation; through a connector it is advisory. The
        script decides per instance and the report must not flatten that."""
        audit = audit_payload(findings={"passthrough": [
            {"net": "N", "at_mm": [0, 0], "severity": "violation", "target": "R1"},
            {"net": "N", "at_mm": [1, 1], "severity": "advisory", "target": "J1"},
        ]})
        found = report_html.collect_findings(audit, None)
        self.assertEqual([f["severity"] for f in found], ["violation", "advisory"])


class TestEmbedJson(unittest.TestCase):
    """`embed_json` is the one function standing between a board name and an XSS.

    It is tested directly rather than only through `render`, because a test that goes through
    the whole document can pass for the wrong reason - the string might be absent from the
    output for some unrelated reason and the test would still be green.
    """

    def test_closing_script_tag_is_neutralised(self):
        out = report_html.embed_json({"board": "</script><img src=x onerror=alert(1)>"})
        self.assertNotIn("</script", out)
        self.assertIn("<\\/script", out)

    def test_other_markup_is_left_alone(self):
        """Only `</` is dangerous. Escaping every `<` would make the appendix unreadable."""
        out = report_html.embed_json({"board": "a < b"})
        self.assertIn("a < b", out)

    def test_output_is_still_valid_json(self):
        """`\\/` is a legal JSON escape, so the escaped form must round-trip."""
        original = {"board": "</script>", "n": 3}
        restored = json.loads(report_html.embed_json(original))
        self.assertEqual(restored, original)

    def test_non_ascii_is_preserved(self):
        out = report_html.embed_json({"board": "板子 Ω"})
        self.assertIn("板子 Ω", out)


class TestStableKey(unittest.TestCase):
    def test_key_ignores_position_in_the_list(self):
        """Review marks must survive a re-run where earlier findings were fixed and the
        array indices shifted."""
        a = {"rule_id": "GE-03", "raw": {"line": "L1", "net": "GND"}}
        b = {"rule_id": "GE-03", "raw": {"line": "L1", "net": "GND"}}
        self.assertEqual(report_html.stable_key(a), report_html.stable_key(b))

    def test_different_findings_get_different_keys(self):
        a = {"rule_id": "GE-03", "raw": {"line": "L1", "net": "GND"}}
        b = {"rule_id": "GE-03", "raw": {"line": "L2", "net": "GND"}}
        self.assertNotEqual(report_html.stable_key(a), report_html.stable_key(b))


class TestSkippedChecks(unittest.TestCase):
    def test_electrical_skips_are_carried_with_their_reason(self):
        electrical = electrical_payload(
            skipped={"rail_not_poured": "the board has no POUR records"})
        skipped = report_html.skipped_checks(None, electrical)
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["id"], "EL-08")
        self.assertIn("no POUR records", skipped[0]["reason"])

    def test_pad_checks_disabled_is_reported(self):
        audit = audit_payload(summary={"lines": 1, "pad_checks_enabled": False})
        skipped = report_html.skipped_checks(audit, None)
        self.assertEqual(len(skipped), 1)
        self.assertIn("pad-dependent", skipped[0]["check"])

    def test_nothing_skipped_means_empty_list(self):
        self.assertEqual(
            report_html.skipped_checks(audit_payload(), electrical_payload()), [])


class TestRendering(unittest.TestCase):
    def render(self, audit=None, electrical=None, board="B"):
        return report_html.render(audit, electrical, board, ["x.json"])

    def test_produces_a_complete_document(self):
        doc = self.render(audit_payload(), electrical_payload())
        self.assertTrue(doc.startswith("<!DOCTYPE html>"))
        self.assertIn("</html>", doc)
        self.assertIn("<style>", doc)
        self.assertIn("window.__REPORT__", doc)

    def test_is_self_contained(self):
        """No external URL of any kind. The report must open on an air-gapped machine."""
        doc = self.render(
            audit_payload(findings={"fragment": [{"line": "L", "net": "N", "at_mm": [0, 0]}]}),
            electrical_payload(),
        )
        for pattern in ("http://", "https://", "src=", "@import", "cdn.", "//fonts."):
            self.assertNotIn(pattern, doc, "external reference %r found" % pattern)

    def test_script_tag_in_the_board_name_cannot_end_the_script_block(self):
        """A board can be named anything, and the name is the one piece of user data that
        reaches `window.__REPORT__`. A raw `</script>` there would close the block early and
        turn the rest of the document into markup."""
        doc = self.render(None, None, board="</script><img src=x onerror=alert(1)>")
        self.assertNotIn("</script><img", doc)
        self.assertIn("<\\/script>", doc)

    def test_findings_never_reach_the_script_block(self):
        """Findings are rendered as escaped HTML only. If one ever started being serialised
        into `window.__REPORT__`, this is the test that would notice."""
        doc = self.render(None, electrical_payload(findings={"single_pin_net": [
            {"net": "</script><img src=x onerror=alert(1)>", "severity": "advisory"}]}))
        self.assertNotIn("</script><img", doc)
        self.assertIn("&lt;/script&gt;", doc)

    def test_html_in_a_net_name_is_escaped(self):
        doc = self.render(None, electrical_payload(findings={"single_pin_net": [
            {"net": "<b>bold</b>", "severity": "advisory"}]}))
        self.assertNotIn("<b>bold</b>", doc)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", doc)

    def test_skipped_banner_is_rendered(self):
        doc = self.render(None, electrical_payload(
            skipped={"rail_not_poured": "no pours"}))
        self.assertIn("Checks that did not run", doc)
        self.assertIn("EL-08", doc)
        self.assertIn("no pours", doc)

    def test_no_skips_means_no_banner(self):
        doc = self.render(audit_payload(), electrical_payload())
        # The phrase also appears inside the export-minutes JS, so assert on the rendered
        # element rather than on the text.
        self.assertNotIn('<div class="banner">', doc)

    def test_clean_board_shows_the_clean_state(self):
        doc = self.render(audit_payload(), electrical_payload())
        self.assertIn("No findings.", doc)
        self.assertIn('<span class="n">0</span><span class="l">violations</span>', doc)

    def test_counts_match_the_findings(self):
        audit = audit_payload(findings={"fragment": [
            {"line": "L%d" % i, "net": "N", "at_mm": [i, 0]} for i in range(3)],
            "off_center": [{"line": "L9", "net": "N", "at_mm": [0, 0], "penetration_mm": 0.1}]})
        doc = self.render(audit, electrical_payload())
        self.assertIn('<span class="n">3</span><span class="l">violations</span>', doc)
        self.assertIn('<span class="n">1</span><span class="l">advisories</span>', doc)

    def test_every_finding_has_a_where_and_an_action(self):
        """The contract from references/06: a finding without either is not actionable."""
        audit = audit_payload(findings={"fragment": [
            {"line": "L1", "net": "GND", "at_mm": [1.5, 2.5], "length_mm": 0.1}]})
        doc = self.render(audit, None)
        self.assertIn('class="where"', doc)
        self.assertIn('class="action"', doc)
        self.assertIn("GND", doc)

    def test_no_weighted_score_is_computed(self):
        """A single number would measure board density and call it quality; references/06
        explains why the report refuses to produce one."""
        doc = self.render(audit_payload(), electrical_payload())
        self.assertIn("no weighted score", doc)
        self.assertNotIn("quality score", doc.lower())
        self.assertNotIn("grade", doc.lower())


class TestCli(unittest.TestCase):
    def test_missing_both_inputs_is_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = report_html.main(["--out", str(Path(tmp) / "r.html")])
        self.assertEqual(code, 2)

    def test_missing_file_is_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = report_html.main([
                "--audit", str(Path(tmp) / "nope.json"),
                "--out", str(Path(tmp) / "r.html")])
        self.assertEqual(code, 2)

    def test_bad_json_is_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            code = report_html.main(["--audit", str(bad), "--out", str(Path(tmp) / "r.html")])
        self.assertEqual(code, 2)

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = Path(tmp) / "a.json"
            audit.write_text(json.dumps(audit_payload()), encoding="utf-8")
            out = Path(tmp) / "r.html"
            code = report_html.main(["--audit", str(audit), "--out", str(out)])
            self.assertEqual(code, 0)
            self.assertTrue(out.exists())
            self.assertIn("Board review", out.read_text(encoding="utf-8"))

    def test_board_name_defaults_to_the_source_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = Path(tmp) / "a.json"
            audit.write_text(json.dumps(audit_payload(source="PCB1.epcb2")), encoding="utf-8")
            out = Path(tmp) / "r.html"
            report_html.main(["--audit", str(audit), "--out", str(out)])
            self.assertIn("PCB1.epcb2", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
