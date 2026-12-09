"""Evidence anchors (gates/_anchors.py): a path may cross a Next.js route group `(group)` or a dynamic
segment `[id]`, and an anchor written in parentheses ends at its closing parenthesis. A consumer PR's
`ticket-proof:` lines, 2026-12-08: `(packages/web/app/(protected)/...test.tsx::...)` was read from after
the group's `)`, so the proof was "not in the tree". Driven through acceptance-verdict's command line,
plus the parser itself for exactly where an anchor ends."""
import os
import shutil
import tempfile
import time
import unittest

from helpers import gate, make_repo, write
from _anchors import anchors_in  # noqa: E402  (gates/, which helpers puts on the path)

GROUP = "packages/web/app/(protected)/money/bill-linking/changes-table.test.tsx"
DYNAMIC = "packages/web/app/(protected)/plans/[id]/page.test.tsx"
TITLE = "shows the plan and its amendments"
BODY = "## Why\n\nx\n\n## Acceptance criteria\n\n- An expired invite is rejected\n- A fresh invite is accepted\n"
NONE = "## Why\n\nx\n\n## Acceptance criteria\n\n- None: no visible change\n"
TICKET = "# A ticket\n\n## Acceptance criteria\n\n- The changes table lists each change\n"


class Parse(unittest.TestCase):
    def test_a_route_group_path_is_read_whole_and_the_wrapping_parenthesis_stays_out(self):
        line = "ticket-proof: TC2 -- no browser sees it (%s::%s)" % (GROUP, TITLE)
        [anchor] = anchors_in(line)
        self.assertEqual((anchor.path, anchor.title), (GROUP, TITLE))
        [anchor] = anchors_in("shown (%s:12-20) and more" % DYNAMIC)
        self.assertEqual((anchor.path, anchor.start, anchor.end), (DYNAMIC, 12, 20))
        [anchor] = anchors_in("(app/[[...slug]]/page.test.tsx::renders every page)")
        self.assertEqual((anchor.path, anchor.title), ("app/[[...slug]]/page.test.tsx", "renders every page"))
        # A parallel-route slot and an intercepting route (the review of this change, 2026-12-08).
        [anchor] = anchors_in("app/@modal/(.)photo/[id]/page.test.tsx::opens the photo")
        self.assertEqual(anchor.path, "app/@modal/(.)photo/[id]/page.test.tsx")
        for path in ("app/(..)(..)photo/page.test.tsx", "app/(..)photo/page.test.tsx", "app/(...)photo/page.test.tsx",
                     "app/[...slug]/page.test.tsx", "pages/posts/[id].test.tsx", "src/pages/blog/[slug].astro", "[id].test.tsx"):
            [anchor] = anchors_in("(%s:3)" % path)
            self.assertEqual((anchor.path, anchor.start), (path, 3))

    def test_a_plain_anchor_reads_as_before(self):
        [anchor] = anchors_in("rejected (e2e/signup.spec.ts::rejects an expired invite)")
        self.assertEqual((anchor.path, anchor.title), ("e2e/signup.spec.ts", "rejects an expired invite"))
        # A bracketed segment glued to a word before it is prose, not a path: as on main, the path starts after it.
        self.assertEqual([anchor.path for anchor in anchors_in("call(protected)/x.test.tsx:3")], ["x.test.tsx"])


    def test_a_long_line_reads_in_well_under_a_second(self):
        # The lookahead is bounded at MAX_ANCHOR_PATH: without the bound this line took 8 seconds, and a gate reads
        # every line a model wrote. The limit is generous, so a slow runner does not fail it.
        line = "(.)" * 13000
        started = time.monotonic()
        self.assertEqual(anchors_in(line), [])
        self.assertEqual([anchor.path for anchor in anchors_in(line + " x.test.tsx:1")], ["x.test.tsx"])
        self.assertLess(time.monotonic() - started, 4)


class Resolve(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self, {GROUP: "it('lists each change once', () => {})\n",
                                     DYNAMIC: "test('%s', () => {})\n" % TITLE,
                                     "lib/money.test.ts": "it('lists each change once', () => {})\n"})
        self.work = tempfile.mkdtemp(prefix="vv-anchors-")
        self.addCleanup(shutil.rmtree, self.work, True)

    def verdict_gate(self, body, verdict, *extra):
        write(self.work, {"body.md": body, "verdict.md": verdict, "ticket.md": TICKET})
        return gate("acceptance-verdict", self.repo, "--criteria", os.path.join(self.work, "body.md"),
                    "--verdict", os.path.join(self.work, "verdict.md"), *extra)

    def test_a_verdict_anchor_resolves_under_a_route_group_and_a_dynamic_segment(self):
        verdict = ("acceptance-check: AC1 -- PASS -- %s::%s\n"
                   "acceptance-check: AC2 -- PASS -- shown (%s:1)\n" % (DYNAMIC, TITLE, DYNAMIC))
        result = self.verdict_gate(BODY, verdict)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Only the group is new: a path that does not exist still fails, named whole.
        result = self.verdict_gate(BODY, verdict.replace("(protected)", "(public)"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("packages/web/app/(public)/plans/[id]/page.test.tsx is not in the tree", result.stdout)

    def test_a_ticket_proof_in_parentheses_resolves_under_a_route_group(self):
        ticket = ("--ticket", os.path.join(self.work, "ticket.md"))
        proof = "\nticket-proof: TC1 -- no browser needed (%s::lists each change once)\n" % GROUP
        result = self.verdict_gate(NONE + proof, "", *ticket)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("TC1 is proven by a test the pull request names, not walked", result.stdout)
        # A plain path beside it resolves the same way, and a title the file lacks still fails.
        self.assertEqual(self.verdict_gate(NONE + proof.replace(GROUP, "lib/money.test.ts"), "", *ticket).returncode, 0)
        result = self.verdict_gate(NONE + proof.replace("once", "twice"), "", *ticket)
        self.assertEqual(result.returncode, 1)
        self.assertIn('the title "lists each change twice" is not in %s' % GROUP, result.stdout)


if __name__ == "__main__":
    unittest.main()
