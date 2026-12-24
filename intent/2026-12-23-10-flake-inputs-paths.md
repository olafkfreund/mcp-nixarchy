---
status: approved
issue: 10
author: olafkfreund
---

# Intent: flake-inputs directory rule over stdio and HTTP

## Problem

`flake-inputs` lists and reads the dependencies ("inputs") of a flake. You can
name a flake directory, but it must be inside the server's current directory or
`$HOME`. This applies to both transports:

- **stdio**: the server runs on your machine, started by your AI client.
- **HTTP**: the server is reached over the network.

So a real `/etc/nixos` directory is refused over stdio, although the client
there is your own.

This fork added the rule on purpose, in issue #1 (decision A5 in
`spec/2026-10-02-1-mcp-nixarchy.md`): a prompt-injected agent could point the
tool at an untrusted flake and have `nix` evaluate it. Refusing `/etc/nixos`
was named there as an accepted cost. Upstream has no such rule.

On the owner's machine `/etc/nixos` is a link into `$HOME`.
The check follows links first, so here it would be accepted. It is refused
where `/etc/nixos` is a real directory.

Separately, `limit=20` cannot be asked for in `flake-inputs` `ls`/`read` and
`store` `ls`/`read`. The server cannot tell it from "no limit given" and
returns up to 500 instead. The parameter description says so
(`server.py:275-279`), so this is documented but surprising.

### Who can reach what today

| Caller | `flake-inputs` on a named directory | `store` (read any `/nix/store` path) |
|---|---|---|
| stdio | under current directory or `$HOME` | yes |
| HTTP, default | refused | yes |
| HTTP, `MCP_NIXOS_ALLOW_FLAKE_INPUTS=1` | under the **server's** current directory or `$HOME` | yes |

Three things that matter for the design:

1. **The directory rule limits which flake you can name, not what gets read.**
   I made a flake under a fake `$HOME` with an input pointing to a directory
   outside it. That directory was copied into `/nix/store` and listed.
2. **The call has side effects.** It runs `nix flake archive`. That copies the
   flake and its inputs into `/nix/store`, and in my test it created a
   `flake.lock` in the flake directory. The tool is still marked read-only
   (`server.py:242`).
3. **What is copied stays readable.** `store` then reads it, also over HTTP
   where `flake-inputs` itself is refused (tested by setting the HTTP
   environment variable, not with a running HTTP server). The server sets up no
   login (`server.py:196`).

## Proposed outcome

- **O1.** Over stdio, `flake-inputs` works on a flake directory outside the
  current directory and `$HOME` (for example a real `/etc/nixos`), as far as
  the open questions below allow.
- **O2.** Over HTTP nothing gets wider: refused by default, and with the opt-in
  still limited to the server's current directory and `$HOME`.
- **O3.** When the server cannot tell which transport it is on, the stricter
  rule applies.
- **O4.** `limit=20` returns at most 20, and no `limit` still returns up to 500
  where it does today.

## Affected users and systems

- People running the server over stdio with a system flake outside `$HOME`.
- Anyone running it over HTTP, above all with the opt-in set.
- The Pi extension (`.pi/extensions/mcp-nixos.ts:17`), which calls the tool
  function directly without starting the server.
- `server.py:493-539` (rule), `server.py:275-279` and `518-570` (limit, also
  used by `store`), `server.py:669-701` (transport start),
  `tests/test_flake_inputs.py`, and the texts that describe the rule or limit:
  `server.py:262`, `mcp_nixos/skills/mcp-nixos/SKILL.md:48`, `README.md:119` and
  `123-124`.

## Constraints

Must stay protected:

- HTTP callers must not gain access to any directory they cannot reach today.
- Reads inside an input stay inside `/nix/store`, links resolved
  (`sources/flake_inputs.py:203`, `:292`).
- A refused path must not reveal whether it exists (`server.py:506-508`).

Compatibility: no `# noqa` or `# type: ignore`; replies stay plain text.

## Open questions

1. **What may a stdio caller name?**
   - A. Any directory you can read.
   - B. Today's rule, plus directories you list in a new setting.
   - C. Today's rule, plus `/etc/nixos`.
   - D. No code change to the rule: document that starting the server in your
     system flake's directory (the client's `cwd` setting) already allows it.

   The caller is your user account, but the one choosing the path is the AI
   model, which can be steered by text it reads. Under A it could copy any
   flake you can read into `/nix/store`, where other local users can read it.
   For a flake outside git, that means every file in the directory. `nix` would
   also evaluate that flake and fetch its inputs. A therefore reverses the
   issue #1 decision for stdio.

   **Recommendation: D.** The rule was a deliberate security choice, a way
   around it already exists, and nobody has reported being blocked. With D, O1
   is met by documentation, O2 and O3 need no change, question 2 falls away,
   and the remaining work (documentation and `limit`) is routine. Choose B if
   you want one server to reach several flakes outside `$HOME`. A is the widest:
   it removes the protection for every stdio user.

   Limit on any option: if you cannot write to the flake directory, the call
   fails when `flake.lock` is missing or out of date (tested). With a current
   lock it works. I did not test a root-owned git checkout. Is failing there
   acceptable? **Recommendation:** yes, keep the server from writing around it.
2. **How does the server know it is on stdio?** Today it reads
   `MCP_NIXOS_TRANSPORT` (`server.py:494`), and an unset value looks like stdio
   even if something else started the server over HTTP or imported it.
   **Recommendation:** relax the rule only when the server's own start code
   (`main()`) has started stdio. Everything else, including the Pi extension,
   keeps today's rule. Should Pi be relaxed too? I recommend not in this task.
3. **Should HTTP `store` reads be limited as well?** **Recommendation:** not
   here. Open a separate issue and keep this change to `flake-inputs` and
   `limit`.
4. **Fix `limit=20` in this task?** **Recommendation:** yes, as its own step:
   make "no limit" a distinct value. It changes the published tool parameter,
   and the existing test that passes `limit=20` to mean "default"
   (`tests/test_flake_inputs.py:503-533`) must change.
