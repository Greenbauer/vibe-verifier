"""apply-down --auto holds a review copy whose anthropics/claude-code-action pin differs from the review template's
(gates/_pin_review.py), driven through the command line against the fake `gh`, as test_pin_bump.py does."""
import unittest
from pathlib import Path

from helpers import commit
from test_apply_down import stub_pinned_to
from test_pin_bump import PinBumpHarness
import _pin_bump  # noqa: E402  (gates/ is on the path through helpers)
import _pin_review  # noqa: E402


class PinReview(PinBumpHarness):
    def review_copy(self, action_sha, model=True):
        step = "      - id: model\n        uses: Greenbauer/vibe-verifier/actions/review-model@%s # main x\n" % self.old
        gates = "      - uses: Greenbauer/vibe-verifier/actions/gates@%s # main x\n" % self.old
        return ("jobs:\n  review:\n    runs-on: x\n    steps:\n%s"
                "      - uses: anthropics/claude-code-action@%s # vX\n" % (step if model else gates, action_sha))

    def template_needs(self, action_sha):
        commit(self.source, {"actions/review-model/action.yml": "name: x\nruns:\n  using: composite\n",
                             "actions/gates/action.yml": "name: x\nruns:\n  using: composite\n",
                             "harnesses/review/review.yml": self.review_copy(action_sha)}, "review model needs a newer action")
        self.consumer("acme/app", stub_pinned_to(self.head()))

    def test_a_review_copy_pinning_a_different_review_action_from_the_template_holds_the_bump(self):
        # The model moves with the pin; the action that runs it moves only when the copy is copied again.
        self.template_needs("b" * 40)
        review = Path(self.fixtures) / "acme/app/.github/workflows/review.yml"
        review.write_text(self.review_copy("a" * 40))
        result = self.bump("--act", "--now")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("held: .github/workflows/review.yml pins anthropics/claude-code-action at aaaaaaaaaa, but %s's "
                      "harnesses/review/review.yml pins bbbbbbbbbb: copy it again first" % self.head()[:10], result.stdout)
        self.assertEqual(self.writes(), [])
        review.write_text(self.review_copy("b" * 40))
        current = self.bump("--act", "--now")
        self.assertEqual(current.returncode, 0, current.stdout + current.stderr)
        self.assertEqual(len(self.calls("PR")), 1)

    def test_a_review_copy_copied_again_at_the_commit_read_is_not_held(self):
        # A pull request that copies the review workflow again is judged by its own copy (--read-at), not by the
        # default branch's, so its dry run is not held for the hold it clears.
        self.template_needs("b" * 40)
        (Path(self.fixtures) / "acme/app/.github/workflows/review.yml").write_text(self.review_copy("a" * 40))
        self.assertEqual(self.bump().returncode, 1)
        at = Path(self.fixtures) / "acme/app/.at/c0ffee/.github/workflows"
        at.mkdir(parents=True)
        (at / "vibe-verifier.yml").write_text(stub_pinned_to(self.head()))
        (at / "review.yml").write_text(self.review_copy("b" * 40))
        result = self.bump("--read-at", "acme/app=c0ffee")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("held", result.stdout)
        self.assertIn("review.yml", result.stdout)  # its stale model pin is still planned

    def test_a_workflow_that_does_not_read_the_review_model_is_not_held_for_its_action_pin(self):
        # Only a copy that takes its model from actions/review-model needs the template's action.
        self.template_needs("b" * 40)
        (Path(self.fixtures) / "acme/app/.github/workflows/other.yml").write_text(self.review_copy("a" * 40, model=False))
        result = self.bump("--act", "--now")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls("PR")), 1)

    def test_a_target_without_the_review_template_holds_nothing(self):
        # A catalog commit from before the template (or a source that cannot show it) is no reason to hold.
        copy = self.review_copy("a" * 40)
        self.assertEqual(_pin_review.stale_review_action(_pin_bump.git, self.source, self.new, "review.yml", copy), [])


if __name__ == "__main__":
    unittest.main()
