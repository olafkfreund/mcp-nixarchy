---
status: approved
issue: 11
author: olafkfreund
---

# Intent: stop retry storms and silent partial manuals in the data loaders

## Problem

The server downloads some data once and keeps it in memory. A lock makes sure
only one request downloads at a time. There are two faults.

**1. A failed download is retried by every request.**

Issue 11 names only the nixarchy loaders. Home Manager and nix-darwin are included
because the nixarchy options loader shares their loading code.

- This affects Home Manager, nix-darwin and the nixarchy options
  (`mcp_nixos/caches.py:661-675`; nixarchy options reuse that code, `:699-746`)
  and the nixarchy manual (`:799-824`). Nothing records that a load failed.
- Waiting requests then try one after another, each inside the lock. In a mock
  with a 0.5 s failing load, four requests made together finished after 0.5,
  1.0, 1.5 and 2.0 s.
- Each web request may wait up to 30 s, and failed connections are retried
  (`mcp_nixos/utils.py:19-31`). So the real queue can be far longer.
- The Nixvim loader already avoids this: after a failure it answers with the
  same error for 60 s without downloading (`caches.py:329`, `:353-372`).

**2. A partly downloaded manual is kept as if it were complete.**

- When the manual comes from GitHub, a page that fails to download is skipped
  without a message (`caches.py:785-789`). `llms.txt` is too (`:791-796`).
- The result is kept until the server restarts (`:822`). The reply names the
  source, not that pages are missing (`mcp_nixos/sources/nixarchy.py:40`,
  `:71`). The "no pages found" and "page not found" replies do not even name the
  source (`:37`, `:64`), so a page that failed to download looks as if it does
  not exist.
- In a mock where 4 of 5 pages failed, one page was kept. After the fake
  network recovered, no new request was made. If every page fails but
  `llms.txt` works, the whole "manual" is that one file.
- This does not happen when nixarchy is installed, because the manual is then
  read from `/etc/nixarchy/docs` (`caches.py:812-813`).

**GitHub's rate limit.** Without a login, GitHub's API allowed this machine 60
calls per hour, and none were left when checked on 2026-12-23. The manual makes
one such API call, to list the pages (`caches.py:780`). If that is refused, the
whole load fails and fault 1 applies. The pages themselves are downloaded from
other addresses, so this limit is unlikely to be what causes fault 2.

Retrying uses up this limit. Each attempt to load or complete the GitHub manual
makes that one call, so one attempt every 60 s during steady use is the whole 60
per hour. A page that stays broken would cause exactly that.

## Proposed outcome

- **O1.** After a failed load of Home Manager, nix-darwin, nixarchy options or
  the nixarchy manual, further requests within a short wait get the error at
  once, with no new download. This includes requests already waiting for that
  load.
- **O2.** After that wait, the next request tries again, and a success works as
  it does today, with no restart.
- **O3.** A user is never given an incomplete manual without being told that it
  is incomplete. This includes the "no pages found" and "page not found" replies.
- **O4.** A manual that loaded incompletely is completed later without a server
  restart.
- **O5.** A failed attempt to complete the manual keeps the partial one in use,
  with its warning. It never turns into an error.

## Affected users and systems

- Anyone using the `home-manager`, `darwin`, `nixarchy` or `nixarchy-docs`
  sources of this server.
- The GitHub path matters for machines without nixarchy installed, and for
  anyone who has no `/etc/nixarchy` copy and no override variable set.

## Constraints

- One broken page must not hide the rest of the manual (the intent of the
  comment at `caches.py:789`).
- Error text must still say "rate limit" when that is the cause: a live test
  skips on those words (`tests/test_nixarchy.py:235-236`).
- A failed load can raise `DocumentParseError` (HTML fetch or parse,
  `utils.py:290`) or `APIError` (no options found, `caches.py:672`; both nixarchy
  loaders). All need the wait, and callers should see the same errors as today.
- Retries must not use up GitHub's hourly limit by themselves.
- The change is inside a lock, so it is heavy work (concurrency). Checks must
  run offline with mocks.
- `caches.py` is shared with upstream `mcp-nixos`. Upstream has no wait for
  these loaders or for Nixvim, so a small change keeps later syncs easier.

## Open questions

1. How long should the wait be? Suggested: 60 s, as for Nixvim, after a failed
   load. A longer wait, such as 10 minutes, before trying to complete a partial
   manual, because of GitHub's limit.
2. For an incomplete manual, which do you want?
   (a) serve it with a warning and try again later (suggested), or
   (b) treat it as a failed load and serve nothing? Choosing (b) drops the
   constraint that one broken page must not hide the rest, and O5.
3. Should a missing `llms.txt` count as incomplete? The code calls it optional
   (`caches.py:796`). Suggested: only if the download failed, not if the file
   does not exist.
4. The NVF, nix.dev and Noogle loaders also record no failure time
   (`caches.py:589-636`, `:837-870`, `:884-910`). Include them? Suggested: no,
   open a separate issue. Unlike Home Manager and nix-darwin, they do not share
   the loading code of the nixarchy loaders.
