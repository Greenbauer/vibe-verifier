#!/usr/bin/env python3
"""Whether a pull request is a draft now, read from GitHub when the job runs, not from the event.

A workflow that skips its slow jobs on a draft usually reads `github.event.pull_request.draft`. That
is the pull request as it was when the event happened, and GitHub can deliver an event minutes late.
In one consumer a push made while the pull request was a draft reached Actions after "ready for
review" had already run the tests: its payload still said draft, so its run skipped them, and the
skipped checks, newer than the real ones, became the head's result (docs/features/pr-draft.md).

    decide --repo <owner/name> [--pr <n>] [--event-draft <true|false>]

It writes two step outputs, `draft` (true or false) and `reason` (one line). `draft` is true only
when GitHub says the pull request is a draft now. No pull request (a push, a schedule, a dispatch),
a read that fails, or an answer without a true-or-false `draft` gives false, with a warning for the
last two: when in doubt the jobs run, since running them on a draft costs a runner and skipping
them on a ready pull request costs its result. --event-draft is the event's own flag, used only to
say so when GitHub's answer now differs from it. Exit 0 with either answer.

Reads go through `gh` with the token in GH_TOKEN, which needs `pull-requests: read`.
"""
import argparse
import json
import os
import subprocess
import sys

TITLE = "Pull request draft"


def annotation(level, message):
    return "::%s title=%s::%s" % (level, TITLE, " ".join(message.split()).replace("%", "%25"))


def live_draft(repo, number):
    """(draft, why-unread). draft is None when GitHub gave no true-or-false answer."""
    try:
        result = subprocess.run(["gh", "api", "repos/%s/pulls/%s" % (repo, number)], capture_output=True, text=True)
    except OSError as error:
        return None, "gh could not be run: %s" % error
    if result.returncode != 0:
        return None, "GitHub did not answer the read of pull request #%s: %s" % (
            number, (result.stderr.strip() or "gh api failed").splitlines()[-1])
    try:
        draft = json.loads(result.stdout).get("draft")
    except (ValueError, AttributeError):
        return None, "GitHub's answer for pull request #%s was not a pull request" % number
    if not isinstance(draft, bool):
        return None, "GitHub's answer for pull request #%s has no true-or-false draft" % number
    return draft, ""


def decide(args):
    """(draft, reason, level) of the annotation."""
    if not args.pr:
        return False, "no pull request is named, so there is no draft to skip", "notice"
    draft, unread = live_draft(args.repo, args.pr)
    if draft is None:
        return False, unread + "; the jobs run as for a ready pull request", "warning"
    now = "a draft" if draft else "ready for review"
    if args.event_draft in ("true", "false") and (args.event_draft == "true") != draft:
        then = "a draft" if args.event_draft == "true" else "ready for review"
        return draft, "pull request #%s is %s now; the event that started this run said %s" % (args.pr, now, then), "notice"
    return draft, "pull request #%s is %s" % (args.pr, now), "notice"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    deciding = commands.add_parser("decide")
    deciding.add_argument("--repo", required=True)
    deciding.add_argument("--pr", default="", help="the pull request this run is about; none is not a draft")
    deciding.add_argument("--event-draft", default="", help="the event's own draft flag, only to report a difference")
    args = parser.parse_args(argv)
    draft, reason, level = decide(args)
    print(annotation(level, reason))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write("draft=%s\nreason=%s\n" % (str(draft).lower(), " ".join(reason.split())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
