---
status: draft
issue: 45
tiers:
  1: "standard — a merge with two code conflicts, covered by both test suites"
reviewers:
  - codex (plan)   # default plan review by another provider
  - codex (diff)   # default diff review by another provider
files:
  - plan/2027-01-01-45-merge-upstream-v3.2.4.md
  - mcp_nixos/**
  - tests/**
  - README.md
  - AGENTS.md
dependencies: []
---

# Plan: merge upstream mcp-nixos v3.2.4

## Why

Upstream is 7 commits ahead of the fork (`6f45aa6`, v3.2.4). One of them fixes
something v5.1.0 gets wrong. Checked on 2027-01-01 with the installed server:
`info boot.initrd.compressor` (type `option`) answers

    Default: <rendered-html><p><code>zstd</code> if the kernel supports it (5.9+), <code>gzip</code>
    if not</p>
    </rendered-html>

## Proposed outcome

- **O1.** NixOS option defaults, examples and descriptions contain no `<rendered-html>` markup and no HTML entities.
- **O2.** A stats count that is missing, negative or not a whole number shows as `unavailable`, and a real zero shows as `0`.
- **O3.** What the fork already does better still works: browse accepts a trailing dot and any letter case, and option info shows "Declared in".
- **O4.** The next upstream merge starts from v3.2.4.
- **O5.** The release runs on p620, razer and p510.

## Design

Merge `6f45aa6` with a merge commit, as was done for v3.2.2 (#36). A trial merge
(`git merge-tree`) gives these conflicts:

| File | Keep |
|---|---|
| `mcp_nixos/sources/base.py` (line 410) | The fork's `options_below(options, prefix)`. It already handles the trailing dot of upstream #246, and letter case as well. |
| `mcp_nixos/sources/nixos.py`, `_stats_nixos` (line 650) | Upstream's `count()`. Same behaviour as the fork's `_count()`, with a stricter check of the value (#244). Taking it ends this conflict for later merges. |
| `.release-please-manifest.json`, `pyproject.toml`, `RELEASE_NOTES.md` | The fork's. Release Please owns them. |
| `README.md`, `AGENTS.md` | The fork's text, with upstream's new counts (150K+ packages, 26K+ options, NVF 2.6K+) and the two `utils.HTTP` mentions. |
| `website/**` | Stays deleted. |

The rest merges without conflict: `_option_text()` and its use in option search
and info (#242), the flakes stats check (#244) and `_option_matches` (#246).

Rejected: cherry-picking only #242. It is smaller, but git would then offer the
same 7 commits, and their conflicts, again at the next merge.

Risk: a part that merges without conflict can still undo a fork change in the
same function. The step therefore compares the result with `origin/main`.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 no markup in option fields | upstream's `TestRenderedHtmlOptionFields` and a live `info boot.initrd.compressor` | pre-merge |
| O2 stats counts | upstream's `TestStatsCountHandling` | pre-merge |
| O3 fork behaviour kept | the fork's own tests, unchanged, and upstream's `test_browse_prefix_with_trailing_dot` | pre-merge |
| O4 next merge starts from v3.2.4 | `git merge-base --is-ancestor 6f45aa6 origin/main` after the merge | post-merge |
| O5 release on all three hosts | the installed server on each host reports the new version and answers live queries | post-merge |

## Steps

1. Merge `6f45aa6` and resolve the conflicts as in the Design table.
   → verify by the full offline suite, the live tests, ruff, mypy, `nix build`,
   `nix flake check`, the live `info boot.initrd.compressor`, and
   `git diff origin/main -- .github pyproject.toml .release-please-manifest.json RELEASE_NOTES.md website`
   showing nothing.
   Deps: none
   Traps: fetch without tags; upstream's tests may expect `mcp-nixos` names or
   messages the fork words differently: change the test's wording, never what it
   checks; no existing fork test is weakened.
   Skills: none

## Post-merge

Each item waits for the one before it.

1. Merge the pull request with a merge commit, not a squash.
2. Merge the Release Please pull request (expected: v5.1.1) when its CI is green.
   Check the tag and `nix run` from it.
3. Open a pull request in `olafkfreund/nixarchy` that moves the pin
   (`flake.nix` and `flake.lock`), with the same checks as for v5.0.0, and merge
   it when its CI is green.
4. Move the nixarchy pin in `nixos_config` by that repository's own rules and deploy
   p620, razer and p510, one at a time and announced on the agent bus. p510 is
   included by the owner's request of 2027-01-01 ("deployed and working on all hosts").
5. On each host, run live queries against the installed server and check that
   the Claude Code and Codex entries start the new version.

## Tests

- `pytest tests/ -m "not integration"`: all pass.
- `pytest tests/ -m integration`: all pass; the GitHub manual test may be
  skipped when the API quota is used up.
- `ruff check`, `ruff format --check`, `mypy mcp_nixos`: clean.
- `nix build` and `nix flake check`: pass.

## Rollback

Before the release: revert the merge commit with `git revert -m 1`. After it:
move the nixarchy pin back to v5.1.0, and switch a host back to its previous
generation. Published tags are never moved.

## Deviations

None yet.

## Evidence

None yet.

## Review triage

None yet.
