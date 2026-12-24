---
status: approved
issue: 10
tiers:
  1: "standard - changes a published tool parameter and its handling, with regression tests"
  2: "light - documentation and one error string; the access check is not touched and has an existing test"
reviewers:
  - codex (plan)  # plan review: not every step is light
  - codex (diff)  # diff review by a second provider
files:
  - plan/2026-12-23-10-flake-inputs-paths.md
  - mcp_nixos/server.py
  - .pi/extensions/mcp-nixos.ts
  - tests/test_flake_inputs.py
  - tests/test_store.py
  - README.md
  - AGENTS.md      # CLAUDE.md is a symlink to this file
  - mcp_nixos/skills/mcp-nixos/SKILL.md
dependencies: []
---

# Plan: flake-inputs outside $HOME (documentation) and an honest `limit=20`

Intent: `intent/2026-12-23-10-flake-inputs-paths.md` (approved, all
recommendations accepted).

## Why

- `flake-inputs` only accepts a named flake directory under the server's
  current directory or `$HOME`. A system flake elsewhere (a real `/etc/nixos`)
  is refused, and nothing says there is already a way to reach it.
- `limit=20` cannot be asked for in `flake-inputs` `ls`/`read` and `store`
  `ls`/`read`. 20 is also the default, so the server returns up to 500.

## Proposed outcome

- **O1.** The docs and the refusal message say how to reach a flake elsewhere:
  start the server in that flake's directory.
- **O2.** Over HTTP nothing gets wider.
- **O3.** The access rule behaves exactly as before, whatever the transport.
- **O4.** `limit=20` returns at most 20; no `limit` still returns up to 500
  where it does today.

## Design

Decided in the intent: the directory rule does not change (option D). So the
intent's question 2 (how to detect stdio) falls away, HTTP `store` reads are a
separate issue, and this task stays routine.

**Why D works.** The allowed roots are the server's own working directory and
`$HOME`, and leaving `source` out means "the flake in the working directory".
Checked with a probe (HOME and the flake in separate directories, `nix`
mocked): with the server's working directory set to the flake, leaving `source`
out, the full path, `.` and a subdirectory were accepted; a sibling directory
was refused.

**`limit`.** The parameter becomes `int | None`, default `None`. After the
existing range checks:

```python
line_limit = limit or DEFAULT_LINE_LIMIT  # flake-inputs and store ls/read
limit = limit or 20                       # everything else, unchanged
```

`0` is still rejected, because the range checks run first and skip only `None`.
These two lines replace the four `== 20` / `!= 20` special cases.

Effect on the published schema (checked on FastMCP 4.2.8): `limit` changes from
`{"type": "integer", "default": 20}` to
`{"anyOf": [{"type": "integer"}, {"type": "null"}], "default": null}`. It stays
optional. Omitted, `null`, `20` and `"20"` were all accepted.

Rejected: keeping `int` with `0` meaning "no limit". The schema type would not
change, but `0` would turn from an error into a magic value.

**Risks.**

- A client that always sends `limit: 20` now gets 20 lines or entries, not 500.
  That is what it asked for.
- Upstream `mcp-nixos` has the same `== 20` code, so a later upstream merge can
  conflict in these lines.
- A server started in the system flake's directory treats that flake as "the
  current project". If the user cannot write there and `flake.lock` is missing
  or out of date, the call fails (tested in the intent). The docs say so.
- Unchanged and out of scope: `ls` still allows at most an explicit 100 while
  its default is 500.

## Done when

| Outcome | Proven by | When |
|---|---|---|
| O1 docs and refusal message name the way | refusal test from step 2; `grep -n "cd /etc/nixos && exec nix run" README.md` | pre-merge |
| O2 HTTP not wider | existing HTTP tests in `tests/test_flake_inputs.py` pass unchanged | pre-merge |
| O3 access rule unchanged | `git diff origin/main -- mcp_nixos/server.py` shows only the message string changed in the rule block; `test_source_outside_cwd_and_home_rejected` passes | pre-merge |
| O4 explicit 20 honoured, default kept | new tests from step 1 | pre-merge |

## Steps

Commands run inside `nix develop`. Line numbers are from `5ca25a5`.

