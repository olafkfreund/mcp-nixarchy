---
status: approved
issue: 11
spec: spec/2026-12-23-11-loader-cooldown.md
tiers:
  1: "heavy — concurrency: changes what happens inside the load lock"
  2: "heavy — concurrency: changes what happens inside the load lock"
  3: "heavy — concurrency: changes the value that readers take without the lock"
  4: "heavy — concurrency: non-blocking lock and a second check"
  5: "light — one README sentence"
reviewers:
  - codex (plan)  # owner's policy: plan review by another provider
  - codex (diff)  # owner's policy: diff review by a provider other than the implementer
files:
  - mcp_nixos/caches.py
  - mcp_nixos/sources/nixarchy.py
  - tests/test_nixarchy.py
  - tests/test_html_sources.py
  - README.md
  - plan/2026-12-23-11-loader-cooldown.md
dependencies: []
---

# Plan: wait after a failed load, and finish a partial manual

The server downloads some data once and keeps it in memory. Today, after a
failed download every request tries again, one after another. A manual with
missing pages is kept until restart, and nobody is told.

Approved decisions:

- After a failed load, repeat the same error (same type, same text) for 60 s
  without downloading. This covers Home Manager, nix-darwin, nixarchy options
  and the nixarchy manual. Nixvim's `_FAILURE_COOLDOWN` is reused and the Nixvim
  code is not touched. No shared helper or base class.
- Only the GitHub copy of the manual can be incomplete. A failed page counts as
  missing. A failed `llms.txt` counts too, but a 404 for it does not. If no page
  at all arrived, the load failed.
- All four manual replies carry a warning.
- The first request 10 minutes or more after the last attempt downloads again.
  Only one request does it, and the others do not wait. A failed attempt keeps
  the partial copy and shows no error.
- No new settings, dependencies or threads. NVF, nix.dev and Noogle are issue 15.

All steps are done by the manager in one session, in order. Line numbers are
from the branch before any change, so they move after step 1.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 After a failed load, requests within the wait get the error at once, with no new download, including requests already waiting | cooldown tests for all four loaders, plus a two-thread test for each of the two copies of the wait (steps 1, 2) | pre-merge |
| O2 After the wait, the next request tries again and a success works as today | the same tests with the clock moved 61 s (steps 1, 2) | pre-merge |
| O3 An incomplete manual is never given without saying so | warning tests over all four replies (step 3) | pre-merge |
| O4 An incomplete manual is completed later without a restart | completion and two-partial-attempts tests (step 4) | pre-merge |
| O5 A failed completion keeps the partial copy and its warning, never an error | failed-completion and held-download tests (step 4) | pre-merge |

## Steps

In every code step: write the tests first, run them, and record the failing run
as `- <n> red:` under Evidence. Then make the change.

Test rules for all steps:

- Control the clock with `patch("mcp_nixos.caches.time.monotonic", return_value=...)`,
  as `tests/test_main.py:237-259` does. The two-thread test uses the real clock.
- Import `APIError` from `mcp_nixos.caches` and `DocumentParseError` from
  `mcp_nixos.utils`, so the tests can fail on behaviour, not on an import.
- Never wait in a test without a time limit. A loop that waits for a download
  hangs for ever on the old code. Use a bounded loop, `Event.wait(5)` and
  `result(timeout=...)`.

1. **Wait in `HtmlOptionsCache`.** `mcp_nixos/caches.py:642-675`.
   - Add `DocumentParseError` to the `.config` import (`:18-34`).
   - In `__init__` add `self._failed_at: float | None = None` and
     `self._failure: APIError | DocumentParseError | None = None`.
   - Inside the lock, after the second `options is not None` check:

     ```python
     if self._failed_at is not None and self._failure is not None:
         if time.monotonic() - self._failed_at < _FAILURE_COOLDOWN:
             raise type(self._failure)(str(self._failure))
     try:
         options = self._load()
         if not options:
             raise APIError(f"Failed to parse {self.display_name} options: no options found")
     except (APIError, DocumentParseError) as exc:
         self._failed_at = time.monotonic()
         self._failure = exc
         raise
     ```

   - Tests in `tests/test_html_sources.py`: two calls after a failure make one
     `_load` call and give the same error, for both error types and for the
     "no options found" case. At 61 s the next call returns data. Two threads
     with a slow failing `_load` make one call. These class tests also cover the
     Home Manager and nix-darwin caches.
   - A test in `tests/test_nixarchy.py` for the fourth loader, nixarchy options:
     set `MCP_NIXARCHY_OPTIONS` to an `https://` address and make
     `mcp_nixos.caches.HTTP.get` fail. Two calls make one request and give the
     same text. At 61 s a good response returns data.
   - Change `test_failed_load_can_be_retried` (`tests/test_html_sources.py:117-122`).
     It expects an immediate retry, so it must move the clock 61 s first. The
     spec did not list this test.
   - In `tests/test_nixarchy.py:39-47`, replace the two resets before and after
     `yield` with `nixarchy_options_cache.__init__()`. Without this,
     `test_missing_path_not_available` makes later tests get its error. Keep the
     same object: `sources/nixarchy.py:3` imports it by name.

   → verify by `pytest --no-cov tests/test_html_sources.py tests/test_nixarchy.py -m "not integration"`
   Deps: none
   Traps: `caches.py` is shared with upstream `mcp-nixos`, so keep the change
   small. No `# noqa` or `# type: ignore` (repo rule).
   Skills: none

