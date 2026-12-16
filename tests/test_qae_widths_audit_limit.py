"""The layout audit at a captured width has a limit of its own (actions/qae-browser/widths.js MEASURE_WAIT). When it runs
out, the hook keeps the capture and checks only the page-scroll rule there, marking the capture `"audit": "page-scroll
only"` in widths.jsonl. `qae-artifacts --widths` counts the capture for its width and names the step and width in a note
that never blocks, so a person sees which steps the rest of the audit did not measure. A consumer's list of 1,128 quotes
(49,447 elements, 2026-12-16) is where the audit first outlasted a capture."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import gate, make_repo, png, write
from test_qae_artifacts import CLEAN_REQUESTS, session_with


class AuditLimit(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self, {"README.md": "x\n"})
        self.root = tempfile.mkdtemp(prefix="vv-qae-")
        self.addCleanup(shutil.rmtree, self.root, True)
        write(self.root, {
            "qae/AC1.md": "- step 1: opened /quotes at 1280 -> 1,128 quotes listed\n",
            "console-1.log": "", "session-1/session.md": session_with(CLEAN_REQUESTS),
        })
        Path(self.root, "qae", "AC1-step-1.png").write_bytes(png(1280, 2))

    def captured(self, **extra):
        """The hook captured step 1 at 375, its PNG beside the record, with `extra` on the record line."""
        digest = hashlib.sha256(Path(self.root, "qae", "AC1-step-1.png").read_bytes()).hexdigest()
        Path(self.root, "widths").mkdir(exist_ok=True)
        Path(self.root, "widths", "step-375.png").write_bytes(png(375))
        with open(Path(self.root, "widths.jsonl"), "a") as record:
            record.write(json.dumps({"shot": digest, "width": 375, "file": "widths/step-375.png", "disturbed": False,
                                     **extra}) + "\n")

    def run_gate(self):
        return gate("qae-artifacts", self.repo, "--artifacts", self.root, "--widths", "1280,375")

    def test_a_capture_whose_audit_ran_out_counts_and_is_named_in_a_note_that_does_not_block(self):
        self.captured(audit="page-scroll only")
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("qae/AC1.md: advisory: step 1 at 375 pixels: the layout audit ran out of time, so only the page-scroll rule "
                      "was checked there", result.stdout)

    def test_a_capture_whose_audit_finished_has_no_note(self):
        self.captured()
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("ran out of time", result.stdout)


if __name__ == "__main__":
    unittest.main()
