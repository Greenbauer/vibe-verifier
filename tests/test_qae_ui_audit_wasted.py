"""The layout audit's wasted-width rule (actions/qae-browser/room-page.js) and the email-audit gate (gates/email_audit.py)
in a real browser.

The rule measures tests/fixtures/email-audit/cramped.html (a subscribed app's cargo-ready digest email, its item
descriptions wrapped a word or two a line beside an empty row) and filled.html (the same lines across the row, a
ragged-right paragraph, an address, a row whose columns all wrap, a title beside a button), and the ui-audit fixtures,
at a phone's width and at 1280. The gate renders nothing itself here: the emails are the fixtures, in a pull request.
Like tests/test_qae_ui_audit.py it needs the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry
point (the catalog's `qae-browser` CI job)."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT, commit, gate, git, make_repo

HOOK = ROOT / "actions" / "qae-browser" / "ui-audit.js"
EMAILS = ROOT / "tests" / "fixtures" / "email-audit"
PAGES = ROOT / "tests" / "fixtures" / "ui-audit"

MEASURE = r"""
const { chromium } = require(require.resolve("playwright", { paths: [process.env.TOOLS] }));
const hook = require(process.env.HOOK);
(async () => {
  const browser = await chromium.launch(process.env.QAE_CHANNEL ? { channel: process.env.QAE_CHANNEL } : {});
  const out = {};
  for (const file of JSON.parse(process.env.FILES)) {
    for (const width of [375, 1280]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      await page.goto("file://" + file);
      out[file.split("/").pop() + "-" + width] = (await page.evaluate(hook.script)).filter(f => f.rule === "wasted-width")
        .map(f => f.at + ": " + f.detail).sort();
      // How many lines each item number takes: its rectangles' distinct tops.
      out[file.split("/").pop() + "-" + width + "-numbers"] = await page.evaluate(() => [...document.querySelectorAll("td[data-testid] span")]
        .map(span => new Set([...span.getClientRects()].map(r => Math.round(r.top))).size));
      await page.close();
    }
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


def tools():
    return str(Path(os.environ["QAE_MCP"]).resolve().parents[3])


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class WastedWidth(unittest.TestCase):
    def test_the_digest_rows_are_found_on_a_phone_and_filled_rows_prose_and_the_ui_fixtures_are_not(self):
        files = [str(EMAILS / "cramped.html"), str(EMAILS / "filled.html")] + [str(PAGES / name) for name in ("bad.html", "good.html")]
        env = {**os.environ, "TOOLS": tools(), "HOOK": str(HOOK), "FILES": json.dumps(files)}
        run = subprocess.run(["node", "-e", MEASURE], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        measured = json.loads(run.stdout.strip().splitlines()[-1])
        # Both digest rows, at 375: the description wraps a word or two a line in a column about 65px wide, and the item
        # number "1300-" above "100431". Beside the row whose quantity and date sit at the top, the card stands empty from
        # the second line down; beside the row that sets them in its middle, the lines above and below them still do. The
        # widths depend on the font the runner has, so they are read back and held to the rule's bars, not to pixels.
        cramped = measured.pop("cramped.html-375")
        self.assertEqual([finding.split(":", 1)[0] for finding in cramped], [
            'td > table > tbody > tr > td[data-testid="line-middle"]', 'td > table > tbody > tr > td[data-testid="line-top"]'])
        for finding in cramped:
            lines, chars, width, beside, room = map(int, re.search(
                r"wraps onto (\d+) lines of about (\d+) characters in (\d+)px, and beside (\d+) of them (\d+)px or more", finding).groups())
            self.assertTrue(lines >= 5 and chars < 15 and beside >= 2 and room >= 2 * width, finding)
        self.assertEqual(measured.pop("cramped.html-375-numbers"), [2, 2])
        # A desktop has the width to spare; the filled layout, its prose, address, full row and title, and the other
        # rules' fixtures, are clean at both widths.
        self.assertEqual({key: value for key, value in measured.items() if not key.endswith("-numbers")},
                         {key: [] for key in measured if not key.endswith("-numbers")})


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the QAE browser toolchain: QAE_MCP names playwright-mcp's entry point")
class EmailGate(unittest.TestCase):
    def test_the_digest_a_pull_request_adds_fails_on_a_phone_and_the_filled_one_passes_at_both_widths(self):
        repo = make_repo(self, {"emails/welcome.html": (EMAILS / "filled.html").read_text()})
        git(repo, "checkout", "-q", "-b", "digest")
        commit(repo, {"emails/digest.html": (EMAILS / "cramped.html").read_text()})
        result = gate("email-audit", repo, "--base-ref", "main", "--dir", "emails")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        found = [line for line in result.stdout.splitlines() if line.startswith("email-audit: ")]
        self.assertEqual(len(found), 3, result.stdout)
        self.assertIn("email-audit: wasted-width on digest.html at 375px: Swage XH MSS-SP95 A/SA234 WPB TXT Zinc Plated "
                      "1300-100431: its text wraps onto ", found[0])
        self.assertIn("email-audit: wasted-width on digest.html at 375px: Swage XXH MSS-SP95 A/SA234 WPB TXT Hot Dip", found[1])
        self.assertEqual(found[2], "email-audit: 2 finding(s), blocking")
        # Nothing else on either email, at either width, even with every finding blocking.
        Path(repo, "emails", "digest.html").unlink()
        result = gate("email-audit", repo, "--base-ref", "main", "--dir", "emails", "--all")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
