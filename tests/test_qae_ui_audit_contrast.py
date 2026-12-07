"""The layout record's low-contrast rule (actions/qae-browser/contrast.js) in a real browser, light and dark.

Like tests/test_qae_ui_audit.py it needs the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry
point (the catalog's `qae-browser` CI job). The screens are a subscribed app's live tracking status band as it shipped
(2026-12-07): fine in light mode, and in dark mode pale chips whose see-through fills let the band's lime through, read
at 1.29:1 and 1.82:1, which the explorer, walking in light, never measured. Then the same band with opaque dark fills,
and a label faint in both themes."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from helpers import ROOT
from test_qae_console_pages import Explorer, Server

QAE_BROWSER = ROOT / "actions" / "qae-browser"

# The band's tokens, light first; a site that follows the system's setting switches them in dark mode.
BAND = """<!doctype html><html><head><style>
:root{--accent:#042a27;--accent-ink:#fafaf7;--warn-bg:#fcecd0;--warn-text:#8f5e0e;--error:#b60000;--error-bg:#fcdede;--surface:#fff}
@media (prefers-color-scheme: dark){:root{--accent:#edfb70;--accent-ink:#042a27;--surface:#14181a;--warn-text:#fdc975;--error:#ff8a82;
  --warn-bg:%(warn)s;--error-bg:%(error)s}}
body{margin:0;font-family:sans-serif;background:var(--surface)}
.band{background:var(--accent);color:var(--accent-ink);padding:16px}
.chip{display:inline-block;font-size:10.5px;padding:2px 6px;border-radius:999px}
.warn{background:var(--warn-bg);color:var(--warn-text)}.error{background:var(--error-bg);color:var(--error)}
</style></head><body><main><div class=band><p>Arriving Houston Dec 14</p>
<span class="chip error">Port ETA +33 days</span> <span class="chip warn">Short buffer</span></div>%(extra)s</main></body></html>"""
SHIPPED = BAND % {"warn": "rgb(253 201 117 / .14)", "error": "rgb(255 138 130 / .14)", "extra": ""}
FIXED = BAND % {"warn": "color-mix(in srgb, #fdc975 14%, #14181a)", "error": "color-mix(in srgb, #ff8a82 14%, #14181a)", "extra": ""}
# A grey label on a beige card, the same in both themes; and a disabled button's grey, which WCAG exempts.
FAINT = BAND % {"warn": "#2a2c22", "error": "#2c2122",
                "extra": '<div style="background:#f4f2ea;padding:8px"><p style="color:#6b7370;font-size:10.5px;margin:0">PORT ETA</p>'
                         '<button disabled style="color:#c8c8c8;background:#fff;border:0">Save</button></div>'}

MEASURE = r"""
const { chromium } = require(require.resolve("playwright", { paths: [process.env.TOOLS] }));
const contrast = require(process.env.CONTRAST);
contrast.useToolchain(process.env.TOOLS);
const files = JSON.parse(process.env.FILES);
(async () => {
  const browser = await chromium.launch(process.env.QAE_CHANNEL ? { channel: process.env.QAE_CHANNEL } : {});
  const out = {};
  for (const [name, file] of Object.entries(files)) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    await page.goto("file://" + file);
    const lines = [], written = new Set();
    await contrast.recordContrast(page, line => lines.push(line), written);
    await contrast.recordContrast(page, line => lines.push(line), written);
    await contrast.recordDark(page, line => lines.push(line), written, new Set());
    out[name] = lines.map(line => [line.theme || "tab", line.text, line.detail]);
    await context.close();
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class LowContrast(unittest.TestCase):
    def setUp(self):
        self.tools = str(Path(os.environ["QAE_MCP"]).resolve().parents[3])
        self.dir = Path(tempfile.mkdtemp())
        self.files = {}
        for name, html in {"shipped": SHIPPED, "fixed": FIXED, "faint": FAINT}.items():
            (self.dir / (name + ".html")).write_text(html)
            self.files[name] = str(self.dir / (name + ".html"))

    def test_the_shipped_band_fails_only_in_dark_mode_and_the_fixed_band_passes(self):
        env = {**os.environ, "TOOLS": self.tools, "CONTRAST": str(QAE_BROWSER / "contrast.js"), "FILES": json.dumps(self.files)}
        run = subprocess.run(["node", "-e", MEASURE], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        measured = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertEqual(measured["shipped"], [
            ["dark", "Port ETA +33 days", "dark mode: 1.82:1, #ff8a82 text on #f0eb73; needs 4.5:1"],
            ["dark", "Short buffer", "dark mode: 1.29:1, #fdc975 text on #eff471; needs 4.5:1"],
        ])
        self.assertEqual(measured["fixed"], [])
        # Faint in both themes: measured in the tab, once, and not again by the dark window; the disabled button is exempt.
        self.assertEqual(measured["faint"], [["tab", "PORT ETA", "4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1"]])

    def test_the_shell_form_measures_both_themes(self):
        run = subprocess.run(["node", str(QAE_BROWSER / "ui-audit.js"), "--width", "1280", "file://" + self.files["shipped"],
                              "file://" + self.files["faint"]], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("@1280px low-contrast: Short buffer: dark mode: 1.29:1, #fdc975 text on #eff471; needs 4.5:1", run.stdout)
        self.assertIn("@1280px low-contrast: PORT ETA: 4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1", run.stdout)   # light


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class InTheExplorersBrowser(unittest.TestCase):
    def test_the_hook_in_playwright_mcp_loads_axe_core_and_records_the_bands_dark_mode_chips(self):
        # The hook finds axe-core from the playwright-mcp process the explorer runs, as the explore job starts it.
        work = tempfile.mkdtemp(prefix="vv-qae-contrast-")
        self.addCleanup(shutil.rmtree, work, True)
        root = os.path.join(work, "qae-artifacts")
        os.makedirs(os.path.join(root, "qae"))
        site = Server(self, {"/band": SHIPPED, "/faint": FAINT})
        explorer = Explorer(self, root, ("--init-page", os.environ.get("QAE_UI_AUDIT", str(QAE_BROWSER / "ui-audit.js"))))
        record, lines = Path(root, "ui-audit.jsonl"), []
        for path, count in (("/band", 2), ("/faint", 3)):
            explorer.call("browser_navigate", url=site.url + path)
            for _ in range(100):
                lines = [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []
                if len([line for line in lines if line["rule"] == "low-contrast"]) == count:
                    break
                time.sleep(0.2)
        explorer.call("browser_close")
        explorer.close()
        # The band's chips from the dark window; the faint label from the explorer's own tab, in light.
        self.assertEqual(sorted((line["page"], line["text"], line.get("theme")) for line in lines if line["rule"] == "low-contrast"),
                         [(site.url + "/band", "Port ETA +33 days", "dark"), (site.url + "/band", "Short buffer", "dark"),
                          (site.url + "/faint", "PORT ETA", None)])


if __name__ == "__main__":
    unittest.main()
