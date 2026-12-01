"""`turns-per-walk`: a consumer whose site is slow to walk sizes its explorers for fewer walks and more turns each
(harnesses/qae/README.md, "The turn cap"). The criteria job splits the criteria by it, and the explore job's
actions/qae-inputs sizes the cap by the same number, which the criteria job's output carries."""
import os
import re
import unittest

from helpers import ROOT, runner
from test_qae_annotations import action_script
from test_qae_shards import QAE, RUN, TEMPLATES, body, make_repo, outputs, run_step, workdir, write

# A consumer's pull request (2026-11-30): ten criteria of one role each, split two ways at 30 turns a walk. Its 3D
# pages render in software on a GPU-less runner, five walks took 121 to 188 turns, and four of thirteen explorers
# stopped at the 190 their five walks were given.
TEN = body(*("Criterion %d holds" % number for number in range(1, 11)))


def plan(test, text, most, per_walk=None, code=0):
    work = workdir(test)
    write(work, {"pr-body.md": text})
    args = ["criteria", os.path.join(work, "pr-body.md"), "--max-shards", str(most), "--repo", work]
    args += ["--turns-per-walk", str(per_walk)] if per_walk is not None else []
    result = runner(*args)
    test.assertEqual(result.returncode, code, result.stdout + result.stderr)
    return result, [line for line in result.stdout.splitlines() if line.startswith(("shard", "walks", "::warning"))]


class Plan(unittest.TestCase):
    def test_the_default_keeps_six_walks_an_explorer(self):
        self.assertEqual(plan(self, TEN, 12)[1], ["shards: [1,2]", "walks: 10"])
        self.assertEqual(plan(self, TEN, 12, 30)[1], ["shards: [1,2]", "walks: 10"])

    def test_more_turns_a_walk_is_fewer_walks_an_explorer(self):
        # 40 plus 50 a walk reaches 240 at four walks, plus 60 at three.
        self.assertEqual(plan(self, TEN, 12, 50)[1], ["shards: [1,2,3]", "walks: 10"])
        self.assertEqual(plan(self, TEN, 12, 60)[1], ["shards: [1,2,3,4]", "walks: 10"])

    def test_too_few_explorers_allowed_for_the_size_says_so(self):
        self.assertEqual(plan(self, TEN, 2, 60)[1], [
            "shards: [1,2]", "walks: 10", "::warning title=vibe-verifier criteria::10 walks (each criterion once per role) for "
            "2 explorers sized for 6, and one of them walks 5: expect criteria left unfinished. List fewer criteria on one pull "
            "request, chain fewer of them, or raise max-shards (harnesses/qae/README.md)."])

    def test_a_walk_must_fit_under_the_ceiling(self):
        for per_walk in (0, 201):
            result, lines = plan(self, TEN, 12, per_walk, code=2)
            self.assertEqual(lines, [])
            self.assertIn("--turns-per-walk is a whole number of turns from 1 to 200", result.stderr)
        self.assertEqual(plan(self, TEN, 12, 200)[1][0], "shards: [1,2,3,4,5,6,7,8,9,10]")


class Actions(unittest.TestCase):
    def criteria(self, per_walk=None):
        work = workdir(self)
        write(work, {"pr-body.md": TEN, "github-output": ""})
        env = {"GITHUB_ACTION_PATH": str(ROOT / "actions" / "criteria"), "GITHUB_OUTPUT": os.path.join(work, "github-output"),
               "RUNNER_TEMP": work, "VV_PATH": "pr-body.md", "VV_CHANGED": "", "VV_TICKET": "", "VV_MAX_SHARDS": "12",
               "VV_MANIFEST": "", "VV_ENTRIES": ""}
        if per_walk is not None:
            env["VV_TURNS_PER_WALK"] = per_walk
        result = run_step(action_script("criteria"), work, env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return outputs(os.path.join(work, "github-output"))

    def caps(self, shards, per_walk=None):
        """The `max-turns` each of `shards` explorers declares for TEN."""
        found = []
        for shard in range(1, shards + 1):
            repo = make_repo(self, {".vibe-verifier-qae": QAE})
            write(repo, {"qae-inputs/pr-body.md": TEN})
            output = os.path.join(repo, ".git", "github-output")
            write(repo, {".git/github-output": ""})
            env = {"GITHUB_ACTION_PATH": str(ROOT / "actions" / "qae-inputs"), "GITHUB_OUTPUT": output,
                   "RUNNER_TEMP": os.path.join(repo, ".git"), "VV_MANIFEST": ".vibe-verifier-qae", "VV_ENTRIES": "",
                   "VV_REFERENCES": "qae-inputs/references", "VV_EVIDENCE": "qae-artifacts", "VV_SHARD": str(shard),
                   "VV_SHARDS": str(shards), "VV_RUN": RUN}
            if per_walk is not None:
                env["VV_TURNS_PER_WALK"] = per_walk
            result = run_step(action_script("qae-inputs"), repo, env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            found.append(int(outputs(output)["max-turns"]))
        return found

    def test_the_criteria_job_splits_by_it_and_passes_it_on(self):
        declared = self.criteria("50")
        self.assertEqual((declared["shards"], declared["turns-per-walk"]), ('["",2,3]', "50"))
        # A workflow that sets none, or an empty one, gets the default.
        for per_walk in (None, ""):
            declared = self.criteria(per_walk)
            self.assertEqual((declared["shards"], declared["turns-per-walk"]), ('["",2]', "30"))

    def test_each_explorer_gets_the_turns_a_walk_it_was_sized_for(self):
        # Ten walks across three explorers: four, three and three, at 50 a walk.
        self.assertEqual(self.caps(3, "50"), [240, 190, 190])
        # The default, and an empty value from a criteria job pinned before the output existed: 30 a walk.
        self.assertEqual(self.caps(2), [190, 190])
        self.assertEqual(self.caps(2, ""), [190, 190])

    def test_qae_inputs_refuses_a_walk_that_cannot_fit(self):
        repo = make_repo(self, {".vibe-verifier-qae": QAE})
        write(repo, {"qae-inputs/pr-body.md": TEN})
        result = runner("qae-inputs", "--manifest", os.path.join(repo, ".vibe-verifier-qae"), "--turns",
                        os.path.join(repo, "turns"), "--criteria", os.path.join(repo, "qae-inputs", "pr-body.md"),
                        "--turns-per-walk", "0", "--repo", repo)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("--turns-per-walk is a whole number of turns from 1 to 200", result.stderr)


class Templates(unittest.TestCase):
    def test_one_number_sizes_the_split_and_the_cap(self):
        for template in TEMPLATES:
            text = template.read_text()
            criteria = text[text.index("jobs:\n  criteria:\n"):text.index("\n  explore:\n")]
            explore = text[text.index("\n  explore:\n"):text.index("\n  verify:\n")]
            self.assertIn("      turns-per-walk: ${{ steps.criteria.outputs.turns-per-walk }}\n", criteria)
            self.assertTrue(re.search(r"\n          max-shards: 1   # CONSUMER[^\n]*\n          turns-per-walk: 30   # CONSUMER", criteria))
            self.assertIn("          shards: ${{ strategy.job-total }}\n"
                          "          turns-per-walk: ${{ needs.criteria.outputs.turns-per-walk }}\n", explore)


if __name__ == "__main__":
    unittest.main()
