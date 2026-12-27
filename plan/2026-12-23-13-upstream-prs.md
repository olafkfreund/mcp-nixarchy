---
status: approved
issue: 13
spec: spec/2026-12-23-13-upstream-prs.md
tiers:
  1: "standard — new config behaviour with its own test"
  2: "standard — about 50 deleted lines in five files, checked by lint, mypy and tests"
  3: "standard — local change to one function with a new test"
  4: "heavy — concurrency (locks and a failure pause)"
  5: "heavy — concurrency (failure pause on a shared loader)"
  6: "heavy — changes every network request, including retries under locks"
  7: "heavy — security (stops HTTP clients running Nix on server folders)"
  8: "standard — changes the default of one argument, covered by tests"
reviewers:
  - codex (plan)  # owner's policy; one read-only review of this draft
  - codex (diff)  # owner's policy; one read-only review of each PR's diff before the owner sees it
files:            # in this repository; the upstream files are named in each step
  - plan/2026-12-23-13-upstream-prs.md
dependencies: []
---

# Plan: send the generic fixes upstream as small PRs

Eight small PRs to `utensils/mcp-nixos`, one fix each. PR 1 goes first and
alone. PRs 2 to 8 start only after the owner has seen how PR 1 is received and
says to go on. Step numbers are PR numbers. The manager does all steps.

**Approving this plan is not permission to post.** Each PR needs the owner's
explicit yes on its diff and text before its branch is pushed or the PR opened.
Every later push to an open PR (also a
rebase) needs a new yes on the new diff. The same applies to any upstream
comment or reply.

## Where things live

- **Code:** one branch per PR, cut from `upstream/main`, in a git worktree
  outside this checkout. Nothing is merged into this repository.
  `git fetch upstream && git worktree add -b <branch> <new-dir> upstream/main`
- **File list:** this plan's `files:` covers only this repository. Each step
  names the upstream files it may change. A further file is noted under
  `## Deviations`.
- **Evidence and status:** under `## Evidence` here, committed on this task's
  branch (`chore/13-upstream-prs`). That section can change without a new
  approval. The status list is also posted on issue #13 as states change.
- **Old commits:** on `origin/upstream/generic-fixes`. Use them as a reference.
  Only `c2220a4` and `34355b3` apply to `12760b8`, and both still need edits.

## Per PR

1. Cut the branch from that day's `upstream/main`. Line numbers below are for
   `12760b8` (v3.2.0); check them again.
2. Write the test first and run it. It must fail (PR 2 has no new test). Then
   make the change.
3. In `nix develop`, all must pass:
   `ruff check mcp_nixos/ tests/`, `ruff format --check mcp_nixos/ tests/`,
   `mypy mcp_nixos/`, `pytest tests/ -m "not integration"`.
   The last gave 463 passed on untouched `12760b8`.
4. Commit with the title given in the step (Conventional Commits). No `# noqa`
   or `# type: ignore`. Do not edit `RELEASE_NOTES.md`. No nixarchy code,
   names or `plan/` files. Then `git log upstream/main..HEAD` and
   `git diff upstream/main...HEAD --stat` show only this fix.
5. Get the codex diff review and record its findings.
6. Show the owner the diff, commit message, PR title and body, and results.
   Stop. The branch stays local.
7. On yes: push the branch to `origin` (our public fork), then
   `gh pr create -R utensils/mcp-nixos --base main --head olafkfreund:<branch>`.
   Record the link. There is no upstream PR template.

A failing upstream integration test (live APIs) is reported, not worked around.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 Each candidate is its own branch on current upstream `main`: one fix, its test, its user docs | Per PR step 4, output in Evidence | pre-merge |
| O2 Each branch passes ruff, mypy and unit tests before the owner is asked | Per PR step 3, output in Evidence | pre-merge |
| O3 The owner sees diff and text and answers before each PR is opened | The yes or no, dated, in Evidence before `gh pr create` | pre-merge |
| O4 Each candidate is recorded as opened, accepted, rejected or skipped | Status list in Evidence has a final state for all eight | pre-merge |

"Merge" here means merging this task in our repository.

## Steps

1. **`fix: honour ELASTICSEARCH_URL`** (branch `fix/13-elasticsearch-url`).
   `mcp_nixos/config.py:15`:
   `NIXOS_API = (os.environ.get("ELASTICSEARCH_URL") or "https://search.nixos.org/backend").rstrip("/")`.
   Add the variable to the tables in `website/usage.md` (Environment Variables)
   and `AGENTS.md` (Configuration). Test in `tests/test_main.py`: import
   `config` in a subprocess and check `NIXOS_API`, once with
   `http://localhost:9200/` set and once with it empty (public address). PR text
   says: anyone who already has this variable set for another program will now
   have it used.
   → verify by `pytest tests/test_main.py` and Per PR step 3.
   Deps: none
   Traps: `c2220a4` applies but is wrong for an empty value, and its test uses
   `importlib.reload`, which replaces `APIError` for later tests. Take the test
   form from `b6318de`.
   Skills: none

