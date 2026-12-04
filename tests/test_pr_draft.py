"""The pull-request draft engine and its action's step, through their command lines, against a stand-in
`gh` that serves one pull request from a JSON file. Every doubt says "not a draft", so the jobs run."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, clean_env

ENGINE = ROOT / "actions" / "pr-draft" / "pr_draft.py"
ACTION = ROOT / "actions" / "pr-draft" / "action.yml"
REPO = "acme/app"

# Serves $FAKE/state.json: "pull" is the pull request's record, "fail" refuses the read, "garbage"
# answers it with a page that is not JSON. Every call's argv goes to $FAKE/argv.
FAKE_GH = '''#!/usr/bin/env python3
import json, os, sys
root, argv = os.environ["FAKE"], sys.argv[1:]
state = json.load(open(os.path.join(root, "state.json")))
with open(os.path.join(root, "argv"), "a") as handle:
    handle.write(json.dumps(argv) + "\\n")
if state.get("fail"):
    sys.stderr.write("gh: Bad Gateway (HTTP 502)\\n")
    sys.exit(1)
if state.get("garbage"):
    print("<html>Bad gateway</html>")
    sys.exit(0)
print(json.dumps(state["pull"]))
'''


class PullRequestDraft(unittest.TestCase):
    def setUp(self):
        self.fake = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.fake, True)
        bin_dir = self.fake / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.output = self.fake / "output"
        self.env = clean_env({"FAKE": str(self.fake), "PATH": "%s:%s" % (bin_dir, os.environ["PATH"]),
                              "GITHUB_OUTPUT": str(self.output)})

    def serve(self, **state):
        state.setdefault("pull", {"number": 7, "draft": False})
        (self.fake / "state.json").write_text(json.dumps(state))
        (self.fake / "argv").unlink(missing_ok=True)

    def decide(self, *args):
        """(draft, reason, stdout) of a decision, read from the step outputs it wrote."""
        self.output.unlink(missing_ok=True)
        result = subprocess.run([sys.executable, str(ENGINE), "decide", "--repo", REPO, *args],
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        outputs = dict(line.split("=", 1) for line in self.output.read_text().splitlines())
        self.assertEqual(sorted(outputs), ["draft", "reason"])
        return outputs["draft"], outputs["reason"], result.stdout

    def calls(self):
        path = self.fake / "argv"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_a_late_event_that_still_says_draft_does_not_skip_a_ready_pull_request(self):
        # Seen in a consumer: a push made while the pull request was a draft reached Actions after it was marked
        # ready. Its payload said draft; GitHub, asked when the job runs, says ready, and that decides.
        self.serve(pull={"number": 7, "draft": False})
        draft, reason, stdout = self.decide("--pr", "7", "--event-draft", "true")
        self.assertEqual(draft, "false")
        self.assertEqual(reason, "pull request #7 is ready for review now; the event that started this run said a draft")
        self.assertIn("::notice title=Pull request draft::", stdout)
        self.assertEqual(self.calls(), [["api", "repos/acme/app/pulls/7"]])

    def test_a_pull_request_that_is_a_draft_now_is_a_draft_whatever_the_event_said(self):
        self.serve(pull={"number": 7, "draft": True})
        self.assertEqual(self.decide("--pr", "7", "--event-draft", "false")[:2],
                         ("true", "pull request #7 is a draft now; the event that started this run said ready for review"))
        self.assertEqual(self.decide("--pr", "7", "--event-draft", "true")[:2], ("true", "pull request #7 is a draft"))
        self.assertEqual(self.decide("--pr", "7")[:2], ("true", "pull request #7 is a draft"))

    def test_no_pull_request_is_not_a_draft_and_reads_nothing(self):
        self.serve()
        self.assertEqual(self.decide()[0], "false")
        self.assertEqual(self.decide("--pr", "", "--event-draft", "")[0], "false")
        self.assertEqual(self.calls(), [])

    def test_an_answer_that_cannot_be_read_is_not_a_draft_with_a_warning(self):
        for state, said in (({"fail": True}, "GitHub did not answer the read of pull request #7: gh: Bad Gateway (HTTP 502)"),
                            ({"garbage": True}, "GitHub's answer for pull request #7 was not a pull request"),
                            ({"pull": {"number": 7}}, "GitHub's answer for pull request #7 has no true-or-false draft"),
                            ({"pull": {"number": 7, "draft": "true"}}, "has no true-or-false draft"),
                            ({"pull": [1]}, "was not a pull request")):
            with self.subTest(state=state):
                self.serve(**state)
                draft, reason, stdout = self.decide("--pr", "7", "--event-draft", "true")
                self.assertEqual(draft, "false")
                self.assertIn(said, reason)
                self.assertTrue(reason.endswith("; the jobs run as for a ready pull request"), reason)
                self.assertIn("::warning title=Pull request draft::", stdout)

    def test_a_gh_that_cannot_run_is_not_a_draft_with_a_warning(self):
        self.serve()
        self.env["PATH"] = str(self.fake / "nothing-here")
        draft, reason, stdout = self.decide("--pr", "7")
        self.assertEqual(draft, "false")
        self.assertIn("gh could not be run", reason)
        self.assertIn("::warning", stdout)

    def test_each_output_is_the_steps_output_under_its_own_name(self):
        # A consumer's job-level `if:` reads `draft`. Wired to the wrong step or name it would be empty, so no
        # draft would ever skip, and every test of the step itself would still pass.
        block, _, runs = ACTION.read_text().partition("\noutputs:\n")[2].partition("\nruns:\n")
        self.assertEqual(re.findall(r"^  ([a-z-]+):$", block, re.M), ["draft", "reason"])
        self.assertEqual(re.findall(r"^    value: \$\{\{ steps\.(\S+)\.outputs\.(\S+) \}\}$", block, re.M),
                         [("draft", "draft"), ("draft", "reason")])
        self.assertEqual(re.findall(r"^      id: (\S+)$", runs, re.M), ["draft"])

    def test_the_action_decides_for_the_events_pull_request(self):
        script = re.search(r"      run: \|\n(.*)", ACTION.read_text(), re.S).group(1)
        script = "\n".join(line[8:] for line in script.splitlines())
        env = dict(self.env, GITHUB_ACTION_PATH=str(ACTION.parent), REPO=REPO, PR="7", EVENT_DRAFT="true")
        self.serve(pull={"number": 7, "draft": False})
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.output.read_text().splitlines()[0], "draft=false")
        # Any other event names no pull request and is not a draft.
        self.output.unlink()
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                env=dict(env, PR="", EVENT_DRAFT=""))
        self.assertEqual(self.output.read_text().splitlines()[0], "draft=false")


if __name__ == "__main__":
    unittest.main()
