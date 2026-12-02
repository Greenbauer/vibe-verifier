"""A requirement a pull request's `Split off:` line gives to another owner: actions/ticket lists it under the ticket
file's `## Split off` section (tests/test_qae_plan_store.py drives that step), and acceptance-verdict and the criteria
command name it there, `<IDs> split to <owner>`, instead of grading or walking it (gates/_ticket_proofs.py)."""
import os
import sys
import unittest

from helpers import ROOT, gate, make_repo, write
from test_qae_artifacts import CLEAN_REQUESTS, session_with
from test_qae_ticket import BODY, TICKET, workdir

sys.path.insert(0, str(ROOT / "gates"))
from _ticket_proofs import ticket_split_off  # noqa: E402

OWNER = "[plan:a8f1bf53-0a04-4d73-8ebd-57bffa15257d]"
SPLIT = TICKET + "\n## Split off\n\n- PL-4, AM1-1 split to %s: Invoice it\n- AM2-1 split to #12: Amendment 2: x\n" % OWNER
VERDICT = ("acceptance-check: AC1 -- PASS -- shown (qae/AC1.md::step 1: opened /cart -> a total)\n"
           "acceptance-check: TC1 -- PASS -- euros (qae/TC1.md::step 1: opened /shop -> prices in euros)\n"
           "acceptance-check: TC2 -- PASS -- matches (qae/TC2.md::step 1: as shopper: checked out -> the cart's total)\n")


class SplitOff(unittest.TestCase):
    def test_the_split_off_section_is_read_and_a_ticket_without_one_has_none(self):
        self.assertEqual(ticket_split_off(SPLIT), [("PL-4, AM1-1", OWNER), ("AM2-1", "#12")])
        self.assertEqual(ticket_split_off(TICKET), [])
        self.assertEqual(ticket_split_off(""), [])

    def test_acceptance_verdict_names_each_split_off_requirement_and_grades_the_rest(self):
        repo, work = make_repo(self, {"README.md": "x\n"}), workdir(self)
        artifacts = os.path.join(work, "qae-artifacts")
        write(artifacts, {"qae/AC1.md": "- step 1: opened /cart -> a total\n", "qae/AC1-step-1.png": "png",
                          "qae/TC1.md": "- step 1: opened /shop -> prices in euros\n", "qae/TC1-step-1.png": "png",
                          "qae/TC2.md": "- step 1: as shopper: checked out -> the cart's total\n", "qae/TC2-step-1.png": "png",
                          "session-1/session.md": session_with(CLEAN_REQUESTS)})
        write(work, {"pr-body.md": BODY, "ticket.md": SPLIT, "verdict.md": VERDICT})
        result = gate("acceptance-verdict", repo, "--criteria", os.path.join(work, "pr-body.md"), "--verdict",
                      os.path.join(work, "verdict.md"), "--artifacts", artifacts, "--ticket", os.path.join(work, "ticket.md"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("acceptance-verdict: PL-4, AM1-1 split to %s, not graded here" % OWNER, result.stdout)
        self.assertIn("acceptance-verdict: AM2-1 split to #12, not graded here", result.stdout)


if __name__ == "__main__":
    unittest.main()
