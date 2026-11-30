"""The against-main action (actions/against-main): its list, against a stand-in `gh` that serves one repository's
open pull requests and records every call, and its prepare, on real temporary git repositories, both through the
action's own step as a runner runs it."""
import json
import os
import re
import shlex
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, clean_env, commit, git, make_repo

ACTION = ROOT / "actions" / "against-main" / "action.yml"
ENGINE = ROOT / "actions" / "against-main" / "against_main.py"

# Answers the one GraphQL read from $FAKE/state.json and appends every call's arguments to $FAKE/calls.
FAKE_GH = '''#!/usr/bin/env python3
import json, os, sys
root = os.environ["FAKE"]
with open(os.path.join(root, "calls"), "a") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\\n")
state = json.load(open(os.path.join(root, "state.json")))
if state.get("broken"):
    sys.stderr.write("HTTP 502: Bad Gateway\\n")
    sys.exit(1)
print(json.dumps({"data": {"repository": {"defaultBranchRef": {"name": "main"}, "pullRequests": {
    "pageInfo": {"hasNextPage": state.get("more", False)}, "nodes": state["pulls"]}}}}))
'''

# Records the environment's extra git config (GIT_CONFIG_KEY_n) and the arguments of each fetch to $FAKE/fetches,
# then runs the real git with its own directory off PATH, so a git that looks itself up on PATH never finds it.
GIT_SPY = '''#!/bin/sh
case " $* " in *" fetch "*)
  printf '%%s|%%s|%%s\\n' "${GIT_CONFIG_KEY_0:-}" "${GIT_CONFIG_VALUE_0:-}" "$*" >> "$FAKE/fetches" ;;
esac
PATH=%s exec %s "$@"
'''


def pull(number, draft=False, fork=False, base="main", labels=()):
    return {"number": number, "isDraft": draft, "isCrossRepository": fork, "baseRefName": base,
            "headRefOid": "%040x" % number, "headRefName": "feature-%d" % number,
            "labels": {"nodes": [{"name": name} for name in labels]}}


def step_script():
    """The action's one step, read from the shipped action.yml."""
    match = re.search(r"\n      run: \|\n((?:        [^\n]*\n|\n)+)", ACTION.read_text())
    return "".join(line[8:] for line in match.group(1).splitlines(True))


