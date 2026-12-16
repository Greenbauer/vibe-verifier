"""The QAE harness's width captures on a tall page, in the real playwright-mcp and chromium: the explorer's screenshot of
a long list (a desktop table and its phone cards both in the page) gets its 375 pixel capture, and the page-scroll rule,
run first and alone (actions/qae-browser/widths.js), finds its sideways scroll there. A consumer's list of 1,128 quotes
(49,447 elements, 2026-12-16) lost that capture when the layout audit outlasted the capture's 8 second budget. This page
is about a third of that size, so the audit may finish here: the audit's own limit, the in-page stop and the capture
kept when it runs out are proven by actions/qae-browser/widths.test.js and ui-audit.test.js, where a limit can be set.
Needs the installed toolchain, like tests/test_qae_widths_live.py: QAE_MCP names playwright-mcp's entry point."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import make_repo
from test_qae_console_pages import Explorer, Server
from test_qae_widths_live import UI_AUDIT

# Near that list's 1,128 rows. 5,000 (10,000 with the cards) outlasted playwright-mcp's own 5 second screenshot on the CI
# runner, before the hook ever ran.
ROWS = 1500
# A desktop table and its phone cards, ROWS each. At 375 a card's 600 pixel code line makes the page scroll sideways.
TALL = ("<title>site</title><style>.cards{display:none}@media (max-width:767px){table{display:none}.cards{display:block}}"
        ".code{display:block;width:600px}</style><main><h1>Snapshots</h1><table><tbody>"
        + "".join("<tr><td>Q-%d</td><td>Customer %d Industrial Supply</td><td>$%d.00</td><td><a href='#%d'>Open</a></td></tr>"
                  % (n, n, n, n) for n in range(ROWS))
        + "</tbody></table><ul class=cards>"
        + "".join("<li><h3>Q-%d</h3><p>Customer %d</p><span class=code>%d</span><a href='#%d'>Open</a></li>" % (n, n, n, n)
                  for n in range(ROWS))
        + "</ul></main>")


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the installed browser toolchain: QAE_MCP names playwright-mcp's entry point")
class TallPage(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self, {"README.md": "x"})
        self.work = tempfile.mkdtemp(prefix="vv-qae-widths-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.root = os.path.join(self.work, "qae-artifacts")
        os.makedirs(os.path.join(self.root, "qae"))
        os.makedirs(os.path.join(self.work, "qae-inputs"))
        Path(self.work, "qae-inputs", "widths").write_text("1280\n375\n")
        self.site = Server(self, {"/tall": TALL})
        self.explorer = Explorer(self, self.root, ("--init-page", os.environ.get("QAE_UI_AUDIT", str(UI_AUDIT))))

    def records(self, name):
        return [json.loads(line) for line in Path(self.root, name).read_text().splitlines()]

    def test_a_tall_page_keeps_its_375_capture_and_its_sideways_scroll_is_still_found(self):
        self.explorer.call("browser_navigate", url=self.site.url + "/tall")
        self.explorer.call("browser_take_screenshot", filename="qae-artifacts/qae/AC1-step-1.png")
        self.explorer.call("browser_close")
        self.explorer.close()
        captures = [entry for entry in self.records("widths.jsonl") if entry.get("width") == 375]
        self.assertEqual(len(captures), 1, self.records("widths.jsonl"))
        self.assertTrue(Path(self.root, captures[0]["file"]).is_file())
        audit = self.records("ui-audit.jsonl")
        self.assertIn(375, [entry.get("width") for entry in audit if entry.get("rule") == "page-scroll"], audit)


if __name__ == "__main__":
    unittest.main()
