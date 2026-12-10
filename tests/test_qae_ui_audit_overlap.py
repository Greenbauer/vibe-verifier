"""The layout record's text-overlap rule (actions/qae-browser/overlap-page.js) in a real browser.

Like tests/test_qae_ui_audit.py it needs the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry
point (the catalog's `qae-browser` CI job). The screens are inline: a subscribed app's phone bar (2026-12-07), whose
labels ran into each other ("DashboardShipmentsTransactions"), other text that spills over its neighbour's, and screens
where text boxes meet by design or the text under another box is not seen. A subscribed app's shipment page (2026-12-10)
gave the stop cards of a closed `<details>` no finding a person could see: the browser lays a closed card's table out on
request where the next note is, and draws none of it."""
import json
import os
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT

HOOK = ROOT / "actions" / "qae-browser" / "ui-audit.js"

# The subscribed app's bottom bar: a fixed card of equal grid columns, each an icon above an 11px label that cannot wrap.
BAR = ("position:fixed;left:12px;bottom:10px;width:152px;box-sizing:border-box;display:grid;"
       "grid-template-columns:repeat(3,minmax(0,1fr));gap:3px;padding:4px;border:1px solid #ddd;border-radius:16px;background:#fff")
ITEM = "display:flex;min-width:0;flex-direction:column;align-items:center;gap:3px;font:600 11px sans-serif;line-height:1;color:#555;text-decoration:none"
ICON = "<svg width=20 height=20 viewBox='0 0 20 20'><rect x=3 y=3 width=14 height=14 fill=none stroke=#555 /></svg>"
FIT = "max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"


def bar(labels, label_style=""):
    items = "".join(f'<a href="#" style="{ITEM}">{ICON}<span style="{label_style}">{label}</span></a>' for label in labels)
    return f'<nav style="{BAR}">{items}</nav>'


# The subscribed app's bar as it shipped: six columns across a phone, 12px in from each side.
PHONE_BAR = """<style>
.bar{position:fixed;inset-inline:12px;bottom:10px;display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:3px;
min-height:70px;padding:4px;border:1px solid #e5e5e5;border-radius:16px;background:#fff;font-family:sans-serif}
.item{display:flex;min-width:0;flex-direction:column;align-items:center;justify-content:center;gap:3px;color:#666;
font-size:11px;font-weight:600;line-height:1;text-align:center;text-decoration:none}
.item svg{width:20px;height:20px;flex-shrink:0}
</style><main><p>Columns: 7 hidden</p></main><nav class=bar>""" + "".join(
    f'<a class=item href="#"><svg></svg><span>{label}</span></a>' for label in ["Dashboard", "Shipments", "Transactions", "Files", "Alerts"]
) + '<details style="min-width:0"><summary class=item><svg></svg><span>More</span></summary></details></nav>'
ROW = "display:flex;width:200px;font:14px sans-serif"
ORDERS = "".join(f"<div>Order 10{i:02}: freight from Shanghai to Long Beach</div>" for i in range(20))
BARE = "padding:0;border:0;background:none;font:inherit"   # a sheet's footer button, on the rows' 20px lines
FACE = "grid-area:1/1;backface-visibility:hidden;background:#fff"   # one face of a flip card
PLACED = "position:absolute;top:0;left:0;display:flex;width:200px"   # a box of two labels, placed
# Styles that make a plain box hold the boxes placed in it (Tailwind 4's translate-*, scale-* and backdrop-blur among them).
HOLDS = ["translate:0 -2px", "scale:1.02", "backdrop-filter:blur(4px)", "filter:blur(0)", "perspective:600px",
         "transform-style:preserve-3d", "content-visibility:auto", "contain:paint", "will-change:translate"]
HEADING = "position:sticky;top:0;background:#eee"
CONTACTS = ('<ul id=contacts style="height:100px;overflow:auto;margin:0;padding:0;list-style:none;font:14px/20px sans-serif">'
            + "".join(f'<li style="{HEADING}">{letter}</li>' + "".join(f"<li>{letter}{name}</li>" for name in ["dams", "llen", "rnold"])
                      for letter in "ABCD")
            + "</ul><script>contacts.scrollTop = 1e6</script>")