1. `limit`.
   - `mcp_nixos/server.py:275-279`: type `int | None`, default `None`.
     Description: "Max results, 1-100. flake-inputs read and store read allow
     1-2000 lines. Omit for the default: 500 for flake-inputs and store
     ls/read, 20 otherwise."
   - `server.py:341-349`: add `limit is not None and` to the three range
     checks, then add the two assignment lines from Design.
   - `server.py:518-537`: delete the `read_limit` block and the `ls_limit`
     line; pass `line_limit` to `_flake_inputs_ls` and `_flake_inputs_read`.
   - `server.py:556-570`: same for `_store_ls` and `_store_read`; delete the
     comments about default promotion.
   - `.pi/extensions/mcp-nixos.ts:184`: the description says "Default 20". Say
     "omit for the default: 500 for flake-inputs/store ls/read, 20 otherwise".
     Pi only forwards `limit` when set (line 256), so no other change.
   - `tests/test_flake_inputs.py:503-533`: this test passes `limit=20` to mean
     "default". Remove that argument. Add: explicit 20 reaches
     `_flake_inputs_read` and `_flake_inputs_ls` as 20; no `limit` reaches
     `ls` as 500; `limit=0` is an error.
   - `tests/test_store.py`: add the same for `_store_read` and `_store_ls`
     (explicit 20 gives 20, omitted gives 500).
   - The bundled skills need no change for `limit`: `SKILL.md:49` already says
     `read` defaults to 500.
   - Verify: `pytest tests/test_flake_inputs.py tests/test_store.py
     tests/test_tool_annotations.py tests/test_skills.py --no-cov`,
     `mypy mcp_nixos`, `ruff check .`, `ruff format --check .`.
   Deps: none
   Traps: no `# noqa` or `# type: ignore`; replies stay plain text.
   Skills: none

2. Say how to reach a flake elsewhere.
   - `server.py:508`: change only the message text to "flake-inputs only reads
     flakes under the current directory or $HOME. For a flake elsewhere, start
     the server in that flake's directory (the MCP client's cwd setting, or a
     `cd` wrapper) and omit source." Keep `SECURITY_ERROR`. The text is fixed,
     so it reveals nothing about the refused path. Do not touch lines 503-507
     or 509-512. In `test_source_outside_cwd_and_home_rejected`, keep the
     existing assertions; add one new test for the hint instead.
   - `server.py:262`: "a flake directory under the server's working directory
     or $HOME".
   - `README.md:123-124` (path rule): add that "current working directory" is
     the server's; that a system flake elsewhere works by starting the server
     there and leaving `source` out; the config below; and that it needs a
     current `flake.lock` if the directory is not writable (`nix` may create
     one where it is).

     ```json
     {"command": "sh", "args": ["-c", "cd /etc/nixos && exec nix run github:olafkfreund/mcp-nixarchy"]}
     ```

     This matches the README's `nix run` examples. Add that with the package
     installed (overlay), `exec mcp-nixarchy` works too.

     Some clients have a `cwd` setting that does the same (Codex has one).
   - `mcp_nixos/skills/mcp-nixos/SKILL.md:48` and `AGENTS.md:191` (note 7; `CLAUDE.md` is a symlink to it):
     one sentence with the same pointer.
   - Verify: `pytest tests/test_flake_inputs.py tests/test_skills.py --no-cov`.
   Deps: none
   Traps: the access condition is a security rule from issue 1; only its
   message changes. No private host names or paths in the docs.
   Skills: none

## Post-merge

None.

## Tests

- The commands in the steps, then `pytest -m "not integration"` once before the
  PR. Expected: all pass.
- Dry run of step 1's code on a scratch copy: 498 unit tests passed and 1
  failed, the `limit=20` test at `tests/test_flake_inputs.py:503` that step 1
  rewrites. `mypy` and `ruff` were clean.

## Rollback

Revert the commits. There is no stored data or configuration to undo.

## Deviations

None yet.

## Evidence

- 1: `pytest tests/ -m "not integration"` → 509 passed, with the new limit tests for flake-inputs and store
- 1: `ruff check .`, `ruff format --check mcp_nixos tests`, `mypy mcp_nixos`, `nix build` → all exit 0
- 2: `sh -c "cd <flake outside $HOME> && exec mcp-nixarchy"` in a FastMCP client → flake-inputs accepted, `/usr` refused with the new hint
- 2: the same with `exec nix run github:olafkfreund/mcp-nixarchy` → flake-inputs accepted
- O1: `pytest -k refusal_says_how` → passed
- O2: `pytest tests/test_flake_inputs.py` → the existing HTTP tests pass unchanged
- O3: `git diff origin/main -- mcp_nixos/server.py` → only the message changed in the rule block; `test_source_outside_cwd_and_home_rejected` passes unchanged
- O4: `pytest -k "explicit_limit_20 or default_limit_is_500"` → passed

## Review triage

- codex-plan r1: not obtained (quota_exhausted, agent-mcp run ccad91b6-8291-482a-b4ce-efdcd9811dc0)
- codex-diff r1: not obtained (quota_exhausted, agent-mcp run 31366f66-6e6c-464c-9dd3-ce6940256277)
