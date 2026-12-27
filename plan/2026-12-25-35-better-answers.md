---
status: approved
issue: 35
tiers:
  1: "standard — a merge with conflicts, covered by both test suites"
  2: "standard — extra lines from data already fetched, with new tests"
  3: "standard — shared option parser, with fixture tests and live option counts"
  4: "standard — input handling in shared helpers, with new tests"
  5: "standard — one new way to read wiki pages, with new tests"
  6: "standard — reads a lock file that is already parsed and checked, with new tests"
  7: "standard — one more input form for an existing action, with new tests"
  8: "standard — ranking in one function, with new tests"
reviewers:
  - codex (plan)   # default plan review by another provider
  - codex (diff)   # default diff review by another provider
  - agy (diff)     # Codex has had no quota so far
files:
  - plan/2026-12-25-35-better-answers.md
  - mcp_nixos/**
  - .pi/extensions/mcp-nixos.ts
  - tests/**
  - README.md
  - AGENTS.md
dependencies: []
---

# Plan: better answers (v5.1.0)

## Why

The server now finds what exists, but some answers leave out what the reader
needs, or fail on a small slip. Checked on v5.0.0 on 2026-12-25:

| Call | Answer today |
|---|---|
| `info haskellPackages.paragon` | looks healthy; the index marks it broken, like 15,101 other entries |
| `browse home-manager programs.git.` or `Programs.Git` | nothing found |
| `info " firefox "` | not found |
| channel `nixos-unstable` | invalid channel |
| `search home-manager git`, channel `26.05` | answers from the latest docs and does not say so |
| `info nixvim plugins.lsp.servers.<name>.enable` | not found |
| `info wiki NVIDIA#Configuring` | the page intro, one sentence of 38 sections |
| `cache /nix/store/...-ripgrep-16.0.0` | "package not found" |
| `search nixarchy-docs ai` | the page "configuration" comes before the page "ai" |

## Proposed outcome

- **O1.** Package info warns when the index marks a package as broken, deprecated or about to be removed, and shows its programs, outputs and source file.
- **O2.** Option info shows cautions, value lists, defaults, examples and "Declared in" wherever the documentation has them.
- **O3.** A trailing dot, extra spaces, wrong case, or a real name where the docs say `<name>` still finds the option.
- **O4.** `nixos-unstable` works as a channel, and an answer says so when the channel was ignored.
- **O5.** Wiki info lists the sections of a page, and `Page#Section` reads one.
- **O6.** `flake-inputs` with type `lock` shows address, commit and date of each input without starting nix.
- **O7.** `cache` accepts a `/nix/store/...` path.
- **O8.** A nixarchy manual search matches whole words or word beginnings, and pages with every word come first.
- **O9.** The upstream fixes up to v3.2.2 are in the fork.

## Design

Every step adds to an existing function. No new tool, dependency or setting, and
no breaking change.

- **Warnings:** only `broken`, `deprecated` and `removal`. `maintainerless`
  applies to 35,809 entries and would be noise. The approved overview also named
  `insecure`, but the index has no such marker, so this release cannot warn
  about insecure packages.
- **Wiki sections:** read through the wiki's own section list. Reading a whole
  page at once was rejected: long pages would be cut anyway.
- **`lock` type:** uses the reader and checks from v5.0.0. It shows refused inputs
  with the reason, because nothing is fetched. It keeps the same HTTP setting as
  the other `flake-inputs` types.
- **Manual search:** this reopens one approved line of
  `spec/2026-10-02-1-mcp-nixarchy.md` (ranking of the manual search). Approving
  this plan approves that change.

**Risks**

- The option parser is shared by three sources. Option counts must not change.
- The upstream merge has conflicts in seven files, two of them code.
- Wiki section names can repeat on a page. The first match is shown, and the list
  gives the number of each section, which also works: `NVIDIA#6`.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 package warnings and details | tests with fixed documents; live `haskellPackages.paragon` and `ripgrep` | pre-merge |
| O2 complete option docs | tests with saved pieces of the real pages; live option counts before and after are equal | pre-merge |
| O3 forgiving names | the calls in the table above | pre-merge |
| O4 channel names and note | one test per source that ignores the channel | pre-merge |
| O5 wiki sections | tests, and live `NVIDIA#Configuring` | pre-merge |
| O6 lock overview | test that fails if nix is started; live call on this repository | pre-merge |
| O7 cache by store path | tests; live call for a cached and an uncached path | pre-merge |
| O8 manual search | test: `ai` finds "ai" first and does not match "available" | pre-merge |
| O9 upstream fixes | `git merge-base --is-ancestor` for v3.2.2; upstream's new tests pass here | pre-merge |

## Steps

Each step is one pull request, done by the manager in this order. The steps share
`server.py` and the test files, so they do not run in parallel.

1. Merge upstream v3.2.2 (`e100dba`): #235, #237, #238 and #240. Keep the fork's
   names, version, release setup and workflows. Upstream's new `tests/test_http.py`
   has the same name as ours, so theirs becomes `tests/test_http_session.py`.
   → verify by the full offline suite, `nix build`, and
   `git diff origin/main -- .github pyproject.toml` showing no publishing changes.
   Deps: none
   Traps: fetch without tags; a merge commit is needed, so this pull request is
   not squashed; the fork already has its own version of #238.
   Skills: none
2. `mcp_nixos/sources/nixos.py`, `_info_nixos` (from line 427): print
   `Warning:` lines for the three problem kinds with the index's message, then
   main program, programs, outputs and source file; for options "Declared in".
   → verify by new tests in `tests/test_nixos_lookup.py` and the two live calls.
   Deps: 1
   Traps: a missing or empty field prints nothing.
   Skills: none
3. `mcp_nixos/utils.py`, `_extract_option_fields`, `_extract_heading_option_name`
   and `strip_html`; `mcp_nixos/sources/nixvim.py`, `_format_nixvim_option`: read
   lists and admonitions inside `div`; take an empty link's text from its
   address; accept lists as defaults; collect "Declared in"; straight quotes in
   option names; keep code as written (`pkgs.wl-clipboard`, line breaks).
   → verify by tests with saved page pieces, and by option counts for Home Manager,
   nix-darwin and Nixvim taken on `main` and on the branch in the same run.
   Deps: 1
   Traps: upstream #235 and #237 changed the same functions, so start from the
   merged code.
   Skills: none
4. `mcp_nixos/server.py` top of `nix()` and `nix_versions()`: strip spaces, and
   refuse queries over 500 characters. `mcp_nixos/sources/base.py` and `nixvim.py`:
   ignore a trailing dot and case; match a real name against `<name>` and `*`;
   for a prefix such as `programs.git`, list its own options first; suggest close
   names. Channels: accept a leading `nixos-` or `nixpkgs-`; add one note line
   when a source ignores the channel.
   → verify by parametrised tests, one per call in the table and per source.
   Deps: 3
   Traps: an exact match always wins over a forgiving one; file paths in
   `flake-inputs` and `store` keep their inner spaces and case.
   Skills: none
5. `mcp_nixos/sources/wiki.py`, `_info_wiki`: after the intro list the sections
   with their numbers; `Page#Section` (name, anchor or number, any case) returns
   that section with its subsections, up to the existing length limit; an unknown
   section names the available ones; an unknown page suggests titles.
   → verify by new tests and the live call.
   Deps: 1
   Traps: `#` inside a page title does not exist in MediaWiki, so the split is safe.
   Skills: none
6. `mcp_nixos/sources/flake_inputs.py` and `server.py`: type `lock` lists name,
   address, commit and date per input, plus the reason when an input cannot be
   opened.
   → verify by a test in which starting nix fails, and the live call.
   Deps: 1
   Traps: no credentials from an address may be printed; the 1000-name limit
   stays; nix need not be installed for this type.
   Skills: none
7. `mcp_nixos/sources/nixhub.py`, `_check_binary_cache`: a query that starts with
   `/nix/store/` asks the cache for that path directly.
   → verify by tests and both live calls.
   Deps: 1
   Traps: the path only needs the right form and need not exist on this machine;
   over HTTP this reads nothing local, so it needs no setting.
   Skills: none
8. `mcp_nixos/sources/nixarchy.py`, `_search_nixarchy_docs`: match at word
   beginnings; pages with every word first, then by today's score.
   → verify by new tests in `tests/test_nixarchy.py`.
   Deps: 1
   Traps: words with symbols, such as `home-manager` or `C++`, must still match.
   Skills: none

Each step also updates the tool description, the Pi extension, the skills and the
README where it adds a form of input.

**From the approved overview, with changes:** step 1 is new. Step 4 adds the query
length limit that the audit had left without a release.

## Tests

Every step starts with a failing test. Before each pull request:

```bash
nix develop -c python -m pytest tests -q --no-cov -m "not integration" -n 4
nix develop -c python -m pytest tests -q --no-cov -m integration -n 4
nix develop -c bash -c 'ruff check . && ruff format --check mcp_nixos tests && mypy mcp_nixos'
nix build -L
```

## Rollback

Revert the step's pull request. Each one works alone, except that step 4 builds on
step 3. After the release, pin nixarchy back to v5.0.0.

## Post-merge

1. Release v5.1.0 and update the nixarchy pin. Each needs the owner's yes.

## Deviations

- Step 1: twelve files conflicted, not seven. The fork's retry setup in
  `mcp_nixos/utils.py` is replaced by upstream's, which adds a cookie policy and
  limits on connecting and on reading error pages. Four tests of the old setup in
  `tests/test_main.py` are removed; `tests/test_http_session.py` covers each case.
- Step 1: upstream's changelog entries for v3.2.1 and v3.2.2 are not copied. The
  merged commits are listed by the fork's own next release.
- Step 2: at most 20 programs are listed, with the total. `coreutils` has 108.
- Step 3: `strip_html` stays the one-line form for search results. A new
  `html_to_text` in `mcp_nixos/utils.py` gives the long form with lists and code
  lines. "Declared in" shows web addresses, as the nixarchy source does.
- Step 4: the lookup is shared, so NVF uses it too, and its `_name_` counts as a
  placeholder. The 500-character limit does not apply to `flake-inputs` and
  `store`, whose queries are paths. Asking Nixvim for
  `plugins.lsp.servers.<name>.enable` suggests the real names, because its docs
  list every server and have no such entry.
- Step 4: an older live test sent 507 characters and expected them to be cut to
  200. It now sends 407, because more than 500 are refused.
- Step 5: a section that is cut at the limit names its subsections. Similar titles
  come from titles with the same first four letters, because the wiki's own search
  returns nothing for a typo.

## Evidence

- 1: offline suite → 693 passed; live suite → 82 passed; ruff and mypy → exit 0; `nix build -L` → 690 passed, 3 skipped
- 1: `git diff origin/main -- .github pyproject.toml` → empty
- 2 red: `pytest tests/test_nixos_lookup.py` without the change → 4 failed, 25 passed
- 2: offline suite → 697 passed; live suite → 82 passed, 1 skipped; ruff and mypy → exit 0; `nix build -L` → 694 passed, 3 skipped
- 2: live `haskellPackages.paragon` → `Warning (broken): This package is broken.`; live `ripgrep` → no warning, with programs, outputs and source
- 3 red: `pytest tests/test_html_sources.py -k CompleteOptionDocs` without the change → 10 failed, 2 passed
- 3: offline suite → 709 passed; live suite → 82 passed, 1 skipped (GitHub rate limit); ruff and mypy → exit 0; `nix build -L` → 706 passed, 3 skipped
- 3: the same saved live pages before and after → 5,732 Home Manager, 1,169 nix-darwin and 18,297 Nixvim options both times; 192 more Home Manager defaults; "Declared in" on 5,646 and 1,169 options
- 4 red: `pytest tests/test_forgiving_input.py` without the change → 51 failed, 16 passed; the NVF placeholder test → 1 failed
- 4: offline suite → 779 passed; live suite → 82 passed, 1 skipped (GitHub rate limit); ruff and mypy → exit 0; `nix build -L` → 776 passed, 3 skipped
- 4: every step 4 call from the table in Why, run live → found, or a list of real names for `plugins.lsp.servers.<name>.enable`
- 5 red: `pytest tests/test_wiki_sections.py` without the change → no test passed
- 5: offline suite → 795 passed; ruff and mypy → exit 0; live `NVIDIA#Configuring` → the section with its `configuration.nix` example
- 6 red: `pytest tests/test_flake_inputs.py -k LockOverview` without the change → 14 failed
- 6: offline suite → 812 passed; ruff and mypy → exit 0; live `flake-inputs` with type `lock` on this repository → 4 inputs with address, commit and date; the tests fail if nix is started
- 7 red: `pytest tests/test_cache_store_path.py` without the change → 9 failed
- 7: offline suite → 821 passed; ruff and mypy → exit 0; live: a ripgrep path → CACHED with sizes, the same path with another hash → NOT CACHED
- 8 red: `pytest tests/test_nixarchy.py -k DocsSearchWords` without the change → 3 failed, 8 passed (the 8 guard terms with symbols)
- 8: offline suite → 842 passed; ruff and mypy → exit 0; live: `steam controller` finds the gaming page first

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run 8ede496b-2d88-4604-ad6a-86cc588d9974)
- codex-diff r1: 0 findings (step 1, agent-mcp run 5608b3d6-d981-4615-b30a-080e66bc6879)
- agy-diff r1: not obtained (step 1, denied_actions, agent-mcp run 77fb6bc0-cb2b-43aa-8b93-91d528f1e5d6)
- codex-diff r2: 1 findings (step 2, agent-mcp run db8f03b1-3f6b-4de1-bbb5-2708ec4bbdb4)
- codex-diff r2 F1 the live ripgrep test pins values that nixpkgs can change => fixed, it checks only that the fields are there
- codex-diff r3: 3 findings (step 3, agent-mcp run e63d810e-93b2-43ae-a28c-9ab87d411c00)
- codex-diff r3 F1 a code block inside a list item loses its line breaks => fixed, with a test
- codex-diff r3 F2 direct text inside a div or blockquote is dropped => fixed, with a test
- codex-diff r3 F3 a `*` in a linked option name shows as `_` => fixed, with a test; all 294 links on the saved page match their heading
- codex-diff r4: 5 findings (step 4, agent-mcp run e9fd59b5-3957-45f9-8944-d569dde8529a)
- codex-diff r4 F1 [blocker] a named Nixvim server resolves to `servers.*`, the defaults for all servers => fixed, `<name>` wins, with a test
- codex-diff r4 F2 suggestions for a query with `<name>` list shorter names => fixed, with a test
- codex-diff r4 F3 no note when `unstable` is passed to a source without channels => declined, these docs follow the latest version, which is what `unstable` asks for
- codex-diff r4 F4 `stats` with type=flakes says the channel was ignored although it is used => fixed, with a test
- codex-diff r4 F5 trailing spaces in `flake-inputs` and `store` paths are cut => fixed, with a test
- codex-diff r5: 5 findings (step 5, agent-mcp run e6ed30d3-a5a7-4da6-bcec-01987de18fc9)
- codex-diff r5 F1 indented wiki text (`dd` without `dt`) is dropped => fixed, with a test
- codex-diff r5 F2 an edit between the two requests can shift the section number => declined, the window is under a second and the next call is right again
- codex-diff r5 F3 a heading that is a number wins over the listed number => fixed, with a test
- codex-diff r5 F4 headings from templates are missing in the list => fixed, listed without a number, with a test
- codex-diff r5 F5 escaped translation markers stay in section text => fixed, with a test
- codex-diff r6: 6 findings (step 6, agent-mcp run 1dbfd9a2-c0af-41ec-b603-fdb8c7a894c9)
- codex-diff r6 F1 [blocker] a secret in a URL path is shown => fixed, http(s) paths are shown only for known public hosts, with tests
- codex-diff r6 F2 [blocker] an input named `a.b` can hide a refused one from the checks => fixed, ambiguous names are refused, with a test
- codex-diff r6 F3 [blocker] an empty input name can loop without end => fixed, empty names are refused, with a test
- codex-diff r6 F4 [blocker] one huge entry can be repeated a thousand times => fixed, each line is cut at 300 characters, with a test
- codex-diff r6 F5 a `type` that is a list breaks the whole overview => fixed, with a test
- codex-diff r6 F6 the host of a self-managed forge is missing => fixed, with a test
- codex-diff r7: 1 findings (step 7, agent-mcp run 74f7d460-c807-4535-8901-45556e4df54e)
- codex-diff r7 F1 [blocker] a cached hash with a mistyped name is reported as cached => fixed, the name in the cache answer is compared, with a test
- codex-diff r8: 1 findings (step 8, agent-mcp run 1bfbba1c-b6ec-4371-aa99-50927dbe8a6e)
- codex-diff r8 F1 a repeated search word no longer counts twice => fixed, with a test
