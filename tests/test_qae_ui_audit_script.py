"""The QAE explorer's own scripts put nothing on a page the layout audit measures (actions/qae-browser/script-guard.js).

On a consumer's run of 2026-12-24 an explorer sent a request from browser_evaluate and prepended a <pre> with the raw JSON
answer to the app's <main>, to have it in the step's screenshot. The line did not wrap, the harness measured the page at
375 pixels, and the ui-audit gate failed the run on a sideways scroll the site does not have.

`Guard` runs the guard's node tests. `Live` drives the pinned playwright-mcp with that explorer's calls, both hooks loaded
as the lanes load them, and runs the gate on the record: with the guard, without it (the old behavior), and on a page whose
own line is too wide. It needs the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry point: the
catalog's `qae-browser` CI job."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, gate, make_repo
from qae_browser import Explorer, Server

from _session_log import never_ran, session_calls  # noqa: E402  (gates/, which helpers puts on the path)

QAE_BROWSER = ROOT / "actions" / "qae-browser"
ANSWER = '{"error":"Quotes are made for the period under way, 12.2026(B), not for 12.2026(A), which has closed."}'
# An app's shell, whose main area scrolls: nothing in it is wider than a phone.
PAGE = ("<!doctype html><title>site</title><style>body{margin:0;font:16px sans-serif}main{height:100vh;overflow:auto;"
        "padding:16px;box-sizing:border-box}</style><main><h1>Periods</h1><p>Two periods are open.</p>%s</main>")
# That explorer's script, as it wrote it but for the address.
SCRIPT = ("async ()=>{const r=await fetch('/answer.json'); const t=await r.text(); const p=document.createElement('pre'); "
          "p.textContent=r.status+' '+t; document.querySelector('main').prepend(p); return p.textContent;}")


class Guard(unittest.TestCase):
    def test_the_guards_node_tests_pass(self):
        result = subprocess.run(["node", "--test", "--test-reporter=tap", str(QAE_BROWSER / "script-guard.test.js")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"(?m)^# pass [1-9]")


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the installed browser toolchain: QAE_MCP names playwright-mcp's entry point")
class Live(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self, {"README.md": "x"})
        self.site = Server(self, {"/": PAGE % "", "/wide": PAGE % ("<pre>400 %s</pre>" % ANSWER), "/answer.json": ANSWER})

    def walk(self, path, script, guarded=True):
        """One step of a walk: open `path`, run `script`, save the screenshot the harness then captures and measures at
        375 pixels. Returns the script call's answer, the (width, text) of each page-scroll finding, and the gate's run.
        The session-log hook is what loads the guard, so without it the build runs any script."""
        work = tempfile.mkdtemp(prefix="vv-qae-script-guard-")
        self.addCleanup(shutil.rmtree, work, True)
        root = os.path.join(work, "qae-artifacts")
        os.makedirs(os.path.join(root, "qae"))
        os.makedirs(os.path.join(work, "qae-inputs"))
        Path(work, "qae-inputs", "widths").write_text("1280\n375\n")
        explorer = Explorer(self, root, ("--init-page", os.environ.get("QAE_UI_AUDIT", str(QAE_BROWSER / "ui-audit.js"))),
                            session_log=guarded)
        explorer.call("browser_navigate", url=self.site.url + path)
        answer = explorer.send("tools/call", {"name": "browser_evaluate", "arguments": {"function": script}})["result"]
        explorer.call("browser_take_screenshot", filename="qae-artifacts/qae/AC1-step-1.png")
        explorer.call("browser_close")
        explorer.close()
        Path(root, "qae", "AC1.md").write_text("- step 1: asked for a closed period -> refused with 400\n")
        self.logged = next(result for name, _, result in session_calls(root)[0] if name == "browser_evaluate") if guarded else ""
        captured = [json.loads(line) for line in Path(root, "widths.jsonl").read_text().splitlines()]
        self.assertEqual([(line.get("width"), line.get("audit")) for line in captured], [(375, None)])  # measured, in full
        found = [json.loads(line) for line in Path(root, "ui-audit.jsonl").read_text().splitlines()]
        return (answer, [(line["width"], line["text"]) for line in found if line["rule"] == "page-scroll"],
                gate("ui-audit", self.repo, "--artifacts", root, "--site", self.site.url, "--rules", "page-scroll", "--all"))

    def test_an_answer_the_explorer_would_put_on_the_page_is_refused_and_never_measured(self):
        answer, scrolls, judged = self.walk("/", SCRIPT)
        self.assertTrue(answer.get("isError"), answer)
        self.assertIn("Not run, and nothing in it was sent", answer["content"][0]["text"])
        self.assertTrue(never_ran(self.logged), self.logged)  # as the gates read it: its script sent nothing
        self.assertEqual(scrolls, [])
        self.assertEqual(judged.returncode, 0, judged.stdout + judged.stderr)

    def test_without_the_guard_the_explorers_own_line_fails_the_site(self):
        # The pinned build on its own: the false finding the guard ends.
        answer, scrolls, judged = self.walk("/", SCRIPT, guarded=False)
        self.assertFalse(answer.get("isError"), answer)
        self.assertEqual([width for width, _ in scrolls], [375])
        self.assertIn("Quotes are made for the period under way", scrolls[0][1])
        self.assertEqual(judged.returncode, 1, judged.stdout + judged.stderr)

    def test_a_sideways_scroll_of_the_sites_own_is_still_found(self):
        # The same line, rendered by the site, after a script that returns what it read, as the refusal asks.
        returns = "async ()=>{const r=await fetch('/answer.json'); return r.status+' '+await r.text();}"
        answer, scrolls, judged = self.walk("/wide", returns)
        self.assertFalse(answer.get("isError"), answer)
        self.assertIn("Quotes are made for the period under way", answer["content"][0]["text"])
        self.assertEqual([width for width, _ in scrolls], [375])
        self.assertEqual(judged.returncode, 1, judged.stdout + judged.stderr)
        self.assertIn("page-scroll", judged.stdout)


if __name__ == "__main__":
    unittest.main()
