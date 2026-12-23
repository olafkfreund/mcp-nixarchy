---
status: approved
issue: 12
tiers:
  1: "standard — removes published names in two files; checked by nix eval and nix build"
  2: "light — two one-line documentation edits, checked by git grep"
reviewers:
  - codex (plan) # plan review: step 1 is not light
  - codex (diff) # owner policy: diff review by another provider
files:
  - pyproject.toml
  - flake.nix
  - README.md
  - AGENTS.md
  - plan/2026-12-23-12-remove-alias.md
dependencies: []
---

# Plan: remove the `mcp-nixos` aliases (#12)

## Why

This fork renamed `mcp-nixos` to `mcp-nixarchy` and kept the old names for one
release. The code says "remove after v3.2". Release 3.3.0 (PR #9) goes out first,
with the aliases still in it, because it repairs NVF options for users. This
removal is the next release, 4.0.0.

## Proposed outcome

- **O1.** The package installs only the `mcp-nixarchy` command.
- **O2.** The flake offers only the `mcp-nixarchy` names (and `default`).
- **O3.** The docs no longer promise an alias.
- **O4.** Release 4.0.0 tells readers that the old names are gone.
- **O5.** The owner's config no longer runs the old command.

## Design

### What goes

| Alias | Where |
|---|---|
| `mcp-nixos` command | `pyproject.toml:59` |
| `pkgs.mcp-nixos` from `overlays.default` | `flake.nix:123` |
| `lib.mkMcpNixos` | `flake.nix:127` |
| `packages.<system>.mcp-nixos` | `flake.nix:225` |
| `apps.<system>.mcp-nixos` | `flake.nix:235` |

### What stays

- The Python module `mcp_nixos`, the `MCP_NIXOS_*` variables and the client key `nixos`.
- The bundled skill `mcp_nixos/skills/mcp-nixos/` and its `skill://mcp-nixos/...`
  addresses (`tests/test_skills.py:23-25`, `.github/workflows/ci.yml:85-86`).
- `.pi/extensions/mcp-nixos.ts`: the file name is not an alias, and it imports
  the Python module directly (line 17).
- Prose that means the upstream project or the server, such as the skill texts.
- `overlays.fastmcp3` (`flake.nix:112`): deprecated, but from upstream and not
  marked for v3.2.
- Old `plan/`, `spec/` and `intent/` files: history.

### Who breaks, and how they notice

| Who | What they see |
|---|---|
| Config that runs the `mcp-nixos` command | The MCP client says the `nixos` server failed to start (command not found). |
| `nix run …#mcp-nixos`, `packages.…mcp-nixos`, `lib.mkMcpNixos` | Nix evaluation error: attribute missing. |
| `pkgs.mcp-nixos` with `overlays.default` | **No error.** nixpkgs has its own `mcp-nixos` (3.0.2 in our locked nixpkgs), so they silently get the upstream server, without the nixarchy sources. The release note must say this. |

The repo has 0 forks and 0 stars, so outside users are probably few.
`nix run github:olafkfreund/mcp-nixarchy` (the default app) does not change.

### The owner's own machines

The owner's system configuration (a separate repository) runs the old command in
two places: the Codex MCP entry, which breaks, and a VS Code template, which
breaks for new profiles only. Both can change now, because `mcp-nixarchy` is
already installed there. The breakage only arrives once that configuration
picks up a release without the aliases. nixarchy itself already uses the new
name (`modules/home.nix:317`).

### Marking it for release-please

Removing public names is a breaking change, so release-please picks 4.0.0:

```
feat!: remove the mcp-nixos aliases (#12)

BREAKING CHANGE: the mcp-nixos command, flake package, app, overlay attribute
and lib.mkMcpNixos are gone. Use mcp-nixarchy and lib.mkMcpNixarchy. Note that
pkgs.mcp-nixos now silently resolves to the nixpkgs (upstream) package.
```

Merge this **after** release PR #9. When squashing, paste the message by hand:
the repo builds it from the commit messages, and the footer can end up in the
middle of it.

Rejected: putting it in 3.3.0 with a `Release-As` footer. It delays the NVF
repair, and a minor version would break names.

### Alternative: keep the aliases

Drop the "remove after" comments and keep the five lines. Nothing breaks and
upstream merges stay slightly easier. The cost is two names for everything.

Also rejected: replacing `pkgs.mcp-nixos` with a `throw`. It would stop the
silent fallback, but it also hides nixpkgs' real package from consumers.

### Risk

Upstream still uses `mcp-nixos` as its main name (`upstream/main`
`pyproject.toml` scripts; `flake.nix:122,125`). Later syncs may conflict on
these lines or bring a name back. Keep our side.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 only the `mcp-nixarchy` command | `nix build` then `ls result/bin` | pre-merge |
| O2 only the new flake names | the `nix eval` commands under Tests | pre-merge |
| O3 no alias promised in docs | `git grep` under Tests | pre-merge |
| O4 4.0.0 announces the removal | notes in the next release PR after the merge | post-merge |
| O5 the owner's config is updated | the search described under Tests finds nothing | pre-merge |

## Steps

Before merge (another repo, its own issue and approval, not part of this diff):
change the two lines described above to `mcp-nixarchy`.

1. `pyproject.toml:59` and `flake.nix:123,127,225,235`: delete the alias lines.
   `packages` and `apps` keep `rec` (`default` uses it); `overlays.default`
   (`flake.nix:121`) drops it.
   → verify by the Tests commands.
   Deps: none
   Traps: keep the module name `mcp_nixos`; no version bump by hand.
   Skills: none
2. `README.md:11`: replace the last sentence with "The old `mcp-nixos` command,
   package and flake app were removed; use `mcp-nixarchy`." `AGENTS.md:7`: drop ", and the `mcp-nixos` command is an alias for
   `mcp-nixarchy`". → verify by `git grep`.
   Deps: 1
   Traps: `CLAUDE.md` is a symlink to `AGENTS.md`; do not edit it.
   Skills: none

## Post-merge

1. Check that the new release PR is `v4.0.0` and lists the breaking change.

## Tests

```bash
nix eval --json .#packages.x86_64-linux --apply builtins.attrNames  # ["default","mcp-nixarchy"]
nix eval --json .#apps.x86_64-linux --apply builtins.attrNames      # ["default","mcp-nixarchy"]
nix eval --json .#lib --apply builtins.attrNames                    # ["mkMcpNixarchy"]
nix eval --impure --json --expr \
  'builtins.attrNames ((builtins.getFlake (toString ./.)).overlays.default {} {})'  # ["mcp-nixarchy"]
nix build && ls result/bin                                          # mcp-nixarchy only
git grep -nE 'remove after v3\.2|is an alias for|stay as aliases' -- ':!plan' ':!spec' ':!intent'  # nothing
```

Before the change, the four `nix eval` commands also list `mcp-nixos` /
`mkMcpNixos`. CI runs the flake check and the tests.

O5: a search of the owner's system configuration for `bin/mcp-nixos` and
`"command": "mcp-nixos"` must find nothing on its main branch.

## Rollback

Revert the commit and release a patch version.

## Deviations

None yet.

## Evidence

- 1: `nix eval` of packages, apps, lib and overlays.default → only `mcp-nixarchy`, `default` and `mkMcpNixarchy`
- 1: `nix build`, `nix flake check`, `nixfmt --check flake.nix` → all exit 0
- 1: `pytest tests/ -m "not integration"` → 499 passed
- 2: `git grep -nE 'remove after v3\.2|is an alias for|stay as aliases'` outside plan, spec and intent → no matches
- O1: `ls result/bin` → mcp-nixarchy
- O2: `nix eval` of the four attribute sets → no old names
- O3: `git grep` as in step 2 → no matches

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run bd926c30-c37c-4695-8ebe-26eb3c8204b9)
- codex-diff r1: not obtained (quota_exhausted, agent-mcp run f0577a9b-6eca-4a75-91da-eb005794916e)
