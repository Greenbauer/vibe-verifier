# Vibe Verifier

**Verification infrastructure for AI-generated pull requests.**

Agents and tools produce evidence. Deterministic gates decide whether that evidence satisfies the configured merge checks.

Vibe Verifier combines diff-aware repository gates, revision-bound AI code review, browser-driven acceptance verification, multi-repository governance, and read-only CI observability. Model output is evidence, never authority: workflows and deterministic gates own the final pass/fail signal.

## Verification model

```mermaid
flowchart TD
    PR["Pull request / workflow revision"]
    DG["Deterministic gates"]
    REVIEW["AI code review"]
    QAE["Browser acceptance explorer"]
    FINDINGS["Findings + exit status"]
    RECEIPT["Workflow-issued review receipt + thread state"]
    ARTIFACTS["Step logs + screenshots + verdict anchors"]
    VERIFY["Deterministic verification"]
    MERGE["GitHub merge gate"]

    PR --> DG
    PR --> REVIEW
    PR --> QAE
    DG --> FINDINGS --> VERIFY
    REVIEW --> RECEIPT --> VERIFY
    QAE --> ARTIFACTS --> VERIFY
    VERIFY --> MERGE
```

The important boundary is between **producing evidence** and **deciding whether that evidence is sufficient**. AI can inspect code and exercise a running application, but it does not directly issue the merge verdict.

See [Architecture](docs/architecture.md) and [Threat model](docs/threat-model.md).

## What it establishes

| Layer | What it verifies |
|---|---|
| **Deterministic gates** | Structural, security, workflow, test-presence, test-strength, and complexity invariants, and the repository's own declared code patterns, on the pull request diff |
| **Revision-bound AI review** | A receipt matches the event head commit and the supplied unresolved-thread count is zero |
| **Acceptance verification** | Each criterion has a PASS with a resolving anchor; recorded browser artifacts satisfy structural checks for the workflow-declared application |
| **Governance** | Base-manifest arguments resist self-weakening; organization wrappers can protect the required workflow itself |
| **Observability** | Current PR checks, bot activity, runner capacity, and optional numeric model usage are visible without exposing dashboard write controls |

### Trust properties

Vibe Verifier is designed for repositories where the thing writing code may also be capable of editing tests, workflows, review instructions, and configuration.

| Failure mode | Vibe Verifier behavior |
|---|---|
| AI review fails or the provider is unavailable | No new receipt is issued; the review job fails |
| The reviewer's subscription is rate-limited | A second account (`CLAUDE_CODE_OAUTH_TOKEN_FALLBACK`) reviews instead; when every configured account is limited, the job passes with a warning (which limit, and when it resets, when the reviewer reported them) and posts a `limited` receipt for that head only; the next real review covers what it let through |
| A new commit is pushed after review | The previous receipt is stale; the new head must be verified |
| A PR removes a gate, adds `--soak`, or raises its threshold | The current PR is still judged using the base branch's version of that gate |
| A gate cannot determine a verdict | Exit `2`; never reported as a clean pass |
| Browser QAE claims a criterion passed without evidence | The deterministic verifier rejects missing or unresolved evidence anchors |
| The explorer tries to choose which deployed site was judged | The workflow declares the URL used to scope request checks; direct-consumer workflows still need protection |
| A new gate needs observation before enforcement | `--soak` reports violations without blocking, but still fails if the gate itself cannot run |

The full rules are in the [gate contract](docs/GATE-CONTRACT.md).

## Capabilities