2. **`refactor: remove unused validate_channel and constants`**
   (`refactor/13-dead-code`). Delete `validate_channel`
   (`mcp_nixos/sources/base.py:41`), `BASE_CHANNELS` and `NIXVIM_META_BASE`
   (`config.py:19`, `:62`), their re-exports (`server.py:43,60,140,687,694,735`,
   `sources/__init__.py:14,125`) and the import and tests in
   `tests/test_server.py` (line 19, around 699-709).
   → verify by
   `grep -rnE 'validate_channel|BASE_CHANNELS|NIXVIM_META_BASE' mcp_nixos tests`
   finds nothing, and Per PR step 3.
   Deps: 1 opened and the owner says go on
   Traps: deletions only
   Skills: none

3. **`fix: show unavailable for a failed stats count`**
   (`fix/13-stats-unavailable`). `mcp_nixos/sources/nixos.py:490-503`: each
   count calls `raise_for_status()` and reads `int(resp.json()["count"])`; on
   any exception it is `None` and prints as `unavailable`. Return the existing
   error only if both are `None`; a real zero prints `0`. Test in
   `tests/test_main.py`: `test_stats_nixos_reports_failed_count_as_unavailable`,
   plus two cases: both requests fail gives the error, and a count of 0 prints
   `0`.
   → verify by that test (red first) and Per PR step 3.
   Deps: 1 opened and the owner says go on
   Traps: the old `04970cf` calls `HTTP.post`, which only exists after PR 6; use
   `requests.post`.
   Skills: none

4. **`fix: serialize first load of the nix.dev and Noogle caches`**
   (`fix/13-cache-locks`). `mcp_nixos/caches.py:655-728`, `NixDevCache` and
   `NoogleCache`: add `_FAILURE_COOLDOWN = 60.0` to the module and a
   `threading.Lock` to each class. Inside the lock: check the cache again; if a
   load failed under 60 s ago, raise a new `APIError` with the stored message;
   else load, and on failure store the time and message. In Noogle set
   `_builtin_types` before `_data`. NVF already has a lock: leave it. Tests in
   `tests/test_main.py`: `test_nixdev_cache_serializes_first_load`,
   `test_noogle_cache_serializes_first_load`, and for each, two waiting
   requests on a failing load cause one download. Each of those two then moves
   the stored failure time back more than 60 s and checks that a second
   download happens and succeeds.
   Add an autouse fixture in `tests/conftest.py` (it needs `import pytest`) that
   clears the stored failure on `nixdev_cache` and `noogle_cache`.
   → verify by the four tests (red first) and Per PR step 3.
   Deps: 1 opened and the owner says go on
   Traps: without that fixture one test's failure leaks into the next; a trial
   gave 11 failures in `tests/test_server.py`, and 0 with it. Mock
   `mcp_nixos.caches.requests.get`, not `HTTP.get` as `0ad9ed6` does. If PR 5
   merged first, reuse its constant.
   Skills: none

5. **`fix: add a failure cooldown to the Nixvim loader`**
   (`fix/13-nixvim-cooldown`). `mcp_nixos/caches.py:324-395`, `NixvimCache`:
   move the chunk loop into `_fetch()`; inside the existing lock, if it failed
   under `_FAILURE_COOLDOWN` (60.0) ago raise `APIError(<stored message>)` as a
   new object, without downloading; store the failure on `APIError` and clear it
   on success. Test in `tests/test_main.py`:
   `test_nixvim_cache_failure_cooldown` (second call inside 60 s downloads
   nothing; after 61 s it tries again).
   → verify by that test (red first) and Per PR step 3.
   Deps: 1 opened and the owner says go on
   Traps: `807d23b` re-raises the stored object; `ea55d97` fixes that. Mock
   `requests.get`, not `HTTP.get`. If PR 4 merged first, reuse its constant and
   extend its fixture if a test needs it.
   Skills: none

