"""The email-audit gate (gates/email_audit.py) with a stand-in for the layout audit: a `node` first on PATH that records
how it was called and writes the findings a test gives it, so the gate's own work (rendering, finding the emails,
naming them, deciding what blocks) is judged without a browser. The real audit on real emails is
tests/test_qae_ui_audit_wasted.py."""
import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from helpers import commit, gate, git, make_repo

# The stand-in: for every URL and every --width it is given, one record line per finding in $FAKE_FINDINGS, then exit
# $FAKE_EXIT; its arguments go to $FAKE_CALLS.
FAKE_NODE = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[2:]
record, widths, urls = None, [], []
i = 0
while i < len(args):
    if args[i] == "--record": record = args[i + 1]; i += 2
    elif args[i] == "--width": widths.append(int(args[i + 1])); i += 2
    elif args[i].startswith("--"): i += 1
    else: urls.append(args[i]); i += 1
with open(os.environ["FAKE_CALLS"], "a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\n")
with open(record, "w") as out:
    for url in urls:
        for width in widths:
            for finding in json.loads(os.environ.get("FAKE_FINDINGS", "[]")):
                out.write(json.dumps({"page": url, "width": width, **finding}) + "\n")
if os.environ.get("FAKE_EXIT") == "2":
    print("file:///x.html: page.goto: net::ERR_FILE_NOT_FOUND", file=sys.stderr)
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""

DIGEST = '<td>Swage XH MSS-SP95 A/SA234 WPB TXT Zinc Plated<br><span>1300-100431</span></td>\n'
WASTED = {"rule": "wasted-width", "at": "td > table > tbody > tr > td:nth-of-type(1)",
          "text": "Swage XH MSS-SP95 A/SA234 WPB TXT Zinc Plated 1300-100431",
          "detail": "its text wraps onto 6 lines of about 10 characters in 91px"}


class Gate(unittest.TestCase):
    def setUp(self):
        self.bin = tempfile.mkdtemp(prefix="vv-node-")
        self.addCleanup(shutil.rmtree, self.bin, True)
        node = Path(self.bin, "node")
        node.write_text(FAKE_NODE)
        node.chmod(node.stat().st_mode | stat.S_IXUSR)
        self.calls_file = Path(self.bin, "calls.jsonl")

    def run_gate(self, repo, *args, findings=(), exit_code=0):
        env = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_CALLS": str(self.calls_file),
               "FAKE_FINDINGS": json.dumps(list(findings)), "FAKE_EXIT": str(exit_code)}
        return gate("email-audit", repo, "--base-ref", "main", *args, env=env)

    def calls(self):
        return [json.loads(line) for line in self.calls_file.read_text().splitlines()] if self.calls_file.exists() else []

    def digest_pull_request(self):
        repo = make_repo(self, {"emails/welcome.html": "<p>Welcome aboard</p>\n"})
        git(repo, "checkout", "-q", "-b", "digest")
        commit(repo, {"emails/digest.html": DIGEST})
        return repo

    def test_an_email_the_pull_request_adds_fails_on_its_name_width_and_rule(self):
        result = self.run_gate(self.digest_pull_request(), "--dir", "emails", findings=[WASTED])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("email-audit: wasted-width on digest.html at 375px: Swage XH MSS-SP95 A/SA234 WPB TXT Zinc Plated "
                      "1300-100431: its text wraps onto 6 lines of about 10 characters in 91px "
                      "(td > table > tbody > tr > td:nth-of-type(1))", result.stdout)
        # Every email, offline, at a phone's width and a desktop's, in one run of the audit.
        [call] = self.calls()
        self.assertEqual(call[1:6], ["--offline", "--record", call[3], "--width", "375"])
        self.assertEqual(call[6:8], ["--width", "1280"])
        self.assertEqual([url.rsplit("/", 1)[1] for url in call[8:]], ["digest.html", "welcome.html"])
        self.assertTrue(all(url.startswith("file:///") for url in call[8:]))

    def test_a_defect_in_an_email_the_base_already_sent_is_listed_and_blocks_only_with_all(self):
        repo = make_repo(self, {"emails/digest.html": DIGEST})
        git(repo, "checkout", "-q", "-b", "readme")
        commit(repo, {"README.md": "x\n"})
        result = self.run_gate(repo, "--dir", "emails", "--width", "375", findings=[WASTED])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("advisory: wasted-width, existing on digest.html at 375px", result.stdout)
        self.assertEqual(self.run_gate(repo, "--dir", "emails", "--width", "375", "--all", findings=[WASTED]).returncode, 1)
        # --rules and --allow narrow what is judged, as on the ui-audit gate.
        repo = self.digest_pull_request()
        self.assertEqual(self.run_gate(repo, "--dir", "emails", "--rules", "touching", findings=[WASTED]).returncode, 0)
        self.assertEqual(self.run_gate(repo, "--dir", "emails", "--allow", "Swage", findings=[WASTED]).returncode, 0)

    def test_the_render_command_writes_the_emails_the_audit_reads(self):
        repo = make_repo(self, {"templates/digest.html": DIGEST})
        result = self.run_gate(repo, "--dir", "out/emails", "--render", 'cp templates/digest.html "$VV_EMAIL_DIR/"')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        [call] = self.calls()
        self.assertTrue(call[-1].endswith("/out/emails/digest.html"), call)

    def test_no_email_a_failed_render_or_an_audit_that_cannot_open_one_cannot_run(self):
        repo = make_repo(self, {"emails/notes.txt": "x\n"})
        result = self.run_gate(repo, "--dir", "emails")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no .html file in", result.stderr)
        result = self.run_gate(repo, "--dir", "missing")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--dir missing is not a directory", result.stderr)
        result = self.run_gate(repo, "--dir", "emails", "--render", "echo template broke; exit 3")
        self.assertEqual(result.returncode, 2)
        self.assertIn("the render command exited 3: template broke", result.stderr)
        self.assertEqual(self.calls(), [])
        repo = self.digest_pull_request()
        result = self.run_gate(repo, "--dir", "emails", "--soak", exit_code=2)
        self.assertEqual(result.returncode, 2, "--soak never masks a gate that cannot run")
        self.assertIn("the layout audit could not open every email: file:///x.html: page.goto", result.stderr)


if __name__ == "__main__":
    unittest.main()