2. **Wait in `NixarchyDocsCache`.** `mcp_nixos/caches.py:752-824`.
   - In `__init__` add `_failed_at` and `_failure: APIError | None`.
   - Move the source choice (`:808-818`) into `_load(self)`, which returns
     `(pages, origin)` and still wraps any error in `APIError`.
   - In `get_pages`, inside the lock: the same wait check as step 1, raising
     `APIError(str(self._failure))`. Put both `_load()` and the "no pages found"
     raise inside `try ... except APIError` that records time and error.
   - In `tests/test_nixarchy.py`, replace every `nixarchy_docs_cache.pages = None`
     and `.origin = ""` pair or line (`:162`, `:164-165`, `:197`, `:223-224`,
     `:231`, `:239-240`) with `nixarchy_docs_cache.__init__()`.
   - Tests in `tests/test_nixarchy.py`, with `MCP_NIXARCHY_DOCS` unset, `isdir`
     false and `mcp_nixos.caches.HTTP.get` mocked (not `_load`, which does not
     exist before the change): two failing calls make one request and give the
     same text; at 61 s a working download returns pages. Two threads with a
     slow failing request make one request and get the same error.

   → verify by `pytest --no-cov tests/test_nixarchy.py -m "not integration"`
   Deps: 1
   Traps: the error text must keep "rate limit" when that is the cause; the live
   test skips on those words (`tests/test_nixarchy.py:235-236`).
   Skills: none

3. **Record what is missing and warn.** `mcp_nixos/caches.py` (the docs cache)
   and `mcp_nixos/sources/nixarchy.py:24-73`.
   - Replace `self.pages` with one value:
     `self.manual: tuple[dict[str, tuple[str, str]], str] | None` (pages,
     warning or `""`). Add `self._tried_at = 0.0`, set just before `manual` is
     assigned on a successful load.
   - `get_pages` returns that tuple.
   - `_load_github` (`:777-797`) returns `(pages, missing)`. `missing` maps page
     id to file name, so step 4 can tell what an earlier attempt already has:
     - failed page: `missing[name[:-3]] = name`, then `continue`;
     - `llms.txt`: if `llms.status_code != 404`, call `raise_for_status()` and
       add it. On `requests.RequestException`, set `missing["llms"] = "llms.txt"`.
   - `_load` returns `(pages, missing, origin)`; `missing` is `{}` for the two
     local sources.
   - Add `@staticmethod _warning(missing) -> str`, `""` when nothing is missing,
     otherwise:
     `Warning: this nixarchy manual is incomplete (not downloaded: a.md, b.md). A later request will try again after about 10 minutes.`
     (file names sorted).
   - In both functions in `sources/nixarchy.py`:
     `pages, warning = nixarchy_docs_cache.get_pages()` and
     `note = f"\n\n{warning}" if warning else ""`. Append `note` to all four
     replies (`:37`, `:49`, `:64`, `:71`). It goes at the end so that the error
     reply still starts with `Error (NOT_FOUND)`.
   - `tests/test_nixarchy.py:221` reads `nixarchy_docs_cache.get_pages()[0]`.
   - Tests: with one page failing, all four replies name it. A failing
     `llms.txt` warns. A 404 `llms.txt` does not. A complete manual does not
     (the last two pass before the change; they guard behaviour).

   → verify by `pytest --no-cov tests/test_nixarchy.py -m "not integration"`
   Deps: 2
   Traps: `_load_dir` must stay as it is; a missing local `llms.txt` is fine.
   The warning promises a retry that only step 4 adds, so do not stop between
   steps 3 and 4.
   Skills: none

