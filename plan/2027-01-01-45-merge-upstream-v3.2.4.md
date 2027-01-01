---
status: approved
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

- **O1.** NixOS option fields that the index stores as `<rendered-html>` come back as plain text: no HTML tags, entities decoded, and placeholders such as `<name>` kept. Fields without that wrapper stay exactly as written.
- **O2.** When one NixOS stats count is missing, negative or not a whole number, it shows as `unavailable` and the other count is still shown; a real zero shows as `0`. When both fail, the answer is `Failed to retrieve statistics`. An invalid flake count answers `Flake indices not found`.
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
| `mcp_nixos/sources/base.py`, imports | Git adds upstream's `_option_matches` import without a conflict. Drop it: only the discarded side used it. |
| `.release-please-manifest.json`, `pyproject.toml`, `RELEASE_NOTES.md` | The fork's. Release Please owns them. |
| `README.md`, `AGENTS.md` | The fork's text, with upstream's new counts (150K+ packages, 26K+ options, NVF 2.6K+) and the two `utils.HTTP` mentions. |
| `website/**` | Stays deleted. |

The rest merges without conflict: `_option_text()` and its use in option search
and info (#242), the flakes stats check (#244) and `_option_matches` (#246).

`_option_text()` removes only known HTML tags, so that placeholders survive. An
HTML tag missing from its list would stay visible. This does not happen today: on
2027-01-01 the helper was run over all 26,314 options of the unstable index
(26,388 wrapped fields), and what it left was text meant to be there, such as
`<name>`, `<path>` and a description that talks about `<html>`. No extra handling is added.

Rejected: cherry-picking only #242. It is smaller, but git would then offer the
same 7 commits, and their conflicts, again at the next merge.

Risk: a part that merges without conflict can still undo a fork change in the
same function. The step therefore compares the result with `origin/main`.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 no markup in option fields | upstream's `TestRenderedHtmlOptionFields` and a live `info boot.initrd.compressor` | pre-merge |
| O2 stats counts | upstream's `TestStatsCountHandling`, plus one added case for the count `1.5` | pre-merge |
| O3 fork behaviour kept | the fork's own tests, unchanged, and upstream's `test_browse_prefix_with_trailing_dot` | pre-merge |
| O4 next merge starts from v3.2.4 | `git merge-base --is-ancestor 6f45aa6 origin/main` after the merge | post-merge |
| O5 release on all three hosts | the installed server on each host reports the new version and answers live queries | post-merge |

## Steps

1. Merge `6f45aa6` and resolve the conflicts as in the Design table. Add the
   count `1.5` to the cases of `test_stats_nixos_count_handling`.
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
   the Claude Code and Codex entries start the new version. On p510 the Codex entry
   is a fixed store path until olafkfreund/nixos_config#4045 is done, so update it by hand.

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

- The fork's README has no option counts, so upstream's new counts were not taken over.

## Evidence

- 1: d2b54f7
- 1: `pytest tests/ -m "not integration"` (in three parts) → 870 passed
- 1: `pytest tests/ -m integration` → 83 passed, 1 skipped (GitHub API quota)
- 1: `ruff check . && ruff format --check mcp_nixos tests && mypy mcp_nixos` → clean
- 1: `nix build` and `nix flake check` → pass
- 1: `git diff origin/main -- .github pyproject.toml .release-please-manifest.json RELEASE_NOTES.md website` → empty
- O1: `info boot.initrd.compressor` on the new build → "Default: zstd if the kernel supports it (5.9+), gzip if not"; `TestRenderedHtmlOptionFields` passes
- O1: scan of every unstable option description against v5.1.0 → 643 differ: 605 by decoded entities or list dashes, 38 by a placeholder that v5.1.0 dropped; none lost text
- O2: `pytest tests/test_tools.py -k TestStatsCountHandling` → passes, with the added 1.5 case
- O3: `browse home-manager Programs.Git.` on the new build → finds the options; the fork's tests are unchanged and pass

## Review triage

- codex-plan r1: 4 findings
- codex-plan r1 F1 [blocker] O1 promises no entities in any field, but upstream's test keeps an unwrapped `&amp;` as written => fixed (plan/2027-01-01-45-merge-upstream-v3.2.4.md)
- codex-plan r1 F2 [blocker] O2 leaves out the two error answers, and no test covers a fractional count => fixed (plan/2027-01-01-45-merge-upstream-v3.2.4.md)
- codex-plan r1 F3 tags outside the helper's list, such as `<wbr>`, stay visible => rejected: none occurs in the 26,388 wrapped fields of the live index; recorded in Design
- codex-plan r1 F4 the merge leaves an unused import in `base.py` => fixed (plan/2027-01-01-45-merge-upstream-v3.2.4.md)
- codex-diff r1: 3 findings
- codex-diff r1 F1 `_option_text` also changes a value that contains `<rendered-html>` without being enclosed by it => rejected: no option field on unstable, beta or 26.05 has this (scan of 2027-01-01, 77,423 wrapped fields); upstream's helper is kept unchanged so later merges stay clean
- codex-diff r1 F2 adjacent blocks without a space between them run together => rejected: none in the same scan; v5.1.0 behaved the same
- codex-diff r1 F3 a `>` inside a quoted attribute leaks text => rejected: none in the same scan; v5.1.0 behaved the same