| Capability | Included |
|---|:---:|
| Diff-aware local and CI gates | ✓ |
| Fail-closed `pass / violation / cannot-run` contract | ✓ |
| Base-controlled verification policy | ✓ |
| Observe-before-enforce rollout | ✓ |
| AI pull-request review | ✓ |
| Exact-head review receipts | ✓ |
| Unresolved review threads can block | ✓ |
| Browser-driven acceptance exploration | ✓ |
| Screenshot and step-log evidence | ✓ |
| Deterministic validation of AI-produced evidence | ✓ |
| Model-graded requirement proof, every quote checked | ✓ |
| Organization wrapper workflows | ✓ |
| Ruleset-based cross-repository enforcement | ✓ |
| Commit-SHA pin inventory and propagation | ✓ |
| Local read-only verification dashboard | ✓ |
| Numeric model-usage and runner-capacity telemetry | Optional |
| Disposable-container self-hosted runner lanes | Optional |
| Open pull requests kept up to date after a merge | Optional |
| Pull requests run only the tests their changes can affect | Optional |
| A slow suite skipped, and its statuses posted, for a diff it cannot see | Optional |

## Get started

The deterministic gates need Git and Python 3. Some gates download tools on first use; automatic downloads support macOS (Intel or Apple silicon) and Linux x86-64. The complexity, mutation and coverage gates use Node.js 24 and npm for JavaScript and TypeScript files, and Python 3 with `venv` and `pip` for Python files; the mutation and coverage gates also run the project's own Vitest, pytest or unittest, and the coverage gate its node:test files under the project's own Node (22.5 or later), so install the project's dependencies before them.

### 1. Declare the verification policy

Create `.vibe-verifier` at the root of the project, one gate per line:

```text
gitleaks
no-duplicate-package-json-keys
new-source-has-test
max-file-lines --max 500
```

Each line is both a subscription and that gate's configuration. Add `--soak` while introducing a gate if you want findings reported before they block merging.

