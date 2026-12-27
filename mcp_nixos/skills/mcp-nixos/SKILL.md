---
name: mcp-nixos
description: >-
  Use for multi-step Nix ecosystem research and inspection via mcp-nixos
  (`nix` and `nix_versions`): mapping CLI binaries to packages, comparing
  NixOS channels, querying Noogle lib functions, NixHub metadata, FlakeHub
  flakes, NixOS Wiki / nix.dev docs, nixarchy options and manual pages, local
  flake inputs, or /nix/store paths
  without falling back to `nix search`, `nix eval`, `gh api`, or web search.
  For editing NixOS/Home Manager/darwin/Nixvim/NVF module configs, use
  nixos-option-verification instead; for pinning a specific/older package
  version, use nix-version-pinning instead.
license: MIT
metadata:
  server: mcp-nixarchy
---

# Using `mcp-nixos` Effectively

Prefer `nix` and `nix_versions` over local Nix evaluation or web scraping:

| Instead of | Use `mcp-nixos` |
|---|---|
| `nix search` / `nix-env -qa` / `nix eval` | `nix {"action": "search"|"info", ...}` |
| `curl` / web search on NixOS, Home Manager, darwin, Nixvim, NVF, Noogle, FlakeHub, Wiki, nix.dev, nixarchy | `nix` with the matching `source` |
| `gh api repos/NixOS/nixpkgs` for package history | `nix_versions {"package": "..."}` or `nix {"action": "search"|"info", "source": "nixhub", ...}` |
| `find /nix/store` / `ls /nix/store` brute-force scanning | `nix {"action": "store", ...}` (explicit `/nix/store/<entry>` path only) or `nix {"action": "flake-inputs", ...}` |

## Source Capabilities & Sharp Edges

1. **Binary → package vs. package → binaries:**
   - Find which package provides an exact binary (`rg`, `psql`, `magick`): `nix {"action": "search", "query": "rg", "type": "programs"}`.
   - List binaries shipped by a package (plus per-system store paths & flake refs): `nix {"action": "info", "source": "nixhub", "query": "ripgrep"}`.
2. **Unsupported action/source combinations:**
   - `action="browse"` works **only** on `home-manager`, `darwin`, `nixvim`, `nvf`, `nixarchy`, and `noogle` (never `source="nixos"` — use `action="search"` with `type="options"`).
   - `action="info"` is unsupported on `source="flakes"` (use `action="search"`).
   - `action="stats"` is unsupported on `wiki`, `nix-dev`, `nixhub`, and `nixarchy-docs`.
3. **Top-level category discovery via `browse`:** Omit `query` (e.g., `nix {"action": "browse", "source": "home-manager"}`) to list every top-level category with option counts. `browse` caps output at 100 items.
4. **Channel format & scope:** `channel` applies **only** to `source="nixos"` (`unstable`, `stable`, or bare release like `"26.11"` / `"26.05"` — strip any `nixos-` prefix). Run `nix {"action": "channels"}` to confirm active channels.
5. **NixHub / `action="cache"` constraints:** `action="cache"` and `nix_versions` resolve via **NixHub** using NixHub package names (not dotted nixpkgs attribute paths) and ignore `channel`. Brand-new versions from `search.nixos.org` may not be indexed in NixHub yet — omit `version` to check the latest NixHub-indexed version, and omit `system` to check all architectures concurrently.
6. **Exact vs. normalized `info` matching:**
   - `home-manager` and `darwin` `info` require exact, case-sensitive paths (strip `home-manager.users.<name>.`).
   - `nixvim` uses standalone unprefixed paths (strip `programs.nixvim.`).
   - `nvf` auto-normalizes `programs.nvf.[settings.]vim.*` → `vim.*`.
   - `flakehub` `info` requires `"org/project"` format (e.g., `"oxalica/rust-overlay"`).
   - `wiki` `info` returns the section-0 intro summary; `nix-dev` `info` returns full page markdown.
7. **Local inspection (`flake-inputs` & `store`):**
   - Over the HTTP transport `flake-inputs` needs `MCP_NIXOS_ALLOW_FLAKE_INPUTS=1` on the server, and `store` needs `MCP_NIXOS_ALLOW_STORE=1`.
   - `flake-inputs` only accepts a flake directory under the server's working directory or `$HOME`. For a flake elsewhere, start the server in that flake's directory and omit `source`.
   - `flake-inputs` with `"type": "lock"` only reads `flake.lock` (address, commit, date) and needs no `nix`. The other types require the `nix` CLI, a `flake.nix` and a `flake.lock` (run `nix flake lock` when it is missing). It downloads locked inputs that are not in the store yet, refuses projects with local `path:` or `file:` inputs, and only lists inputs with git submodules or LFS. Transitive inputs use dot-flattened names (`flake-parts.nixpkgs-lib:flake.nix`), and `type="ls"` and `type="read"` allow `limit` up to `2000` (default `500`), also for `store`.
   - `store` needs a local `/nix/store` (no `nix` CLI), requires an explicit `/nix/store/<entry>` path (not `/nix/store` itself), refuses binaries, and caps files at 1 MB and one answer at 256 KB. Links are shown as `name -> target`.
8. **nixarchy sources:** `nixarchy` holds the distribution's module options (`search`, `info`, `browse`, `stats`); `nixarchy-docs` holds its manual (`search`, then `info` with a page name such as `ai`). Results say whether they came from the installed copy or GitHub, which may differ from the installed version.

For copy-pasteable multi-step examples across all sources, read `references/recipes.md`.
