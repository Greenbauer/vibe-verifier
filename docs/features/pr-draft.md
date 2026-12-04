# Pull request draft

Says whether a pull request is a draft now, read from GitHub when the job runs, so a workflow that skips its slow jobs on drafts is not misled by a late event's draft flag.

## Surfaces

- source: `actions/pr-draft/pr_draft.py`
- source: `actions/pr-draft/action.yml`

## Reach

From a workflow, `uses: Greenbauer/vibe-verifier/actions/pr-draft@<sha>` in a small job with `pull-requests: read`, whose `draft` output each slow job reads in its `if:`. From a clone, `GH_TOKEN=... python3 actions/pr-draft/pr_draft.py decide --repo <owner>/<name> --pr <n>` prints the answer.

```yaml
jobs:
  draft:
    name: Draft state
    runs-on: ubuntu-latest   # CONSUMER
    timeout-minutes: 5
    permissions:
      pull-requests: read
    outputs:
      draft: ${{ steps.draft.outputs.draft }}
    steps:
      - id: draft
        uses: Greenbauer/vibe-verifier/actions/pr-draft@0000000000000000000000000000000000000000 # CONSUMER
  unit-tests:
    needs: draft
    # Skips only when the answer is exactly `true`. `!cancelled()` keeps a deciding job that failed
    # from skipping the tests: without a status function GitHub skips a job whose needed job failed.
    if: ${{ !cancelled() && needs.draft.outputs.draft != 'true' }}
```

## Why not the event's flag

`github.event.pull_request.draft` is the pull request as it was when the event happened. GitHub can deliver a `synchronize` event minutes after the push, and a workflow whose runs for one pull request queue behind each other (`concurrency` without `cancel-in-progress`) then runs it after the `ready_for_review` run. In one consumer (2026-12-04) the ready run tested the head; the late push run, whose payload still said draft, skipped the tests, and its skipped checks became the head's result. Read when the job runs, that run would have tested the head too.

## Verify

- `tests/test_pr_draft.py::test_a_late_event_that_still_says_draft_does_not_skip_a_ready_pull_request`
- `tests/test_pr_draft.py::test_a_pull_request_that_is_a_draft_now_is_a_draft_whatever_the_event_said`
- `tests/test_pr_draft.py::test_no_pull_request_is_not_a_draft_and_reads_nothing`
- `tests/test_pr_draft.py::test_an_answer_that_cannot_be_read_is_not_a_draft_with_a_warning`
- `tests/test_pr_draft.py::test_a_gh_that_cannot_run_is_not_a_draft_with_a_warning`
- `tests/test_pr_draft.py::test_each_output_is_the_steps_output_under_its_own_name`
- `tests/test_pr_draft.py::test_the_action_decides_for_the_events_pull_request`

## Gotchas

- Every doubt says "not a draft": no pull request, a read that fails, an answer with no true-or-false `draft`. Running the jobs on a draft costs a runner; skipping them on a ready pull request costs its result. A new fail-safe gets a test that makes the answer `false`.
- The event's flag never decides. It is passed only so the step can say when GitHub's answer now differs, which is how a late event shows up in the run.
- A consumer that drops `!cancelled()` from the `if:` lets a failed deciding job skip its tests.
