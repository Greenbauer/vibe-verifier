"""Viewport widths for pages that are not HTML: the widths hook (actions/qae-browser/widths.js) records such a page's
type instead of resizing it, and `qae-artifacts --widths` holds a criterion whose step screenshots all showed such
pages to no width, while an HTML step beside them still needs its captures. A consumer's criterion about an API
(2026-12-16) opened two large JSON responses, whose 375 pixel captures outlasted the hook's time limit."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import gate, make_repo, png, write
from test_qae_artifacts import CLEAN_REQUESTS, session_with


class NotHtml(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self, {"README.md": "x\n"})
        self.root = tempfile.mkdtemp(prefix="vv-qae-")
        self.addCleanup(shutil.rmtree, self.root, True)
        write(self.root, {
            "qae/AC1.md": "- step 1: opened / at 1280 -> the nav\n- step 2: resized to 375 -> the menu button\n",
            "qae/AC2.md": "- step 1: opened the options URL -> JSON\n- step 2: opened it without recordId -> JSON\n",
            "console-1.log": "", "session-1/session.md": session_with(CLEAN_REQUESTS),
        })
        for name, width, height in (("AC1-step-1", 1280, 1), ("AC1-step-2", 375, 1), ("AC2-step-1", 1280, 3),
                                    ("AC2-step-2", 1280, 4)):
            Path(self.root, "qae", name + ".png").write_bytes(png(width, height))

    def not_html(self, shot, url="https://site.example/api/options", requested=True):
        """The hook found `shot`'s page at `url` was no HTML document and recorded its type instead of capturing it;
        the harness's network record lists the request to it unless `requested` is false."""
        digest = hashlib.sha256(Path(self.root, "qae", shot + ".png").read_bytes()).hexdigest()
        with open(Path(self.root, "widths.jsonl"), "a") as record:
            record.write(json.dumps({"shot": digest, "not_html": "application/json", "url": url}) + "\n")
        if requested:
            with open(Path(self.root, "network-1-pages.log"), "a") as network:
                network.write("%d. [GET] %s?recordId=7 => [200] OK {application/json}\n" % (int(shot[-1]), url))

    def run_gate(self):
        return gate("qae-artifacts", self.repo, "--artifacts", self.root, "--widths", "1280,375")

    def test_a_criterion_whose_steps_all_showed_json_is_held_to_no_width(self):
        self.not_html("AC2-step-1")
        self.not_html("AC2-step-2")
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_without_the_hooks_record_the_same_criterion_is_refused(self):
        result = self.run_gate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("qae/AC2.md: no step screenshot 375 pixels wide (its widths: 1280)", result.stdout)

    def test_a_record_whose_address_the_network_record_never_requested_exempts_nothing(self):
        # A line alone, written by anything else that writes under the evidence, is not the hook's word.
        self.not_html("AC2-step-1", requested=False)
        self.not_html("AC2-step-2", url="https://site.example/", requested=False)
        result = self.run_gate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("qae/AC2.md: no step screenshot 375 pixels wide (its widths: 1280)", result.stdout)

    def test_a_record_naming_a_page_the_run_loaded_as_html_exempts_nothing(self):
        # The address was loaded, but as an HTML page: a line naming it is not the hook's record of a JSON page.
        with open(Path(self.root, "network-1-pages.log"), "a") as network:
            network.write("1. [GET] https://site.example/ => [200] OK\n2. [GET] https://site.example/list => [200] OK {text/html}\n")
        self.not_html("AC2-step-1", url="https://site.example/", requested=False)
        self.not_html("AC2-step-2", url="https://site.example/list", requested=False)
        result = self.run_gate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("qae/AC2.md: no step screenshot 375 pixels wide (its widths: 1280)", result.stdout)

    def test_an_html_step_beside_a_json_step_still_needs_its_375_shot(self):
        self.not_html("AC2-step-2")
        result = self.run_gate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("qae/AC2.md: no step screenshot 375 pixels wide (its widths: 1280)", result.stdout)
        self.assertNotIn("qae/AC1.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
