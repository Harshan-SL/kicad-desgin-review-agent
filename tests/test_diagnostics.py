"""
Basic tests for the diagnostic engine and the AI assistant (no KiCad, no network, no API key needed).

    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import assistant  # noqa: E402
import kicad_tools  # noqa: E402
import review  # noqa: E402
import triage  # noqa: E402

KB = triage.load_kb()


def demo_analysis():
    parsed = []
    for tool, name in (("erc", "erc_sample.json"), ("drc", "drc_sample.json")):
        v, meta = triage.load_report(os.path.join(ROOT, "demo", name), tool)
        parsed.append({"tool": tool, "violations": v, "meta": meta})
    return triage.build_analysis(parsed, KB)


def violation(vtype, sev="error", desc="x", items=None):
    return {"type": vtype, "severity": sev, "description": desc,
            "items": [{"description": i, "pos": {"x": 1, "y": 2}} for i in (items or ["Item"])]}


class ParsingTests(unittest.TestCase):
    def test_demo_reports_are_parsed(self):
        a = demo_analysis()
        self.assertEqual(a["counts"], {"drc_error": 4, "drc_warning": 3, "erc_error": 4, "erc_warning": 2})
        self.assertEqual(a["stats"]["total"], 13)
        self.assertEqual(a["name"], "demo_board")

    def test_malformed_json_raises_value_error(self):
        with self.assertRaises(ValueError) as cm:
            triage.load_report_bytes(b"{ not json", "erc", "bad.json")
        self.assertIn("Invalid JSON", str(cm.exception))

    def test_non_kicad_json_is_rejected(self):
        for raw in (b"[1, 2, 3]", b'{"hello": "world"}', b'"text"', b"42"):
            with self.assertRaises(ValueError):
                triage.load_report_bytes(raw, "erc", "x.json")

    def test_missing_file_raises_oserror(self):
        with self.assertRaises(OSError):
            triage.load_report(os.path.join(ROOT, "does_not_exist.json"), "erc")

    def test_clean_reports_are_valid(self):
        v, meta, _ = triage.load_report_bytes(b'{"violations": [], "unconnected_items": []}', "drc", "clean.json")
        self.assertEqual(v, [])
        v, _, _ = triage.load_report_bytes(b'{"sheets": [{"path": "/", "violations": []}]}', "erc", "clean.json")
        self.assertEqual(v, [])
        a = triage.build_analysis([{"tool": "drc", "violations": [], "meta": meta}], KB)
        self.assertEqual(a["groups"], [])
        self.assertEqual(a["stats"]["total"], 0)

    def test_utf8_bom_is_accepted(self):
        raw = b"\xef\xbb\xbf" + json.dumps({"violations": []}).encode()
        v, _, _ = triage.load_report_bytes(raw, "drc", "bom.json")
        self.assertEqual(v, [])

    def test_extracts_components_nets_layers(self):
        data = {"violations": [violation("clearance", items=["Track [SDA] on F.Cu", "Pad 3 [GND] of U1", "Via [<no net>] on B.Cu"])]}
        v, _ = triage.parse_report(data, "drc")
        self.assertEqual(v[0]["refs"], ["U1"])
        self.assertEqual(v[0]["nets"], ["GND", "SDA"])
        self.assertEqual(v[0]["layers"], ["B.Cu", "F.Cu"])

    def test_erc_label_names_and_power_symbols(self):
        data = {"sheets": [{"path": "/", "violations": [violation("label_dangling", items=["Label 'ADC_IN'"]),
                                                       violation("power_pin_not_driven", items=["Symbol #PWR01 Pin 1 [Power input, Line]"])]}]}
        v, _ = triage.parse_report(data, "erc")
        self.assertEqual(v[0]["nets"], ["ADC_IN"])
        self.assertEqual(v[1]["refs"], ["#PWR01"])
        self.assertEqual(v[1]["nets"], [])            # bracket text in ERC items is pin info, not a net

    def test_report_text_cannot_inject_markup_through_identifiers(self):
        data = {"violations": [violation("x`![a](http://e)\n<b>", desc="d")], "source": "a`b\nc"}
        v, meta = triage.parse_report(data, "drc")
        self.assertRegex(v[0]["type"], r"^[A-Za-z0-9_.\-]+$")
        self.assertNotIn("`", meta["source"])
        self.assertNotIn("\n", meta["source"])

    def test_detect_tool(self):
        self.assertEqual(triage.detect_tool({"$schema": "https://schemas.kicad.org/erc.v1.json"}), "erc")
        self.assertEqual(triage.detect_tool({"$schema": "https://schemas.kicad.org/drc.v1.json"}), "drc")
        self.assertEqual(triage.detect_tool({"sheets": []}), "erc")
        self.assertEqual(triage.detect_tool({"violations": []}), "drc")
        self.assertIsNone(triage.detect_tool([]))


class TriageTests(unittest.TestCase):
    def test_grouping_and_ranking(self):
        a = demo_analysis()
        g = a["groups"]
        self.assertEqual(len(g), 11)
        self.assertEqual([x["priority"] for x in g], sorted([x["priority"] for x in g], reverse=True))
        self.assertEqual(g[0]["type"], "clearance")
        self.assertEqual(g[0]["count"], 2)                       # two clearance violations grouped into one entry
        short = triage.triage([triage.parse_report({"violations": [violation("silk_overlap", "warning")]}, "drc")[0][0],
                               triage.parse_report({"violations": [violation("shorting_items")]}, "drc")[0][0]], KB)
        self.assertEqual(short[0]["type"], "shorting_items")      # shorts outrank cosmetic silkscreen

    def test_lookup_exact_similar_none(self):
        e, score, how = triage.lookup(KB, "clearance", "anything")
        self.assertEqual((e["type"], score, how), ("clearance", 1.0, "exact"))
        e, score, how = triage.lookup(KB, "custom_rule", "Track width too narrow for the custom current rule")
        self.assertEqual(how, "similar")
        self.assertGreaterEqual(score, 0.25)
        e, score, how = triage.lookup(KB, "qqq_zzz", "completely unrelated gibberish")
        self.assertEqual((e, score, how), (None, 0.0, "none"))

    def test_critical_requires_error_and_exact_kb_match(self):
        a = demo_analysis()
        by = {g["id"]: g for g in a["groups"]}
        self.assertTrue(by["drc:clearance:error"]["critical"])
        self.assertFalse(by["drc:custom_rule:warning"]["critical"])    # similarity match, warning
        self.assertFalse(by["erc:label_dangling:error"]["critical"])   # error but low KB weight
        self.assertEqual(a["stats"]["critical"], 6)

    def test_unknown_type_is_reported_not_invented(self):
        v, _ = triage.parse_report({"violations": [violation("qqq_zzz", desc="gibberish")]}, "drc")
        g = triage.triage(v, KB)[0]
        self.assertEqual(g["match"], "none")
        self.assertIn("No knowledge-base entry", g["explain"])
        self.assertFalse(g["critical"])

    def test_other_severities_are_counted_separately(self):
        v, _ = triage.parse_report({"violations": [violation("clearance", "exclusion"), violation("clearance", "error")]}, "drc")
        s = triage.build_analysis([{"tool": "drc", "violations": v, "meta": {"source": "x", "kicad_version": "?"}}], KB)["stats"]
        self.assertEqual((s["error"], s["warning"], s["other"]), (1, 0, 1))

    def test_hotspots_use_only_report_data(self):
        names = {(h["kind"], h["name"]) for h in demo_analysis()["hotspots"]}
        self.assertIn(("component", "U1"), names)
        self.assertIn(("net", "ADC_IN"), names)

    def test_markdown_report(self):
        a = demo_analysis()
        md = triage.to_markdown(a["name"], a["groups"], a["counts"], a["metas"])
        self.assertIn("## Fix these first", md)
        self.assertIn("does not prove", md)
        empty = triage.to_markdown("x", [], {}, [])
        self.assertIn("does not prove", empty)
        self.assertNotIn("Nothing to fix", empty)


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.a = demo_analysis()
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("ANTHROPIC_API_KEY", None)

    def tearDown(self):
        self.env.stop()

    def test_no_key_means_knowledge_base_mode(self):
        self.assertFalse(assistant.llm_status()["enabled"])
        r = assistant.answer_question("Why is U1 pin 7 not connected?", self.a, KB)
        self.assertEqual(r["mode"], "kb")
        self.assertEqual(r["matches"][0]["group"]["type"], "pin_not_connected")
        self.assertIn("Wire the pin", r["text"])

    def test_priority_question(self):
        r = assistant.answer_question("What should I fix first?", self.a, KB, use_llm=False)
        self.assertEqual(r["matches"][0]["group"]["type"], "clearance")
        self.assertEqual(len(r["matches"]), 5)

    def test_off_topic_question_is_not_guessed(self):
        r = assistant.answer_question("What's the weather like today?", self.a, KB, use_llm=False)
        self.assertEqual(r["matches"], [])
        self.assertIn("will not guess", r["text"])

    def test_kb_entry_not_in_report_is_labelled(self):
        r = assistant.answer_question("What is courtyards_overlap?", self.a, KB, use_llm=False)
        self.assertEqual(r["matches"][0]["kind"], "kb")
        self.assertIn("not** in the current report", r["text"])

    def test_similarity_match_is_labelled_as_unknown_type(self):
        g = next(x for x in self.a["groups"] if x["type"] == "custom_rule")
        self.assertIn("custom_rule", assistant.label(g))
        self.assertTrue(any("similarity" in s for s in assistant.debug_steps(g)))

    def test_empty_report_never_claims_correctness(self):
        empty = {"groups": [], "stats": triage.overview_stats([]), "counts": {}, "metas": [], "hotspots": [], "name": "x"}
        r = assistant.answer_question("anything", empty, KB)
        self.assertIn("does not prove", r["text"])

    def test_llm_answer_is_marked_and_falls_back_on_error(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}):
            with mock.patch.object(assistant, "call_llm", return_value=("model text", None)) as m:
                r = assistant.answer_question("Why is U1 pin 7 not connected?", self.a, KB, use_llm=True)
                self.assertEqual((r["mode"], r["text"]), ("llm", "model text"))
                prompt = m.call_args[0][0]
                self.assertIn("pin_not_connected", prompt)
                self.assertNotIn("test-key", prompt)
                self.assertIsNotNone(assistant.qa_record(r))
            with mock.patch.object(assistant, "call_llm", return_value=(None, "API error 500")):
                r = assistant.answer_question("Why is U1 pin 7 not connected?", self.a, KB, use_llm=True)
                self.assertEqual(r["mode"], "kb")
                self.assertEqual(r["error"], "API error 500")
                self.assertIsNone(assistant.qa_record(r))

    def test_call_llm_without_key_does_not_touch_network(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            text, err = assistant.call_llm("hi")
        self.assertIsNone(text)
        self.assertIn("ANTHROPIC_API_KEY", err)

    def test_system_prompt_forbids_inventing_and_injection(self):
        p = assistant.SYSTEM_PROMPT.lower()
        self.assertIn("never invent", p)
        self.assertIn("untrusted", p)

    def test_exports_separate_tool_kb_and_ai(self):
        rec = {"kind": "summary", "title": "Engineering summary", "text": "AI WORDS", "model": "m", "created": "now", "error": None}
        data = json.loads(assistant.diagnostics_json(self.a, [rec]))
        self.assertEqual(data["schema"], "siliconsage.diagnostics.v1")
        self.assertEqual(len(data["tool_findings"]), 11)
        self.assertEqual(len(data["knowledge_base_guidance"]), 11)
        self.assertTrue(data["ai_generated"]["advisory"])
        self.assertEqual(data["ai_generated"]["items"][0]["text"], "AI WORDS")
        self.assertNotIn("AI WORDS", json.dumps(data["tool_findings"]) + json.dumps(data["knowledge_base_guidance"]))
        md = assistant.engineering_markdown(self.a, [rec])
        self.assertIn("AI-generated suggestions (advisory, not tool output)", md)
        self.assertIn("Cross-references", md)
        self.assertNotIn("AI-generated", assistant.engineering_markdown(self.a, []))

    def test_load_env_does_not_override_and_handles_quotes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, ".env")
            with open(p, "w") as f:
                f.write("# comment\nSS_TEST_A='quoted'\nSS_TEST_B=fromfile\n\nbroken line\n")
            with mock.patch.dict(os.environ, {"SS_TEST_B": "already"}):
                os.environ.pop("SS_TEST_A", None)
                assistant.load_env(p)
                self.assertEqual(os.environ["SS_TEST_A"], "quoted")
                self.assertEqual(os.environ["SS_TEST_B"], "already")
                os.environ.pop("SS_TEST_A", None)


class KiCadToolsTests(unittest.TestCase):
    def test_missing_cli_is_handled(self):
        with mock.patch.dict(os.environ, {"KICAD_CLI": ""}), mock.patch("shutil.which", return_value=None), \
                mock.patch.object(kicad_tools, "COMMON_WINDOWS_PATHS", []):
            self.assertIsNone(kicad_tools.find_cli())

    def test_unrunnable_cli_returns_failure_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as d:
            ok, msg = kicad_tools.run_erc(os.path.join(d, "no-such-cli"), os.path.join(d, "x.kicad_sch"), os.path.join(d, "o.json"))
            self.assertFalse(ok)
            self.assertEqual(kicad_tools.cli_version(os.path.join(d, "no-such-cli")), "unknown")

    def test_commands_are_argument_lists_not_shell_strings(self):
        with mock.patch.object(kicad_tools, "_run", return_value=(True, "ok")) as m:
            kicad_tools.run_drc("kicad-cli", "a b.kicad_pcb", "out.json", parity=True)
        cmd = m.call_args[0][0]
        self.assertIsInstance(cmd, list)
        self.assertIn("--schematic-parity", cmd)
        self.assertEqual(cmd[-1], "a b.kicad_pcb")

    def test_find_project_files(self):
        with tempfile.TemporaryDirectory() as d:
            for ext in (".kicad_pro", ".kicad_sch", ".kicad_pcb"):
                open(os.path.join(d, "board" + ext), "w").close()
            sch, pcb = review.find_project_files(d)
            self.assertTrue(sch.endswith("board.kicad_sch") and pcb.endswith("board.kicad_pcb"))
            self.assertEqual(review.find_project_files(os.path.join(d, "empty-does-not-exist")), (None, None))


if __name__ == "__main__":
    unittest.main()
