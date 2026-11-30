# Architecture

Vibe Verifier is a verification layer for pull requests, especially repositories where humans and software agents both author changes.

Its central design rule is simple:

> Evidence producers may be probabilistic. Merge adjudication is deterministic.

A linter, static analyzer, reviewer model, browser explorer, or external workflow can produce evidence. A gate decides whether that evidence satisfies an explicit contract for the current revision.

## System invariants

The architecture is organized around seven invariants:

1. **Verification runs have revision context.** Review receipts explicitly name a head SHA. QAE uses the workflow checkout and same-run artifacts; its comment and deployed application have the [binding limits](threat-model.md#revision-binding-limits) described below.
2. **Cannot verify is not pass.** A gate that cannot establish a verdict returns exit `2` and fails the aggregate run.
3. **The subject cannot silently weaken its own judge.** When a consumer manifest exists on the base branch, the current pull request is judged using the union of base and head subscriptions, line by line: every base line runs with the base branch's arguments, and only a line the head adds beyond the base's runs as written. The same holds for a repository's own `repo-rules` rule files: a rule on the base branch judges the pull request as the base has it, and for its standing `universal-checks` rules, read at the merge base. Ticket requirements and deferred owners are read at the merge base by `ticket-coverage`; matched plan files are graded at HEAD so a plan change cannot add an ungraded requirement. A feature map's files select a QAE re-walk the same way: a feature the base has selects by its Surfaces as the base has them. And a [suite scope](suite-scope.md) inert list, which lets a pull request skip a slow suite, is read on the default branch, never from the pull request.
4. **Model prose is not a merge credential.** Review and QAE harnesses turn model work into declared inputs that deterministic gates validate.
5. **Evidence ownership is explicit.** Workflow-owned values such as the current head, review receipt, application URL, and artifact location are separated from model-authored content.
6. **Supply-chain changes are explicit.** Consumer workflows pin catalog actions by full commit SHA and catalog tooling inventories and propagates stale pins.
7. **Observability does not become control.** The dashboard exposes read-only operations and no merge, retry, cancel, publish, or repository-write controls; the operator supplies its local credentials.

## Layers

```mermaid
flowchart TD
    SOURCE["Pull request + Git history"]
    POLICY["Verification policy"]
    GATES["Deterministic gates"]
    REVIEWER["AI reviewer"]
    BROWSER["AI browser explorer"]
    RECEIPT["Review receipt + thread state"]
    ARTIFACTS["Acceptance artifacts"]
    ADJUDICATORS["Deterministic adjudicators"]
    STATUS["Required GitHub check"]
    OBSERVE["Read-only observability"]

    SOURCE --> GATES
    POLICY --> GATES
    SOURCE --> REVIEWER
    SOURCE --> BROWSER
    REVIEWER --> RECEIPT
    BROWSER --> ARTIFACTS
    RECEIPT --> ADJUDICATORS
    ARTIFACTS --> ADJUDICATORS
    GATES --> STATUS
    ADJUDICATORS --> STATUS
    STATUS --> OBSERVE
```

### 1. Deterministic gate runner

A pure gate reads the working tree and Git history and nothing else. Every gate accepts the common contract defined in [`GATE-CONTRACT.md`](GATE-CONTRACT.md):

- `--repo PATH`
- `--base-ref REF`
- `--format text|github|json`
- `--soak`

The gate exits:

- `0`: pass,
- `1`: violations found,
- `2`: could not run or could not establish a trustworthy verdict.

The aggregate runner preserves that distinction: any exit `2` wins over exit `1`, and a missing or empty manifest is not treated as a successful verification run.

### 2. Base-controlled policy

The consumer's `.vibe-verifier` file declares its gate subscriptions and arguments.

On a pull request, if the base branch already contains a manifest, the runner uses the union of base and head lines. Every base line runs with the base branch's arguments, first; a gate may have several lines (one `coverage-not-lost` line per test suite), each with its own arguments; and only a head line beyond the base's runs as written ([the matching](GATE-CONTRACT.md#subscribing-the-manifest)).

That creates an observe-then-enforce lifecycle:

1. add a gate with `--soak`,
2. observe findings while it does not block on violations,
3. remove `--soak` in a later pull request,
4. that promotion pull request is still judged using the base's soaked version,
5. subsequent pull requests use the promoted blocking policy.

The mechanism limits self-weakening through the manifest. It does not by itself make a consumer-owned GitHub workflow immutable; organization wrappers and native GitHub rulesets address that stronger boundary.

### 3. Revision-bound AI review

The review harness splits model work from merge adjudication.

The review job:

- checks out the pull-request revision (the template uses GitHub's default PR merge checkout),
- pins review instruction files such as `CLAUDE.md` and `.claude/**` to the base branch,
- computes whether the model needs a full review, delta review, or no-change receipt refresh,
- runs the reviewer with restricted read/comment capabilities, on a second account when the first does not complete a review,
- posts a workflow-owned receipt for the exact head after the review completes, or a `limited` receipt with a warning when every configured reviewer account proves a rate or usage limit; the warning names each account's limit and reset time when the reviewer reported them.

The verify job converts repository state into declared files: event head SHA, the newest bot-authored receipt for that head (a review of an older head can finish last), and unresolved-thread count from the first 100 review threads. The `review-receipt` gate decides the verdict.

A model can write findings. It cannot manufacture the workflow step that proves the review completed for the current head.

See [`harnesses/review/README.md`](../harnesses/review/README.md).

### 4. Browser acceptance verification

The QAE harness applies the same split to functional behavior.

The pull-request body declares acceptance criteria. Criteria alone no longer define requirement coverage: `ticket-coverage` traces plan requirement IDs to their own criteria or explicit not-checked entries, then linked ticket IDs to HEAD proof or a section that already accepted ownership at the merge base. It shares the Markdown parser with `actions/ticket`, needs no model or network, and checks proof paths/text rather than whether evidence demonstrates the requirement's meaning. A workflow-owned site step declares the application URL. The explorer then uses a browser to exercise each criterion and records:

- step-by-step observations (once per role a criterion names, and a comparison step for each design reference it names),
- screenshots (at each viewport width the repository declares, when it declares any),
- console/network evidence,
- one verdict line per criterion with an evidence anchor.

Before any of that, a criteria job on any runner reads the PR body and changed paths, and the verify job reads them again with the same code: a PR that declares `- None: <why>`, or lists no criteria and changes only CI configuration or unrendered documentation, needs no browser check, so the explore job never starts and nothing is built or explored and the browser gates are skipped. A subscribed `ticket-coverage` line runs through `actions/criteria` before that decision, even on a carried walk; the criteria job therefore checks out full history. Nor does one whose last walk passed and that changed since only in such files, with its body not edited since: its verdict is carried, read from GitHub's records of that run ([a walk that still holds](../harnesses/qae/README.md#a-walk-that-still-holds)). The verify job supplies the current PR body, the workflow-declared site URL, and the same run's artifacts, the explorer's verdict file among them, to deterministic gates, then keeps one review comment on the PR: passed, passed on an earlier head (a carried walk), changes needed, not required, or could not run. No pull request comment is read for the verdict; the gates check verdict syntax, resolving anchors, screenshots for recorded steps, and recorded browser errors. A consumer can let a large pull request's criteria be split across explorers that run in parallel; the verify job then merges their evidence and their verdict files. Request checks use the declared site URL as a string prefix.

QAE has no review-style SHA receipt: its verdict is a file in the run's own evidence, so it belongs to that run and no other (a carried walk names the earlier run whose verdict it keeps, and walks nothing), and the PR body is fetched separately by each job. The default checkout tests GitHub's pull-request merge revision; a deployed preview is whatever the consumer site step resolves. The consumer must make that URL correspond to the intended revision and require the explorer's successful completion as well as verification. The explore job is skipped when there is no criterion, which GitHub counts as satisfied, so the verify job's check, `Acceptance criteria` (`qae-verify` in a copy made before the [check names](check-names.md)), must be required with it; it fails when the criteria job did not finish. The gate does not prove that a resolving anchor demonstrates a criterion's meaning or that the browser visited the intended site. See [revision-binding limits](threat-model.md#revision-binding-limits).

The explorer can be wrong. The architecture prevents an unsupported sentence such as "everything passed" from becoming the merge credential on its own.

See [`harnesses/qae/README.md`](../harnesses/qae/README.md).

The same verify job runs the [proof audit](../harnesses/proof-audit/README.md), which asks the question `ticket-coverage` leaves open: do the tests prove each requirement a linked section defines, as worded? A planning step in the criteria job reads the requirement IDs at the merge base, and, given the consumer's plan store, cuts the whole wording of each plan a `[plan:<id>]` marker names into IDs of its own (less what the body's `Split off:` lines give to another pull request or plan, listed as SPLIT); grade jobs on the Codex runner give a model the requirement list, the sections the body links (an item the plan gives to one is graded, never excluded) and the checkout, never the body or its `[proof:]` map, and keep its JSON grades (PROVEN with quoted assertions, EXCLUDED to an owner that took the item, UNPROVEN); the `proof-audit` gate then checks every quote and title against the repository and every exclusion's `[takes:]` at the merge base, and fails on any UNPROVEN. A grade job that fails, a usage limit included, leaves its error in its grade file, and the gate cannot run. A body with no `Ticket:` line and no stored plan audits nothing; the gate fails it when it claims `[req:]` IDs anyway, or when it changes a path the consumer's `require-ticket` globs list and gives no `No ticket: <why>` line. Whether an assertion exercises a case stays the model's judgment.

### 5. Repository and organization governance

A direct consumer copies a small workflow stub and pins the Vibe Verifier action by full commit SHA.

For organization-level control, a wrapper repository can own the required workflows and per-repository gate lists. A GitHub organization ruleset requires the wrapper's pinned workflows on target repositories.

In that shape:

- the target repository carries no `.vibe-verifier` policy file,
- the target pull request cannot edit the required workflow,
- the wrapper writes the target's gate list into the workflow it supplies,
- the wrapper itself pins the Vibe Verifier catalog by commit SHA,
- organization rulesets pin the wrapper workflow by commit SHA.

`bin/vibe-verifier consumers --wrapper ...` inventories both pin levels and policy drift. `apply-down --wrapper ...` moves them through explicit update plans. On a schedule, `actions/pin-bump` opens the wrapper's catalog bump and the wrapper's own job moves its ruleset pins.

See [Wrappers](GATE-CONTRACT.md#wrappers).

### 6. Pin propagation

Consumers run released catalog code by commit, not by a floating branch or tag.

`bin/vibe-verifier consumers` reports stale or drifted subscriptions. `bin/vibe-verifier apply-down` computes the exact pin changes it would make and prints a digest. No write occurs until the same plan is rerun with `--confirm <digest>`.

When confirmed, it opens pull requests that change the planned workflow pin lines. With `--wrapper`, the plan can also include direct updates to organization ruleset pins after the wrapper revision is on its default branch. By hand it never merges them. The consumer's own CI run checks whether the new catalog revision works there.

[`actions/pin-bump`](../actions/pin-bump/README.md) runs the same plan on a schedule (`apply-down --auto`) from each owner's own CI repository, with that owner's own app token: it confirms its own digest when the owner's runner lane is quiet, when the oldest release commit waiting has been old enough to pin for six hours, or on demand, pinning only a catalog commit at least `min-age-hours` old (24 by default), and holds a bump that would move a tool version for the sweep a person does first. On each run it first squash-merges the bumps already open whose diff is pin lines only and whose checks all passed on a head that is not behind its base (`gates/_pin_merge.py`).

### 7. Read-only observability

The optional dashboard reads GitHub state and local telemetry through read-only operations. Its HTTP server accepts `GET` only and exposes no mutation controls; the local `gh` login can have broader permissions, so credential scope remains the operator's responsibility. On a Linux host, the [host kit](dashboard-host.md) replaces that login with an hour-long GitHub App token that a root timer mints for read permissions, narrowed to the configured repositories, or to the whole installation when the dashboard's `repositories` is `all`.

It can show:

- current-head pull-request checks,
- Actions jobs and recent outcomes,
- configured reviewer/explorer/verifier activity,
- runner lanes and shared-host capacity,
- numeric model usage and provider quota windows.

Missing or inaccessible data stays unavailable rather than becoming zero or success. Stale and partial samples can retain numeric values, with their status and source timestamps visible.

See [`dashboard.md`](dashboard.md).

### 8. Self-hosted runner lanes (optional)

Where a consumer's jobs run is its own `runs-on:` choice, and no gate depends on it. For an owner who runs them on a machine of their own, [`lanes/`](../lanes/README.md) is a kit that provisions disposable-container lanes on an Ubuntu host: a scale-set listener keeps a GitHub runner scale set per kind of job and starts one systemd slot per job GitHub assigns, and the slot runs one Sysbox container that takes that job and exits. A job reaches neither the host's Docker socket nor its private networks, and nothing it wrote survives into the next job.

The kit is infrastructure, not a verification layer: it changes nothing about what a gate decides. It also holds no owner's values. A machine has two checkouts, the engine (a clone of this catalog, fetched anonymously) and the values (the owner's private repository, whose `hosts/<host>.yml` names the machine's lanes, GitHub Apps and repositories, fetched with a read-only deploy key), and a root timer keeps both on their `main` and converges the machine when the kit (the tree of `lanes/`) or its values changed. The same kit can install the [dashboard host kit](dashboard-host.md) on that machine, fed by a lane's telemetry.

See [`lanes/README.md`](../lanes/README.md).

### 9. Pull request sync (optional)

[`actions/pull-sync`](../actions/pull-sync/README.md) brings open pull requests up to date with the default branch after it moves. It is the one part of the catalog that writes to a pull request's branch, and it is not a verification layer: it decides nothing about a merge. It asks GitHub to merge the default branch into the head, with the head it judged, and GitHub refuses when that head has moved.

An update is a new head, so every per-head verdict is established again for it: the gates and the consumer's tests run, the review harness reviews the files the update touched (or refreshes its receipt when it touched none of the pull request's), and the QAE harness explores again, unless every file the update brought is one no browser can see, in which case the last passing walk is carried. The sync bounds that cost instead of hiding it: it updates a pull request only when no check on it is running and nothing changed in the last half hour (except where the default branch merges only up-to-date heads: there checks running on a head that is behind are replaced at once, since they can never be the ones it merges on), takes ready pull requests first and the others about once a day, and keeps a cap on how many of its own updates may be in flight in a repository (a head someone pushed does not count against it). It never resolves a conflict; the `sync-conflict` label hands that pull request to its owner.

### 10. Affected-test selection (optional)

[`actions/affected-tests`](../actions/affected-tests/README.md) lists the test files a pull request's changes can affect, from a static import graph of the head plus every test that reads files, starts a process or uses a database, and the consumer's own test job runs that list. It is not a verification layer and issues no verdict: the tests still pass or fail the job. It errs toward running more: anything it cannot see into (a lockfile, a tsconfig, a test runner's config, a dependency change, no readable base, a push to main) means every test runs, and its report mode names any test a full run failed that it would have left out, so a repository can measure it before trusting it.

### 11. Against main (optional)

[`actions/against-main`](../actions/against-main/README.md) tests each open pull request merged with the default branch's new head, after every push to it, with the repository's own quick checks. It is a report, not a verification layer: it writes nothing to a pull request (no push, comment, label, status or check on its head), and the merge it tests exists only on the runner. A pull request whose head moved since the list, that already has the new main, or that conflicts with it is skipped; its own CI or pull sync owns those.

## Layer boundary

The gates work without the dashboard and the lanes kit. Code under `gates/`, `harnesses/`, `actions/` and `bin/` never imports or loads code from `dashboard/` (layer 7) or `lanes/` (layer 8), so a repository can use the gates, harnesses and actions with neither directory present. The dependency points one way: the dashboard may read gates (`dashboard/merge_grant.py` loads `gates/_merge_grant.py`, so the badge and the merge guard give one answer), and the reverse is not allowed. Code both sides need lives in `gates/`.

The catalog's own `repo-rules` line enforces the boundary with the rules in [`.vibe-verifier-rules/`](../.vibe-verifier-rules/). One rule each for Python, JavaScript and the YAML of actions and harnesses flags a Python import of a `dashboard` or `lanes` module or a string that names either as a path or module, a JavaScript string that reaches either directory as a relative path (`../../dashboard/...`), and a step's `run`, `uses`, `main`, `pre` or `post` value that names a path in either directory, a catalog reference such as `Greenbauer/vibe-verifier/lanes/...@<sha>` included. The dashboard's own launchers, `bin/vibe-dashboard`, `bin/vibe-dashboard-host` and `bin/vibe-dashboard-follow`, are part of the dashboard layer and are exempt. The rules see `bin/vibe-verifier` because their `sgconfig.yml` maps that name to Python. ast-grep matches those globs against a file's name, so a new script in `bin/` without an extension needs its name added there.

## Evidence ownership

A recurring pattern is that the workflow declares the values that determine what is being judged, while the model supplies observations about that subject.

| Value | Owner |
|---|---|
| Pull-request head SHA | Git/GitHub workflow |
| Base revision and policy | Git history / runner |
| Review receipt | Workflow step after successful review, a scoped no-change refresh, or a proven rate limit (`limited`) |
| Review findings | Model |
| Unresolved thread count | GitHub state captured by workflow |
| Acceptance criteria | Pull-request body, plus its ticket's: by default the spec sections its `Ticket:` lines link, read at the base commit (`actions/ticket`), or a consumer's own step for a spec kept elsewhere (read once, before any model runs) |
| Requirement coverage and deferral ownership | Plan requirement IDs at HEAD for plan checks; linked requirements and `[takes:]` owners at the merge base for PR checks (`ticket-coverage`) |
| Application URL under test | Consumer workflow |
| Design reference images, and their digests | Consumer workflow (site step), declared by the workflow before the explorer runs |
| Browser observations/screenshots | Model/browser harness |
| Acceptance verdict validity | Deterministic gates |
| Which requirements a pull request owes proof for | `Ticket:` links and the plan at the merge base, and a stored plan the consumer's plan store returns for a `[plan:<id>]` marker, less the body's `Split off:` lines, read by the proof audit's planning step before any model runs and again by its gate |
| Requirement proof grades | Model (proof audit), every quote and exclusion checked by the `proof-audit` gate |
| Aggregate CI status | Gate runner / GitHub job |

This ownership split is the core security boundary of the system.

## Extension model

A new check goes in the cheapest tier that can express it: an ast-grep rule (`repo-rules`), then a tool descriptor (a JSON file naming an outside tool, the files it judges and how its report reads, run by the one shared runner in `gates/_descriptors.py`, which owns the file filter and the exit contract), then a Python gate. A repository's own rules and descriptors live in the repository and are judged from the base; no two gates may share a name or a tool. See [Tool descriptors](GATE-CONTRACT.md#tool-descriptors).

A new pure Python gate belongs in `gates/` when it can make a deterministic decision from the repository and Git history and needs more than one tool run: Git history, a running application, or logic across commits. A wired gate may additionally consume caller-declared files, but the gate itself still does not need to operate GitHub or hold service credentials.

A gate enters the catalog only after tests prove that it:

- fires on a known-bad input,
- stays silent on a known-good input,
- exits `2` when a trustworthy verdict cannot be produced.

See [Adding a gate](GATE-CONTRACT.md#adding-a-gate).

## Non-goals

Vibe Verifier is not intended to replace a project's normal build, unit/integration tests, formatter, linter, SAST platform, dependency scanner, or human review process. It provides a common verification contract around those signals and the agent-driven signals that conventional CI often treats as prose.

It also does not claim that deterministic evidence proves software is bug-free. It establishes that the configured gate contracts pass on the supplied inputs. Review SHA checks, workflow run context, and consumer-selected application revisions provide different levels of provenance; the [threat model](threat-model.md) records their limits.
