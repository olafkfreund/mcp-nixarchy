"""Direct /nix/store path inspection for MCP-NixOS server.

Exposes ls/read over an explicit absolute store path, read directly from disk
without a `nix` subprocess. A path is resolved once, must end up inside a store
object, and the resolved path is the one that is opened. `flake_inputs` uses the
same two functions, so there is one set of limits.
"""

import asyncio
import io
import os
import stat

from ..config import MAX_FILE_SIZE, MAX_STORE_ENTRIES, MAX_STORE_OUTPUT
from ..utils import _format_size, _resolve_store_path, error

_MAX_LINK_TARGET = 200


def _check_query(query: str) -> tuple[str, str]:
    """Return (resolved path, error message) for a user-supplied store path; one of them is empty."""
    path = query.strip()
    if not path:
        return "", "Store path required (e.g., '/nix/store/<hash>-<name>')"
    if not path.startswith("/"):
        return "", f"Absolute store path required, got {query!r}"
    resolved = _resolve_store_path(path)
    if resolved is None:
        return "", f"Invalid store path: must stay within /nix/store/<hash>-<name>, got {query!r}"
    return resolved, ""


def _printable(name: str) -> str:
    """Replace the bytes of a file name that are not valid UTF-8."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def _describe_entry(directory: str, name: str) -> str:
    """Return a line for a file (with its size) or a link (with its target)."""
    path = os.path.join(directory, name)
    try:
        info = os.lstat(path)
        if not stat.S_ISLNK(info.st_mode):
            return f"  {_printable(name)} ({_format_size(info.st_size)})"
        target = _printable(os.readlink(path))
    except OSError:
        return f"  {_printable(name)}"
    if len(target) > _MAX_LINK_TARGET:
        target = target[:_MAX_LINK_TARGET] + "..."
    return f"  {_printable(name)} -> {target}"


def _list_directory(path: str, label: str, limit: int) -> str:
    """List a directory (blocking). At most `limit` entries are shown, directories first."""
    dirs: list[str] = []
    others: list[str] = []
    links = 0
    stopped = False
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                if len(dirs) + len(others) == MAX_STORE_ENTRIES:
                    stopped = True
                    break
                if entry.is_dir(follow_symlinks=False):
                    dirs.append(entry.name)
                else:
                    others.append(entry.name)
                    links += entry.is_symlink()
    except FileNotFoundError:
        return error(f"Path not found: {label}", "NOT_FOUND")
    except NotADirectoryError:
        return error(f"Not a directory: {label}", "NOT_DIRECTORY")
    except PermissionError:
        return error(f"Permission denied: {label}", "PERMISSION_ERROR")
    except OSError as exc:
        return error(f"Cannot list directory: {exc}", "OS_ERROR")

    total = len(dirs) + len(others)
    if total == 0:
        return f"Directory '{label}' is empty."

    shown_dirs = sorted(dirs)[:limit]
    shown_others = sorted(others)[: limit - len(shown_dirs)]
    shown = len(shown_dirs) + len(shown_others)

    header = f"Contents of {label} ({len(dirs)} dirs, {len(others) - links} files"
    header += f", {links} links):" if links else "):"
    if shown < total:
        header += f" showing {shown} of {total}"
    if stopped:
        header += f" (stopped after {MAX_STORE_ENTRIES} entries, there are more)"

    lines = [header, ""]
    lines += [f"  {_printable(name)}/" for name in shown_dirs]
    lines += [_describe_entry(path, name) for name in shown_others]
    return "\n".join(lines)


def _read_text(path: str, label: str, limit: int) -> str:
    """Read a text file (blocking). At most `limit` lines and MAX_STORE_OUTPUT bytes are returned."""
    try:
        # O_NONBLOCK: opening a pipe must not wait for a writer.
        with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                return error(f"Not a regular file: {label}", "NOT_A_FILE")
            size = _format_size(info.st_size)
            if info.st_size > MAX_FILE_SIZE:
                return error(f"File too large: {size} (max {_format_size(MAX_FILE_SIZE)})", "FILE_TOO_LARGE")
            data = f.read(MAX_FILE_SIZE)
    except FileNotFoundError:
        return error(f"File not found: {label}", "NOT_FOUND")
    except IsADirectoryError:
        return error(f"'{label}' is a directory. Use type='ls' to list contents.", "IS_DIRECTORY")
    except PermissionError:
        return error(f"Permission denied: {label}", "PERMISSION_ERROR")
    except OSError as exc:
        return error(f"Cannot read file: {exc}", "OS_ERROR")

    if b"\x00" in data[:8192]:
        return error(f"Binary file detected: {label} ({size})", "BINARY_FILE")

    # newline=None reads \r\n and \r as line ends, like a file opened in text mode.
    lines = [line.rstrip("\n") for line in io.StringIO(data.decode("utf-8", "replace"), newline=None)]
    shown: list[str] = []
    left = MAX_STORE_OUTPUT
    stopped = False
    for line in lines[:limit]:
        encoded = line.encode()
        if len(encoded) > left:
            if left:
                shown.append(encoded[:left].decode("utf-8", "ignore"))
            stopped = True
            break
        shown.append(line)
        left = max(0, left - len(encoded) - 1)

    header = [f"File: {label}", f"Size: {size}", ""]
    if len(shown) < len(lines):
        header += [f"(Showing {len(shown)} of {len(lines)} lines)", ""]
    if stopped:
        header += [f"(Stopped after {_format_size(MAX_STORE_OUTPUT)} of text)", ""]
    return "\n".join(header + shown)


async def _store_ls(query: str, limit: int) -> str:
    """List the contents of a directory inside /nix/store."""
    path, err_msg = await asyncio.to_thread(_check_query, query)
    if err_msg:
        return error(err_msg, "INVALID_PATH")
    return await asyncio.to_thread(_list_directory, path, query.strip(), limit)


async def _store_read(query: str, limit: int) -> str:
    """Read a text file inside /nix/store."""
    path, err_msg = await asyncio.to_thread(_check_query, query)
    if err_msg:
        return error(err_msg, "INVALID_PATH")
    return await asyncio.to_thread(_read_text, path, query.strip(), limit)
