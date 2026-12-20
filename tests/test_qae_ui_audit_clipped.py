"""The layout record's clipped-text rule (actions/qae-browser/text-page.js) on text a box around it cuts off, in a real browser.

Like tests/test_qae_ui_audit.py it needs the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry
point (the catalog's `qae-browser` CI job). A subscribed app's port picker (2026-12-17) opened a list as wide as its field
under it, each option a full-width button that does not wrap, so "Shanghai Pudong International Airport" ran out of its
button and the list, which scrolls, cut it to "Shanghai Pudong Int". clipped-text judged only text its own box cuts off,
and the button's box cut nothing, so every layout gate passed. The screens are inline: that picker as it shipped, and
text a box around it cuts off or that wraps, ends in an ellipsis, fits, or scrolls by design."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

HOOK = ROOT / "actions" / "qae-browser" / "ui-audit.js"

# The subscribed app's picker: its button and list styles (a 13px button that does not wrap, stretched to the list's width;
# a list placed under the field, as wide as it, that scrolls), in a 200px form column.
PICKER_STYLE = """<style>
body{font-family:sans-serif}
.btn{display:inline-flex;align-items:center;justify-content:flex-start;gap:6px;height:auto;padding:8px 12px;border:1px solid transparent;
border-radius:8px;background:transparent;font-size:13px;font-weight:500;line-height:1;white-space:nowrap;text-align:left;width:100%;box-sizing:border-box}
.panel{position:absolute;top:100%;z-index:20;margin-top:4px;max-height:120px;width:100%;overflow:auto;box-sizing:border-box;
border:1px solid #ddd;border-radius:8px;background:#fff;padding:4px}
.field{position:relative;width:200px;margin:24px}
.field input{width:100%;box-sizing:border-box}
</style>"""
PORTS = ["Shanghai", "Shanghai Pudong International Airport", "Shantou", "Shanwei", "Shangrao",
         "Shanghai Hongqiao International Airport"]


def picker(options, option_class="btn", label=lambda port: port, extra=""):
    items = "".join(f'<button role=option class="{option_class}"{extra}>{label(port)}</button>' for port in options)
    return f'<div class=field><input role=combobox aria-expanded=true value=shang><div role=listbox class=panel>{items}</div></div>'


CARD = "width:120px;overflow:hidden;border:1px solid #ccc;border-radius:8px;padding:8px;font:14px sans-serif"
CODE = "width:200px;overflow:auto;font:13px monospace"
SCREENS = {
    # The picker as it shipped: the first option scrolled into view, the last one a scroll away below. The same list
    # with each name in a span, a flex item that grows to hold it (the app's button while it shows a spinner wraps its
    # label so), the span inside its button but run out of the button, and again with the typed match highlighted in it.
    # A list whose option is as wide as its name, which runs past the list with it, and a menu whose item is inset by a
    # margin, and lists where that option has beside it only what is not on its line: a count for screen readers, a
    # highlight bar placed under it, a check mark placed over it. A menu that scrolls, its item a link that does
    # not wrap; and, outside any list, a card that hides what runs past it, whose button's label runs out of the button
    # and past the card.
    "bad": PICKER_STYLE + picker(PORTS)
    + picker(["Ningbo-Zhoushan Port Authority Terminal"], label=lambda port: f"<span>{port}</span>")
    + picker(["Qingdao Liuting International Airport"], label=lambda port: "<span>Qingdao <mark>Liu</mark>ting International Airport</span>")
    + '<div role=listbox style="width:160px;overflow:auto;margin:24px;font:13px sans-serif">'
      '<div role=option style="width:max-content;white-space:nowrap">Xiamen Gaoqi International Airport</div></div>'
    + '<div role=menu style="width:160px;overflow:hidden;margin:24px;padding:4px;font:13px sans-serif">'
      '<div role=menuitem style="width:max-content;white-space:nowrap;margin:0 4px;padding:4px 8px">Duplicate this purchase order</div></div>'
    + "".join(f'<div role=listbox style="position:relative;width:160px;overflow:auto;margin:24px;font:13px sans-serif">{beside}'
              f'<div role=option style="width:max-content;white-space:nowrap;padding:4px 8px">{port}</div>'
              "<div role=option style=\"padding:4px 8px\">Xi'an</div></div>" for beside, port in [
        ('<span style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">3 results</span>',
         "Guangzhou Baiyun International Airport"),
        ('<div style="position:absolute;left:0;right:0;top:0;height:24px;background:#eef;z-index:-1"></div>',
         "Shenzhen Baoan International Airport"),
        ('<span style="position:absolute;right:4px;top:8px;width:12px;height:12px;background:#000"></span>',
         "Chongqing Jiangbei International Airport")])
    + '<div role=menu style="width:140px;overflow:auto;margin:24px;font:14px sans-serif">'
      '<a role=menuitem href="#" style="display:block;white-space:nowrap">Export as spreadsheet (CSV)</a></div>'
    + f'<div style="{CARD}"><button style="width:100%;white-space:nowrap;font:inherit">Request a freight quote now</button></div>',
    # The same picker with its options wrapping; with each name in a box that ends it with an ellipsis and a title that
    # holds it whole; and with a list as wide as its longest option. A code block whose lines scroll sideways by design,
    # outside any list; a carousel that hides its next card, which peeks in whole with its text inside it; a heading a
    # box folds away to no height; an option wider than its list but fitting inside its own button; and a carousel
    # whose track holds its cards side by side, the next card peeking in with its one-line title, which the card holds;
    # a strip of date chips, each a choice, that scrolls sideways with the next chip peeking in, and the strip again with
    # each chip placed at its own spot (a strip that draws only the chips in view); and the carousel again
    # with each card's price set to the card's right edge, aligned there and in a flex row's end, beside a phrase
    # hidden by display:none and a hidden field (neither drawn, so neither fills the row).
    "good": PICKER_STYLE
    + picker(PORTS, extra=' style="white-space:normal"')
    + picker(PORTS, label=lambda port: f'<span title="{port}" style="display:block;overflow:hidden;text-overflow:ellipsis">{port}</span>')
    + picker(PORTS).replace("class=panel>", 'class=panel style="width:max-content;min-width:100%">')
    + f'<pre style="{CODE}"><div>const ports = await fetchPorts({{ country: "CN", query: "shang" }});</div></pre>'
    + '<div style="display:flex;gap:8px;width:300px;overflow:hidden;font:14px sans-serif">'
    + "".join(f'<div style="flex:0 0 140px;border:1px solid #ccc;padding:8px">Lane {i}: Shanghai to Long Beach</div>' for i in range(3))
    + "</div>"
    + '<div style="height:0;overflow:hidden"><h3 style="white-space:nowrap;width:40px">Folded away by its section</h3></div>'
    + '<div role=listbox style="width:160px;overflow:auto;font:13px sans-serif"><div role=option style="width:200px">Ningbo-Zhoushan Port Terminal</div></div>'
    + '<div role=listbox style="display:flex;gap:6px;width:330px;overflow-x:auto;font:14px sans-serif">'
    + "".join(f'<div role=option style="flex:none;white-space:nowrap;padding:4px 10px;border:1px solid #ccc">{day} {d} Dec</div>'
              for d, day in zip(range(22, 29), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])) + "</div>"
    + '<div role=listbox style="position:relative;height:30px;width:330px;overflow-x:auto;font:14px sans-serif">'
    + "".join(f'<div role=option style="position:absolute;left:{i * 92}px;white-space:nowrap;padding:4px 10px;border:1px solid #ccc">'
              f'{day} {d} Dec</div>' for i, (d, day) in enumerate(zip(range(22, 29), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])))
    + "</div>"
    + '<div style="width:300px;overflow:hidden;font:14px sans-serif"><div style="display:flex">'
    + "".join(f'<div style="flex:0 0 70%;padding:8px;box-sizing:border-box"><h4 style="white-space:nowrap;margin:0">Lane {i}</h4>'
              f'<p style="margin:0">Shanghai to Long Beach</p></div>' for i in range(3)) + "</div></div>"
    + '<div style="width:300px;overflow:hidden;font:14px sans-serif"><div style="display:flex">'
    + "".join('<div style="flex:0 0 70%;padding:8px;box-sizing:border-box"><p style="margin:0;text-align:right">From $1,200</p>'
              '<div style="display:flex;justify-content:flex-end;white-space:nowrap"><input type=hidden value=1><span>From $1,200 per container</span>'
              '<span style="display:none">, door to door</span></div></div>'
              for _ in range(3)) + "</div></div>",
}

# The picker in a real page, its list shown only once something is typed in the field, as the subscribed app's opens.
LIVE = PICKER_STYLE + """<div class=field><input role=combobox aria-label="Origin port" aria-expanded=false>
<div role=listbox class=panel hidden></div></div>
<script>
const field = document.querySelector("input"), list = document.querySelector("[role=listbox]");
const ports = """ + json.dumps(PORTS) + """;
field.addEventListener("input", () => {
  const typed = field.value.trim().toLowerCase();
  list.replaceChildren(...ports.filter(port => typed && port.toLowerCase().includes(typed)).map(port => {
    const option = document.createElement("button");
    option.className = "btn";
    option.setAttribute("role", "option");
    option.textContent = port;
    return option;
  }));
  list.hidden = !list.children.length;
  field.setAttribute("aria-expanded", String(!list.hidden));
});
</script>"""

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
      out[name + "-" + width] = (await page.evaluate(hook.script)).filter(f => f.rule === "clipped-text").map(f => f.text).sort();
      await page.close();
    }
  }
  // The hook in a real page: closed, the list is not there to measure; typing opens it, and the hook measures it open.
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  process.argv = ["node", "cli.js", "--output-dir", process.env.OUT];
  await hook.default({ page });
  // Loaded as a page, not set as content, so the hook's init scripts (its typing watch) run in it.
  const file = require("path").join(process.env.OUT, "picker.html");
  require("fs").writeFileSync(file, process.env.LIVE);
  await page.goto("file://" + file);
  await page.waitForTimeout(1500);
  const recorded = require("path").join(process.env.OUT, "ui-audit.jsonl");
  const lines = () => require("fs").readFileSync(recorded, "utf8").split("\n").filter(Boolean).map(JSON.parse);
  out.closed = lines().filter(f => f.rule === "clipped-text").length;
  await page.fill('[aria-label="Origin port"]', "shang");
  for (let waited = 0; waited < 5000 && !lines().some(f => f.rule === "clipped-text"); waited += 100) await page.waitForTimeout(100);
  out.typed = lines().filter(f => f.rule === "clipped-text").map(f => [f.text, f.width]).sort();
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class ClippedText(unittest.TestCase):
    def test_an_open_lists_option_a_box_around_it_cuts_off_is_found_and_one_that_wraps_ends_in_an_ellipsis_or_fits_is_not(self):
        env = {**os.environ, "TOOLS": str(Path(os.environ["QAE_MCP"]).resolve().parents[3]), "HOOK": str(HOOK),
               "SCREENS": json.dumps(SCREENS), "LIVE": LIVE, "OUT": tempfile.mkdtemp(prefix="vv-ui-audit-clipped-")}
        run = subprocess.run(["node", "-e", MEASURE], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        measured = json.loads(run.stdout.strip().splitlines()[-1])
        # The two long airport names, the second a scroll away below the list's foot; the names in a span; the menu's item;
        # the card's button; the option as wide as its name; the inset menu item; the options beside what is not on their line.
        expected = ["Chongqing Jiangbei International Airport", "Duplicate this purchase order", "Export as spreadsheet (CSV)",
                    "Guangzhou Baiyun International Airport", "Ningbo-Zhoushan Port Authority Terminal", "Qingdao Liuting International Airport",
                    "Request a freight quote now", "Shanghai Hongqiao International Airport", "Shanghai Pudong International Airport",
                    "Shenzhen Baoan International Airport", "Xiamen Gaoqi International Airport"]
        self.assertEqual((measured["bad-375"], measured["bad-1280"]), (expected, expected))
        self.assertEqual((measured["good-375"], measured["good-1280"]), ([], []))
        # Typed into, the picker opens its list, and the hook's measure 0.6 seconds after the typing stops records it.
        self.assertEqual(measured["closed"], 0)
        self.assertEqual(measured["typed"], [["Shanghai Hongqiao International Airport", 1280],
                                             ["Shanghai Pudong International Airport", 1280]])


if __name__ == "__main__":
    unittest.main()
