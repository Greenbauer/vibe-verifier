"""The layout record's label-off-center (actions/qae-browser/glyph-page.js) and broken-number (wrap-page.js) rules in a
real browser.

Like tests/test_qae_ui_audit.py it needs the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry
point (the catalog's `qae-browser` CI job). The screens are inline: each is a subscribed app's defect (2026-12-02) and the
same screen done right."""
import json
import os
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT

HOOK = ROOT / "actions" / "qae-browser" / "ui-audit.js"

PILL = "display:inline-flex;align-items:center;border:1px solid #4a4;border-radius:999px;font:11px sans-serif;"
TILE = "width:130px;padding:16px;border:1px solid #ccc;border-radius:12px;box-sizing:border-box;"
ROW = "display:flex;align-items:baseline;justify-content:space-between;gap:8px;"
VALUE = "font:600 26px sans-serif;line-height:1.1;"
SPARK = '<svg width=88 height=24 viewBox="0 0 88 24"><path d="M0 12 88 4" stroke=#36c fill=none /></svg>'
SCREENS = {
    # A badge with its padding on top, so its text sits 2px low; a tile whose count may break anywhere, squeezed by a
    # sparkline that will not shrink below its 88px; a Canadian dollar amount, as en-US writes it, split mid-number;
    # a badge holding its icon above its text (wrapped-label's, not judged).
    "bad": f"""<p><span style="{PILL}padding:4px 8px 0;line-height:1.4">1 fill</span></p>
<div style="{TILE}"><div style="{ROW}"><span style="{VALUE}overflow-wrap:anywhere">739</span>{SPARK}</div></div>
<div style="width:70px;font:20px sans-serif;overflow-wrap:anywhere">CA$1,234,567.00</div>
<p style="width:60px"><span style="{PILL}display:inline-block;max-width:44px;padding:2px 8px"><svg width=10 height=10></svg> 12.5%</span></p>""",
    # The same badges centered by line-height normal and even padding (a descender, "p", hangs below the line a person
    # centers, and a lowercase "open" is judged by its font's cap height, not its shorter letters); the tile's count kept whole by break-word, its sparkline wrapping under it; a 24-digit tracking number
    # breaking to fit, and an order id and a UUID that a narrow cell breaks inside their digit runs (identifiers, not quantities); a count badge (glyph-off-center's); a button with a count in its
    # corner, which overlaps its label's line by little and is not a second line (wrapped-label's count, kept as it was).
    "good": f"""<p><span style="{PILL}padding:3px 8px;line-height:normal">1 fill</span> <span style="{PILL}padding:3px 8px;line-height:normal">1 update</span> <span style="{PILL}padding:4px 10px;line-height:normal;font-size:14px">open</span> <span style="{PILL}padding:4px 10px;line-height:normal;font-size:16px">error</span></p>
<div style="{TILE}"><div style="{ROW}flex-wrap:wrap"><span style="{VALUE}overflow-wrap:break-word">739</span>{SPARK}</div></div>
<p style="width:60px;overflow-wrap:anywhere">Tracking 123456789012345678901234</p>
<p style="width:40px;word-break:break-all">INV-2026-000123 3f2b1c4d-1111-4abc-9def-0123456789ab</p>
<p><span style="{PILL}justify-content:center;width:20px;height:20px;box-sizing:border-box;background:#e55;color:#fff;border:0">6</span></p>
<p style="padding:12px"><button style="position:relative;font:14px sans-serif;padding:8px 12px;border:1px solid #888;border-radius:6px">Inbox<span style="position:absolute;top:-2px;right:-8px;font-size:10px;line-height:16px;padding:0 4px;border-radius:8px;background:#e33;color:#fff">3</span></button></p>""",
}

MEASURE = r"""
const { chromium } = require(require.resolve("playwright", { paths: [process.env.TOOLS] }));
const hook = require(process.env.HOOK);
const screens = JSON.parse(process.env.SCREENS);
(async () => {
  const browser = await chromium.launch(process.env.QAE_CHANNEL ? { channel: process.env.QAE_CHANNEL } : {});
  const out = {};
  for (const [name, html] of Object.entries(screens)) {
    for (const width of [375, 1280]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      await page.setContent(html);
      out[name + "-" + width] = (await page.evaluate(hook.script)).filter(f => ["label-off-center", "broken-number", "wrapped-label"].includes(f.rule))
        .map(f => f.rule + ": " + f.text + ": " + f.detail.replace(/\d+\.\dpx/, "Npx").replace(/\d+ lines/, "N lines")).sort();
      await page.close();
    }
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class LabelAndNumber(unittest.TestCase):
    def test_a_pill_label_off_its_middle_and_a_broken_number_are_found_and_the_same_screens_done_right_are_not(self):
        env = {**os.environ, "TOOLS": str(Path(os.environ["QAE_MCP"]).resolve().parents[3]), "HOOK": str(HOOK),
               "SCREENS": json.dumps(SCREENS)}
        run = subprocess.run(["node", "-e", MEASURE], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        measured = json.loads(run.stdout.strip().splitlines()[-1])
        expected = ['broken-number: 739: the number "739" breaks across N lines',
                    'broken-number: CA$1,234,567.00: the number "1,234,567.00" breaks across N lines',
                    "label-off-center: 1 fill: its label sits Npx low of the pill's middle",
                    'wrapped-label: 12.5%: its label "12.5%" takes N lines; a label this short belongs on one']
        self.assertEqual((measured["bad-375"], measured["bad-1280"]), (expected, expected))
        self.assertEqual((measured["good-375"], measured["good-1280"]), ([], []))


if __name__ == "__main__":
    unittest.main()
