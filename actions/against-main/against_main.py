#!/usr/bin/env python3
"""Test each open pull request merged with the default branch's new head, in report mode.

After main moves, a pull request can break without changing: main brought a type change, a renamed
function, a new migration number. This finds that early with the repository's quick checks, without
updating any pull request (an update starts its whole CI again). Two commands, one per job:

  list      reads the open pull requests in one GraphQL call and writes the ones to test as a matrix:
            into the default branch, not drafts, not from forks, with none of --skip-labels (compared
            without case), oldest first, at most --max. Outputs `numbers` (a JSON array of their
            numbers, the matrix), `heads` (a JSON object from each number to the head the list read)
            and `count`. The matrix holds numbers alone because GitHub adds every matrix value to a
            job's plain name: the jobs read `<name> (552)`.
  prepare   in a checkout of the repository, fetches refs/pull/<number>/head and checks out a merge of
            --base-sha into the head --heads (the list's `heads`) names for --number: first parent the pull request's head, second parent main, so
            HEAD^1..HEAD is exactly what main brought. Outputs `merged` (true or false), `skipped`
            (moved, up-to-date, conflict, or empty), `pr-head`, `main`, and `merge-sha` when merged.
            A head that moved since the list (its own CI tests the new one), a head that already has
            main, and a conflict (pull sync's business) are skips, never failures.

Nothing here writes to GitHub: no push, comment, label, status or check. Reads go through `gh` with the
token in GH_TOKEN; the fetch sends that token, when there is one, the way actions/checkout does. Each command prints
one plain line per pull request, for the step summary.

Exit 0: the outputs were written. Exit 1: GitHub or git could not give an answer to build them on.
"""
import argparse
import base64
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pull-sync"))
from pull_sync_reads import CannotRead, graphql  # noqa: E402

PULLS = """query($owner:String!,$name:String!){
  repository(owner:$owner,name:$name){
    defaultBranchRef{name}
    pullRequests(states:OPEN,first:100,orderBy:{field:CREATED_AT,direction:ASC}){
      pageInfo{hasNextPage}
      nodes{number isDraft isCrossRepository baseRefName headRefOid headRefName labels(first:100){nodes{name}}}
    }
  }
}"""
# A throwaway identity for the merge commit, which never leaves the runner.
IDENTITY = ("-c", "user.name=against-main", "-c", "user.email=against-main@invalid", "-c", "commit.gpgsign=false")


def output(**values):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.writelines("%s=%s\n" % (name, value) for name, value in values.items())


def why_skipped(pull, default, skip):
    """Why a pull request is not tested, or None."""
    if pull["isDraft"]:
        return "a draft"
    if pull["isCrossRepository"]:
        return "from a fork"
    if pull["baseRefName"] != default:
        return "into %s, not %s" % (pull["baseRefName"], default)
    labels = [label["name"] for label in pull["labels"]["nodes"] if label["name"].lower() in skip]
    return "label %s" % labels[0] if labels else None


def plan(pulls, default, skip, cap):
    """The matrix entries, and one line per pull request saying what happens to it."""
    entries, lines = [], []
    for pull in pulls:
        reason = why_skipped(pull, default, skip)
        if reason is None and len(entries) >= cap:
            reason = "over the cap of %d" % cap
        if reason:
            lines.append("#%d skipped: %s" % (pull["number"], reason))
            continue
        entries.append({"number": pull["number"], "head_sha": pull["headRefOid"]})
        lines.append("#%d listed: %s at %s" % (pull["number"], pull["headRefName"], pull["headRefOid"][:7]))
    return entries, lines


def list_pulls(args):
    owner, _, name = args.repo.partition("/")
    try:
        repository = graphql(PULLS, owner=owner, name=name)["repository"]
        default = repository["defaultBranchRef"]["name"]
    except (CannotRead, TypeError, KeyError) as error:
        print("::error::could not read %s's open pull requests: %s" % (args.repo, error))
        return 1
    pulls = repository["pullRequests"]
    entries, lines = plan(pulls["nodes"], default, set(args.skip_labels.lower().split()), args.max)
    print("Open pull requests to test against %s: %d listed" % (default, len(entries)))
    if pulls["pageInfo"]["hasNextPage"]:
        print("More than 100 are open; only the oldest 100 were read.")
    for line in lines:
        print(line)
    output(numbers=json.dumps([entry["number"] for entry in entries]),
           heads=json.dumps({str(entry["number"]): entry["head_sha"] for entry in entries}, separators=(",", ":")),
           count=len(entries))
    return 0


