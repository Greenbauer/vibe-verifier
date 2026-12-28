# QAE harness: an explorer that produces evidence, and a gate that decides

The LLM explores and produces artifacts. Deterministic code decides pass or fail. Its prose is
never the verdict.

Two consumers run it today: the pilot, a Next.js site started on the runner (first real run,
2026-09-18: 33 model turns, one step log and one screenshot per criterion, page snapshots and
console logs saved, a verdict comment whose anchors the gate resolved, `acceptance-verdict PASS`),
and a second site rendered from a WordPress API on the runner (since 2026-09-21; first complete run
28 turns, 3 criteria, both gates green).

## The shape

Three jobs on every pull request, in the consumer's own workflow, `QA`. Their checks are
`Acceptance criteria: read`, `Acceptance criteria: walk` and `Acceptance criteria`, the one a branch
rule requires ([check names](../../docs/check-names.md); a copy made before them names the jobs
`qae-criteria`, `qae-explore` and `qae-verify`). [`explore.yml`](explore.yml) is
the template; the consumer owns each job's `runs-on` and how the site is built and started (or which
[reachable preview](#a-reachable-preview-instead-of-a-site-on-the-runner) is used instead), and that
step declares the site's URL as its `url` output. For a site behind a login, it writes
`qae-inputs/site.md` in that same step to tell the explorer how to sign in and what state the site
starts in (a throwaway account on a throwaway backend, never production), and it supplies any
[design references](#design-references-and-roles) the criteria name. Its ten catalog
pins (`ticket@` and `criteria@` in criteria, `features@`, `qae-inputs@`, `qae-browser@` and `usage@` in
explore, `criteria@`, `qa-limit@`, `gates@` and `qa-review@` in verify) are inventoried and bumped by
`consumers` and `apply-down` exactly like the stub's.

1. **criteria** reads the PR body, its changed paths and, when the consumer supplies them,
   [its ticket's criteria](#the-tickets-criteria) with `actions/criteria`, on any runner: it
   holds no model login, checks out nothing and builds nothing. Its `count` output decides whether
   the explore job starts at all, so on the Codex lane a pull request with nothing to walk never
   queues for, or holds, the one runner with the login. Its `shards` output is the explore job's
   matrix: one explorer, unless the consumer lets a large pull request be
   [split across several](#splitting-a-large-pull-request-across-explorers). It fails the run
   there, before any explorer starts, when the body holds criteria no run can check: a heading that
   names acceptance criteria but is not exactly `## Acceptance criteria` (with nothing under the exact
   one), a criterion judged against main or production, which the explorer never opens, or, when the
   workflow passes `roles` (the roles its site step gives a login), a criterion whose `[as: ...]` names
   another role, which the explorer could only fail after walking the rest. How to write
   them: [`write-acceptance-criteria`](../../skills/write-acceptance-criteria/SKILL.md).
2. **explore** runs only when the criteria job found a criterion. It checks out the PR with its
   base, picks the [features to re-walk](#re-walking-the-features-a-pull-request-touches) when that is
   on, builds and starts the PR's site on the runner (or resolves its preview), copies the design
   references the site step supplied into the evidence, installs the browser, and runs
   `claude-code-action` with [`@playwright/mcp`](https://github.com/microsoft/playwright-mcp) as its browser,
   under a [turn cap](#the-turn-cap) sized to the run. The prompt
   ([`prompt.md`](prompt.md), rendered from [`prompt.in.md`](prompt.in.md) and the rules the gates hold
   as data by `python3 gates/_qae_prompt.py`) tells the model to walk each criterion under the PR body's
   `## Acceptance criteria` heading, append one line per action to `qae-artifacts/qae/ACn.md`
   (`- step k: <what you did> -> <what you saw>`), save a screenshot per step, then write
   `qae-artifacts/verdict.md` with one `acceptance-check: ACn -- PASS|FAIL -- ... (qae/ACn.md::<step line>)`
   per criterion. It posts nothing: the verify job's [QA review comment](#the-qa-review-comment) is the
   one comment a run leaves. A step after the model fails the
   job if anything outside `qae-artifacts/` and `qae-inputs/` changed on the runner; the config paths
   `claude-code-action` itself resets to the base branch before the model runs (`CLAUDE.md`,
   `.claude/`, `.mcp.json` and a few more) are excused only while they still match the base.
   The next step, the workflow's own, copies the verdict the explorer wrote to
   `qae-artifacts/verdicts/1.md`: that file, in this run's evidence, is the verdict the gate judges.
   Everything under `qae-artifacts/` is uploaded, always, as the artifact
   `qae-artifacts-<run_attempt>`: a failed or cancelled attempt uploads too, and under one name for
   every attempt a re-run's verify job was handed an earlier attempt's evidence. A separate 7-day artifact named
   `vv-usage-qae-explorer-<run_attempt>` contains only the numeric `usage.json`; an explorer that
   did not finish is recorded as unavailable or partial, never as zero. A run whose explore job was
   skipped (no criterion) uploads none.
3. **verify** first fails unless the criteria job succeeded (a job whose need failed is skipped,
   exactly like an explore job with nothing to walk, so this step tells the two apart). Then it
   writes the declared inputs (the PR body; its changed paths; the site URL the explore job
   declared, in `qae-inputs/site-url`), reads the criteria with the same action, and, when there
   was a criterion to explore, downloads the run's evidence and merges it into `qae-artifacts/`: each
   explorer's, from the newest attempt it left any in (this attempt's on a full re-run, an earlier
   one's when only the verify job, or only another explorer, is run again). The download goes to the
   runner's temporary directory, outside the checkout, and the merge stops before writing anything
   when the checkout already has a `qae-artifacts/` (Git makes no empty directory, so the pull
   request committed it). See [evidence the pull request supplies](#evidence-the-pull-request-supplies). The verdict,
   `qae-inputs/verdict.md`, is the `verdicts/<n>.md` files of that evidence in explorer order: no
   pull request comment is read. Then it runs the
   [`acceptance-verdict`](../../gates/acceptance_verdict.py) gate through the composite action with
   the manifest [`manifest`](manifest) (`.vibe-verifier-qae` in the consumer), unless the pull request
   needs no check ([below](#which-pull-requests-need-a-check)). Last, whatever happened before it,
   it posts or edits the [QA review comment](#the-qa-review-comment).

## Evidence the pull request supplies

The verify job judges the pull request's own checkout, and the evidence sits in `qae-artifacts/`
inside it. So both gates that read `--artifacts` refuse to judge any of it when the checkout
supplied some (`planted` in [gates/_contract.py](../../gates/_contract.py)): a path the branch tracks
at, under or on the way to the evidence directory, or a symbolic link anywhere in it, the directory
itself included. A committed file the explorer does not write would otherwise survive the merge, and
a committed link would point the gates at a walk the branch wrote. The finding names each path; the
fix is to remove it from the branch. A run's own evidence is regular files the workflow wrote, so it
never trips this. The explore job uploads what the checkout had under `qae-artifacts/` with the
explorer's files, so the refusal holds there too. What the pull request's own code writes while it
runs is another matter: the default site step serves it on the explore job's runner, where it can
write untracked files into `qae-artifacts/` that are uploaded as the explorer's. A site served apart
from the workspace (a container, or a hosted preview) keeps it out.

The workflow's own inputs sit in `qae-inputs/` in the same checkout, and each job writes them there
(the criteria job, each explore job, the verify job). So the first step of each job that writes them
stops before writing when the checkout already has a `qae-inputs` file, directory or link, which only
the pull request can have put there (Git makes no empty directory). A link would send the writes
anywhere on the runner, which on a self-hosted runner is a machine other jobs share, and a file
such as `qae-inputs/site.md` would read to the explorer as one the workflow wrote. The gates' own
inputs are rewritten by the verify job whatever the branch has, so this is about where the writes
land, not what is judged. The fix is to remove `qae-inputs` from the branch.

The gates refuse at any pin from this change on. A consumer's copy of the verify job made before it
also downloads into the checkout (`path: qae-evidence`), where a committed
`qae-evidence/qae-artifacts-9/` would be taken as the newest attempt: copy the download step and the
merge step again, as well as moving the pins. The `qae-inputs` refusal is in the template's steps, not a gate: a copy
made before it reaches it only by copying the three steps that write `qae-inputs/` first (`Write the
criteria inputs`, `Write the explorer's input`, `Write the declared inputs`).

## Re-walking the features a pull request touches

Opt-in, for a repository with a [feature map](../../docs/feature-map.md): the explorer also re-walks
a few states of each feature the pull request's changed paths touch, and the verify job requires a
PASS for each, over at least one step that was walked.
Turn it on by adding `--features docs/features --changed-files qae-inputs/changed-files` to the
`acceptance-verdict` line of `.vibe-verifier-qae` (the line is judged from the base, so the next pull
request is the first one re-walked). Without that, the explore job's `Select the features to re-walk`
step selects nothing and nothing changes.

- The explore job's step runs [`actions/features`](../../actions/features/action.yml): the features
  whose own source globs match a changed path, a path more than `--shared-over` (default 2) features
  list counting for none, at most `--max-features` (default 3), each feature selected by its file at
  the base. The checkout has the base for this (`fetch-depth: 0`). It copies each to
  `qae-inputs/features/<id>.md` as the working tree has it, so a pull request that updates a feature
  file is re-walked against its own Reach and Verify, and writes `qae-inputs/features.md`: how many
  states of each feature to walk (`--max-states`, default 3) and the changed paths that selected each.
- After the criteria the explorer walks at most that many states of each feature (a state is a
  numbered step of the file's Verify section), first those closest to its changed paths, and one
  state of every feature before a second of any. It logs them to `qae/features/<id>.md` with a
  screenshot per step and adds two lines to its verdict:
  `regression-check: <id> -- PASS|FAIL -- <sentence> (qae/features/<id>.md::<step>)` and, when it
  left states unwalked, `regression-skip: <id> -- <those states>`.
- When the site step also writes `qae-inputs/base-site.md`, a second site built from the base branch
  (its URL, sign-in and starting state, like `site.md`), the explorer walks each state that failed
  once more there, logs it to `qae/features/base/<id>.md` with its screenshots, and, when it fails the
  same way, adds `regression-known: <id> -- <what that site shows> (qae/features/base/<id>.md::<step>)`.
  `acceptance-verdict` prints such a FAIL as a warning instead of a finding (the pull request did not
  cause it), and only with that walk on record ([feature map](../../docs/feature-map.md)).
- A FAIL means a step that was walked showed the feature no longer works as its file describes. A
  state that was not reached, or could not be set up, is never a FAIL: it goes on the skip line. On
  a consumer's live run (2026-10-07), told to walk every numbered step and cited test of three
  features, the explorer left all three unfinished and wrote FAILs that named only the states it
  had not walked.
- `acceptance-verdict` selects the features again itself and refuses a run unless each has exactly one
  `regression-check` line, a PASS whose anchor resolves, and at least one step in its log with its
  screenshot (none is a re-walk that did not happen). It prints the skip lines and judges neither
  them nor how many states were walked. A FAIL the base branch has too is a warning (above). Its
  finding for any other FAIL says how to clear it: fix the
  regression or, when the pull request means the new behaviour, update the feature file in that
  pull request. A feature no browser can walk (every state behind a secret or a cron) is cleared by
  its own file, never by a skip line: `re-walk: none -- <why>` in its Verify section, read from the
  base, takes it out of the selection
  ([feature map](../../docs/feature-map.md#a-feature-no-browser-can-walk)). `qae-artifacts` checks the feature step logs' screenshots like the criteria's; the
  review comment lists each re-walked feature and the states left unwalked.
- The explorer reads the steps from the pull request's own copy, so a pull request can rewrite the
  steps that judge it. That is shown, never blocked: for a selected feature whose Verify section
  differs from the merge base, the `features` and `acceptance-verdict` logs and the feature's row in
  the review comment say `this pull request changed its Verify section: N lines added, M removed` (or
  that the pull request added the feature), read from the files, never from the explorer
  ([feature map](../../docs/feature-map.md)).
- A Verify step that is a refusal by design (a wrong password answered 400) declares it on its own
  line, `expected-refusal: <status> <path-or-URL>` (`{id}` for one path segment the walk mints,
  such as a link it just made private), when the `qae-artifacts` line carries the same
  `--features` and `--changed-files` as the `acceptance-verdict` line; it then reads the declarations
  of the features it selects by the same rule
  ([feature map](../../docs/feature-map.md#expected-refusals-in-a-re-walk)).

A consumer whose workflow was copied before the bound keeps the old prompt, which tells the explorer
to walk every state: bump the pins, then copy the template's re-walk paragraph and step 3 (the prompt
is inline in the workflow), or the explorer still FAILs a feature it could not finish.

A wrapper passes its gate list to `actions/features` as `entries:`, as it does to `actions/gates`.

A pull request opened before the map landed on the base has no feature file at its head. It is not
failed for that: the selection step prints `features: 0` and the reason, the explorer re-walks
nothing, and `acceptance-verdict` passes with its row labelled
`re-walk not run: the branch predates the feature map`. Its features are re-walked once it takes
the base branch. Every other head with no feature file fails both steps (exit 2), a pull request
that removed the map included. The rule is in
[docs/feature-map.md](../../docs/feature-map.md#a-head-with-no-map).

## Design references and roles

A criterion may carry two annotations, in square brackets inside its own text. `bin/vibe-verifier
criteria` prints the ones it reads (the criteria job's log shows them), and the gate refuses a bracket
that starts like one and does not parse, so a typo never drops a requirement.

```
- The home page matches the design at desktop width [ref: home-desktop]
- Only an admin can delete a post, and a read-only user sees no Delete button [as: admin, read-only]
```

**`[ref: <key>]`** compares the built screen with a design reference by looking, the way a reviewer
holds a mockup beside the page.

- The consumer's site step supplies the image as `qae-inputs/references/<key>.png` (a key is letters,
  digits, `-` and `_`), one per screen, state and width, exported at 1x so that its width in pixels
  is the viewport width it shows. Where it comes from is the consumer's choice: committed in the
  repository, fetched from a design tool with a token the step holds, or anything else the step can
  reach. Committed ones are best read from the base branch, so a pull request cannot supply the image
  it is judged against:

  ```yaml
            mkdir -p qae-inputs/references
            base="origin/$GITHUB_BASE_REF"   # the explore checkout has the base (fetch-depth: 0)
            for path in $(git ls-tree --name-only "$base" design/references/ | grep '\.png$' || true); do
              git show "$base:$path" > "qae-inputs/references/${path##*/}"
            done
  ```
- The template's `Prepare the explorer's references and widths` step
  ([`actions/qae-inputs`](../../actions/qae-inputs/action.yml)) runs after the site step and before the
  explorer. It copies each image to `qae-artifacts/references/<key>.png`, so the uploaded evidence holds
  what was compared, lists each with its width in `qae-inputs/references.md` for the explorer, and
  declares each image's sha256 as the explore job's `references` output, which the verify job writes to
  `qae-inputs/references.json` for `acceptance-verdict --references`.
- The explorer opens the image and reaches the same screen and state with the browser resized to that
  width. The comparison is a step of its own: it saves that step's screenshot first, still at the
  reference's width, then compares the two and logs the step, naming `reference <key>` (and names it in
  no other step). A control present in one image and not the other is a difference, never a match: it
  FAILs a structural mismatch (a missing or extra control, a different layout, a different state) and
  never pixel noise. Both halves come from a consumer's live runs (2026-10-07): an explorer logged the
  comparison without saving its screenshot, twice, and another compared a 375-pixel mobile reference
  with a 1280-pixel screenshot.
- The gate refuses the criterion when the workflow supplied no such image: a reference is the
  operator's to supply (needs-operator-reference) and never one the explorer invents, so the criterion
  cannot pass until the site step supplies it. It also refuses an evidence copy whose sha256 is not the
  declared one (the explorer can write under `qae-artifacts/`, so the digest travels as a step output,
  [like the site URL](#rules-the-harness-obeys-each-from-a-real-run)), and a PASS whose step log
  `qae/ACn.md` has no step line naming `reference <key>`, or one whose screenshot `qae/ACn-step-k.png`
  is missing or not exactly as wide as the reference (both widths read from the PNG header). Whether the
  two images match is the explorer's judgment, in that step line and its screenshot; the gate holds
  that the comparison happened, at the reference's width, against the image the workflow supplied.
  `qae-artifacts` names a comparison step whose screenshot is missing as the comparison it is.
- A FAIL on a comparison is put to a second look before it counts, in the Codex lane: a fresh model is
  given only the reference, the screenshot and the claim, and the FAIL counts unless it does not see the
  difference and the claim says nothing the two images cannot settle ([harnesses/reference-check](../reference-check/README.md)). An explorer once failed a
  correct modal for "a close X absent from the reference" that the reference has (a consumer's run,
  2026-11-13). So after a difference the explorer walks the rest of the criterion, and cites the
  comparison step only when nothing else failed.

**`[as: <role>, <role>]`** walks the criterion once per role.

- `qae-inputs/site.md` says how to sign in as each role: an account per role on a throwaway backend.
  On the Codex lane each role's password goes in the [secrets file](#a-preview-behind-a-login) under a
  name of its own (`QAE_ADMIN_PASSWORD`, `QAE_READONLY_PASSWORD`), and site.md names it.
- The explorer starts each of a role's step lines with `as <role>:`, and as each role checks that
  what the role may do works, that what it may not do is refused, and that controls it must not use
  are not shown. Before it opens, as one role, a record another role made, it takes every step that
  gives that role access (an invitation sent and accepted, a share), unless the criterion checks that
  the role is refused. A consumer's walker opened a
  journey as a crew member before the owner had confirmed the invitation, and the site's correct 403
  failed the run, since no criterion declared it (2026-11-14).
- The gate refuses a PASS whose step log has no line starting `as <role>:` for some role the criterion
  names. That a refused path was really refused is the explorer's judgment, in those lines and their
  screenshots.
- A workflow that passes `roles` to the criteria job (the roles its site step gives a login) fails a
  criterion naming any other role there, before a preview is built; without it the explorer fails that
  criterion after walking the rest.

To adopt them, copy the template's `Prepare the explorer's references and widths` step and its
plumbing (the explore job's `references` output, the verify job's `REFERENCES` line), add
`--references qae-inputs/references.json` to the acceptance-verdict line of `.vibe-verifier-qae`
(judged from the base, so it applies from the next pull request), and have the site step supply the
images and the role sign-ins. A criterion naming a reference in a repository whose manifest line
lacks `--references` is refused with that instruction.

## The ticket's criteria

A pull request's own `## Acceptance criteria` list is written by whoever opened it, so a requirement
its ticket states can go missing from it, or the list can be `- None:`. On 2026-10-13 a consumer's
pull request was reported complete while requirements of the plan it implemented were never graded:
the explorer walked only the author's list, because the ticket step wrote an empty file. The template
now reads the ticket by default, and the harness holds the pull request to its criteria as well.

- The criteria job's `Write the ticket's criteria` step is the consumer's. Its default,
  `actions/ticket`, reads a spec kept as a Markdown file in the repository: the body links each section
  it implements with a line

  ```
  Ticket: docs/plans/continuation.md#b-notification-selection-and-responses
  ```

  where the anchor is the one GitHub gives the section's heading. The file is read at the base commit,
  so a pull request cannot rewrite the spec it is graded against, and every list item of the section
  (subsections included, nested items joined to their parent) is one criterion. A body with no
  `Ticket:` line writes an empty `qae-inputs/ticket.md`, which links no ticket; a link that cannot be
  read (the file absent at the base, no heading with that anchor, a section with no items) fails the
  step.
- A section that has an `Acceptance criteria` heading of its own, at any depth below it, gives only
  that subsection's items: a plan section can hold its sources, data model and tests beside the
  criteria a browser checks. An empty one is a section with no items and fails the step; it never
  falls back to the whole section. (Linking the subsection's own anchor is fragile: GitHub numbers
  repeated headings by order, `#acceptance-criteria-3`.)
- A section whose list is the one item `- None: <why>` declares that nothing in it renders, read as a
  pull request body's `- None:` is: it gives no criterion, and the ticket file's `Read from:` line for
  it says why. A ticket left with no criterion declares `- None:` with each section's reason. A `None:`
  item beside other items is an ordinary criterion, as it is in a body, and the explorer walks it.
- Its `names:` input is a regular expression for the spec files a `Ticket:` line can point at
  (`docs/plans/continuation\.md`). A body that names one outside a code fence and has no `Ticket:`
  line fails the step, telling the author to link the section. It fails rather than warns: the
  reported pull request named its plan only as a Markdown link, and a warning would have let it
  through exactly as before. Match only sources a `Ticket:` line can link: a tracker key with no
  readable tracker, or a file bodies cite for other reasons, would fail every such pull request. The
  template leaves it empty, which asks for no line.
- Write each Acceptance criteria item as something a browser can check, as for the PR's own list.
  With `ticket-coverage`, requirements the browser cannot check stay in the section's own body with
  IDs, cited in a direct `Not checked in a browser` subsection; they still need PR proof or an accepted
  deferral, and are never silently removed from coverage. The
  explorer FAILs an item that asks for what no browser can show (that a test exists or passes, that an
  email reached an inbox, a log line, a value the site never displays), saying "not checkable in a
  browser", and the gate refuses anything but an anchored PASS: such an item fails the run until the
  spec says what a user would see instead, the pull request links a section without it, or the pull
  request proves it with a test (next item).
- A ticket written by someone outside the code (a plan a requester submits to a plan store) mixes
  what a browser can check with what it cannot: a test that must exist, a record written to another
  system, an email. The pull request body proves such a ticket criterion with one line per criterion:

  ```
  ticket-proof: TC4 -- the Estimate is written to NetSuite, which no QAE seat can open (lib/estimate.test.ts::writes the Origin inland line)
  ```

  The explorer does not walk TC4 and writes no line for it. `acceptance-verdict` requires instead that
  the line's anchor resolves in the tree at the head (`<path>::<title>` or `<path>:<line>`, never a path
  under the run's evidence, which the explorer writes), `qae-artifacts` asks no step log of it, and the
  QA review comment lists it as "not walked, the pull request proves it with a test", with the line, so
  a reviewer sees which ticket criteria no browser checked. One line per criterion: a second line for
  it, or a line naming no ticket criterion, is a finding. A line inside an HTML comment or a code fence
  proves nothing, and a ticket proven whole in a body that
  declares `- None:` needs no browser run. Like every anchor, it shows the cited test exists, never that
  it asserts the criterion; use it only for what a browser cannot check.
- A plan kept in a plan store (a plan a requester submits outside the repository, amended later) is
  read by the same step when the consumer names the store:

  ```yaml
          plans-endpoint: https://plans.example.com/api/v1   # answers GET <endpoint>/plans/<id> with {planMarkdown, amendments: [{body}]}
          plans-token: ${{ secrets.PLANS_TOKEN }}             # a read-only token of the store's
          title: ${{ github.event.pull_request.title }}
  ```

  A `[plan:<id>]` marker in the pull request's title or body (outside code fences and HTML comments)
  names the plan. Its criteria are the list items under each heading of the plan that starts
  "Acceptance" (a plan with no list item under such a heading, such as one submitted before plans
  carried one, gives its whole wording instead, every list item and paragraph outside its title and
  asides, cut as the proof audit cuts it), then each amendment's, oldest first: the items under its
  own "Acceptance criteria" heading or bold line, or, when it has none, the whole amendment as one
  criterion. An amendment that changes a plan criterion instead of adding one says so on a line of its
  own, `Replaces plan criterion 2.` (or `Replaces plan criteria 2 and 5.`, the plan's own criteria
  numbered from 1; a list item or bold reads alike): its criteria stand where the first criterion it
  still holds stood and the ones it names are dropped, so QAE grades the requester's newer wording. The
  line alone retires them, the newest amendment to name a criterion wins it, and a number the plan has
  no criterion for, or a line starting "Replaces plan criteri" that does not parse, fails the step. Only the store's amendments carry it,
  so a pull request cannot retire a criterion; the proof audit still grades the plan's whole wording. They follow any `Ticket:` section's criteria, and the step's job summary numbers them
  all, TC1, TC2, ..., so an author knows which number a `ticket-proof:` line names. The store is read
  on every run, so an amendment added while the pull request is open is graded on its next run. A plan
  with nothing to walk at all, a store that does not answer 200, or a marker with no token fails the
  step. A marker on a `Split off:` line names the plan that takes some of the proof audit's requirements, not this one, and
  is not read (a `Split off: ... -> ...` line, a list item or not). The requirements such a line gives away are
  not walked either: the step reads the line with the proof audit's own parser and rules, leaves out each criterion
  that walks a split-off requirement (an amendment walked whole and split off in part walks what it still holds,
  one criterion per requirement; a ticket left with none declares `- None:`), and lists it under `## Split off` in the ticket file as `- <ID> split to <owner>: <wording>`, which
  the job summary, `criteria`, `acceptance-verdict` and the QA review comment print. A line the proof audit refuses fails the step. The store is read from its own
  address: a redirect is not followed. Give the [proof audit](../proof-audit/README.md)'s plan and verify steps the same inputs
  and it grades the plan's whole wording, not only its Acceptance items.
- A spec kept elsewhere needs its own step in place of the default (a declared custom), or one beside it
  that appends to the same file, writing the ticket's criteria with
  the PR body's grammar: a `## Acceptance criteria` list (a ticket body that has that section can be
  written as it is), or a plain list with no headings. For tickets that are GitHub issues linked as
  `Closes #123` (the job then needs `issues: read`):

  ```yaml
        - name: Write the ticket's criteria   # CONSUMER
          env:
            GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
            REPO: ${{ github.repository }}
          run: |
            set -euo pipefail
            issue=$(grep -oiE '(close[sd]?|fix(e[sd])?|resolve[sd]?) #[0-9]+' qae-inputs/pr-body.md | head -1 | grep -oE '[0-9]+' || true)
            if [ -n "$issue" ]; then gh issue view "$issue" --repo "$REPO" --json body --jq .body > qae-inputs/ticket.md
            else : > qae-inputs/ticket.md; fi
  ```

  This is not the default: no subscribed repository's pull requests close a GitHub issue (checked
  2026-10-13), and an issue body can be edited at any time, by the pull request's author too, so it is
  never read at the base the way a file is.
  Any other tracker works the same way: find the ticket's key in the branch name or the PR body, fetch
  it with a token the step holds (a repository secret; the criteria job runs no model), and write its
  criteria. Fail the step when a linked ticket cannot be fetched, so a broken lookup never reads as "no
  ticket".
- `actions/criteria` counts the ticket's criteria as TC1, TC2, ... in addition to the PR body's, and
  passes the file's text on as the criteria job's `ticket` output. The explore and verify jobs write
  `qae-inputs/ticket.md` from that output, so every job judges the text the criteria job read, before
  any model ran.
- A ticket that lists criteria needs a check whatever the pull request says: a `- None:` declaration or
  a list that leaves one out does not drop it. A ticket that declares `- None: <why>` has none. A
  non-empty ticket in which no criteria can be found (a bold "Acceptance criteria:" line in place of a
  heading, say) is a finding, never "no criteria", so a section the reader missed cannot drop the
  ticket's requirements silently.
- The explorer walks each ticket criterion like the pull request's, with its step log `qae/TCn.md`,
  its screenshots `qae/TCn-step-k.png` and a line `acceptance-check: TCn -- ...`; `[ref:]`, `[as:]`,
  the widths and `expected-refusal:` apply to it the same way. `acceptance-verdict --ticket` requires
  its anchored PASS, `qae-artifacts --ticket` holds its log to the screenshot and width rules, and the
  QA review comment lists it, marked "from the ticket".
- The manifest template's two gate lines carry `--ticket qae-inputs/ticket.md`, a file the template
  always writes (empty without a ticket). A consumer adopting it copies the step, the job output and
  the two lines that write the file. A ticket split across several pull requests is graded whole on
  each. With `ticket-coverage`, every requirement ID in the linked section also needs proof or a
  deferral whose target already accepts ownership; the PR cannot narrow coverage by rewriting criteria.

Criteria alone no longer define coverage. Subscribe to the deterministic requirement check with
these lines (the QAE template's manifest already includes the second):

```text
# .vibe-verifier: plan-only checks, before a plan change merges
ticket-coverage --plans 'docs/plans/*.md'
# .vibe-verifier-qae: PR traceability using the workflow's body file
ticket-coverage --body qae-inputs/pr-body.md
```

The criteria job now checks out with `fetch-depth: 0`. Both its `actions/criteria` read and the
verify job's read pass their QAE manifest, so a subscribed `ticket-coverage` runs before any browser
skip, including `- None:`, unrendered paths and a carried verdict. A wrapper passes the same line
through `entries:`. A consumer updating an older copy needs that checkout and the verify criteria
step's `manifest: .vibe-verifier-qae`, as well as the manifest line. The gate grades these tags without a model.

`ticket-coverage` checks that each ID's `[proof:]` claim exists, never that the test proves the
requirement. The [proof audit](../proof-audit/README.md) does: a model grades every ID from the code
alone, and its gate, which checks every quote, runs in this verify job, so `Acceptance criteria` fails
on an unproven requirement. Its three steps go in this workflow (the criteria job plans, a job per shard
grades on the Codex runner, the verify job checks).

Tag each requirement list item before the ticket section's first subheading with `[req: P1-4]` or
`[req: P1-4, G2-3a]`. Cite each ID in an item of its own direct `Acceptance criteria` subsection or
anywhere in its direct `Not checked in a browser...` subsection. A PR body list item claims it with
`[req: P1-4] [proof: tests/trips.py]`, optionally `::literal text` inside the proof path tag, or
`[req: P1-4] [deferred: docs/plans/plan.md#p2]`. The target section must already carry
`[takes: P1-4]` at the merge base. An ID starts with a letter, then letters/digits, a hyphen, digits
and an optional lowercase letter. Comma lists work for `[takes:]` too. See the full
[coverage contract](../../docs/features/ticket-coverage.md), including qualified passes and limits.

The ticket's text is untrusted input to the explorer, like the PR body: the same tool rules and write
scope hold.

## Viewports, themes, and what a criterion does not say

**Widths** are opt-in and the consumer's choice: add `--widths 1280,375` (any widths, in pixels) to the
qae-artifacts line of `.vibe-verifier-qae`.

- The explore job's `Prepare the explorer's references and widths` step
  ([`actions/qae-inputs`](../../actions/qae-inputs/action.yml)) reads that line as the base has it and
  writes the widths, one per line, to `qae-inputs/widths`.
- The explorer walks at the browser's own width and does not resize for them. Each time it saves a
  screenshot of the viewport, the browser's page hook
  ([`actions/qae-browser/widths.js`](../../actions/qae-browser/widths.js), installed by the ui-audit hook)
  resizes the same page in place to each other width, inside the same tool call, saves a capture to
  `widths/<digest>-<width>.png`, runs the [layout audit](../../docs/features/ui-audit.md) there, and puts the
  window back. `widths.jsonl` names each capture by the digest of the explorer's screenshot. So every step is
  seen at every width, not only a criterion's end state, and its layout is measured at each one. After each
  resize it waits for two of the page's frames, at most a second: a page that stubs `requestAnimationFrame`
  draws none, and an unbounded wait held a consumer's explorers in their first screenshot until the job
  timed out (2026-11-10). The resize and screenshot also have a budget, 8 seconds a width: past it the window is
  put back, the abandoned capture resizes nothing more, and `widths.jsonl` records the step as skipped, as it does
  one a popup covers. The layout audit at that width has a limit of its own, 20 seconds: a consumer's list of
  1,128 quotes (49,447 elements, a desktop table and its phone cards) spent most of a capture in the audit, and the
  whole capture outlasted the budget, so the step lost its 375 pixel capture (2026-12-16). The page-scroll rule runs
  first, alone (at most 2 seconds; it reads one box's widths before any element), then the whole audit, which stops
  itself in the page at its limit (a page runs one script at a time, so an audit left running would hold the next
  width's screenshot and the explorer's next action). Once one width's audit runs out, the widths after it get the
  page-scroll rule alone, and a width whose screenshot runs out of time skips only itself. When the audit
  runs out, its late findings are dropped, the capture stands, and `widths.jsonl` marks it `"audit": "page-scroll
  only"`; `qae-artifacts` then names that step and width in a note that does not block, so a person sees which checks
  did not run. A layout finding the audit was measuring keeps the width it was measured at. So the hook holds the explorer
  no longer than those limits and the window's put-back.
- A capture is skipped while a popup floats over the page: a visible, opaque menu, listbox or tooltip at least 8
  pixels a side that is, or sits within four levels of, an element positioned absolute or fixed (a dropdown's or
  tooltip's popper), outside any header or navigation landmark. The explorer's next action may need it, and a resize
  can close it. A trigger's `aria-expanded` is not read: a consumer's sidebar toggle says expanded for as long as the
  sidebar shows, and read as an open popup it stopped every capture (2026-11-09). A menu in a header or navigation,
  fixed or not, and a tooltip kept for screen readers do not stop captures either. An open map popup (Leaflet's `.leaflet-popup`,
  Mapbox GL's `.mapboxgl-popup`, MapLibre's `.maplibregl-popup`) stops a capture the same way, though it has no role:
  a resize refits or pans the map, the popup moves with its marker, and the map's box clips it, so a consumer's
  explorer could not close a group popup it had just opened (2026-11-15). `disturbed: true` in `widths.jsonl` says the page's accessibility tree
  read differently after the round trip than before it.
- A capture is also skipped while a text field holds input the explorer typed and has not sent: a field the page
  received an `input` event for (an input, a textarea or a contenteditable editor), still on the page, enabled and
  not empty. A page that swaps layouts at a breakpoint by rendering its route again (a split screen that becomes the
  phone page) drops that draft on the resize, and the explorer's next action then lands on an empty form (a
  consumer's survey builder, 2026-11-10). Events, not values, mark typing: React copies each value it renders into
  `defaultValue`, and a value a script sets is not typing. A form's submit or reset ends its fields' drafts, so the
  step after Send is captured again; boxes, sliders, file pickers and a select's option are choices, not drafts. A Save
  that is not a form submit and leaves the field filled keeps the draft until the page reloads or navigates, so that
  page's end state is captured by the reload the explorer makes after a save, or by an earlier step of the criterion.
- A page that is not an HTML document (`document.contentType` without "html", such as an API's JSON response the
  explorer opens to check a criterion about the API) is not resized: it has no layout to see at another width.
  `widths.jsonl` records its type and address (no query) instead, `{"shot": "<digest>", "not_html":
  "application/json", "url": "<address>"}`, and `qae-artifacts` holds a criterion whose step screenshots all showed
  such pages to no width; an HTML step in the same criterion still needs its captures. A record counts only when the
  harness's network record (`network-*.log`) shows that address loaded as a page answered with a type that is not
  HTML, so a line naming an ordinary page the run loaded exempts nothing. Two large JSON responses of a consumer outlasted the capture's
  time limit at 375 and the gate refused the criterion for it (2026-12-16).
- A width a criterion names itself ("at 375 by 812, ...") is still the explorer's to walk: the captures stand in
  for the generic check of every criterion at every width, not for what a criterion asks.
- Why the harness and not the explorer: across 660 walked runs of the subscribed repositories (2026-11-09),
  checking widths was 27% of the explorer's tool calls, and none of 185 distinct FAIL verdicts came from that
  check: the two about a width were at a width the criterion named (375 in one, the default 1280 in the other).
  The captures add the layout audit at every width on every step, which the explorer's end-state screenshots
  never had. The explorer's own width steps resized in place in 72% of 3,665 sampled, as the hook does.
- `qae-artifacts` refuses a criterion whose step screenshots (`qae/ACn-step-k.png`), with the harness's captures
  of them, include none of a declared width, read from each PNG's header (a browser screenshot is as wide as
  its viewport), and a step screenshot that is not a PNG. A capture counts only when its file is in the
  evidence and as wide as `widths.jsonl` says, and a step that showed a page that is not HTML counts for no width
  (above). A consumer copy whose prompt still asks the explorer to resize
  passes the same way. Feature re-walk logs are not held to it.
- The widths live in the manifest and nowhere else, so the explorer and the gate cannot disagree. The
  line is judged from the base: a pull request that adds or drops `--widths` changes the next one. The
  same step writes the line's `--allow-console` and `--allow-request` patterns for the explorer the
  same way ([below](#the-adjudicator-the-artifacts-decide-not-the-prose)).

**Themes**: when `qae-inputs/site.md` says the site has more than one theme (light and dark), the
explorer checks each end state in every theme. No gate checks it: which theme a screenshot shows is
not readable from its header. The layout hook also measures text contrast once per page in a window of its own with
the system set to dark ([low-contrast](../../docs/features/ui-audit.md)). A site that picks its theme from that setting
shows its dark theme there; a theme the site keeps in local storage (one the explorer's toggle chose, say) is the one
that window shows instead, light or dark.

**Beyond the criteria**, on each criterion's screen, the explorer also uses every action control the
criterion touches through to its end state (a save that is saved, not a button that is only shown),
reloads after a save to check the entered values persisted, and, only when that screen has a form or
another input, tries one invalid input in it, expecting a handled error rather than a crash or a blank
page. When it types a value into a field and then presses a button that uses it (Apply, Save, Add, Search), it
presses that button both ways, once for each such button: straight away with the cursor still in the field, then
with a new value after leaving the field. A consumer's group Apply did nothing while the date field it read still
had focus (2026-10-22): one walk left the field first, saw it work and passed the criterion, and a second walk of
the same code pressed it straight away and failed it. The second press costs a few turns a button, not a walk, so
the [turn cap](#the-turn-cap) is unchanged; no run has measured it yet. Each is a step of that criterion, with its screenshot, and any that fails makes the criterion a
FAIL. They are for criteria only: a [re-walked feature](#re-walking-the-features-a-pull-request-touches)
is checked for what its states say. No gate checks them: what counts as every control a criterion
touches, or as a handled error, is judgment. Two structural checks still apply. A save that answered 400 or worse fails the network check,
and so does the invalid input's request, if it reaches the server, unless a criterion of the run declares that
refusal in its own text (`expected-refusal: 422 /api/profile`,
[below](#the-adjudicator-the-artifacts-decide-not-the-prose)). The declaration counts for every criterion
of the run, as the gate reads it: one in the pull request's own criteria also covers the ticket's criterion
that restates it, so a plan written before its route existed needs no edit. The status and URL must still
match exactly, and a declaration never excuses a 5xx. The same words in a step line declare
nothing, except a 400 or 422 to the step the explorer marks as its invalid-input probe while the page shows a
handled error ([below](#an-invalid-input-refused-with-a-handled-error)). The explorer is told to prefer an invalid
input the page refuses before sending anything, and never to navigate to a URL that neither the criterion names nor the site links to: on a consumer's live
run (2026-10-07) "try one invalid input" on a criterion with no form sent it to an invented URL, whose
404 the network check refused.

## The turn cap

On the Claude lane `claude-code-action` stops the explorer at `--max-turns`, and a run that stops there
fails the explore job even when the site is correct. A fixed 80 did that on a consumer (2026-10-07): two
ticket criteria at two widths took 54 turns, then more than 80 on a re-run of the same head, under the
old prompt, which walked each criterion at every width. So the template's `Prepare the explorer's
references and widths` step ([`actions/qae-inputs`](../../actions/qae-inputs/action.yml)) sizes the cap
to the run and declares it as its `max-turns` output, which the explorer step passes as `--max-turns`:

- One walk is one criterion (the pull request's or [its ticket's](#the-tickets-criteria)) as one role
  it names in `[as: ...]`, or up to three states of one feature in `qae-inputs/features/`: one walk a
  feature at the default `--max-states 3`, and one more for each three states above that. No run has
  measured the turns a state takes, so that proportion is a guess. Themes are not counted: whether a
  site has two is prose in `qae-inputs/site.md`, not a fact the step can read. Widths are not counted
  either: the explorer walks at the browser's own width, and the harness
  [captures the others](#viewports-themes-and-what-a-criterion-does-not-say) inside its screenshot calls.
  A width a criterion names itself is part of that criterion's walk.
  [Splitting](#splitting-a-large-pull-request-across-explorers) counts walks the same way. A consumer copy
  whose prompt still asks the explorer to resize for every width gets the same smaller cap once its
  `actions/qae-inputs` pin moves past this count, and can run out of turns: copy the template's prompt
  before moving the pin.
- The cap is 40 plus 30 a walk, never below 80 and never above 240. It was sized on that consumer's
  runs under the old prompt, with each width counted as a walk: 18 to 39 turns for two or three
  criteria at one width, 44 for one criterion at two widths with a form, and 54 to 60 for two criteria
  at two widths, each at most half the cap it was then given, and the cut-off run's cap twice the 80 it
  stopped at. With widths no longer counted, two and three criteria get caps of 100 and 130, still at
  least twice the one-width runs; checking widths was 27% of the explorer's tool calls
  ([above](#viewports-themes-and-what-a-criterion-does-not-say)), which the harness now does. No run
  of the new prompt has measured its turns yet. The slowest turn there took 4.5 seconds, so 240 turns
  still end inside the explore job's 30 minutes.
- A site slow to walk sets `turns-per-walk` on the criteria job's `actions/criteria` step (default
  30). The cap is then 40 plus that many a walk, with the same floor and ceiling, and each explorer
  is [sized](#splitting-a-large-pull-request-across-explorers) for as many walks as the cap reaches
  before 240: four at 50, three at 60. The criteria job's `turns-per-walk` output carries the number
  to `actions/qae-inputs` in the explore job (`turns-per-walk: ${{ needs.criteria.outputs.turns-per-walk }}`
  in the template), so the cap and the split never disagree. The case for it: a consumer whose 3D
  pages render in software on a GPU-less GitHub runner took 121 to 188 turns for five walks (about
  31 a walk on average, 38 at the slowest), and four of its fourteen five-walk explorers stopped at the 190
  that 30 a walk gave them, with every criterion they had walked passing and no verdict written
  (2026-11-30). A retry passed about half the time. More explorers are more runners at once; with
  `max-shards` too low for the walks, the job warns as it does for any oversized split.
- A run that reaches the cap still fails the job: the cap bounds a runaway, it does not pass one.
- One explorer of [several](#splitting-a-large-pull-request-across-explorers) is sized to its own
  share of the criteria, plus the feature re-walk when it is the first.

The Codex lane has no such cap: the pinned Codex CLI's `exec` takes no turn limit, and the job's
`timeout-minutes` bounds it. A consumer's copy made before the cap was sized still passes
`--max-turns 80`, and keeps that cap until it copies the template's explorer line.

## A browser call that never returns

The explore job sets `MCP_TOOL_TIMEOUT: "120000"` in its `env`, and Claude Code ends any one browser
call that runs longer than those two minutes, handing the explorer an error. The explorer then walks
on, or FAILs the criterion it was on, and still writes its verdict before the job's `timeout-minutes`.
Unset, the Claude Code the pinned `claude-code-action` runs waits on a call with no limit of its own, and playwright-mcp gives `browser_evaluate`
none: a script whose promise never settles holds the explorer until the job is cancelled. On a consumer
(2026-12-01) one explorer of three made 43 browser calls in its first 7 minutes, then waited 42 minutes
on one, and the job's time limit cancelled it with no verdict for its three criteria. The others, with
four and three walks, finished in 15 and 9 minutes, so more turns or more minutes would not have
helped: only a limit on the call does. Two minutes is twice playwright-mcp's own 60-second navigation
limit; the longest wait an explorer chose there was 12 seconds.

`claude-code-action` reads the variable from the job's env (its `action.yml` passes `env.MCP_TOOL_TIMEOUT`
to Claude Code), so it sits on the job, not on the explorer step. A consumer copy made before it has no
limit until it copies those two lines. The Codex template carries the same lines, so the two templates
still differ only in the explorer step; Codex does not read the variable, and its calls are not changed by it.

## Splitting a large pull request across explorers

Opt-in. One explorer is sized for six walks: the [turn cap](#the-turn-cap) is 40 plus 30 a walk and
stops growing at 240. With `turns-per-walk` raised for a slow site it is sized for fewer: as many
walks as 40 plus that many each reach before 240 (four at 50, three at 60). A consumer's pull request listed 13 broad criteria at two widths, which the
old prompt walked at both. Its one explorer made one shallow pass (about four steps a criterion,
against about six on small pull requests), never signed in as two of the three roles it had logins
for, stopped after 9 of its 30 minutes and FAILed 9 criteria as not completed. A consumer with more
than one QAE runner can give each runner a share of the criteria instead.

**When it happens.** The criteria job counts the walks as the [turn cap](#the-turn-cap) does: each
criterion of the pull request and of [its ticket](#the-tickets-criteria), once per role it names in
`[as: ...]`; the widths on the manifest's qae-artifacts line add none. Feature re-walks are not
counted: which features are re-walked is selected from a checkout, and this job has none. It plans
one explorer for every six
walks (or as many as `turns-per-walk` sizes one for), rounded up, never more than `max-shards`, and never more than there are chains of criteria,
because a criterion is never split and neither are [criteria that build on each
other](#criteria-that-build-on-each-other). The job's log shows the count (`shards: [1,2,3]`), the
walks, each chain (`chain: AC2, AC3, AC4 (3 walks, one explorer)`), and one warning when the
explorer with the most walks has more than it is sized for, so an oversized pull request is visible
before any explorer starts. With the default `max-shards: 1` there is always one
explorer, and those log lines are all this job adds.

**How to turn it on.** In the criteria job, raise `max-shards` on the `actions/criteria` step to the
number of QAE runners that can run at once, and on a site slow to walk raise `turns-per-walk` on the
same step ([the turn cap](#the-turn-cap)). The template's explore job is already a matrix over the
criteria job's `shards` output, so a workflow copied from it needs nothing else. The walks need no
manifest. The template still fetches `.vibe-verifier-qae` with `gh api` into `qae-inputs/manifest`
(the base's copy, or the pull request's own where the base has none) and passes it as `manifest:`,
for a subscribed [ticket-coverage line](#the-tickets-criteria). A wrapper passes its gate list as
`entries:` instead, as it does to `actions/gates`.

**What each explorer does.** Every explore job runs the same steps.

- [`actions/qae-inputs`](../../actions/qae-inputs/action.yml) is given the explorer's number
  (`matrix.shard || 1`) and how many there are (`strategy.job-total`). It shares the criteria out,
  the same way in every explore job: largest walks first, each criterion, or chain of criteria that
  build on each other, goes whole to the explorer with the fewest walks so far, the lowest-numbered
  on a tie. Equal-sized criteria keep document
  order. This avoids placing a late multi-role criterion on an already busy explorer. Each final
  share keeps document order and original criterion numbers. It declares the sentence the prompt
  gives that explorer: "Your share of the criteria is AC1, AC4, TC2: you are explorer 2 of 3. Walk
  only those, and write a verdict line for each of them and for no other criterion; ...", then the
  chains in its share ("AC2, AC3 name each other by number, so they may build on each other: walk
  them in that order, ...") and [its tag](#criteria-that-build-on-each-other). The model never works its share out,
  and the explore job's log names the share. On the Claude lane the turn cap is sized to it.
- Only the first explorer re-walks the [features](#re-walking-the-features-a-pull-request-touches),
  and its load starts at the re-walk's walks, counted as the turn cap counts them. A selected
  feature with no walked step fails the gate, so the explorer that carries the re-walk takes fewer
  criteria and reaches it in its time. When the re-walk outweighs the criteria it would get, it gets
  none and is told to re-walk only. Every explore job runs the selection step, so that all of them
  count the same features and make the same assignment, and `actions/qae-inputs` then removes
  `qae-inputs/features/` for every explorer but the first.
- An explorer with nothing to walk fails before any model runs: the criteria changed after the
  criteria job counted them.
- After the explorer, a workflow step copies its verdict to `verdicts/<n>.md` and puts the
  explorer's number in the name of everything else it left, so that the evidence of all of them fits
  in one directory: `session-*/`, `console-*.log` and `network-*.log`, which the gates read by those
  names, become `session-<n>-*/` and so on, and every other file moves under `shard-<n>/`, except
  a criterion's own (`qae/ACn*`, `qae/TCn*`), the feature logs, `references/` and the
  [page record](#an-error-a-page-outside-the-site-logged) `console-pages.jsonl`, which keep their
  places. The session log names the files it saved by their paths, so the step renames those paths
  in it too, and a network record the explorer saved is still found by `qae-artifacts`.
- The same step holds the explorer to its share, which `actions/qae-inputs` declares as its
  `share-ids` output (`["AC1","AC3"]`, a step output the explorer cannot change). A criterion's own
  files keep their places only for a criterion of the share: the files of any other move under
  `shard-<n>/qae/`, where the gates still read its network record, and its `acceptance-check` line is
  left out of `verdicts/<n>.md`, with a warning that names it. The verdict counted for a criterion is
  the one of the explorer whose share it is. `verdict.md` itself goes under `shard-<n>/` whole, as
  the explorer wrote it. A consumer's explorer given AC1 and AC3 also walked TC1 and TC3, the shares
  of two others, and the merge refused the run although each criterion had its own explorer's verdict
  (2026-10-15). A copy of the step whose `actions/qae-inputs` pin declares no share fails here,
  before anything of the explorer's is kept. A consumer copy made before this keeps every
  criterion's files in place whatever its pins, so moving the pins is not enough: copy the step too.
- Each explorer uploads its evidence under its own name: `qae-artifacts-<run_attempt>` for the
  first, `qae-artifacts-<run_attempt>-<n>` for the others. The usage artifact is named the same way.
- The verify job merges them. It takes each planned explorer's evidence from the newest attempt
  that explorer left any in, so running one failed explorer again is enough (measured on a re-run of
  one matrix job, 2026-10-08: the verify job sees every attempt's artifacts). Two explorers that
  left the same path with different content fail the step: nothing is overwritten. The one
  exception is the page record, one line per console error or uncaught exception, which the gate reads under
  one name: every explorer's lines are appended to it. An explorer that
  left no verdict has no `verdicts/<n>.md`, its criteria have no verdict line, and
  `acceptance-verdict` refuses them.

### Criteria that build on each other

Explorers of one run share the preview and its data. A consumer's pull request listed seven
criteria, each working on the record the one before it created ("On the record from item 4, take a
snapshot"). Split across three explorers, the one given the fifth had created no record, opened the
one another explorer had created from a list both could see, and took its snapshot while that
explorer still had the fourth criterion's extra line on it. It failed a correct criterion on a total
that included the line. Two rules keep an explorer off another's records:

- **A chain stays with one explorer.** A criterion that names another of its list by number is
  chained to it, and so is every criterion either names in turn: `item 2`, `items 2 and 3`,
  `criterion 4` and `criteria 4, 5` count in the criterion's own list (the pull request's AC, or the
  ticket's TC), and `AC3` or `TC1` names one of either list outright. A chain is shared out whole,
  as one criterion is, and counts as one toward how many explorers there are, so the seven criteria
  above are one explorer's. Its explorer is told to walk them in order, on the records they made. A
  dependency that names no number ("the profile", "the customer from the preamble") is not seen:
  write the number, or the tag below is all that keeps the explorers apart. The form that does not
  depend on how the prose is worded is `[after: AC2]` (or `[after: AC2, TC1]`) anywhere in the
  criterion: it is read as these ids, and no gate takes it for an annotation. A number that names no
  dependency ("add items 2 at a time") chains criteria that did not need it, which costs
  parallelism, never a verdict.
- **Every explorer of several has a tag**, `qae-<run id>.<attempt>-e<n>` (`actions/qae-inputs`
  reads the run and attempt; a re-run's explorer does not take an earlier attempt's records for its
  own). Its prompt says: every record you create carries your tag (a name a criterion gives is that
  name followed by the tag), and open, change or judge only records that carry it or that existed
  before the run; never pick another explorer's record from a list; and where a criterion of yours
  builds on a record a criterion outside your share creates, create your own first. One explorer
  walks with no tag and its records are named exactly as the criteria say.

The browser also measures every page the explorer opens. The [layout record](../../actions/qae-browser/ui-audit.js),
a second `--init-page` in both lanes, runs the layout audit a second after each load and navigation, once the
explorer stops typing, half a second after a text field appears, and at once when a button gains a spinner, and appends each finding to `ui-audit.jsonl`: rows that do not line up, controls
touching, a spinner off its button's middle, a badge's mark off its circle's middle, walls of text, raw values, text cut off, text printed over the text beside it, a short label on two lines, a table scrolling beside room for it (also measured in a 1920px window of the hook's own) or by a sliver, page bands on uneven gutters, on a phone a card inside a card and text wrapped a word or two a line beside empty width, text too faint to read in light or dark mode, a field too small for what it asks (measured again once the explorer stops typing), an icon or spinner whose ink sits off its button's middle (read from screenshots of the control), two buttons in one dialog or form with the same name, a modal that Escape or a click on its backdrop leaves open (replayed in windows of the hook's own, so the explorer's tab never gets the key or the click). With several explorers the
step above moves each one's record under `shard-<n>/`, where the [ui-audit gate](../../gates/ui_audit.py) reads it
([docs/features/ui-audit.md](../../docs/features/ui-audit.md)). The explorer never sees the record. The same hook
also reads again half a second after a dialog, alert or status message appears, and writes every sentence and label
the pages show to `copy.jsonl`, which the Codex lane's copy-audit step grades for plain English
([harnesses/copy-audit/README.md](../copy-audit/README.md)).

The browser holds each explorer of several to its tag. `actions/qae-inputs` writes
`qae-inputs/isolation.json` in the workspace: the explorer's tag, and every record id (a UUID, 24 hex
digits or a ULID) a criterion outside its share names, the fixtures another explorer's criteria use.
The [page record](../../actions/qae-browser/console-pages.js), which playwright-mcp runs for every
tab, reads it from the directory playwright-mcp runs in and routes each fetch and XHR:

- A JSON answer reaches the page without any object whose own text carries another explorer's tag
  (`qae-...-e<n>`, of any run): a list never shows another explorer's survey, quote or order to
  open. A record that holds another explorer's record in a field of its own (a friend request's
  `profile`) is dropped whole too, since the page reads it with that field; a list in a field only
  loses its items. A record that is itself another explorer's, and every later request on its id, is answered
  409 by the harness and never sent; the error starts `Vibe Verifier QAE`.
- A DELETE of a fixture a criterion outside the share names is answered 409 the same way. Reading
  and changing a declared fixture are not stopped.
- Each record a POST of the explorer's created (answered 201: the `Location` header, or the body's
  `id`) and each record id a request's path named are written to the page record.

The [qae-artifacts gate](../../gates/qae_artifacts.py) (its rule 7) fails the run on each request
the harness refused, and on each record one explorer's request named that exactly one other explorer
created: that catches an explorer that left its tag off a record, which the list cannot hide. A
refused request's own 409 is not judged again as the site's. One explorer has no file, and nothing
is routed. What the harness cannot see: a request a snippet sends through Playwright's own client
(`page.request`), a record a page renders from HTML rather than JSON, and a record that existed
before the run, which any explorer may open (keep a criterion that changes one in a chain with every
criterion that reads it). The chain is code, so criteria that name each other are never split,
whatever the model does.

**Names.** The first explorer's job is `Acceptance criteria: walk` (`qae-explore` in a copy made
before the check names), and the others are `Acceptance criteria: walk (2)`, `(3)`, ... The matrix's
first value is blank for that: GitHub names a matrix job `<name> (<value>)` and leaves a blank value
out, and shows a name that is an expression unevaluated when the job is skipped (both measured,
2026-10-08). So a branch rule or a dashboard that names the first explorer's job finds it on every
pull request, split or not.

**What a consumer must do.**

- **Have the runners.** N explorers at once need N QAE runners, and on the Codex lane N logins
  ([below](#the-explorer-on-codex-the-openai-subscription-with-the-login-on-the-runner)). With fewer,
  the explorers queue: nothing fails, and the split saves less time.
- **Name the criterion a criterion builds on.** A site step that resolves a shared preview hands
  every explorer the same site and its data, and the explorers run at the same time. A criterion
  that works on what another left behind (a record it created, a setting it changed) names that one
  by number, so that one explorer walks both, in order ([below](#criteria-that-build-on-each-other)).
  A setting one criterion changes for the whole site still reaches the others: keep such a change
  in one chain with every criterion that reads it, or off the list.
- **Make what the site step creates unique per explorer.** The step runs in every explore job. A
  login it creates gets the explorer's number in its name (`matrix.shard || 1` is available to the
  step), or two explorers sign each other out or collide on one account. A site it starts on a
  runner that shares its machine's ports with other runners needs a port per explorer.
- **Require `Acceptance criteria`** (`qae-verify` in an older copy). The extra explorers' checks
  exist only on a large pull request, so no
  branch rule can name them. On a split run the verify job fails unless every explorer's job
  succeeded, after its gates have run.
- **The dashboard needs nothing new.** A [dashboard](../../docs/dashboard.md) that lists
  `Acceptance criteria: walk` counts the extra explorers (`Acceptance criteria: walk (2)`, ...) as
  that job; while copies of an old and a new name run, it lists both. Each explorer's
  usage artifact is read by its own name ([`docs/USAGE-CONTRACT.md`](../../docs/USAGE-CONTRACT.md)).

A consumer's copy made before the split keeps working after a pin bump: `actions/criteria` and
`actions/qae-inputs` default to one explorer. It still reads the verdict from a comment until it
takes the template's verify steps.

## Which pull requests need a check

`bin/vibe-verifier criteria`, through `actions/criteria`, decides it in the criteria and verify jobs
with the same code. Each job fetches the PR body and changed paths itself, so an edit to the body between them can make
them disagree, as it already could for the gates. A pull request needs no browser check when:

- its body declares `- None: <why>` under `## Acceptance criteria`, or
- its body lists no criteria (none under an `Acceptance criteria` heading; a body with no such
  heading lists none, whatever bullets it has) and every changed path (both names of a rename) is
  one no site serves:
  anything under `.github/` or `docs/`, a `.vibe-verifier*` manifest, `LICENSE*`, or a file named
  `README.md`, `CLAUDE.md`, `AGENTS.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`,
  `CODEOWNERS`, `.gitignore`, `.gitattributes` or `.editorconfig` at any depth.

Neither applies when the workflow supplies [ticket criteria](#the-tickets-criteria) (or a non-empty ticket
in which none can be found): the ticket's requirements are checked whatever the pull request declares.
Criteria win over paths: a pull request that lists one is explored whatever it touches. One that lists
none and changes anything else still fails, because it has not said what to check, unless its workflow
supplies criteria for it, as for a [dependency update](#dependency-updates). The list is
adapted from the no-plan allowlist of a private predecessor's QAE, narrowed from every `*.md` to those
names because a markdown file elsewhere can be a page the site renders. A repository whose site renders
`docs/` lists criteria on those pull requests, and the review comment shows every skip, so a wrong one
is visible. When nothing needs checking, the explore job builds nothing and the verify job runs no
gate.

### A walk that still holds

An update that merges the default branch into a pull request (the [pull sync](../../actions/pull-sync/README.md),
or its author) is a new head, and without more the explorer would walk every criterion again even when
nothing a browser could see changed. Given a token that can read the repository's actions (the template
passes `GITHUB_TOKEN` to the criteria job's `actions/criteria` step and gives that job `actions: read`),
the criteria job carries the last walk's verdict instead when all of these hold:

- an earlier run of the same workflow for this pull request (GitHub lists the pull request on the run,
  and the run started after the pull request was opened, since GitHub also lists a closed pull request's
  old runs against a new one from the same branch name; a fork's runs never count) concluded
  success and left explorer evidence (an artifact named `qae-artifacts-*`): it walked the criteria and
  passed. A run that walked nothing, a carried one among them, leaves none, so a carry points at a walk;
- that run's head is an ancestor of this one, and every file that differs between them is one the list
  above calls unrendered (GitHub's compare; a list of 300 files, which GitHub may have cut, never carries);
- none of those files is that run's own workflow file or one of this catalog's manifests
  (`.vibe-verifier*`, which the verify job's gates read), so a pass forged by editing either and then
  reverting the edit is never carried;
- this head has every commit of the base branch: the walk tested the head merged with the base, so only
  a head that has the whole base is a tree the earlier walk vouches for (the pull sync's update is one);
- the pull request's body, which holds the criteria, was not edited after that run started, and the
  verify job reads the same body the criteria job did (a digest of it travels with the facts);
- the workflow supplies no ticket criteria.

Every fact comes from GitHub's own records (`actions/criteria/carry_facts.py`), never from a comment,
and a read that fails carries nothing. The criteria job passes the facts it read to the verify job (its
`carry` output, written to `qae-inputs/carry.json`), which decides on them rather than reading its own,
so the two jobs cannot disagree about a carry. The explore job is then skipped, the verify job runs no
gate, and the QA review says `passed on an earlier head` and names the run. Measured on 2026-10-12 over
the merges of the two weeks before, a quarter touched only such files (from 4% in one repository to 51%
in another), so about one update in four skips the walk. The consumer's own tests still run on every
head.

## Dependency updates

A Dependabot pull request could not go green on a Claude-lane consumer, for three reasons, all seen on
one consumer's four security updates (2026-10-06):

- **The explorer refused the run.** `claude-code-action` stops a run a bot started unless
  `allowed_bots` names the bot. The template names `dependabot[bot]`, and the repository's own pull
  sync bot when its `PULL_SYNC_BOT` variable names one (an update by the [pull sync](../../actions/pull-sync/README.md)
  makes that bot the run's actor), and no other: `*` would let any App that can open a pull request
  start the explorer with a body it wrote.
- **The run had no model token.** A run Dependabot starts reads the Dependabot secret store, never
  the Actions one (its log says `Secret source: Dependabot`), so `CLAUDE_CODE_OAUTH_TOKEN` is empty
  there until the repository adds it to that store. The workflow's `permissions:` apply to that run's
  `GITHUB_TOKEN` as to any other, so the QA review comment is still posted.
- **The body says nothing to check.** It has no `## Acceptance criteria` section, so it lists no
  criteria and the verdict gate refuses it. (Read as a plain list it was 105 of them, one for each
  line of a changelog; a body is read by its heading only since then.)

Folding each update into a pull request a person pushes and describes works, and does not scale. A
dependency update is not skipped either: it is the pull request most likely to break a page nobody
edited. A consumer that takes them does three things, in this order.

**1. Start the site in a container.** GitHub keeps the two secret stores apart so that a dependency
update, third-party code nobody has read, cannot reach a repository's secrets. The template's site
step installs, builds and serves on the runner itself, as the user the explorer step then runs as
with the token in its environment: an install script, or the server still running beside it, can read
it from there. Every pull request that changes a dependency has that exposure; a Dependabot one
changes nothing else. So the install, the build and the server go in a container that is given the
tracked files read-only and nothing else: no secret, no token, an unprivileged user with no
capabilities, and one published port. In place of `npm ci` and the template's site step (node stays,
for the browser toolchain; drop `cache: npm`, which restores a directory the runner no longer uses):

```yaml
      - name: Build and start the site under test   # CONSUMER
        id: site
        env:
          IMAGE: node:24-bookworm-slim@sha256:<the digest you pin>
        run: |
          set -euo pipefail
          mkdir -p qae-artifacts/qae qae-inputs
          src="$RUNNER_TEMP/qae-site"
          mkdir -p "$src"
          git archive HEAD | tar -x -C "$src"
          docker run --detach --name qae-site --user node --cap-drop ALL --security-opt no-new-privileges \
            --publish 3000:3000 --volume "$src:/src:ro" --env NEXT_TELEMETRY_DISABLED=1 \
            "$IMAGE" sh -ec 'cp -R /src /home/node/site && cd /home/node/site && npm ci && npm run build && exec npm start'
          (docker logs --follow qae-site > qae-artifacts/server.log 2>&1 &)
          for i in $(seq 1 120); do
            if curl -fsS http://localhost:3000/ > /dev/null 2>&1; then
              echo "site up after ${i} tries"; echo "url=http://localhost:3000" >> "$GITHUB_OUTPUT"; exit 0
            fi
            if [ "$(docker inspect --format '{{.State.Running}}' qae-site)" != true ]; then
              echo "::error::the site's container stopped before the site answered"; tail -50 qae-artifacts/server.log; exit 1
            fi
            sleep 5
          done
          echo "::error::site did not answer on http://localhost:3000 within 10 minutes"; tail -50 qae-artifacts/server.log; exit 1
```

The copy is `git archive` of the checkout, so the container sees the tracked files of the revision
under test and nothing the runner holds. What the site needs to be whole goes in the same container:
the pilot's contact form sends mail, so its step also starts a small SMTP sink there, which accepts
every message and keeps none, and the send is a criterion instead of a 500.

**2. Add the token to the Dependabot store**, and only after step 1:
`gh secret set CLAUDE_CODE_OAUTH_TOKEN --app dependabot`. It is the one secret that store needs.
What stays exposed: the container shares a kernel with the runner, and the explorer reads the pull
request body, which on a Dependabot pull request quotes the release notes of the package. Those are
untrusted text like any body, under the same [tool rules and write scope](#rules-the-harness-obeys-each-from-a-real-run).

**3. Supply the criteria.** The [ticket's criteria](#the-tickets-criteria) step is where a workflow
states what a pull request is held to when its body cannot. For a pull request that changes only the
package manifest and its lockfile, the pilot writes a file of its own, read from the base branch so
the pull request cannot rewrite what it is judged against:

```yaml
      - name: Write the ticket's criteria   # CONSUMER
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          REPO: ${{ github.repository }}
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
        run: |
          set -euo pipefail
          : > qae-inputs/ticket.md
          other=$(grep -cvxE 'package(-lock)?\.json' qae-inputs/changed-files || true)
          if [ -s qae-inputs/changed-files ] && [ "$other" = 0 ]; then
            gh api "repos/$REPO/contents/.github/qae-dependency-criteria.md?ref=$BASE_SHA" \
              -H 'Accept: application/vnd.github.raw' > qae-inputs/ticket.md
            if [ ! -s qae-inputs/ticket.md ]; then echo "::error::.github/qae-dependency-criteria.md is empty at $BASE_SHA"; exit 1; fi
          fi
```

The file is a `## Acceptance criteria` list of what must still work when only dependencies moved: the
pages that render, a design reference, the form that sends. They are graded as `TC1`, `TC2`, ... like
any ticket's, the decision is by changed path and not by author, so the same change made by hand is
held to them too, and a pull request that also lists criteria of its own is held to both.

A `.github/dependabot.yml` that groups security updates (`applies-to: security-updates`) makes
several advisories one pull request and one walk; it changes nothing above.

## The QA review comment

The verify job's last step ([`actions/qa-review`](../../actions/qa-review/action.yml), `bin/vibe-verifier
qa-review`) keeps one comment on the pull request, edited in place on every run, whose first line is
`<!-- vibe-verifier:qa-review -->` and whose heading is one of:

| Heading | When |
|---|---|
| `## QA review: not required ✅` | the pull request needs no check; the comment gives the reason |
| `## QA review: not walked, model usage limit ⚠️` | every explore job failed on the model's usage limit; the check passes with a warning, and the comment names each limit and when it resets and records the head as limited ([below](#when-the-explorer-hits-a-usage-limit)) |
| `## QA review: could not run ⚠️` | the explore job did not finish, or the verify job stopped before its gates ran, so nothing was judged |
| `## QA review: passed ✅` | the gates passed |
| `## QA review: changes needed ❌` | the gates refused |

Earlier rows win. The state comes from the jobs' and the gates' outcomes, never from the explorer's
prose: under it the comment has a table with one row per criterion (✅ PASS, ❌ FAIL, ⚠️ no verdict, 🧪 a ticket
criterion the pull request proves with a test) and the sentence the explorer wrote of what the browser showed, then
a table of re-walked features with the states each left unwalked, then, collapsed, the step each sentence was
anchored to. A changes-needed review opens with a GitHub alert saying what to do next. It links the head commit it
judged and the run. A criterion with a step the explorer
retried after an environment error says so on its row, with what the gate found: `(step 5
retried once as step 6 after an environment error: POST /api/dashboard answered 500)`, or why the retry did not
count ([below](#a-step-retried-after-an-environment-error)); the action's run reads `qae-artifacts/` in the verify
job's workspace and the changed paths the manifest's `qae-artifacts` line gives the gate (`--changed-files`, read from
the base as the gate's line is), so the row says what the gate decided. Rows use no checkboxes: anyone who can
write to the repository can tick one, which would edit the comment. A re-walked feature's row adds
`Note: this pull request changed its Verify section: N lines added, M removed` when the pull request
edited the steps that judged it (or that it added the feature), comparing the map the QAE manifest's
`acceptance-verdict` line names in the job's checkout with the merge base; the action's `manifest`
input names that manifest (default `.vibe-verifier-qae`). A checkout with no base history gets a line
saying the edit could not be read. After the rows, a passed or changes-needed review lists under **Not yet blocking** every
finding a gate of this job's gates step reported under `--soak` (`copy-audit`, `ui-audit`), read from the file
`actions/gates` names in the job's `RUNNER_TEMP` ([docs/GATE-CONTRACT.md](../../docs/GATE-CONTRACT.md)), so the
people reading the pull request see what the soak gates found and not only the job log. It edits only a comment posted by
`github-actions[bot]` that starts with the marker. The explorer posts no comment of its own: the gate's
input is the verdict file in the run's evidence, and this comment is the only one a run leaves. How
it is worded follows the catalog's [comment rules](../../docs/comments.md). On a pull request from a fork the workflow token is
read-only, so the review step cannot post there and fails the verify job.

### When the explorer hits a usage limit

A subscription's usage limit fails the explore job before the explorer walks anything. When every
explorer of the run failed that way, the `Acceptance criteria` check passes with a `::warning::`
instead of staying red (operator decision, 2026-10-29): the same rule as a code review whose every
reviewer account is rate-limited ([review harness](../review/README.md)). The verify job's
"Tell a model usage limit from a failure" step ([`actions/qa-limit`](../../actions/qa-limit/action.yml),
`bin/vibe-verifier qa-limit`) decides it, before anything is judged:

- **The warning names each limit and its reset**, as the limit message gave them:
  `Acceptance criteria: walk: You've hit your limit, resets 9am (UTC)`. The steps that judge a walk
  (the evidence download and merge, the QA gates, and the split run's every-explorer check) are
  skipped, so the job passes with that warning.
- **The QA review says the walk did not run**, with the same limits and resets, and ends with
  `<!-- qa-review: <head sha> -- limited -- run <id> -->`: the record, for that exact head, that it
  was not walked, shaped like the review harness's `limited` receipt.
- **A limited run is never mistaken for a walk.** Its explore jobs still fail, so the run concludes
  failure, and a carried walk is taken only from an earlier run that succeeded
  ([a walk that still holds](#a-walk-that-still-holds)). Rerun the workflow after the reset (`gh run rerun <run id>
  --failed`), or push: the next walk checks every criterion on the head it runs on.

The fact is structural, never the explorer's prose: `qa-limit` lists the run's latest jobs, and it is
a usage limit only when every explore job (`Acceptance criteria: walk`, or `qae-explore` in an older
copy: each explorer of a split run, and `<caller> / <name>` in a reusable workflow) failed with
"Explore the acceptance criteria in a real browser" as its one failed step, and its only failure
annotations are the limit message and the runner's "Process completed with exit code 1.", as a real
limit leaves them. The Claude lane's pinned action fails with
"Claude Code returned an error result: You've hit your limit · resets 9am (UTC)" and writes no
execution log in that case (measured on Greenbauer/zack.land run 38286901786: the explorer's usage
record says `no_artifact`), so the annotation is the one record of it; `actions/qae-codex` prints the
Codex CLI's last error as one (`You've hit your usage limit. ... try again at <time>.`). Everything
else stays red with the plain "could not run" review: a server-side rate limit ("not your usage
limit", which a rerun fixes), any other failure, an explorer of several that failed another way or
walked (its verdict is the gates' to judge), and annotations the job cannot read.

GitHub lists a finished job's steps and annotations some time after the job ends: on
Greenbauer/zack.land run 41110815005 it listed no steps on one walk, and steps with no conclusion on
the other, five minutes after both failed on the limit, and all of them about fifteen minutes after.
So a failed explore job whose steps, a step's conclusion or failure annotations are not listed yet
is read again every 15 seconds for up to 7 minutes (`--wait`, `--interval`), inside the verify job's
10-minute timeout. An explore job GitHub has listed that failed another way ends the wait at once, since the run is
not excused whatever the others show. Still unlisted then, the step warns that the cause is unknown
and the check stays red: rerun only the `Acceptance criteria` job once GitHub lists them. That rerun
copies the explore jobs into its attempt under new ids, with their steps and times but none of their
annotations, so a copy is read as the job of the earliest attempt with the same name, start and end,
the one that ran, and that attempt is read again on every pass, since its steps can be the ones
still unlisted. Reading the jobs and their annotations needs
`actions: read` and `checks: read` on the verify job, which both templates grant. An annotation is
text any step of that job can print, a pull request's own build script among them, which is why the
step, its exit code and the annotations are all judged: a build that prints the limit and fails is a
failed build step; one that prints it and succeeds leaves the explorer to fail on its own, which adds
that lane's own annotation (the Claude action's error, or `actions/qae-codex`'s for any Codex exit,
with its exit status when Codex named no error), and a site process that kills the explorer makes it
exit 137 or 143. What is left is narrow and needs the pull request's own code to do both: print the
limit, then break the explorer so that it exits 1 with no annotation of its own (the Codex lane's CLI
install failing, say). The warning and the QA review then say this head was not walked, and the head
is recorded as limited, never as a walk. The `Acceptance criteria: walk` checks
themselves stay red on a limited run, since those jobs did fail: require `Acceptance criteria`, as
above, not them.

## A reachable preview instead of a site on the runner

The site step has two shapes, and both end by writing `url=<the site>` to `$GITHUB_OUTPUT`. A site
whose API answers on another host (a static front end and an API gateway, say) also writes
`origins=<that host's URL>`, space-separated when there is more than one. The gate then judges
requests to those hosts, and the console's `Failed to load resource` lines for them, exactly as it
judges the site's; without it, a 401 or 500 from the API is on a host the gate skips. The
template's builds and starts the site on the runner and declares `http://localhost:3000`. A
repository whose pull requests already get a reachable preview builds nothing on the runner: it drops
`npm ci` and `cache: npm` (node stays, for the browser toolchain), grants the explore job
`checks: read` and `statuses: read`, and finds the preview in place of the build and start. When a
job of the repository's own sets the preview up (pointing it at a branch database, say), that job
records the address it proved and the site step reads it with the
[preview action](../../actions/preview/README.md), which waits for that job's check to pass:

```yaml
      - name: Find the preview under test   # CONSUMER
        id: preview
        uses: Greenbauer/vibe-verifier/actions/preview@0000000000000000000000000000000000000000 # CONSUMER: pin
        with:
          check: Database   # CONSUMER: the job name of the check that records (shown as Preview / Database)
      - name: Declare the preview under test   # CONSUMER
        id: site
        env:
          URL: ${{ steps.preview.outputs.url }}
        run: |
          mkdir -p qae-artifacts/qae qae-inputs
          echo "url=$URL" >> "$GITHUB_OUTPUT"
```

A repository whose previews have no setup job of its own has nothing to record from. It grants
`deployments: read` instead and waits for the newest `Preview` deployment of the head commit that
the host reports to GitHub (Vercel does), which works only while the host writes those records:

```yaml
      - name: Resolve the preview under test   # CONSUMER
        id: site
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
          REPO: ${{ github.repository }}
        run: |
          set -euo pipefail
          mkdir -p qae-artifacts/qae qae-inputs
          for i in $(seq 1 60); do
            id=$(gh api "repos/$REPO/deployments?sha=$HEAD_SHA&environment=Preview&per_page=1" --jq '.[0].id // empty')
            if [ -n "$id" ]; then
              read -r state url <<< "$(gh api "repos/$REPO/deployments/$id/statuses?per_page=1" --jq '.[0] | "\(.state) \(.environment_url)"')"
              case "$state" in
                success) echo "preview ready after ${i} tries: $url"; echo "url=$url" >> "$GITHUB_OUTPUT"; exit 0 ;;
                failure|error) echo "::error::the preview of $HEAD_SHA ended in $state"; exit 1 ;;
              esac
            fi
            sleep 10
          done
          echo "::error::no ready preview of $HEAD_SHA within 10 minutes"; exit 1
```

Deployments and their statuses both list newest first, so `.[0]` is the head commit's latest preview
and its current state (checked against a Vercel preview, 2026-09-23). A branch alias or any other
lookup does as well: the rest of the harness reads only the `url` output. A preview behind an app
login writes `qae-inputs/site.md` in this same step, exactly as above. The URL travels in the clear
(the prompt, the job's outputs, the logs), so it must not carry a credential such as a protection
bypass token; a preview behind Vercel SSO hands its bypass to the browser as a cookie instead
([below](#a-preview-behind-vercel-sso)).

## A preview behind Vercel SSO

A preview under Vercel's Deployment Protection answers a request with no Vercel session with a
redirect to Vercel's login. Vercel's
[Protection Bypass for Automation](https://vercel.com/docs/deployment-protection/methods-to-bypass-deployment-protection/protection-bypass-automation)
is a per-project secret: a request carrying it in the `x-vercel-protection-bypass` header passes,
and adding `x-vercel-set-bypass-cookie: true` makes Vercel answer with a redirect whose `Set-Cookie`
holds the bypass as a cookie, so the browser's later requests pass too. The secret stays with the
workflow. The consumer's site step, which is given it as a repository secret, trades it for that
cookie with curl, writes the cookie as a Playwright storage state (cookies only) outside the
workspace, and declares the file as its `storage-state` output next to `url`. On the Codex lane,
`actions/qae-codex` takes it as `storage-state`: it refuses a file that is not a cookies-only storage
state before the model runs, starts playwright-mcp with `--storage-state`, and passes every cookie
value to playwright-mcp's `secrets` (in a `--config` file), which replaces it with
`<secret>NAME</secret>` in each tool result, saved file and session log. Without that, `browser_run_code_unsafe` (a default tool) returns
the cookie to the model and the session log uploaded with the artifacts keeps it.

After the preview resolves ([above](#a-reachable-preview-instead-of-a-site-on-the-runner)), with the
secret in the step's env as `BYPASS`:

```yaml
          # The headers go in on stdin, so the secret is in no process's argv.
          jar="$RUNNER_TEMP/vercel-bypass.jar"
          printf 'x-vercel-protection-bypass: %s\nx-vercel-set-bypass-cookie: true\n' "$BYPASS" \
            | curl -fsS -o /dev/null -c "$jar" -H @- "$url/"
          python3 -I - "$jar" "$RUNNER_TEMP/storage-state.json" <<'PY'
          import json, sys
          cookies = []
          for line in open(sys.argv[1]):
              http_only = line.startswith("#HttpOnly_")   # curl's jar marks HttpOnly cookies this way
              if http_only:
                  line = line[len("#HttpOnly_"):]
              elif line.startswith("#") or not line.strip():
                  continue
              domain, _, path, secure, expires, name, value = line.rstrip("\n").split("\t")
              if name == "_vercel_jwt":
                  cookies.append({"name": name, "value": value, "domain": domain, "path": path,
                                  "expires": int(expires), "httpOnly": http_only,
                                  "secure": secure == "TRUE", "sameSite": "Lax"})
          if len(cookies) != 1:
              sys.exit("Vercel set no bypass cookie for this preview")
          json.dump({"cookies": cookies, "origins": []}, open(sys.argv[2], "w"))
          PY
          echo "storage-state=$RUNNER_TEMP/storage-state.json" >> "$GITHUB_OUTPUT"
```

Checked against a protected preview with playwright-mcp 0.0.81 (2026-09-24): with no storage state
the browser lands on Vercel's login; with it, on the app. The cookie Vercel sets is `_vercel_jwt`,
HttpOnly, Secure, `SameSite=Lax`, host-only and seven days long (`Max-Age=604800`), and a copy sent
to another preview of the same project gets the login redirect, so what the browser holds opens one
deployment for a week. `$RUNNER_TEMP` is emptied at the start and end of every job, where a
self-hosted runner's workspace is not. The Codex explorer runs unsandboxed and can read any file the
runner user can, the storage state included: redaction keeps the cookie out of what the browser
tools return, not out of a determined model's reach, which is one more reason the secret itself
never goes near it. The Claude lane takes no storage state yet: its browser is configured inline in
the template, with no released step to check the file and redact its values, so a Claude-lane
repository behind SSO starts its site on the runner, as the pilot does.

## A preview behind a login

When the explorer must sign in, the site step writes the login somewhere the workflow controls and
hands the explorer only a name for each credential:

```yaml
          # in the site step, after reading the login (masked) into $password
          echo "::add-mask::$password"
          jq -n --arg p "$password" '{QAE_PASSWORD: $p}' > "$RUNNER_TEMP/qae-login.json"
          chmod 600 "$RUNNER_TEMP/qae-login.json"
          echo "secrets-file=$RUNNER_TEMP/qae-login.json" >> "$GITHUB_OUTPUT"
          echo "Sign in at $url/login as $email; for the password, type QAE_PASSWORD exactly." > qae-inputs/site.md
```

The explorer step passes `secrets-file: ${{ steps.site.outputs.secrets-file }}` to `actions/qae-codex`.
A value can be any non-empty string: the action hands the values to playwright-mcp as the `secrets` of
a JSON `--config` file, so quotes, `#` and backslashes need no escaping. playwright-mcp then types
the value when the explorer enters the name, and shows `<secret>QAE_PASSWORD</secret>` wherever a
tool result holds the value exactly as written.

**What the explorer is shown is not where a value is kept out.** playwright-mcp looks for the value
as written and for nothing else (the pinned 0.0.81, 2026-10-08). `browser_evaluate` and
`browser_run_code_unsafe` return their script's result as JSON, so a script that reads the password
field back returns a value that holds a `"` or a `\` with those escaped, and the explorer can be
shown it. A value with neither comes back as its name. The action leaves that alone. Refusing those two
characters would turn away two in five 24-character passwords drawn from all of printable ASCII and
still not make the claim true: a page can show a value any way it likes (in a URL, say). And the
explorer runs unsandboxed, so it could read the value from its runner anyway
([threat model](../../docs/threat-model.md)), which is why a login is a throwaway seat on a
throwaway backend.

**The evidence is.** The session log keeps every tool result inside a JSON block, where that
read-back value is escaped a second time, and the explorer could write a value anywhere under
`qae-artifacts/`. So after the explorer the action replaces every value in each non-image file there
(the session log, the step logs, the verdict), in three spellings: as written, inside JSON strings
nested up to four deep (the session log is two), and percent-encoded with every character but
letters, digits and `-._~` encoded (a space as `%20` or `+`). Then it removes its copies. The
uploaded evidence holds no value in those spellings. Any other is not found: a URL a
browser wrote leaves some punctuation as it is, for one. Never
write a value into `site.md` or the prompt: the explorer does not need it, and the action can only
redact what the file declares. `codex exec --ephemeral` keeps the run's session rollout, which holds
everything the model read, off the runner.

**The name is the value however the explorer enters it.** playwright-mcp resolves a name in two of
its tools only, `browser_fill_form` and `browser_type`. Any other way to enter text sends the name
itself, and the one a model picks is `browser_run_code_unsafe`, whose snippet is handed the page:
`page.locator('input[type=password]').fill('QAE_PASSWORD')` signs in with the twelve letters of the
name. In the session logs of 89 explorations (2026-10-05 to 2026-10-08), 80 password entries went
through the two tools and one through run-code. That one was answered 400 by the site's sign-in
endpoint; the explorer then entered the name through `browser_fill_form` and signed in, all five
criteria passed, and `qae-artifacts` failed the run on the 400 (its console line and its request).
Another run failed on the same console line that day, after the same wrong first sign-in; a re-run
replaced its evidence before its session log was read. So the action loads a second `--init-page`
hook whenever it writes secrets,
[`secret-names.js`](../../actions/qae-browser/secret-names.js), which resolves a name in the
Playwright client every tool and snippet goes through: `fill`, `type` and `pressSequentially` on a
page, a frame, a locator or an element handle, and `keyboard.type` and `keyboard.insertText`. Text
that is exactly a name becomes its value; text that only holds one is typed as written. The names
are the `secrets` of the same `--config` file, so a name means one thing in every tool. The hook
wraps classes of the pinned build and stops a tab from opening when one of those methods is gone,
and the catalog's `QA browser tests` CI check (job `qae-browser`) signs in through it in the real
browser, with the hook and
without it. Three ways stay open, because none is a text-entry call: a script that sets the field
inside the page (`browser_evaluate`), the name pressed one key at a time (`browser_press_key`), and
text dropped onto the page (`browser_drop`).

A text-entry call that fails quotes the text it was typing in its error (`fill("...")` in
Playwright's call log), and playwright-mcp returns a tool's error to the explorer as it is, where
it redacts a result. A fill that missed its field would hand the explorer the password. So the
hook also replaces the value of the secret a failed call was typing with `<secret>NAME</secret>`
in that error, for a name it resolved and for a value one of playwright-mcp's two tools typed.

The gate is not what changed. An allowance for a refused sign-in would have to excuse a 400 at the
site's own sign-in endpoint, and the gate cannot tell the explorer's wrong password from a sign-in
the pull request broke: both are the same request, the same status and the same console line. A
criterion that expects a refusal there still declares it (`expected-refusal: 400 <path>`).

## Rules the harness obeys, each from a real run

- **Anchors resolve or the PASS is refused.** A step line the model did not write cannot be cited.
- **The verdict is the file in the run's own evidence.** After the explorer, the workflow copies
  `qae-artifacts/verdict.md` to `verdicts/<n>.md`, the explore job uploads it with the evidence, and
  the verify job reads it from the download. No pull request comment is read. It used to be the
  newest `acceptance-check:` comment posted by the workflow's identity (`github-actions[bot]`),
  filtered so that no other commenter could paste a PASS. That filter could not tell one run from
  another: after a pull request was closed and reopened, one run's verify job read another run's
  comment. A file in the run's own artifact has neither problem.
- **The write scope is enforced, not requested.** "Write only under qae-artifacts/" in the prompt is
  a suggestion; the scope step is the rule. Found by review on the pilot PR. The action's own
  reset of `CLAUDE.md` and friends to the base branch is not a write, and a PR that changes one of
  them shows it as changed on the runner: the step compares those paths to the base instead of
  failing on sight. Found on the second consumer's first pull request.
  The step reads `git status -z`: plain porcelain quotes a path with a space or a non-ASCII byte,
  and an artifact named "<record> <explorer tag>.pdf" inside `qae-artifacts/` failed as a write
  outside it (a consumer's split run, 2026-10-15).
- **An explorer's share is held by the workflow, not the prompt.** "Walk only those" is a
  suggestion; the step that keeps the evidence sets aside whatever one of several explorers left for
  a criterion outside its share ([above](#splitting-a-large-pull-request-across-explorers)). A
  consumer's explorer walked two criteria of other explorers' shares and the merge refused a run
  whose every criterion had a verdict from its own explorer (2026-10-15).
- **Nothing to explore costs no model session.** A PR that needs no check
  ([above](#which-pull-requests-need-a-check)), or lists no criteria at all, skips the build and the
  explorer: the first because there is nothing for a browser to check, the second because the verdict
  gate fails it whatever the explorer does. The skip is decided by
  `bin/vibe-verifier criteria`, the same grammar the verdict gate reads, through the
  `actions/criteria` composite action. Before it, three pin bumps and a CI-only PR each paid for a
  full explore of nothing, and one turned the job red on the account's usage cap (2026-09-21).
- **The explorer reads its inputs and artifacts, and nothing else.** The PR body it reads is
  untrusted, so an unrestricted `Read` would let a body ask the model to read the runner's
  environment and write the tokens where they leave the runner. The allowed tools are
  `Read(qae-inputs/**)`, `Read(qae-artifacts/**)` and `Edit(qae-artifacts/**)` (the rule Claude
  Code consults for Write too; a `Write(path)` rule is accepted and ignored). Found by review on
  the second consumer's first pull request.
  The explorer posts no comment, so it has no `gh` rule at all: until it stopped posting its verdict
  (the QA review is the one comment, [comment rules](../../docs/comments.md)), the rule had to be the
  exact command, because `gh` opens `--body-file` itself and `--body-file /proc/self/environ` would
  have posted the environment (found by review on a consumer's first pull request, 2026-09-23). The
  browser needs no rule for this: playwright-mcp blocks `file://` navigation by default.
- **Declared inputs, never operated infrastructure.** The harness needs a URL it can reach, and the
  workflow declares it, never the pull request's files and never the model: the site step's `url`
  output is named in the prompt, and the explore job passes it on as its `site-url` output to the
  verify job, which writes `qae-inputs/site-url` for `qae-artifacts --site-file`. Further origins the
  step declared (`origins`) travel the same way, as `site-origins`, into the same file. It is a step output
  and not a file in the artifact because the explorer writes under `qae-artifacts/`, and it must not
  choose which site the gate judges. The digests of the [design references](#design-references-and-roles)
  travel the same way, as the explore job's `references` output, for the same reason. The pilot
  starts the site on the runner because the repo's Vercel previews sit behind Vercel SSO with no automation bypass configured; a repo with a reachable
  preview resolves its URL instead ([above](#a-reachable-preview-instead-of-a-site-on-the-runner)),
  and on the Codex lane one behind SSO adds the bypass cookie ([above](#a-preview-behind-vercel-sso)).
- **A pull request with nothing to check says so.** The harness runs on every pull request, and the
  verify job runs whatever the jobs before it did (`if: always()`). The explore job is skipped when
  there is no criterion, and GitHub counts a skipped required check as satisfied, so never require
  `Acceptance criteria: walk` without `Acceptance criteria`: the verify job fails when the criteria
  job did not finish. So a change
  with no rendered surface declares it, one criterion reading `- None: <why>`, or changes only paths
  no site serves ([above](#which-pull-requests-need-a-check)). The harness then builds nothing,
  starts no explorer and runs no gate (both gates pass on a `- None:` declaration anyway), and the
  review comment states the skip. A bare `- None`, or an absent section on a PR that changes the
  site, still fails.
  Found the first time apply-down opened a pin-bump PR and the gate refused it, correctly.
- **Each attempt keeps its own evidence.** The explore job uploads `qae-artifacts/` always, so a
  failed or cancelled attempt uploads too, and a run's attempts share one artifact namespace. Under
  one name for every attempt, a consumer's third attempt passed its explore job and its verify job
  was handed the cancelled second attempt's artifact: no step log, no session log, both gates red on
  a correct run, and no re-run could ever pass (2026-10-07). The artifact is named
  `qae-artifacts-<run_attempt>` (and `-<n>` for an explorer past the first of a
  [split run](#splitting-a-large-pull-request-across-explorers)). The verify job downloads every
  attempt's and takes each explorer's newest, never one named for its own attempt: re-running the
  verify job alone, or one explorer alone, leaves the other evidence in the earlier attempt. It
  fails when the explore job reports an attempt newer than any evidence it finds, or none: that
  attempt left nothing to judge.
- **The browser step asks apt only for what is missing, within a bound.** `playwright install
  --with-deps` refreshes every package list and re-installs Playwright's whole package list on each
  run, for the nine font packages a GitHub-hosted `ubuntu-24.04` runner lacks (every library chromium
  loads is already there; the fonts change what a screenshot shows, so they stay). That step takes
  about 20 s and took 165 s, 295 s, 402 s and past 20 minutes on four runs of two days, with the
  runner's first apt mirror serving about 90 kB/s (2026-10-06 and 2026-10-07): apt's own timeouts
  end a stalled transfer, never a slow one. `actions/qae-browser` installs chromium, asks
  Playwright's own simulation (`install-deps --dry-run`) which packages apt would install, and
  fetches only those: within 90 s, then once more within 300 s without the machine's first mirror
  where it lists more than one (a hosted runner's `/etc/apt/apt-mirrors.txt`, put back afterwards).
  The bound covers downloads only, so it never interrupts dpkg. A fetch that fails twice fails the
  step. Measured on hosted runners with the first mirror held to 73 kB/s: 117 s, against 14 s with
  it healthy.

## The explorer on Codex: the OpenAI subscription, with the login on the runner

[`explore-codex.yml`](explore-codex.yml) is the same harness with the model run through the Codex
CLI instead of `claude-code-action`, for a repository whose explorer should spend a ChatGPT
subscription. Everything outside the explorer block is byte-identical to `explore.yml` (a test holds
that), the prompt is [`prompt.md`](prompt.md) with one lane-specific step, and the verify job is the
same. What differs, and why:

- **No model token is a repository secret.** OpenAI's own action takes API keys only; a ChatGPT-managed
  login is a `~/.codex/auth.json` that Codex refreshes in place, which OpenAI documents for CI as
  "seed it once on a trusted private runner, keep it between jobs, one job stream per copy, never on
  a public repository". So the lane runs on a self-hosted runner (`runs-on: [self-hosted,
  qae-codex]`, consumer-owned) whose runner user holds `$HOME/.codex-qae`, seeded once with
  `CODEX_HOME=$HOME/.codex-qae codex login --device-auth` and `cli_auth_credentials_store = "file"` in
  its `config.toml`. One runner is one store is one job at a time, and only pull requests with a
  criterion reach it: the criteria job decides on any other runner first. `actions/qae-codex` checks the
  store is a ChatGPT login with a refresh token and never writes it. A repository whose pull requests
  go quiet copies [`codex-keepalive.yml`](codex-keepalive.yml) too: Codex refreshes a store that is
  about eight days old during any run, and the weekly exec keeps that happening.
- **The model holds no GitHub token either.** The explorer step is given no secret and the checkout
  has none, so the model cannot post, push, or read a credential. Nothing posts the verdict it writes:
  the verify job reads the file, and its QA review is the one comment ([comment rules](../../docs/comments.md)).
- **Caller-owned model settings.** `actions/qae-codex` accepts optional `model` and
  `reasoning-effort` inputs. Both default to empty, which preserves the runner's selection;
  the action never claims which model or effort that default chose. A model identifier starts
  with a letter or digit and uses only ASCII letters, digits, dots, underscores and hyphens.
  Effort accepts `low`, `medium`, `high`, `xhigh`, `max` or `ultra`; choose a value advertised
  by the selected model. Invalid values fail before Codex starts. The action passes each
  setting as its own argv value and prints only the validated configured settings in the
  workflow log. The template's explorer names `model: gpt-6.1-sol` and `reasoning-effort: low`.
  Before 2026-11-05 it named neither, and the runners' logins defaulted to the same `gpt-6.1-sol` at
  `low` (read from live explorers), so a change of that default would have changed QAE with no commit.
  For part of 2026-11-05 it named `gpt-6.1-terra` at `low`, chosen on a replay of 31 short walks from
  real pull requests (75 criteria): 73 of 75 right against Sol's 74 at about half the Codex credits.
  On full runs of form-heavy pull requests in two consumers Terra then stopped short of the steps the
  prompt adds beyond the criteria (drive a control to its end state, reload after a save, one invalid
  input on a form) and failed criteria it had measured as met: one pull request went from passing on
  Sol to 12 of 33 FAIL, all unfinished steps, and a 20-criterion benchmark failed 6 true criteria. So
  the template is back on Sol. `gpt-6-luna`, cheaper still, was slower than Sol and skipped evidence
  in a first round. A consumer may name another model after checking its CLI model metadata and
  walking a full run of its own longest criteria lists.
  The CLI is locked to `0.162.0`. Check availability using that version and the runner's
  account: older clients can receive a filtered model catalog, and metadata from another
  client or account does not prove the chosen model is available to this invocation.
  This fixes reproducibility of selection, not incomplete walks or inaccurate evidence:
  the explorer can still finish before the job timeout, and every acceptance gate still applies.
- **Tools the session is not given.** `actions/qae-codex`'s optional `disabled-tools` (comma separated
  playwright-mcp tool names) becomes Codex's `disabled_tools` for the browser server, so the model never sees
  them; a name that is not `browser_...` fails before Codex starts. The first-use walk passes its script tools,
  since it walks only as a person does ([harnesses/first-use/README.md](../first-use/README.md)). The explorer passes
  none: it may sign in through a script.
- **Three settings a non-interactive Codex run needs**, each found on the first spike (2026-09-23,
  zack.land on a laptop): `--sandbox danger-full-access`, because under `workspace-write` Codex
  cancels the browser's navigate and run-code calls client-side while screenshots and snapshots still
  answer, so a run looks alive and never loads a page; `approval_policy = "never"`, because nobody can
  answer a prompt; and stdin closed, because `codex exec` otherwise waits on it. The sandbox is not
  the guard here: the write-scope step is, exactly as in the Claude lane, and the runner user is
  dedicated to this work.
- **What the runner needs.** Linux x64 with a dedicated unprivileged runner user, the Playwright
  system packages (`playwright install-deps chromium`, once, as root: `actions/qae-browser` installs
  them itself only as root or through passwordless sudo, and otherwise installs the browser alone;
  both lanes start playwright-mcp with `--browser chromium`, that installed build, so the runner
  needs no Google Chrome),
  node for `actions/setup-node`, and the label `qae-codex`. Register one runner per repository; a personal account has no shared
  runner pool. Keep it off any box that must stay credential-free. Pointed at a
  [reachable preview](#a-reachable-preview-instead-of-a-site-on-the-runner), the runner installs and
  builds nothing of the app: it drives the browser against the preview's URL.
- **More than one QAE job at a time is more than one login.** N parallel explorers, of N pull
  requests or of one [split](#splitting-a-large-pull-request-across-explorers) pull request, need N runners
  (or N container slots), each with its own Codex home seeded by its own
  `codex login --device-auth`. Never point two at one store: a refresh rotates the token, and two
  jobs on one `auth.json` retire each other's session ("refresh token has already been used"). Three
  limits come with it. Every login on one ChatGPT seat spends that seat's usage, so N runners finish
  a queue sooner but use it up faster. Each extra runner helps only if the site step can serve N
  pull requests at once: a preview pipeline that deploys one head at a time keeps the extra runner
  waiting. And the keepalive must reach every store: give each runner its own name as a second
  label and run [`codex-keepalive.yml`](codex-keepalive.yml) once per runner, since a job sent to
  the shared `qae-codex` label lands on only one of them. A runner whose store is not seeded yet
  must stay offline (or its slot unstarted), or every QAE job routed to it fails at the login check.
  Cap each runner's memory hard as well as softly (on systemd, `MemoryMax` equal to `MemoryHigh`):
  with only a soft limit and no swap, one browser tab that grew to 3.7 GB held a runner stalled for
  hours, long past its job's GitHub timeout, and every queued QAE job waited behind it.
- **Usage stays numeric.** `actions/qae-codex` consumes `codex exec --json` without printing or
  retaining the JSONL stream, sums only validated `turn.completed.usage` integers, and uploads the
  same dedicated 7-day artifact as the Claude lane. It still writes `qae-artifacts/final.md` for
  the existing flow and returns the Codex process status after preserving partial usage. A run
  that fails prints the CLI's last error message as its one failure annotation, which is how the
  verify job tells a [usage limit](#when-the-explorer-hits-a-usage-limit) from any other failure. The
  weekly keepalive has no browser MCP and does not upload an explorer usage artifact. See
  [`docs/USAGE-CONTRACT.md`](../../docs/USAGE-CONTRACT.md) for the shared schema and privacy rules.

## The adjudicator: the artifacts decide, not the prose

On the pilot's first run the explorer PASSed a criterion that said "loads without console errors"
while the console held a 404 for Vercel's analytics script (absent when the site runs locally),
reasoning that the error was environmental; on the second run it wrote FAIL for the same 404. That
is the model judging meaning, and not the same way twice. So the second gate in the manifest,
[`qae-artifacts`](../../gates/qae_artifacts.py), reads what playwright-mcp and the explorer saved
and refuses on structural facts:

1. every `- step k:` line in a step log has a non-empty `qae/ACn-step-k.png` (a step naming
   `reference <key>` is reported as that comparison);
2. no `[ERROR]` and no uncaught exception in any `console-*.log` outside `--allow-console`
   patterns ([below](#an-uncaught-exception)), except Chromium's
   `Failed to load resource` line for a host other than the declared site and its further declared
   origins, which is judged (and skipped) like that host's request in 4, and an error only pages
   outside the site logged ([below](#an-error-a-page-outside-the-site-logged));
3. the session log exists (`--save-session`, with every call in it: [below](#a-call-that-throws)) and shows a
   `browser_navigate`;
4. a network record exists: the harness's `network-*.log` ([below](#the-harnesss-network-record)), or, from a
   consumer copy whose browser lacks the hook, a `browser_network_requests` result (a call that saved its result
   to a file is read from that file, which must be in the evidence); and
   no request to the site under test (`--site-file`, the URL the explore job declared and any further
   origin after it, or a fixed `--site`) answered 400 or worse or failed, outside `--allow-request` patterns. A request the page cancelled
   itself, `net::ERR_ABORTED`, is not judged when the run also holds that request (same method and
   URL, or the same route with other record ids) answered below 400 somewhere, in a network record or
   in the page record's answers, and is a
   finding when it does not ([below](#a-request-the-page-cancelled));
5. with `--widths`, each criterion's step screenshots include one of each declared width
   ([above](#viewports-themes-and-what-a-criterion-does-not-say));
6. a step the explorer retried after an environment error counts, and excuses that error, only on the
   evidence [below](#a-step-retried-after-an-environment-error) names; a retry that does not count is a
   finding.

Run against the pilot's real first-run artifacts with no allowlist it found three things: the
second step of AC2 had no screenshot, the analytics 404, and no network record. The consumer
declares what is environmental on the manifest line, and nothing else:

```
qae-artifacts --artifacts qae-artifacts --site-file qae-inputs/site-url --allow-console '/_vercel/insights/script\.js' --allow-request '/_vercel/insights/script\.js'
```

The explorer is told them too. The explore job's `Prepare the explorer's references and widths` step
([`actions/qae-inputs`](../../actions/qae-inputs/action.yml)) reads the same line as the base has it
and writes each pattern to `qae-inputs/environmental`, one `console: <regex>` or `request: <regex>`
line each (no such flag, no file), and the prompt tells the explorer that a console message or a
request one matches is not the site's failure and never a reason to FAIL a criterion. Until
2026-10-15 only the gate knew them: on a consumer that declares the analytics script above, the
explorer saw the criterion hold and still wrote FAIL for that script's undeclared 404, and
`acceptance-verdict` refused a run `qae-artifacts` passed.

Those flags are for the environment, and they hold for every pull request. A refusal that is the
correct outcome of one pull request's criterion (an auth gate answering 401 to a signed-out
browser) is declared in that criterion instead, on its own line in `## Acceptance criteria`:

```
- Signed out, opening `/api/quotes` shows no data (expected-refusal: 401 /api/quotes)
```

The gate reads the declaration from the criteria file the verify job fetched, never from the
explorer's artifacts, and it excuses exactly that status at exactly that URL for that run: the
request in the network record and Chromium's `Failed to load resource: ... status of 401` console
line for it. Only a handled refusal can be declared: 401 or 403 (an auth gate), 400, 404, 409 or 422
(a server refusing the invalid input the explorer is told to try). A path resolves against the site under test, and is appended to each further declared origin (so a refusal on an API with a per-preview host can be declared); an `http(s)` URL is taken as
written; the match is exact, query included, except that a Next.js `_rsc` query parameter is dropped first (an App Router navigation also fetches the page as `<path>?_rsc=<token>`, which answers the same refusal). A 5xx at the same URL, the same 401 at any other URL,
and every other console error still fail, and a declaration of another status, or a path with no
site, is itself a finding. Because the declaration is a criterion, the explorer must still show the
refusal happens, and a reviewer reads the allowance as part of the spec. An HTML comment does not
declare anything. A [re-walked feature](#re-walking-the-features-a-pull-request-touches)'s Verify
step declares the same way on its own line, so a refusal the feature walks by design is written once
in its file rather than in every pull request that touches it.

### What the pinned build writes, recorded

Every rule above reads a file playwright-mcp writes, and most of a dozen fixes to them came from a
format a real run showed was not what the gate assumed (a cancelled request's line, a negative console
offset, an exception with no level tag, a network record saved to a file, a secret escaped twice).
So the gate's tests read real output: `tests/fixtures/playwright-mcp/` holds what the pinned build
wrote, with each lane's own arguments, walking a local site whose pages fail in known ways (a 404, a
401, a 500 on the site and on a further origin, a refused connection and websocket, a cancelled
fetch and image, an uncaught exception and rejection, a third-party tab, a form answered 422, a 500
that answers on the retry, three sign-ins by a secret's name). Its `manifest.json` names the
toolchain and arguments it was recorded with and what each page did, `secrets-redact.json` holds the
map of typed values the Codex lane hands its redaction step, and
`tests/test_qae_recorded.py` and `tests/test_qae_recorded_parsers.py` hold the gate and its parsers to
that, with no browser. Bumping `tools/qae-browser/` or changing a lane's playwright-mcp arguments
fails `tests/test_qae_recorded.py` until the fixtures are recorded again, once, on a machine with node:

```
python3 tests/fixtures/playwright-mcp/record.py
```

Then run the tests: a format the new build writes differently fails them, here, before a consumer's
run does. The site listens on fixed local ports (47811 to 47813), so a recording's URLs never change;
what does (a session folder's epoch, the timestamps in log names) is replaced with fixed text, and
screenshots are not kept.

### A call that throws

The gates read the session log as the list of what the explorer did, and the pinned playwright-mcp leaves a call out of
it when the call throws: `BrowserBackend.callTool` logs a call only after the tool's handler and the rendering of its
result return, and answers a thrown error without logging it. On a consumer's QA run of
2026-12-10 an explorer signed out and opened an API URL in a call that left no line, the site answered 401, and the
console entry was credited to the next call that succeeded, a snapshot. Nothing tied the 401 to the explorer, so the
`qae-artifacts` gate failed a run whose criteria all passed; the next attempt on the same head passed.

So both lanes start playwright-mcp with node's `--require` and
[`actions/qae-browser/session-log.js`](../../actions/qae-browser/session-log.js), the `session-log` output of
`actions/qae-browser`, before its entry point. The hook makes a handler that throws report its error on the call's
answer instead, so the call is rendered and logged like any other, with the page it left and the console entries it
caused, and a script's own request is then excused as [below](#a-request-the-explorers-own-script-sent) says, or judged.
A call still answered without a log line (its result could not be rendered, an unknown tool, arguments that do not
parse) is logged with the answer the explorer got. The explorer still gets the error, now with the page it left. A build without the
pieces the hook wraps stops the browser server, and `tests/test_qae_session_log.py` drives the pinned build with the
hook and without it (the catalog's `qae-browser` CI job).

### An uncaught exception

A script that throws, and a promise rejected with no handler, are the page's `pageerror`, and
playwright-mcp writes them to the console log with no level tag. Checked in the pinned browser
(2026-10-12), against a page holding `<script>throw new Error('boom')</script>`:

```
[     161ms] Error: boom
    at http://127.0.0.1:55472/error:1:31
```

An `Error` is written as its stack, so the entry runs over several lines (more when its message
does); anything else thrown or rejected is written as the value (`rejected string`, `Object`). A page
that crashed is written the same way, as its bundle reads (`Error: Page crashed and was reset to
about:blank.`, not reproduced here). Until
2026-10-12 the gate read only `[ERROR]` lines and passed a run whose site threw.

The gate reads each console entry as its offset line and the lines after it that carry no offset.
An entry with a level tag is judged when the tag is `[ERROR]`, by that line; an entry without one is
an uncaught exception, judged whole: an `--allow-console` pattern is matched against the entry,
stack included, so a pattern can name the script it came through (`--allow-console
'widget\.example/embed\.js'`). The finding reads `uncaught exception outside the allowlist`. The
page record below covers exceptions too, by the first line of the entry, and an exception is about
every script in its stack.

### An error a page outside the site logged

A criterion can send the explorer to a page the site does not serve: a hosted checkout or sign-in
page that a link opens in a new tab. That page's console is not the site's. A real run was refused
for one: the hosted page could not reach its own analytics endpoint (`Failed to load resource:
net::ERR_BLOCKED_BY_RESPONSE.NotSameOrigin @ <that endpoint>:0`) while the site logged nothing, and
with one manifest line shared by several repositories the only way out was to reword the criterion.

The console log cannot say which page logged a line. A line ends with the script or resource the
error is about (` @ <url>:<line>`), which reads the same on the site's page and on the hosted one.
Checked in the pinned browser: playwright-mcp keeps one `console-*.log` per tab, a tab a link opened
is not the current tab unless the explorer selects it, and the session log then lists that tab's URL
but never ties a console log to it.

So the harness records the page. [`console-pages.js`](../../actions/qae-browser/console-pages.js)
is loaded into playwright-mcp with `--init-page`, and for each console error and each uncaught
exception (the page's `console` and `pageerror` events) it appends one line to
`console-pages.jsonl` in the artifact directory: the URL of the page the tab showed (query and
fragment dropped) and the SHA-256 of the error's first line as the console log holds it. It also
appends one line per request a page got an answer below 400 for, `{"answered": <SHA-256 of "METHOD
URL">}` (fragment dropped), once per request in the run: the answers a cancelled request is matched
against ([below](#a-request-the-page-cancelled)). No text is copied, so the record is not a second
place a credential can land. A tab the browser closes while the hook sets it up (one a Download link opened
for a file it saves) has nothing to record, and its setup ends without an error: playwright-mcp sets
a tab up inside the explorer's own call, which would otherwise report the click as failed.

With a site declared, the gate does not judge a console error when all three hold:

- the record names at least one page for that line;
- every page it names is an `http(s)` page outside the declared site and its further origins;
- the line is not about a URL of the site or of those origins: the script or resource it ends with,
  or for an uncaught exception any script in its stack.

Everything else is judged as before:

- an error the record does not name, so a run without the record changes nothing, and neither does
  a gate with no site declared;
- an error a page of the site logged. The site's page failing to load a third-party script can be
  the site's own doing (its content security policy, a wrong URL), and the line cannot say which;
- a line both a hosted page and a page of the site logged;
- an error on a page that is not an `http(s)` page (`about:blank`, a `blob:`, the browser's error
  page).

The rule in 2 for a `Failed to load resource: ... status of NNN` line on another host is unchanged:
that line is skipped whichever page logged it.

The Claude lane passes the hook in its `--mcp-config`
(`"--init-page","${{ steps.browser.outputs.console-pages }}"`, the `console-pages` output of
`actions/qae-browser`), and the Codex lane's action passes it itself. A copy of the Claude lane
without that argument writes no record and is judged as before.

A tab a link opened starts logging before playwright-mcp opens its log, so its first lines carry a
negative offset (`[      -4ms] [ERROR] ...`). The gate reads those lines too.

### A request the page cancelled

`[FAILED] net::ERR_ABORTED` is the page cancelling its own request: a view that drops its fetch when
the user moves on, a search box replacing the last query, and also a page giving up on an endpoint
that never answers (a client timeout). Checked in the pinned browser, all of them write the same
line, and the record holds no timing, no initiator and no navigation (a request still pending when a
document unloads is recorded with no failure at all, and a client-side route change makes no
request). So the gate cannot tell moving on from giving up, and asks the record a question it can
answer: was this request answered at all? When the same method and URL (query included, fragment
dropped) answered below 400 anywhere in the run, the endpoint is shown to work and the cancelled line
is not judged. The same route counts as the same request: a path segment that is a UUID or a number
stands for any record, so a reload that cancels `GET /api/projects/<one id>/folders` is excused by
`GET /api/projects/<another id>/folders` answered 200 (a consumer's run, 2026-11-13). The
query still has to match as written, and the page record, which holds digests, excuses only the exact
request. When neither ever was answered, the line is a finding: `request cancelled and
never answered in this run`. A cancelled `PUT` is not excused by a `GET` of the same URL, and no
answer excuses any other failure (`net::ERR_CONNECTION_*`, `net::ERR_TIMED_OUT`, `net::ERR_FAILED`,
a failure with no reason, a 5xx).

"Anywhere in the run" is the run's network records and the harness's page record. The explorer's
record alone cannot hold the answer to a static request: `browser_network_requests` leaves out every
successful image, font, script and stylesheet unless it is called with `static: true` (it is not, by
default), and still lists one that failed or was cancelled. A consumer QAE run of 2026-10-14
was refused for exactly that: its navbar logo (`/_next/image?...&w=640`) answered on every page the
explorer opened at 1280 pixels, and the one cancelled copy, on a later page, was the only line the
record held for it. So the page record keeps every answer below 400 a page got, static ones included,
written by the harness's `--init-page` hook whatever the explorer passes, and an answer there counts
the same as one in a network record.

A request the site always cancels and never completes by design (a query replaced on every
keystroke, whose URL changes each time) is declared with `--allow-request`, like anything else
environmental. A finding for a slow request the explorer simply left behind clears on a re-run in
which that request is answered once.

A manifest copied before the site URL was declared reads `--site http://localhost:3000`, and keeps
working: `--site` judges a fixed URL, `--site-file` the declared one, and a line takes one or the other.

### The harness's network record

The page hook ([`actions/qae-browser/console-pages.js`](../../actions/qae-browser/console-pages.js)) writes
`network-pages.log`: one line per http(s) request any tab got an answer to or saw fail, static ones included, in
the form `browser_network_requests` writes (`12. [GET] <URL> => [500] Internal Server Error`), numbered for the
run. A page load answered with a type that is not HTML adds that type after the status
(`=> [200] OK {application/json}`), which the widths gate reads. The explorer is no longer asked for the record. Two reasons, measured across 660 walked runs of the
subscribed repositories (2026-11-09): saving records was 18% of the explorer's tool calls, and the tool lists
only what the tab requested since its page last loaded, so the record covered the page the explorer was on when
it asked, which it did on 32% of 7,485 page visits. This record holds every page's.

One kind of request is left out: one the browser cancelled (`net::ERR_ABORTED`) because its tab loaded another
document after the request was made (a framework's prefetches, an image still loading when the explorer clicked
through). The explorer's record never listed those, since it starts over with each document, and a cancellation
never answered is a finding ([below](#a-request-the-page-cancelled)), so writing them would fail runs the
explorer's record passed. A cancellation on the page that made the request is written. The console is unchanged:
playwright-mcp writes every page's `console-*.log` itself, and the explorer reads the console only to look into
something a step showed. A step it retries still saves that step's records by filename
([below](#a-step-retried-after-an-environment-error)).

The invalid-input probe counts a refused write's requests in this record alone when there is one, under each
file's own numbers ([below](#an-invalid-input-refused-with-a-handled-error)): the explorer's records list the same
requests again, numbered page by page.

### A step retried after an environment error

A walk can fail on something the pull request did not do. A backtest of 4192 verdict lines across seven
consumers (2026-10-26) found that a criterion that failed and was walked again on the same head failed again 35%
of the time and passed 65%. Of 18 of those passes read by hand, 5 were the environment (a 5xx from an endpoint the
pull request does not touch, Vercel's deployment protection in place of the site, a websocket that failed), about 9
had the criterion or its setup edited between the walks, and about 4 were real bugs the passing walk never did the
failing step of: a table clipped at 375 pixels, an invalid input answered 400, an empty second page. So a blind
second walk lets real bugs through, and the harness does not walk again. The explorer takes only the failed step
once more, in the same walk, and the gate counts that retry only on structural evidence
([`gates/_retry.py`](../../gates/_retry.py), reading the session log through [`gates/_session_log.py`](../../gates/_session_log.py)), never on the explorer's words.

The prompt tells the explorer, when a step shows one of those errors, to save that moment's records right after
the step's screenshot (`browser_network_requests` to `qae/ACn-step-k-network.txt`, `browser_console_messages` to
`qae/ACn-step-k-console.txt`), then take the same step again as the very next step:

```
- step 5: as admin: opened organization search -> the console reports a dashboard POST 500
- step 6: as admin: retry of step 5: opened organization search -> the search is active
```

The `qae-artifacts` gate counts the retry when:

- it is the step right after the one it names, in the same criterion's log (which numbers no step twice), which is
  not a retry itself and no other retry names: a step is retried once, at once, before the criterion is walked any further;
- its action, the text before `->` with the marker taken out, is that step's word for word, and no other step
  of the log takes it (before or after); and the session log shows the retry making the last of the step's page-changing calls again:
  the same tools in order, each with the same arguments (the URL, what was typed, filled, selected, pressed or run),
  but for snapshot refs (`e23`, `f1e3`) and descriptions in words (`element`, a form field's `name`), which change
  when the page renders again; a target given as a selector is compared. Calls of the tools the pinned
  playwright-mcp marks read-only or assertion (snapshots, screenshots, `browser_find`, `browser_network_request`,
  ...) are left out. A sign-in or navigation that opened the criterion may come before the step's own calls, and the
  step or the retry may be shot more than once as long as nothing changed the page between its screenshots. A retry
  takes the same step again, never another way;
- a record of the step is in the evidence, and the session log shows its tool saved it after the step's screenshot
  and before the retry's first page-changing call, so it is a record of the step and not of the retry;
- that record shows an environment error: a request answered 500 or above, a request (or Chromium's console line
  for a resource) that failed with a connection error (`net::ERR_CONNECTION_*`, `ERR_TIMED_OUT`, `ERR_NAME_NOT_RESOLVED` and the like, never `ERR_ABORTED`), or a
  console line `WebSocket connection to '<url>' failed`, each on a URL none of the pull request's changed paths
  names; or Vercel's login for a protected deployment (`https://vercel.com/sso-api`, or `https://vercel.com/login`
  whose query names `/sso-api`: a protected preview answers 302 to the first, which redirects to the second, checked
  2026-10-26), as a request in the record or as the page URL playwright-mcp reports for one of the step's calls (its
  `page` field, never a script's result): the network record leaves out a document answered below 400, so the
  redirects themselves are usually not listed;
- and it shows no such error on a URL a changed path does name, which may be the pull request's own doing.

A changed path names a URL when one of the URL path's words (3 characters or more, not `api`, `rest`, `rpc`,
`trpc`, `graphql`, `v1` and the like, not a number or record id) and one of the path's words (a directory, or a file
name before its first dot) contain one another; words are taken whole and split at punctuation, letters and digits
only. `POST /api/dashboard` is named by `app/(main)/dashboard/page.tsx`, `/rest/v1/journeys` by
`supabase/migrations/2026_journeys.sql`, `/api/users` by `server/routes/user.js`, `/api/trpc/org.search` by
`src/server/routers/org.ts`. A URL with no such word counts as named, and so does every URL when the manifest's
`qae-artifacts` line has no `--changed-files`. The match is crude and leans toward no retry, but it cannot see a change to code a URL reaches through a shared module (a database client, middleware), and the gate
cannot tell which error made the step fail. So a real bug can pass this way only when it fails once, works on the
retry, and the same request is answered below 400 somewhere in the run. The once rule reads the step log's words:
a later step that takes the same action in other words, after a retry that failed again, is not caught, and the
explorer is told never to do that. And the gate trusts a console line as a record, as the rest of `qae-artifacts`
does: a script the explorer runs can log one, just as the explorer can write any file in its evidence.

A retry that does not count is a finding that says why, so its criterion cannot pass on it. One that counts is
printed in the gate's log and on the criterion's row of the QA review, and it excuses its errors: a 5xx or failed
request, and Chromium's console line for it, only when the same request (method and URL) was answered below 400
in the run's network records (`browser_network_requests` results, the files they saved, `network-*.log`; never a
step log, a verdict or another tool call's text) or the page record, as [a cancelled request](#a-request-the-page-cancelled) is; a
websocket failure on the retry alone, since no record holds a websocket's answer. A repeat of the same error during
the retry is excused with it, and so is the same error anywhere else in the run, since the excuse is by status and
URL. Whether the retried step held is the explorer's verdict, which `acceptance-verdict`
judges: a criterion that fails again is a FAIL, and the run is refused on it.

### An invalid input refused with a handled error

On a criterion's screen with a form, the explorer tries one invalid input. When the site checks it on the server, it
answers 400 or 422 and the page shows why ("quantity must be a positive number"). Before this rule that answer failed
the network check unless the criterion declared it, and the explorer wrote FAIL for it: a backtest of 410 criterion
FAILs across seven consumers (2026-10-26) found about 30 (7%) were exactly that, a handled validation message on the
page and a 4xx in the record, one pull request alone 16, each costing a walk. So the probe is marked, and the gate
excuses its 400 or 422 only on structural evidence ([`gates/_probe.py`](../../gates/_probe.py), reading the session
log through [`gates/_session_log.py`](../../gates/_session_log.py)), never on the explorer's words.

The prompt tells the explorer to take the invalid input as one step, acting on the form's controls by their snapshot
refs and never by a script: enter it, call `browser_snapshot` with no depth right before the action that sends it,
take that action, call `browser_snapshot` again once the page has answered and before the step's screenshot, and log
it:

```
- step 4: as admin: invalid input: saved the add-line row with quantity -1 -> the row said quantity must be positive
```

The `qae-artifacts` gate counts a 400 or 422 as that step's handled refusal when:

- the criterion's log marks that step, no other step of the same role (the explorer tries one invalid input per
  criterion, once per role it walks it as), and numbers no step twice;
- Chromium's console line for the answer (`Failed to load resource: the server responded with a status of 400`, at
  the request's URL) is one playwright-mcp says a call of the step logged: an action's result carries an `events`
  field, `New console entries: <console log>#L<a>-L<b>`, naming the lines that arrived during it (in the pinned
  build's source, and in consumers' session logs from 2026-10-11 on; a log without it excuses nothing). The step's
  calls are the ones from the screenshot before its first, of any step, to that screenshot;
- it is the only 400 or 422 the step's calls logged, the call that logged it is the step's last page-changing call or
  a read after it, and the step ran no script (`browser_evaluate`, `browser_run_code`, which can send a request and
  change the page themselves). A second refused request in the step (a totals request answering 400 beside the save),
  or an answer to an earlier action of the step (an autosave on entry before the submit), is not excused, since which
  request was the probe's cannot be told;
- the run's network records list that answer only to a write (`POST`, `PUT`, `PATCH`, `DELETE`), as a form sends
  its input: a refused read the action set off beside it is not excused;
- the snapshot of the whole page a call of the step wrote right before that action (the explorer's
  `browser_snapshot`, or the result of the step's action before it; no page-changing call between it and the action,
  never a `browser_snapshot` given a depth or an element, which shows part of the page, and never one of an earlier
  step, which can hold what the page showed before the step began) and the last one
  written from the answer's call to the step's screenshot (a call's `snapshot` field, or `inlineSnapshot` for
  `browser_snapshot`; never a script's result, which holds whatever the script returned) show the page answering in
  place ([`gates/_snapshot.py`](../../gates/_snapshot.py) compares them):
  - at the same page URL (the call's `page` field);
  - keeping 90% of the elements it showed before, each under the same ref, role and name, and every control the
    step acted on, each named by its snapshot ref (`e23`, `f1e3`). Playwright keeps an element's ref while the
    element keeps its role and name, gives a new element a new ref, and starts over when a document loads, so a
    crash, an error page or a blank page in place of the form keeps few of them, landmarks or not. A control named by
    a selector cannot be checked, so a step that used one is not excused;
  - with an element's own text that the page did not show anywhere before the action, holding no value typed in the
    session up to the answer (in this step or an earlier one), under a ref the snapshot before did not show, inside an element at most four levels above a control the
    step used that is not the page's top and holds no landmark (`main`, `banner`, `navigation`, `contentinfo`,
    `complementary`): the field's cell, its row, the table or form around it. An element's name does not count, since
    Playwright names a cell or a row from its content, the typed value included. Text that was on the page before the
    action (an "unsaved changes" the entry put up, a total re-rendered under a new ref) and new text elsewhere (a
    "last synced" status in the banner, a toast in a region at the page's top level) do not count. A toast region placed
    within four levels of the form, below the page's top, does count, as any new text there does;
- and none of the step's console entries is an uncaught exception.

The excuse is by status and URL, as a declared refusal's is, so it is withdrawn when it could reach another step:
when the run holds a console line of that status and URL that no counted probe logged, or its network records list
that answer under more request numbers than there are of those lines. A 5xx, any other status, an answer no call of
the step logged and an unmarked step are never excused. A probe a 400 or 422 answered is printed in the gate's log
and on its criterion's row of the QA review, with what was excused, or why not.

What the gate cannot read is whether the new text is an error message, and which write the form sent. A page that
kept itself and its controls and put up new text beside them after the answer passes this check, and so does an
action that set off one other write the site refused while the form showed text of its own. So a real bug can pass
this way only when the explorer marks as its invalid input a step whose one refused write came with the page staying
and showing new text beside the controls, and the criterion's own steps still have to hold for the explorer's verdict,
which `acceptance-verdict` judges. A probe the page refused before sending anything (no request) is the better
outcome and needs no excuse. The step that sends the input must take its own whole-page snapshot right before
sending it: a walk that entered the value in one step and saved in the next with no snapshot in between, as a
consumer's walk of 2026-10-08 did, is not excused, so a consumer benefits once its copy of the prompt is refreshed.

### A request the explorer's own script sent

The explorer may run a script in the page (`browser_evaluate`, `browser_run_code`, `browser_run_code_unsafe`) to read
something a step shows, and a script can `import()` or `fetch()` a path the explorer made up. On a consumer's run of
2026-11-22 one imported `/_next/static/chunks/components/Background/skyState.js`, a module path no page of the site
requests; the dev server answered 404, and the run failed on that 404 and its console line although the page was
fine. The prompt tells the explorer not to do this. The `qae-artifacts` gate excuses such an answer
([`gates/_scripted.py`](../../gates/_scripted.py)) when:

- it is a 4xx, and Chromium's console line for it (`Failed to load resource: the server responded with a status of
  404`, at the request's URL) is one of the console entries playwright-mcp says a script call logged (the call's
  `events` field, `New console entries: <console log>#L<a>-L<b>`);
- that call's script names the request's URL as written: the whole URL, or its path (with its query, if it has one)
  standing alone, not as part of a longer path. A call counts one such line per time its script names the URL, so a
  page's own request for the same URL that arrived while the script ran is a line too many;
- every such console line of that status and URL in the run is one a naming script call logged, and the run's
  network records (the harness's `network-*.log` when there is one) list that answer no more times than there are of
  those lines.

The excuse is by status and URL and reaches both the request and its console line, and the gate prints each answer it
excused or refused to excuse. A 5xx is the server failing whoever asked, so it is never excused, and neither is a
request that failed outright, an uncaught exception, or any other console error: a script call's console entries are
what arrived while it ran, which may be the page's own. A page that sends the same request is still judged: its own
console line, or one more request in the record than the script logged, withdraws the excuse. What the gate cannot
read is a script that names a URL without requesting it (a branch it did not take) while the page sent that very
request as the script ran.

### A script that rewrote the page

A script the explorer runs in the page must not change the page's own elements: no `textContent`, `innerHTML` or
`outerHTML` set on them, and none removed, replaced or moved. On a consumer's run of 2026-12-05 the explorer sent a
`PUT` from a script, then set `textContent` on the app's `<main>` to show the 403 it got back. That deleted the nodes
React owned, React's next update threw `NotFoundError: Failed to execute 'removeChild' on 'Node'`, and the run failed
on that uncaught exception although no page of the site throws it. The gate judges that exception like any other, and
nothing excuses it: the prompt tells the explorer instead to return what a script read.

Nor may a script add an element or text of its own. Until 2026-12-28 the prompt suggested one appended to
`document.body` to show an API's answer, and on a consumer's run of 2026-12-24 the explorer prepended a `<pre>` with
the raw JSON to the app's `<main>`. The line did not wrap, the harness measured the page at 375 pixels, and `ui-audit`
failed the run on a sideways scroll the site does not have. The hooks measure what a page shows and cannot tell who put
it there, so leaving such elements out of the audit would mean trusting the explorer to mark them.

So a script that would put something on the page is refused before it runs:
[`actions/qae-browser/script-guard.js`](../../actions/qae-browser/script-guard.js), called by the session-log hook
([above](#a-call-that-throws)), reads the code of `browser_evaluate` and `browser_run_code_unsafe` for the calls that
insert or rewrite (`prepend`, `appendChild`, `innerHTML =`, `setContent`, ...). The explorer gets an error that says why
and what to do instead: return what the script read and quote it in the step's line. Nothing in a refused script is sent,
so its call, in the session log like any other, never excuses a 4xx the page logged meanwhile
([above](#a-request-the-explorers-own-script-sent)). A script that reads, sends a request or fills a `FormData` runs.
In 399 script calls of twenty explorers on a consumer, the guard refuses three, each one a `<pre>` holding an API's
answer. It matches the code's text, so it errs both ways: HTML parsed by setting a detached element's `innerHTML` is
refused too (`DOMParser` runs), and a rarer way in (bare text appended through a variable, `Range.insertNode`,
`nodeValue`) gets by and is measured as before. Opening the
URL in a new tab is no substitute for the answer a script returns: it sends a `GET` the page never makes.
