---
status: approved
issue: 13
author: olafkfreund
---

# Intent: send the generic fixes upstream as small PRs

Nothing is posted upstream (no PR, comment or issue) without the owner's
explicit OK for that PR. Approving this intent, spec or plan is not that OK.

## Problem

We found several general bugs in `utensils/mcp-nixos` and sent them as one PR,
[#217](https://github.com/utensils/mcp-nixos/pull/217). The maintainer closed it
on 2026-11-16 and asked for "smaller PRs, one fix each, rebased on current
`main`". This is the unfinished step 21 of
`plan/2026-10-02-1-mcp-nixarchy.md` (lines 347-349).

Upstream `main` is at `12760b8` (release v3.2.0) and still lacks the fixes below.
Our fork already has them, so only upstream users are affected today. The fork
also carries a difference from upstream until they are accepted.

The old commits (branch `origin/upstream/generic-fixes`) cannot just be
re-sent: `git apply --check` of each on `12760b8` passes only for `c2220a4` and
`34355b3`. The others tried (`d308aa3`, `0ad9ed6`, `807d23b`, `d577ed5`,
`04970cf`, `a8180ba`) fail and need rewriting by hand.

## Candidates, most to least likely to be accepted

The order is our judgement, based on what the maintainer wrote and how large and
risky each change is. File and line numbers are on upstream `12760b8`, under
`mcp_nixos/`.

| # | PR | Still missing upstream? (evidence) | What the maintainer said | Notes |
|---|---|---|---|---|
| 1 | Read `ELASTICSEARCH_URL`: setting the variable does nothing. | Yes. `config.py:15` hard-codes the search.nixos.org address. | Listed as welcome; "look good". | Tiny. `c2220a4` applies cleanly; its test fix `b6318de` does not, so redo that by hand. The only mention of the variable I found in upstream docs and tests is `RELEASE_NOTES.md:1148`. |
| 2 | Remove dead code: no user effect, only tidier code. | Yes. `validate_channel` (`sources/base.py:41`), `BASE_CHANNELS` (`config.py`) and `NIXVIM_META_BASE` (`config.py`) are only defined, re-exported (`server.py`, `sources/__init__.py`) or tested (`tests/test_server.py:699-709`). | Listed as welcome; "look good". | Deletions only. |
| 3 | Stats show `unavailable`, not `0`: a failed count looks like a real zero. | Yes. `sources/nixos.py:490-503`: a failed count becomes 0 and is printed as real. | Listed as welcome; "look good". | Small. |
| 4 | Lock the first load of the nix.dev and Noogle caches: requests arriving together can each download the same index. | Partly. `NixDevCache` and `NoogleCache` (`caches.py:655-728`) have no lock. NVF now has one (`caches.py:411`, `:571`), so drop it from this PR. | Listed as welcome; "look good". | Concurrency. |
| 5 | Nixvim failure cooldown: while the download fails, every request tries it again and waits. | Yes. `caches.py:343-395` raises on failure and remembers nothing, so the next request downloads again. | Listed as welcome; "look good". | Concurrency. Squash in the part of `ea55d97` that raises a fresh error. |
| 6 | Shared HTTP session with retries: one passing server error (502, 503, 504) fails the request. | Yes. Sources call `requests.get/post/head` directly, e.g. `sources/base.py:85`, `sources/wiki.py:153`, `caches.py:709`. | Listed as welcome; "look good". | Largest diff, mostly test mocks, and it changes behaviour of every request. Squash in `ea55d97`: no retry on slow reads, ignore `Retry-After` (a worker could otherwise sleep while holding a lock). |
| 7 | `flake-inputs` over HTTP needs `MCP_NIXOS_ALLOW_FLAKE_INPUTS=1`: an HTTP client can make the server run Nix on a server directory of the client's choosing (one with a `flake.nix`), then list and read that flake's inputs. | Yes. `server.py:468-470` passes `source` on with no transport check; the variable appears nowhere in `mcp_nixos/`. | "a good idea". | Security. Breaks current HTTP users of this action until they set the variable. Must not include the cwd/`$HOME` rule. Upstream's user docs (e.g. the variable table in `website/usage.md`) need the new variable. |
| 8 | `flake-inputs ls` honours `limit`: the caller asks for a short list and gets every entry. | Yes. `server.py:491` does not pass `limit`; `sources/flake_inputs.py:225` lists every entry. | Not in the welcome list. Said the `limit != 20` trick should be a `None` default or sentinel, so an explicit `limit=20` is kept (non-blocking). Copilot flagged the same. | The old commit needs that change. `store ls` has the same trick upstream (`server.py:519`). |

Not candidates:

- **NVF options page.** The maintainer says it was fixed by #218 (in v3.1.1) and
  asked us to drop our commit.
- **Limit `flake-inputs` to flakes under cwd or `$HOME`.** Rejected: it blocks
  `/etc/nixos`. "please don't restrict stdio".

## Proposed outcome

- **O1.** Each candidate the owner picks is ready as its own branch on current
  upstream `main`, holding one fix, its test, and any user docs it changes.
- **O2.** Each branch passes ruff, mypy and the unit tests before the owner is
  asked about it.
- **O3.** The owner sees the diff and the PR text, and says yes or no, before
  each PR is opened.
- **O4.** Each candidate ends up recorded as opened (with link), accepted,
  rejected or skipped.

## Affected users and systems

- Upstream `utensils/mcp-nixos` users and its maintainer (`jamesbrink`).
- Our fork: nothing changes now; later upstream syncs get easier.

## Constraints

- Nothing posted upstream without the owner's explicit OK for that PR.
- One fix per PR, based on upstream `main` at the time, not on our fork.
- No nixarchy-specific code, names or `plan/` files in upstream branches.
- No path restriction for `flake-inputs` over stdio.
- Heavy work (concurrency, security), so intent, spec and plan are each approved.

## Open questions

1. Which candidates to send? Suggestion: 1 to 6, then 7 and 8.
2. One at a time, or several together? Suggestion: send 1 first and wait to see
   how it is received. Several PRs touch `tests/test_main.py` or `caches.py`, so
   later ones may need a rebase.

Whether our own fork keeps its cwd/`$HOME` rule is decided in issue #10.
