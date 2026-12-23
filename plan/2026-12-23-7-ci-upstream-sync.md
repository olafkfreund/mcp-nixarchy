---
status: approved
issue: 7
tiers:
  1: "light — one skip in one test file, checked by that test"
  2: "standard — merge with hand-resolved conflicts; upstream and fork tests check both sides; no lock, access-control or deployment logic is redesigned"
  3: "standard — small fork-specific additions with regression tests"
reviewers:
  - codex (plan)   # default plan reviewer: another provider than the author
  - codex (diff)   # default diff reviewer: the manager (Claude) implements
files:
  - plan/2026-12-23-7-ci-upstream-sync.md
  - .claude/agents/*.md
  - .claude/commands/*.md
  - .github/copilot-instructions.md
  - .github/workflows/ci.yml
  - .github/workflows/release-please.yml
  - AGENTS.md      # CLAUDE.md is a symlink to this file
  - MANIFEST.in
  - README.md
  - flake.lock
  - flake.nix
  - mcp_nixos/**
  - nix/*.nix
  - pyproject.toml
  - tests/*.py
dependencies:
  - flake.lock
  - flake.nix
  - nix/*.nix
  - pyproject.toml
  - .github/workflows/ci.yml
  - .github/workflows/release-please.yml
---

# Plan: fix the red CI and sync upstream mcp-nixos v3.2.0

## Why

- CI on `main` is red. Push run 40195306870 failed only because `api.github.com`
  answered `403 rate limit exceeded` to `test_nixarchy_docs_github_search_finds_ai_page`.
  The release PR run 40195063941 probably failed the same way; its logs are gone.
- NVF is broken for users: 2471 options load, but none has a type, default or
  declaration. The fork moved to `options-full.html` and kept the old parser.
- The fork is 16 upstream commits behind and still has the bugs they fix: junk
  darwin entries, mangled Home Manager names, poor Nixvim and NixOS ranking,
  nix.dev matches for nonsense words, translated and raw-template Wiki hits.

## Proposed outcome

- **O1.** A GitHub API rate limit no longer turns CI red.
- **O2.** NVF options show type, default and declarations again.
- **O3.** Every upstream commit up to 12760b8 (v3.2.0) is in the fork's history, and the fork's own fixes and sources still work.
- **O4.** The Nix package builds on the FastMCP 4.2.8 / MCP 2.3.0 stack and ships the Agent Skills.
- **O5.** CI is green on `main` after the merge.

## Design

One real `git merge upstream/main`, landed with a merge commit, so the next sync
starts from the right merge base. The merge was tried in a scratch copy: with the
Python conflicts resolved as below, 499 non-integration tests passed with
networking disabled. The refreshed Nix stack built separately with the fork's
current Python code. The two halves have not been built together yet; step 2 does that.

Rejected:

- Cherry-picks: the same conflicts would return at every later sync.
- Taking the Python side without the Nix stack: the skills need FastMCP 4.2 or
  newer, and the fork vendors 4.0.2.
- Sending a GitHub token in the test or in CI: adds credential handling for one test.

Risks:

- Upstream commits become reachable from `main`, so release-please may list them
  in the changelog with links to the wrong repository. Checked after the merge.
- CI's `ubuntu-latest` has probably moved to Ubuntu 26.04 since the last run.
  Pin `ubuntu-24.04` only if the Nix install or build fails there.
- Only x86_64-linux has been built.

Out of scope, each needs its own issue or the owner's decision:

- A failure cooldown for the nixarchy loaders, and caching of a partly failed
  manual load. This changes code inside a cache lock.
- `flake-inputs` refusing flakes outside the current directory or `$HOME` over
  stdio, such as `/etc/nixos`. This is access control.
- Removing the `mcp-nixos` command and flake aliases, marked "remove after v3.2".
- Splitting the closed upstream PR utensils/mcp-nixos#217 into six small PRs.
- Deleting stale remote branches.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 A GitHub API rate limit no longer turns CI red | the test reports a skip when the call answers 403 rate limit | pre-merge |
| O2 NVF options show type, default and declarations again | live NVF integration test that asserts all three are populated | pre-merge |
| O3 Upstream v3.2.0 is in the history and the fork's fixes still work | git merge-base --is-ancestor 12760b8 HEAD, and the full test suite | pre-merge |
| O4 The Nix package builds on the new stack and ships the skills | nix build, nix flake check, and a listing of the skills in the result | pre-merge |
| O5 CI is green on main after the merge | the CI run for the merge commit | post-merge |

## Steps

1. `tests/test_nixarchy.py:228-239`: call `pytest.skip` when the result contains
   "rate limit", before the assert. → verify with
   `pytest tests/test_nixarchy.py -k github --no-cov`, once live and once with
   `HTTP.get` patched to answer 403.
   Deps: none
   Traps: the offline test `test_docs_github_fallback` must stay as it is; it covers the logic.
   Skills: none
2. Run `git merge --no-ff upstream/main` and resolve everything in one merge commit:
   - `mcp_nixos/caches.py`: take upstream in both hunks, then use `HTTP.get` in
     `_fetch_document`. Fork locks, cooldowns and rollover code stay unchanged.
   - `mcp_nixos/sources/wiki.py`: take upstream, import `HTTP, error`, and use
     `HTTP.get` in both API calls.
   - `mcp_nixos/sources/base.py`: keep the fork's default/example/declared_in
     loop and add upstream's 500-character limit for `example`.
   - `mcp_nixos/server.py`: text only. Keep the fork's nixarchy wording and
     examples, add upstream's three examples, and drop `/cache` from the action text.
   - `tests/test_server.py`, `tests/test_tools.py`: take upstream's hunks, then
     point every `requests.get|post` mock at `HTTP.get|post` in all merged tests.
     Keep `TestChannelValidation`; only its `validate_channel` tests stay removed.
   - `nix/*`, `flake.lock`: take upstream.
   - `flake.nix`: keep the fork as the base. Take the nixpkgs URL, the overlay
     check changes (with `mcp-nixarchy` names) and `nixfmt`. Leave out nodejs,
     docker and website parts.
   - `.github/workflows/ci.yml`: take the stricter smoke test and the `test-pip`
     job, renamed to `mcp-nixarchy`. Keep the fork's codecov slug and no docker job.
   - `pyproject.toml`: keep the fork's hunk, accept the rest.
   - `.release-please-manifest.json`, `RELEASE_NOTES.md`, `README.md`,
     `AGENTS.md`: `git checkout --ours`, whole file.
   - `.claude/commands/release.md`: keep the fork's hunks.
     `.github/copilot-instructions.md`: upstream's text with the fork's names.
     `.claude/agents/nix-expert.md`: remove the Docker mentions.
   - Keep `website/`, `deploy-website.yml` and `publish.yml` deleted.

   → verify: no conflict markers; `git grep -nE 'requests\.(get|post)\(' -- mcp_nixos`
   is empty; then run every command under Tests.
   Deps: 1
   Traps: never push upstream tags, because `v3.2.0` exists in both repositories
   and names different commits. No `noqa` or `type: ignore`. CLAUDE.md is a symlink
   to AGENTS.md, so hunk-by-hunk resolution there leaves a contradictory file.
   Skills: none
3. Fork-specific follow-through:
   - `tests/test_nvf.py`: one live integration test asserting that types,
     defaults and declarations are populated. Today's tests passed while all
     three were empty.
   - `mcp_nixos/skills/mcp-nixos/SKILL.md`: add the `nixarchy` and
     `nixarchy-docs` sources, set the server name to `mcp-nixarchy`, and say that
     `flake-inputs` is refused over HTTP by default. Keep the directory name, so
     upstream's tests and later merges stay simple.
   - `README.md`, `AGENTS.md`: add the skills and any upstream notes that are true
     for the fork.

   → verify: `pytest tests/test_nvf.py tests/test_skills.py --no-cov`; the NVF test
   must fail against `origin/main`'s parser.
   Deps: 2
   Traps: AGENTS.md is also CLAUDE.md, the agents' instructions.
   Skills: none

## Post-merge

1. Merge with an explicit subject, because GitHub's default would hide the `feat:`:
   `gh pr merge <n> --merge --subject "feat: sync upstream mcp-nixos v3.2.0 (#<n>)"`.
2. Confirm the CI run on `main` is green (O5).
3. Read the release-please PR before merging it: expect 3.3.0, and remove
   upstream entries that link to the wrong repository.

## Tests

All must exit 0:

- `nix flake check` and `nix flake show --all-systems --json`
- `nix build`, then find `SKILL.md` files under `result/`
- `nix develop --command ruff check mcp_nixos/ tests/`
- `nix develop --command ruff format --check mcp_nixos/ tests/`
- `nix develop --command mypy mcp_nixos/`
- `nix develop --command pytest tests/ -n auto`

## Rollback

Before the merge: delete the branch. After it: `git revert -m 1 <merge commit>`.
A later sync must then revert that revert first.

## Deviations

- Step 2: accepting both sides of `pyproject.toml` declared the hatch `wheel` table twice, which is invalid TOML. Upstream's `core-metadata-version` now sits in the fork's table.
- Step 3: the server name was corrected in all three bundled skills, not only `mcp-nixos`, because all three named the wrong server.

## Evidence

- 1: `pytest tests/test_nixarchy.py -k github --no-cov -rs` → 2 passed, 1 skipped (GitHub API rate limit exceeded, a real 403)
- O1: `pytest tests/test_nixarchy.py -k github --no-cov -rs` → the live 403 gives a skip, exit 0
- 2: `pytest tests/ -m "not integration"` → 499 passed; `pytest tests/ -m integration` → 78 passed, 1 skipped (rate limit)
- 2: `nix build`, `nix flake check`, `nix flake show --all-systems`, ruff check, ruff format, mypy → all exit 0
- 2: `timeout 10s ./result/bin/mcp-nixarchy < /dev/null` → exit 0
- O4: `find -L result -name SKILL.md` → 3 bundled skills in the built package
- 3: `pytest tests/ -m "not integration"` → 499 passed; `pytest tests/ -m integration` → 79 passed, 1 skipped (rate limit)
- 3: `pytest -k populated` against the parser on origin/main → failed, 0 of 2471 options have a type
- 3: `python -m build --no-isolation` from a clean copy, then `twine check` → passed, all 4 skill files in the wheel
- O2: `pytest tests/test_nvf.py -k populated` → passed on the live page
- O3: `git merge-base --is-ancestor 12760b8 HEAD` → exit 0

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run a84baebf-8f67-4b69-bd0e-8782ae61d936)
- codex-diff r1: not obtained (quota_exhausted, agent-mcp run e7438cec-89c3-40ae-bb75-dd1a132baef3)