6. **`fix: retry transient server errors with a shared HTTP session`**
   (`fix/13-http-retries`). In `mcp_nixos/utils.py` add one `requests.Session`
   named `HTTP`, mounted for `https://` and `http://` with
   `Retry(total=2, read=False, backoff_factor=0.3, status_forcelist=(502, 503, 504),
   allowed_methods=None, raise_on_status=False, respect_retry_after_header=False)`.
   Use it for every `requests.get/post/head` in `caches.py`, `utils.py` and
   `sources/`. Move the test mocks (`tests/test_server.py`, `test_tools.py`,
   `test_nvf.py`, `test_html_sources.py`, and any added by PRs 3 to 5) to the
   session. Tests with a local server:
   `test_http_session_retries` (503 with `Retry-After: 30`, then 200; it
   finishes in a few seconds) and `test_http_session_no_read_retry` (a slow
   answer raises `requests.Timeout` and the server saw one request). PR text says: POSTs are retried too (all are searches or counts),
   and an unreachable host can take about three times as long to report.
   → verify by
   `grep -rnE 'requests\.(get|post|head)\b' mcp_nixos tests` finds nothing;
   `unshare -rn sh -c 'ip link set lo up; pytest tests/ -m "not integration"'`
   passes with no network; Per PR step 3.
   Deps: 3, 4 and 5 merged or closed
   Traps: keep `read=False`. With `read=0` a slow answer raises
   `ConnectionError`, so the existing `except requests.Timeout` messages stop
   working (tried locally). A mock left on `requests.*` no longer intercepts and reaches the live
   network. `d308aa3` needs the retry settings from `ea55d97`; do not send
   `ea55d97`'s folder check.
   Skills: none

7. **`fix: require opt-in for flake-inputs over HTTP`**
   (`fix/13-flake-inputs-http`). `mcp_nixos/server.py:468`, first thing in the
   `flake-inputs` branch: if
   `os.environ.get("MCP_NIXOS_TRANSPORT", "").strip().lower() == "http"` and not
   `env_bool("MCP_NIXOS_ALLOW_FLAKE_INPUTS")`, return an error naming the
   variable. No folder or path rule. Tests in `tests/test_flake_inputs.py`:
   `test_disabled_over_http_without_flag` (include `HTTP` as a value),
   `test_http_with_flag_passes_through`. Docs: the same two tables as PR 1, one
   line each on `flake-inputs` in `website/usage.md` and
   `mcp_nixos/skills/mcp-nixos/SKILL.md`. PR text says: HTTP users of this
   action must now set the variable; a server started over HTTP without
   `MCP_NIXOS_TRANSPORT` is not covered.
   → verify by both tests (the first red before the fix) and Per PR step 3.
   Deps: 1 opened and the owner says go on
   Traps: take only the transport check from `d577ed5`, not its cwd/`$HOME`
   rule.
   Skills: none

8. **`fix: honour limit in flake-inputs ls`** (`fix/13-flake-ls-limit`).
   In `mcp_nixos/server.py`: `limit` (line 269) becomes `int | None = None`.
   For `flake-inputs` and `store` with `read` or `ls`: `None` means 500, and 1 to
   2000 is accepted. Everywhere else: `None` means 20, and 1 to 100. Replace the
   validation at 329-336 and the `limit == 20` / `!= 20` checks (480, 519, 525);
   pass the limit to `_flake_inputs_ls` (491).
   `mcp_nixos/sources/flake_inputs.py`: `_flake_inputs_ls` takes `limit`, prints
   directories first and adds `showing N of M` when it cuts (as `34355b3` does).
   Update the `limit` text in `server.py`, `SKILL.md` (line 47) and
   `.pi/extensions/mcp-nixos.ts:184`. Tests in `tests/test_flake_inputs.py`:
   `test_ls_honours_limit` (over 500 entries: explicit 20 gives 20, none gives
   500); rewrite `test_flake_inputs_read_default_limit_is_500` (line 454) to omit
   `limit`. Also, for both `store ls` and `flake-inputs ls` (listing function
   mocked): 2000 is accepted, 2001 is rejected; and for `store ls` an explicit 20
   stays 20 and no limit gives 500. PR text says: the default is now "none"; anyone sending `limit=20`
   to get 500 lines should omit it; an explicit 20 is now kept for `store` and
   `flake-inputs read`; `ls` shows at most 2000 entries.
   → verify by those tests (`test_ls_honours_limit`, the 2000 case and the
   `store ls` explicit 20 case red first) and Per PR step 3.
   Deps: 7 merged or closed
   Traps: `34355b3` applies but keeps the `limit != 20` trick the maintainer
   asked us to drop. The search calls need an `int`, not `None` (mypy).
   Skills: none

Other overlaps need only a rebase by whoever merges second: PRs 1, 3, 4, 5 and
6 add tests to `tests/test_main.py`; 1 and 7 share two doc tables; 1 and 2 both
edit `config.py`.

## Tests

Per PR step 3, plus the check named in each step.

## Rollback

Before a yes: remove the worktree and delete the local branch. After opening:
with the owner's yes, close the PR and delete the branch on `origin`. Our fork's
`main` and our hosts are never changed by these branches. A merged upstream PR
can only be undone by a new upstream PR, which also needs a yes.

## Deviations

- PR 6 is prepared before PRs 3 to 5. On 2026-12-24 the owner approved "the next
  upstream PR (shared connection with retries)" by name. PRs 3 to 5 touch some
  of the same lines and will be cut after PR 6 is settled.
