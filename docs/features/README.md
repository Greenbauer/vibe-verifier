# Feature map

One file per feature of this catalog: its gates, its harnesses, its command-line subcommands and its runner-lane kit. The format and the rules for creating, updating and retiring a feature are in [docs/feature-map.md](../feature-map.md). The `feature-map` line in `.vibe-verifier` fails a pull request that adds a gate (a Python gate or a tool descriptor) or a subcommand no feature lists, lists one that no longer exists, or leaves a source glob or a test anchor dangling.

| Feature | Gates and subcommands |
|---|---|
| [Running the subscribed gates](runner.md) | `run`, `list` |
| [Inventory and pin propagation](consumers.md) | `consumers`, `apply-down` |
| [Secret scanning](secrets.md) | `gitleaks` |
| [Workflow lint and audit](workflow-lint.md) | `actionlint`, `zizmor` |
| [Tool descriptors](tool-descriptors.md) | none: the shared runner of the gates written as descriptors, such as `actionlint` |
| [Python security analysis](python-security.md) | `bandit` |
| [Dependency vulnerabilities](dependency-vulnerabilities.md) | `osv-scanner` |
| [New source has a test](test-presence.md) | `new-source-has-test` |
| [Regression test fails on base](regression-test.md) | `regression-test-fails-on-base` |
| [Changed-code mutation](mutation.md) | `changed-code-mutation` |
| [Coverage not lost](coverage-not-lost.md) | `coverage-not-lost` |
| [Affected-test selection](affected-tests.md) | `affected-tests` (not a gate: it lists the tests a pull request's test job runs) |
| [Complexity and file-length ratchets](ratchets.md) | `cognitive-complexity`, `max-file-lines` |
| [Repository rules and the generated rules block](repo-rules.md) | `repo-rules`, `rules-doc` |
| [Prose punctuation](prose.md) | `prose` |
| [Universal checks](universal-checks.md) | `universal-checks` |
| [package.json hygiene](package-json.md) | `no-duplicate-package-json-keys`, `build-tools-in-devdependencies` |
| [Branch name length](branch-name.md) | `branch-name-length` |
| [Ticket requirement coverage](ticket-coverage.md) | `ticket-coverage` |
| [Merge grants](merge-grant.md) | `merge-grant` (not a gate: whether a merge policy lets an agent merge a pull request; a merge guard and the dashboard read it) |
| [Proof audit](proof-audit.md) | `proof-audit` (gate and command: a model grades whether the tests prove each requirement, the gate checks its quotes) |
| [Feature map drift](feature-map.md) | `feature-map` |
| [Layout and copy audit](ui-audit.md) | `ui-audit` |
| [Email layout audit](email-audit.md) | `email-audit` |
| [Plain-English copy audit](copy-audit.md) | `copy-audit` (gate and command: a model grades each sentence and label the QAE pages showed, the gate checks its quotes) |
| [Second look at a design-reference FAIL](reference-check.md) | `reference-check` (command: a fresh model checks a FAIL's claimed difference from a design reference before it counts) |
| [First-use walk](first-use-walk.md) | `first-use-walk`, `first-use-prompt` (gate and command: a QAE session given only the task does it and comes back, the gate checks its steps against its session log) |
| [Browser acceptance verification (QAE)](qae-harness.md) | `acceptance-verdict`, `qae-artifacts`, `criteria`, `features`, `qae-inputs`, `qa-review`, `qa-limit`, `tool` |
| [Revision-bound AI review](review-harness.md) | `review-receipt` |
| [Pull request sync](pull-sync.md) | none: `actions/pull-sync` is an action a workflow runs |
| [Against main](against-main.md) | none: `actions/against-main` is an action a workflow runs |
| [Preview address](preview.md) | none: `actions/preview` is an action a workflow runs |
| [Browser seats](browser-seats.md) | none: `actions/browser-seats` is an action a workflow runs |
| [Suite scope](suite-scope.md) | none: `actions/suite-scope` is an action a workflow runs |
| [Pull request draft](pr-draft.md) | none: `actions/pr-draft` is an action a workflow runs |
| [Self-hosted runner lanes](runner-lanes.md) | none: `lanes/bin/*` are scripts a machine's operator and its timers run |