# The subscribed app's stop card: a closed <details> (its table and its detail list are laid out, on request, where the
# notes after it are, and drawn nowhere), and the same card held open at its summary's height, so they spill over the
# notes for real.
def stop(open_attribute):
    return (f'<section style="font:14px/20px sans-serif"><details{open_attribute} style="height:20px"><summary>Stop 2: Long Beach</summary>'
            '<table style="border-collapse:collapse"><tr><td style="padding:0">Vessel</td><td style="padding:0">Ever Given</td></tr></table>'
            '<dl style="margin:0"><dt>Container</dt><dd style="margin:0">MSCU1234567</dd></dl></details>'
            '<p style="margin:0">Departure +21 days: arrives at the port</p><p style="margin:0">Customs cleared on arrival</p></section>')

SCREENS = {
    "phone-bar": PHONE_BAR,
    "stop-open": stop(" open"),
    "stop-closed": stop(""),
    # The bar's long labels spill out of their columns onto each other; a cell's unbreakable text runs over the next
    # cell's, and a sticky header cell's over the next one in its row; a label in a positioned (relative) flex item runs
    # over the next item's, and so does one in a section cut by a clip path, one under a 3D layer hint, and the back
    # face of a turned flip card (its front, turned away, is not measured); labels in an absolutely placed box that a
    # smaller box clips, which is not positioned and so does not clip it (also with a plain box between them), and
    # labels in a fixed box in a clipping, positioned one; and a label in a wrapper with no box of its own
    # (display:contents), drawn by the box around it.
    "bad": f"""{bar(["Shipments", "Transactions", "Accounting"])}
<div style="{ROW}"><div style="width:60px;white-space:nowrap"><span style="display:contents">Vessel name</span></div><div style="width:60px">Due</div></div>
<table style="table-layout:fixed;width:200px;border-collapse:collapse;font:14px sans-serif"><tr>
<td style="width:60px;padding:0;white-space:nowrap">Origin inland freight</td><td style="padding:0">Blocked</td></tr></table>
<div style="display:flex;width:200px;font:14px sans-serif"><div style="position:relative;width:60px;white-space:nowrap">Quote request</div>
<div style="position:relative;width:60px">Lanes</div></div>
<table style="table-layout:fixed;width:160px;border-collapse:collapse;font:14px sans-serif"><thead><tr>
<th style="position:sticky;top:0;width:60px;padding:0;white-space:nowrap;text-align:left">Destination port</th>
<th style="position:sticky;top:0;padding:0;text-align:left">Status</th></tr></thead></table>
<section style="clip-path:polygon(0 0,100% 0,100% 100%,0 100%)"><div style="{ROW}"><div style="width:60px;white-space:nowrap">Carrier invoice</div>
<div style="width:60px">Paid</div></div></section>
<div style="transform:perspective(500px) translateZ(0)"><div style="{ROW}"><div style="width:60px;white-space:nowrap">Booking number</div>
<div style="width:60px">Draft</div></div></div>
<div style="{ROW}"><div style="width:120px"><div style="display:grid;transform-style:preserve-3d;transform:rotateY(180deg)">
<div style="{FACE}">Front: Ocean</div><div style="{FACE};transform:rotateY(180deg)">Back: Rates</div></div></div>
<div style="margin-left:-120px;white-space:nowrap">Quoted to the buyer</div></div>
<div style="position:relative;height:40px;font:14px sans-serif"><div style="overflow:hidden;width:20px;height:20px">
<div style="{PLACED}"><span style="width:60px;white-space:nowrap">Pickup window</span><span style="width:60px">Late</span></div></div></div>
<div style="position:relative;height:40px;font:14px sans-serif"><div style="overflow:hidden;width:20px;height:20px"><div>
<div style="{PLACED}"><span style="width:60px;white-space:nowrap">Gate-in window</span><span style="width:60px">Open</span></div></div></div></div>
<div style="position:relative;overflow:hidden;width:20px;height:20px;font:14px sans-serif">
<div style="{PLACED};position:fixed;top:300px"><span style="width:60px;white-space:nowrap">Customs hold</span><span style="width:60px">Clear</span></div></div>""",
    # The same bar with labels cut to an ellipsis; a fixed header and an open menu, each filled, over the page's text;
    # two lines of a heading set tighter than its font; an answer folded away to no height above the next question;
    # a label stacked on its hidden, transparent and faded copies (kept to hold the button's width); column headers
    # turned 45 degrees, whose boxes overlap and whose letters do not; text and a count badge in a button's corner; a
    # sheet that scrolls in a placed box, its sticky header and footer over the orders under them; an icon font's
    # ligature, wider than its 24px box until the font loads, beside its button's label; two flip cards, each face's
    # text over the other's, one showing its front and one turned to show its back; a flat list's sticky headings,
    # scrolled to its end so they pile up at its top; labels that collide in an absolutely placed box, cut away by the
    # positioned box that clips it, in a placed and a fixed box cut away by a card lifted with a transform, and in a
    # placed box cut away by each other style that makes a plain box hold it.
    "good": f"""{bar(["Shipments", "Transactions", "Accounting"], FIT)}
<header style="position:fixed;top:0;left:0;right:0;height:48px;padding:16px 8px;box-sizing:border-box;background:#fff;font:14px sans-serif">Shipments header</header>
<p style="font:14px sans-serif;margin:16px 8px">Text the header covers</p>
<div style="position:relative;font:14px sans-serif;margin-top:60px"><div style="position:absolute;top:0;left:0;background:#fff;border:1px solid #ccc">Menu item one</div>
<p style="margin:0">Paragraph under the open menu</p></div>
<h2 style="width:140px;font:20px sans-serif;line-height:0.9">One two <a href="#">three four five</a> six</h2>
<div style="height:0;overflow:hidden"><p style="font:14px sans-serif">The folded answer</p></div><p style="font:14px sans-serif">The next question</p>
<button style="display:inline-grid;font:14px sans-serif"><span style="grid-area:1/1;visibility:hidden;font-weight:700">Saving</span>
<span style="grid-area:1/1;color:transparent" aria-hidden="true">Saving changes</span><span style="grid-area:1/1;opacity:0">Saved</span><span style="grid-area:1/1">Saving</span></button>
<div style="display:flex;margin:60px 0;font:12px sans-serif"><div style="width:20px;transform:rotate(-45deg);white-space:nowrap">Origin inland</div>
<div style="width:20px;transform:rotate(-45deg);white-space:nowrap">Destination port</div></div>
<p style="font:14px sans-serif">Total<b>:</b> <a href="#">12</a> items</p>
<p style="padding:12px"><button style="position:relative;font:14px sans-serif;padding:8px 12px;border:1px solid #888;border-radius:6px">Inbox<span style="position:absolute;top:-2px;right:-8px;font-size:10px;line-height:16px;padding:0 4px;border-radius:8px;background:#e33;color:#fff">3</span></button></p>
<div style="position:relative;height:200px;font:14px/20px sans-serif"><div style="position:absolute;inset:0;overflow:auto">
<h2 style="position:sticky;top:0;margin:0;font:inherit;background:#fff">Orders</h2>{ORDERS}
<footer style="position:sticky;bottom:0;display:flex;justify-content:flex-end;gap:8px;background:#fff"><button style="{BARE}">Cancel</button><button style="{BARE}">Apply filters</button></footer></div></div>
<button style="display:flex;align-items:center;gap:4px;font:14px sans-serif"><span class="material-icons" style="display:inline-block;width:24px;white-space:nowrap">arrow_forward</span><span>Next</span></button>
<div style="display:flex;gap:16px;font:14px sans-serif">""" + "".join(
        f'<div style="perspective:600px"><div style="display:grid;transform-style:preserve-3d;transform:{turn}">'
        f'<div style="{FACE}">Front: Ocean freight</div><div style="{FACE};transform:rotateY(180deg)">Back: Rates from $1,200</div></div></div>'
        for turn in ["none", "rotateY(180deg)"]) + "</div>" + CONTACTS + f"""
<div style="position:relative;overflow:hidden;width:20px;height:20px;font:14px sans-serif">
<div style="{PLACED}"><span style="width:60px;white-space:nowrap">Dropoff window</span><span style="width:60px">Early</span></div></div>
<div style="transform:translateY(-2px);overflow:hidden;width:20px;height:20px;font:14px sans-serif">
<div style="{PLACED}"><span style="width:60px;white-space:nowrap">Release window</span><span style="width:60px">Held</span></div></div>
<div style="transform:translateY(-2px);overflow:hidden;width:20px;height:20px;font:14px sans-serif">
<div style="{PLACED};position:fixed"><span style="width:60px;white-space:nowrap">Arrival window</span><span style="width:60px">Due</span></div></div>
""" + "".join(
        f'<div style="{holds};overflow:hidden;width:20px;height:20px;font:14px sans-serif"><div style="{PLACED}">'
        f'<span style="width:60px;white-space:nowrap">Cut-off window {i}</span><span style="width:60px">Hidden {i}</span></div></div>'
        for i, holds in enumerate(HOLDS)),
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
      out[name + "-" + width] = (await page.evaluate(hook.script)).filter(f => f.rule === "text-overlap")
        .map(f => f.rule + ": " + f.text + " / " + f.other).sort();
      await page.close();
    }
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class TextOverlap(unittest.TestCase):
    def test_labels_that_run_into_each_other_are_found_and_text_that_meets_by_design_or_is_covered_is_not(self):
        env = {**os.environ, "TOOLS": str(Path(os.environ["QAE_MCP"]).resolve().parents[3]), "HOOK": str(HOOK),
               "SCREENS": json.dumps(SCREENS)}
        run = subprocess.run(["node", "-e", MEASURE], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        measured = json.loads(run.stdout.strip().splitlines()[-1])
        expected = ["text-overlap: Back: Rates / Quoted to the buyer",
                    "text-overlap: Booking number / Draft",
                    "text-overlap: Carrier invoice / Paid",
                    "text-overlap: Customs hold / Clear",
                    "text-overlap: Destination port / Status",
                    "text-overlap: Gate-in window / Open",
                    "text-overlap: Origin inland freight / Blocked",
                    "text-overlap: Pickup window / Late",
                    "text-overlap: Quote request / Lanes",
                    "text-overlap: Shipments / Transactions",
                    "text-overlap: Transactions / Accounting",
                    "text-overlap: Vessel name / Due"]
        self.assertEqual((measured["bad-375"], measured["bad-1280"]), (expected, expected))
        self.assertEqual((measured["good-375"], measured["good-1280"]), ([], []))
        # The shipped bar at the phone width QAE walks: "Transactions" over "Shipments" (which neighbours also collide
        # depends on the font's widths). At 1280 its columns hold every label.
        self.assertIn("text-overlap: Shipments / Transactions", measured["phone-bar-375"])
        self.assertEqual(measured["phone-bar-1280"], [])
        # The stop card held open spills its table and its detail list over the notes after it; closed, it shows none
        # of them, at either width.
        spilled = ["text-overlap: Container / Customs cleared on arrival",
                   "text-overlap: Ever Given / Departure +21 days: arrives at the port",
                   "text-overlap: Vessel / Departure +21 days: arrives at the port"]
        self.assertEqual((measured["stop-open-375"], measured["stop-open-1280"]), (spilled, spilled))
        self.assertEqual((measured["stop-closed-375"], measured["stop-closed-1280"]), ([], []))


if __name__ == "__main__":
    unittest.main()
