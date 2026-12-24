---
status: approved
issue: 15
spec: spec/2026-12-24-15-loader-queue-and-limits.md
tiers:
  1: "heavy — failure handling inside a lock shared by concurrent requests"
  2: "light — removes an unused value, covered by the Noogle tests"
  3: "standard — changes input validation, with new tests"
reviewers:
  - codex (plan)   # a step is heavy
  - codex (diff)   # default diff review by another provider
files:
  - intent/2026-12-24-15-loader-queue-and-limits.md
  - spec/2026-12-24-15-loader-queue-and-limits.md
  - plan/2026-12-24-15-loader-queue-and-limits.md
  - mcp_nixos/caches.py
  - mcp_nixos/server.py
  - mcp_nixos/sources/noogle.py
  - mcp_nixos/skills/mcp-nixos/SKILL.md
  - .pi/extensions/mcp-nixos.ts
  - tests/conftest.py
  - tests/test_main.py
  - tests/test_server.py
  - tests/test_nvf.py
  - tests/test_integration.py
  - tests/test_tools.py
  - tests/test_store.py
  - tests/test_flake_inputs.py
dependencies: []
---

# Plan: finish the loader and listing faults from issue 15

Three changes. NVF, nix.dev and Noogle answer with the stored error for 60 s
after a failed load instead of downloading again. The unused Noogle types are
removed. `flake-inputs` and `store` folder listings accept a limit up to 2000.

Accepted by the owner: an immediate retry after a short failure returns the
stored error for up to 60 s, and folders with more than 2000 entries still
cannot be shown in full. The other loaders are not rewritten to share code.

The manager does all steps, in order, in one session. Line numbers are for
`main` at `a673b26`.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 After a failed NVF, nix.dev or Noogle load, requests within 60 s get the same error with no new download, including requests already waiting | the concurrent test in step 1, for each loader | pre-merge |
| O2 After 60 s the next request tries again and a success is kept | the recovery test in step 1, for each loader | pre-merge |
| O3 flake-inputs and store listings accept a limit up to 2000; other actions keep 100 | the tests in step 3 | pre-merge |
| O4 No request can receive Noogle data with the types missing | no builtin types left in `mcp_nixos/`, Noogle tests pass | pre-merge |

## Steps

1. `mcp_nixos/caches.py:426-942` and `NoogleCache` (`:943`): add
   `_failed_at` and `_failure` to `NvfCache`, `NixDevCache` and `NoogleCache`.
   Move each loader's body into `_fetch`, which returns the data. The public
   method copies `NixvimCache.get_options` (`:355-374`): check the data, take
   the lock, check again, raise `APIError(str(self._failure))` inside the pause,
   otherwise fetch; on `APIError` store the time and the error and raise it.
   Add an autouse fixture in `tests/conftest.py` that clears both fields on the
   three shared caches before each test. Tests in `tests/test_main.py`, for each
   loader:
   - four requests released together against a slow failing download: one
     download, four equal errors; a fifth request causes no download;
   - after the pause (patched `time.monotonic`) a request downloads again,
     succeeds, and a further one uses the kept data.
   → verify by `pytest tests/test_main.py -k cooldown`, failing before the fix.
   Deps: none
   Traps: take the failure time after the load, not before it. Error texts must
   not change. Publish data with one assignment, last. No `# noqa` or
   `# type: ignore`.
   Skills: none
2. `mcp_nixos/caches.py` (`NoogleCache`) and
   `mcp_nixos/sources/noogle.py:171,242,353,398`: remove `_builtin_types`;
   `get_data()` returns only the list. Remove the types from
   `tests/test_server.py`, `tests/test_main.py` and any other test using them.
   → verify by `git grep -nE "builtin_types|builtinTypes" mcp_nixos` (no match)
   and `pytest tests -k noogle`.
   Deps: 1
   Traps: leave `builtinTypes` out of the fake replies only where nothing else
   changes; a real reply still contains it and must still load.
   Skills: none
3. `mcp_nixos/server.py:341-349`: for `flake-inputs` and `store` with `type`
   `ls` or `read`, allow 1 to `MAX_LINE_LIMIT`, and refuse with "Limit must be
   1-2000 for <action> <type>". Everything else keeps "Limit must be 1-100".
   Update the `limit` description (`server.py:277`), `SKILL.md:49` and
   `.pi/extensions/mcp-nixos.ts:184`. Tests: `ls` for both actions accepts 101
   and 2000 and refuses 0 and 2001; a 600-entry folder is shown in full with
   `limit=2000`; `search` and `flake-inputs` `list` refuse 101.
   → verify by `pytest tests/test_tools.py tests/test_store.py
   tests/test_flake_inputs.py`, failing before the fix.
   Deps: none
   Traps: the read refusal texts stay exactly as they are; the default stays 500.
   Skills: none

## Post-merge

1. Merge the release PR when the owner says so. Raising the pinned version in
   other repositories is a separate change.

## Tests

- `pytest tests/ -n 8 -m "not integration" --no-cov`: all pass.
- `pytest tests/ -m integration --no-cov`: all pass, or a skip with its reason.
- `ruff check .`, `ruff format --check mcp_nixos tests`, `mypy mcp_nixos/`,
  `nix build`: exit 0.

## Rollback

Revert the squash commit. Nothing is stored on disk.

## Deviations

None yet.

## Evidence

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run 564c0884-2093-48ed-8307-abb950b84257)
