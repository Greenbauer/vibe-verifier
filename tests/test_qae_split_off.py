"""A requirement a pull request's `Split off:` line gives to another owner: actions/ticket lists it under the ticket
file's `## Split off` section (tests/test_qae_plan_store.py drives that step), and acceptance-verdict and the criteria
command name it there, `<IDs> split to <owner>`, instead of grading or walking it (gates/_ticket_proofs.py)."""
import os
import sys
import unittest

from helpers import ROOT, gate, make_repo, write
from test_qae_artifacts import CLEAN_REQUESTS, session_with
from test_qae_ticket import BODY, TICKET, workdir

sys.path[:0] = [str(ROOT / "gates"), str(ROOT / "actions" / "ticket"), str(ROOT / "bin")]
from _plan_store import plan_requirements  # noqa: E402
from _ticket import Unreadable  # noqa: E402
from _ticket_proofs import ticket_split_off  # noqa: E402
from cli.qa_review_rows import review_criteria  # noqa: E402
import split_off  # noqa: E402
import ticket  # noqa: E402

PLAN = "5d2e1d27-1c19-4f5f-a5be-99f64acddd0a"


def walk(markdown, amendments=(), body="", links=()):
    """(criteria walked, split-off lines) of one stored plan, as actions/ticket cuts and splits it."""
    plans = [(PLAN, {"planMarkdown": markdown, "amendments": [{"body": text} for text in amendments]})]
    requirements = plan_requirements(plans)
    split_off.check(requirements, plans, body, list(links))
    kept, away, used = [], [], set()
    for source, line, wording in ticket.plan_items(PLAN, plans[0][1]):
        walked, given = split_off.place(PLAN, source, line, wording, requirements, used, ticket.REPLACES.match)
        kept, away = kept + walked, away + given
    return kept, away

OWNER = "[plan:a8f1bf53-0a04-4d73-8ebd-57bffa15257d]"
SPLIT = TICKET + "\n## Split off\n\n- PL-4, AM1-1 split to %s: Invoice it\n- AM2-1 split to #12: Amendment 2: x\n" % OWNER
TWO = "First paragraph asks X.\n\nSecond paragraph asks Y."
VERDICT = ("acceptance-check: AC1 -- PASS -- shown (qae/AC1.md::step 1: opened /cart -> a total)\n"
           "acceptance-check: TC1 -- PASS -- euros (qae/TC1.md::step 1: opened /shop -> prices in euros)\n"
           "acceptance-check: TC2 -- PASS -- matches (qae/TC2.md::step 1: as shopper: checked out -> the cart's total)\n")


class SplitOff(unittest.TestCase):
    def test_the_split_off_section_is_read_and_a_ticket_without_one_has_none(self):
        self.assertEqual(ticket_split_off(SPLIT), [("PL-4, AM1-1", OWNER, "Invoice it"), ("AM2-1", "#12", "Amendment 2: x")])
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

    def test_a_partly_split_amendment_walks_only_what_it_still_holds(self):
        kept, away = walk("# T\n\nGoal.\n", [TWO], "Split off: AM1-1 -> #12\n")
        self.assertEqual(kept, ["Goal.", "Amendment 1: Second paragraph asks Y."])
        self.assertEqual(away, ["AM1-1 split to #12: First paragraph asks X."])
        # Split whole, to two owners: nothing of it is walked, and each owner is named.
        kept, away = walk("# T\n\nGoal.\n", [TWO], "Split off: AM1-1 -> #12\nSplit off: AM1-2 -> #13\n")
        self.assertEqual(kept, ["Goal."])
        self.assertEqual(away, ["AM1-1 split to #12: Amendment 1: %s" % " ".join(TWO.split()),
                                "AM1-2 split to #13: Amendment 1: %s" % " ".join(TWO.split())])

    def test_a_replaces_line_is_never_walked_and_like_items_split_one_each(self):
        plan = "# T\n\n## Acceptance\n\n- One.\n- Two.\n"
        replacing = "Replaces plan criterion 1.\n\nFirst new X.\n\nSecond new Y."
        kept, away = walk(plan, [replacing], "Split off: AM1-2 -> #12\n")
        self.assertEqual(kept, ["Amendment 1, in place of plan criterion 1: Second new Y.", "Two."])
        self.assertEqual(away, ["AM1-2 split to #12: First new X."])
        same = "**Added acceptance criteria**\n\n- Same.\n- Same."
        kept, away = walk(plan, [same], "Split off: AM1-1 -> #12\n")
        self.assertEqual(kept, ["One.", "Two.", "Same."])
        self.assertEqual(away, ["AM1-1 split to #12: Same."])

    def test_a_plan_item_is_matched_by_its_line_never_by_like_wording(self):
        plan = "# T\n\nA one.\n\n## Acceptance criteria\n\n- A one.\n- B two <!-- n -->.\n"
        # PL-1 is the paragraph, which no Acceptance criterion walks: splitting it drops no criterion.
        self.assertEqual(walk(plan, body="Split off: PL-1 -> #12\n"), (["A one.", "B two <!-- n -->."], []))
        # PL-3 holds a comment the cut leaves out; it is still the line the criterion is.
        self.assertEqual(walk(plan, body="Split off: PL-3 -> #12\n"), (["A one."], ["PL-3 split to #12: B two <!-- n -->."]))

    def test_a_linked_ticket_section_is_graded_so_its_plan_may_be_split_whole(self):
        with self.assertRaisesRegex(Unreadable, "every requirement"):
            walk("# T\n\nOnly this.\n", body="Split off: PL-1 -> #12\n")
        self.assertEqual(walk("# T\n\nOnly this.\n", body="Split off: PL-1 -> #12\n", links=[("docs/plan.md", "a")]),
                         ([], ["PL-1 split to #12: Only this."]))

    def test_the_qa_review_lists_each_split_off_requirement(self):
        rows = review_criteria(BODY, VERDICT, SPLIT)
        self.assertIn("| \u21aa\ufe0f | **PL-4, AM1-1** (from the ticket) · Invoice it | Not walked: split to %s |" % OWNER, rows)
        self.assertIn("| \u21aa\ufe0f | **AM2-1** (from the ticket) · Amendment 2: x | Not walked: split to #12 |", rows)


if __name__ == "__main__":
    unittest.main()
