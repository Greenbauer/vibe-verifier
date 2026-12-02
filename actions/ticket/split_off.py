"""Which of a stored plan's ticket criteria a pull request's `Split off: <IDs> -> <owner>` lines give away, read by the
proof audit's own rules (gates/_proof_requirements.py `split`) against the requirements it cuts (gates/_plan_store.py),
so the two steps agree on every ID.

A criterion is matched to the requirements it walks: a plan's own item by its line, an amendment's item by its wording
(HTML comments and spacing ignored, as the cut ignores them), and an amendment walked whole stands for every requirement
its amendment was cut into. A split-off requirement walks nowhere here; what is left of a partly split amendment walks
as one criterion per requirement it still holds."""
import re

from _contract import CannotRun
from _plan_store import PLAN_COMMENT
from _proof_requirements import split
from _ticket import Unreadable


def check(requirements, plans, body, links):
    """Mark the requirements the body's `Split off:` lines give away, refusing what the proof audit refuses. Each
    linked `Ticket:` section counts as graded (the proof audit counts one only when it defines `[req:]` IDs, and refuses
    a whole-plan split beside a section with none, which this step cannot see). A body that names no plan in the store
    splits nothing this step reads."""
    if not plans:
        return
    graded = [{"id": "", "plan": path, "section": "%s#%s" % (path, anchor)} for path, anchor in links]
    try:
        split(requirements + graded, plans, body, "")
    except CannotRun as error:
        raise Unreadable(str(error))


def key(text):
    return " ".join(PLAN_COMMENT.sub(" ", text).split())


def away(items, wording=None):
    """`<IDs> split to <owner>: <wording>` for split-off requirements, one line per owner."""
    owners = {}
    for item in items:
        owners.setdefault(item["split"], []).append(item)
    return ["%s split to %s: %s" % (", ".join(item["id"] for item in given), owner,
                                    wording or " ".join(item["text"] for item in given)) for owner, given in owners.items()]


def matched(plan_id, source, line, wording, requirements, used):
    """(the requirements one criterion walks, the `Amendment N...: ` lead it carries or None), taking each requirement
    once: a plan's own item by its line, an amendment's item by its wording, an amendment walked whole (`line` True)
    by all of it."""
    section = "plan:%s" % plan_id + (", amendment %d" % source if source else "")
    own = [item for item in requirements if item["section"] == section and item["id"] not in used]
    if not source:
        found, lead = [item for item in own if item["line"] == line], None
    else:
        lead = re.match(r"Amendment %d(?:, in place of plan criteri(?:on|a) [0-9]+(?: and [0-9]+)*)?: " % source, wording)
        words = wording[lead.end():] if lead else wording
        found = [item for item in own if key(item["text"]) == key(words)][:1] or (own if line is True else [])
    used.update(item["id"] for item in found)
    return found, lead.group(0) if lead else None


def place(plan_id, source, line, wording, requirements, used, instruction):
    """(the criteria still walked, the split-off lines) of one criterion of plan `plan_id`: from its amendment `source`,
    or with `source` 0 from the plan itself, at `line` (for an amendment: True when it is walked whole). `used` holds the IDs earlier criteria matched, so two items of
    like wording match one requirement each; `instruction(text)` says a requirement is an instruction to the step (an
    amendment's `Replaces plan criterion N.` line), which is never walked on its own."""
    found, lead = matched(plan_id, source, line, wording, requirements, used)
    given = [item for item in found if "split" in item]
    if not given:
        return [wording], []
    left = [item for item in found if "split" not in item and not instruction(item["text"])]
    if not left:
        return [], away(given, wording)
    return [(lead or "") + item["text"] for item in left], away(given)
