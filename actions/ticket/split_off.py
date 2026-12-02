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
    linked `Ticket:` section counts as graded, as its items are among the proof audit's requirements. A body that names
    no plan in the store splits nothing this step reads."""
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


def place(plan_id, source, line, wording, requirements):
    """(the criteria still walked, the split-off lines) of one criterion of plan `plan_id`: from its amendment `source`,
    or with `source` 0 from the plan itself, at `line`."""
    section = "plan:%s" % plan_id + (", amendment %d" % source if source else "")
    own = [item for item in requirements if item["section"] == section]
    prefix = re.match(r"Amendment %d(?:, in place of plan criteri(?:on|a) [0-9]+(?: and [0-9]+)*)?: " % source, wording)
    words = wording[prefix.end():] if source and prefix else wording
    found = ([item for item in own if item["line"] == line] if not source
             else [item for item in own if key(item["text"]) == key(words)] or (own if prefix else []))
    given = [item for item in found if "split" in item]
    if not given:
        return [wording], []
    if len(given) == len(found):
        return [], away(given, wording)
    lead = prefix.group(0) if prefix else ""
    return [lead + item["text"] for item in found if "split" not in item], away(given)
