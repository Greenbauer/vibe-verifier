"""Viewport widths in a QAE run, as the qae-artifacts gate judges them (its rule 6): each criterion's step screenshots,
with the captures the browser's page hook took of them at the run's other widths (actions/qae-browser/widths.js), must
include one of each width `--widths` declares; and its rule 1, that every step line has its screenshot. Split from
qae_artifacts.py, which reads the rest of the run's evidence."""
import argparse
import glob
import hashlib
import json
import os
import re

from _acceptance import named_references, png_size
from _contract import Finding
from _refusals import read
from _retry import REQUEST

# A page load the harness's network record (actions/qae-browser/console-pages.js) shows answered with a media type that
# is not HTML: "12. [GET] https://site.example/api/items => [200] OK {application/json}".
NOT_HTML_LOAD = re.compile(r"=> \[[0-9]{3}\][^{}]* \{(?![^}]*html)[a-z0-9.+-]+/[a-z0-9.+-]+\}\s*$")

STEP_LINE = re.compile(r"^[ \t]*-[ \t]+step[ \t]+(?P<k>[0-9]+):", re.IGNORECASE)


def relative(path, root):
    return os.path.relpath(path, root).replace(os.sep, "/")


def harness_captures(root):
    """{digest of an explorer screenshot: {width of each capture the harness took of it}}, from widths.jsonl
    (actions/qae-browser/widths.js); a capture counts only when its file, beside its record, is a PNG that many pixels
    wide. One explorer of a split run leaves its record and captures under shard-<n>/ (the explore templates' step
    that moves every file but a criterion's own there), and its step screenshots at the root: each record is read
    where it is."""
    captures = {}
    for record in records(root):
        for shot, width in record_captures(root, record):
            captures.setdefault(shot, set()).add(width)
    return captures


def records(root):
    return [os.path.join(root, "widths.jsonl")] + sorted(glob.glob(os.path.join(root, "shard-*", "widths.jsonl")))


def not_html(root):
    """{digest of an explorer screenshot of a page that is not an HTML document}: the hook records such a page's type and
    address instead of capturing it (a JSON response, as Chrome shows one, has no layout to see at another width, and a
    large one outlasted the capture's time limit: a consumer's API responses, 2026-12-16). A record counts only when the
    run's network record (network-*.log, the harness's own) shows its address loaded as a page answered with a type
    that is not HTML: a line naming an ordinary page the run loaded exempts no criterion."""
    loaded = not_html_loads(root)
    return {entry["shot"] for entry in record_entries(root)
            if isinstance(entry.get("not_html"), str) and isinstance(entry.get("shot"), str) and entry.get("url") in loaded}


def not_html_loads(root):
    """The addresses, without query or fragment, the run's network record shows loaded as pages answered with a type
    that is not HTML."""
    return {re.split(r"[?#]", match.group("url"), maxsplit=1)[0]
            for path in glob.glob(os.path.join(root, "network-*.log"))
            for line in read(path).splitlines()
            for match in [REQUEST.search(line)] if match and NOT_HTML_LOAD.search(line)}


def record_entries(root):
    """Each JSON object line of the run's widths.jsonl records."""
    entries = []
    for record in records(root):
        for line in read(record).splitlines() if os.path.isfile(record) else []:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
    return entries


def record_captures(root, record):
    """(digest, width) per capture one widths.jsonl lists whose file, beside it and inside `root`, is a PNG that wide."""
    base, found = os.path.dirname(record), []
    for line in read(record).splitlines() if os.path.isfile(record) else []:
        try:
            entry = json.loads(line)
            shot, width, path = entry["shot"], int(entry["width"]), os.path.normpath(os.path.join(base, entry["file"]))
        except (ValueError, KeyError, TypeError):
            continue
        inside = path.startswith(os.path.join(os.path.normpath(root), ""))
        size = png_size(path) if inside and os.path.isfile(path) else None
        if size and size[0] == width:
            found.append((shot, width))
    return found


