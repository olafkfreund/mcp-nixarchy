---
status: approved
issue: 13
intent: intent/2026-12-23-13-upstream-prs.md
---

# Spec: send the generic fixes upstream as small PRs

## Design

Eight PRs to `utensils/mcp-nixos`, one fix each. PR 1 goes first and alone. The
rest start only after the owner has seen how PR 1 is received, in the order
below. No PR is opened before the owner has seen its diff and text and said yes.

### Per PR

1. Cut a branch from upstream `main` as it is on that day (today `12760b8`,
   v3.2.0).
2. Redo the change from our old commit (on `origin/upstream/generic-fixes`).
   Of the commits used below, only `c2220a4` and `34355b3` pass
   `git apply --check`; the rest need hand work.
3. Run what upstream CI runs, inside `nix develop`:
   `ruff check mcp_nixos/ tests/`, `ruff format --check mcp_nixos/ tests/`,
   `mypy mcp_nixos/`, `pytest tests/ -m "not integration"`.
4. Show the owner the diff, the PR title and body, and the results. The branch
   stays local until the yes.
5. On yes, push to our fork and open the PR.

### Upstream's rules

- Commits: Conventional Commits, `feat:`, `fix:`, `docs:`, `refactor:`,
  `test:`, `chore:` (`AGENTS.md:89`). Release notes are generated from them
  (`release-please-config.json`), so we do not edit `RELEASE_NOTES.md`.
- No `# noqa` or `# type: ignore` (`AGENTS.md:53`). Line length 120.
- CI on a PR to `main` also runs `nix flake check`, the Nix build, the full
  test suite (with the integration tests, which call live APIs), pip tests on
  Python 3.11, 3.13 and 3.14, and a Docker build (`.github/workflows/ci.yml`).
- There is no `CONTRIBUTING` file and no PR template.

### The PRs

File and line numbers are upstream `12760b8`, under `mcp_nixos/` unless shown.

| # | PR title | Change | Test that proves it | Upstream user docs |
|---|---|---|---|---|
| 1 | `fix: honour ELASTICSEARCH_URL` | `config.py:15` reads the variable; unset or empty means the public address; trailing `/` removed. | New, `tests/test_main.py`: import `config` in a subprocess with the variable set and check `NIXOS_API`. | Add the variable to the tables in `website/usage.md` (Environment Variables) and `AGENTS.md` (Configuration). |
| 2 | `refactor: remove unused validate_channel and constants` | Delete `validate_channel` (`sources/base.py:41`), `BASE_CHANNELS` (`config.py:19`), `NIXVIM_META_BASE` (`config.py:62`), their re-exports (`server.py`, `sources/__init__.py`) and their tests (`tests/test_server.py`, around 699-709). | No new test. A search for the three names finds nothing outside `RELEASE_NOTES.md`; lint, mypy and tests pass. | None |
| 3 | `fix: show unavailable for a failed stats count` | `sources/nixos.py:490-503`: a failed or unreadable count is `unavailable`, not `0`; an error only if both fail. | New: `test_stats_nixos_reports_failed_count_as_unavailable`. | None |
| 4 | `fix: serialize first load of the nix.dev and Noogle caches` | Add a lock to `NixDevCache` and `NoogleCache` (`caches.py:655-728`), plus a 60 s pause after a failed load (see notes). NVF already has a lock. | New: `test_nixdev_cache_serializes_first_load`, `test_noogle_cache_serializes_first_load`, and for each, requests waiting on a failing load cause one download. | None |
| 5 | `fix: add a failure cooldown to the Nixvim loader` | `NixvimCache` (`caches.py:324-395`): after a failed load, answer with the same message for 60 s without downloading, as a new error object each time. | New: `test_nixvim_cache_failure_cooldown`. | None |
| 6 | `fix: retry transient server errors with a shared HTTP session` | One `requests.Session` in `utils.py`; every `requests.get/post/head` call goes through it. Up to 2 retries on 502, 503, 504 and on failed connections; no retry on a slow read; `Retry-After` ignored. | New: `test_http_session_retries`: a local server answers 503, then 200. Existing mocks of `requests.*` move to the session (about 140 lines in 4 test files); a search shows none left, so no test reaches the live network. | None |
| 7 | `fix: require opt-in for flake-inputs over HTTP` | In `server.py` at the `flake-inputs` branch (line 468): refuse when `MCP_NIXOS_TRANSPORT` is `http` (stripped and lower-cased, as `main()` does) unless `MCP_NIXOS_ALLOW_FLAKE_INPUTS=1`, using the existing `env_bool`. No path rule. | New: `test_disabled_over_http_without_flag` (with `HTTP` as one value), `test_http_with_flag_passes_through`. | The same two tables; one line each on `flake-inputs` in `website/usage.md` and `mcp_nixos/skills/mcp-nixos/SKILL.md`. |
| 8 | `fix: honour limit in flake-inputs ls` | `limit` defaults to `None`: 500 lines or entries for `flake-inputs` read/ls and `store` read/ls, 20 elsewhere. `flake-inputs ls` passes it on and says `showing N of M` when it cuts (`sources/flake_inputs.py:225`). Both `ls` kinds accept up to 2000, as `read` does (`server.py:329-336`, today 100). | New: `test_ls_honours_limit`, a directory with over 500 entries, explicit `limit=20` stays 20, no limit gives 500. Rewrite `test_flake_inputs_read_default_limit_is_500` (`tests/test_flake_inputs.py:454`) to omit `limit`; today it passes 20 and expects 500. | The `limit` text in `server.py`, `mcp_nixos/skills/mcp-nixos/SKILL.md` and `.pi/extensions/mcp-nixos.ts:184`. |

