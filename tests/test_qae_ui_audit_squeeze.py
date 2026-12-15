"""The layout audit's page-scroll and squeezed-column rules (actions/qae-browser/squeeze-page.js) in a real browser.

The rules measure tests/fixtures/ui-audit/squeeze.html (a subscribed app's transaction page: a `1.8fr 1fr` grid from
1280px whose left track a `max-content` table widens, so the page scrolls sideways and the Files card beside it holds a
word or two a line), squeeze-fixed.html (the same page with `minmax(0, fr)` tracks, beside a side nav, a narrow column
of a few words a line, a chip that wraps in a wide column, and a title beside its buttons), the other rules' fixtures,
and small pages of their own: a flex row whose title its toolbar squeezes, and pages wider than the window that do not
scroll (a body that hides its overflow, a box that scrolls its own, a fixed drawer), a page a strip widens beside such
a drawer, a chip that wraps in a sidebar beside a column three times its width without filling the sidebar, a column beside
one only twice as wide, and, in a narrow column, a hover tooltip at opacity 0, labels only a screen reader reads (clipped to 1px, or parked off screen, one with its words in a nested element), the content of a
closed <details> and text set visibility: hidden; a positioned card squeezed in a narrow column (found); and pages that
do scroll: a root or body set to scroll the other way, a root that scrolls under a body that hides x, and a strip beside a banner its own box clips. Like tests/test_qae_ui_audit.py it needs the
installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry point (the catalog's `qae-browser` CI job)."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT

HOOK = ROOT / "actions" / "qae-browser" / "ui-audit.js"
PAGES = ROOT / "tests" / "fixtures" / "ui-audit"
EMAILS = ROOT / "tests" / "fixtures" / "email-audit"

PAGE = "<body style='margin:0;font:14px/1.4 Arial,sans-serif'>%s</body>"
INLINE = {
    "title beside its toolbar": "<div style='display:flex;gap:16px;width:1000px'><h2 style='margin:0'>Purchase order PO-20431 "
                                "for Northfield Utility District</h2><div style='flex:none;width:860px;display:flex;gap:8px'>"
                                + "<button>Edit</button>" * 12 + "</div></div>",
    "hidden overflow": "<div style='overflow-x:hidden'><div style='width:2000px'>A banner wider than the window</div></div>"
                       "<style>body{overflow-x:hidden}</style><div style='position:absolute;left:1200px;width:600px'>Past the edge</div>",
    "box that scrolls": "<div style='overflow-x:auto'><div style='width:2000px'>A strip wider than the window, in a box that scrolls it</div></div>",
    "fixed past the edge": "<div style='position:fixed;left:1200px;width:600px'>A drawer parked past the edge</div>",
    "drawer beside a wide strip": "<div style='position:fixed;left:1200px;width:600px'>A drawer parked past the edge</div>"
                                  "<div data-testid='strip' style='width:1500px'>A strip wider than the window</div>",
    "chip in a sidebar": "<div style='display:grid;grid-template-columns:300px 900px;gap:24px'><div><div style='width:70px'>"
                         "Awaiting customer reply</div><p>The customer asked to split the order into two shipments.</p></div>"
                         "<div>The order's lines, notes and files.</div></div>",
    "root set to scroll down": "<style>html{overflow-y:scroll}</style><div data-testid='strip' style='width:1500px'>A strip wider "
                               "than the window</div>",
    "body set to scroll down": "<style>body{overflow-y:auto}</style><div data-testid='strip' style='width:1500px'>A strip wider "
                               "than the window</div>",
    "root scrolls down, body hides x": "<style>html{overflow-y:scroll}body{overflow-x:hidden;min-width:1500px}</style>"
                                       "<div data-testid='strip'>A body wider than the window</div>",
    "transparent tooltip in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><div style='position:"
                                              "relative'>Shipped<span style='position:absolute;left:0;top:20px;opacity:0'>"
                                              "No files are linked to this transaction yet.</span></div><div>Dec 15, 2026"
                                              "</div></div>",
    "clipped banner beside a wide strip": "<div style='overflow:hidden;width:300px'><div style='width:2000px'>A banner its box "
                                          "clips</div></div><div data-testid='strip' style='width:1500px'>A strip wider than "
                                          "the window</div>",
    "column beside one twice as wide": "<div style='display:grid;grid-template-columns:100px 200px'><div>No files are linked to "
                                       "this transaction yet.</div><div>The order's lines and notes.</div></div>",
    "closed details in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><details><summary>Notes"
                                         "</summary><p>No files are linked to this transaction yet.</p></details>"
                                         "<div>Dec 15, 2026</div></div>",
    "hidden text in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><div>Notes<p style="
                                      "'visibility:hidden'>No files are linked to this transaction yet.</p></div>"
                                      "<div>Dec 15, 2026</div></div>",
    "off-screen label in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><div>Shipped<span "
                                           "style='position:absolute;left:-10000px;width:1px;height:1px;overflow:hidden'>"
                                           "Sort by the date the order shipped</span></div><div>Dec 15, 2026</div></div>",
    "nested screen-reader label in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><div>Shipped"
                                                     "<span style='position:absolute;width:1px;height:1px;overflow:hidden;"
                                                     "clip:rect(0 0 0 0)'><b>Sort by the date the order shipped</b></span>"
                                                     "</div><div>Dec 15, 2026</div></div>",
    "positioned card in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><div style='position:"
                                          "relative;height:200px'><div style='position:absolute;inset:0'><p>No files are "
                                          "linked to this transaction yet.</p></div></div><div>Dec 15, 2026</div></div>",
    "screen-reader label in a narrow column": "<div style='display:grid;grid-template-columns:60px 900px'><div>Shipped<span "
                                              "style='position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)'>"
                                              "Sort by the date the order shipped</span></div><div>Dec 15, 2026</div></div>",
}

MEASURE = r"""
const { chromium } = require(require.resolve("playwright", { paths: [process.env.TOOLS] }));
const hook = require(process.env.HOOK);
const RULES = ["page-scroll", "squeezed-column"];
(async () => {
  const browser = await chromium.launch(process.env.QAE_CHANNEL ? { channel: process.env.QAE_CHANNEL } : {});
  const out = {};
  const measure = async (key, width, open) => {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await open(page);
    out[key + "-" + width] = (await page.evaluate(hook.script)).filter(f => RULES.includes(f.rule))
      .map(f => [f.rule, f.at, f.other || "", f.detail]).sort();
    await page.close();
  };
  for (const [file, widths] of JSON.parse(process.env.FILES)) {
    for (const width of widths) await measure(file.split("/").pop(), width, page => page.goto("file://" + file));
  }
  for (const [name, html] of Object.entries(JSON.parse(process.env.INLINE))) {
    await measure(name, 1280, page => page.setContent(process.env.PAGE.replace("%s", html)));
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


def tools():
    return str(Path(os.environ["QAE_MCP"]).resolve().parents[3])


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class Squeeze(unittest.TestCase):
    def test_the_transaction_page_is_found_at_desktop_widths_and_the_fixed_page_and_the_other_fixtures_are_not(self):
        # The other rules' page fixtures are desktop layouts, which a phone's window scrolls sideways, so they are measured
        # at desktop widths; the emails at a phone's and a desktop's.
        # The broken page is not measured at 1920: whether its table fits there depends on the runner's font.
        files = [[str(PAGES / "squeeze.html"), [375, 1280, 1440]], [str(PAGES / "squeeze-fixed.html"), [375, 1280, 1440, 1920]]]
        files += [[str(PAGES / name), [1280, 1920]] for name in ("bad.html", "good.html", "wide.html", "modal.html")]
        files += [[str(EMAILS / name), [375, 1280]] for name in ("cramped.html", "filled.html")]
        env = {**os.environ, "TOOLS": tools(), "HOOK": str(HOOK), "FILES": json.dumps(files), "INLINE": json.dumps(INLINE), "PAGE": PAGE}
        run = subprocess.run(["node", "-e", MEASURE], capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        measured = json.loads(run.stdout.strip().splitlines()[-1])
        # At 1280 and 1440 the grid's two tracks apply: the left one, as wide as its table, ends past the edge of the main
        # area that the shell scrolls beside its 240px nav, and the Files card beside it holds a word a line. The widths depend on the runner's font, so they are read back
        # and held to the rules' bars, not to pixels. Below 1280 the page is one column.
        left, files = 'div[data-testid="left"]', 'div[data-testid="files"]'
        for width in (1280, 1440):
            (scroll, squeezed) = measured.pop("squeeze.html-%d" % width)
            self.assertEqual(scroll[0], "page-scroll")
            self.assertTrue(scroll[1].endswith(left + ":nth-of-type(1)") and scroll[2].startswith("Files"), scroll)
            wide, box, over = map(int, re.search(r"the page's main area scrolls sideways: its content is (\d+)px wide in a (\d+)px box, (\d+)px past", scroll[3]).groups())
            self.assertEqual((box, over), (width - 240, wide - box))
            self.assertIn("and 1 more past the edge beside it", scroll[3])
            self.assertEqual(squeezed[0], "squeezed-column")
            self.assertTrue(squeezed[1].endswith(files + ":nth-of-type(2)") and squeezed[2].startswith("Items"), squeezed)
            lines, chars, column, beside = map(int, re.search(
                r"wraps onto (\d+) lines of about (\d+) characters in a (\d+)px column, beside a (\d+)px one in the same grid row", squeezed[3]).groups())
            self.assertTrue(lines >= 3 and chars < 15 and beside >= 3 * column, squeezed)
        # A title its toolbar squeezes in a flex row is the same defect.
        (title,) = measured.pop("title beside its toolbar-1280")
        self.assertEqual(title[:2], ["squeezed-column", "html > body > div > h2"])
        self.assertIn("in the same flex row", title[3])
        # The body's overflow moves to the window only when the root's is visible: here the root scrolls, so the body's
        # hidden x clips only the body's own box, and the window still scrolls sideways.
        (body,) = measured.pop("root scrolls down, body hides x-1280")
        self.assertEqual(body[0], "page-scroll")
        self.assertTrue(body[3].startswith("the page is 1500px wide in a 1280px window"), body)
        # Text in a positioned card is still the column's: only a 1px box, a label for a screen reader, is left out.
        (card,) = measured.pop("positioned card in a narrow column-1280")
        self.assertEqual(card[0], "squeezed-column")
        # A drawer parked past the edge scrolls with nothing, so the strip that widens the page is the one named.
        (strip,) = measured.pop("drawer beside a wide strip-1280")
        self.assertEqual(strip[:2], ["page-scroll", 'html > body > div[data-testid="strip"]:nth-of-type(2)'])
        self.assertTrue(strip[3].startswith("the page is 1500px wide in a 1280px window, so it scrolls 220px sideways"), strip)
        # A root or body set to scroll the other way still scrolls sideways (overflow-x computes to auto, not hidden), and
        # a banner its own box clips cannot widen the page, so the strip is named past it.
        for name in ("root set to scroll down", "body set to scroll down", "clipped banner beside a wide strip"):
            (found,) = measured.pop(name + "-1280")
            self.assertEqual(found[0], "page-scroll", name)
            self.assertIn('div[data-testid="strip"]', found[1], name)
        # The fixed page, the other rules' fixtures and the emails, and pages wider than the window that do not scroll.
        self.assertEqual(measured, {key: [] for key in measured})
