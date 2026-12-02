"""
Smoke tests that drive the real Streamlit app headlessly (streamlit.testing). No browser, KiCad or API key needed.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from streamlit.testing.v1 import AppTest
except ImportError:                                    # pragma: no cover
    AppTest = None

APP = os.path.join(ROOT, "app.py")


def read(name):
    with open(os.path.join(ROOT, "demo", name), "rb") as f:
        return f.read()


def open_page(page):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = page
    return at.run()


def uploader(at, key):
    return [u for u in at.get("file_uploader") if u.key == key][0]


def analyze(at):
    [b for b in at.button if b.label == "Analyze uploaded reports"][0].click().run()


@unittest.skipIf(AppTest is None, "streamlit.testing is not available")
class AppSmokeTests(unittest.TestCase):
    def test_demo_workflow_across_all_pages(self):
        at = open_page("Overview")
        self.assertFalse(at.exception)
        [b for b in at.button if "demo" in b.label.lower()][0].click().run()
        self.assertEqual(at.session_state["analysis"]["stats"]["total"], 13)
        self.assertEqual(len(at.get("plotly_chart")), 4)
        for page in ("Analyze Reports", "AI Debug Assistant", "Overview"):
            at.session_state["page"] = page
            at.run()
            self.assertFalse(at.exception, page)

    def test_question_flow_and_off_topic_answer(self):
        at = open_page("Overview")
        [b for b in at.button if "demo" in b.label.lower()][0].click().run()
        at.session_state["page"] = "AI Debug Assistant"
        at.run()
        [t for t in at.text_input if t.label == "Your question"][0].set_value("Why is U1 pin 7 not connected?")
        [b for b in at.button if b.label == "Ask"][0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["chat"][0]["matches"][0]["group"]["type"], "pin_not_connected")

    def test_upload_valid_pair(self):
        at = open_page("Analyze Reports")
        uploader(at, "up_erc").upload("a_erc.json", read("erc_sample.json"), "application/json")
        uploader(at, "up_drc").upload("a_drc.json", read("drc_sample.json"), "application/json")
        at.run()
        analyze(at)
        self.assertEqual(at.session_state["analysis"]["stats"]["total"], 13)

    def test_wrong_slot_is_relabelled_and_reported(self):
        at = open_page("Analyze Reports")
        uploader(at, "up_erc").upload("really_drc.json", read("drc_sample.json"), "application/json")
        at.run()
        analyze(at)
        self.assertEqual(at.session_state["analysis"]["tools"], ["drc"])
        self.assertTrue(any("analysed as DRC" in w.value for w in at.warning))

    def test_bad_uploads_show_an_error_and_load_nothing(self):
        for name, raw in (("broken.json", b"{ nope"), ("other.json", b'{"name": "package.json"}'), ("empty.json", b"")):
            at = open_page("Analyze Reports")
            uploader(at, "up_drc").upload(name, raw, "application/json")
            at.run()
            analyze(at)
            self.assertFalse(at.exception, name)
            self.assertTrue(at.error, name)
            self.assertIsNone(at.session_state["analysis"], name)

    def test_hostile_report_text_is_not_rendered_as_html(self):
        evil = (b'{"violations":[{"type":"clearance","severity":"error","description":"<img src=x onerror=alert(1)>",'
                b'"items":[{"description":"<script>alert(1)</script> Track [<b>GND</b>] of U1","pos":{"x":1,"y":2}}]}]}')
        at = open_page("Analyze Reports")
        uploader(at, "up_drc").upload("evil.json", evil, "application/json")
        at.run()
        analyze(at)
        for page in ("Overview", "Analyze Reports", "AI Debug Assistant"):
            at.session_state["page"] = page
            at.run()
        html = "".join(m.value for m in at.markdown)
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img src=x", html)

    def test_kicad_tab_without_cli_is_disabled_not_broken(self):
        os.environ.pop("KICAD_CLI", None)
        at = open_page("Analyze Reports")
        self.assertFalse(at.exception)


if __name__ == "__main__":
    unittest.main()
