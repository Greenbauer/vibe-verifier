"""The client the QAE browser tests drive the pinned playwright-mcp with, as both lanes start it: `Server`, one origin on
a local port, and `Explorer`, a playwright-mcp process spoken to over stdio. Moved from tests/test_qae_console_pages.py,
which still hands both on."""
import http.server
import json
import os
import subprocess
import threading
import time

from helpers import ROOT

HOOK = ROOT / "actions" / "qae-browser" / "console-pages.js"
SESSION_LOG = ROOT / "actions" / "qae-browser" / "session-log.js"
NODE = ("node", "--require", str(SESSION_LOG))  # node as both lanes start playwright-mcp: the session-log hook first
LOGO = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'


class Server:
    """One origin on a local port: `pages` maps a path to the HTML it serves (a path ending .json is served as JSON), /pageviews answers an
    image no other origin may read, and /logo.svg an image a second late, never from a cache."""

    def __init__(self, test, pages=None):
        pages = pages or {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split("?")[0]
                body = LOGO if path == "/logo.svg" else pages.get(path, "").encode()
                if path == "/logo.svg":
                    time.sleep(1)
                self.send_response(200 if path in pages or path in ("/pageviews", "/favicon.ico", "/logo.svg") else 404)
                self.send_header("Content-Type", {"/pageviews": "image/png", "/logo.svg": "image/svg+xml"}.get(path, "application/json" if path.endswith(".json") else "text/html"))
                self.send_header("Cache-Control", "no-store")
                if path == "/pageviews":
                    self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.pages = pages
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)


class Explorer:
    """A playwright-mcp process started with the harness's arguments, spoken to over stdio. `more` is
    what a lane adds after them (the Codex lane's --config and its hook, tests/test_qae_secret_names.py).
    Both lanes load the session-log hook with node's --require; `session_log=False` starts the build without it."""

    def __init__(self, test, artifacts, more=(), session_log=True):
        self.calls = 0
        self.process = subprocess.Popen(
            [*(NODE if session_log else NODE[:1]), os.environ["QAE_MCP"], "--browser", "chromium", "--headless", "--isolated", "--output-dir", "qae-artifacts",
             "--save-session", "--viewport-size", "1280x800", "--init-page", os.environ.get("QAE_CONSOLE_PAGES", str(HOOK)), *more],
            cwd=os.path.dirname(artifacts), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        test.addCleanup(self.close)
        self.send("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=30)
        self.process.stdout.close()

    def send(self, method, params):
        self.calls += 1
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.calls, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        while True:
            answer = json.loads(self.process.stdout.readline())
            if answer.get("id") == self.calls:
                return answer

    def call(self, name, **arguments):
        answer = self.send("tools/call", {"name": name, "arguments": arguments})
        if "error" in answer or answer["result"].get("isError"):
            raise AssertionError("%s failed: %s" % (name, json.dumps(answer)[:600]))
        return answer
