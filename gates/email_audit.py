#!/usr/bin/env python3
"""Fail on layout defects in the HTML emails a repository sends, measured in a real browser at a phone's width and a
desktop's.

No QAE explorer opens an email: the ui-audit gate judges the pages a site serves, and a template that builds an email
(a cargo-ready digest, a notification) reaches a person's inbox without any browser having laid it out. A subscribed
app's digest email wrapped its item descriptions a word or two a line beside an empty row at a phone's width
(2026-12-11), and nothing measured it. So the repository renders each email it sends to an .html file, with sample data
(its own script: run by --render, or by a step before the gate), and this gate loads every file into the layout audit's
shell form (actions/qae-browser/ui-audit.js --offline), at 375 and 1280 pixels unless --width says otherwise, with every
rule actions/qae-browser/ui-audit-page.js lists. Offline, a remote image is not fetched and keeps the size its tag sets.

    --dir DIR           the rendered emails: every .html file under it, relative to the repository, is one email
    --render COMMAND    a shell command run from the repository root before the audit, which writes the emails into
                        DIR (VV_EMAIL_DIR in its environment); it must exit 0
    --width N           a window width to measure at (repeatable; default 375 and 1280)
    --timeout SECONDS   for the render and the audit together (default 600)
    --rules R[,R...]    judge only these rules (default: all)
    --allow REGEX       skip a finding whose element path or text matches (repeatable)
    --all               every finding blocks, not only those on copy the pull request adds

As in the ui-audit gate, a finding blocks only when the pull request adds the text of the element it names (copy-audit's
test, gates/_added_copy.py): new copy in a template, or the sample data a new email is rendered with. One on an email
the base already sent is listed as advisory, so a catalog bump that adds a rule never blocks unrelated work. Rows of
one table repeat a defect, so findings that differ only in which row are reported once, with a count.

It needs node and the catalog's browser toolchain with its chromium (actions/qae-browser installs both; on a laptop,
`node actions/qae-browser/ui-audit.js` installs the toolchain and chromium comes from `npx playwright install
chromium` in it). No .html file in DIR cannot run: a render step that wrote nothing would read as a clean inbox.
"""
import os
import re
import tempfile
import time
from pathlib import Path

from _added_copy import added_text
from _contract import CannotRun, run_gate
from _tools import run_tool
from ui_audit import NTH, finding, judged, read_lines

GATE = "email-audit"
HOOK = Path(__file__).resolve().parent.parent / "actions" / "qae-browser" / "ui-audit.js"
WIDTHS = [375, 1280]   # a phone's window, where an email is read most, and a desktop mail client's


def render(args, folder, timeout):
    """Run the repository's render command; a failure, or one that leaves no email, cannot run."""
    env = {**os.environ, "VV_EMAIL_DIR": folder}
    code, output = run_tool(["bash", "-c", args.render], args.repo, timeout, "the render command", env=env,
                            advice="Raise --timeout on the manifest line, or render fewer emails")
    if code != 0:
        raise CannotRun("the render command exited %d: %s" % (code, output.strip()[-2000:]))


def emails(folder):
    """Every .html file under `folder`, sorted, relative to it."""
    found = sorted(str(path.relative_to(folder)) for path in Path(folder).rglob("*.html") if path.is_file())
    if not found:
        raise CannotRun("no .html file in %s: render each email the repository sends there, with sample data" % folder)
    return found


def measure(folder, names, widths, timeout):
    """The audit's findings on every email at every width, each line's page the email's path under `folder`."""
    with tempfile.TemporaryDirectory() as scratch:
        record = os.path.join(scratch, "ui-audit.jsonl")
        urls = [Path(folder, name).resolve().as_uri() for name in names]
        command = ["node", str(HOOK), "--offline", "--record", record] + [arg for width in widths for arg in ("--width", str(width))] + urls
        try:
            code, output = run_tool(command, folder, timeout, "the layout audit", advice="Raise --timeout on the manifest line")
        except FileNotFoundError:
            raise CannotRun("node is not installed: the layout audit runs in node (actions/setup-node)")
        if code not in (0, 1):
            raise CannotRun("the layout audit could not open every email: %s" % output.strip()[-2000:])
        lines = read_lines(record, scratch)
    # The audit names a file: page by its URL (ui-audit.js's pageOf: the address less query and fragment, which a file
    # URL has none of); the email's path under DIR reads better and is the same on every runner.
    names_by_url = dict(zip(urls, names))
    for line in lines:
        line["page"] = names_by_url.get(line.get("page"), line.get("page"))
    return lines


def check(args):
    started = time.monotonic()
    folder = os.path.join(args.repo, args.dir)
    if args.render:
        os.makedirs(folder, exist_ok=True)
        render(args, os.path.abspath(folder), args.timeout)
    if not os.path.isdir(folder):
        raise CannotRun("--dir %s is not a directory: render the emails there first, or pass --render" % args.dir)
    left = args.timeout - (time.monotonic() - started)
    if left <= 0:
        raise CannotRun("the render command used the whole --timeout %ds" % args.timeout)
    lines = measure(folder, emails(folder), args.width or WIDTHS, left)
    rules = set(args.rules.split(",")) if args.rules else None
    allow = [re.compile(pattern) for pattern in args.allow or []]
    groups = {}
    for line in lines:
        if judged(line, [], rules, allow):
            key = (line.get("page"), line.get("width"), line.get("rule"), NTH.sub("", str(line.get("at"))), line.get("theme"))
            groups.setdefault(key, []).append(line)
    added = added_text(args) if groups and not args.all else ""
    return [finding(group, added, args.all) for group in groups.values()]


def add_arguments(parser):
    parser.add_argument("--dir", metavar="DIR", required=True)
    parser.add_argument("--render", metavar="COMMAND", default=None)
    parser.add_argument("--width", metavar="N", type=int, action="append")
    parser.add_argument("--timeout", metavar="SECONDS", type=int, default=600)
    parser.add_argument("--rules", metavar="R[,R...]", default=None)
    parser.add_argument("--allow", action="append", metavar="REGEX")
    parser.add_argument("--all", action="store_true")


if __name__ == "__main__":
    run_gate(GATE, __doc__, check, add_arguments)
