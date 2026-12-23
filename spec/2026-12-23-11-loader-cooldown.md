---
status: approved
issue: 11
intent: intent/2026-12-23-11-loader-cooldown.md
---

# Spec: wait after a failed load, and finish a partial manual

## Design

Two changes in `mcp_nixos/caches.py`, and a warning line in
`mcp_nixos/sources/nixarchy.py`. No new settings, dependencies or threads.

### 1. A 60 s wait after a failed load

The Nixvim cache already does this: it records the time and the error, and
repeats the error for 60 s without downloading (`caches.py:329`, `:353-372`).
The check is inside the lock, so requests that were waiting get the same answer.

Copy that pattern, using the same `_FAILURE_COOLDOWN`, into:

- `HtmlOptionsCache.get_options` (`caches.py:661-675`). This covers Home
  Manager, nix-darwin and the nixarchy options, because
  `NixarchyOptionsCache` only replaces the download step (`:699`, `:705`).
- `NixarchyDocsCache.get_pages` (`caches.py:799-824`).

One difference from Nixvim: these loaders can fail with `APIError` or with
`DocumentParseError` (`utils.py:290`, `caches.py:672`). Both are recorded, and
a new error of the same type with the same text is raised during the wait. The
text is what users see (`sources/base.py:234-260`), so "rate limit" stays in it.

The Nixvim code itself is not touched.

### 2. An incomplete manual

This applies only to the GitHub copy. A local copy either reads fully or fails
(`caches.py:765-775`), and a missing local `llms.txt` stays fine.

**What counts as missing.** `_load_github` (`caches.py:777-797`) returns the
pages and also the names it could not download:

- a manual page whose download fails;
- `llms.txt` whose download fails. A 404 means the file does not exist and does
  not count.

One broken page still does not hide the others. If no page at all was
downloaded, it is a failed load, as today.

**The warning.** The cache keeps the pages and the warning text together, in one
value that is replaced in one step, and `get_pages` returns both. A request can
then never pair old partial pages with an empty warning. The warning is like:

> Warning: this nixarchy manual is incomplete (not downloaded: voice.md). A
> later request will try again after about 10 minutes.

It is added to all four replies: search results, "no pages found", a page, and
"page not found" (`sources/nixarchy.py:37`, `:40`, `:64`, `:71`). A complete
manual gives the same replies as today.

**Completing it.** The first request 10 minutes or more after the last attempt
downloads the manual again, the same way as the first time.

- That request waits for the download.
- Only one request can do it. A due request tries the existing lock without
  waiting (`acquire(blocking=False)`). If the lock is taken, it returns the
  partial copy at once. If it gets the lock, it checks again that the download
  is still due, records the time, downloads, and releases the lock in a
  `finally` block.
- If nothing is missing, the new copy replaces the old one and the warning goes.
- If some downloads fail again, keep the old pages and add the new ones (new
  text wins). A page counts as missing only if neither attempt has it. So a
  flaky network still finishes the manual in the end.
- If the whole attempt fails (for example, the page list is refused), keep the
  partial copy and its warning. No error is shown. The next attempt is 10
  minutes later.

### README

Add one sentence under "nixarchy sources": an incomplete GitHub copy of the
manual carries a warning and is downloaded again later.

### Test setup

The caches are shared by the whole process. Today's test fixtures clear only the
data and origin (`tests/test_nixarchy.py:43-47`, `:162-165`, `:197`, `:223-224`,
`:231`, `:239-240`). With the wait, one test that fails on purpose
(`test_missing_path_not_available`, `:148`) would make later tests get its error
for 60 s. The fixtures must reset the existing cache object by calling its
`__init__()`. Assigning a new object would not work, because
`sources/nixarchy.py:3` imports the object by name. The `pages = None` lines and
the check of `.pages` at line 221 change to fit the new single value.

## Alternatives rejected

- **A shared cooldown helper or base class, also used by Nixvim.** Less repeated
  code, but it edits code shared with upstream `mcp-nixos`, for about ten lines
  saved. Upstream has `HtmlOptionsCache` with no wait.
- **Treat an incomplete manual as a failed load.** Rejected by the owner: one
  broken page would hide the whole manual.
- **Download only the missing pages.** It saves the one GitHub API call per
  attempt, but needs the page addresses stored and a second download path. At
  one attempt per 10 minutes that is at most 6 calls an hour.
- **Complete the manual in a background thread.** No request would wait, but it
  adds a thread and its lifecycle to a server that has none for loading.
- **Put the warning into the "source" text.** The "no pages found" and "page not
  found" replies do not show the source.
- **A wait that grows, or settings for the times.** Not asked for.

## Risks

- **GitHub's limit is not fully protected by the 60 s wait.** If the page list
  works but every page and `llms.txt` fail, each attempt is a failed load and
  uses one API call. With a request every minute that is 60 an hour, the whole
  limit measured in the intent. It needs the API to work while the download host
  fails for a long time. The 60 s wait is the accepted choice, so this spec
  keeps it.
- **One request every 10 minutes can be slow** while the manual is incomplete.
  Each download may wait up to 30 s (`caches.py:780-793`), one after another.
  The first load already behaves this way.
- **After a failure, a request that would now succeed must still wait for the
  60 s to end.** A network that recovers after 5 s is noticed after 60 s. This also applies when a
  user fixes a broken `options.json`.
- **Mixed versions.** A completed manual may keep a page from the earlier
  attempt, if it failed the second time. It is at least 10 minutes older.
- **Upstream syncs.** `HtmlOptionsCache` changes, so a future merge may need a
  small manual fix there.
- Nothing is deployed to any host by this change.

## Verification

All checks are offline unit tests with mocked HTTP. The clock is controlled by
patching `mcp_nixos.caches.time.monotonic`, as `tests/test_main.py:237-259` does.

- O1: for each of the four loaders, two calls after a failed load make one
  download attempt and give the same error. Cover both error types. A second
  test starts two threads with a slow failing download (like
  `_concurrent_first_load`, `tests/test_main.py:188`), with the real clock, and
  expects one attempt.
- O2: move the clock past 60 s and make the download work. The next call returns
  data.
- O3: with one page failing, all four replies contain the warning. A failing
  `llms.txt` warns; a 404 `llms.txt` does not; a complete manual does not.
- O4: before 10 minutes, no new download. After it, with the network fixed, the
  warning is gone and all pages are there. Also: two attempts that each miss a
  different page give a complete manual.
- O5: after 10 minutes, with the page list failing, the reply still has the
  partial pages and the warning, and no error. During a completion that is held
  open, a second request returns the partial copy without waiting. Two threads
  that are both due at the same moment make one download attempt.

Run `pytest tests/test_nixarchy.py tests/test_main.py tests/test_html_sources.py`,
then `run-tests`, `lint` and `typecheck` in the dev shell. The work is heavy
(concurrency), so for each heavy step the plan must record a test that failed
before the fix. Some tests only guard today's behaviour (such as "a complete
manual has no warning") and pass before the change.

Not included: the NVF, nix.dev and Noogle loaders, which the intent leaves for a
separate issue.
