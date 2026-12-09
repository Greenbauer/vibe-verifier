# The gate contract

A gate is a command-line program that reads a working tree and its git history, and nothing
else: no secrets, no network, no services. That is what lets the same gate run on a laptop, in a
pre-push hook, or on any CI runner.

## Flags every gate accepts

| Flag | Meaning |
|---|---|
| `--repo PATH` | Repository root. Default: the current directory. |
| `--base-ref REF` | What a differential gate compares `HEAD` against. |
| `--format text\|github\|json` | `text` for people, `github` for PR annotations, `json` for tools. Default `text`. |
| `--soak` | Report violations but exit 0. |

Gate-specific options (`--max`, `--source`, `--exclude`) are documented in each gate's `--help`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Pass. |
| 1 | Violations found. |
| 2 | Could not run: bad usage, missing history, a crash. |

A gate may mark a finding advisory: it is printed (as a warning annotation under `--format github`,
with `"advisory": true` under `--format json`) and never counts toward exit 1. `repo-rules` uses it
for rules whose severity is below `error`.

A gate may also qualify a pass that checked less than it could (`qualify` in
[`gates/_contract.py`](../gates/_contract.py)): the runner's summary then reads `PASS (<note>)`, not
a bare `PASS`. `feature-map` does it when no `--surface` is declared, so it checked anchors and globs
but not whether every surface is owned, and when the branch predates the map, so it checked nothing.

**`--soak` never masks exit 2.** Soak exists so a new gate can collect signal before it blocks
anything. A gate that cannot run has produced no signal, and a soak that is silently broken looks
exactly like a soak that is clean. A mutation-testing soak in a sibling project produced no score
for five days before anyone noticed. A broken gate gets fixed or unsubscribed, never ignored.

