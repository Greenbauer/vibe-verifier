"""actions/ticket reads a linked plan section whose criteria list is the one item `- None: <why>` the way a pull
request body's `- None:` is read (declares_none in gates/_acceptance.py): it gives no criterion, so QAE never walks
the declaration as a TC and fails it as "not checkable in a browser" (a consumer's PR, 2026-12-02, linked a phase
whose list was `- None: the importer has no screen.` and got a red TC3 for it). A `None:` item beside other items
stays an ordinary criterion, as in a body. tests/test_qae_ticket.py drives the rest of the step; this file is apart
because that one is over the size cap."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import ROOT, clean_env, runner, write
from test_qae_ticket import BODY, workdir

PLAN = ("# Cutover plan\n\n## Phases\n\n### Phase 1. Sign-in\n\n#### Acceptance criteria\n\n"
        "- A new account gets its sample journeys [as: traveler]\n- The dashboard lists them\n\n"
        "### Phase 2. The importer\n\nSources: the legacy export.\n\n- Data model: one row per journey\n\n"
        "#### Acceptance criteria\n\n- None: the importer has no screen. Phase 3 walks its result.\n\n"
        "### Phase 3. Mixed\n\n- None: nothing new here\n- The imported journeys show on the dashboard\n")
BASE = "b" * 40
IMPORTER = "docs/plan.md#phase-2-the-importer declares none: the importer has no screen. Phase 3 walks its result."


class NoneSection(unittest.TestCase):
    def setUp(self):
        fixtures, bin_dir, self.work = workdir(self), workdir(self), workdir(self)
        write(fixtures, {"o/r/docs/plan.md": PLAN})
        Path(bin_dir, "gh").write_text("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, ROOT / "tests" / "fake_gh.py"))
        os.chmod(os.path.join(bin_dir, "gh"), 0o755)
        self.env = clean_env({"PATH": bin_dir + os.pathsep + os.environ["PATH"], "FAKE_GH_ROOT": fixtures,
                              "GITHUB_STEP_SUMMARY": os.path.join(self.work, "summary.md")})

    def run_ticket(self, *anchors):
        """(the step's result, the ticket file, its job summary) for a body linking each section."""
        write(self.work, {"body.md": BODY + "".join("\nTicket: docs/plan.md#%s" % anchor for anchor in anchors) + "\n",
                          "pr-body.md": BODY, "summary.md": ""})
        out = os.path.join(self.work, "ticket.md")
        result = subprocess.run([sys.executable, str(ROOT / "actions" / "ticket" / "ticket.py"), "--body",
                                 os.path.join(self.work, "body.md"), "--repo", "o/r", "--base", BASE, "--out", out],
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result, Path(out).read_text(), Path(self.work, "summary.md").read_text()

    def walked(self, body="pr-body.md"):
        """The criteria command's count for a body and the ticket the last step wrote."""
        read = runner("criteria", os.path.join(self.work, body), "--ticket", os.path.join(self.work, "ticket.md"))
        return read.stdout.splitlines()[0]

    def test_a_section_that_declares_none_gives_no_criterion(self):
        result, text, summary = self.run_ticket("phase-2-the-importer")
        self.assertIn("ticket: 0 criteria", result.stdout)
        self.assertEqual(text, "Read from:\n- docs/plan.md#phase-2-the-importer, read from the base commit %s, which "
                         "declares none: the importer has no screen. Phase 3 walks its result.\n\n## Acceptance criteria\n\n"
                         "- None: %s\n" % (BASE, IMPORTER))
        self.assertNotIn("TC1", summary)
        self.assertIn("None to walk: %s\n" % IMPORTER, summary)
        self.assertEqual(self.walked(), "criteria: 1")  # the body's AC1 alone

    def test_a_section_with_items_is_unchanged_and_one_declaring_none_beside_it_adds_nothing(self):
        alone = ("Read from:\n- docs/plan.md#phase-1-sign-in, read from the base commit %s\n\n## Acceptance criteria\n\n"
                 "- A new account gets its sample journeys [as: traveler]\n- The dashboard lists them\n" % BASE)
        for anchors in (["phase-1-sign-in"], ["phase-1-sign-in", "phase-2-the-importer"]):
            result, text, summary = self.run_ticket(*anchors)
            self.assertIn("ticket: 2 criteria", result.stdout)
            self.assertEqual(text[text.index("\n\n## "):], alone[alone.index("\n\n## "):], anchors)
            self.assertIn("- TC1: A new account gets its sample journeys [as: traveler]\n- TC2: The dashboard lists them\n", summary)
            self.assertNotIn("TC3", summary)
            self.assertEqual(self.walked(), "criteria: 3")
        self.assertEqual(self.run_ticket("phase-1-sign-in")[1], alone)

    def test_a_none_item_beside_others_is_an_ordinary_criterion_as_in_a_body(self):
        result, _, summary = self.run_ticket("phase-3-mixed")
        self.assertIn("ticket: 2 criteria", result.stdout)
        self.assertIn("- TC1: None: nothing new here\n- TC2: The imported journeys show on the dashboard\n", summary)
        self.assertEqual(self.walked(), "criteria: 3")
        # A pull request body with the same list: both items are its criteria too, AC1 and AC2.
        write(self.work, {"mixed.md": "## Acceptance criteria\n\n- None: nothing new here\n"
                                      "- The imported journeys show on the dashboard\n", "ticket.md": ""})
        self.assertEqual(self.walked("mixed.md"), "criteria: 2")


if __name__ == "__main__":
    unittest.main()
