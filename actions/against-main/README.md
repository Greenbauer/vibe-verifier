# Against main

When the default branch moves, an open pull request can break without changing: main brought a changed
type, a renamed function, a new migration with the same version, a file over the size limit. Merging main
into every open pull request finds that, but each merge is a new head, and a new head runs that pull
request's whole CI again: previews, QA walks, reviews. This action finds the same breaks with the
repository's quick checks instead, on a merge that never leaves the runner.

It is for report mode: run it beside whatever the repository does today, read what it finds, and decide
from that whether sessions can stop merging main into every pull request and merge it only right before a
merge.

## What it does

One workflow, on every push to the default branch, in two jobs.

1. **`mode: list`** reads the open pull requests in one GraphQL call and writes the numbers of the ones
   to test, the matrix, with the head it read for each: into the default branch, not drafts, not from forks, and carrying none of `skip-labels`
   (`parked no-auto-sync` by default; separated by spaces, compared without case). Oldest first, at most
   `max` (15). The step summary has one line per pull request: listed, or skipped and why.
2. **`mode: prepare`**, in each matrix job, after a checkout of the repository: fetches the pull request's
   head (`refs/pull/<number>/head`), checks it out, and merges the new main (`base-sha`, the pushed commit
   by default) into it. The merge's first parent is the pull request's head and its second parent is main,
   so `git diff HEAD^1 HEAD` is exactly what main brought in. Then the repository's own quick checks run
   on that tree: those steps are the consumer's.

`prepare` skips, and never fails, in three cases. Its `skipped` output says which:

| `skipped` | When | Why it is not a break |
|---|---|---|
| `moved` | The pull request's head is not the one the list read | A newer push is tested by the pull request's own CI |
| `up-to-date` | The head already has the new main | Its own CI already tested it with main |
| `conflict` | Main does not merge cleanly; the merge is aborted and the tree left clean | Conflicts are pull sync's business, labelled `sync-conflict` |

## Report mode: nothing reaches a pull request

Nothing this action does writes to GitHub: no push, comment, label, commit status or check run on a pull
request's head. The merge commit, made by a throwaway identity (`against-main <against-main@invalid>`),
exists only on the runner. A quick check that fails makes the matrix job red, and that job's check run
belongs to the pushed main commit, so the report is that commit's checks list and each job's summary.

## Inputs and outputs

| Input | Mode | Default | |
|---|---|---|---|
| `mode` | both | (required) | `list` or `prepare` |
| `token` | both | `github.token` | Reads only. `prepare` sends it with its fetch unless the checkout kept credentials |
| `repository` | list | `github.repository` | owner/name |
| `skip-labels` | list | `parked no-auto-sync` | Pull requests with any of these are left out |
| `max` | list | `15` | At most this many, oldest first |
| `number` | prepare | | `matrix.number` |
| `heads` | prepare | | The list's `heads` output, the head the list read for each pull request |
| `base-sha` | prepare | `github.sha` | The new main |

| Output | Mode | |
|---|---|---|
| `numbers` | list | JSON array of the pull requests' numbers, for `fromJSON` in `strategy.matrix.number` |
| `heads` | list | JSON object from each listed number to the head the list read, for `prepare` |
| `count` | list | How many entries `numbers` has |
| `merged` | prepare | `true` when the workspace is the merge, else `false` |
| `skipped` | prepare | `moved`, `up-to-date`, `conflict`, or empty when merged |
| `pr-head` | prepare | The pull request's head, the merge's first parent |
| `main` | prepare | The new main, the merge's second parent |
| `merge-sha` | prepare | The merge commit, when merged |

A list that cannot be read, a `heads` that names no head for `number`, a fetch that fails, or a `base-sha`
the checkout lacks fails the step.

## Running it

```yaml
name: Maintenance

on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read
  pull-requests: read

concurrency:
  group: against-main
  cancel-in-progress: true

jobs:
  list:
    name: "Open PRs with main: list"
    runs-on: ubuntu-latest
    timeout-minutes: 5
    outputs:
      numbers: ${{ steps.list.outputs.numbers }}
      heads: ${{ steps.list.outputs.heads }}
      count: ${{ steps.list.outputs.count }}
    steps:
      - id: list
        uses: Greenbauer/vibe-verifier/actions/against-main@0000000000000000000000000000000000000000 # CONSUMER: pin the commit you subscribe to
        with:
          mode: list

  check:
    name: Open PRs with main
    needs: list
    if: needs.list.outputs.count != '0'
    runs-on: ubuntu-latest
    timeout-minutes: 20
    strategy:
      fail-fast: false
      matrix:
        number: ${{ fromJSON(needs.list.outputs.numbers) }}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false
      - id: prepare
        uses: Greenbauer/vibe-verifier/actions/against-main@0000000000000000000000000000000000000000 # CONSUMER: pin the commit you subscribe to
        with:
          mode: prepare
          number: ${{ matrix.number }}
          heads: ${{ needs.list.outputs.heads }}
      - name: Quick checks
        if: steps.prepare.outputs.merged == 'true'
        run: |
          # CONSUMER: the repository's own quick checks, on the merged tree: type check, unit tests,
          # the file-size gate, migration versions. Nothing slow (no preview, no browser suite).
          npm ci --ignore-scripts
          npm run typecheck
          npm test
```

- **The check job's name has no expression.** GitHub adds each matrix value to a plain name, so the jobs
  read `Open PRs with main (552)`. A name built from `${{ matrix.number }}` shows that expression unfilled
  in main's checks whenever the job is skipped because no pull request was listed.
- **`fetch-depth: 0`** so the checkout has main's history for the merge. `persist-credentials: false`
  keeps the token out of the workspace's git config; `prepare` then sends `token` with its one fetch.
- **The check job runs pull request code with the default branch's trust.** It is a `push` workflow, so
  a pull request's tests run where main's push-time secrets and cache scope are within reach. Give it no
  secret and no protected environment, keep install scripts off (`npm ci --ignore-scripts`), and add no
  cache step that saves. That is not enough to protect the cache: code running in the job can write to
  main's cache scope without a cache step. So no privileged workflow (release, deploy, anything with
  secrets) should restore a cache that the default branch can write, and for stronger isolation run the
  quick checks in a container with no access to the runner's process or environment. Forks are already
  left out of the list.
- **The concurrency group cancels an older run** when main moves again: only the newest main matters.
- **Permissions:** `contents: read` for the checkout and the fetch, `pull-requests: read` for the list.
  Nothing more: the action writes nothing.
- **Self-hosted runners** work too: the step needs bash, git (2.31 or later, for the token it hands the fetch
  through the environment) and python3 (3.10 or later).

The engine is [`against_main.py`](against_main.py); its tests are `tests/test_against_main.py`.