These four gates are a good first set: they need no project dependencies installed (`gitleaks` downloads its own tool on first use). Add more from the [gate list](#deterministic-verification-gates) once the first run is clean.

### 2. Run it locally

Check out and commit the branch you want to verify. The gates use Git history, so uncommitted edits are not fully checked and the branch you plan to merge into must be available locally.

Clone Vibe Verifier separately and run it against the project:

```bash
git clone https://github.com/Greenbauer/vibe-verifier.git
cd vibe-verifier
bin/vibe-verifier run \
  --repo "/path/to/your/project" \
  --manifest "/path/to/your/project/.vibe-verifier" \
  --base-ref main
```

Results distinguish gates that **passed**, **found violations**, and **could not run**. A run that verified nothing does not look like a pass.

### 3. Make it a GitHub merge gate

Copy [`consumer/vibe-verifier.yml`](consumer/vibe-verifier.yml) to the consumer repository as `.github/workflows/vibe-verifier.yml`. Replace the all-zero placeholder on its last line with the full commit SHA from `git rev-parse HEAD` in the Vibe Verifier clone.

From the consumer repository, with the Vibe Verifier clone at `/path/to/vibe-verifier`:

```bash
sha=$(git -C /path/to/vibe-verifier rev-parse HEAD)
sed -i.bak "s/0\{40\}/$sha/" .github/workflows/vibe-verifier.yml
rm .github/workflows/vibe-verifier.yml.bak
```

Commit the workflow and `.vibe-verifier` together, then make `Gates` a required check when it should block merging. The check shows as `Standards / Gates`; a stub copied before the catalog adopted its [check names](docs/check-names.md) names it `vibe-verifier-ok`. Every check the catalog's workflows and harnesses add is named by that standard: a stage as the workflow, what the check proves as the job.

For organization-level enforcement without a mutable workflow in each consumer repository, use [wrapper workflows](docs/GATE-CONTRACT.md#wrappers).

## Deterministic verification gates

Each gate is a command-line program that reads a working tree and its Git history. Pure gates need no secrets, network, or service account, so the same gate can run on a laptop, in a pre-push hook, or on a CI runner.

| Gate | What it catches |
|---|---|
| `gitleaks` | Secrets added in a pull request's commits |
| `new-source-has-test` | New source files without a matching test filename or an import from a test (Python: also a test that runs the script by name) |
| `regression-test-fails-on-base` | A fix pull request (title type `fix`) none of whose new or changed tests fails on the code before the fix, under the project's own Vitest, node:test (`node --test`, run the way the repository runs it), pytest or unittest, or Playwright (`--playwright`: against the site its config's `webServer` starts, in a sealed Docker network that reaches the job's own stack, never production or a preview; the seal's one limit is in the [rules](docs/GATE-CONTRACT.md#regression-test-fails-on-base)); a fix with no test needs a `regression-test: none -- <reason>` line in its body ([rules](docs/GATE-CONTRACT.md#regression-test-fails-on-base)); each unit test run refuses a credential for anywhere else and a connection off this machine ([what is refused](docs/GATE-CONTRACT.md#test-runs-reach-only-this-machine)) |
| `changed-code-mutation` | Changed lines the project's own tests do not notice being broken: [StrykerJS](https://stryker-mutator.io/) (JS, TS) or [mutmut](https://github.com/boxed/mutmut) (Python) mutates only the lines a pull request added or modified, and the gate fails below a mutation score; each run refuses a credential for anywhere else and a connection off this machine ([what is refused](docs/GATE-CONTRACT.md#test-runs-reach-only-this-machine)) |
| `coverage-not-lost` | Lines a pull request did not change that the project's unit suite ran at the merge base and no longer runs at the head, such as code whose only test was deleted or weakened: the whole suite runs with line coverage at both sides (Vitest with `@vitest/coverage-v8`, node:test files with Node's own coverage on Node 22.5 or later, or pytest and unittest with [coverage.py](https://coverage.readthedocs.io/)), and a line counts only when two runs at each side agree; each run refuses a credential for anywhere else and a connection off this machine ([what is refused](docs/GATE-CONTRACT.md#test-runs-reach-only-this-machine)) |
| `actionlint` | Errors in changed GitHub Actions workflows |
| `zizmor` | Security risks in changed workflows, such as unpinned actions and excessive permissions |
| `bandit` | New [Bandit](https://bandit.readthedocs.io/) security results in changed Python files, such as a shell command built from input or an unsafe YAML load |
| `osv-scanner` | Known-vulnerable versions a pull request adds to a dependency file (Python requirements and lockfiles, npm, pnpm, yarn and Bun lockfiles), from the [OSV](https://osv.dev/) database |
| `cognitive-complexity` | New files with functions over the complexity limit, or changed files with more of them or with one that got worse |
| `max-file-lines` | New files over the line or token limit (500 lines, 5000 tokens, a token being 4 bytes), or existing files over one that grew on it; each finding says how to split the file. `--staged` runs it on a commit's staged files, as a pre-commit check |
| `repo-rules` | New findings of the repository's own [ast-grep](https://ast-grep.github.io/) rules and of catalog [rule packs](rules/README.md), each with a message saying what to write instead |
| `prose` | An em dash, or an en dash used as an aside, on a Markdown line a pull request adds, by a pinned [Vale](https://vale.sh/) with the catalog's rules; a curly quote, and the same punctuation in the pull request description, are reported without blocking |
| `universal-checks` | A place in the code that breaks one of the repository's standing rules, `ci/universal-checks.md`: every match of a rule's population (every call shape of an API, say) must conform to it, and a rule whose population matches nothing fails closed. The rules are read at the merge base, so a pull request cannot weaken its own ([format](docs/GATE-CONTRACT.md#universal-checks)) |
| `ticket-coverage` | Plan requirements without IDs or criteria, and linked ticket IDs without HEAD proof or a deferral accepted at the merge base ([subscription and grammar](docs/features/ticket-coverage.md)) |
| `proof-audit` | A requirement a linked ticket section, or a plan the pull request names in a plan store (its whole wording, less what a `Split off:` line gives to another owner), defines that the tests do not prove as worded: a model grades each ID cold (it never sees the body or its proof map), and the gate fails any UNPROVEN and any quoted assertion or test title that is not in the repository; with no `Ticket:` line it fails a body that claims `[req:]` IDs, and, given `require-ticket` globs, a change to a listed path whose body gives no `No ticket: <why>` ([harness](harnesses/proof-audit/README.md)) |
| `ui-audit` | A layout or copy defect the QAE explorer's browser measured on the site: controls in one row that do not line up, bordered controls touching each other or their container's edge, a spinner off its button's middle, a badge's count or check off its circle's middle, a pill's label above or below its middle, a number broken across lines, a wall of text, a raw value such as `in_review`, text cut off, text printed over the text beside it, text too faint to read against what is behind it in light or dark mode, a short label in a pill or button on two lines, a table that scrolls sideways beside room for it or by a few pixels, page bands on uneven gutters, text wrapped a word or two a line on a phone beside empty width, a page that scrolls sideways, a column squeezed to a word a line beside one three times as wide, a field too small for the free text it asks for or the value it holds, an icon or spinner off its button's middle, two buttons in one dialog or form whose names match or differ only by added words, a modal that Escape or a click on its backdrop leaves open ([rules](docs/features/ui-audit.md)); only a finding on copy the pull request adds blocks; the same audit runs from a shell before a push |
| `email-audit` | The same layout audit on the HTML emails a repository sends, which no explorer opens: the repository renders each email to an `.html` file with sample data, and the gate measures every file offline at 375 and 1280 pixels (a description wrapped a word a line beside an empty row, text cut off, text too faint, and every other rule); only a finding on copy the pull request adds blocks ([opt in](docs/features/email-audit.md)) |
| `copy-audit` | A sentence or label the QAE explorer's pages showed that is not plain English (not answer-first, too long, a hard word, a system term), as a model graded it cold: the gate checks every failing grade's quote is in what the page showed, and only copy the pull request adds blocks; failing copy the base already had is listed for a cleanup ([harness](harnesses/copy-audit/README.md)) |
| `first-use-walk` | A pull request whose site a person new to it could not use: a QAE session given only the task the body's `## First-use task` states got stuck, could not retrace its way back to where it started, or tripped (two controls it could not tell apart, an error that did not say why, an Undo of its own change that failed); the gate holds its verdict to its steps and its browser's session log ([harness](harnesses/first-use/README.md)) |
| `feature-map` | A [feature map](docs/feature-map.md) out of step with the code: a surface (route, page, command) no feature owns, a listed surface the code no longer declares, a source glob matching nothing, or a test anchor that does not resolve |
| `no-duplicate-package-json-keys` | Duplicate keys or invalid JSON in `package.json` |
| `build-tools-in-devdependencies` | Known development packages listed as runtime dependencies |
| `branch-name-length` | Branch names longer than the configured limit |

`actionlint`, `zizmor` and `bandit` are tool descriptors, each a JSON file naming the tool, the files it judges and how its report reads (SARIF or a named parser, ESLint's among them), run by one shared runner that owns the file filter and the exit contract. A repository can keep its own in `.vibe-verifier-tools/`, judged from the base, and no two gates may run the same tool ([format](docs/GATE-CONTRACT.md#tool-descriptors)).

`repo-rules` is how a repository writes its established patterns down as executable rules instead of prose: add `.vibe-verifier-rules/` with a rule and its test, then subscribe with a `repo-rules` line ([setup](docs/GATE-CONTRACT.md#repository-rules)). The prose follows the rules, not the other way round: `bin/vibe-verifier rules-doc` writes a generated block listing every rule with its message into a file such as `AGENTS.md`, and `repo-rules --doc AGENTS.md` fails a pull request whose block no longer matches the rule files. Two [agent skills](skills/README.md), installed once per person as a Claude Code plugin from this repository, build on it: `follow-repo-rules` (read the block, run the gates before pushing, fix findings the way each message says) and `encode-a-lesson` (turn a mistake that happened twice into a type, a rule, a helper or a runtime check).

`new-source-has-test`, `cognitive-complexity`, `max-file-lines` and `changed-code-mutation` cover JavaScript, TypeScript and Python by default. `new-source-has-test`, `cognitive-complexity` and `changed-code-mutation` read one list of Python test names: a Python test is a file named `test_*.py`, `*_test.py`, `test-*.py`, `*-test.py` or `*.test.py`, and the last two never measure or mutate one. `new-source-has-test` looks for a matching test filename or an import. It does not run tests or measure coverage, so a test that copies the code it covers or asserts nothing satisfies it. `regression-test-fails-on-base`, meant to replace it for test presence, runs a fix's new and changed tests on the code before the fix and asks that one fails there. `changed-code-mutation` runs the tests: it changes the changed lines one small edit at a time and reports each edit no test failed on. It runs the project's own Vitest 2.x to 4.x or pytest, needs the project's dependencies installed first, and does not see CSS, behavior only an end-to-end test reaches, or edits no test could tell apart from the original ([limits](docs/GATE-CONTRACT.md#changed-code-mutation)). `coverage-not-lost` also runs the project's own tests, the whole unit suite at the merge base and at the head, and catches a pull request that drops the only test of code it left alone; it does not see browser tests, or a line a test still runs but no longer asserts on ([limits](docs/GATE-CONTRACT.md#coverage-not-lost)). Keep the project's existing build, test, lint, and security suites.

See the [gate contract](docs/GATE-CONTRACT.md) for options, comparison branches, exit codes, GitHub setup, wired-gate inputs, and extension rules.

## Agent verification harnesses

### Revision-bound AI review

The [review harness](harnesses/review/README.md) asks a model to review a pull request against the consumer repository's own rules, but the model does not create the trusted success signal.

The workflow:

1. pins review instructions to the base branch,
2. scopes the review to the current pull-request revision,
3. runs the reviewer with read/comment tools,
4. issues a workflow-owned receipt only after the review completes, and
5. lets a deterministic gate verify that the receipt matches the current head and that required threads are resolved.

A push after review makes the old receipt stale. The harness selects a full review, delta review, or no-change receipt refresh from the changed files. A provider failure, model error, or interrupted review issues no new receipt and fails the review job. When the first account does not complete a review, a second account (`CLAUDE_CODE_OAUTH_TOKEN_FALLBACK`, optional) runs it. The one exception is a proven rate or usage limit on every configured account: the job passes with a warning that names each account's limit and its reset time in UTC when the reviewer reported them, and posts a `limited` receipt, which counts for that exact head but is never used as the starting point for the next review.

### Proof audit

The [proof audit](harnesses/proof-audit/README.md) asks whether the tests prove each requirement a pull request's ticket defines, as worded: a linked section's `[req: ID]` items, and every item and paragraph of a plan it names in a plan store. A model on the Codex CLI is given the requirement list, the sections the body links (an item the plan gives to one is graded, never excluded) and the repository's tree, never the body or its `[proof:]` map, and grades every ID PROVEN (each case the wording names, with the test and the assertion lines that prove it, quoted with their line numbers), EXCLUDED (the plan line that gives it to an owner that took it) or UNPROVEN (what is missing); a stored plan's requirement that a `Split off:` line of the body gives to another pull request or plan is SPLIT, and not graded. The `proof-audit` gate checks every quote against the repository and fails on any UNPROVEN, a fabricated quote included; a usage limit or any other failed grading run is could-not-run. It runs in the QAE verify job, so its required check carries the verdict, and `bin/vibe-verifier proof-audit` runs the same prompt, schema and gate before a push.

### Browser acceptance verification

The [QAE harness](harnesses/qae/README.md) turns pull-request acceptance criteria into browser evidence against a running application. Criteria it cannot check (a heading that is not exactly `## Acceptance criteria`, a comparison with main or production, and, when the workflow names its roles, an `[as: ...]` role the preview has no login for) fail before any browser starts; the [`write-acceptance-criteria`](skills/write-acceptance-criteria/SKILL.md) agent skill says how to write them, check them before pushing, and re-run after an edit.

```mermaid
flowchart LR
    AC["PR acceptance criteria"] --> EXPLORE["AI browser explorer"]
    EXPLORE --> APP["Workflow-declared app / preview"]
    APP --> EVIDENCE["Step logs + screenshots + verdict anchors"]
    EVIDENCE --> GATE["Deterministic acceptance gate"]
    GATE --> RESULT["PASS / FAIL / CANNOT RUN"]
```

The explorer can navigate and observe. The verifier independently checks that every criterion has a PASS with at least one resolving evidence anchor in the working tree or run artifacts. It checks screenshots for recorded steps, a navigation and network record, and recorded console/request failures outside configured exceptions, including a criterion's declared expected 401/403 refusal. These checks establish evidence shape, not whether the observations prove the criterion's meaning.

With a [feature map](docs/feature-map.md), the explorer can also re-walk the features each pull request's changes touch (at most three, chosen from the map's own source globs with shared files left out, and at most three states of each), and the verifier then requires an anchored PASS over at least one walked step for each of them too. A FAIL is a warning instead when the explorer walked the same state on a site built from the base branch and it failed the same way there. A state it did not walk is reported, never failed, and a feature no browser can walk says so in its own file (`re-walk: none -- <why>`).

Review receipts explicitly name a head SHA. QAE instead uses the pull-request workflow checkout and artifacts from the same run, its verdict included: the gate reads the verdict file in that run's evidence, never a comment. The consumer must supply the intended application revision, and configure the required checks to include explorer failures. See the [revision-binding limits](docs/threat-model.md#revision-binding-limits).

The review harness and default Claude explorer need Claude authentication. A Codex explorer lane can use a self-hosted runner holding a ChatGPT login; browser testing also needs an application it can start or reach. The regular gates need no AI account. CI and model usage may incur charges under the selected providers' plans.

## Organization governance

For multiple repositories, Vibe Verifier can move the verification policy out of individual consumer pull requests.

A wrapper repository can carry the required workflows and each repository's gate list. GitHub organization rulesets then require those pinned workflows on target repositories. A consumer pull request does not contain the workflow or policy that judges it.

```mermaid
flowchart TD
    VV["Vibe Verifier catalog"] --> WRAPPER["Organization CI wrapper"]
    WRAPPER --> RULESET["GitHub ruleset: required workflows"]
    RULESET --> A["Repo A"]
    RULESET --> B["Repo B"]
    RULESET --> C["Repo C"]
```

`bin/vibe-verifier consumers` inventories policy, workflow drift, action pins, and selected native GitHub enforcement. `bin/vibe-verifier apply-down` plans pin updates and prints a digest. Confirming that plan opens pin-update pull requests; with `--wrapper`, it can also update organization ruleset pins directly once the wrapper changes are on its default branch. By hand it never merges the update pull requests. [`actions/pin-bump`](actions/pin-bump/README.md) runs it on a schedule from each owner's own CI repository, so pins move without anyone running it: only to a catalog commit at least 24 hours old, so a bad release can be reverted first, and then when that owner's runner lane is quiet, six hours later at most, or on demand. It squash-merges each bump once its diff is pin lines only, every check on it passed and the commit it pins is that old.

See [Wrappers](docs/GATE-CONTRACT.md#wrappers) for the complete model and limitations.

## Verification observability

The optional [local CI dashboard](docs/dashboard.md) gives a read-only view of selected repositories:

- current pull requests and exact-head check state,
- configured reviewer, explorer, and verifier activity,
- workflow/job history and current elapsed time,
- optional runner-capacity telemetry,
- optional numeric model usage and quota windows.

It binds to loopback, can optionally sit behind a trusted private HTTPS proxy, accepts `GET` only, has no merge/retry/cancel/publish controls, and does not change the gate runner. Missing telemetry stays unavailable rather than becoming zero; stale and partial samples retain explicit status and timestamps.

## Pull request sync

After a merge, every other open pull request is behind the default branch. The optional [pull sync action](actions/pull-sync/README.md) updates them with GitHub's own "update branch", a few at a time so the runners are not flooded: ready pull requests first, the rest about once a day, never one with checks running (unless the default branch merges only up-to-date heads, where those checks could never count and are replaced at once), and never past a cap on how many updates may be in flight. A pull request that conflicts is labelled `sync-conflict` and left to its owner. It is a dry run until told to act.

## Against main

When the default branch moves, an open pull request can break without changing. The optional [against-main action](actions/against-main/README.md) finds that without updating any pull request: on each push to the default branch it lists the open pull requests (not drafts, not forks, none labelled `parked` or `no-auto-sync`, at most 15, oldest first), and a matrix job checks out each one's head merged with the new main and runs the repository's own quick checks on it. The merge never leaves the runner, and nothing is written to a pull request: it is report mode, the evidence for merging main only right before a merge instead of into every pull request each time main moves.

## Preview address

A pull request's preview has one address, and the job that sets the preview up is the one that knows it. The optional [preview action](actions/preview/README.md) records that address on the pull request's head as a `preview` commit status, and every check that tests the preview waits for that job and reads the address, instead of each reading the host's deployment records and guessing which build to test. A preview with a branch database of its own records that database too, so no check has to find it again by name.

## Browser seats

A browser suite that signs in to a per-PR preview usually runs on one worker, because every test shares one seeded account. The optional [browser seats action](actions/browser-seats/README.md) is the contract for running it in parallel: the preview seeds N seats, each its own copy of the test accounts and their data (seat 0 stays the reference seat for everything that is not the suite), the action checks them and hands them to the suite, and worker k signs in as seat k inside the suite's one job. On its first consumer a 37-minute suite ran in 10.7.

## Affected tests

Most of a unit suite cannot be affected by what one pull request changed. The optional [affected tests action](actions/affected-tests/README.md) lists the test files that can be: every test whose imports reach a changed file (relative imports, tsconfig aliases, workspace packages, Python imports), plus every test that reads files, starts a process or uses a database, which the import graph cannot see into. It lists them all instead when a lockfile, a tsconfig, a test runner's config or a `package.json`'s dependencies changed, and on every push to main. The repository's own test job runs the list; nothing is judged. On a 277-pull-request history of a private TypeScript monorepo it listed every one of 132 tests a deliberate break failed. A repository starts in report mode, running the full suite too, and the action names any failure the selection would have missed.

## Merge grants

Which pull requests may an agent merge without a human review? Each team answers that in its own [merge policy](docs/features/merge-grant.md), a JSON file of path categories (CI, docs, dependencies, tests, or its own), exclusions that keep a merge a person's (migrations, CODEOWNERS, security-named files, workflow lines that widen permissions or reach a secret), and grants scoped by repository or title. `bin/vibe-verifier merge-grant` decides from the diff alone, failing closed on anything it cannot read. A merge guard calls it before letting an agent merge, and the dashboard shows the same answer as an "Agent mergeable" pill, so the rule and the badge cannot drift. Without a policy, a default grant covers pull requests made only of non-product files.

## Suite scope

A browser suite that tests a deployed preview is slow and queues, and a pull request that changes one file under `docs/` waits for it like any other. The optional [suite scope action](docs/suite-scope.md) decides, before the suite's job queues, whether a pull request's diff can change what the suite verifies, from one list of inert paths the repository keeps, and posts the suite's statuses as not applicable, with the reason, when it cannot. Every doubt runs the suite: a path the list does not hold, a file list GitHub cut short, a pull request into another branch, an event that is not about a pull request. The list is read on the default branch, so a pull request cannot widen it to skip its own suite.

## Draft state

A workflow that skips its slow jobs on a draft pull request usually reads the draft flag from the event, and GitHub can deliver an event minutes late. A push made while a pull request was a draft can then arrive after "ready for review" already ran the tests, skip them, and leave its skipped checks as the head's result. The optional [pull request draft action](docs/features/pr-draft.md) reads the draft state from GitHub when the job runs instead, in one small job the slow jobs' `if:` reads. Every doubt says "not a draft", so the jobs run.

## Self-hosted runner lanes

The optional [runner-lane kit](lanes/README.md) runs each CI job in its own disposable Sysbox container on a Linux machine you own. A small listener keeps a GitHub runner scale set per kind of job and starts one container for each job GitHub assigns it; the container takes that one job and exits, and nothing it did survives into the next. The kit is the engine only: which machine, organization, GitHub App and repositories a lane serves is a host file in your own private repository, and a machine keeps both checkouts on their `main` by itself. No gate depends on it, and where a consumer's jobs run stays that consumer's `runs-on:` choice.

## Built from real CI failures

The verification contracts have been tightened in response to failures observed in live consumers, including:

- an 87-file pull request that exceeded a fixed AI-review turn cap, leading to scope-sized caps while retaining failure when the cap is reached ([`028a691`](https://github.com/Greenbauer/vibe-verifier/commit/028a691c528475d1b86dd279cbd567a01df079e1)),
- pull requests with more than 100 comments exposing receipt/verdict pagination errors ([`3d1eab1`](https://github.com/Greenbauer/vibe-verifier/commit/3d1eab1f568168aa126abcb7d47361d7b47da624)),
- a self-hosted QAE runner without passwordless `sudo` exposing Playwright installation assumptions ([`cf27b2b`](https://github.com/Greenbauer/vibe-verifier/commit/cf27b2b73636cae7cb1f50389992fd422e2eb4db)), and
- protected Vercel previews requiring a cookie-based browser path that does not put the bypass secret in the preview URL ([`70c559e`](https://github.com/Greenbauer/vibe-verifier/commit/70c559ee5372e577aa128edd689904cd27b28ba6)).

These cases are part of the design history because a verification system should fail visibly when it cannot establish a trustworthy verdict.

## Keep consumers current

Run `git fetch origin` in the Vibe Verifier clone before checking for updates.

For multiple projects, see [subscribing in CI](docs/GATE-CONTRACT.md#subscribing-in-ci). Each consumer owns its `runs-on:` choice; inventory and pin propagation treat runner selection as consumer configuration rather than catalog drift.

## Architecture and security

- [Architecture](docs/architecture.md): system layers, trust boundaries, evidence flow, and invariants.
- [Threat model](docs/threat-model.md): untrusted inputs, mitigations, and residual risks.
- [Gate contract](docs/GATE-CONTRACT.md): gate interface, manifests, base-policy behavior, CI subscription, wrappers, and extension rules.
- [Feature maps](docs/feature-map.md): one file per user-facing feature, kept true by the `feature-map` gate.
- [Check names](docs/check-names.md): how every check is named (`Stage / What it proves`), and how to rename a repository's checks without blocking a merge.
- [Comments](docs/comments.md): the rules every comment the catalog leaves on a pull request follows, and the hidden markers other jobs read.
- [Suite scope](docs/suite-scope.md): skipping a slow suite for a pull request whose diff it cannot see, from one inert list, with every doubt running it.
- [Pull request draft](docs/features/pr-draft.md): skipping jobs on a draft from the pull request's state when the job runs, not a late event's.
- [Review harness](harnesses/review/README.md): revision-bound AI review and workflow receipts.
- [QAE harness](harnesses/qae/README.md): browser exploration, artifacts, and deterministic acceptance verdicts.
- [Proof audit](harnesses/proof-audit/README.md): model-graded requirement proof, held to the repository by a deterministic gate.
- [Dashboard](docs/dashboard.md): local read-only verification observability, and the [Linux host runbook](docs/dashboard-host.md) that runs it under systemd.
- [Runner lanes](lanes/README.md): the design and operator's manual of the self-hosted runner-lane kit, with an [example host file](lanes/examples/hosts/example.yml).
- [Security policy](SECURITY.md): vulnerability reporting and supported versions.

## Contribute

Read [how to add a gate](docs/GATE-CONTRACT.md#adding-a-gate) and run the test suite:

```bash
python3 -m unittest discover -s tests
```

For vulnerability reports, follow [SECURITY.md](SECURITY.md).

## License

[Apache-2.0](LICENSE).
