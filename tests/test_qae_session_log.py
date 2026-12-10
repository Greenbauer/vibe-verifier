"""The QAE harness's session-log hook (actions/qae-browser/session-log.js): every tool call the explorer makes is in
session-*/session.md, a call that throws included.

playwright-mcp's --save-session writes a call only when it succeeds. On a consumer's QA run of 2026-12-10 an explorer
signed out and opened an API URL in a call that left no line in the log: the site's 401 read as the page's own, its
console line was credited to the next call (a browser_snapshot), and the qae-artifacts gate failed a run whose criteria
all passed. The next attempt, on the same head, passed.

`Hook` runs the hook's node tests, which need no browser. `Live` drives the pinned playwright-mcp the way that explorer
did, against a site on a local port, with the hook and without it, and runs the gate on what each run wrote. It needs
the installed toolchain, so it runs where QAE_MCP names the playwright-mcp entry point: the catalog's `qae-browser` CI
job, after actions/qae-browser."""
import http.server
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import ROOT, gate, make_repo
from qae_browser import Explorer

HOOK = ROOT / "actions" / "qae-browser" / "session-log.js"
TOOL_CALL = re.compile(r"^### Tool call: (\S+)\s*$", re.MULTILINE)
PAGES = {"/": '<title>site</title><h1>Profile</h1><a href="/login">Sign out</a>', "/login": "<title>site</title><h1>Sign in</h1>",
         "/favicon.ico": ""}


class Site:
    """The site on a local port: its two pages (and an empty favicon), and an API that answers 401 with a JSON body, as
    that consumer's did."""

    def __init__(self, test):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                page = PAGES.get(self.path.split("?")[0])
                status, kind, body = (200, "text/html", page) if page is not None else (401, "application/json", '{"error":"Unauthorized"}')
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body.encode())))
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)


class Hook(unittest.TestCase):
    def test_both_lanes_load_the_hook_before_the_entry_point(self):
        # node runs a --require file before the module it starts, so the hook wraps the build before the server is up.
        template = (ROOT / "harnesses" / "qae" / "explore.yml").read_text()
        self.assertIn('"args":["--require","${{ steps.browser.outputs.session-log }}","${{ steps.browser.outputs.mcp }}",', template)
        action = (ROOT / "actions" / "qae-codex" / "action.yml").read_text()
        self.assertIn('args="\\"--require\\",\\"$GITHUB_ACTION_PATH/../qae-browser/session-log.js\\",\\"$MCP\\",', action)
        browser = (ROOT / "actions" / "qae-browser" / "action.yml").read_text()
        self.assertIn('echo "session-log=$GITHUB_ACTION_PATH/session-log.js" >> "$GITHUB_OUTPUT"', browser)

    def test_the_hooks_node_tests_pass(self):
        result = subprocess.run(["node", "--test", "--test-reporter=tap", str(HOOK.with_suffix(".test.js"))],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"(?m)^# pass [1-9]")


@unittest.skipUnless(os.environ.get("QAE_MCP"), "needs the installed browser toolchain: QAE_MCP names playwright-mcp's entry point")
class Live(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self, {"README.md": "x"})
        self.site = Site(self)

    def walk(self, session_log):
        """The walk of that run's explorer: a step, then one script that signs out, opens an API URL the site refuses
        signed out and then times out waiting for a page that never comes, then the next step. Returns the artifact
        directory and the tool calls its session log holds, in order."""
        work = tempfile.mkdtemp(prefix="vv-qae-session-log-")
        self.addCleanup(shutil.rmtree, work, True)
        root = os.path.join(work, "qae-artifacts")
        os.makedirs(os.path.join(root, "qae"))
        explorer = Explorer(self, root, session_log=session_log)
        explorer.call("browser_navigate", url=self.site.url + "/")
        explorer.call("browser_take_screenshot", filename="qae-artifacts/qae/AC1-step-1.png")
        script = ("async (page) => { await page.click('text=Sign out'); await page.goto('%s/api/report');"
                  " await page.waitForURL('**/dashboard', { timeout: 500 }); }" % self.site.url)
        thrown = explorer.send("tools/call", {"name": "browser_run_code_unsafe", "arguments": {"code": script}})
        self.assertTrue(thrown["result"].get("isError"), thrown)
        self.assertIn("page.waitForURL: Timeout 500ms exceeded", thrown["result"]["content"][0]["text"])
        explorer.call("browser_navigate", url=self.site.url + "/login")
        explorer.call("browser_take_screenshot", filename="qae-artifacts/qae/AC1-step-2.png")
        explorer.call("browser_close")
        explorer.close()
        Path(root, "qae", "AC1.md").write_text("- step 1: opened the profile -> saw it\n"
                                               "- step 2: signed out -> the sign-in page\n")
        log = next(Path(root).glob("session-*/session.md")).read_text()
        return root, TOOL_CALL.findall(log)

    def judge(self, root):
        return gate("qae-artifacts", self.repo, "--artifacts", root, "--site", self.site.url + "/")

    def test_a_script_that_throws_is_in_the_log_and_its_own_refusal_is_excused(self):
        root, calls = self.walk(session_log=True)
        self.assertEqual(calls, ["browser_navigate", "browser_take_screenshot", "browser_run_code_unsafe",
                                 "browser_navigate", "browser_take_screenshot", "browser_close"])
        result = self.judge(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("/api/report", result.stdout)  # the gate names the answer it excused, and why

    def test_without_the_hook_the_call_is_missing_and_the_gate_fails_the_run(self):
        # The pinned build on its own: the gap the hook closes. If this ever passes, the build logs a thrown call
        # itself, and the hook can go.
        root, calls = self.walk(session_log=False)
        self.assertEqual(calls, ["browser_navigate", "browser_take_screenshot", "browser_navigate",
                                 "browser_take_screenshot", "browser_close"])
        result = self.judge(root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("request answered 401 outside the allowlist: [GET] %s/api/report" % self.site.url, result.stdout)


if __name__ == "__main__":
    unittest.main()
