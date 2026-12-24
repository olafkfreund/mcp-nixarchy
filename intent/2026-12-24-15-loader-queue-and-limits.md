---
status: approved
issue: 15
author: olafkfreund
---

# Intent: finish the loader and listing faults from issue 15

The timeout fault in issue 15 has its own pull request (#17) and is not part of
this task. Line numbers below are for v3.3.0.

## Problem

**1. During an outage, NVF, nix.dev and Noogle requests queue up.**

- These loaders do not remember that a download failed
  (`mcp_nixos/caches.py:424`, `:830`, `:876`), so each waiting request tries
  again, one after another, inside the lock.
- Measured with a fake download that fails after 0.5 s: four requests made
  together finished after 0.5, 1.0, 1.5 and 2.0 s, with four downloads, for each
  of the three loaders. Real downloads may wait up to 60 s each.
- Nixvim already answers with the same error for 60 s after a failure. Issue 11
  (#18) does this for Home Manager, nix-darwin and the nixarchy loaders.

**2. Long directory listings cannot be shown in full.**

- `flake-inputs` and `store` listings show 500 entries by default, but an
  explicit limit above 100 is refused with "Limit must be 1-100"
  (`mcp_nixos/server.py:348-349`).
- The reply says "showing 500 of N", but nothing the user can pass shows the
  rest. Reading a file already accepts up to 2000.

**3. Noogle publishes its data before the built-in types.**

- A request arriving between the two assignments (`caches.py:901-902`) gets
  empty types. Reproduced.
- It has no effect today: all four callers discard the types
  (`mcp_nixos/sources/noogle.py:171`, `:242`, `:353`, `:398`).

## Proposed outcome

- **O1.** After a failed NVF, nix.dev or Noogle load, further requests within 60 s
  get the same error at once, with no new download. This includes requests
  already waiting for that load.
- **O2.** After those 60 s the next request tries again, and a success works as it
  does today, with no restart.
- **O3.** `flake-inputs` and `store` listings accept an explicit limit up to 2000,
  the same as reading a file. Other actions keep their limit of 100.
- **O4.** No request can receive Noogle data with the types missing because
  another request is still loading.

## Affected users and systems

- Anyone using the `nvf`, `nix-dev` or `noogle` sources during an outage.
- Anyone listing a large folder in `/nix/store` or a flake input.

## Constraints

- Successful replies and error texts stay as they are.
- Use the 60 s pause that already exists. No new setting and no new dependency.
- Start the code after #16 and #18 are merged: they change the same lines.

## Open questions

1. The Noogle types are never used. Remove them, or fix the order?
   Recommended: remove them, which satisfies O4 with less code.
2. After a short network failure, an immediate retry returns the stored error for
   up to a minute. This is what #18 does. Recommended: accept it here too.
3. Folders with more than 2000 entries still cannot be shown in full.
   Recommended: accept that; paging would be a new feature.