class Harness:
    def setUp(self):
        self.fake = Path(tempfile.mkdtemp(prefix="vv-against-main-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.fake)])
        stub = self.fake / "bin" / "gh"
        stub.parent.mkdir()
        stub.write_text(FAKE_GH)
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

    def action(self, cwd, **inputs):
        """Runs the step with these inputs; returns the result, its outputs and its summary."""
        out, summary = self.fake / "output", self.fake / "summary"
        for path in (out, summary):
            path.write_text("")
        env = clean_env(dict({"FAKE": str(self.fake), "GITHUB_ACTION_PATH": str(ACTION.parent),
                              "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(summary),
                              "PATH": "%s%s%s" % (self.fake / "bin", os.pathsep, os.environ["PATH"]),
                              "GH_TOKEN": "", "REPO": "octo/demo", "SKIP_LABELS": "parked no-auto-sync", "MAX": "15",
                              "NUMBER": "", "HEADS": "", "BASE_SHA": ""}, **inputs))
        result = subprocess.run(["bash", "-c", step_script()], cwd=str(cwd), capture_output=True, text=True, env=env)
        outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
        return result, outputs, summary.read_text()


class List(Harness, unittest.TestCase):
    def listed(self, pulls, more=False, **inputs):
        (self.fake / "state.json").write_text(json.dumps(dict(pulls=pulls, more=more)))
        result, outputs, summary = self.action(self.fake, MODE="list", **inputs)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        numbers, heads = json.loads(outputs["numbers"]), json.loads(outputs["heads"])
        self.assertEqual(list(heads), [str(number) for number in numbers])
        return [{"number": number, "head_sha": heads[str(number)]} for number in numbers], outputs["count"], summary

    def test_drafts_forks_other_bases_and_skip_labels_are_left_out_and_each_says_why(self):
        matrix, count, summary = self.listed([
            pull(1), pull(2, draft=True), pull(3, fork=True), pull(4, base="release"),
            pull(5, labels=["parked"]), pull(6, labels=["bug", "no-auto-sync"]), pull(7, labels=["bug"])])
        self.assertEqual(matrix, [{"number": 1, "head_sha": "%040x" % 1}, {"number": 7, "head_sha": "%040x" % 7}])
        self.assertEqual(count, "2")
        self.assertEqual(summary.splitlines()[1:], [
            "#1 listed: feature-1 at 0000000", "#2 skipped: a draft", "#3 skipped: from a fork",
            "#4 skipped: into release, not main", "#5 skipped: label parked", "#6 skipped: label no-auto-sync",
            "#7 listed: feature-7 at 0000000"])

    def test_skip_labels_compare_without_case_and_the_input_replaces_the_default(self):
        matrix, _, _ = self.listed([pull(1, labels=["Parked"]), pull(2, labels=["NO-AUTO-SYNC"]), pull(3)])
        self.assertEqual([entry["number"] for entry in matrix], [3])
        matrix, _, summary = self.listed([pull(1, labels=["parked"]), pull(2, labels=["On-Hold"])],
                                         SKIP_LABELS="on-hold  wip")
        self.assertEqual([entry["number"] for entry in matrix], [1])
        self.assertIn("#2 skipped: label On-Hold", summary)

    def test_max_keeps_the_oldest_and_names_the_rest(self):
        # GitHub answers oldest first; the cap counts only the pull requests that would be tested.
        matrix, count, summary = self.listed([pull(1), pull(2, draft=True), pull(3), pull(4)], MAX="2")
        self.assertEqual(([entry["number"] for entry in matrix], count), ([1, 3], "2"))
        self.assertIn("#4 skipped: over the cap of 2", summary)
        query = next(arg for arg in json.loads((self.fake / "calls").read_text()) if arg.startswith("query="))
        self.assertIn("orderBy:{field:CREATED_AT,direction:ASC}", query)

    def test_no_open_pull_request_is_an_empty_matrix_and_a_count_of_zero(self):
        matrix, count, summary = self.listed([])
        self.assertEqual((matrix, count), ([], "0"))
        self.assertIn("0 listed", summary)

    def test_one_read_call_and_nothing_written(self):
        self.listed([pull(1), pull(2)], GH_TOKEN="read-token")
        calls = [json.loads(line) for line in (self.fake / "calls").read_text().splitlines()]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:2], ["api", "graphql"])
        self.assertNotIn("mutation", " ".join(calls[0]))

    def test_more_than_a_hundred_open_says_so(self):
        _, _, summary = self.listed([pull(1)], more=True)
        self.assertIn("only the oldest 100 were read", summary)

    def test_a_read_that_fails_fails_the_step_with_no_matrix(self):
        (self.fake / "state.json").write_text(json.dumps({"broken": True, "pulls": []}))
        result, outputs, _ = self.action(self.fake, MODE="list")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not read octo/demo's open pull requests", result.stdout)
        self.assertNotIn("numbers", outputs)

    def test_an_unknown_mode_fails(self):
        result, _, _ = self.action(self.fake, MODE="sync")
        self.assertEqual(result.returncode, 1)
        self.assertIn("mode must be list or prepare", result.stdout)

    def test_each_output_is_the_steps_output_under_its_own_name(self):
        declared = ACTION.read_text().partition("\noutputs:\n")[2].partition("\nruns:\n")[0]
        names = re.findall(r"^  ([a-z-]+):$", declared, re.M)
        self.assertEqual(names, ["numbers", "heads", "count", "merged", "skipped", "pr-head", "main", "merge-sha"])
        self.assertEqual(re.findall(r"^    value: \$\{\{ steps\.run\.outputs\.(\S+) \}\}$", declared, re.M), names)


