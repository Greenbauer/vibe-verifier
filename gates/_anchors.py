"""Evidence anchors: where a verdict or a `ticket-proof:` line says the proof is.

An anchor is either `<path>::<test title>`, whose title must appear verbatim in that file, or
`<path>:<line>` / `<path>:<start>-<end>`, which must lie inside the file. Moved out of _acceptance.py,
which still imports every name back for its callers.
"""
import os
import re
from typing import NamedTuple

FILE_EXT = r"[cm]?tsx?|[cm]?jsx?|css|scss|html|svelte|vue|astro|md|ya?ml|sql|json|sh|py"
# A path is read segment by segment, so a Next.js folder whose name carries brackets is one whole segment
# followed by `/`: a route group `(protected)`, a dynamic segment `[id]`, `[...slug]`, `[[...slug]]`, a
# parallel-route slot `@modal`, an intercepting route `(.)photo`, `(..)photo`, `(...)photo`. The `)` that closes
# an anchor written in parentheses, `(<anchor>)`, is then never read as part of its path (a consumer's ticket-proof
# lines, 2026-12-08: `app/(protected)/money/x.test.tsx` was read from after the `)` and "not in the tree"). A path
# that starts with such a segment must not be glued to a word before it: `func(a)/b.ts` names `b.ts`.
NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
NEXT_SEGMENT = (r"(?:\(" + NAME + r"\)|(?:\(\.{1,3}\))+" + NAME + r"|@" + NAME
                + r"|\[\[?(?:\.\.\.)?" + NAME + r"\]\]?)")
FIRST_SEGMENT = r"(?:(?<![A-Za-z0-9_])" + NEXT_SEGMENT + r"|\.?" + NAME + r")"
# A file name may start with a dynamic segment too: the pages router's `[id].test.tsx`, Astro's `[slug].astro`.
DYNAMIC_FILE = r"\[\[?(?:\.\.\.)?" + NAME + r"\]\]?"
# The lookahead drops a position with no `<path>.<ext>:` within MAX_ANCHOR_PATH characters before the segment-by-segment
# read starts, which bounds the work at each position: a 40 KB run of `(.)` took 8 seconds without the bound.
# No tracked path is that long.
MAX_ANCHOR_PATH = 1024
ANCHOR_HEAD_RE = re.compile(
    r"(?=[A-Za-z0-9_./@()\[\]-]{0,%d}\.(?:" % MAX_ANCHOR_PATH + FILE_EXT + r"):)"
    r"(?P<path>(?:" + FIRST_SEGMENT + r"/(?:(?:" + NEXT_SEGMENT + r"|[A-Za-z0-9_.-]*)/)*(?:" + DYNAMIC_FILE + r")?[A-Za-z0-9_.-]*"
    r"|(?<![A-Za-z0-9_])" + DYNAMIC_FILE + r"[A-Za-z0-9_.-]*|\.?" + NAME + r")"
    r"\.(?:" + FILE_EXT + r"))"
    r"(?:::|:(?P<start>[0-9]+)(?:-(?P<end>[0-9]+))?(?![0-9A-Za-z]))"
)
# Resolution is a substring test, so a title this short would match almost any file.
MIN_ANCHOR_TITLE = 8
ANCHOR_FORMS = ("`<path>::<test title>` (for example `e2e/signup.spec.ts::rejects an expired invite`) "
                "or `<path>:<line>` / `<path>:<start>-<end>` (for example `src/lib/invites.ts:118-134`)")


class Anchor(NamedTuple):
    path: str
    title: str  # empty for a line anchor
    start: int  # 0 for a title anchor
    end: int
    raw: str


def _title(text, start):
    """The `::<title>` half: runs to a backtick or an unmatched closer, else to the end. Ending
    early is safe (a prefix of the real title is still a substring); ending late is the failure."""
    depth, end = 0, start
    for index in range(start, len(text)):
        char = text[index]
        if char == "`":
            break
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                break
            depth -= 1
        end = index + 1
    return text[start:end].strip().rstrip(".,;:").strip()


def anchors_in(text):
    """Every anchor in `text`, in written order, deduplicated."""
    found, seen, position = [], set(), 0
    while True:
        match = ANCHOR_HEAD_RE.search(text, position)
        if not match:
            return found
        position = match.end()  # never consume the title: a later `path:line` on the line still counts
        path = match.group("path")
        if match.group("start") is None:
            title = _title(text, match.end())
            if len(title) < MIN_ANCHOR_TITLE:
                continue
            anchor = Anchor(path, title, 0, 0, "%s::%s" % (path, title))
        else:
            first = int(match.group("start"))
            last = int(match.group("end")) if match.group("end") else first
            anchor = Anchor(path, "", first, last, match.group(0))
        key = (anchor.path, anchor.title, anchor.start, anchor.end)
        if key not in seen:
            seen.add(key)
            found.append(anchor)


# One whole anchor, as a feature map's Verify bullet holds it between backticks. The backticks bound
# it, so the path needs no known extension (the extension list above exists to find an anchor inside
# free prose) and the title runs to the end.
WHOLE_ANCHOR = re.compile(r"^(?P<path>[^\s`:]+)(?:::(?P<title>.+)|:(?P<start>[0-9]+)(?:-(?P<end>[0-9]+))?)$")


def parse_anchor(text):
    """The one anchor `text` is, or None: `<path>::<title>` (a title of MIN_ANCHOR_TITLE characters
    or more) or `<path>:<line>` / `<path>:<start>-<end>`."""
    match = WHOLE_ANCHOR.match(text.strip())
    if not match:
        return None
    if match.group("title") is not None:
        title = match.group("title").strip()
        return Anchor(match.group("path"), title, 0, 0, text.strip()) if len(title) >= MIN_ANCHOR_TITLE else None
    first = int(match.group("start"))
    last = int(match.group("end")) if match.group("end") else first
    return Anchor(match.group("path"), "", first, last, text.strip())


def locate(anchor, repo, tracked, artifacts):
    """The file an anchor names: a tracked path at the head, else a file under `artifacts`."""
    if anchor.path in tracked:
        return os.path.join(repo, anchor.path)
    if artifacts:
        candidate = os.path.normpath(os.path.join(artifacts, anchor.path))
        if candidate.startswith(os.path.normpath(artifacts) + os.sep) and os.path.isfile(candidate):
            return candidate
    return None


def resolves(anchor, repo, tracked, artifacts=None):
    """Why the anchor does not resolve, or None when it does: a tracked path (or one under
    `artifacts`) whose text holds the title, or whose length holds the line range."""
    located = locate(anchor, repo, tracked, artifacts)
    if located is None:
        return "%s is not in the tree%s" % (anchor.path, " or the artifacts" if artifacts else "")
    with open(located, encoding="utf-8", errors="replace") as handle:
        body = handle.read()
    if anchor.title:
        return None if anchor.title in body else 'the title "%s" is not in %s' % (anchor.title, anchor.path)
    length = body.count("\n") + (0 if body.endswith("\n") or not body else 1)
    if anchor.start < 1 or anchor.end < anchor.start or anchor.end > length:
        return "%s has %d lines, so %s is outside it" % (anchor.path, length, anchor.raw)
    return None