def screenshot_widths(root, log, captures, plain=frozenset()):
    """({widths of the step screenshots of one log and of the harness's captures of them}, [findings for the
    screenshots that are not PNGs], whether every step screenshot showed a page that is not HTML). A screenshot whose
    digest is in `plain` showed such a page: its width counts for nothing, and a criterion of such steps alone is held
    to no width."""
    stem, seen, findings, html, other = os.path.basename(log)[:-3], set(), [], False, False
    for k in (m.group("k") for m in map(STEP_LINE.match, read(log).splitlines()) if m):
        shot = os.path.join(root, "qae", "%s-step-%s.png" % (stem, k))
        if not os.path.isfile(shot) or os.path.getsize(shot) == 0:
            continue  # already a finding: the step has no screenshot
        size = png_size(shot)
        if size is None:
            findings.append(Finding("step %s's screenshot is not a PNG, so its width cannot be read" % k, relative(log, root)))
            continue
        with open(shot, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        if digest in plain:
            other = True
            continue
        html = True
        seen.add(size[0])
        seen |= captures.get(digest, set())
    return seen, findings, other and not html


def widths_findings(root, widths, logs):
    """A finding per criterion step log whose step screenshots, with the harness's captures of them, miss a declared
    width."""
    findings, captures, plain = [], harness_captures(root), not_html(root)
    for log in logs:
        seen, unreadable, plain_only = screenshot_widths(root, log, captures, plain)
        findings += unreadable
        missing = [width for width in widths if width not in seen]
        if missing and not plain_only:
            findings.append(Finding("no step screenshot %s pixels wide (its widths: %s): the browser's widths hook "
                                    "(actions/qae-browser/widths.js) captures each screenshot at the other widths in "
                                    "qae-inputs/widths, except while a popup is open or a text field holds unsent input, and holds a page "
                                    "that is not HTML (a JSON response) to no width; "
                                    "a browser without it needs the "
                                    "explorer to check the criterion's end state at each" % (
                                        " or ".join(map(str, missing)), ", ".join(map(str, sorted(seen))) or "none"),
                                    relative(log, root)))
    return findings + partial_audits(root, logs)


def partial_audits(root, logs):
    """A note, never blocking, per step whose capture at a width the layout audit ran out of time on: the hook kept the
    capture and checked only the page-scroll rule there (widths.js MEASURE_WAIT, `"audit": "page-scroll only"`), so a
    person can see which steps the rest of the audit did not measure at that width."""
    cut = page_scroll_only(root)
    notes = []
    for log in logs if cut else []:
        for k, digest in step_digests(root, log):
            for width in sorted(cut.get(digest, ())):
                notes.append(Finding("step %s at %d pixels: the layout audit ran out of time, so only the page-scroll rule "
                                     "was checked there (widths.jsonl \"audit\": \"page-scroll only\"); look at its "
                                     "capture for overlap or clipping" % (k, width), relative(log, root), advisory=True))
    return notes


def page_scroll_only(root):
    """{digest of an explorer screenshot: {width of each capture of it whose layout audit ran out of time}}."""
    cut = {}
    for entry in record_entries(root):
        if entry.get("audit") == "page-scroll only" and isinstance(entry.get("shot"), str) and isinstance(entry.get("width"), int):
            cut.setdefault(entry["shot"], set()).add(entry["width"])
    return cut


def step_digests(root, log):
    """(k, sha256 of qae/<log stem>-step-k.png) per `- step k:` line of `log` whose screenshot exists."""
    stem, found = os.path.basename(log)[:-3], []
    for k in (m.group("k") for m in map(STEP_LINE.match, read(log).splitlines()) if m):
        shot = os.path.join(root, "qae", "%s-step-%s.png" % (stem, k))
        if os.path.isfile(shot):
            with open(shot, "rb") as handle:
                found.append((k, hashlib.sha256(handle.read()).hexdigest()))
    return found


def width_list(text):
    """`1280,375` as [1280, 375]: what --widths takes, also read by actions/qae-inputs from the manifest line."""
    try:
        widths = [int(part) for part in text.split(",")]
    except ValueError:
        widths = []
    if not widths or any(width < 1 for width in widths):
        raise argparse.ArgumentTypeError("widths are positive whole numbers of pixels, comma-separated: %r" % text)
    return list(dict.fromkeys(widths))


def screenshot_findings(root, logs):
    """A finding per `- step k:` line whose `<log stem>-step-k.png` beside the log is missing or empty."""
    findings = []
    for log in logs:
        stem = os.path.basename(log)[:-3]
        for line in read(log).splitlines():
            match = STEP_LINE.match(line)
            if not match:
                continue
            shot = os.path.join(os.path.dirname(log), "%s-step-%s.png" % (stem, match.group("k")))
            if not os.path.isfile(shot) or os.path.getsize(shot) == 0:
                findings.append(Finding(missing_screenshot(match.group("k"), line, relative(shot, root)), relative(log, root)))
    return findings


def missing_screenshot(k, line, shot):
    """The finding for step k, whose screenshot `shot` is missing; a comparison with a reference says so."""
    named = named_references(line)
    if not named:
        return "step %s has no screenshot (expected %s)" % (k, shot)
    return ("step %s, the comparison with reference %s, has no screenshot (expected %s): a comparison is a step, so "
            "save its screenshot, at the reference's width, before writing its line" % (k, ", ".join(named), shot))