**A soak gate's findings reach the pull request.** When `VIBE_VERIFIER_SOAK_FINDINGS` names a file
(`actions/gates` sets it to one in the job's `RUNNER_TEMP`), every gate run under `--soak` appends
each finding it did not block on, one JSON object a line (`gate`, `message`, `path`, `line`;
`report` in [`gates/_contract.py`](../gates/_contract.py)). Advisory findings, and a blocking gate's,
are not written. The QA review later in the same job lists them under "Not yet blocking", because a
log warning is read by nobody: on a consumer's pull request (2026-11-04) `copy-audit` found its dialog's copy unclear
in soak and only the job log said so, until the requester found the same screens confusing.

## Base ref resolution

An explicit `--base-ref` must resolve, or the gate exits 2: falling back silently would check the
wrong diff. Without one, the order is `$VIBE_VERIFIER_BASE_REF`, `$GITHUB_BASE_REF`, `main`,
`master`, then `HEAD~1`. Each name is tried as `origin/<name>` first. In CI, check out with
`fetch-depth: 0` so the base exists.

## Subscribing: the manifest

A repository subscribes with a plain text file, `.vibe-verifier`, one gate per line. A gate may have
more than one line, each run with its own arguments (one `coverage-not-lost` line per test suite):

```
# .vibe-verifier
no-duplicate-package-json-keys
build-tools-in-devdependencies
new-source-has-test --source 'lib/**/*.ts' --soak
branch-name-length --max 37
```

It is line-based on purpose. Neither Python nor Node can parse YAML or TOML from the standard
library on every supported version, and zero dependencies is what "runs anywhere" means. Per-gate
configuration is the gate's own arguments, so there is no second config file.

Run it locally from a clone of this repository:

```bash
path/to/vibe-verifier/bin/vibe-verifier run --repo .
path/to/vibe-verifier/bin/vibe-verifier list
```

The run's exit code is the aggregate: 2 if any gate could not run, else 1 if any gate found
violations, else 0. A missing manifest, an empty manifest and an unknown gate are all exit 2. A run
that verified nothing must not look like a pass.

On a pull request the manifest is judged from the base. The runner resolves the base the way the
gates do (`--base-ref`, then `$VIBE_VERIFIER_BASE_REF`, `$GITHUB_BASE_REF`, `main`, `master`,
`HEAD~1`) and, when a manifest exists there, runs the union of the base's and the head's gates,
with every line the base has keeping the base's arguments. Line by line: every base line runs as the base has it,
first and in the base's order (so the QAE inputs, which read a gate's first line, read the base's);
a head line identical to a base line is that line, the other head lines of a gate stand, in order,
for its base lines left over (a line the branch changed), and only a head line beyond those runs, as
written, after the base's.
A branch that adds a gate, or another line of one, is bitten by it now; one that removes a line,
appends `--soak` or raises a `--max` is still judged by the line it started from, and the run says
so. Every base line runs as it was, whatever the branch does to it. A branch that edits one line of
a gate and adds another of the same gate in one change may see its edited text run in place of the
added line, so add a line in a change of its own. With no base, or no manifest at the base (a first subscription, a laptop
with no history), the head's manifest stands alone. Two consequences: promoting a gate by removing
`--soak` passes on its own PR and gates the next one, which is the observe-then-promote order; and
a gate leaving the catalog is sequenced (every consumer drops its line first, the gate goes a
release later), or the base's line names a gate that no longer exists and every run is exit 2.
A promotion (a branch that removes `--soak`) is judged with the base's `--soak`, so the gate it
promotes does not block on that branch: for the differential gates a manifest-only branch changes
no source anyway, and for the others the soak period has been printing every pre-existing finding
as a warning on every pull request, so a backlog at promotion time is already known.

What this is not: on GitHub, a `pull_request` workflow runs from the PR's own head, and so does
the stub that calls this runner. Without branch protection (rulesets can require a workflow from a
trusted ref) a PR can change the workflow file itself. Judging the manifest from the base is a guard
against a branch quietly weakening its own manifest, the likely failure with agent-authored PRs;
it is not a platform guarantee, and the same holds for the tools' own escape hatches
(`gitleaks:allow`, `# zizmor: ignore[...]`, `// ast-grep-ignore`), which are documented,
head-controlled, and visible in the diff, where the review harness reads them.

A `pull_request_target` stub (workflow and manifest from the default branch, the head checked out
by SHA, no secrets, `contents: read`) would close all three natively and was considered
(2026-09-22). It was not taken because a pin bump would then run under the old catalog rather than
the one it introduces, a setup or gate-adding pull request would run only after merging, and the
stub itself would trip the catalog's own `zizmor` (`dangerous-triggers`) and ship with a permanent
ignore. The merge guard on the operator's machine refuses an agent merge of any pull request that
modifies an existing stub or manifest, which is where that decision is enforced. For the workflow
file, an organization can close the gap natively: see [Wrappers](#wrappers).

## Subscribing in CI

The consumer's workflow calls the composite action directly. The workflow owns `runs-on`, so a gate
runs on whatever runner the repository chooses. The canonical stub is
[`consumer/vibe-verifier.yml`](../consumer/vibe-verifier.yml): copy it to
`.github/workflows/vibe-verifier.yml` and replace the placeholder on the last line with the commit
SHA of this repository to pin. That line and each job's `runs-on:` value are the only lines a
consumer edits: the runner (a label or a flow list, such as `[self-hosted, example-lane]`) is the
consumer's choice, so `consumers` does not count it as drift and `apply-down` keeps it through every
pin bump. A stub or review harness copy made before the [check names](check-names.md) still carries the
old names (`Vibe Verifier` / `vibe-verifier-ok`, and `review` / `review-verify`): `consumers` reads them
as the template's new ones, so a pin bump never waits on a repository's rename.

Keep that job free of `if:` conditions. GitHub reports an `if`-false job as `skipped`, and counts a
skipped required check as satisfied.

`bin/vibe-verifier apply-down` bumps stale pins and nothing else: the stub's, and every catalog
pin in any other workflow under `.github/workflows/` (a harness copy such as `qae-explore.yml` pins
`gates@` and `criteria@`). With no `--confirm` it prints a plan and a digest; `--confirm <digest>`
opens one pull request per repository changing only pin lines, one commit per file. By hand it
never merges, skips a repository whose stub has drifted, and returns an already-open bump instead of
opening a second; an open bump to an older commit is closed, with a comment naming the one that
replaces it. A digest that no longer matches is refused, so what is applied is what was read.

Pins do not wait for someone to run it: [`actions/pin-bump`](../actions/pin-bump/README.md) runs
`apply-down --auto` on a schedule, from a CI repository of each owner with that owner's own app token,
on that owner's own runner lane. It bumps when the lane the bumps' checks run on is quiet (the
rule the first wrapper's ruleset pin mover uses: at most 6 unscheduled runs started in the last hour, then no job waiting and at most 2
running), when the oldest release commit waiting has been old enough to pin for six hours, or when dispatched with `now`. It pins only
a catalog commit at least `min-age-hours` old (24 by default) and merges a bump only once its commit is, and it
confirms its own plan's digest. Before planning, it squash-merges each open bump whose diff is pin
lines only, once the gate job and every other check on its head passed and it is not behind its base
(merging the base in first), and closes one that conflicts or has nothing left to change.

Before bumping a pin that moves a tool version (`gates/_tools.py`, or a `tools/<name>/` lockfile),
run that gate with `--all` on every consumer and land the cleanups with the bump. `zizmor` adds
audits about monthly, and a workflow gate judges the whole of any workflow a pull request touches,
so a bump that is not swept re-arms a backlog that lands on whoever next touches `ci.yml`. So
`apply-down --auto` holds a repository whose pins would cross a commit under `gates/_tools.py` or
`tools/`, opens nothing for it, and exits 1, which makes the scheduled run red until a person sweeps and
runs `apply-down` by hand (where the same plan prints the move as a note). It holds a repository the same
way when a workflow the bump rewrites passes a `with:` input that the action no longer declares at the new
commit (or uses an action the new commit lacks): that workflow would fail on every run from the merge on.

Anything a composite action reads through `$GITHUB_ACTION_PATH/../..` must live under a release
path (`gates/`, `bin/`, `actions/`, `consumer/`, `tools/`, `rules/`): that is what makes a change
to it a stale pin that `apply-down` delivers. `harnesses/` is not one, so a harness copy takes a change
only by being edited; when the review harness is next changed for real, it becomes
`actions/review/` with its prompt inside, and the copies shrink to a pin. Its model moved first (2026-11-24):
`actions/review-model` names it, both review steps read it at the pin, and the template types none
([review harness](../harnesses/review/README.md), "The model follows the pin").

`bin/vibe-verifier consumers --owner OWNER` (or `--repo OWNER/NAME`, repeatable) is the read-only
inventory and drift check. Through `gh api` it reads each repository's manifest, its stub, and every
other workflow under `.github/workflows/` that pins a catalog action, and reports whether each pin is
current, stale (a commit since it touched `gates/`, `bin/`, `actions/`, `consumer/`, `tools/` or
`rules/`) or unknown to this history; whether the stub matches the canonical one outside the pin
line and the `runs-on:` values; whether a `review.yml` copy matches `harnesses/review/review.yml` outside the
same lines (every other line of that harness is the catalog's, so a copy that differs is running a
review nobody released; the QAE
template has a consumer-owned build block and is not compared); whether every gate in the
manifest exists; and the native enforcement below. Exit 2 if any repository could not be read, 1
if anything needs action, else 0. It needs an **admin** `gh` login (the native settings are not
readable otherwise), so it runs from an operator's machine or a controller, not from this
repository's own CI. This repository gets a row of its own, labelled `source`: it subscribes
through its own `ci.yml` and carries no stub, so its pin, stub and manifest are not judged and its
native state is.

There is no reusable workflow for pure gates. It could reference its own commit (a called workflow
sees it as `job.workflow_sha`; checked 2026-09-22), but it would take `runs-on` away from the
consumer and add a second pin-line shape for `apply-down` to track. Composite actions do the same
job with the one pin shape there is.

## Enforcement (native)

Three GitHub settings do work no gate can do, because GitHub applies them itself, at job setup,
before any workflow step runs and wherever the job came from. All three are on in the four
repositories this catalog governs (three consumers and this repository), rolled out one repository
at a time on 2026-09-22.

- **`sha_pinning_required`** (on since 2026-09-17): every `uses:` must name a full 40-hex commit.
- **`allowed_actions: selected`**, with `github_owned_allowed: true`, `verified_allowed: false`,
  and the patterns `anthropics/claude-code-action@*` and `oven-sh/setup-bun@*` (plus
  `supabase/setup-cli@*` on the consumer that deploys with it). Those are the whole third-party
  surface: the review harness pins `anthropics/claude-code-action`, which nests exactly one action,
  `oven-sh/setup-bun`, which nests none; that consumer's two deploy workflows pin `supabase/setup-cli`. **Actions owned by the same
  account as the repository are allowed by rule**, which is why `Greenbauer/vibe-verifier/actions/*`
  is not on the list.
- **Dependabot alerts** (`PUT /repos/{owner}/{repo}/vulnerability-alerts`), covering the npm and
  GitHub Actions advisory databases. In three of the four that is alerts only, on purpose: there is
  no `dependabot.yml`, no version updates and no security-update pull requests, because a bump of
  `claude-code-action` in a consumer would drift its harness copy from the catalog template, a bump of
  `supabase/setup-cli` would swap a credentialed deploy job onto a composite that installs from npm,
  and npm bumps touch product files the agent merge grant does not cover. The operator owns the alert
  signal. The fourth, the QAE pilot, also takes npm security-update pull requests, grouped into one
  and never version updates: the QAE harness walks each against criteria its workflow supplies, with
  the site in a container ([Dependency updates](../harnesses/qae/README.md#dependency-updates)), and
  the merge is still the operator's.

Enforcement reaches an action a workflow never names: a step inside a composite action fails the
same way. Verified both directions on 2026-09-22 — with `oven-sh/setup-bun` missing from the list
the review job failed at `Set up job` naming it, and a scratch job whose local composite used an
unlisted, fully SHA-pinned action failed with "The action ... is not allowed in ... because all
actions must be from a repository owned by ..., created by GitHub, or match one of the patterns".
That is stronger than any file-reading gate, which only sees what the workflow names.

**Drift shows up in the inventory, not in CI.** A workflow's `GITHUB_TOKEN` gets 401 from
`/actions/permissions`, so `bin/vibe-verifier consumers` is where a revert to `all`, a switched-off
alert or a lost SHA-pin surfaces. The pattern list is printed there for review and is not judged:
GitHub holds the only copy and this repository carries no second one to compare against, so a
widened list is visible in the row without failing it. Revert path, per repository:
`allowed_actions: all`, sending `sha_pinning_required=true` on the same PUT so it is not lost.

**When a pull request adopts a new action** the job fails at setup with the message above, which is
the intended stop. The fix is not to widen the list reflexively: read what the action does and what
it nests, decide whether it belongs in the job at all, then add the pattern
(`PUT /repos/{owner}/{repo}/actions/permissions/selected-actions`, sending the whole list — the
endpoint replaces it) and record it in the bullet above in the same change. A pattern is added per
repository, so one consumer carrying `supabase/setup-cli@*` gives the other three nothing.

**Cross-owner consumers need a third pattern.** The same-owner rule covers only repositories
under the catalog's own account. A repository under another owner or an organization that runs
`allowed_actions: selected` cannot use `Greenbauer/vibe-verifier/actions/gates` until its list
carries `Greenbauer/vibe-verifier/*`, the `OWNER/REPO/*` shape GitHub documents for an action that
lives in a subdirectory. Verified 2026-09-23 on the first organization consumer: with the two
patterns above the stub's run ended in `startup_failure` (no job, no log, no check run), and the
rerun passed the moment the third pattern was added. Turn the policy on only after the pattern is
in the list, or every pull request in that repository loses its gate at setup.

## Wrappers

An organization can subscribe its repositories through one CI repository of its own, a
**wrapper**, instead of a stub in each (first done 2026-09-23).

- The wrapper's workflows trigger on `pull_request` and pin the catalog's actions by commit, like a
  stub: a gate workflow whose job is named `Gates` (`vibe-verifier-ok` before the
  [check names](check-names.md)) and runs `actions/gates`, and
  optionally a copy of the review harness whose `jobs:` are the catalog's, byte for byte, apart
  from the pin, the `runs-on:` values, the name of its token secret, the one line its verify
  step takes its gate list from, and the job names from before the check names.
- An **organization ruleset** with the rule "Require workflows to pass before merging"
  (`workflows`) requires them, each pinned by `sha`, on the default branch of the repositories it
  targets. GitHub runs the pinned file in each targeted repository on each pull request, so the
  check name stays the job's own, `Gates` (a reusable workflow would report
  `<caller job> / Gates`), and a pull request cannot edit or remove its own gate, which
  closes the gap above. GitHub documents the rule for Enterprise Cloud only, but an organization on
  the Team plan accepted and enforced it: probed on 2026-09-23, a pull request read `BLOCKED` while
  the required run was queued and `CLEAN` once it passed, although its own tree did not contain the
  workflow.
- **The wrapper carries every gate list; its repositories carry none.** A repository's list is its
  entry in the wrapper, `repos/<name>/vibe-verifier` (the manifest format above), and the repository
  has no `.vibe-verifier` or `.vibe-verifier-review` of its own. A required workflow cannot read
  those files at run time: its job's `GITHUB_TOKEN` belongs to the repository it runs in, so a
  checkout or `gh api` read of a private wrapper answers 404 (probed 2026-09-23 through a
  ruleset-required run). A composite action of the wrapper downloads with no credential, but the
  workflow would have to pin a commit of the wrapper itself, so a change to a list would take two
  pull requests and the first would not run it. So the wrapper writes the lists into its workflows:
  the gate workflow picks the entry for `${{ github.repository }}` and passes it as a manifest file
  outside the repository, and a repository with no entry fails that step, red, rather than running
  nothing; the review copy passes its gate list as `entries:`. How the wrapper keeps those copies
  equal to its entries is its own business (one way: generate them from the entry files, and test
  that they agree). A list that comes from the workflow is never judged from the base: a pull
  request of the target cannot edit it at all.
- GitHub's constraints on ruleset workflows (its troubleshooting guide for rules): only the default
  activity types trigger them (`opened`, `synchronize`, `reopened`), whatever `types:` says; they
  must not use `cancel-in-progress`, which is why a wrapper's review copy has no concurrency group
  and its header is its own; they do not run for events caused by `GITHUB_TOKEN`; a pull request
  already open when its repository joins the ruleset gets its run on the next push; direct pushes to
  the targeted branch are blocked; a private wrapper can be required only in private repositories,
  and its Actions access setting must admit the organization.
- There are two pins: the wrapper's pins of the catalog, and each ruleset's pin of the wrapper.
  `bin/vibe-verifier consumers --wrapper <a checkout of the wrapper>` judges both, and every `uses:`
  of a wrapper workflow still left in a repository (a legacy reusable workflow); a ruleset pin is
  stale when a commit since it touched the workflow it names. It reads each subscribed repository's
  gate list from the wrapper's entry at `--wrapper-ref` (the wrapper's own row too, since its own
  pull requests run its gate workflow): a repository with no entry needs action, and so does a
  `.vibe-verifier` or `.vibe-verifier-review` left in the repository, which nothing reads.
  `apply-down --wrapper` moves them: the wrapper's catalog pins in a pull request to the wrapper,
  whose own runs are the proof, a caller's `uses:` pins in a pull request of its own, and a
  ruleset's pins with a `PUT` of that ruleset's rules once the new commit is on the wrapper's
  default branch. So a catalog release reaches a wrapper's repositories in two runs: one that opens
  the wrapper's bump, and one after it merges. Both happen on their own: `actions/pin-bump`, given the
  wrapper's checkout, opens the wrapper's bump and never touches a ruleset (`--auto` moves none), and
  the wrapper moves its rulesets' pins once the bump merges.
- Moving a repository from its stub to a wrapper deletes the stub, a workflow that invoked the
  catalog, so the merge guard leaves that pull request to the operator.

## Adding a gate

A new check goes in the cheapest tier that can express it: an [ast-grep rule](#repository-rules) (in a repository's
`.vibe-verifier-rules/`, or a catalog pack), then a [tool descriptor](#tool-descriptors) when an outside tool already
does the check, then a Python gate only for what needs Git history, a running application or logic across commits.
Neither tier may repeat a check another already makes: two descriptors, or a descriptor and a Python gate, may not
share a gate name or a tool.

For a Python gate:

1. Add `gates/<name_with_underscores>.py`. Build it on `run_gate` from `gates/_contract.py`, which
   supplies the common flags and the exit codes. Raise `CannotRun` when no verdict is possible.
   Python standard library only.
2. Add tests in `tests/` that drive the gate through its command line. A gate does not enter the
   catalog until its tests prove three things: it fires on a known-bad input, it stays silent on a
   known-good one, and it exits 2 when it cannot run.
3. Catalog rule: a gate enters when three live repositories need it.

## Wired gates: declared inputs

A pure gate reads the working tree and git history and nothing else. A wired gate also reads
inputs the caller declares on its manifest line, always as files, so the gate itself never talks
to GitHub, never holds a token, and runs on a laptop from two saved files. The caller (a workflow
step, or a person) fetches whatever the inputs are and writes them down first.

The first wired gate is `acceptance-verdict`:

```
acceptance-verdict --criteria .vibe-verifier-inputs/pr-body.md --verdict .vibe-verifier-inputs/verdict.md
```

- `--criteria` is the PR body; the list under its `## Acceptance criteria` heading is the required
  set, numbered `AC1`, `AC2`, ... in order. A body without that heading lists none, whatever else it
  holds: read as a plain list, a Dependabot body was 105 criteria, one for each line of a changelog.
- `--verdict` is the verdict text, normally the file a QAE explorer wrote. Every criterion needs exactly one
  line `acceptance-check: ACn -- PASS -- <evidence>`, and the evidence must carry at least one anchor
  that resolves in the working tree: `<path>::<test title>` with the title verbatim in that file,
  or `<path>:<line>` / `<path>:<start>-<end>` inside the file's length. A path may cross a Next.js
  route group, dynamic segment, parallel-route slot or intercepting route
  (`app/(protected)/plans/[id]/page.test.tsx::...`, `app/@modal/(.)photo/page.test.tsx:3`), a file
  name may start with a dynamic segment (`src/pages/blog/[slug].astro:12`), and an
  anchor written in parentheses, `(<anchor>)`, ends at its closing parenthesis.
  The verdict is the first field after the id: a `FAIL` whose evidence quotes the word PASS stays a
  FAIL. The same holds for `regression-check` lines.
- `--artifacts DIR` adds a second root anchors may resolve in: the run's own evidence. Browser
  evidence is never a file in the tree, so an explorer writes one step log per criterion into that
  directory (`qae/AC1.md`, one line per step and what was seen) and anchors to a line of it
  (`qae/AC1.md::saw the "invite expired" message`). A tracked path still wins, and a path that
  escapes the directory never resolves.
- The gate never judges whether the evidence covers the criterion's meaning. It refuses a PASS that
  points at nothing, which is the floor; a PASS that points at the wrong real thing is a review
  concern.
- `--features DIR` with `--changed-files FILE` and `--artifacts DIR` (optional `--max-features N`,
  default 3, `--shared-over N`, default 2, and `--max-states N`, default 3) adds the
  [feature re-walk](feature-map.md#re-walking-the-features-a-pull-request-touches):
  every feature of that map whose source globs match a changed path (a path more than N features list
  counts for none; each feature selected by its file at the base) needs exactly one
  `regression-check: <id> -- PASS -- <evidence>` line, held to the same anchor rule, and at least one
  walked step in the evidence: a `- step k:` line of `qae/features/<id>.md` with its screenshot
  `qae/features/<id>-step-k.png`. The gate selects them itself; `bin/vibe-verifier features` prints the
  same selection for the explore job, and tells the explorer to walk at most `--max-states` states of
  each. A re-walk is partial by design: a `regression-skip: <id> -- <states>` line names what the
  explorer left unwalked, and the gate prints it and never judges it. A FAIL is a finding that says a
  walked step no longer matches the feature file, and how to clear it: fix the regression, or update
  the file in the pull request when it means the new behaviour. It is a warning instead when one
  `regression-known: <id> -- <what it shows>` line is anchored to a step of `qae/features/base/<id>.md`
  (`::step k: <text>`, the step line without its leading `- `, which the gate refuses),
  the same state walked on a site built from the base branch, whose screenshot
  `qae/features/base/<id>-step-k.png` is there: the base branch fails the same way. A feature whose file (the base's copy
  when the base has it) declares `re-walk: none -- <why>` in its Verify section is never selected:
  [no browser can walk it](feature-map.md#a-feature-no-browser-can-walk), so no line is asked for, and
  a missing line for a feature with no walked step says how to declare that. Without `--artifacts` the re-walk
  cannot be judged: exit 2. A head with no feature file follows
  [the `feature-map` gate's rule](feature-map.md#a-head-with-no-map): a branch that predates the map
  has no feature to re-walk, so the gate asks for no line, says why, and qualifies its pass
  `re-walk not run: the branch predates the feature map`; every other missing map is exit 2, as
  before.
- A criterion's own text may carry [annotations](../harnesses/qae/README.md#design-references-and-roles),
  held to its step log `qae/ACn.md` under `--artifacts`. `[ref: <key>]` names a design reference: the
  criterion is refused unless `--references FILE` (the JSON object of key to image sha256 the workflow
  declared; an empty file is none) lists the key and the evidence holds that very image at
  `references/<key>.png`, and a PASS also needs a step line naming `reference <key>`, where every such
  line is a comparison whose screenshot `qae/ACn-step-k.png` is exactly as wide as the reference (both
  read from the PNG header). A reference the workflow did not supply is the operator's to supply, never
  invented. A FAIL whose one anchor is such a comparison counts only when the second look's record
  `qae/ACn-reference-check.json` is missing, did not run, is about another claim or other images, or saw
  the difference too ([the reference check](../harnesses/reference-check/README.md)); when it matches, did
  not see it, and the claim says nothing the two images cannot settle, the criterion is judged as a PASS
  anchored at that step. `[as: <role>, <role>]` makes a
  PASS need, for each role, a step line starting `as <role>:`. A bracket that starts like either and
  does not parse is a finding. `bin/vibe-verifier criteria` prints each criterion's annotations after
  its count line.
- `--ticket FILE` (opt-in) is the acceptance criteria of the ticket the pull request implements,
  written by the consumer's workflow with the PR body's grammar
  ([the harness](../harnesses/qae/README.md#the-tickets-criteria)). Each is `TC1`, `TC2`, ... and needs
  its own anchored PASS, in addition to the pull request's; a `- None:` in the PR body does not drop
  them. An empty file links no ticket, a ticket that declares `- None: <why>` has none, and a non-empty
  one in which no criteria can be found is a finding. `bin/vibe-verifier criteria --ticket FILE` counts
  them the same way. A PR body line `ticket-proof: TCn -- <why> (<anchor>)` proves a ticket criterion
  no browser can check: that `TCn` needs no check line and is not walked; its line needs an anchor
  resolving in the tree at the head (never under `--artifacts`). A second line for one criterion, or one
  for no ticket criterion, is a finding; a line inside an HTML comment or a code fence proves nothing.
- A missing input file is exit 2. A criteria file with no criteria is a finding: a repository that
  subscribes has decided its PRs state them.
- A pull request with nothing to check says so, in the same section: one item reading
  `- None: <why>`. That passes both QAE gates, and the harness's explore job reads the same
  declaration through `actions/criteria` (`bin/vibe-verifier criteria <file>`, which prints
  `none: <reason>` or `criteria: <n>`) to skip the model session. A bare `- None` does not, and neither does silence:
  the declaration is a claim a reviewer can weigh against the diff, and an absent section is
  indistinguishable from forgetting. This is the "declared, not silent" rule the harness contracts
  use everywhere. The QAE harness adds one exemption, in the harness and not in the gate: given the
  pull request's changed paths (`--changed-files`), a body with no criteria whose every path is CI
  configuration or documentation no site serves needs no check, and the harness runs no gate. There
  the diff, read by code, is the claim, and the harness's review comment states the skip and its
  reason on the pull request ([the list](../harnesses/qae/README.md#which-pull-requests-need-a-check)).

In a workflow the first file comes from `gh pr view <n> --json body --jq .body`. The second is
whatever wrote the verdict. In the QAE harness it is the file each explorer left in the run's own
evidence, which the workflow copies beside the step logs and the verify job reads from the
download: never a pull request comment, so nobody can paste one and a run never reads another
run's. Who writes it is the harness's business (the plan's explorer); this gate only decides
whether what was written is a verdict.

## Ticket requirement coverage

`ticket-coverage` reads matched plan files at HEAD (`--plans GLOB`, repeatable), and optionally the
workflow's PR body (`--body FILE`). It traces requirements to their own criteria or not-checked
entries, and linked ticket IDs to proof at HEAD or a deferred owner at the merge base. Its
[grammar and both subscription lines](features/ticket-coverage.md) are also in the gate's `--help`.
It shares Ticket links, fences, heading anchors and list parsing with `actions/ticket`; the gate
uses local Git history and never calls GitHub. Unreadable links, files or anchors are exit 2.

`actions/criteria` runs a QAE manifest's `ticket-coverage` line before any browser skip or carried
walk. That job needs a full-history checkout. Criteria alone no longer define requirement coverage;
proof anchors check existence and literal text, not whether a test ran or proves a requirement.

## Regression test fails on base

`regression-test-fails-on-base` asks of a fix that one of its new or changed tests fails on the code
before the fix and passes at the head: the test shows the bug, and the fix makes it go away. It is
meant to replace `new-source-has-test` for test presence, which a test that cannot fail satisfies; that
gate stays in the catalog until its consumers move. The two differ in reach: `new-source-has-test`
asks for a test for every new source file in any pull request, this gate only of fixes.

```
regression-test-fails-on-base --title pr-inputs/title.txt --body pr-inputs/body.md
regression-test-fails-on-base --title pr-inputs/title.txt --body pr-inputs/body.md --python .venv/bin/python --tests 'e2e/**'
regression-test-fails-on-base --title pr-inputs/title.txt --body pr-inputs/body.md --node-test 'scripts/**/*.test.mjs'
regression-test-fails-on-base --title pr-inputs/title.txt --body pr-inputs/body.md --playwright playwright.config.ts --stack-network supabase_network_app --tests 'e2e/**'
```

- **Declared inputs.** The title and body are files the workflow writes before the gate runs, with
  `gh pr view <n> --json title --jq .title` and `--json body --jq .body`, as the QAE harness writes the
  body for `ticket-coverage` and `acceptance-verdict` ([the step](features/regression-test.md#reach)).
  A missing file is exit 2.
- **Which pull requests.** A fix is a title whose conventional-commit type is `fix` (`fix:`,
  `fix(scope):`, `fix!:`, any case); any other title passes without running a test. So does a fix whose
  every change is to test code, documentation (`.md`, `.mdx`, `.rst`, `.adoc`) or only the comments and
  whitespace of a JS, TS or Python file (JS and TS comments as `universal-checks` blanks them, Python's
  from `tokenize`). A fix that cannot carry a test declares it on a body line, outside a code fence,
  `regression-test: none -- <reason>`: it passes, qualified, with the reason as an advisory finding. A
  bare `regression-test: none` declares nothing.
- **Test code** is a file named as a test (`*.test.*`, `*.spec.*`, `__tests__/`, and the Python names in
  `gates/_contract.py`), `conftest.py`, anything under a `test`, `tests`, `__tests__`, `__mocks__`,
  `__snapshots__` or `__fixtures__` directory, `--tests GLOB` and `--node-test GLOB`, and a file the
  repository runs with `node --test` (below). A changed test is a test-named file, a `--tests` or
  `--node-test` path, or such a file, that the fix added or modified beyond its comments; a fix with none
  fails.
- **Two runs of the changed tests, under the project's own runners.** A JS or TS file is a node:test
  test when the repository runs it with `node --test`, read from the repository, never from the file's
  name alone: a `package.json` script, in the file's package or a directory above it, holding a
  `node ... --test ...` command whose paths select it (a path, a glob, a directory as Node 20 searches
  one, or with no paths Node's default test names), or a `--node-test GLOB` for a repository that runs
  them from a shell script or a workflow step. It runs the way that command does: from that package,
  with the command's own options and leading `NAME=value` assignments (which options take a separate
  value is read from `node --help`), less the ones the gate sets (the reporter, `--watch`, sharding,
  coverage, isolation); a `--node-test` file runs as `node --test <file>` from the root, and a `--tests`
  match wins over both (but not over `--playwright`, below). Each file runs alone under the TAP reporter
  (`--test-reporter=tap --test-reporter-destination=<file>`; tested on Node 20, 22 and 24). Node 21 and
  later read the path as a glob, so it is given with each `[`, `]`, `*`, `?` and `(` as a class that
  holds only it (`app/[id]/page.test.ts` as it is runs no test, and `app/+(shop)/page.test.ts` runs
  `app/shop/page.test.ts`), and each `{` as `?`, which a sibling differing only there would match too
  (Node expands braces before it reads a class); Node 20 is given the path as it is. A Vitest
  test (below) runs under Vitest (read through its JSON reporter; tested on 4.x), from the nearest directory
  holding a Vitest or Vite config, else a `package.json`, else the root, so each package of a monorepo
  runs with its own config. Python tests run under `--python` (default `python3`): its pytest when
  installed there, and unittest, loading the file as `python -m unittest discover -s <its directory>`
  would, when not or when the name has a hyphen or a dot (a test run by path, which pytest cannot
  import). A JS file is a Vitest test when it imports `vitest`, or when it calls `describe`, `it` or
  `test` without importing a framework and its package runs Vitest: Vitest with `globals: true`, Jest
  and bun test all read those calls, so the package decides. The nearest directory, from the file's up
  to the root, holding a Vitest config (`vitest.config.*`, `vitest.workspace.*`), a Jest config
  (`jest.config.*`) or a `package.json` that names its runner (a `vitest` dependency; a `jest`
  dependency or `jest` key; a script that runs `bun test`) says which; a `package.json` that names none,
  a workspace package that runs its tests with the root's Vitest, passes the question up. Before this
  rule a Jest or bun file was run under Vitest, and with no Vitest installed the gate stopped (exit 2)
  on every such fix. A node:test file the repository runs with `node --test` (its code loads `node:test`)
  that only takes Playwright's types for its helpers (`import type { Page } from "@playwright/test"`, a
  `{ ... }` of capitalized names, which Playwright exports only as types, a JSDoc `import("...")` type,
  or the module's name inside a string) is judged by node:test, not taken for a spec: imports are read
  with comments dropped and string literals masked (`gates/_js_imports.py`). A file that loads
  Playwright's `test`, `expect` or another value is a spec whatever else selects it, and so is one that
  imports node:test nowhere (a spec taking `test` from a fixtures module and Playwright's types).
  One that imports `@playwright/test` that no `--playwright` config collects, a Jest
  test (it imports `@jest/globals`, or its package says Jest), a bun test (it imports `bun:test`, or its
  package's scripts run `bun test`),
  a file whose calls no package claims, one that imports `node:test` that the repository does not run
  with `node --test`, a shell or other test, a script judged only by its exit code, and every `--tests`
  path are reported as not judged, with why: a Jest or bun test names its runner and the import or the
  file that says so. The first run is at HEAD, where every test of the judged files must pass:
  a failing one is the pull request's red suite and exit 2, and a file that does not load there is not
  judged. The second is on the code before the fix: the working tree with every non-test path the
  fix changed (its documentation included) restored to the merge base, and its test code left at HEAD.
  The gate swaps those files in place, so the project's installed dependencies and workspace links serve
  both runs, and puts them back when it finishes, fails or receives a SIGTERM or SIGINT (a SIGKILL leaves
  them swapped: `git restore .` undoes it); it refuses (exit 2) when any of them differs from HEAD before
  it starts. Bytecode is not written, so neither run reads the other's.
- **The verdict is read from each runner's structured report**, never an exit code: Vitest's JSON
  reporter, Node's TAP reporter, pytest's reports and the exceptions it hands its plugins, unittest's
  results (where a failed subtest fails its test: unittest reports it under the subtest's own id and
  then nothing for the test). TAP is the built-in Node reporter that keeps what this needs: each test's outcome, a failure's
  `failureType` and its error's name and message (unwrapped from `ERR_TEST_FAILURE`), and the stderr of
  the file's own process; JUnit drops that stderr and types every failure `testCodeFailure`. A file
  whose process failed before any test of its own reported (a module, export or syntax error while it
  loads) is one entry named for the file with `exitCode` in its details, and the error is read from that
  stderr; a test a failed `before` hook cancelled carries the hook's error. It passes when
  a test that passed at HEAD fails on the code before the fix, on an assertion or on an error that code
  raised, and when a file's own top-level code fails an assertion there before its tests run (a test
  file that reads a workflow and asserts a step exists, say); any other error that stops a file there
  means it did not load, and none of its tests ran. It fails when every such test passes there (the
  test does not reproduce the bug), and when the only failures there say that a module, export, file or
  script the test needs does not exist yet. A Python test file that does not load there only because a
  module that exists lacks a name it imports runs again with a stand-in for the name, added when the
  file's own import loads the module, so its tests that do not use it are judged; one whose failure comes
  from it (the stand-in's ImportError, or a traceback that holds the stand-in) fails as the name missing. A
  Python test file that does not load there only because a module does not exist yet (the fix adds it, or
  moves code into it), itself or through a test file it imports, runs again with a stand-in module whose
  every name fails as the module missing, judged the same way (a star import from it stops the file as
  the module missing). On a
  277-PR history of a private TypeScript monorepo, 14% of changed test files failed before the fix only
  that way, inside a quarter of the fixes that also had a real failure; the gate names the missing thing
  (`fails on the code before the fix only because ./mask is missing`). That case is a finding, not exit
  2: the gate ran and has a verdict on the test, the author can act on it (test the bug through code that
  exists before the fix, or declare the reason line, as for a fix that is itself a new migration), and
  exit 2, which `--soak` never masks, would turn a soak red on every such pull request.
- **Guarded runs.** Each Vitest run, node:test file and Python run starts under `gates/_local_guard.py`
  ([Test runs reach only this machine](#test-runs-reach-only-this-machine)): a credential for anywhere
  else in what it would inherit, a package.json script's `NAME=value` assignments included, is exit 2
  before it starts (`--local-env NAME` declares a secret of the job's own stack), and a connection to
  anything but this machine is refused and recorded. A changed test that failed, or a file that did not
  load, in a run that refused anything is exit 2, at the head or before the fix: a request made only
  before the fix would otherwise read as the bug showing.
- **Browser specs (`--playwright CONFIG`).** A changed JS or TS test file that a config the manifest names
  collects (`playwright test --list`) runs under that config, even when `--tests` also names it, so
  `--tests 'e2e/**'` keeps a spec's helpers at the head while the spec runs. The site under test is the
  one the config's own `webServer` starts from the working tree as the gate left it: the head in the first
  run, the code before the fix in the second. The repository provides that `webServer` (one that serves
  the working tree, not an earlier build), the job's own local stack, Docker, and its installed packages
  ([what each repository provides, and the cost](features/regression-test.md#browser-specs---playwright)).
  The gate never runs the config as it is: it writes a `.ts` wrapper beside it for each call that imports
  it, sets every `webServer`'s
  `reuseExistingServer` to false, and reports through a reporter of its own. Each run is one attempt
  (`--retries=0`) with its output in a scratch directory; `expected` is a pass, `unexpected` a failure
  with its error (`Expected` and `Received` kept), `skipped` a skip. A file that does not load stops
  Playwright collecting any file, so a failed listing is listed again one file at a time; a file that
  does not load before the fix only because something it imports is missing is that finding, as above
  (Babel's `(0 , _module.name) is not a function` included, the form a TypeScript spec in a CommonJS
  package takes).
- **Every Playwright call runs sealed** (`gates/_regression_sealed.py`). The listing and both runs run in a
  container of Playwright's own image for the project's version (`mcr.microsoft.com/playwright:v<version>-noble`;
  `--browser-image` names another), with the repository mounted at its own path and the job's own user, on
  a Docker network the gate creates `--internal` with no address on its bridge
  (`com.docker.network.bridge.inhibit_ipv4`). A container there has a route to the network's other
  containers and to nothing else (not the internet, not a cloud metadata address, and, for a container with
  no capability such as the run's, not this machine), and Docker's DNS
  answers it no outside name, so the kernel refuses every other destination whatever tries it: a browser
  of any engine (WebRTC included), the site's server, a spec, a global setup, any process they start, a
  spec's own proxy (the limit is below). The job's stack (`--stack-network NAME`, the Docker network its containers run on) is
  moved onto that network at the first run (a listing starts no site): each container leaves every
  network it was on, joins the sealed one under the same names and aliases, and is restarted so that
  nothing keeps an address from before (Supabase's API gateway caches its services' addresses); after the
  runs each is moved back and restarted, also when a run could not be judged. A container on an internal
  network publishes no port, so while the stack is sealed a relay (a container of the gate's own on an
  ordinary network, running only a forwarder to the stack, with IP forwarding off and no capability, as the
  run's container has none either) publishes its ports on this machine again, and
  the gate's own runs of the same fix on this machine still reach it (tested with node:test and Python). In the run's container each TCP port the stack publishes on this machine is forwarded from
  the same loopback address, so the site's settings for the stack work unchanged. What the network
  refused is recorded: each outside name a process looked up (Docker's DNS hands a name it does not know
  to a recorder in the run's container, set with `--dns`) and the kernel's count of IPv4 packets with no
  route there (`OutNoRoutes`: an address given as numbers). A changed spec that failed in a run whose
  network refused anything is exit 2, whatever made the request (the spec, a page's script, an in-page
  fetch, the site's server): the failure cannot be told from the refusal, and a request made only before
  the fix would otherwise read as the bug showing. So are a failed test of another file (a setup project a
  spec depends on) and an error no test owns (a `webServer` that did not start, a global setup that
  threw): the run cannot say whether the bug shows. Refused but not counted: an IPv6 address given as
  numbers (Chromium's own check of whether IPv6 reaches the internet counts there on every run), and
  whatever the stack's own containers try off the network (not their raw traffic to this machine: see
  the limit below). No Docker, a daemon that does not answer, an image that does
  not pull, or a stack that is not healthy again after a move is exit 2.
- **The seal's one limit.** The gate's containers hold no capability, but the stack's keep Docker's
  defaults, and this machine still has an interface on the sealed network (with no IPv4 address). So a
  root process in a stack container could send raw traffic to this machine itself, and what this
  machine then does with it is not tested here.
- **Production is refused before anything starts.** The sealed listing loads the config and the specs
  and starts no server, global setup or browser; from it, before each run, the gate refuses (exit 2): a
  project that runs a changed spec, or one such a project depends on, whose `baseURL` is unset or not
  loopback (localhost, a `*.localhost` name, 127.0.0.0/8, ::1); a `webServer` url that is not loopback; a
  config with no `webServer`. A preview is refused like any other address, since it serves the pull
  request's head and never the code before the fix. Before every Playwright call, the listing included,
  and for each `webServer`'s `env` and `cwd` after the listing, it refuses a credential for anywhere else
  in what the run inherits (`gates/_local_only.py`): the gate's environment, which the run's container
  inherits, a `webServer`'s `env`, and every `.env` file a framework would load (`.env`,
  `.env.<mode>`, `.env.local`, not an `.example`, `.sample`, `.template` or `.dist`) anywhere in the
  repository but `node_modules` and hidden directories, since a site started from one package of a
  monorepo loads that package's. A variable is refused when its value is a
  JWT not issued by a local stack (the Supabase CLI's local keys say `iss: supabase-demo`, a local auth
  server's tokens name its loopback address; a hosted project's keys say `iss: supabase` and name its
  `ref`); a database connection string (postgres, mysql, mongodb, redis, amqp), or a URL carrying a
  user or password, for a host that is not this machine; the address of a hosted Supabase project; a
  database's bare host or a libpq keyword connection string (`host=... password=...`) that is not this machine (libpq's `PGHOST`, `DB_HOST`; a Unix socket path is this
  machine's); or when its name has a KEY,
  SECRET, TOKEN, PASSWORD, PASSWD, PASS, PWD, CREDENTIALS, APIKEY, AUTHTOKEN, PAT or COOKIE part (the shell's own
  `PWD` aside), a part ending in PASSWORD, PASSWD, SECRET or TOKEN, or is libpq's `PGPASSFILE`,
  `PGSERVICE` or `PGSERVICEFILE`, or a WEBHOOK or HOOK part (SUPABASE_SERVICE_ROLE_KEY,
  SUPABASE_ACCESS_TOKEN, RESEND_API_KEY, VERCEL_TOKEN, DB_PASSWORD, PGPASSWORD, MYSQL_PWD,
  SLACK_WEBHOOK_URL, ACTIONS_ID_TOKEN_REQUEST_TOKEN, GITHUB_PAT, SESSION_COOKIE) and `--local-env NAME` does
  not declare it the local stack's; a value that is a webhook address (a `hooks.` host, a `/webhooks/` path,
  a deploy hook) or a token whose shape names its service (a GitHub, Slack, npm or Supabase access token, a Stripe live key or an AWS access key id) is refused under any name, and any address on loopback is local under any name. A declared name still has
  its value checked by the value rules.
  Only a changed test that could be a spec is listed at all (it imports none of Vitest, `@jest/globals` or `bun:test`, and no
  package.json script runs it with `node --test`; a file that imports another runner, such as mocha, is
  listed and then not collected), so a fix with none never starts Playwright. A test that
  only calls `test()` or `describe()` with no import could be either (a Vitest or Jest file with globals,
  or a spec that imports its `test` from a fixtures module): when no changed test imports
  `@playwright/test` and the listing cannot run (a credential in the step, no Playwright), none is taken
  for a spec and they are classified as before, with a note (a credential in the step then stops the
  unit run of a Vitest file the same way, exit 2; a Jest file is not run); a credential beside a test that
  imports `@playwright/test` is still exit 2. A refusal names the variable,
  where it was read, and the host, issuer or project, never the value.
- **Exit 2 also when** no changed test is one it can run (only Playwright specs no `--playwright` config
  collects, shell or SQL tests, or node:test files the repository does not run with `node --test`, say:
  `--playwright`, `--node-test` or the reason line is the way out), the project's Vitest or Node is not installed, a runner writes no report, or the runs
  pass `--timeout`. A fix whose only such tests are Jest or bun tests is not exit 2: they run under the
  repository's own runner, which this gate does not run yet, so nothing in the job is wrong. It passes
  qualified (`PASS (not judged: ...)`), each file an advisory finding naming its runner, and a soak in a
  Jest or bun repository stays green.
- **Shell tests are not judged**, by design. A `*.test.sh` script reports only an exit status and free
  text: a failed check and a sourced file that does not exist yet both exit 1, and a command that does
  not exist yet exits 127 only when the script stops on it. bats, the shell runner with structured
  output, types every JUnit failure `failure` and gives TAP only comment text. Either way the difference
  is the wording of a message, which this gate does not guess from.
- **What it does not see.** It cannot tell an error the old code raised from one the test's own double
  raised (a mock lacking a method the old code calls counts as a failure), and a flaky test that fails
  before the fix passes the gate. The tests and the code they run are the pull request's own, as in the
  project's CI, so it belongs in a job that holds no secrets.

## Test runs reach only this machine

`changed-code-mutation`, `coverage-not-lost` and `regression-test-fails-on-base` run the pull request's own
tests, so no test process they start may reach a production database, a production credential, a
production address or a person. Each process (Vitest, a node:test file, coverage-not-lost's `node --test`
commands, the Python test run, coverage.py around pytest or unittest, StrykerJS, mutmut and the pytest run it
falls back to) starts under
`gates/_local_guard.py`. A browser run of `regression-test-fails-on-base --playwright` is sealed by Docker
instead ([the seal](#regression-test-fails-on-base)).

- **Before it starts: no credential for anywhere else.** What the process would inherit is read with the
  rules `--playwright` uses (`gates/_local_only.py`, listed under
  [Regression test fails on base](#regression-test-fails-on-base)): the environment it gets (for a
  node:test file or command, with its package.json script's `NAME=value` assignments), every `.env` file a
  framework would load anywhere in the repository but `node_modules` and hidden directories (for
  `coverage-not-lost`, in the checkout of the side it runs too, so a committed `.env` file the pull
  request deletes is read at the merge base), and a file a node:test script's `--env-file` or
  `--env-file-if-exists` loads (for coverage-not-lost's node:test commands, one its `--args` names too). A variable
  named like a credential that `--local-env NAME` does not declare, a JWT not issued by a local stack, a
  connection string or password-bearing URL for another host, a database host that is not this machine,
  a hosted Supabase address, a webhook, or a token whose shape names its service is exit 2 before the
  process starts, naming the variable, where it was read and the host, issuer or project, never the value.
  All three gates take `--local-env NAME` (repeatable) for a secret of the job's own local stack.
- **While it runs: a connection to anything but this machine is refused.** This machine is loopback:
  127.0.0.0/8, ::1 and an IPv4 loopback address mapped into IPv6, and the names `localhost` and
  `*.localhost`, every address of which must be loopback when it is looked up. Node: a preload on
  `NODE_OPTIONS` (`--require`), which every Node process and worker thread that inherits the variable
  loads, replaces `net.Socket.prototype.connect`, which every TCP connection made through Node's `net`
  module goes through (`net`, `tls`, `http`, `https`, `http2`, `fetch`): an address that is not loopback
  is refused before the connection is made, and a name that is not localhost before it is looked up.
  Python: a `sitecustomize.py` first on `PYTHONPATH`, which every Python process that inherits the
  variable imports at start, replaces `socket.socket`'s `connect` and `connect_ex`: an IPv4 or IPv6
  address that is not loopback is refused, TCP or UDP; it then runs the `sitecustomize` it hides
  (coverage-not-lost's, then the interpreter's own). A child process a test starts inherits both
  variables, so it is guarded too. A refusal fails in the test as `ECONNREFUSED` and is written to the
  run's record, one JSON line naming where it went, in a file whose path is written into the guard
  itself: a child given an environment of its own that keeps `NODE_OPTIONS` or `PYTHONPATH` is refused
  and recorded.
- **A failure in a run that refused anything cannot be judged.** A run is one guarded process and its
  children: Vitest in one project, one node:test file, the Python test run, each `--project`'s coverage
  run at each side (for node:test, each `node --test` command), the StrykerJS run, the mutmut run. A test that failed in a run whose record holds a refusal is exit 2,
  because its failure cannot be told from the refusal: for `regression-test-fails-on-base` a failing test
  or a file that did not load, at the head or before the fix; for `coverage-not-lost` a suite that failed
  at either side; for `changed-code-mutation` a killed mutant or a failing initial run (StrykerJS and
  mutmut run many mutants in shared processes, so the record cannot say whose tests met the refusal). A
  run that refused something and passed all the same says what it refused and is judged as usual.
- **Not refused.** A Unix socket or named pipe (a path on this machine; a proxy listening on one, such as a
  cloud database's, can forward it anywhere); a process that is neither Node nor Python (curl, psql, the
  Supabase CLI, bun); a
  socket opened in native code (a database driver such as libpq under psycopg, or Prisma's query engine)
  or through Python's `_socket` module directly; a process, or a Node worker thread, started with an
  environment that drops `NODE_OPTIONS` or `PYTHONPATH`, or a Python started with `-I`, `-E` or `-S`;
  code that replaces the guarded `connect` with its own; UDP from Node's `dgram`, connected or not, and
  UDP Python sends without connecting (`sendto`); and a name looked up on its own (Node's `dns.lookup`
  and `dns.resolve`, Python's `getaddrinfo`, which `socket.create_connection` and urllib3 call before
  they connect): the query reaches the resolver, and only the connection that follows is refused. For
  those the step's environment is what keeps production out, and the first rule refuses a credential
  there. That rule reads only the files above: a credential file outside the repository (`~/.pgpass`,
  `~/.aws/credentials`, `~/.netrc`, a `.env` above the repository's root that python-dotenv's
  `find_dotenv()` walks up to, a Vite `envDir` outside it) is not read, so the job's runner must hold
  none.
- **What a test installs must already be here.** The gate installs its own tools (StrykerJS, mutmut,
  coverage.py, a coverage provider) before any guard starts. A test that installs something itself, an
  `npm ci` or a `pip install` inside a test, is refused like any other connection: give it npm's cache,
  or a directory of wheels with `PIP_NO_INDEX=1` and `PIP_FIND_LINKS`, as this repository's own `ci.yml`
  and `nightly.yml` do for its suite.

## Wired gates: pinned tools

Some checks are not worth rewriting in the standard library, and a secret scanner is the first:
gitleaks carries the rules, the allowlist grammar (`gitleaks:allow`, `.gitleaks.toml`) and the
maintenance. A gate may depend on such a binary, on these terms, all in
[`gates/_tools.py`](../gates/_tools.py):

- **One pin per tool**: a version and a sha256 per platform, read from the release's own checksum
  file where it publishes one; otherwise from the release assets themselves, with how each digest was
  checked written next to it. The pin lives in the catalog, so a consumer takes a new tool version
  the way it takes a new gate, by bumping its action pin.
- **Resolution fails closed.** A binary of that name on PATH is used only if it reports exactly the
  pinned version; otherwise the cache (`$VIBE_VERIFIER_TOOLS`, default `~/.cache/vibe-verifier/tools`);
  otherwise the pinned release asset is downloaded, verified against its sha256 before anything is
  extracted, and cached. A fetch the release host fails in passing (HTTP 429 or 5xx, a refused, reset,
  timed out or cut short connection) is tried three times in all, 2 then 4 seconds apart; any other
  status, such as 404 or 403, is an answer and fails at once, and a digest mismatch is never fetched
  again. No network, an unsupported platform, a digest mismatch or an unwritable cache is exit 2, never
  a pass, and the fetch error says how many attempts were made. `--soak` cannot mask any of it.
- **The gate owns the invocation.** Flags, scope and output parsing are the gate's, tested against the
  real binary and against a stand-in for the edges. A gate that is only that invocation is a
  [tool descriptor](#tool-descriptors) instead, and the shared runner owns the scope and the exit contract.

The first is `gitleaks`: it scans the commits since the base ref (`base..HEAD`), so a secret already
in history is a separate clean-up and never a reason to admit a new one; rules follow gitleaks'
precedence (`--config`, then the repository's `.gitleaks.toml`, then the defaults); every report is
redacted. A range with no commits passes without running the tool.

`osv-scanner` (Google's, a release binary) checks the dependency files a pull request changed
against the OSV database: Python requirements files (any `requirements*.txt` or
`requirements/*.txt`, read as requirements whatever the name), `poetry.lock`, `uv.lock`,
`Pipfile.lock`, `pdm.lock`, and npm, pnpm, yarn and Bun lockfiles. A ratchet per vulnerability, one per
alias group: a finding is a vulnerability of a package in the file at HEAD that the file did not have
for that package at the merge base, at any version. Adding a vulnerable dependency fails, and so does
a bump that brings an advisory the package did not have; a bump that fixes some advisories and keeps
others passes, because it made nothing worse (keyed by version, a pull request that closed 24 alerts
read as a finding in a consumer's history). An advisory published later against an untouched pin
never blocks unrelated work (`--all` reports everything). A file with no package in it passes. It runs `--no-resolve`: only
what the file states is read, an unpinned requirement at its lower bound, and no package index is
asked to resolve anything, so the verdict does not move with what an index serves. It needs the
network; offline, or with a file it cannot read, it is exit 2. A vulnerability judged not to apply
is listed with its reason in an `osv-scanner.toml` beside the file, the scanner's own ignore file.

`prose` runs Vale with the catalog's own rules (`gates/_prose_styles/VibeVerifier/`, a
`--no-global` config the gate writes, so a repository's `.vale.ini` plays no part) on the Markdown a
pull request changed, and keeps only alerts on lines the diff from the base adds (renames followed;
`--all` keeps every line). An em dash, or an en dash with a space on each side, blocks; a curly
quote is advisory. Vale's Markdown scoping leaves out code, HTML comments and link targets, the two dash
rules leave out table cells, all three leave out blockquotes, and the gate leaves out the generated rules block. Vale reads a
copy of each file with its in-document switches (`<!-- vale off -->` and the like) defused and MDX
comments blanked, so a document cannot turn the rules off; a binary file or a symbolic link is skipped. An opening `---` that
is not followed by YAML front matter is read as a plain rule, so one such document does not stop the run. The pull
request description, from `--body` or the `pull_request` event file, is judged advisory only, since
an edit to it does not run the gate again.

`actionlint` and `zizmor` lint and audit the workflows under `.github/workflows/`. Both judge only
the workflows the pull request added or changed since the base (`--all` judges every tracked one,
for an audit or a first subscription), because a finding in a workflow nobody touched is never this
PR's. They are not differential within a file: every finding in a touched workflow is reported,
including ones the base already had, because the fixes are one-line hardening this catalog asks
for and forgiving them permanently would invert the gate. So a repository subscribes clean: run
`--all` first and land the fixes (the three consumers were swept on 2026-09-22), and sweep again
when the tool pin moves. Both are pinned to the environment: actionlint's shellcheck and pyflakes
integrations are off (they switch themselves on wherever those tools happen to be installed), and
zizmor runs `--offline`. A finding a repository ignores the way the tool documents (`zizmor.yml`, a
`# zizmor: ignore[...]` comment) is not a finding here; zizmor's `--min-severity` and
`--min-confidence` pass through.

### Tool descriptors

A gate that only runs an outside tool on the files a pull request changed is written as data, a JSON descriptor, and
run by one shared runner, [`gates/_descriptors.py`](../gates/_descriptors.py). The catalog's are
`gates/descriptors/<gate>.json` (`actionlint`, `zizmor` and `bandit`); a repository keeps its own in `.vibe-verifier-tools/<gate>.json`.
`bin/vibe-verifier run` and `list` find them beside the Python gates, and a manifest line names one the same way. This
catalog's `feature-map` line reads a descriptor's `"gate"` as a gate surface, the way it reads a Python gate's `GATE`.

```json
{
  "gate": "actionlint",
  "description": "Fail when a workflow this pull request added or changed does not lint with actionlint ...",
  "tool": "actionlint",
  "args": ["-shellcheck=", "-pyflakes=", "-format", "{{json .}}"],
  "files": [".github/workflows/**/*.yml", ".github/workflows/**/*.yaml"],
  "output": {"parser": "json", "message": "{message} [{kind}]", "path": "filepath", "line": "line"}
}
```

- **Keys**: `gate` (its manifest name and the file's own name), `description`, `tool`, `args` (the
  judged files follow them), `files` (globs of tracked files), `output`, and optionally `exclude` (globs never judged),
  `options` and `ratchet`. Any other key, a missing one or a gate name that is not the file's is exit 2.
- **Options.** `options` maps each flag the gate takes to its help text, such as zizmor's
  `{"--min-severity": "...", "--min-confidence": "..."}`, or to a spec: `{"help", "to", "default", "choices"}`, only
  `help` required. bandit's `{"--severity": {"to": "--severity-level", "default": "medium", "choices": ["low",
  "medium", "high"], ...}}` passes `--severity-level medium` unless the line says otherwise, and a value outside the
  choices is exit 2. A flag is `--lowercase-words` and none of the runner's own or those the contract reads (`--repo`,
  `--base-ref`, `--format`, `--soak`, `--all`, `--source`, `--exclude`, `--artifacts`). Each takes one value; the
  runner passes `<to or the flag> value` to the tool before `args` (so `args` may end in `--`), only when it has a
  value; an undeclared flag on the line is exit 2.
- **The tool.** A catalog descriptor names a tool the catalog pins: a binary in `gates/_tools.py`, resolved on the
  terms above, or a Python toolchain in `tools/<tool>/` (below), run as `python -m <tool>` from its venv. A
  repository's own may instead name a command on PATH, one its job installs; one that is not there is exit 2. It names the
  tool itself by a bare command name: a path is exit 2, and a launcher such as `env` or `npx` with the tool in `args`
  is not allowed either, since the duplicate check below compares `tool` and cannot see through one (review catches it).
- **The files.** The runner passes the files the pull request added, copied, modified or renamed since the base that
  match `files` and none of `exclude`, or with `--all` every tracked one. A manifest line's `--source GLOB` replaces
  `files` and `--exclude GLOB` adds to `exclude` (both repeatable). With none, the gate passes and the tool never runs. A finding the
  tool reports on any other file is dropped, so a tool that reads the whole tree still judges only those files; an
  absolute path it reports is read relative to the repository first.
- **The exit contract.** The tool runs in the repository. Exit 0 or 1 is a report, read whatever the exit, since a
  SARIF tool often exits 0 with results; any other exit is exit 2, with the tool's last line of stderr. A report that
  cannot be read, or exit 1 with no finding in it, is exit 2, never a pass.
- **The output.** `{"parser": "sarif"}` reads SARIF 2.1.0: each result's `ruleId` and message, at its first location
  (a percent-encoded or `file:` URI read as a repository path); a result with a suppression is not a finding, and one of
  level `note` or `none` is advisory. `{"parser": "json", ...}` reads a JSON list of objects (`null` or nothing is none):
  `message` is a `str.format` template of each object's keys, a missing key reading `?`, and `path` and `line` name
  the keys that hold them. A tool whose report neither reads gets a named parser in
  [`gates/_parsers.py`](../gates/_parsers.py), one function in its `PARSERS`: `{"parser": "zizmor"}` reads zizmor's
  JSON report, each item zizmor did not mark ignored, at its primary location, with its severity and confidence;
  `{"parser": "bandit"}` reads Bandit's, each result at its line with its check, severity and confidence, and a file
  Bandit could not read is exit 2; `{"parser": "eslint"}` reads ESLint's `--format json` report, each message at its
  line under its rule, an error blocking and a warning advisory (as ESLint itself fails only on errors); a message
  with no rule is ESLint's own, `parse` for a file it could not parse (an error) and `eslint` for anything else, such
  as an unused `eslint-disable` comment. The `json` parser's optional `rule` names the key holding each finding's rule.
- **The count ratchet.** `"ratchet": "count"` ([`gates/_ratchet.py`](../gates/_ratchet.py)) runs the tool a second
  time, on the judged files as the merge base has them (a file the pull request moved at its old path, one it added not
  at all). A file blocks on a rule only when it has more findings of that rule than at the merge base, and then every
  finding of that rule in it is reported with both counts. Editing, moving or fixing code that already had a finding
  never blocks. A finding's rule is the one its parser names (SARIF's `ruleId`, zizmor's ident, Bandit's check, the
  `json` parser's `rule` key), else its message. `--all` reports every finding, with no base.
- **What stays a Python gate.** A check whose rule is more than a count of one tool's findings: `gitleaks` scans a
  commit range rather than files, and `osv-scanner` ratchets per advisory of each package, read across the dependency
  files' history.
- **No duplicates.** A descriptor may share neither its gate name nor its tool with another descriptor or a Python
  gate (a Python gate's tools are those it passes to `ensure`, `ensure_node_tool` or `ensure_python_tool`). Every
  descriptor gate in such a conflict is exit 2, the message naming both files, and `run` also refuses a repository's
  descriptor that names a Python gate. The catalog's own suite fails on a conflict among the catalog's.
- **Base-controlled**, like a repository's rule files: a descriptor the base has is judged as the base has it, even
  when the pull request edits or deletes it, and the run says so; one the pull request adds runs at once. With no base
  to resolve, the working tree's are read. Every descriptor is read on every run, for the duplicate check, so one that
  cannot be read stops every descriptor gate in that repository.

### Node toolchains

A tool that lives on npm is pinned differently from a binary: `tools/<name>/package.json` names
exact versions and `package-lock.json` carries every package's tarball integrity, so
`npm ci --ignore-scripts` into the cache (one directory per lockfile digest) reproduces the same
tree wherever it runs, without asking the registry what is current. No node or npm on PATH, or an
install that fails, is exit 2. The first is `tools/cognitive-complexity/` (eslint,
eslint-plugin-sonarjs, the TypeScript parser, typescript). The second is `tools/qae-browser/`
(playwright-mcp and the Playwright build it pins), which the QAE harness installs through
`actions/qae-browser` (`bin/vibe-verifier tool qae-browser`, then that Playwright's chromium) instead
of resolving them from the registry in the job that holds the account-level token. The qae-artifacts
gate's tests read recordings of what that build writes (`tests/fixtures/playwright-mcp/`), so a change
to its lockfile is recorded again in the same pull request
([harnesses/qae/README.md](../harnesses/qae/README.md#what-the-pinned-build-writes-recorded)). The third is
`tools/codex/` (the Codex CLI and its platform binary), which `actions/qae-codex` installs for the
QAE harness's Codex lane (`harnesses/qae/explore-codex.yml`); that lane holds no model token at all,
because the login lives on the runner (see the harness README). The fourth is
`tools/changed-code-mutation/` (StrykerJS and its Vitest runner plugin, with a stub in Vitest's
place; see [Changed-code mutation](#changed-code-mutation)). A local package a lockfile links
(`file:`), such as that stub, is copied into the cache with the lockfile and takes a new cache
directory only when its version in the lockfile changes. The fifth is `tools/coverage-not-lost/`
(`@vitest/coverage-v8` at five Vitest versions, each under the alias `coverage-v8-<version>`; see
[Coverage not lost](#coverage-not-lost)).

### Python toolchains

A tool that lives on PyPI is pinned by `tools/<name>/requirements.txt`: exact versions, and the
sha256 of every wheel the index lists for them. It installs with `pip install --require-hashes
--only-binary :all: --no-deps` into a venv in the cache, one directory per requirements digest and
interpreter version (a compiled wheel is built for one CPython), so pip takes only a listed wheel and
never builds from source. No `python3` with `venv` and `pip`, or an install that fails, is exit 2.
The first is `tools/cognitive-complexity-python/` (complexipy, which measures Python files for
`cognitive-complexity`; its `measure.py` runs under the venv's interpreter). The second is
`tools/changed-code-mutation-python/` (mutmut and everything it needs but pytest, which must be the
project's own); its venv is made from the project's interpreter (`--python`), so every compiled wheel
matches it, and the gate appends the venv's packages to that interpreter's path rather than running
the venv. The third is `tools/bandit/` (Bandit, for the `bandit` gate). The fourth is
`tools/coverage-not-lost-python/` (coverage.py, which `coverage-not-lost` appends to the project's own
interpreter's path the same way).

`bandit`, a tool descriptor (`gates/descriptors/bandit.json`, with the count ratchet), judges the Python files a
pull request changed, as a ratchet per Bandit check: a file is a
finding when it has more results of one check (`B602`, a subprocess with `shell=True`, say) than at
the merge base, or is new and has any, and every result of that check in it is listed, because
Bandit does not say which is new. `--severity` and `--confidence` (low, medium or high; default
medium) set what counts. Tests are not read, since Bandit flags every `assert`, and the repository's
Bandit config files are not read either: a line judged safe carries `# nosec <check id>` with the
reason, which Bandit honours and the review reads in the diff. A file Bandit cannot parse is exit 2.

### Ratchets

`cognitive-complexity` and `max-file-lines` judge the source files a pull request changed, against
the same files at the base: a file is a finding only when it has more functions over the
complexity limit than it had (or is new and has any), when its over-limit costs got worse, or
when it is over the line or token cap and grew on that measure since the merge base (tokens are bytes / 4). "Worse" compares the file's over-limit costs, sorted
highest first, with the merge base's at the same rank: each must be no higher. That judges the
file's costs, not named functions, because eslint does not name them: a function that grows
fails the file unless a costlier one in it dropped far enough to take the lower rank, and a file
whose highest cost rises always fails. An over-limit function may be touched, renamed, moved
within its file or improved; moved to another file, it counts as new there. What nobody touched
never blocks, and a refactor that removes one over-limit function is never undone by the count. A file the pull request moved is compared with itself at its old path (git's
rename detection), so moving a long or tangled file without changing it never blocks either. That is the lesson of a predecessor's observe stage, which reported main's own nine
findings on every pull request and could not be promoted. `--all` measures everything, for an
audit or to decide a first subscription. `cognitive-complexity` runs eslint on its own config and
an empty suppressions file, so a repository's `eslint.config.*` and `eslint-suppressions.json`
(eslint's bulk suppressions) are for its own lint and never reach the gate: a suppressed count is
not the base the ratchet compares with, and entries for rules the gate does not run would
otherwise fail every run as unused. Inline eslint comments (`eslint-disable`, `/* eslint rule: off */`)
are ignored the same way (`--no-inline-config`). Python files go to complexipy, whose `# noqa: complexipy` and
`# complexipy: ignore` comments are neutralized before measuring for the same reason. Both gates
measure JS, TS and Python files by default; `--source` narrows them. `cognitive-complexity` never
measures a test: JS and TS test files, `conftest.py`, and any file named `test_*.py`, `*_test.py`,
`test-*.py`, `*-test.py` or `*.test.py` (the Python test names `new-source-has-test` reads, one list
in `gates/_contract.py`). `max-file-lines` measures tests too. `max-file-lines --staged` judges the
index against `HEAD` instead of the branch against the merge base, so a pre-commit hook can run the
same ratchet on what is about to be committed.

### Changed-code mutation

`new-source-has-test` proves a test file exists, and a test that copies the code it covers,
asserts nothing, or matches the source as text satisfies it while that code is broken.
`changed-code-mutation` measures whether the tests notice: StrykerJS, pinned in
`tools/changed-code-mutation/`, changes the code one small edit at a time (a `>` to `>=`, a
condition to `true`, a block emptied), each edit a *mutant*, and runs the project's own tests
against it. A mutant every test still passes on survived.

```
changed-code-mutation                                       # a Vitest project at the repository root
changed-code-mutation --project apps/web --break 70 --soak
```

- **Only the changed lines.** The gate takes the non-test JS and TS source files changed since the
  base (tests, `*.d.ts`, `*.config.*`, `*.stories.*` and `node_modules` always excluded;
  `--source` and `--exclude` as in the other source-file gates) and, in each, the line ranges the
  diff added or modified at `HEAD` (`git diff -U0`; a moved file is compared with itself at its old
  path, and a deletion leaves nothing to mutate). Those ranges are Stryker's `file:start-end`
  mutate ranges, so a mutant is made only where the edited code lies wholly inside a range. Whole
  files are never mutated. Stryker refuses a range on a path its glob syntax reads as a pattern, so
  the gate escapes each `[`, `*`, `?` and `(` as a one-character class (`app/[[]id]/page.tsx`), which
  matches only that path: Next.js dynamic segments and route groups are judged like any other file.
- **The project's own Vitest.** It is resolved from `--project` the way Node resolves it, so a
  copy hoisted to the repository root counts. The gate installs nothing for the project: the job
  runs `npm ci` (or the project's equivalent) first. No Vitest, or a Vitest outside 2.x to 4.x, is
  exit 2: under Vitest 5 the pinned Stryker 10.0.0 kills no mutant at all (measured 2026-10-05:
  a test that kills 8 of 8 under Vitest 2.1.9, 3.2.7 and 4.1.10 killed none under 5.0.3), so any
  verdict there would be false. Stryker's Vitest plugin falls back to a Vitest installed beside
  it when the project's cannot be loaded, without saying why; the toolchain installs a stub there
  that throws with the reason, so the Vitest that runs is always the project's. An installed
  Vitest that does not load is exit 2: `npm ci` exits 0 when the download of an optional package
  fails, and Vite's native binding is one, so the reason then reads `Cannot find native binding`
  and the fix is to install again. Vitest's `related` filter is off, so the first run
  runs the whole suite: with it on, a test that never imports the changed file is not run at all,
  and when no test imports it Stryker writes no report.
- **Verdict.** The score is killed / (killed + survived + not covered) over the changed lines.
  Below `--break` (a whole number, default 60) the gate fails with one finding for the score and one per
  surviving mutant, at its line, naming the code it replaced, the replacement and Stryker's
  mutator. Mutants that timed out, did not compile, crashed the test runner, or carry a
  `// Stryker disable` comment are left out of the score and printed. No mutant on the changed
  lines is a pass.
- **Why 60.** It is Stryker's own default `thresholds.low`, the score below which its report marks
  a project as poor (its `break` is off by default). A changed range often holds only a handful of
  mutants, so one equivalent mutant (an edit no test could tell apart from the original) moves the
  score by 10 to 30 points, and 60 leaves room for it, while a test that copies the logic or
  asserts nothing scores near 0 (the fixture's kills 0 of 8). Raise it on the base manifest once a
  soak shows a repository's scores. A mutant no test can kill is marked in the source with
  `// Stryker disable next-line <Mutator>: <reason>`: head-controlled and visible in the diff,
  like the other tools' escape hatches.
- **Bounded, never partial.** More than `--max-files` changed source files (default 20), or a run
  longer than `--timeout` seconds (default 900), is exit 2 naming the bound, never a verdict on
  part of the change. On the timeout, and on a SIGTERM or SIGINT the gate receives (a Ctrl-C in a
  terminal), Stryker's whole process group is killed and its sandbox removed. The cost is one run of
  the whole suite plus, per mutant, the tests that cover it, or the whole suite again when no test
  loads the changed file.
- **Subscribing.** The canonical stub installs no dependencies and stops its job at 5 minutes, and it
  runs every gate in `.vibe-verifier`, so this gate is not listed there: there it would be exit 2 on
  every pull request that changes source. It goes in a manifest file of its own, such as
  `.vibe-verifier-tests`, run by a second job that runs `npm ci` (or the project's equivalent) and
  then `actions/gates` with `manifest: .vibe-verifier-tests`, under a job timeout above `--timeout`.
  This repository does it for Python in `ci.yml`: a venv with pinned pytest, then
  `changed-code-mutation --source dashboard/**/*.py --python .venv-tests/bin/python`, limited to
  `dashboard/` because its gate modules are tested by running them as scripts. Its `pytest.ini` collects
  only `tests/test_dashboard_*.py`: under mutmut's coverage tracing the whole suite ran past 900 seconds.
  The same file runs `regression-test-fails-on-base` (a pilot, with `--soak`) and `coverage-not-lost`, under the
  `python3` and unittest the job's test step uses, after a step that writes the pull request's title and
  body; `coverage-not-lost` runs only the dashboard tests there, and the whole suite once a night (see
  [Coverage not lost](#coverage-not-lost)). The runner judges that file from the base like any manifest in the repository. Not `entries:`: in
  a repository's own workflow a pull request can edit it.
- **Exit 2 also when** the suite fails at `HEAD` (Stryker cannot measure a red suite), Stryker exits
  non-zero, or Stryker matched fewer files than it was given, such as a path with brace syntax
  (`{a,b}`), which no escape makes literal. That last is read from Stryker's own
  "Found N of M file(s) to be mutated" line, because a file whose changed lines hold no mutant is
  absent from its report.
- **Python files.** A changed `.py` file (Python tests, `conftest.py` and any file named `test_*.py`,
  `*_test.py`, `test-*.py`, `*-test.py` or `*.test.py`, always excluded) goes to mutmut 3.8, pinned in `tools/changed-code-mutation-python/` (see
  [Python toolchains](#python-toolchains)), and its mutants join the same score. mutmut runs the
  project's own pytest in the project's own interpreter, `--python` (default `python3`; a relative
  path is the repository's, such as `--python .venv/bin/python`): its package is appended to the end
  of that interpreter's `sys.path`, so the project's own packages win. No pytest there, or Python
  before 3.10, is exit 2. It runs on a copy of the project's tracked files, committed as a git repository of its own (a
  test that reads git sees a checkout; git's automatic maintenance is off there, because from git 2.55 a
  commit repacks its objects read-only in the background and mutmut's second copy of `.git` then fails), under the gate's own `[tool.mutmut]` table (any the project has is replaced; it sets mutmut's
  fork-server isolation, because the default runs the suite in mutmut's own process and a child a
  test left behind then crashed it): mutmut generates a mutant per change it
  can make in every function of the changed files and runs the whole suite once to learn which tests
  reach which function; the gate places each mutant on the source line where it first differs from
  the function it copies and keeps only those on the changed lines; mutmut then runs just those,
  each against the tests that reach its function. When mutmut writes no coverage (it exits 1 both
  when the suite fails and when no test reaches a changed function), the gate runs the project's
  pytest once itself: a failing suite is exit 2, a passing one makes every mutant on the changed lines
  not covered. mutmut makes no mutant in a decorated function (unless its only decorator is a bare
  `@staticmethod` or `@classmethod`), a method of a nested class, or a line
  marked `# pragma: no mutate` (Python's escape hatch, with the reason in the comment); changed lines
  there are printed as left out and never scored. Like Stryker's `perTest` coverage, a test reaches
  a function only in its own process: code a test runs as a separate process (a CLI it calls) is not
  covered.
- **Guarded runs.** StrykerJS and mutmut (and the pytest run the gate makes when mutmut writes no
  coverage) start under `gates/_local_guard.py` ([Test runs reach only this
  machine](#test-runs-reach-only-this-machine)): a credential for anywhere else in what they would inherit
  is exit 2 before they start (`--local-env NAME` declares a secret of the job's own stack), and every
  Node and Python process they start, Stryker's and mutmut's workers included, refuses a connection to
  anything but this machine. A run that refused anything and killed a mutant, or whose initial run
  failed, is exit 2: a mutant's tests and the refusal share the run, so the kill cannot be told from it.
- **What it does not catch.** CSS and markup; behavior only an end-to-end or browser test reaches
  (the [QAE harness](../harnesses/qae/README.md) covers that); code no unit test can load; and
  equivalent mutants, which survive whatever the tests do. A flaky test can kill a mutant by
  failing for its own reasons. The gate runs the pull request's own code and tests, as the
  project's CI already does, so it belongs in a job that holds no secrets, and a test written to
  detect the mutation run could kill every mutant: that is in the diff, where the review harness
  reads it, not something this gate can see.

### Coverage not lost

`changed-code-mutation` judges the lines a pull request changed, so it never sees a pull request that
deletes or weakens the only test of code it left alone: the suite gets weaker and no changed line shows
it. `coverage-not-lost` runs the project's whole unit suite with line coverage at the merge base and at
the head and compares the two.

```
coverage-not-lost --soak                                       # Vitest at the repository root
coverage-not-lost --project packages/web --project packages/db --body vv-inputs/pr-body.md --soak
coverage-not-lost --runner unittest --args 'discover -s tests' --python .venv/bin/python --soak
coverage-not-lost --runner node-test --soak                    # the files package.json scripts run with node --test
```

- **The rule.** A finding is a source line the pull request did not change that the suite ran at the
  merge base and does not run at the head. Each line of the merge base is mapped to the head through
  the diff (`git diff -U0 -M`), so a line that only moved, in its file or with its file, is compared
  where it now is; a line the pull request changed or deleted, and every line of a file it deleted,
  never counts, and neither does a line that is not a statement at the head (node:test counts every
  line but a blank one, below). A file the head's run did
  not measure at all ran none of its lines. Test code never counts, as `regression-test-fails-on-base`
  reads it (test and spec files, the Python test names, `conftest.py`, and anything under a `test`,
  `tests`, `__tests__`, `__mocks__`, `__snapshots__` or `__fixtures__` directory, and for node:test every
  file either side runs with `node --test`), and neither do `*.d.ts`, `*.config.*`, `*.stories.*` and
  `node_modules`. Each finding is reported at its line at the head, consecutive lines as one.
- **Two runs agree.** Coverage can change from run to run (a test whose path depends on timing or on
  order), and on a 277-pull-request history of a private TypeScript monorepo single runs flagged
  different lines of the same pull request. So the gate runs each side once, and only when that pair
  finds a line runs each side again, in the same order (merge base, head, merge base, head); a line
  counts only when both pairs find it, and the lines only one pair found are printed as not reported.
- **Two checkouts.** Each side runs in a git worktree of its own (hooks off), removed afterwards, into
  which the working copy's ignored files are linked and each `node_modules` directory is mirrored entry
  by entry: an entry that is a link is copied as the same link, so a workspace package linked by a
  relative path resolves to that side's code, and every other entry links to the working copy's
  (Vite's and Vitest's caches excepted: each checkout writes its own). Both sides run with the
  dependencies the job installed for the head, and in the worktree tests that read git see a checkout.
  So a pull request that removes a dependency the merge base's tests import cannot run (exit 2, and the
  message says why): in the replay below, 2 of 23 pull requests did, each removing a package; 7 of the
  history's 277 changed the lockfile at all.
- **Vitest.** `--runner vitest` (the default) runs the project's own Vitest, `vitest run
  --passWithNoTests` in each `--project` plus `--args`, with `@vitest/coverage-v8` of exactly its
  version: the project's own when it has one, else the catalog's pin of that version, for Vitest 2.1.9,
  3.2.7, 4.0.18, 4.1.11 and 5.0.3. Any other version is exit 2 that names the provider to add to the
  project's devDependencies. The rule is exact because a provider of another version is not safe, even
  one from the same major: measured on 2026-10-15, `@vitest/coverage-v8` 3.2.7 under Vitest 3.0.0
  reported the `return` of a function no test calls as run, and a line that ran as missed, without an
  error, while 4.0.18 under Vitest 4.0.0 and 2.1.9 under 2.1.0 did not load. The gate's command line sets
  the provider, the reporter and where the report goes, so the project's coverage settings do not choose
  them, and the provider is loaded through a wrapper, registered as Vitest's custom provider, that drops
  the project's thresholds (a project below its own threshold would otherwise fail every run, for a reason
  that is not a failing test); the project's `include` and `exclude` still decide which files are
  measured. Browser-mode tests are not measured; a configuration with a browser project leaves it out
  with `--args`, such as `--args '--project unit'`. Nor is a node script a test spawns: on 2026-10-15,
  under Vitest 4.1.11 and its `@vitest/coverage-v8`, a script a test ran with
  `execFileSync("node", ["src/app.js"])` counted 0 on every statement while a module the test imported
  counted 1. The providers pinned for Vitest 2.1.9 to 4.1.11 have no subprocess support; Vitest 5.0.0
  added `coverage.autoAttachSubprocess` (v8 only, off by default, through `NODE_V8_COVERAGE`, per
  Vitest's coverage configuration docs; the pinned 5.0.3 provider sets that variable only when the option
  is on), which the gate does not turn on.
- **Python.** `--runner pytest` or `--runner unittest` runs `-m pytest` or `-m unittest`, plus `--args`, in
  each `--project` under coverage.py 7.16.2, pinned in `tools/coverage-not-lost-python/`, in the
  project's own interpreter (`--python`, default `python3`; a relative path is the repository's), which
  must import pytest (or unittest) and be Python 3.10 or later. coverage.py's package is appended to the
  end of that interpreter's path, as the mutation gate does with mutmut, and it reads the gate's own
  settings file, never the project's `.coveragerc`, `setup.cfg`, `tox.ini` or `pyproject.toml`
  sections. Each test function is recorded as the context of the lines it runs. A suite that imports a
  source file from the working copy instead of the checkout it runs in (an editable install whose
  path comes before the checkout's) is exit 2, since the gate could not tell which side's code ran.
  Every Python process the suite starts is measured too, such as a script a test runs with
  `subprocess.run([sys.executable, "app.py"])`, by coverage.py's own subprocess support: the settings
  file sets `[run] patch = subprocess`, which hands those settings to each child in
  `COVERAGE_PROCESS_CONFIG`, and `parallel`, so each process writes a data file of its own, which
  `coverage combine` merges before the report is read. A child starts coverage.py with
  `coverage.process_startup()` from a `sitecustomize.py` the gate puts on the suite's `PYTHONPATH`
  right after the guard's (which runs it; see the next bullet), because the `.pth` file coverage.py
  installs to do that is in the pinned venv, not in the project's interpreter; it then runs the
  `sitecustomize` it hides (Homebrew's Python and Ubuntu's ship one). A child records no test function, since none is on its stack, so a line only a
  child ran names none. `COVERAGE_FILE`, `COVERAGE_PROCESS_CONFIG` and `COVERAGE_PROCESS_START` are
  dropped from the suite's environment, so every process's data goes where the gate's settings say.
  The report reads only files in the checkout and in the working copy (so an editable install is still
  refused): a script a test writes to a temporary directory, runs as a child and removes cannot stop
  it. That is the settings file's `[report] include`, not `[run] include`, which turns off coverage.py's
  skipping of installed packages, so a package in a venv in the working copy (`--python
  .venv/bin/python`) would be measured and refused as the working copy's. Not measured: a child given
  an environment of its own instead of a copy of the test's, one started with `python -I`, `-E` or `-S`, and
  one of a Python the pinned coverage.py cannot load in.
- **node:test.** `--runner node-test` runs the files the repository runs with `node --test`, found the
  way `regression-test-fails-on-base` finds them (`gates/_regression_node.py`): a tracked JS or TS file
  under a `--project` that a package.json script's `node ... --test ...` command selects runs from that
  script's package with the command's options and its `NAME=value` assignments, and one a `--node-test
  GLOB` (repeatable) declares runs from the repository root. At each side the files that run the same
  way run as one command, under the Node on PATH, which must be Node 22.5 or later, the first with
  `--test-coverage-exclude` (an earlier one is exit 2): `node <the script's options> <--args>
  --enable-source-maps --test --experimental-test-coverage --test-coverage-exclude=**/node_modules/**
  --test-reporter=<the gate's> --test-reporter-destination=<a file> <the files>`, with the script's own
  coverage, reporter, isolation, sharding and watch options dropped. The exclude replaces Node 24's
  default, which also leaves out every file named like a default test file (`test-*`, `*-test.*`,
  `*_test.*`, `test.*`): on 24.21 a source helper `src/test-money.mjs` went unmeasured without it, and on
  22.23 it was measured either way. Node 22 and 24 read a `--test` path
  as a glob, so `app/[id]/page.test.ts`, a Next.js route, given as it is ran no test, and
  `app/+(shop)/page.test.ts` ran `app/shop/page.test.ts`: each path is escaped as regression-test-fails-on-base
  escapes it (each `[`, `]`, `*`, `?` and `(` as a class that holds only it, each `{` as `?`). The reporter is a module the gate
  writes, which records each test that passed or failed and Node's coverage report (the `test:coverage`
  event): every line of every file the run loaded, outside `node_modules` and Node's own modules, with
  how many times it ran. A line ran when its count is above 0. Node counts lines, not statements, so a
  comment inside code that stopped running is found with it; a blank line never counts. Node's test
  runner points `NODE_V8_COVERAGE` at a directory of its own and merges every coverage file written
  there, so a Node process a test starts is measured too, through a shell or `fork` as well (Node's
  `child_process` copies the variable into the child's environment, even into one the test gives it of
  its own), and so is a worker thread. Not measured: a child killed by a signal, which writes no
  coverage file (a child stopped with SIGTERM, on 2026-10-20), a child still running when Node reads the
  coverage files (a process writes its file when it exits), a process that is not Node, and a file no
  process loaded. `--enable-source-maps` makes Node map a file a loader compiles (`--require
  ts-node/register`, say) back to the file's own lines through the loader's source map: without it, under
  ts-node 10.9.2 on Node 22.23, every line of a `.ts` file read as run. Node maps the ranges it measured,
  not lines, so a line at the edge of code that stopped running can be found with it: a stand-in
  compiler's file lost the closing brace of the function above the one that stopped running too. Each
  `--runner` is a comparison of its own, so code that moves from a Vitest test to a node:test file is a
  loss to the Vitest line. Measured on Node 22.23 (macOS and Debian) and 24.21 (Debian); the releases from
  22.5 to 22.22 are accepted but were not run here. ubuntu-latest, where the catalog's CI runs, has 22.23.
- **Guarded runs.** Every run of the suite, at either side, starts under `gates/_local_guard.py`
  ([Test runs reach only this machine](#test-runs-reach-only-this-machine)): a credential for anywhere
  else in what it would inherit is exit 2 before it starts (`--local-env NAME` declares a secret of the
  job's own stack), and every Node and Python process of the suite refuses a connection to anything but
  this machine. A suite that fails in a run that refused anything is exit 2 naming its first failure
  and what was refused. One that passed says what it refused and is compared as usual, so code that
  ran because a connection was refused (an error branch) counts as run. For node:test, each command at a
  side is a run of its own, and the environment of every command of a `--project` (with its script's
  assignments and the files an `--env-file` option of the script or of `--args` loads) is checked before
  the first of them starts, so a credential in any of a project's scripts stops that project before its
  first test at that side. Projects and sides run in turn, as with the other runners, so one checked later
  can be refused after an earlier one's tests ran; none of those had the credential.
- **What ran it.** A Python finding names the test functions that ran the line at the merge base (none
  for a line only a child process ran). A Vitest or node:test finding says whether the test files the
  pull request deleted, changed or moved ran it there,
  from one more run at the merge base of just those files, and lists them; a pull request that touched
  no test file says the code that reached the line changed. More such files than `--max-files`
  (default 20) are not run again, and the findings stand without the sentence. `--max-files` bounds that
  run only: the size of a pull request never refuses a verdict, because in the history above the three
  pull requests that lost coverage changed 14, 61 and 105 files.
- **The commits it came in with.** When a line was lost, the gate also prints the commits between the merge
  base and the head, on the first-parent line (a merged pull request is one commit there, its number in its
  subject), up to 20: run on main with `--base-ref` set to an earlier main commit, such as the last
  nightly's, that names the pull requests the loss came in with.
- **An intended loss.** `--body FILE` is the pull request body, a file the workflow writes before the
  gate, as `ticket-coverage` reads it (in GitHub Actions, from `github.event.pull_request.body`; add
  `edited` to the workflow's `pull_request` types so a reason added later runs the job again). A line
  `coverage-lost: <reason>` in it, or a list item that starts so, marks the loss as intended: every
  finding is printed with the reason as advisory and the gate passes. The line is the pull request's
  own, head-controlled and visible where the review reads it, like the other tools' escape hatches. A
  `--body` that cannot be read is exit 2.
- **Bounded.** `--timeout` seconds (default 900) for every run together; past it the run's whole process
  group is killed and the gate cannot run. The cost is one run of the suite at each side, two more when
  the first pair found a line, and for Vitest and node:test one partial run when there is a finding. Measured on
  2026-10-15 by replaying 23 pull requests of the private monorepo above in a Linux arm64 container
  (a web package of about 18,000 lines that its suite runs): 82 seconds median (51 to 171) when nothing
  was lost, 169 to 255 seconds when the first pair found a line, on top of the job's own install.
- **Replayed.** Of those 23, the three a hand check had found weakening a test were each flagged at the
  lines the hand check named; of the 20 others, one was flagged (a deduplication branch the changed code
  no longer reached), one had two lines found by the first pair and dismissed by the second, 2 could not
  run (above) and 16 passed.
- **Exit 2 also when** the suite fails at either side (its failing tests are printed), no test ran at
  either side, a `--project` is outside the repository or not a directory, the project has no Vitest,
  `node` is missing, the `node` on PATH is before Node 22.5 (`--runner node-test`), the interpreter has no
  pytest, or Vitest or `node --test` wrote no coverage report.
- **Subscribing.** As with `changed-code-mutation`, in a manifest of its own, such as
  `.vibe-verifier-tests`, run by a job that installs the project's dependencies and writes the body file
  first, under a job timeout above `--timeout`, in a job that holds no secrets: the gate runs the pull
  request's own tests. Start with `--soak`, which prints every finding as a warning; once its record is
  clean (each finding a real weakening, or a pull request that says why), remove `--soak` on the base
  manifest so the gate blocks. This repository runs it two ways. Per pull request,
  `.vibe-verifier-tests` runs it on the dashboard tests (`-p 'test_dashboard_*.py'`, `--timeout 300`;
  under half a minute a side), blocking since its soak there ended with no false alarm in 22 pull requests in
  a row (#302 to #323). Once a night, report-only, `nightly.yml` runs it on main on the whole suite (`--soak
  --runner unittest --args 'discover -s tests'`), with `--base-ref` the main commit the last successful
  nightly ran on, so the gate scripts and `bin/vibe-verifier` the tests run as child processes are
  measured too. A night that could not run is not counted, so its range is judged again; until a run
  succeeds, the base is the commit before the one that added the workflow. A `workflow_dispatch` runs it
  on demand, and with `base` compares from that commit; the next night then starts from its head, so a
  `base` newer than the last nightly's steps past the commits in between, for a range whose suite can no
  longer run. A loss is a warning on that night's run, and its log names the commits merged since. The
  gate's line is the workflow's own `entries:`, which the runner never judges from a base, so a change to
  it applies from the next run. The job holds no credential in a step that runs tests: its read-only token
  goes only to the step that looks up the last nightly. The suite runs guarded ([Test runs reach only this
  machine](#test-runs-reach-only-this-machine)), which refuses the tests' own downloads, so a step before
  the gate fills npm's cache (an `npm ci` of each test fixture), the catalog's tool cache (every pinned
  node toolchain and binary) and a directory of the wheels of every requirements file the tests and tools
  install, which the gate step points pip at (`PIP_NO_INDEX=1`, `PIP_FIND_LINKS`); `ci.yml` does the same
  for its per-pull-request gates, where the suite step has already filled the rest. On the whole suite each side took 784 to 1,030
  seconds on ubuntu-latest and ran about 11,500 lines, 4,690 of them in `gates/` (pull request #220's
  three runs; the fastest took 784 to 847 seconds a side), against 982 seconds for both sides when only
  the test process was measured. Much of the 300 to 540 seconds each side gained is starting coverage.py
  in each of the about 3,000 Python processes the suite starts: 85 ms more each, 98 against 13 for the
  process alone, measured on 2026-10-16 in a `python:3.12-bookworm` container, about 260 seconds at that
  container's speed. And until the step above filled the tool cache, the second pair ran every time here:
  the first side installed the catalog's tools into the runner's empty tool cache, so the install lines of
  `gates/_tools.py` ran only at the base, the first pair found them (14 lines), and the second, with the
  cache full, dismissed them, so a whole-suite run took 54 to 66 minutes. With the caches filled first
  (16 and 32 seconds), the first pair finds no such line: two dispatched runs of the guarded suite on
  2026-10-20, at two heads of the change that added the guard, took 715 and 727, then 957 and 995, seconds
  a side (11,767 lines at the base; 12,130 and 12,136 at those heads), the guard refused nothing at either
  side, and the jobs took 24 and 33 minutes. It stays nightly, with `--timeout` 4800 and a job limit of 90
  minutes, room for the second pair on a night that finds a line.
- **What it does not catch.** Browser and end-to-end tests: only the unit suite the runner starts is
  measured, so a loss only a Playwright test would show passes (the [QAE harness](../harnesses/qae/README.md)
  re-walks features in a browser). A line that still runs but that no test asserts on any more: a test
  that keeps calling the code and drops its `expect` passes (`changed-code-mutation` on the lines the
  pull request changes, and the review, see that). And a line that stops running because code before it
  changed, such as a branch the tests no longer reach, is a finding too: it is what happened, and the
  pull request body says why.

### Repository rules

Agents copy whatever pattern the nearest code shows, so a repository's established patterns belong
in rules a gate runs, each failing with a message that says what to do instead; prose (a
`CLAUDE.md` section, a review prompt) is for judgment calls. `repo-rules` runs
[ast-grep](https://ast-grep.github.io/) rules, written in YAML for TypeScript, TSX, JavaScript,
Python or any other language ast-grep parses, with ast-grep pinned in `gates/_tools.py`:

```
repo-rules                                    # the repository's .vibe-verifier-rules/
repo-rules --pack example                     # plus a catalog pack, rules/example/
repo-rules --rules lint/rules --pack example --soak
```

- `--rules DIR` (repeatable) is a rule directory of the repository; with none given,
  `.vibe-verifier-rules/` when the base or the head has it. `--pack NAME` (repeatable) is a pack of
  this catalog, read from the pinned revision; [`rules/`](../rules/README.md) says what belongs in
  one. A run with no rules at all, an unknown pack, or a `--rules` directory with no rule files is
  exit 2.
- A rule directory holds rule files (`*.yml`, `*.yaml`, at any depth) and, under `tests/`, their
  ast-grep rule tests, each written as a block mapping (one `key: value` per line; the gate reads them
  with ast-grep's YAML grammar, and a document whose `id` it cannot read is exit 2):

  ```yaml
  # .vibe-verifier-rules/no-console-log.yml
  id: no-console-log
  language: TypeScript
  message: Use `log.info` from src/log instead of console.log.
  note: The logger tags each line with the request id.
  rule:
    pattern: console.log($$$ARGS)
  ```

  ```yaml
  # .vibe-verifier-rules/tests/no-console-log-test.yml
  id: no-console-log
  valid:
    - log.info("ready")
  invalid:
    - console.log("ready")
  ```

- **Every rule proves itself.** A rule with no `message`, with no rule test holding at least one
  `valid` and one `invalid` case, or whose tests fail is exit 2 naming the rule, never a pass, and
  `--soak` does not mask it. Snapshot tests are skipped: the test proves the rule fires and stays
  quiet, not where its label lands.
- **Ratchet, by count per rule and file**, the way ESLint's bulk suppressions work. A file
  violates a rule only when it has more of that rule's findings at HEAD than at the merge base under
  the same rules, so editing, restyling, re-indenting or moving a violation within its file never
  blocks; a file the pull request moved is compared with itself at its old path, and only files the
  pull request changed are scanned. The trade-off is accepted: fixing one violation and adding
  another of the same rule in the same file nets zero and passes. When a count rises, the gate
  reports that rule's findings on lines the pull request added or changed (from the diff), with the
  count before and after; when none of them is on such a line (the change was elsewhere, such as
  removing the `try` a rule looks for), it reports all of that rule's findings in the file and says
  so. `--all` reports every finding in every tracked file, for an audit or a first subscription.
- **Severity.** A finding blocks unless its rule says `severity: warning`, `info` or `hint`; those
  are printed as advisory (a warning annotation on GitHub) and never fail the gate, under `--all`
  too. An unset severity blocks, although ast-grep itself reads it as `hint` and plain `sg scan`
  does not fail on it: a rule is advisory only when it says so. Severity is part of the rule file,
  so it is base-controlled: a pull request that downgrades a rule is still judged at the base's
  severity.
- **Base-controlled.** A rule file the base has is judged as the base has it, at its base path: a
  pull request that edits, weakens, deletes, moves or renames a rule is still judged by it, the run
  says so, and the change applies from the next pull request. A rule file the pull request adds
  applies at once, to what the pull request adds (it runs over the merge base too, so code already
  there does not count). A pack comes from the pinned catalog. An absolute `--rules` path is a
  directory outside the repository, such as one an organization's [wrapper](#wrappers) writes its
  own rules to; it is read as it is, since a pull request of the target cannot edit it.
- **A rule sees only its language's extensions.** ast-grep picks a file's language by extension, so
  a `language: Tsx` rule covers `.tsx` files only, never `.ts`, and finds nothing there without a
  word. A rule meant for both is written once per language, or its directory maps more extensions to
  its language with an `sgconfig.yml` at the directory's root, of which the gate reads one key,
  `languageGlobs`, in ast-grep's own format:

  ```yaml
  # .vibe-verifier-rules/sgconfig.yml
  languageGlobs:
    tsx: ['*.ts']
  ```

  Each rule directory and pack runs as an ast-grep project of its own, its rule tests included, so a
  mapping applies to its own directory's rules and to no one else's: once `*.ts` is tsx there, that
  directory's `language: TypeScript` rules no longer see `.ts` files, while a TypeScript rule in
  another directory or pack still does. Two directories can therefore map one extension differently
  without either being picked over the other. The mapping is base-controlled: the base's
  `sgconfig.yml` applies even when the branch edits or removes it, and one the branch adds applies
  once it merges, because a mapping can narrow what rules see. An `sgconfig.yml` the gate cannot
  read, or a language ast-grep does not know, is exit 2. Since the projects are separate, a rule id
  may appear in only one directory of a run (exit 2 naming both), and a rule's tests count only from
  its own directory's `tests/`.
- Each finding prints `path:line`, the rule id, the message and, when the rule has one, its note.
- Of a rule directory's `sgconfig.yml` only `languageGlobs` is read; the gate writes the rest of each
  project itself. Shared utility rules go in each rule's `utils:`, and `utilDirs` and custom
  languages are not available. A line can opt out with ast-grep's `// ast-grep-ignore: <rule-id>` comment,
  head-controlled and visible in the diff like the other tools' escape hatches. ast-grep's report of
  an unused suppression is off: a repository that also runs ast-grep for its own rules suppresses
  rules this gate never loads.
- ast-grep's releases publish no checksum file and no attestation, so its pin is the sha256 GitHub
  recorded for each release asset, matched against a download of each before it was written down.
- **The rules block is generated, never hand-synced.** `bin/vibe-verifier rules-doc --repo DIR
  --manifest FILE [--write PATH]` reads the manifest's `repo-rules` lines (their `--pack` and
  `--rules` arguments; the rest change no rule), reads those packs and rule directories as the
  working tree has them, and renders one Markdown block: every rule ast-grep runs (one whose severity
  is `off` never runs and is left out), sorted by id, each with whether it blocks or is advisory
  (severity, as above), its language with the globs its directory's `sgconfig.yml` maps to that
  language (`with`) and to another one (`without`: a file such a glob matches is parsed as that
  other language, so this rule never sees it), its
  `files` and `ignores` globs, and its message. The block opens and closes with fixed comment lines that say it is generated and to edit the rule files
  instead. Without `--write` it is printed; with it, the block in PATH is replaced, or appended when
  PATH has none. The rule files are read with the gate's own reader, so `rules-doc` refuses (exit 2)
  what the gate refuses: a rule without a message or without a `valid` and an `invalid` case, a
  document whose `id` cannot be read. It does not run the rule tests; the gate does. The
  [agent skills](../skills/README.md) read this block before editing and regenerate it after
  changing a rule.

  ```
  repo-rules --pack example --doc AGENTS.md
  ```

  `--doc PATH` (repeatable, a path in the repository) makes the gate render the same block, for the
  rule files at HEAD and the `repo-rules` lines of the manifest the run read at HEAD, and report a
  finding, naming the command that regenerates it, when PATH lacks the block or holds a different
  one. Blank lines do not count: the block is written with a blank line after its first marker and
  before its last so Markdown formatters such as Prettier leave it alone, and one a formatter
  reflowed anyway, or one whose characters it backslash-escaped (Prettier writes `_x` as `\_x`), is
  still current; any changed text is not. The runner tells every gate which manifest that is, in `$VIBE_VERIFIER_MANIFEST`; the gate's
  own arguments are the base's line on a pull request, and are what it renders from only when it runs
  alone or the head manifest has no `repo-rules` line. HEAD and not the base: the block describes what
  the branch will merge, so the pull request that changes a rule, or the packs and directories the
  manifest enables, regenerates the block with it, while the code is still judged by the rules and
  the line the base has. A missing or stale block is a finding
  like any other: it blocks, and under `--soak` it is reported only, because the gate ran and the
  signal is real; a rule file at HEAD that cannot be read is exit 2, which `--soak` never masks. Two
  consequences of the rest of this contract: the pull request that adds `--doc` to the manifest is
  judged by the base's line, which lacks it, so it adds the block in the same change and the check
  bites from the next pull request; and a catalog pin bump that changes a subscribed pack's rules
  leaves the block stale, so its pull request needs the block regenerated, which `apply-down` (pin
  lines only) does not do.

### Universal checks

A rule of the form "every X goes through Y" was once graded by a lint the pull request itself wrote,
as a list of the forms its ticket happened to name; calls in other forms survived. `universal-checks`
reads the rule's definition from outside the pull request: the repository's `ci/universal-checks.md`
(`--rules PATH` names another) as the merge base of the base ref and HEAD has it.

```
# ci/universal-checks.md
Universal checks:
- `\.(?:route|waitForResponse|waitForRequest)\s*\(` in `e2e/*.spec.ts` conforms to `apiPath\(`
- `(?<!function )\bapiPath\(` in `e2e/helpers.ts` conforms to `^`
```

- **One rule per bullet** under a `Universal checks:` heading (up to three `#`, bold, any case,
  optional colon); a wrapped bullet joins the one above it. Every match of the population regex in a
  tracked file the glob selects is a member. A member ending in a call, or followed by one, is graded
  on the call argument its match ends in: for a call-shape population the first argument (the matcher,
  not the handler body), and a population that consumes leading arguments
  (`\.on\(\s*"response"\s*,`) grades the next one. Any other member is graded on the rest of its
  line. It conforms when that text matches the conforms regex, whose alternatives are the exemptions.
- **Write the population as every place the rule governs**, by the shape of the code that does the
  governed thing (for a rule about an API, every method of it that can do that thing), never by the
  wrong forms someone happened to mention. A rule that a helper stays in use lists its calls in the
  files that must call it and conforms to `^`: if the calls go, the population is empty and the rule
  fails.
- Regexes are Python `re` with MULTILINE. The glob is `fnmatch` over the repository-relative path, so
  `*` also crosses `/`, as in the rule files this grammar was ported from. Comments in the `//` and
  `/* */` forms are blanked first, so a match inside one is not a member, and string, template and
  regex literals are skipped when finding an argument; a comment in another language's form still
  counts.
- **Judged from the merge base.** A pull request that edits, weakens or deletes a rule is still judged
  by the rule as the merge base has it. When the head's copy of the file differs (or the base has
  none), it is graded too, so a rule a pull request adds is proven before it merges, and a malformed
  copy cannot merge and then break every later pull request. A rule that lands on the default branch
  after a pull request branched reaches that pull request when it updates from the base.
- **Fails closed.** Exit 1 for each member that does not conform, at its line. Exit 2, which `--soak`
  never masks, when no copy of the file exists at the merge base or the head; when a copy parses to no
  rule, holds a malformed rule or a heading with none under it, or has a backticked bullet outside a
  section (a note between bullets ends the section above it); when a regex does not compile; when a
  glob matches no tracked file; and when a population matches nothing. An empty population is a typo
  or a rule whose code is gone, never a pass. To retire a rule, remove its line first and merge, then
  delete the code it governed; to rename what it governs, widen the rule to accept both names, then
  rename, then narrow it.
- It sees text, not meaning: whether the author named every code shape of the API is the author's
  reading, and a rule pairing two things (an import with its use) needs a test of its own.

## Feature map

`feature-map` keeps a [feature map](feature-map.md) (one Markdown file per user-facing feature under
`docs/features/`) true against the code at the head. A pure gate: it reads the tracked files, and
the base only when the head has no map.

```
feature-map --surface route src/routes.ts '^\s*path: "([^"]+)"'
feature-map --dir docs/features --surface page 'content/**/*.md'
```

- `--surface KIND GLOB REGEX` (repeatable): the code's surfaces of one kind are every match of the
  one capture group of REGEX (`^` and `$` per line) in every tracked file GLOB matches; with no
  REGEX, each matched path is one. A feature owns a surface by listing `` - KIND: `value` `` under
  its Surfaces.
- A finding is a surface no feature lists, a listing the code no longer declares (or of a kind no
  `--surface` declares), a `- source:` glob matching no tracked file (or a feature with none), a
  Verify anchor that does not resolve (the `acceptance-verdict` anchor forms, resolved the same way),
  and a malformed bullet or missing section. The whole map is judged on every run, so a repository
  subscribes clean.
- With no `--surface`, anchors and globs are checked and the pass is qualified
  `completeness not checked`, with an advisory finding saying why.
- Exit 2 when a `--surface` is malformed, matches no tracked file or finds no surface.
- A head with no feature file is judged by what the base says of it, from the commits alone
  ([the cases](feature-map.md#a-head-with-no-map)). No merge base of the base and the head has a
  feature file and the base has some: the branch predates the map, which landed on the base after
  the branch left it, so the gate passes without checking anything and says so (an advisory finding
  naming the base to take, and the pass qualified `not checked: the branch predates the feature map`);
  the map is checked once the branch takes the base. Every other missing map is exit 2, as it always
  was, so `--soak` never hides it: a merge base has feature files (the pull request removed the map,
  and the message says so), no base resolves, the base the environment names is not in the checkout,
  the base and the head share no merge base (a shallow clone), or the base has no map either. A pull
  request that brings the first map has one at its head and is judged on it.

## Harnesses

A harness is a parameterised workflow that produces the declared inputs a wired gate grades. The
first is the QAE harness in [`harnesses/qae/`](../harnesses/qae/README.md): an explore job whose
model drives a real browser and writes step logs, screenshots and a verdict (one job, or several in
parallel that each walk a share of a large pull request's criteria); a verify job
that feeds those, merged, to `acceptance-verdict` and keeps one review comment on the pull request saying
whether QA passed, needs changes, was not required, or could not run. The consumer owns `runs-on`, the
design references and role sign-ins its site step supplies, how its site is started (or
which reachable preview it uses, and on the Codex lane the cookies the browser starts with when that
preview is behind Vercel SSO) and the action pins; the harness owns the prompt, the grammar and
the rules.

Both QAE gates read the run's evidence through `--artifacts`, and the contract judges none of it when
the checkout supplied any (`planted` in `gates/_contract.py`, run by `run_gate` before the gate's own
check): a path the branch tracks at, under or on the way to that directory, or a symbolic link in it,
the directory itself included, is one finding each and nothing else is judged
([evidence the pull request supplies](../harnesses/qae/README.md#evidence-the-pull-request-supplies)). Saved
files judged outside any repository (no `.git` at `--repo` or above it) track nothing, and a `.git`
Git cannot read there is exit 2: what it tracks is unknown.
The `proof-audit` gate holds its `--grades` directory to the same rule, with the same finding, before it reads
any grade ([grades the pull request supplies](../harnesses/proof-audit/README.md#grades-the-pull-request-supplies)).

The harness's second gate, `qae-artifacts`, is the adjudicator: it reads the run's artifact
directory (`--artifacts`) and refuses on structural facts, never on the model's prose: a step
(of a criterion, or of a re-walked feature under `qae/features/`) without its screenshot, a console error outside `--allow-console` (an `[ERROR]` line, or
an uncaught exception or unhandled rejection, which playwright-mcp writes with no level tag: the
error's stack over several lines, which the allowlist is matched against whole), a missing session or network
record, a request to the site under test that answered 400 or worse or failed (one the page
cancelled itself, `net::ERR_ABORTED`, is not judged when the run also holds that request, same
method and URL or the same route with other UUID or number path segments, answered below 400 somewhere, in a network record or among the answers in the
harness's page record, static requests included, and is a finding when it does not) outside
`--allow-request`, and a step the explorer retried after an environment error whose retry does not count
(`gates/_retry.py`: the very next step, the same calls with the same arguments, once, and the step's own record
showing a 5xx, a failed connection or websocket on a URL none of the pull request's changed paths, `--changed-files`,
names, or Vercel's deployment protection). A retry that counts excuses those errors by status and URL, a request only
when the run also shows it answered below 400, as for a cancelled one. A 400 or 422 to the step the explorer marked
as its invalid-input probe is excused only on `gates/_probe.py`'s evidence: the step's last action, or a read after
it, logged Chromium's console line for it, the only such answer of the step, to a write, with no script run and no
uncaught exception; and the whole-page snapshot a call of the step wrote right before that action and the last one after
the answer show the same URL, 90% of the page's elements and the controls the step used (same refs, roles and names), and
new text beside them; no other step's answer of that status and URL is in the run. With a site declared, Chromium's `Failed to load resource` console line for
another host is skipped like that host's request, and so is an error only pages outside the site
logged (a hosted page a link opened), unless it is about a URL of the site (for an exception, a
script in its stack). The page is read from
the harness's record, `console-pages.jsonl`, which `actions/qae-browser/console-pages.js` writes
through playwright-mcp's `--init-page`: a console line names the resource, never the page. Every
other console error is still judged, and so is every error of a run without that record. The site is `--site <URL>`, or `--site-file <FILE>`: the URL the explore job
declared, written by the verify job, where a missing or malformed file is exit 2. A network call that
saved its result to a file is read from that file, and one the evidence does not hold is a finding. The file may list
further URLs after the site's, other origins the site is served from (its API on another host), and
requests and resource errors on those are judged as the site's are. The consumer
declares only what is environmental. A pull request declares an expected refusal in a criterion's
own line, `expected-refusal: <status> <path-or-URL>`, read from `--criteria`, where the status is a
handled refusal (400, 401, 403, 404, 409 or 422): it excuses exactly that status at exactly that URL
for that run, and nothing else; `{id}` in the target stands for one path segment the run mints. With `--widths N[,N...]` (opt-in) each criterion's step screenshots
must include one of each width, read from the PNG header; the explore job tells the explorer the same
widths, from the same manifest line as the base has it, in `qae-inputs/widths`, and the line's
`--allow-console` and `--allow-request` patterns in `qae-inputs/environmental`, so the explorer never
fails a criterion on what the gate does not judge. With `--ticket FILE`
the ticket's criteria (`qae/TCn.md` logs) are held to the same rules, their `expected-refusal:`
declarations count, and a pull request that declares `- None:` is still judged when its ticket lists
criteria. A ticket criterion the body proves with a `ticket-proof:` line is not walked, so it has no log here. With `--features DIR --changed-files FILE` (the acceptance-verdict line's selection options),
a numbered Verify step of a feature the re-walk selected declares an expected refusal the same way,
on its own line in the pull request's copy of the file ([feature map](feature-map.md#expected-refusals-in-a-re-walk)).

The second harness is the review harness in [`harnesses/review/`](../harnesses/review/README.md).
Its wired gate, `review-receipt`, reads three declared files: the newest
`review-receipt: <sha> -- <mode> -- run <id>` line of the receipt comment the workflow itself posted
([comment rules](comments.md)) for the pull request's head (with none for that head, its newest receipt, so the finding names the head that
one was for), the pull request's head SHA, and the count of unresolved review threads. The newest
receipt overall is not the input because a review of an older head can finish, and post, after
the current head's. It passes only when a receipt
names this exact head and, when `--threads` is wired, no thread is unresolved. The receipt is
deterministic text from a workflow step the model cannot reach, which is the exact-head receipt
contract: a review that did not complete leaves no receipt and is red, and a push after the review
is a change nobody reviewed. The one exception is a run whose execution log structurally proves
the reviewer subscription hit a rate or usage limit: the job passes with a warning (which limit,
and when it resets in UTC, when the reviewer reported them) and posts a
receipt whose mode is `limited`. The gate accepts it for its exact head like any other mode, still
requires zero unresolved threads when `--threads` is wired, and the scope step never uses it as
the delta anchor, so the next real review covers what it let through. An invalid or missing
token, a crash, a timeout or the turn cap stays red.

## Not built yet

SARIF output, preset bundles (`extends`), a pre-commit hook index, and the LLM review as a wired
gate.
