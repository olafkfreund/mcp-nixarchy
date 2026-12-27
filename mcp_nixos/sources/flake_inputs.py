"""Flake inputs functionality for MCP-NixOS server.

The inputs come from the project's flake.lock. Each one is checked here, and nix
is asked to fetch exactly the checked entries. The project's flake.nix is never
evaluated and the project is never written to.
"""

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from ..utils import _resolve_store_path, error
from .store import _list_directory, _read_text


def _check_nix_available() -> bool:
    """Check if nix command is available on the system."""
    return shutil.which("nix") is not None


def _get_check_nix_available() -> Callable[[], bool]:
    """Get the _check_nix_available function, allowing for test mocking via server module."""
    # This allows tests to mock at mcp_nixos.server._check_nix_available
    # pylint: disable=import-outside-toplevel
    from .. import server

    return server._check_nix_available


def _get_run_nix_command() -> Callable[..., Coroutine[Any, Any, tuple[bool, str, str]]]:
    """Get the _run_nix_command function, allowing for test mocking via server module."""
    # pylint: disable=import-outside-toplevel
    from .. import server

    return server._run_nix_command


async def _run_nix_command(args: list[str], stdin: str | None = None, timeout: int = 60) -> tuple[bool, str, str]:
    """Run a nix command in its own process group. Returns (success, stdout, stderr).

    The whole group is ended when the call times out, fails or is cancelled.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            "nix",
            "--extra-experimental-features",
            "nix-command flakes fetch-tree",
            *args,
            stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd="/",
            start_new_session=True,
        )
    except FileNotFoundError:
        return False, "", "nix command not found"
    except OSError as e:
        return False, "", str(e)

    finished = False
    try:
        data = None if stdin is None else stdin.encode()
        stdout, stderr = await asyncio.wait_for(process.communicate(data), timeout=timeout)
        finished = True
        return process.returncode == 0, stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace")
    except TimeoutError:
        return False, "", "Command timed out"
    finally:
        if not finished:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()


# =============================================================================
# Reading and checking flake.lock
# =============================================================================

MAX_LOCK_SIZE = 1024 * 1024
MAX_INPUTS = 1000
MAX_NAME_LENGTH = 1000
MAX_FACT_LENGTH = 300  # one entry can be shown under a thousand names
_OPEN_HOSTS = {
    "api.flakehub.com",
    "channels.nixos.org",
    "codeberg.org",
    "flakehub.com",
    "git.sr.ht",
    "github.com",
    "gitlab.com",
    "releases.nixos.org",
}
_FORGES = {"github", "gitlab", "sourcehut"}
_URL_TYPES = {"git", "hg", "tarball", "file"}
_REMOTE_URL_RE = re.compile(r"(https?|ssh|git)://[^/\s-]\S*")


class LockError(Exception):
    """flake.lock is missing, broken, or names an input that is not fetched."""


@dataclass(frozen=True)
class LockedInput:
    """One input from flake.lock: either `fetch` for nix, or the reason why it is only listed."""

    fetch: dict[str, Any] | None
    note: str = ""


def _read_lock(flake_dir: str) -> dict[str, Any]:
    """Read flake.lock (blocking). Error messages never quote the file."""
    if not os.path.isfile(os.path.join(flake_dir, "flake.nix")):
        raise LockError(f"Not a flake directory: {flake_dir} (no flake.nix found)")
    path = os.path.join(flake_dir, "flake.lock")
    if not os.path.isfile(path):
        raise LockError(f"No flake.lock in {flake_dir}. Run `nix flake lock` there first.")
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_LOCK_SIZE + 1)
        if len(data) > MAX_LOCK_SIZE:
            raise LockError("flake.lock is larger than 1 MB")
        lock = json.loads(data)
    except OSError as e:
        raise LockError(f"Cannot read flake.lock: {e.strerror}") from None
    except (ValueError, RecursionError):
        raise LockError("flake.lock is not valid JSON") from None
    if not isinstance(lock, dict):
        raise LockError("flake.lock has an unknown format")
    return lock


def _is_entry(locked: Any) -> bool:
    return isinstance(locked, dict) and "type" in locked and all(isinstance(v, str | int) for v in locked.values())


def _check_input(name: str, locked: Any) -> LockedInput:
    """Decide what may happen with one locked input. Anything not known to be remote is refused."""
    if not _is_entry(locked):
        raise LockError(f"Input '{name}' has an unknown format in flake.lock")
    kind = locked.get("type")
    if kind == "path" and not str(locked.get("path", "/")).startswith("/"):
        return LockedInput(None, f"part of the flake that names it: {locked['path']}")
    if kind in _URL_TYPES:
        if not _REMOTE_URL_RE.fullmatch(str(locked.get("url", ""))):
            raise LockError(f"Input '{name}' is a local or unknown address; only remote inputs are supported")
    elif kind not in _FORGES:
        raise LockError(f"Input '{name}' is local or of an unknown type; only remote inputs are supported")
    if not locked.get("narHash"):
        raise LockError(f"Input '{name}' has no narHash in flake.lock")
    # The lock does not say where these extra files come from, so they cannot be checked.
    for key, what in (("submodules", "git submodules"), ("lfs", "git LFS")):
        if locked.get(key):
            return LockedInput(None, f"not fetched: it uses {what}")
    return LockedInput({k: v for k, v in locked.items() if k != "dir"})


def _input_entries(lock: dict[str, Any]) -> dict[str, Any]:
    """Return the unchecked `locked` entry of every input by name, nested ones as `parent.child`."""
    result: dict[str, Any] = {}
    try:
        nodes = lock["nodes"]
        waiting = [("", lock["root"])]
        while waiting:
            parent, key = waiting.pop()
            for name, target in nodes[key].get("inputs", {}).items():
                if isinstance(target, list):  # `follows`: the same input under another name
                    continue
                full_name = f"{parent}.{name}" if parent else name
                # Also ends a lock file that refers to itself.
                if len(result) == MAX_INPUTS or len(full_name) > MAX_NAME_LENGTH:
                    raise LockError(f"flake.lock has more than {MAX_INPUTS} inputs, or very long names")
                # Else one input could hide another one from the checks, or repeat without end.
                if not name or full_name in result:
                    raise LockError("flake.lock has empty or ambiguous input names")
                result[full_name] = nodes[target].get("locked")
                waiting.append((full_name, target))
    except (KeyError, TypeError, AttributeError):
        raise LockError("flake.lock has an unknown format") from None
    return result


def _locked_inputs(lock: dict[str, Any]) -> dict[str, LockedInput]:
    """Check every input. Raises when one is refused."""
    return {name: _check_input(name, locked) for name, locked in _input_entries(lock).items()}


def _address(locked: dict[str, Any]) -> str:
    """Where an input comes from, without the parts of an address that can hold credentials."""
    kind = locked["type"]
    if kind in _FORGES:
        host = locked.get("host")
        shown = host if re.fullmatch(r"[A-Za-z0-9.-]+(:\d+)?", str(host)) else "another host"
        return f"{kind} {locked.get('owner')}/{locked.get('repo')}" + (f" on {shown}" if host else "")
    if kind == "path":
        return f"path {locked.get('path')}"
    try:
        url = urlsplit(str(locked.get("url", ""))[:MAX_FACT_LENGTH])
    except ValueError:
        return f"{kind} (address not shown)"
    host = url.netloc.rpartition("@")[2]
    if not host and (url.scheme != "file" or not url.path.startswith("/")):
        return f"{kind} (address not shown)"
    # Other servers may use a secret path as the key to a download.
    if url.scheme in ("http", "https") and host not in _OPEN_HOSTS:
        return f"{kind} {url.scheme}://{host}/... (path not shown)"
    return f"{kind} {url.scheme}://{host}{url.path}"


def _lock_entry(name: str, locked: Any) -> list[str]:
    """Describe one input of flake.lock, and why it cannot be opened."""
    facts = []
    if _is_entry(locked):
        facts.append(f"Address: {_address(locked)}")
        if rev := locked.get("rev"):
            facts.append(f"Commit: {rev}")
        with contextlib.suppress(KeyError, TypeError, ValueError, OverflowError, OSError):
            facts.append(f"Date: {datetime.fromtimestamp(locked['lastModified'], UTC):%Y-%m-%d}")
    try:
        reason = _check_input(name, locked).note
    except LockError as e:
        reason = str(e)
    if reason:
        facts.append(f"Cannot be opened: {reason}")
    # The values come from the project: keep each on its own line.
    return [f"* {' '.join(name.split())}", *(f"  {' '.join(fact[:MAX_FACT_LENGTH].split())}" for fact in facts), ""]


def _fetch_expression(entries: list[dict[str, Any]]) -> str:
    """Return the fixed nix expression that fetches the entries, which go in as one JSON string."""
    # Encoded twice: as JSON, then as a string literal. json.dumps leaves only ${ to escape for nix.
    literal = json.dumps(json.dumps(entries)).replace("${", "\\${")
    return f"map (entry: (builtins.fetchTree entry).outPath) (builtins.fromJSON {literal})"


async def _fetch_inputs(inputs: dict[str, LockedInput]) -> dict[str, str]:
    """Let nix fetch checked inputs and return their store paths by name."""
    by_key = {json.dumps(i.fetch, sort_keys=True): i.fetch for i in inputs.values() if i.fetch}
    if not by_key:
        return {}
    success, stdout, stderr = await _get_run_nix_command()(
        ["eval", "--json", "--file", "-"], stdin=_fetch_expression(list(by_key.values()))
    )
    if not success:
        raise LockError(f"Failed to fetch flake inputs: {stderr.strip()}")
    try:
        paths = json.loads(stdout)
    except ValueError:
        raise LockError("Unexpected answer from nix") from None
    if not isinstance(paths, list) or len(paths) != len(by_key) or not all(isinstance(p, str) for p in paths):
        raise LockError("Unexpected answer from nix")
    if None in await asyncio.to_thread(lambda: [_resolve_store_path(p) for p in paths]):
        raise LockError("Unexpected answer from nix")
    found = dict(zip(by_key, paths, strict=True))
    return {name: found[json.dumps(i.fetch, sort_keys=True)] for name, i in inputs.items() if i.fetch}


def _inside_input(input_path: str, subpath: str) -> str | None:
    """Resolve a path in an input once; return it only if it stays inside that input."""
    root = _resolve_store_path(input_path)
    resolved = _resolve_store_path(os.path.join(input_path, subpath)) if subpath else root
    if root is None or resolved is None:
        return None
    return resolved if resolved == root or resolved.startswith(root + os.sep) else None


# =============================================================================
# Flake inputs main implementation functions
# =============================================================================


async def _flake_inputs_lock(flake_dir: str) -> str:
    """Show address, commit and date of every input from flake.lock, without nix or a download."""
    try:
        inputs = _input_entries(await asyncio.to_thread(_read_lock, flake_dir))
    except LockError as e:
        return error(str(e), "FLAKE_ERROR")
    if not inputs:
        return "No inputs found for this flake."
    lines = [f"Locked flake inputs ({len(inputs)} found):", f"Flake path: {os.path.abspath(flake_dir)}", ""]
    for name, locked in sorted(inputs.items()):
        lines += _lock_entry(name, locked)
    return "\n".join(lines).strip()


async def _flake_inputs_list(flake_dir: str) -> str:
    """List all flake inputs with their store paths."""
    if not _get_check_nix_available()():
        return error("Nix is not installed or not in PATH", "NIX_NOT_FOUND")
    try:
        inputs = _locked_inputs(await asyncio.to_thread(_read_lock, flake_dir))
        paths = await _fetch_inputs(inputs)
    except LockError as e:
        return error(str(e), "FLAKE_ERROR")
    if not inputs:
        return "No inputs found for this flake."

    lines = [f"Flake inputs ({len(inputs)} found):", f"Flake path: {os.path.abspath(flake_dir)}", ""]
    for name, locked in sorted(inputs.items()):
        lines += [f"* {name}", f"  {paths.get(name) or f'({locked.note})'}", ""]
    return "\n".join(lines).strip()


async def _open_input(flake_dir: str, name: str, subpath: str, limit: int, show: Callable[[str, str, int], str]) -> str:
    """Fetch one input and show a path in it with `_list_directory` or `_read_text`."""
    try:
        inputs = _locked_inputs(await asyncio.to_thread(_read_lock, flake_dir))
        if name not in inputs:
            available = ", ".join(sorted(inputs)[:10])
            more = f" ... and {len(inputs) - 10} more" if len(inputs) > 10 else ""
            return error(f"Input '{name}' not found. Available: {available}{more}", "NOT_FOUND")
        if not inputs[name].fetch:
            return error(f"Input '{name}' cannot be opened ({inputs[name].note})", "NOT_FETCHED")
        paths = await _fetch_inputs({name: inputs[name]})
    except LockError as e:
        return error(str(e), "FLAKE_ERROR")

    path = await asyncio.to_thread(_inside_input, paths[name], subpath)
    if path is None:
        return error(f"Invalid path: must stay within {name}", "SECURITY_ERROR")
    return await asyncio.to_thread(show, path, f"{name}:{subpath}" if subpath else name, limit)


async def _flake_inputs_ls(flake_dir: str, query: str, limit: int) -> str:
    """List a directory in a flake input. Query: 'input_name' or 'input_name:subpath'."""
    if not _get_check_nix_available()():
        return error("Nix is not installed or not in PATH", "NIX_NOT_FOUND")
    name, _, subpath = query.partition(":")
    return await _open_input(flake_dir, name, subpath.lstrip("/"), limit, _list_directory)


async def _flake_inputs_read(flake_dir: str, query: str, limit: int) -> str:
    """Read a file from a flake input. Query: 'input_name:path/to/file'."""
    if not _get_check_nix_available()():
        return error("Nix is not installed or not in PATH", "NIX_NOT_FOUND")
    if ":" not in query:
        return error("Read requires 'input:path' format (e.g., 'nixpkgs:flake.nix')", "INVALID_FORMAT")
    name, _, subpath = query.partition(":")
    subpath = subpath.lstrip("/")
    if not subpath:
        return error("File path required (e.g., 'nixpkgs:flake.nix')", "INVALID_FORMAT")
    return await _open_input(flake_dir, name, subpath, limit, _read_text)
