"""The copy audit's grader asks the model again when a reply in the schema leaves blocks out or names IDs it was
not given (gates/_copy_audit.py, `grade`), within the shard's --timeout. Runs tests/test_copy_audit.py's grader
with its fake Codex CLI, whose FAKE_BEHAVIOUR "short" replies with part of the shard and an ID of one space."""
import json
import unittest

import test_copy_audit as base
from helpers import gate


class Retry(unittest.TestCase):
    setUp, run_grader = base.Grader.setUp, base.Grader.run_grader

    def test_a_reply_that_leaves_blocks_out_is_asked_again(self):
        result = self.run_grader("--grade-only", behaviour="short-once")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("run 1 of 3: the model graded 1 of the 2 block(s) it was given and 1 it was not given", result.stdout)
        shard = json.loads((self.work / "art" / "copy-grades.json").read_text())["shards"][0]
        self.assertIsNone(shard["error"])
        self.assertEqual(sorted(g["id"] for g in shard["output"]["blocks"]), sorted(shard["ids"]))
        self.assertEqual(len((self.work / "calls.jsonl").read_text().splitlines()), 2)

    def test_a_reply_still_short_after_three_runs_is_the_shards_error_and_the_gate_names_it(self):
        result = self.run_grader("--grade-only", behaviour="short", sleep="0.2")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(len((self.work / "calls.jsonl").read_text().splitlines()), 3)
        shard = json.loads((self.work / "art" / "copy-grades.json").read_text())["shards"][0]
        self.assertIsNone(shard["output"])
        self.assertIn("graded 1 of the 2 block(s) it was given and 1 it was not given, in 3 run(s)", shard["error"])
        self.assertGreaterEqual(shard["seconds"], 0.6)   # three runs of a model that sleeps 0.2 seconds each
        verdict = gate("copy-audit", str(self.work), "--artifacts", str(self.work / "art"), "--site-file", str(self.work / "site-url"))
        self.assertEqual(verdict.returncode, 2, verdict.stdout + verdict.stderr)
        self.assertIn("shard 1 was not graded: the model graded 1 of the 2", verdict.stdout + verdict.stderr)

    def test_a_short_reply_is_not_asked_again_once_the_shards_time_is_nearly_spent(self):
        # The runs share --timeout, the explore job's budget: no retry starts with less than RETRY_SECONDS left.
        result = self.run_grader("--grade-only", "--timeout", "30", behaviour="short", sleep="0.5")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(len((self.work / "calls.jsonl").read_text().splitlines()), 1)
        shard = json.loads((self.work / "art" / "copy-grades.json").read_text())["shards"][0]
        self.assertIn("in 1 run(s)", shard["error"])