4. **Finish a partial manual.** `mcp_nixos/caches.py`.
   - Add `_COMPLETE_AFTER = 600.0` next to `_FAILURE_COOLDOWN` (`:329`).
   - At the start of `get_pages`:

     ```python
     if self.manual is not None:
         if self._completion_due(self.manual):
             self._complete()
         return self.manual
     ```

   - Add:

     ```python
     def _completion_due(self, manual: tuple[dict[str, tuple[str, str]], str]) -> bool:
         return bool(manual[1]) and time.monotonic() - self._tried_at >= _COMPLETE_AFTER

     def _complete(self) -> None:
         """Try to finish a partial manual; one caller downloads, the others do not wait."""
         if not self._init_lock.acquire(blocking=False):
             return
         try:
             old = self.manual
             if old is None or not self._completion_due(old):
                 return
             self._tried_at = time.monotonic()
             try:
                 pages, missing = self._load_github()
             except Exception:
                 return  # keep the partial copy and its warning
             if not pages:
                 return
             if missing:
                 pages = {**old[0], **pages}
                 missing = {k: v for k, v in missing.items() if k not in pages}
             self.manual = (pages, self._warning(missing))
         finally:
             self._init_lock.release()
     ```

     It calls `_load_github` directly, because only the GitHub copy can be
     partial. `origin` stays as it is. `if not pages` stops an empty page list
     from replacing a usable copy.
   - Tests in `tests/test_nixarchy.py`:
     - at 599 s no download; at 600 s, with the network fixed, no warning and all
       pages;
     - two attempts that each miss a different page give a complete manual;
     - page list failing at 600 s: partial pages and warning, no error;
     - two threads that are due together (start them with a `Barrier`), with the
       download held open: one returns the partial copy while the other is still
       downloading, and there is one attempt;
     - at 600 s the page list is `[]` and `llms.txt` is a 404: the old pages and
       the warning stay;
     - second check: after a failed completion at 600 s, call `_complete()`
       directly at 601 s; no new download.

   → verify by `pytest --no-cov tests/test_nixarchy.py -m "not integration"`
   Deps: 3
   Traps: `_init_lock` is a plain `Lock`, so nothing inside `_complete` may call
   `get_pages`. Release only in `finally`, and only after a successful acquire.
   Skills: none

5. **README.** `README.md:56-61`, under "nixarchy sources", add one sentence:
   "An incomplete GitHub copy of the manual carries a warning and is downloaded
   again later."
   → verify by `grep -n "incomplete GitHub copy" README.md`
   Deps: 4
   Traps: none
   Skills: none

## Post-merge

Nothing. No host is deployed by this change.

## Tests

Inside the dev shell (`nix develop`):

```bash
pytest --no-cov tests/test_nixarchy.py tests/test_main.py tests/test_html_sources.py -m "not integration"
run-tests
lint
typecheck
```

All must pass. `run-tests` includes live tests that need the network. It is the
first full run with the new wait: if a test outside the three files fails with a
repeated error, it needs the same `__init__()` reset. That would add a file to
`files:`, so the plan needs re-approval.

## Rollback

Revert the pull request. The change keeps no data on disk.

## Deviations

- 4: one extra test, `test_due_request_does_not_wait_for_the_lock`. The planned two-thread test still passed
  when the lock was made blocking, because the second request usually arrives after the timer is reset.
- 4: the check that a second caller does not download again is part of the failed-completion test.

## Evidence

- 1 red: `pytest --no-cov tests/test_html_sources.py tests/test_nixarchy.py -m "not integration"` → 5 failed, 58 passed (the five new cooldown tests)
- 1: the same command → 63 passed
- 2 red: `pytest --no-cov tests/test_nixarchy.py -m "not integration"` → 2 failed, 28 passed (the two manual cooldown tests)
- 2: the same command → 30 passed
- 3 red: `pytest --no-cov tests/test_nixarchy.py -m "not integration"` → 6 failed, 29 passed (warning tests, and the test that reads the new return value)
- 3: the same command → 35 passed
- 4 red: the same command, `pytest --no-cov tests/test_nixarchy.py -m "not integration"` → 5 failed, 35 passed (the five completion tests)
- 4: the same command → 40 passed
- 4 red: `pytest --no-cov tests/test_nixarchy.py -k does_not_wait_for_the_lock`, on a copy where the lock blocks → TimeoutError
- 5: `grep -n "incomplete GitHub copy" README.md` → line 61
- O1: `pytest --no-cov tests/test_html_sources.py tests/test_nixarchy.py -k "failed or waiting"` → passed; the waiting tests passed 12 times in a row
- O2: the same command → passed (the clock moves 61 s)
- O3: `pytest --no-cov tests/test_nixarchy.py -k "said_in_every_reply or llms_txt"` → passed
- O4: `pytest --no-cov tests/test_nixarchy.py -k "completed_after or add_up"` → passed
- O5: `pytest --no-cov tests/test_nixarchy.py -k "completion or do_not_wait or does_not_wait"` → passed
- All: `pytest tests -m "not integration"` → 517 passed; `pytest tests -m integration` → 79 passed, 1 skipped; ruff, mypy and `nix build` → exit 0

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run bbbea677-b244-458e-addf-f06e16b11e0a)
- codex-diff r1: not obtained (quota_exhausted, agent-mcp run e4bfcd0f-8a2a-4630-855e-917bc6afc658)
