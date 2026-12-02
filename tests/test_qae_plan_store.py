"""actions/ticket's plan store: a `[plan:<id>]` marker in a pull request's title or body makes a plan the consumer's
plan store answers (`GET <endpoint>/plans/<id>`), with its amendments, part of the ticket's criteria. Driven through
the action's script against a plan store served on localhost."""
import http.server
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from helpers import ROOT, clean_env, runner, write
from test_qae_ticket import BODY, workdir


STORED_PLAN = ("# Show prices in euros\n\n## Goal\n\n- Not a criterion: the goal\n\n## Acceptance criteria\n\n"
               "1. Prices show in euros on the shop page.\n2. The checkout total matches the cart,\n   tax included.\n"
               "3. Unit tests cover the euro formatter.\n\n## Test steps\n\n1. Not a criterion either\n\n"
               "## Acceptance (to be carried into the PR)\n\n- A refund shows in euros\n")
AMENDED = {"body": "## Amendment 1: rounding\n\nRound to the cent.\n\n**Added acceptance criteria**\n"
                   "4. A price of 1.005 shows as 1.01.\n5. The PDF uses the same rounding.\n\n**Out of scope**\n- Not this\n"}
PLAIN_AMENDMENT = {"body": "Also show the currency code\nbeside every total."}
PLAN_ID = "5d2e1d27-1c19-4f5f-a5be-99f64acddd0a"
OTHER = "a8f1bf53-0a04-4d73-8ebd-57bffa15257d"


