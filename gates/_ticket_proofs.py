"""The ticket criteria a pull request does not walk, for acceptance-verdict and the criteria command: those its body
proves with a `ticket-proof:` line (each proof must resolve at the head), and those a `Split off:` line gave to another
pull request or plan, which actions/ticket lists under the ticket file's `## Split off` section."""
import re

from _acceptance import ANCHOR_FORMS, PROOF_TOKEN, anchors_in, resolves, said, split_ticket, ticket_proofs
from _contract import Finding, tracked_files

SPLIT_OFF = re.compile(r"^- (?P<ids>[^:]+?) split to (?P<owner>\S+): (?P<wording>.*)$", re.MULTILINE)


def ticket_split_off(text):
    """[(IDs, owner, wording)] of the ticket file's `## Split off` section: requirements given to another owner, never
    walked."""
    section = text.split("\n## Split off\n", 1)
    return [found.group("ids", "owner", "wording") for found in SPLIT_OFF.finditer(section[1])] if section[1:] else []


def proof_finding(item, carried, repo, tracked):
    """Why the `ticket-proof:` lines a body carries for ticket criterion `item` are not exactly one whose anchor
    resolves in the tree at the head, or None. Never under the artifacts: the explorer writes those."""
    if len(carried) != 1:
        return "%s has %d `%s:` lines; exactly one is allowed" % (item, len(carried), PROOF_TOKEN)
    found = anchors_in(said(carried[0], PROOF_TOKEN))
    if not found:
        return "%s: its `%s:` line names no test; cite %s" % (item, PROOF_TOKEN, ANCHOR_FORMS)
    reasons = [resolves(anchor, repo, tracked) for anchor in found]
    if all(reasons):
        return "%s: no anchor of its `%s:` line resolves at the head: %s" % (item, PROOF_TOKEN, "; ".join(reasons))
    return None


def proof_findings(gate, ticket, criteria_text, repo):
    """Findings for the ticket criteria the body proves with a test instead of a walk: each proof must resolve,
    and a proof line for no ticket criterion is a typo that would otherwise prove nothing silently."""
    proofs = ticket_proofs(criteria_text)
    known = {item.casefold() for item, _ in ticket}
    findings = [Finding("`%s: %s` names no criterion of the ticket" % (PROOF_TOKEN, item))
                for item in sorted(proofs) if item not in known]
    proven = split_ticket(ticket, criteria_text)[1]
    tracked = set(tracked_files(repo)) if proven else set()
    for item, _ in proven:
        why = proof_finding(item, proofs[item.casefold()], repo, tracked)
        if why:
            findings.append(Finding(why))
        else:
            print("%s: %s is proven by a test the pull request names, not walked: %s"
                  % (gate, item, said(proofs[item.casefold()][0], PROOF_TOKEN)))
    return findings
