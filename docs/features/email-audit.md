# Email layout audit

`email-audit` runs the [layout audit](ui-audit.md) on the HTML emails a repository sends. No QAE explorer opens an email, so a template reaches an inbox without any browser having laid it out: a subscribed app's cargo-ready digest (2026-12-11) wrapped each item description a word or two a line beside a row empty under its quantity and date, at a phone's width, and nothing measured it. The repository renders each email it sends to an `.html` file with sample data, and the gate loads every file in a real chromium, offline, at 375 and 1280 pixels, with every rule `actions/qae-browser/ui-audit-page.js` lists (`wasted-width` among them), and fails on a finding on copy the pull request adds: new copy in a template, or the sample data a new email is rendered with. A finding on an email the base already sent is listed as advisory, so a catalog bump that adds a rule never blocks unrelated work; `--all` makes those block too.

## Surfaces

- gate: `email-audit`
- source: `gates/email_audit.py`
- source: `tests/fixtures/email-audit/**`

## Reach

A repository opts in with two things:

1. **A render script** that writes each email it sends to `<dir>/<name>.html`, built by the real template with sample data shaped like production's (the longest item names, the most lines a card holds). It runs in the repository's own toolchain, so it lives there: for a TypeScript app, a script like `scripts/render-emails.ts <dir>` that imports each template builder and writes its output. Commit the sample data beside it: a finding blocks when the pull request adds the text it is on, so a new email's sample data, added with it, makes its findings the pull request's.
2. **A gate line in a job that has the repository's dependencies and the browser.** The usual gates job installs neither, so add the step to the job that runs the unit tests, after its install:

   ```yaml
         - uses: Greenbauer/vibe-verifier/actions/qae-browser@<pin>   # node toolchain and chromium
         - uses: Greenbauer/vibe-verifier/actions/gates@<pin>
           with:
             entries: |
               email-audit --render 'npx tsx scripts/render-emails.ts "$VV_EMAIL_DIR"' --dir .email-previews --soak
   ```

   `--render` runs from the repository root before the audit, with the folder in `VV_EMAIL_DIR`, and must exit 0. A step that renders before the gate works too: then pass only `--dir`. Keep the folder out of Git (`.gitignore`).

Drop `--soak` once ten pull requests in a row raised no false finding. `--width N` (repeatable) replaces 375 and 1280; `--rules`, `--allow REGEX` and `--all` work as on `ui-audit`; `--timeout` (default 600 seconds) bounds the render and the audit together. Before a push, from the repository, with a clone of the catalog beside it: `node ../vibe-verifier/actions/qae-browser/ui-audit.js --offline file://$PWD/.email-previews/<name>.html`.

## Verify

- `tests/test_email_audit.py::test_an_email_the_pull_request_adds_fails_on_its_name_width_and_rule`
- `tests/test_email_audit.py::test_a_defect_in_an_email_the_base_already_sent_is_listed_and_blocks_only_with_all`
- `tests/test_email_audit.py::test_the_render_command_writes_the_emails_the_audit_reads`
- `tests/test_email_audit.py::test_no_email_a_failed_render_or_an_audit_that_cannot_open_one_cannot_run`
- `tests/test_qae_ui_audit_wasted.py::test_the_digest_a_pull_request_adds_fails_on_a_phone_and_the_filled_one_passes_at_both_widths`

## Gotchas

- Offline means no request leaves the browser (a proxy that is not there): a remote logo or tracking pixel is not fetched and keeps the size its `width` and `height` set, so give every image both, as email clients that block images need anyway. A loopback address still answers.
- A browser is not an email client. Gmail, Outlook and Apple Mail each strip or rewrite some CSS (Outlook on Windows lays tables out with Word), so a clean audit says the HTML lays out well in a browser at a phone's and a desktop's width, not in every client.
- No `.html` file in the folder cannot run: a render step that wrote nothing would read as a clean inbox. A render command that exits non-zero cannot run, with its output's last lines.
- Findings name the email by its path under the folder (`vendor-cargo-ready.html`), the same on every runner. Rows of one table repeat a defect, so findings that differ only in which row are reported once, with a count, as on `ui-audit`.
- The audit runs the dark-mode contrast check too, in a window with the system set to dark: a template with no dark styles shows its light colours there, and a finding on the same colours is not repeated, so only a template with dark styles can add one.