class PlanStore(unittest.TestCase):
    """actions/ticket: a `[plan:<id>]` marker in the title or body makes a plan in the consumer's plan store, with
    its amendments, part of the ticket; a plan the step cannot read fails, never "no ticket"."""

    def setUp(self):
        self.plans, self.seen = {}, []
        test = self

        class Store(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.seen.append((self.path, self.headers.get("Authorization")))
                plan = test.plans.get(self.path.rsplit("/", 1)[-1])
                status = 200 if plan is not None and self.headers.get("Authorization") == "Bearer secret" else 404
                body = json.dumps(plan if status == 200 else {"error": "not found"}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Store)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.endpoint = "http://127.0.0.1:%d/api/v1" % self.server.server_port
        self.work = workdir(self)

    def run_ticket(self, body, title="", token="secret", endpoint=None, summary=False):
        write(self.work, {"body.md": body})
        out = os.path.join(self.work, "ticket.md")
        if os.path.exists(out):
            os.remove(out)
        env = clean_env({"VV_PLANS_TOKEN": token})
        if summary:
            env["GITHUB_STEP_SUMMARY"] = os.path.join(self.work, "summary.md")
        result = subprocess.run([sys.executable, str(ROOT / "actions" / "ticket" / "ticket.py"), "--body",
                                 os.path.join(self.work, "body.md"), "--repo", "o/r", "--base", "b" * 40, "--out", out,
                                 "--title", title, "--plans-endpoint", self.endpoint if endpoint is None else endpoint],
                                capture_output=True, text=True, env=env)
        return result, (Path(out).read_text() if os.path.exists(out) else None)

    def criteria(self, text):
        return text[text.index("## Acceptance criteria"):].splitlines()[2:]

    def test_a_title_that_starts_with_a_dash_reaches_the_step_as_the_title(self):
        # Run as the action runs it: its folded `run:` line, with the title in $VV_TITLE. A title with no space
        # after its dash once reached argparse as an option, and the step failed instead of reading the marker.
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": []}
        write(self.work, {"body.md": BODY})
        out = os.path.join(self.work, "ticket.md")
        run = " ".join((ROOT / "actions" / "ticket" / "action.yml").read_text().split("run: >-", 1)[1].split())
        env = clean_env({"GITHUB_ACTION_PATH": str(ROOT / "actions" / "ticket"),
                         "VV_BODY": os.path.join(self.work, "body.md"), "VV_OUT": out, "VV_REPO": "o/r",
                         "VV_BASE": "b" * 40, "VV_NAMES": "", "VV_TITLE": "-WIP[plan:%s]" % PLAN_ID,
                         "VV_PLANS_ENDPOINT": self.endpoint, "VV_PLANS_TOKEN": "secret"})
        result = subprocess.run(["bash", "--noprofile", "--norc", "-c", run], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("- Prices show in euros on the shop page.", self.criteria(Path(out).read_text()))

    def test_the_plans_acceptance_sections_and_each_amendment_are_the_ticket(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [AMENDED, PLAIN_AMENDMENT]}
        result, text = self.run_ticket(BODY, title="Euro prices [plan:%s]" % PLAN_ID.upper(), summary=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.criteria(text), [
            "- Prices show in euros on the shop page.", "- The checkout total matches the cart, tax included.",
            "- Unit tests cover the euro formatter.", "- A refund shows in euros",
            "- A price of 1.005 shows as 1.01.", "- The PDF uses the same rounding.",
            "- Amendment 2: Also show the currency code beside every total."])
        self.assertEqual(self.seen, [("/api/v1/plans/%s" % PLAN_ID, "Bearer secret")])
        self.assertIn("ticket: 7 criteria", result.stdout)
        self.assertIn("- TC3: Unit tests cover the euro formatter.\n", Path(self.work, "summary.md").read_text())
        # The criteria job reads them as TC1-TC7 beside the body's AC1.
        write(self.work, {"pr-body.md": BODY})
        read = runner("criteria", os.path.join(self.work, "pr-body.md"), "--ticket", os.path.join(self.work, "ticket.md"))
        self.assertEqual(read.stdout.splitlines()[0], "criteria: 8", read.stdout + read.stderr)

    def test_a_body_marker_and_an_amendments_criteria_heading_are_read_too(self):
        heading = {"body": "## Amendment 1\n\nWhy it changed.\n\n### Acceptance criteria\n\n- Totals round to the cent\n\n"
                           "### Notes\n\n- not a criterion\n"}
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [heading]}
        result, text = self.run_ticket(BODY + "\nImplements [plan:%s].\n" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.criteria(text)[-2:], ["- A refund shows in euros", "- Totals round to the cent"])

    def test_a_marker_in_a_fence_or_a_comment_names_no_plan_and_no_store_reads_none(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": []}
        for body in ("```\n[plan:%s]\n```\n" % PLAN_ID, "<!-- [plan:%s] -->\n" % PLAN_ID):
            self.assertEqual(self.run_ticket(body)[1], "", body)
        # A consumer that names no store reads no plan, whatever the body says.
        result, text = self.run_ticket("[plan:%s]\n" % PLAN_ID, endpoint="")
        self.assertEqual((result.returncode, text), (0, ""), result.stderr)
        self.assertEqual(self.seen, [])

    def test_a_split_off_lines_plan_is_another_owners_and_not_read(self):
        # `Split off: <IDs> -> [plan:<id>]` gives the proof audit's requirements to that plan (gates/_proof_requirements.py).
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": []}
        result, text = self.run_ticket(BODY + "\nSplit off: PL-3 -> [plan:%s]\n" % OTHER, title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.seen, [("/api/v1/plans/%s" % PLAN_ID, "Bearer secret")])
        result, text = self.run_ticket("Split off: PL-2 -> [plan:%s]\n" % OTHER)
        self.assertEqual((result.returncode, text), (0, ""), result.stderr)
        self.assertEqual(len(self.seen), 1)

    def test_a_split_off_requirement_is_listed_as_split_and_gets_no_criterion(self):
        # The proof audit cuts STORED_PLAN into PL-1 (the goal), PL-2..PL-4 (the Acceptance items), PL-5 (Test steps),
        # PL-6 (the refund), and AMENDED into AM1-1 (Round to the cent.), AM1-2 and AM1-3 (its added criteria).
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [AMENDED, PLAIN_AMENDMENT]}
        body = BODY + "\nSplit off: PL-2, AM1-2, AM2-1 -> [plan:%s]\n" % OTHER
        result, text = self.run_ticket(body, title="[plan:%s]" % PLAN_ID, summary=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ticket: 4 criteria", result.stdout)
        criteria = text.split("## Acceptance criteria\n\n", 1)[1].split("\n## Split off\n\n")
        self.assertEqual(criteria[0].splitlines(), [
            "- The checkout total matches the cart, tax included.", "- Unit tests cover the euro formatter.",
            "- A refund shows in euros", "- The PDF uses the same rounding."])
        self.assertEqual(criteria[1].splitlines(), [
            "- PL-2 split to [plan:%s]: Prices show in euros on the shop page." % OTHER,
            "- AM1-2 split to [plan:%s]: A price of 1.005 shows as 1.01." % OTHER,
            "- AM2-1 split to [plan:%s]: Amendment 2: Also show the currency code beside every total." % OTHER])
        summary = Path(self.work, "summary.md").read_text()
        self.assertIn("- TC1: The checkout total matches the cart, tax included.\n", summary)
        self.assertIn("- PL-2 split to [plan:%s]: Prices show in euros on the shop page.\n" % OTHER, summary)
        # The criteria job walks four ticket criteria beside the body's AC1, and says where the split ones went.
        write(self.work, {"pr-body.md": body})
        read = runner("criteria", os.path.join(self.work, "pr-body.md"), "--ticket", os.path.join(self.work, "ticket.md"))
        self.assertEqual(read.stdout.splitlines()[0], "criteria: 5", read.stdout + read.stderr)
        self.assertIn("AM2-1 split to [plan:%s], not walked" % OTHER, read.stdout)

    def test_a_requirement_no_split_off_line_names_keeps_its_criterion(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [AMENDED, PLAIN_AMENDMENT]}
        # AM1-1 is only part of amendment 1, so its added criteria stay; amendment 2 is split whole or not at all.
        result, text = self.run_ticket(BODY + "\nSplit off: AM1-1 -> #12\n", title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ticket: 7 criteria", result.stdout)
        self.assertNotIn("## Split off", text)
        self.assertIn("- Amendment 2: Also show the currency code beside every total.", text)

    def test_a_ticket_whose_every_criterion_is_split_off_declares_none(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": []}
        result, text = self.run_ticket(BODY + "\nSplit off: PL-2, PL-3, PL-4, PL-6 -> #12\n", title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- None: every criterion of the ticket is split off to another owner (below)\n", text)
        self.assertIn("ticket: 0 criteria", result.stdout)
        write(self.work, {"pr-body.md": BODY})
        read = runner("criteria", os.path.join(self.work, "pr-body.md"), "--ticket", os.path.join(self.work, "ticket.md"))
        self.assertEqual(read.stdout.splitlines()[0], "criteria: 1", read.stdout + read.stderr)

    def test_a_split_off_line_the_proof_audit_refuses_fails_here_too(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": []}
        for line, says in (("Split off: PL-99 -> #12", "no plan this pull request names in the plan store defines PL-99"),
                           ("Split off: PL-2 -> somewhere", "is not a split-off line"),
                           ("Split off: PL-2 -> [plan:%s]" % PLAN_ID, "which is this pull request or the plan it implements")):
            result, _ = self.run_ticket(BODY + "\n%s\n" % line, title="[plan:%s]" % PLAN_ID)
            self.assertEqual(result.returncode, 2, line)
            self.assertIn(says, result.stderr)

    def test_a_plan_with_no_acceptance_heading_is_walked_on_its_whole_wording(self):
        # A consumer's plan written with "## User-facing flow" and "## Test" and no Acceptance heading was refused
        # (2026-11-02), so its pull request could never pass QAE.
        plan = ("# Euro prices box\n\nAdd a box\nto the shop page.\n\n## User-facing flow\n"
                "1. A currency dropdown.\n   - Default is Euro.\n2. Four totals.\n\n## Background\n\n"
                "- Not a criterion: an aside\n\n<!-- a note -->\n\n## Test\n\nThe box loads with Euro.\n")
        self.plans[PLAN_ID] = {"planMarkdown": plan, "amendments": [PLAIN_AMENDMENT]}
        result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.criteria(text), [
            "- Add a box to the shop page.", "- A currency dropdown. Default is Euro.",
            "- Four totals.", "- The box loads with Euro.",
            "- Amendment 1: Also show the currency code beside every total."])
        self.assertIn("ticket: 5 criteria", result.stdout)

    def test_an_amendment_that_replaces_a_plan_criterion_is_graded_in_its_place(self):
        # 2026-11-05: a consumer's requester asked for one invite form in place of the plan's "invite or create
        # account" choice, and with amendments only adding criteria, QAE kept failing the overridden one.
        replacing = {"body": "Show one total, not two.\n\nReplaces plan criterion 2.\n\n**Acceptance criteria**\n"
                             "- The checkout shows one total, tax included.\n"}
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [replacing, PLAIN_AMENDMENT]}
        result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID, summary=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.criteria(text), [
            "- Prices show in euros on the shop page.",
            "- Amendment 1, in place of plan criterion 2: The checkout shows one total, tax included.",
            "- Unit tests cover the euro formatter.", "- A refund shows in euros",
            "- Amendment 2: Also show the currency code beside every total."])
        self.assertIn("- TC3: Unit tests cover the euro formatter.\n", Path(self.work, "summary.md").read_text())

    def test_the_newest_amendment_to_replace_a_criterion_wins_and_a_fenced_line_replaces_nothing(self):
        older = {"body": "Replaces plan criteria 1 and 3.\n\n**Acceptance criteria**\n- Prices show in euros or pounds."}
        newer = {"body": "replaces plan criterion 1\n\nPrices show in the shopper's currency."}
        fenced = {"body": "An example:\n\n```\nReplaces plan criterion 4.\n```\n"}
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [older, newer, fenced]}
        result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.criteria(text), [
            "- Amendment 2, in place of plan criterion 1: Prices show in the shopper's currency.",
            "- The checkout total matches the cart, tax included.",
            "- Amendment 1, in place of plan criterion 3: Prices show in euros or pounds.", "- A refund shows in euros",
            "- Amendment 3: An example: ``` Replaces plan criterion 4. ```"])

    def test_a_replacement_written_as_a_list_item_or_in_bold_is_read_and_a_garbled_one_fails(self):
        for line in ("- Replaces plan criterion 2.", "**Replaces plan criterion 2.**", "Replaces plan criterion #2:",
                     "## Replaces plan criterion 2", "> Replaces plan criterion 2."):
            body = "%s\n\n**Acceptance criteria**\n- One total.\n" % line
            self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [{"body": body}]}
            result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID)
            self.assertEqual(result.returncode, 0, line + result.stderr)
            self.assertEqual(self.criteria(text)[1], "- Amendment 1, in place of plan criterion 2: One total.", line)
            self.assertEqual(len(self.criteria(text)), 4, line)
        # Two at once, with an Oxford comma; the line alone retires what it names.
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN,
                               "amendments": [{"body": "Replaces plan criteria 1, 2, and 3.\n\n**Acceptance criteria**\n"
                                                       "- One price line.\n"}, {"body": "Replaces plan criterion 4."}]}
        result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.criteria(text), ["- Amendment 1, in place of plan criteria 1 and 2 and 3: One price line."])
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN,
                               "amendments": [{"body": "Replaces plan criterion two.\n\n- One total."}]}
        result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 2)
        self.assertIn("amendment 1: its line `Replaces plan criterion two.` names no plan criterion", result.stderr)
        self.assertIsNone(text)

    def test_a_replaces_line_in_the_pull_request_body_retires_nothing(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": []}
        result, text = self.run_ticket(BODY + "\nReplaces plan criterion 2.\n", title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- The checkout total matches the cart, tax included.", self.criteria(text))
        self.assertIn("ticket: 4 criteria", result.stdout)

    def test_an_amendment_that_replaces_a_criterion_the_plan_lacks_fails(self):
        self.plans[PLAN_ID] = {"planMarkdown": STORED_PLAN, "amendments": [{"body": "Replaces plan criterion 9.\n\n- x"}]}
        result, text = self.run_ticket(BODY, title="[plan:%s]" % PLAN_ID)
        self.assertEqual(result.returncode, 2)
        self.assertIn("amendment 1 replaces plan criterion 9, and the plan has 4", result.stderr)
        self.assertIsNone(text)

    def test_a_plan_the_step_cannot_read_fails(self):
        self.plans[PLAN_ID] = {"planMarkdown": "# A plan\n\n## Background\n\n- an aside only\n", "amendments": []}
        other = "a8f1bf53-0a04-4d73-8ebd-57bffa15257d"
        for body, token, says in (("[plan:%s]" % PLAN_ID, "secret", "has no Acceptance item, list item or paragraph to walk"),
                                  ("[plan:%s]" % other, "secret", "the plan store answered 404"),
                                  ("[plan:%s]" % PLAN_ID, "", "the step has no token for the plan store"),
                                  ("[plan:%s]" % PLAN_ID, "wrong", "the plan store answered 404")):
            result, text = self.run_ticket(body + "\n", token=token)
            self.assertEqual(result.returncode, 2, says)
            self.assertIn(says, result.stderr)
            self.assertIsNone(text, says)
        # Only an http(s) store is read: a file:// endpoint is refused before any read.
        result, text = self.run_ticket("[plan:%s]\n" % PLAN_ID, endpoint="file:///etc/passwd")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not an http(s) URL", result.stderr)
