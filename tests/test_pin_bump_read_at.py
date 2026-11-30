"""apply-down --read-at, and the pin bump action passing it: a pull request's dry run judges that pull request's own
workflows, not the default branch's (actions/pin-bump/README.md, "On a pull request")."""
import os
import re
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT, commit, runner
from test_apply_down import stub_pinned_to
from test_pin_bump import PinBumpHarness

REF = "1234567890abcdef1234567890abcdef12345678"  # stands for a pull request's merge commit
ACTION = (ROOT / "actions" / "pin-bump" / "action.yml").read_text()


class ReadAt(PinBumpHarness):
    def at_ref(self, repo, stub, **workflows):
        """Serve `stub` as the repository's gate workflow, and any other workflow given, when it is read at REF."""
        base = Path(self.fixtures) / repo / ".at" / REF / ".github" / "workflows"
        base.mkdir(parents=True)
        (base / "vibe-verifier.yml").write_text(stub)
        for name, text in workflows.items():
            (base / ("%s.yml" % name)).write_text(text)

    def read_at_ref(self, repo):
        return [c["endpoint"] for c in self.calls("GET") if c["endpoint"].startswith("repos/%s/contents/" % repo)
                and c["endpoint"].endswith("?ref=%s" % REF)]

    def test_a_hold_on_the_default_branch_is_not_a_hold_at_a_commit_that_cleared_it(self):
        commit(self.source, {"tools/lint/package-lock.json": "2"}, "tool version")
        held = self.bump()
        self.assertEqual(held.returncode, 1, held.stdout + held.stderr)
        self.assertIn("held: moves tools/lint/package-lock.json", held.stdout)
        self.at_ref("acme/app", stub_pinned_to(self.head()))  # the pull request already pins past the tool move
        result = self.bump("--read-at", "acme/app=%s" % REF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("held", result.stdout)
        self.assertEqual(result.stdout.splitlines()[0], "acme/app                         read at %s, not its default branch" % REF[:10])
        self.assertIn("nothing to bump", result.stdout)
        self.assertEqual(self.writes(), [])

    def test_the_plan_names_the_pins_at_that_commit(self):
        newer = self.new
        commit(self.source, {"gates/a.py": "3"}, "a later gate change")
        self.at_ref("acme/app", stub_pinned_to(newer))
        result = self.bump("--read-at", "acme/app=%s" % REF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("%s -> %s" % (newer[:10], self.head()[:10]), result.stdout)  # not from the default branch's older pin
        self.assertNotIn(self.old[:10], result.stdout)
        self.assertTrue(self.read_at_ref("acme/app"))

    def test_the_gate_workflow_is_judged_as_it_is_at_that_commit(self):
        drifted = stub_pinned_to(self.old) + "# a line the template does not have\n"
        self.consumer("acme/app", drifted)
        self.at_ref("acme/app", stub_pinned_to(self.old))
        result = self.bump("--read-at", "acme/app=%s" % REF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("stub drift", result.stdout)  # drifted on the default branch, in step at the commit
        self.assertIn("%s -> %s" % (self.old[:10], self.new[:10]), result.stdout)
        self.consumer("acme/site", stub_pinned_to(self.old))
        self.at_ref("acme/site", drifted)
        result = self.bump("--repo", "acme/site", "--read-at", "acme/site=%s" % REF)
        self.assertRegex(result.stdout, r"acme/site +skipped: stub drift")  # and the reverse

    def test_a_workflow_that_exists_only_at_that_commit_is_planned(self):
        self.consumer("acme/app", stub_pinned_to(self.new))  # nothing to bump on the default branch
        harness = "jobs:\n  explore:\n    steps:\n      - uses: Greenbauer/vibe-verifier/actions/criteria@%s # main x\n" % self.old
        self.at_ref("acme/app", stub_pinned_to(self.new), explore=harness)
        result = self.bump("--read-at", "acme/app=%s" % REF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"acme/app +\.github/workflows/explore\.yml +%s -> %s" % (self.old[:10], self.new[:10]))
        self.assertIn("repos/acme/app/contents/.github/workflows?ref=%s" % REF, self.read_at_ref("acme/app"))

    def test_a_ref_is_encoded_into_the_request(self):
        # A branch name may hold characters a query string gives a meaning to: unencoded, `fix#1` would ask for `fix`.
        ref = "fix#1/a&b+c"
        base = Path(self.fixtures) / "acme/app/.at" / ref / ".github" / "workflows"
        base.mkdir(parents=True)
        (base / "vibe-verifier.yml").write_text(stub_pinned_to(self.new))
        result = self.bump("--read-at", "acme/app=%s" % ref)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("nothing to bump", result.stdout)  # the pin at that ref, not the default branch's older one
        self.assertIn("read at %s, not its default branch" % ref, result.stdout)  # a branch name is not cut short
        self.assertIn("repos/acme/app/contents/.github/workflows/vibe-verifier.yml?ref=fix%231%2Fa%26b%2Bc",
                      [c["endpoint"] for c in self.calls("GET")])

    def test_the_name_matches_whatever_its_letter_case(self):
        self.at_ref("acme/app", stub_pinned_to(self.new))
        result = self.bump("--read-at", "Acme/App=%s" % REF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("acme/app                         read at %s" % REF[:10], result.stdout)
        self.assertIn("nothing to bump", result.stdout)
        self.consumer("Acme/Site", stub_pinned_to(self.old))  # and a repository listed in another case
        self.at_ref("Acme/Site", stub_pinned_to(self.new))
        result = self.bump("--repo", "Acme/Site", "--read-at", "acme/site=%s" % REF)
        self.assertIn("Acme/Site                        read at %s" % REF[:10], result.stdout)
        self.assertRegex(result.stdout, r"Acme/Site +skipped: already pinned to %s" % self.new[:10])

    def test_a_repository_the_run_does_not_read_is_not_said_to_be_read(self):
        result = self.bump("--read-at", "acme/ci=%s" % REF)  # a caller that only bumps others
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("read at", result.stdout)
        self.assertEqual([c["endpoint"] for c in self.calls("GET") if "?ref=" in c["endpoint"]], [])
        self.assertIn("%s -> %s" % (self.old[:10], self.new[:10]), result.stdout)  # acme/app, from its default branch

    def test_only_the_named_repository_is_read_at_the_commit(self):
        self.consumer("acme/site", stub_pinned_to(self.old))
        self.at_ref("acme/app", stub_pinned_to(self.new))
        result = self.bump("--repo", "acme/site", "--read-at", "acme/app=%s" % REF)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"acme/site +\S+ +%s -> %s" % (self.old[:10], self.new[:10]))
        self.assertNotRegex(result.stdout, r"acme/app +\S+ +%s -> " % self.old[:10])
        self.assertEqual(self.read_at_ref("acme/site"), [])

    def test_it_only_plans_and_never_writes(self):
        self.at_ref("acme/app", stub_pinned_to(self.old))
        for extra in (("--act", "--now"), ("--confirm", "0123456789ab")):
            result = self.bump("--read-at", "acme/app=%s" % REF, *extra)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("--read-at only plans: a bump is written from the default branch", result.stderr)
        self.assertEqual(self.writes(), [])

    def test_a_value_with_no_ref_is_refused(self):
        for value in ("acme/app", "acme/app=", "=%s" % REF):
            result = self.bump("--read-at", value)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("--read-at takes OWNER/NAME=REF, not %s" % value, result.stderr)

    def test_without_it_every_read_is_of_the_default_branch(self):
        result = self.bump()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.calls("GET"))
        self.assertEqual([c["endpoint"] for c in self.calls("GET") if "?ref=" in c["endpoint"]], [])


class ActionPassesIt(unittest.TestCase):
    """The action's own shell, run with a stand-in command line that prints what it was given."""

    def run_action(self, event, act):
        work = Path(tempfile.mkdtemp(prefix="vv-action-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(work)])
        script = textwrap.dedent(re.search(r"      run: \|\n((?:        .*\n|\n)+)", ACTION).group(1))
        (work / "actions" / "pin-bump").mkdir(parents=True)
        (work / "bin").mkdir()
        (work / "bin" / "vibe-verifier").write_text("import sys\nprint(' '.join(sys.argv[1:]))\n")
        git = work / "bin" / "git"  # the catalog clone: no network in a test
        git.write_text("#!/bin/sh\nexit 0\n")
        git.chmod(git.stat().st_mode | stat.S_IEXEC)
        env = {"PATH": "%s:%s" % (work / "bin", os.environ["PATH"]), "GITHUB_ACTION_PATH": str(work / "actions" / "pin-bump"),
               "RUNNER_TEMP": str(work), "GITHUB_STEP_SUMMARY": str(work / "summary.md"), "GITHUB_EVENT_NAME": event,
               "GITHUB_REPOSITORY": "acme/app", "GITHUB_SHA": REF, "ACT": act, "REPOS": "acme/app", "WRAPPER": "",
               "NOW": "false", "MERGE": "true", "LANE": "", "OVERDUE_HOURS": "6", "MIN_AGE_HOURS": "24"}
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_a_pull_requests_dry_run_reads_this_repository_at_the_runs_commit(self):
        self.assertIn("--read-at acme/app=%s" % REF, self.run_action("pull_request", "false"))

    def test_a_scheduled_or_dispatched_run_reads_the_default_branch(self):
        for event in ("schedule", "workflow_dispatch"):
            for act in ("true", "false"):
                self.assertNotIn("--read-at", self.run_action(event, act))

    def test_a_run_that_acts_never_reads_at_a_commit(self):
        self.assertNotIn("--read-at", self.run_action("pull_request", "true"))


if __name__ == "__main__":
    unittest.main()