def git(*args, env=None):
    return subprocess.run(["git", *args], capture_output=True, text=True, env=env)


def fetch_env(token):
    """The environment for the fetch: the token as an Authorization header in git's config, from the
    environment rather than the command line, unless the checkout left credentials of its own (two
    headers make GitHub refuse the fetch)."""
    env = dict(os.environ)
    if not token or git("config", "--get-regexp", r"^http\..*\.extraheader$").stdout.strip():
        return env
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    basic = base64.b64encode(("x-access-token:" + token).encode()).decode()
    count = int(env.get("GIT_CONFIG_COUNT", "0"))
    env.update({"GIT_CONFIG_COUNT": str(count + 1), "GIT_CONFIG_KEY_%d" % count: "http.%s/.extraheader" % server,
                "GIT_CONFIG_VALUE_%d" % count: "AUTHORIZATION: basic " + basic})
    return env


def skip(number, reason, line, head, base):
    print("#%d skipped: %s" % (number, line))
    output(merged="false", skipped=reason, **{"pr-head": head, "main": base})
    return 0


def merge(args):
    """Check out the merge of main into the pull request's head. A conflict leaves the tree clean."""
    if git("merge-base", "--is-ancestor", args.base_sha, args.head_sha).returncode == 0:
        return skip(args.number, "up-to-date", "its head already has %s; its own CI tested it" % args.base_sha[:7],
                    args.head_sha, args.base_sha)
    result = git(*IDENTITY, "merge", "--no-ff", "--no-edit", args.base_sha)
    if result.returncode != 0:
        conflicted = git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0
        git("merge", "--abort")
        if not conflicted:
            print("::error::could not merge %s: %s" % (args.base_sha, (result.stderr or result.stdout).strip()))
            return 1
        return skip(args.number, "conflict", "conflicts with %s; pull sync labels it sync-conflict" % args.base_sha[:7],
                    args.head_sha, args.base_sha)
    merged = git("rev-parse", "HEAD").stdout.strip()
    print("#%d merged: %s into its head %s as %s" % (args.number, args.base_sha[:7], args.head_sha[:7], merged[:7]))
    output(merged="true", skipped="", **{"pr-head": args.head_sha, "main": args.base_sha, "merge-sha": merged})
    return 0


def prepare(args):
    try:
        args.head_sha = json.loads(args.heads)[str(args.number)]
    except (ValueError, KeyError, TypeError):
        print("::error::the list's heads name no head for pull request #%d: %s" % (args.number, args.heads[:200]))
        return 1
    fetched = git("fetch", "--no-tags", "--quiet", "origin", "+refs/pull/%d/head" % args.number,
                  env=fetch_env(os.environ.get("GH_TOKEN", "")))
    if fetched.returncode != 0:
        print("::error::could not fetch pull request #%d: %s" % (args.number, fetched.stderr.strip()))
        return 1
    head = git("rev-parse", "FETCH_HEAD").stdout.strip()
    if head != args.head_sha:
        return skip(args.number, "moved", "its head moved from %s to %s since the list; its own CI tests the new one"
                    % (args.head_sha[:7], head[:7]), args.head_sha, args.base_sha)
    checkout = git("checkout", "--quiet", "--detach", args.head_sha)
    if checkout.returncode != 0:
        print("::error::could not check out %s: %s" % (args.head_sha, checkout.stderr.strip()))
        return 1
    return merge(args)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--repo", required=True)
    listing.add_argument("--skip-labels", default="parked no-auto-sync")
    listing.add_argument("--max", type=int, default=15)
    preparing = commands.add_parser("prepare")
    preparing.add_argument("--number", type=int, required=True)
    preparing.add_argument("--heads", required=True)
    preparing.add_argument("--base-sha", required=True)
    args = parser.parse_args(argv)
    return list_pulls(args) if args.command == "list" else prepare(args)


if __name__ == "__main__":
    sys.exit(main())
