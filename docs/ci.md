# CI and merge bot

Both workflows live in `.github/workflows/` and need no Arch build and no
display. The suite files live in `packages/angelos-suite/rootfs/`; tests and
`tools/ci-static-check.py` read them from there. The `make suite` package build
and the ISO build need an Arch Linux host.

## CI (`ci.yml`)

Runs on every push to `main`, on every pull request, on manual dispatch and
when the merge bot calls it. Steps:

1. Install `lua5.4`, `zsh` and `python3-yaml` on `ubuntu-latest`.
2. Run `python3 tools/ci-static-check.py`:
   - `bash -n` for all shell scripts, `zsh -n` for zsh files, `py_compile` for
     Python files (including extensionless scripts with a Python shebang),
     `luac -p` for Lua files, JSON/JSONC/TOML parsing.
   - Exec bits in the Git tree against `file_permissions` in
     `profile/profiledef.sh`.
   - Stale references: Makefile targets, recipe paths, Markdown links and
     removed legacy script names.
   - Accidental secrets and private keys in tracked text files.
3. Run `python3 tools/ci-hardening-check.py`:
   - PyYAML parsing for tracked `.yml` and `.yaml` files.
   - Required settings and `file_permissions` syntax in
     `profile/profiledef.sh`.
   - Repo paths named in `.github/workflows/*.yml` that do not exist.
   - German UI text anywhere under `profile/airootfs/` and
     `packages/angelos-suite/rootfs/` (error).
4. Run the project tests that work without Arch or a display with
   `python3 tools/run-tests.py` (also available as `make test`). The runner
   starts every test in its own process with a timeout, prints a result table
   and a summary, and exits 1 when a test fails or times out. Known tests
   missing in a partial checkout, missing tools and Linux-only tests on other
   systems are reported as SKIP, not FAIL. Options: `--list`, `--only PATTERN`,
   `--quiet`, `--json` and `--timeout SECONDS`. The suite tests under
   `packages/angelos-suite/rootfs/` (including `tools/test-suite-package.py`
   for the `angelos-suite` package) are discovered too. See
   [tools/README-tests.md](../tools/README-tests.md).

All static checks and the test runner write their result to the job summary,
including the test counts (total, passed, failed, skipped, timeouts and
duration). Static-check warnings do not fail the job; errors and failed tests
do.

## Merge bot (`merge-bot.yml`)

Start it in one of three ways:

- Open a pull request against `main` and add the label `merge-ready`.
- Run the `Merge bot` workflow from the Actions tab ("Run workflow") with the
  branch name; optionally give a pull request number.
- CLI:

  ```bash
  gh workflow run merge-bot.yml -f branch=feat/example
  ```

The bot only accepts repository branches (not forks), never `main` itself,
never protected branches, and only from users with write permission.

What it does:

1. **Check merge request**: validates branch, pull request, actor permission.
2. **Verify branch with CI**: runs `ci.yml` on the exact branch tip. A red CI
   result blocks the merge.
3. **Merge into main**: checks out `main`, tries
   `git merge --no-ff --no-commit <branch-tip>`.
   - On conflict: the merge is aborted, nothing is pushed, the conflicting
     files are written to the job summary and the run fails. For a pull
     request, the list is also posted as a PR comment.
   - On success: creates the merge commit with author and committer
     `Lunoriy <297418407+Lunoriy@users.noreply.github.com>` and message
     `Merge branch '<branch>' into main`, then pushes `main` without force.
     The branch is kept.
   - A branch that is already contained in `main` is reported and nothing is
     merged.
4. **Post-merge CI on main**: runs `ci.yml` on the new `main` commit and shows
   the result in the same run.

The bot uses `GITHUB_TOKEN` with `contents: write`, `pull-requests: write`,
`actions: read` and `checks: read`. It needs no repository secrets.

Notes:

- A push made with `GITHUB_TOKEN` does not trigger other workflows, so the bot
  runs CI itself after the merge. A later push by a user still triggers normal
  CI on `main`.
- If post-merge CI fails, the merge already happened and is not rolled back.
- Repository settings needed: Actions enabled, workflow permissions must allow
  `contents: write` and `pull-requests: write` (Settings -> Actions -> General),
  and the label `merge-ready` must exist.