- PR 6 has one test more than planned: when every attempt fails, callers still
  get the last response.
- PR 6 uses a small `Retry` subclass. Copilot's review of #238 showed that
  urllib3 drops a read timeout in the body of a 502, 503 or 504 and retries.
  Two tests more: a stalled error is not retried, a cut-off one still is.

## Evidence

### PR status

States: not started, ready for owner, opened (link), accepted, rejected
(reason), skipped (reason).

- PR 1: rejected (https://github.com/utensils/mcp-nixos/pull/234, closed 2026-12-24: the variable was removed on purpose in v1.0.0, its name can clash with other programs, and the search.nixos.org login would be sent to the custom address; a namespaced `MCP_NIXOS_*` option may be proposed in an issue)
- PR 2: not started
- PR 3: opened (https://github.com/utensils/mcp-nixos/pull/241, commit 7c25d04 on e100dba)
- PR 4: not started
- PR 5: not started
- PR 6: accepted (merged 2026-12-25, https://github.com/utensils/mcp-nixos/pull/238, commits 151c7c9, 66b203c and 7ebf02e on ec266c0)
- PR 7: not started
- PR 8: not started

### Step evidence

One `- <n>:` line per step (command → result, with the branch commit), a
`- <n> red:` line for steps 4 to 7, the owner's answer, and `- O<n>:` lines.

- 1 red: `pytest tests/test_main.py -k elasticsearch` → 1 failed, 1 passed (the set address was ignored)
- 1: `pytest tests/ -m "not integration"` on 0729897 → 465 passed; ruff check, ruff format and mypy → exit 0
- 1 owner: "yes to all three" on the diff and PR text, 2026-12-24
- 6 red: `pytest tests/test_main.py -k http_session` with a plain session → 3 failed, 1 passed
- 6: `pytest tests/ -m "not integration"` on 3ed4148 → 468 passed, also with no network (`unshare -rn`)
- 6: `pytest tests/ -m integration` → 78 passed; ruff check, ruff format and mypy → exit 0
- 6: `git grep -nE 'requests\.(get|post|head)\b' -- mcp_nixos tests` → no match
- 6: rebased on ec266c0 after #237 merged; only the import lines conflicted, and the added and removed lines equal the approved diff
- 6: `pytest tests/ -m "not integration"` on 151c7c9 → 486 passed, 1 skipped; `pytest tests/ -m integration` → 78 passed; ruff check and mypy → exit 0; ruff format flags only `website/usage.md`, which the PR does not touch
- 6 red: `pytest tests/test_main.py -k http_session` on 151c7c9 with the stalled-error test → 1 failed, 5 passed
- 6: on 66b203c `pytest tests/ -m "not integration"` → 488 passed, 1 skipped; `pytest tests/ -m integration` → 78 passed; ruff check and mypy → exit 0
- 6 owner: "yes to all approved" on the diff and PR text, to post once #237 is merged, 2026-12-24
- 6 owner: "do what is recommended and finish this.approved" on the fix diff, the new PR text and the reply to Copilot, 2026-12-25
- 6: on 7ebf02e (Copilot asked to read the failed response in parts) peak memory with a 20 MB error body 25.5 MB → 0.4 MB; `pytest tests/ -m "not integration"` → 488 passed, 1 skipped; `pytest tests/ -m integration` → 78 passed; ruff check and mypy → exit 0
- 6 owner: "yes approved and continue" on the 7ebf02e diff and the second reply to Copilot, 2026-12-25
- 3 red: `pytest tests/test_main.py -k failed_count` without the fix → 3 failed, 2 passed (2026-12-25)
- 3: `pytest tests/ -m "not integration"` on 080cd07 → 499 passed; live stats tests → 9 passed; ruff and mypy → exit 0. 7c25d04 changes one test value: 5 passed, and 1 failed with `raise_for_status()` removed
- 3 owner: "yes to all approved" on the diff and PR text, 2026-12-26, and "go", 2026-12-27; the test value changed after that, from the Codex review

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run 9b92ec0e-131f-47f7-b9f9-4f2493a6936c)

`codex (diff)` gets one round per PR.
- codex-diff r1: not obtained for PR 1 (quota_exhausted, agent-mcp run 5a9159d6-b5e0-4fa3-9919-8e1581979482)
- codex-diff r2: not obtained for PR 6 (quota_exhausted, agent-mcp run dee51ea9-34a3-457a-90f6-40940e98f47a)
- codex-diff r3: not obtained for PR 6 (quota_exhausted, agent-mcp run 86e93262-4587-42b1-b86a-25e5f6676892)
- codex-diff r4: 1 findings
- codex-diff r4 F1 PR 3: the HTTP-error test passes without `raise_for_status()` because its body has no count => fixed in 7c25d04