### Notes

- **PR 1** can change behaviour for someone who already has `ELASTICSEARCH_URL`
  set for another program. The PR text says so.
- **PR 1 test**: use the subprocess form (our commit `b6318de`), not the
  `importlib.reload` in `c2220a4`. Reloading replaces the `APIError` class for
  later tests.
- **PR 4 pause.** A failed load stores nothing, so with a lock alone the
  waiting requests would download one after another, each waiting up to the
  timeout (30 s nix.dev, 60 s Noogle). Today they fail side by side. The pause
  gives them the same error at once. PR 4 also sets Noogle's `_builtin_types`
  before `_data`, or a request can get the data with empty types.
- **PR 5** includes the "new error object" part of `ea55d97`; **PR 6** includes
  its retry settings. Its path-check part is not sent.
- **PR 6** also retries POST. Every POST in the code goes to the NixOS search
  backend and only searches or counts.
  Failed connections are retried too, so an unreachable host can take about
  three times as long to report. The PR text says so.
- **PR 7** breaks HTTP users of `flake-inputs` until they set the variable. The
  PR text says so. The gate reads the variable only, so a server started over
  HTTP some other way is not covered.
- **PR 8** changes the published default of `limit` from 20 to "none". This is
  the maintainer's suggested `None` default, and it replaces the four
  `limit == 20` checks our old commit would leave in `server.py` (lines 480,
  519, 525 and the new `ls` one). So `store` and `flake-inputs read` also start
  keeping an explicit 20. The PR text tells callers who send `limit=20` to get
  500 lines to omit it.
- **PR 8 cap.** `flake-inputs ls` lists everything today. After PR 8 it shows
  500 by default and at most 2000; entries past that cannot be listed. The PR
  text says so.

### Dependencies and conflicts

No PR needs another to work. These are expected from the files each one touches;
we have not trial-merged the new branches.

| PRs | Overlap | What we do |
|---|---|---|
| 3, 4, 5 and 6 | PR 6 edits the same request lines in `sources/nixos.py` and `caches.py`, and the new tests mock `requests.*`. | Cut PR 6 only after 3, 4 and 5 are merged or closed. |
| 1, 3, 4, 5, 6 | Each adds a test at the end of `tests/test_main.py`. | Whoever merges second rebases. |
| 4 and 5 | Same file, `caches.py`, different classes; both add the 60 s pause. | Whoever merges second reuses the other's constant and rebases. |
| 7 and 8 | Both edit the `flake-inputs` branch of `server.py`, `tests/test_flake_inputs.py`. | Cut 8 after 7 is merged or closed. |
| 1 and 7 | Both add rows to the same two doc tables. | Rebase if needed. |
| 1 and 2 | Both edit `config.py`, a few lines apart. | Rebase if needed. |

### Recording the outcome

The plan keeps one line per PR: not started, opened (with link), accepted,
rejected or skipped (with the reason). The same list goes on issue #13 as PRs
change state.

## Alternatives rejected

- **One large PR.** Already closed (#217); the maintainer asked for one fix each.
- **Open all eight at once.** Rejected by the owner: see how PR 1 is received.
- **Cherry-pick the old commits.** Most no longer apply.
- **Base the branches on our fork.** It would carry nixarchy code upstream.
- **PR 4 as a lock only.** Smaller, but outages get slower (see notes).
- **A path limit for `flake-inputs`.** The maintainer asked us not to; it blocks
  `/etc/nixos`.
- **PR 8 with a `limit != 20` check for `ls`.** The maintainer and Copilot both
  flagged that an explicit `limit=20` is then ignored.

## Risks

- Upstream users: PR 6 changes every request and makes an outage slower to
  report. PR 4 keeps answering with the error for up to 60 s after a server
  recovers. PR 7 turns a working HTTP action off by default. PR 8 cuts long `ls`
  listings. PR 1 and PR 8 change behaviour as noted above.
- Upstream `main` moves, so line numbers and test names are checked again when
  each branch is cut.
- CI's integration tests call live APIs and can fail for reasons unrelated to a
  PR. We report that and do not change the PR to hide it.
- Our fork and hosts: no change.

## Verification

- O1: for each PR, `git log upstream/main..<branch>` shows only that fix, and
  `git diff upstream/main...<branch> --stat` shows only its code, test and docs.
- O2: the four commands in "Per PR" step 3, output shown to the owner.
- O3: the owner's yes for that PR, noted in the plan before `gh pr create`.
- O4: the list under "Recording the outcome" has a final state for all eight.
