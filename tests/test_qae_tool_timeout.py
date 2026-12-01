"""The explore template bounds each browser call: claude-code-action hands Claude Code the job's
MCP_TOOL_TIMEOUT, and without it a call that never returns holds the explorer until the job is
cancelled with no verdict (harnesses/qae/README.md, "A browser call that never returns")."""
import re
import unittest

from helpers import ROOT

TEMPLATE = ROOT / "harnesses" / "qae" / "explore.yml"
NAVIGATION_LIMIT_MS = 60000   # playwright-mcp's own navigation limit: a call may legitimately take this long


def job(name):
    text = TEMPLATE.read_text()
    start = text.index("\n  %s:\n" % name)
    end = re.compile(r"^  [a-z][\w-]*:\n", re.MULTILINE).search(text, start + 1 + len(name) + 3)
    return text[start:end.start() if end else len(text)]


class BrowserCallLimit(unittest.TestCase):
    def setUp(self):
        self.explore = job("explore")

    def limit(self):
        match = re.search(r'^    env:\n(?:      .*\n)*?      MCP_TOOL_TIMEOUT: "(\d+)"$', self.explore, re.MULTILINE)
        self.assertIsNotNone(match, "the explore job's own env sets MCP_TOOL_TIMEOUT")
        return int(match.group(1))

    def test_the_explorer_runs_claude_code_under_the_job(self):
        self.assertIn("uses: anthropics/claude-code-action@", self.explore)

    def test_a_call_is_cut_off_well_before_the_job(self):
        minutes = int(re.search(r"^    timeout-minutes: (\d+)$", self.explore, re.MULTILINE).group(1))
        limit = self.limit()
        self.assertGreater(limit, NAVIGATION_LIMIT_MS)
        self.assertLessEqual(limit * 10, minutes * 60000, "ten hung calls still end before the job's limit")

    def test_the_limit_is_not_on_a_step(self):
        # claude-code-action reads env.MCP_TOOL_TIMEOUT from the job; a step-level copy is a second writer.
        self.assertEqual(len(re.findall(r"^ +MCP_TOOL_TIMEOUT:", self.explore, re.MULTILINE)), 1)


if __name__ == "__main__":
    unittest.main()
