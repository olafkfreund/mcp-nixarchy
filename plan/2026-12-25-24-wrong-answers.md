---
status: approved
issue: 24
tiers:
  1: "standard — small local logic, already written and tested for utensils/mcp-nixos#238"
  2: "light — two words in one file, checked by nix build"
  3: "standard — small logic plus texts, with new tests"
  4: "standard — search scoring in one shared function, with new tests"
  5: "standard — version matching and wording, with new tests"
  6: "standard — fallbacks on the not-found path only, with new tests"
reviewers:
  - codex (plan)   # default plan review by another provider
  - codex (diff)   # default diff review by another provider
  - agy (diff)     # Codex has had no quota all week; agy did well on the v4.0.1 review
files:
  - plan/2026-12-25-24-wrong-answers.md
  - flake.nix
  - mcp_nixos/utils.py
  - mcp_nixos/caches.py
  - mcp_nixos/server.py
  - mcp_nixos/sources/base.py
  - mcp_nixos/sources/nixos.py
  - mcp_nixos/sources/nixvim.py
  - mcp_nixos/sources/noogle.py
  - mcp_nixos/sources/nixdev.py
  - mcp_nixos/sources/nixhub.py
  - mcp_nixos/skills/**
  - .pi/extensions/mcp-nixos.ts
  - tests/**
dependencies: []
---

# Plan: lookups that answer "not found" for things that exist

## Why

The server exists to stop AI agents from guessing about Nix. Today several
ordinary calls answer "not found" although the thing exists, so the agent learns
something false. Issue #24 lists them. All were reproduced on v4.0.1.

## Proposed outcome

- **O1.** Every call in the table of issue #24 gives the right answer or a hint that leads to it.
- **O2.** A 502, 503 or 504 that stalls partway is one attempt and a timeout, and its body is not held in memory.
- **O3.** `nix build` runs every test that needs no network.
- **O4.** A name that really does not exist still answers "not found".

## Design

- Fallbacks run only after today's exact lookup has failed, so answers that are
  right today do not change and cost no extra request.
- An answer found by a fallback always says so in one line. It never presents a
  guess as an exact match.
- Several-word search is fixed once, in `score_option_match`, because Home
  Manager, nix-darwin, nixarchy, NVF and Nixvim all use it. Noogle has its own
  scoring and gets the same rule.

Rejected: a fuzzy-search library (new dependency, and typos are planned
separately); treating every query as separate words from the start (it would
reorder results that are good today).

Risks: search returns more results than before for several-word queries. The new
matches rank below all phrase matches except those found only in a description.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 the calls of issue #24 answer correctly | unit tests per call, and the live run under Tests | pre-merge |
| O2 a stalled error is one attempt | the two `http_session` tests of step 1 | pre-merge |
| O3 nix build runs all offline tests | the test count in the `nix build` log | pre-merge |
| O4 unknown names stay not found | unit tests in steps 4 and 6 | pre-merge |

## Steps

Each step is one PR into `main`, in this order. The first PR carries this file.

1. `mcp_nixos/utils.py`: add the `_Retry` class from `7ebf02e`
   (`fix/13-http-retries`) and use it for the shared session; add its two tests
   (stalled error, cut-off error) to `tests/test_main.py` → verify by
   `pytest tests/test_main.py -k http_session`.
   Deps: none
   Traps: the last attempt's body stays unread for the caller; read in parts of
   64 KiB; mypy needs `-> Retry` as the return type.
   Skills: none
2. `flake.nix:70` and `flake.nix:286`: `-m unit` becomes `-m "not integration"`
   → verify by `nix build -L`, comparing the count with a local offline run.
   Deps: none
   Traps: the build has no network; a test that needs it must be marked
   `integration`, not skipped.
   Skills: none
3. nixarchy answers and texts → verify by `pytest tests/test_nixarchy.py`.
   - `mcp_nixos/caches.py:_declarations`: for a dict entry use its `url`, else
     its `name`. Keep the string branch: the real file mixes both.
   - `mcp_nixos/sources/base.py:_browse_options`: print the `Source:` line for
     the category list too.
   - `skills/nixos-option-verification/SKILL.md`: add nixarchy to the
     description and the table. `skills/mcp-nixos/references/recipes.md:70`: say
     that `source` must be under the working directory or `$HOME`.
   - `.pi/extensions/mcp-nixos.ts:151,165,166,221,238`: add `nixarchy` to the
     browse lists and both nixarchy sources to the source list.
   Deps: none
   Traps: skill directory names stay as upstream has them.
   Skills: none
4. Several-word search → verify by new cases in `tests/test_html_sources.py`,
   `tests/test_search_query.py` and the Nixvim and Noogle tests.
   - `mcp_nixos/utils.py:score_option_match`: when the query has several words
     and no name tier matched: every word is a whole path segment → 58 minus the
     number of segments, at least 51; every word is somewhere in the name → 50.
     After the phrase-in-description tier (20): every word is in the name or
     description → 10.
   - `mcp_nixos/sources/nixvim.py:25-34`: the prefilter also passes when the
     words are spread over name and description.
   - `mcp_nixos/sources/noogle.py:_search_noogle`: only if nothing matched and
     the query has several words: all words in the path → 30, otherwise all in
     path, aliases or description → 10.
   - `mcp_nixos/sources/nixdev.py`: drop common filler words from the query
     (keep the original when nothing is left), and skip the "word inside a
     longer word" pass for terms under 3 letters.
   Deps: none
   Traps: single-word scores must not change; existing score tests must pass
   unedited.
   Skills: none
5. Versions → verify by new cases in `tests/test_tools.py`.
   - `mcp_nixos/server.py:nix_versions`: strip `version`; without an exact match
     take the newest release that starts with `version` plus a dot, and say
     which one was chosen. Otherwise answer "Newest N of M versions: …".
   - `mcp_nixos/sources/nixhub.py:_info_nixhub`: use the first release that is
     not a pre-release, and add "Newest pre-release: …" when that one is newer.
     When all are pre-releases, use the first as today. The header of
     `nix_versions` follows the same rule through one shared helper.
   - `nixhub.py:324`: print the full commit; without one print no flake
     reference.
   Deps: none
   Traps: versions such as `2024-01-01`, `0-unstable-2025-01-01` and `1.0b`
   are real; only `a`, `b`, `rc`, `alpha`, `beta`, `pre` or `dev` followed by
   digits at the end count as pre-release.
   Skills: none
6. NixOS lookups in `mcp_nixos/sources/nixos.py:_info_nixos`, only on a miss, in
   this order → verify by new mocked cases in `tests/test_server.py` and one live
   test each for the first two.
   - `python3Packages.X` or `python3.pkgs.X`: read the version of `python3` in
     the same channel, look up `python3NNPackages.X`, and say so. Search gets the
     same mapping.
   - a dotted name asked for as a package: try it as an option and label it.
   - the same name ignoring case.
   - an option that has children: list up to 10 of them.
   - a package name that is a command: "`rg` is provided by `ripgrep`".
   - otherwise "not found" plus up to 5 close names from the existing search,
     labelled "Similar:".
   - when only the package name (pname) matches, start with "No top-level
     attribute X; closest match by name", and prefer the popular one.
   - `type="programs"` search: compare with the cleaned query, so `rg*` works.
   - `server.py:359`: accept `package`, `option` and `program` in search.
   Deps: none
   Traps: at most 3 extra requests, and only on a miss; a backend error must
   stay an error and not become "not found".
   Skills: none

## Post-merge

1. Merge the release PR for v4.0.2 when the owner says so, then open the pin
   update in nixarchy.

## Tests

- Every new test fails first on the old code.
- `pytest tests -m "not integration"`, `pytest tests -m integration`,
  `ruff check .`, `ruff format --check mcp_nixos tests`, `mypy mcp_nixos`,
  `nix build`: all pass for each PR.
- Before the release: run every call of issue #24 against the live services.

## Rollback

Each step is its own squash commit; revert it. No data or settings change.

## Deviations

- Step 6: the new mocked and live cases are in `tests/test_nixos_lookup.py`
  (covered by `tests/**`) instead of `tests/test_server.py`.
- Step 6: a match by package name only also names the package behind a command of
  that name, because `rg` otherwise led to `emacsPackages.rg` alone.

## Evidence

- 1 red: `pytest tests/test_main.py -k http_session` with the two new tests on the old code → 1 failed (three attempts, no Timeout), 3 passed
- 1: `pytest tests/test_main.py` → 50 passed
- O2: `pytest tests/test_main.py -k http_session` → stalled error is one request and a Timeout, a cut-off one is retried
- 2: `flake.nix` → both test commands use `-m "not integration"`
- O3: `nix build -L` → 539 passed, 2 skipped, 80 live tests deselected
- 3 red: `pytest tests/test_nixarchy.py` with the new tests on the old code → 2 failed (raw dict in "Declared in", no Source line)
- 3: `pytest tests -m "not integration"` → 542 passed, 1 skipped; live `info programs.nixarchy.enable` ends with a GitHub link
- 4 red: `pytest tests/test_search_query.py tests/test_html_sources.py -k "several or Several"` on the old code → 5 failed
- 4: `pytest tests -m "not integration"` → 547 passed, 1 skipped; live: "dock autohide", "telescope enable", "map attrs", "git signing" and "how to pin nixpkgs" find the right entry, "git" and "map" are unchanged, "xyzzy plugh" stays not found
- 5 red: `pytest tests/test_tools.py -k "partial_version or list_is_cut or stable_release or is_prerelease"` on the old code → 14 failed
- 5: `pytest tests -m "not integration"` → 561 passed, 1 skipped; live: python 3.11 → 3.11.17, nodejs 20 → 20.20.2, NixHub python → 3.14.4 with "Newest pre-release: 3.15.0rc2"
- 6 red: `pytest tests/test_nixos_lookup.py -m "not integration"` on the old code → 15 failed, 3 passed; the later case for a command hidden behind a name match → 1 failed
- 6: `pytest tests/test_nixos_lookup.py -m integration` → 2 passed; live: python3Packages.requests → python314Packages.requests, services.openssh.enable → labelled option, Firefox → firefox, rg → names ripgrep, services.openssh → 10 options below it, google-chrom → "Similar: google-chrome"
- 6: `pytest tests -m "not integration"` → 589 passed, 1 skipped; `ruff check .`, `ruff format --check`, `mypy mcp_nixos` → clean; `nix build -L` → 588 passed, 2 skipped, 82 live tests deselected
- 6: `pytest tests -m integration` → 82 passed; after the last review fixes only `tests/test_integration.py` and `tests/test_nixos_lookup.py` were run again → 80 passed
- O1: every call of issue #24 against the live services → 11 of 11 answer correctly, no raw dict in the nixarchy answer
- O3: `nix build -L` on the last step → 588 passed, 2 skipped, 82 live tests deselected
- O4: `pytest tests/test_nixos_lookup.py tests/test_search_query.py` → unknown names stay not found; live `xyzzyplugh` and "xyzzy plugh" too

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run 9f90abb5-fbf5-4bac-82b8-80a97abc356c)
- codex-diff r1: not obtained (quota_exhausted, agent-mcp run 9d80e0d6-7bbf-4458-99c8-2318a4352642)
- codex-diff r2: not obtained (quota_exhausted, agent-mcp run 75bd18e4-1661-477f-bbdc-07bc600cd398)
- agy-diff r1: not obtained (denied_actions, agent-mcp run 41214e63-f43d-4de1-847c-bb69b7d33d66)
- agy-diff r2: 6 findings
- agy-diff r2 F1 pre-release check misses capitals and takes a commit suffix for a pre-release => fixed (mcp_nixos/sources/nixhub.py)
- agy-diff r2 F2 a partial version can pick a pre-release => fixed (mcp_nixos/server.py)
- agy-diff r2 F3 no test for the short-word guard in nix.dev search => fixed (tests/test_search_query.py)
- agy-diff r2 F4 no test for the version header or for a package with only pre-releases => fixed (tests/test_tools.py)
- agy-diff r2 F5 Noogle's word search is skipped when the exact phrase is found => rejected: the approved design; exact phrase matches stay as they were
- agy-diff r2 F6 a declaration without url and name leaves an empty part => rejected: 0 of the 338 published entries lack both
- agy-diff r3: 5 findings
- agy-diff r3 F1 a missed python3Packages name gets no similar names => fixed (mcp_nixos/sources/nixos.py)
- agy-diff r3 F2 the note says a name is itself when the python3 version is unknown => fixed (mcp_nixos/sources/nixos.py)
- agy-diff r3 F3 the option note repeats the wrong letter case => fixed (mcp_nixos/sources/nixos.py)
- agy-diff r3 F4 the request limit in a test is too loose => fixed (tests/test_nixos_lookup.py)
- agy-diff r3 F5 test file and offline evidence not recorded => fixed (plan/2026-12-25-24-wrong-answers.md)