class Prepare(Harness, unittest.TestCase):
    """A bare origin holding main and refs/pull/7/head, and a full clone of main as the workspace."""

    def setUp(self):
        super().setUp()
        self.author = make_repo(self, {"a.txt": "one\n", "b.txt": "one\n"})
        self.origin = tempfile.mkdtemp(prefix="vv-origin-")
        self.addCleanup(subprocess.run, ["rm", "-rf", self.origin])
        git(self.origin, "init", "-q", "--bare", "-b", "main")
        self.publish("main", "refs/heads/main")
        git(self.author, "checkout", "-q", "-b", "feature")

    def publish(self, branch, ref):
        """The origin takes the author's branch as `ref`, by fetching it (this machine's git refuses pushes)."""
        git(self.origin, "fetch", "-q", self.author, "+refs/heads/%s:%s" % (branch, ref))

    def pr_head(self, files):
        commit(self.author, files, "pull request")
        self.publish("feature", "refs/pull/7/head")
        return self.sha("HEAD")

    def new_main(self, files):
        git(self.author, "checkout", "-q", "main")
        commit(self.author, files, "main moved")
        self.publish("main", "refs/heads/main")
        main = self.sha("HEAD")
        git(self.author, "checkout", "-q", "feature")
        workspace = tempfile.mkdtemp(prefix="vv-workspace-")
        self.addCleanup(subprocess.run, ["rm", "-rf", workspace])
        git(workspace, "clone", "-q", self.origin, ".")
        return main, workspace

    def sha(self, ref, repo=None):
        return subprocess.run(["git", "-C", repo or self.author, "rev-parse", ref], capture_output=True, text=True,
                              check=True).stdout.strip()

    def origin_refs(self):
        return subprocess.run(["git", "-C", self.origin, "show-ref"], capture_output=True, text=True).stdout

    def prepare(self, workspace, head, main, **inputs):
        return self.action(workspace, MODE="prepare", NUMBER="7", HEADS=json.dumps({"3": "0" * 40, "7": head}),
                           BASE_SHA=main, **inputs)

    def test_a_clean_merge_has_the_pull_request_head_first_and_main_second(self):
        head = self.pr_head({"a.txt": "two\n"})
        main, workspace = self.new_main({"b.txt": "two\n"})
        refs = self.origin_refs()
        result, outputs, summary = self.prepare(workspace, head, main)
        self.assertEqual(result.returncode, 0, result.stderr)
        merge = self.sha("HEAD", workspace)
        self.assertEqual(outputs, {"merged": "true", "skipped": "", "pr-head": head, "main": main, "merge-sha": merge})
        self.assertEqual((self.sha("HEAD^1", workspace), self.sha("HEAD^2", workspace)), (head, main))
        self.assertEqual(Path(workspace, "a.txt").read_text() + Path(workspace, "b.txt").read_text(), "two\ntwo\n")
        log = subprocess.run(["git", "-C", workspace, "log", "-1", "--format=%an <%ae>|%cn <%ce>"], capture_output=True,
                             text=True).stdout.strip()
        self.assertEqual(log, "against-main <against-main@invalid>|against-main <against-main@invalid>")
        self.assertEqual(summary, "#7 merged: %s into its head %s as %s\n" % (main[:7], head[:7], merge[:7]))
        self.assertEqual(self.origin_refs(), refs)  # nothing pushed
        self.assertFalse((self.fake / "calls").exists())  # gh never called: no comment, label, status or check

    def test_a_conflict_is_a_skip_and_leaves_the_tree_clean(self):
        head = self.pr_head({"a.txt": "pull request\n"})
        main, workspace = self.new_main({"a.txt": "main\n"})
        result, outputs, summary = self.prepare(workspace, head, main)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs, {"merged": "false", "skipped": "conflict", "pr-head": head, "main": main})
        self.assertEqual(self.sha("HEAD", workspace), head)
        status = subprocess.run(["git", "-C", workspace, "status", "--porcelain"], capture_output=True, text=True)
        self.assertEqual(status.stdout, "")
        self.assertIn("#7 skipped: conflicts with %s" % main[:7], summary)

    def test_a_head_that_moved_since_the_list_is_a_skip(self):
        listed = self.pr_head({"a.txt": "two\n"})
        moved = self.pr_head({"a.txt": "three\n"})
        main, workspace = self.new_main({"b.txt": "two\n"})
        result, outputs, summary = self.prepare(workspace, listed, main)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs, {"merged": "false", "skipped": "moved", "pr-head": listed, "main": main})
        self.assertEqual(self.sha("HEAD", workspace), main)  # the checkout is untouched
        self.assertIn("its head moved from %s to %s" % (listed[:7], moved[:7]), summary)

    def test_a_head_that_already_has_main_is_a_skip(self):
        main, workspace = self.new_main({"b.txt": "two\n"})
        git(self.author, "merge", "-q", "--no-edit", "main")
        head = self.pr_head({"a.txt": "two\n"})
        git(workspace, "fetch", "-q", "origin")
        result, outputs, _ = self.prepare(workspace, head, main)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs, {"merged": "false", "skipped": "up-to-date", "pr-head": head, "main": main})

    def test_heads_that_name_no_head_for_the_number_fail_the_step_before_any_fetch(self):
        head = self.pr_head({"a.txt": "two\n"})
        main, workspace = self.new_main({"b.txt": "two\n"})
        fetches = self.spy_on_git()
        for heads in (json.dumps({"3": head}), "", "not json"):
            result, outputs, _ = self.action(workspace, MODE="prepare", NUMBER="7", HEADS=heads, BASE_SHA=main)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("name no head for pull request #7", result.stdout)
            self.assertNotIn("merged", outputs)
        self.assertFalse(fetches.exists())
        self.assertEqual(self.sha("HEAD", workspace), main)

    def test_a_base_the_checkout_lacks_fails_the_step(self):
        head = self.pr_head({"a.txt": "two\n"})
        _, workspace = self.new_main({"b.txt": "two\n"})
        result, outputs, _ = self.prepare(workspace, head, "f" * 40)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not merge", result.stdout)
        self.assertNotIn("merged", outputs)

    def spy_on_git(self):
        real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True).stdout.strip()
        spy = self.fake / "bin" / "git"
        path = os.pathsep.join(entry for entry in os.environ["PATH"].split(os.pathsep) if entry != str(spy.parent))
        spy.write_text(GIT_SPY % (shlex.quote(path), shlex.quote(real)))
        spy.chmod(spy.stat().st_mode | stat.S_IXUSR)
        return self.fake / "fetches"

    def test_the_token_reaches_the_fetch_as_a_header_from_the_environment_never_the_command_line(self):
        head = self.pr_head({"a.txt": "two\n"})
        main, workspace = self.new_main({"b.txt": "two\n"})
        fetches = self.spy_on_git()
        result, outputs, _ = self.prepare(workspace, head, main, GH_TOKEN="s3cret", GITHUB_SERVER_URL="https://example.test")
        self.assertEqual(outputs["merged"], "true", result.stderr)
        key, value, argv = fetches.read_text().splitlines()[0].split("|")
        self.assertEqual(key, "http.https://example.test/.extraheader")
        self.assertEqual(value, "AUTHORIZATION: basic eC1hY2Nlc3MtdG9rZW46czNjcmV0")  # x-access-token:s3cret
        self.assertNotIn("s3cret", argv)
        self.assertIn("+refs/pull/7/head", argv)

    def test_credentials_the_checkout_kept_are_not_sent_twice(self):
        head = self.pr_head({"a.txt": "two\n"})
        main, workspace = self.new_main({"b.txt": "two\n"})
        git(workspace, "config", "http.https://example.test/.extraheader", "AUTHORIZATION: basic kept")
        fetches = self.spy_on_git()
        self.prepare(workspace, head, main, GH_TOKEN="s3cret")
        self.assertEqual(fetches.read_text().splitlines()[0].split("|")[:2], ["", ""])


if __name__ == "__main__":
    unittest.main()
