# Against main

After the default branch moves, lists the open pull requests to test and checks out each one's head merged with the new main, so a repository's quick checks find what main broke without updating any pull request. Report mode: nothing is written to a pull request.

## Surfaces

- source: `actions/against-main/against_main.py`
- source: `actions/against-main/action.yml`

## Reach

From a workflow on `push` to the default branch, `uses: Greenbauer/vibe-verifier/actions/against-main@<sha>` with `mode: list` in one job, and with `mode: prepare` in a matrix job over its `numbers` output (with `heads: ${{ needs.list.outputs.heads }}`), after a checkout with `fetch-depth: 0` ([actions/against-main/README.md](../../actions/against-main/README.md)). From a clone, `GH_TOKEN=... python3 actions/against-main/against_main.py list --repo <owner>/<name>` prints the list, and `prepare --number <n> --heads '{"<n>":"<sha>"}' --base-sha <sha>` in a checkout makes the merge.

## Verify

- `tests/test_against_main.py::test_drafts_forks_other_bases_and_skip_labels_are_left_out_and_each_says_why`
- `tests/test_against_main.py::test_skip_labels_compare_without_case_and_the_input_replaces_the_default`
- `tests/test_against_main.py::test_max_keeps_the_oldest_and_names_the_rest`
- `tests/test_against_main.py::test_no_open_pull_request_is_an_empty_matrix_and_a_count_of_zero`
- `tests/test_against_main.py::test_one_read_call_and_nothing_written`
- `tests/test_against_main.py::test_a_clean_merge_has_the_pull_request_head_first_and_main_second`
- `tests/test_against_main.py::test_a_conflict_is_a_skip_and_leaves_the_tree_clean`
- `tests/test_against_main.py::test_a_head_that_moved_since_the_list_is_a_skip`
- `tests/test_against_main.py::test_a_head_that_already_has_main_is_a_skip`
- `tests/test_against_main.py::test_heads_that_name_no_head_for_the_number_fail_the_step_before_any_fetch`
- `tests/test_against_main.py::test_the_token_reaches_the_fetch_as_a_header_from_the_environment_never_the_command_line`

## Gotchas

- Nothing here may reach a pull request: no push, comment, label, commit status or check run on its head. A failed quick check is the matrix job's, and that check run belongs to the pushed main commit.
- The matrix holds numbers alone. GitHub adds every matrix value to a plain job name, and a name built from `${{ matrix.number }}` shows unfilled when the job is skipped, so a plain name over a numbers-only matrix is the one that reads `<name> (552)` running and `<name>` skipped.
- The merge's first parent is the pull request's head and its second is main, so `HEAD^1..HEAD` is what main brought. A merge with `--no-ff` of a base the head already has makes no commit, which is why that case is the `up-to-date` skip.
- A checkout that kept its credentials already sends an Authorization header; a second one makes GitHub refuse the fetch, so the token is added only when the workspace's git config has none.
