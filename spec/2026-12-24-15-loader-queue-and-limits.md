---
status: approved
issue: 15
intent: intent/2026-12-24-15-loader-queue-and-limits.md
---

# Spec: finish the loader and listing faults from issue 15

Line numbers are for `main` at `a673b26`, after #16, #17 and #18.

## Decisions from the approved intent

- The unused Noogle types are removed, not reordered.
- An immediate retry after a short failure returns the stored error for up to
  60 s.
- Folders with more than 2000 entries still cannot be shown in full.

## Design

**1. Pause after a failure (O1, O2), `mcp_nixos/caches.py`.**

`NvfCache` (`:426`), `NixDevCache` (`:897`) and `NoogleCache` (`:943`) get the
behaviour `NixvimCache` already has (`:355-374`). Inside the lock:

1. If the last load failed less than `_FAILURE_COOLDOWN` (60 s) ago, raise a new
   `APIError` with the stored text. Nothing is downloaded.
2. Otherwise load. If that fails, store the time and the error, and raise it.

The time is taken when the load ends, so a slow failure still gives a full
pause, and requests already waiting get the stored error at once. All three
loaders already turn every failure into an `APIError`, so nothing else has to
be caught.

The current body of each loader moves unchanged into a `_fetch` method, as in
`NixvimCache`. Finished data is still published with one assignment.

**2. Noogle types (O4), `mcp_nixos/caches.py` and `sources/noogle.py`.**

`_builtin_types` goes away and `get_data()` returns only the list. Its four
callers (`noogle.py:171`, `:242`, `:353`, `:398`) drop the unused second value.
Tests that set or expect the types change with it.

**3. Listing limit (O3), `mcp_nixos/server.py:341-349`.**

`flake-inputs` and `store` accept 1 to 2000 for `type="ls"` as well as `read`.
The refusal has the same form as today: "Limit must be 1-2000 for store ls".
Everything else, including `flake-inputs` `type="list"`, keeps 1 to 100. The
default stays 500. These texts are updated:

- the `limit` parameter description (`server.py:277`)
- `mcp_nixos/skills/mcp-nixos/SKILL.md:49`
- `.pi/extensions/mcp-nixos.ts:184`

## Alternatives rejected

- **One shared base class for all loaders.** It would remove repeated lines, but
  also rewrite the Nixvim, Home Manager and nixarchy loaders, which work and
  were tested in #18. It would also make later upstream merges harder.
- **Raising the limit for every action.** Search replies would become very long,
  and nobody asked for it.
- **Paging through listings.** A new feature.

## Risks

- **A short failure lasts up to a minute for the user.** Accepted in the intent.
- **Tests affecting each other.** The loaders are shared objects, and many tests
  clear their data by hand. A test that makes a load fail could now make the
  next one fail too. A fixture resets the stored failure before each test.
- **Long replies.** A listing of 2000 entries is large, but only when asked for.
- **Upstream conflicts.** The same lines may change if upstream takes its version
  of these fixes (#13).

No host is affected until the pinned version is raised and deployed.

## Verification

Each new test must fail before its fix.

- **O1:** for each loader, four requests made together against a failing download
  cause one download and all get the same error. A fifth request inside the
  pause causes none.
- **O2:** for each loader, once the pause is over the next request downloads
  again, succeeds, and the result is kept.
- **O3:** `ls` for both actions accepts 101 and 2000 and refuses 0 and 2001. A
  folder with 600 entries is shown in full with `limit=2000`. `search` and
  `flake-inputs` `list` still refuse 101.
- **O4:** no `_builtin_types` or `builtinTypes` is left in `mcp_nixos/`, and the
  Noogle tests pass.
- **All:** offline tests, live tests, ruff, mypy and `nix build`.
