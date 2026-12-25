"""Tests for direct /nix/store path access (action=store)."""

import os
import tempfile
from unittest.mock import patch

import pytest
from mcp_nixos.server import (
    _store_ls,
    _store_read,
    nix,
)
from mcp_nixos.sources.store import _list_directory, _read_text
from mcp_nixos.utils import _resolve_store_path

# Get underlying function from MCP tool wrapper (see tests/test_flake_inputs.py).
nix_fn = getattr(nix, "fn", nix)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["ls", "read"])
@pytest.mark.parametrize(("args", "expected"), [({}, 500), ({"limit": 20}, 20)])
async def test_explicit_limit_20_is_kept(kind, args, expected):
    with patch(f"mcp_nixos.server._store_{kind}", return_value="ok") as call:
        await nix_fn(action="store", type=kind, query="/nix/store/abc-x", **args)
    assert call.call_args[0][1] == expected


def _pick_real_store_dir() -> str | None:
    """Return an existing, readable /nix/store/<entry> directory, or None if not available."""
    if not os.path.isdir("/nix/store"):
        return None
    for entry in os.listdir("/nix/store"):
        if entry.startswith("."):
            continue
        candidate = f"/nix/store/{entry}"
        if os.path.isdir(candidate) and not os.path.islink(candidate):
            try:
                os.listdir(candidate)
            except OSError:
                continue
            return candidate
    return None


def _find_text_file_in_dir(root: str, max_files: int = 200) -> str | None:
    """Find a small text file under `root`, or None if none found quickly."""
    count = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            count += 1
            if count > max_files:
                return None
            path = os.path.join(dirpath, name)
            try:
                if os.path.islink(path):
                    continue
                size = os.path.getsize(path)
                if size == 0 or size > 64 * 1024:
                    continue
                with open(path, "rb") as f:
                    chunk = f.read(4096)
                if b"\x00" in chunk:
                    continue
                # Ensure it decodes as UTF-8-ish
                chunk.decode("utf-8", errors="strict")
                return path
            except (OSError, UnicodeDecodeError):
                continue
    return None


def _find_binary_file_in_dir(root: str, max_files: int = 500) -> str | None:
    """Find a binary file under `root` below `MAX_FILE_SIZE`, or None if none found quickly.

    The size cap matters because `_store_read` rejects files over
    `MAX_FILE_SIZE` with `FILE_TOO_LARGE` before the binary check runs —
    and many /nix/store binaries (compiled libraries, CA bundles, etc.)
    exceed the 1 MB default. Picking one over the cap would short-circuit
    the test on an unrelated error.
    """
    from mcp_nixos.config import MAX_FILE_SIZE

    count = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            count += 1
            if count > max_files:
                return None
            path = os.path.join(dirpath, name)
            try:
                if os.path.islink(path):
                    continue
                size = os.path.getsize(path)
                if size == 0 or size >= MAX_FILE_SIZE:
                    continue
                with open(path, "rb") as f:
                    chunk = f.read(4096)
                if b"\x00" in chunk:
                    return path
            except OSError:
                continue
    return None


@pytest.mark.unit
class TestStoreLsPathValidation:
    """Reject non-store and path-traversal queries before touching the filesystem."""

    @pytest.mark.asyncio
    async def test_empty_query_rejected(self):
        """Empty query rejected."""
        result = await _store_ls("", 500)
        assert "Error" in result
        assert "store path required" in result.lower()

    @pytest.mark.asyncio
    async def test_relative_path_rejected(self):
        """Relative path rejected."""
        result = await _store_ls("nix/store/foo", 500)
        assert "Error" in result
        assert "INVALID_PATH" in result

    @pytest.mark.asyncio
    async def test_non_store_path_rejected(self):
        """Non store path rejected."""
        result = await _store_ls("/tmp", 500)
        assert "Error" in result
        assert "INVALID_PATH" in result
        assert "/nix/store/" in result

    @pytest.mark.asyncio
    async def test_etc_passwd_rejected(self):
        """Etc passwd rejected."""
        result = await _store_ls("/etc/passwd", 500)
        assert "Error" in result
        assert "INVALID_PATH" in result

    @pytest.mark.asyncio
    async def test_path_traversal_rejected(self):
        """Path traversal rejected."""
        result = await _store_ls("/nix/store/../etc/passwd", 500)
        assert "Error" in result
        assert "INVALID_PATH" in result


@pytest.mark.unit
class TestStoreLsRealPath:
    """Exercise the happy path against a real /nix/store entry if available."""

    @pytest.mark.asyncio
    async def test_ls_real_store_dir(self):
        """Ls real store dir."""
        store_dir = _pick_real_store_dir()
        if store_dir is None:
            pytest.skip("/nix/store not available or empty")

        result = await _store_ls(store_dir, 500)
        assert not result.startswith("Error (")
        assert store_dir in result
        # `_pick_real_store_dir` may pick a valid but empty store output
        # (nixpkgs produces empty directories for some derivations). Accept
        # either the "Contents of ..." header or the empty-directory message.
        assert ("dirs" in result and "files" in result) or "is empty" in result

    @pytest.mark.asyncio
    async def test_ls_honours_limit(self):
        """limit=1 against a real store dir must not dump the full listing."""
        if not os.path.isdir("/nix/store"):
            pytest.skip("/nix/store not available")
        big_dir = None
        checked_dirs = 0
        for entry in sorted(e for e in os.listdir("/nix/store") if not e.startswith(".")):
            candidate = os.path.join("/nix/store", entry)
            if os.path.isdir(candidate) and not os.path.islink(candidate):
                checked_dirs += 1
                try:
                    if len(os.listdir(candidate)) >= 2:
                        big_dir = candidate
                        break
                except OSError:
                    continue
                if checked_dirs >= 50:
                    break
        if big_dir is None:
            pytest.skip("no /nix/store entry with 2+ children found")

        result = await _store_ls(big_dir, 1)
        assert not result.startswith("Error (")
        assert "showing 1 of" in result
        # Exactly one entry line (two-space indent) should follow the header/blank line.
        entry_lines = [ln for ln in result.splitlines() if ln.startswith("  ")]
        assert len(entry_lines) == 1, f"expected one entry line, got {entry_lines}"


@pytest.mark.unit
class TestStoreLsMissing:
    """NOT_FOUND for a validly shaped but non-existent store path."""

    @pytest.mark.asyncio
    async def test_nonexistent_path(self):
        """Nonexistent path."""
        if not os.path.isdir("/nix/store"):
            pytest.skip("/nix/store not available")

        bogus = "/nix/store/00000000000000000000000000000000-does-not-exist"
        result = await _store_ls(bogus, 500)
        assert "Error" in result
        assert "NOT_FOUND" in result


@pytest.mark.unit
class TestStoreReadPathValidation:
    """Same guardrails as _store_ls but for read."""

    @pytest.mark.asyncio
    async def test_empty_query_rejected(self):
        """Empty query rejected."""
        result = await _store_read("", 20)
        assert "Error" in result
        assert "INVALID_PATH" in result

    @pytest.mark.asyncio
    async def test_non_store_path_rejected(self):
        """Non store path rejected."""
        result = await _store_read("/tmp/foo", 20)
        assert "Error" in result
        assert "INVALID_PATH" in result

    @pytest.mark.asyncio
    async def test_path_traversal_rejected(self):
        """Path traversal rejected."""
        result = await _store_read("/nix/store/../etc/passwd", 20)
        assert "Error" in result
        assert "INVALID_PATH" in result


@pytest.mark.unit
class TestStoreReadNotFound:
    """read on a missing file returns NOT_FOUND."""

    @pytest.mark.asyncio
    async def test_missing_file(self):
        """Missing file."""
        if not os.path.isdir("/nix/store"):
            pytest.skip("/nix/store not available")

        bogus = "/nix/store/00000000000000000000000000000000-nope/bin/nope"
        result = await _store_read(bogus, 20)
        assert "Error" in result
        assert "NOT_FOUND" in result


@pytest.mark.unit
class TestStoreReadIsDirectory:
    """read on a directory returns IS_DIRECTORY with a helpful hint."""

    @pytest.mark.asyncio
    async def test_directory_target(self):
        """Directory target."""
        store_dir = _pick_real_store_dir()
        if store_dir is None:
            pytest.skip("/nix/store not available or empty")

        result = await _store_read(store_dir, 20)
        assert "Error" in result
        assert "IS_DIRECTORY" in result
        assert "type='ls'" in result


@pytest.mark.unit
class TestStoreReadTextFile:
    """Read a real text file out of /nix/store and confirm formatting + truncation."""

    @pytest.mark.asyncio
    async def test_read_text_file(self):
        """Read text file."""
        store_dir = _pick_real_store_dir()
        if store_dir is None:
            pytest.skip("/nix/store not available or empty")
        text_file = _find_text_file_in_dir(store_dir)
        if text_file is None:
            pytest.skip("no small text file found in first store entry")

        result = await _store_read(text_file, 2000)
        assert not result.startswith("Error (")
        assert f"File: {text_file}" in result
        assert "Size:" in result

    @pytest.mark.asyncio
    async def test_read_truncates_with_limit(self):
        # Use a tempfile mounted... no — _resolve_store_path requires /nix/store/
        # So instead find a real multi-line text file in /nix/store.
        """Read truncates with limit."""
        store_dir = _pick_real_store_dir()
        if store_dir is None:
            pytest.skip("/nix/store not available or empty")

        # Find a file with at least a few lines
        candidate: str | None = None
        for dirpath, _dirnames, filenames in os.walk(store_dir):
            for name in filenames:
                path = os.path.join(dirpath, name)
                try:
                    if os.path.islink(path):
                        continue
                    size = os.path.getsize(path)
                    if size == 0 or size > 64 * 1024:
                        continue
                    with open(path, "rb") as f:
                        chunk = f.read(4096)
                    if b"\x00" in chunk:
                        continue
                    # Needs at least 3 lines for a meaningful truncation test
                    if chunk.count(b"\n") >= 3:
                        candidate = path
                        break
                except OSError:
                    continue
            if candidate is not None:
                break

        if candidate is None:
            pytest.skip("no multi-line text file found in first store entry")

        result = await _store_read(candidate, 1)
        assert not result.startswith("Error (")
        assert "Showing 1 of" in result


@pytest.mark.unit
class TestStoreReadBinaryFile:
    """read on a binary file returns a BINARY_FILE error that includes the size."""

    @pytest.mark.asyncio
    async def test_read_binary_file(self):
        """Read binary file."""
        store_dir = _pick_real_store_dir()
        if store_dir is None:
            pytest.skip("/nix/store not available or empty")
        binary_file = _find_binary_file_in_dir(store_dir)
        if binary_file is None:
            pytest.skip("no binary file found in first store entry")

        result = await _store_read(binary_file, 20)
        assert "Error" in result
        assert "BINARY_FILE" in result
        assert binary_file in result
        # Size annotation should be present (bytes/KB/MB/GB)
        assert any(unit in result for unit in (" B)", " KB)", " MB)", " GB)"))


@pytest.mark.unit
class TestStoreRouting:
    """Routing of action=store through the top-level nix() tool."""

    @pytest.mark.asyncio
    async def test_invalid_type(self):
        """Invalid type."""
        result = await nix_fn(
            action="store",
            type="invalid",
            query="/nix/store/00000000000000000000000000000000-x",
        )
        assert "Error" in result
        # Anchor on the specific wording so future error rewrites can't
        # silently satisfy a permissive substring match (e.g. "fails",
        # "thread" happen to contain "ls"/"read").
        assert "Type must be" in result
        assert "ls, read" in result or "ls or read" in result

    @pytest.mark.asyncio
    async def test_missing_query_for_ls(self):
        """Missing query for ls."""
        result = await nix_fn(action="store", type="ls")
        assert "Error" in result
        assert "Query required" in result
        assert "/nix/store/" in result

    @pytest.mark.asyncio
    async def test_missing_query_for_read(self):
        """Missing query for read."""
        result = await nix_fn(action="store", type="read")
        assert "Error" in result
        assert "Query required" in result

    @pytest.mark.asyncio
    async def test_read_limit_validation(self):
        """Read limit validation."""
        result = await nix_fn(
            action="store",
            type="read",
            query="/nix/store/00000000000000000000000000000000-x/file",
            limit=3000,
        )
        assert "Error" in result
        assert "2000" in result

    @pytest.mark.asyncio
    async def test_non_store_path_rejected_through_tool(self):
        """Non store path rejected through tool."""
        result = await nix_fn(action="store", type="ls", query="/tmp")
        assert "Error" in result
        assert "INVALID_PATH" in result


@pytest.mark.unit
class TestStorePlainText:
    """Store output must remain plain text (no JSON/XML leakage)."""

    @pytest.mark.asyncio
    async def test_error_output_is_plain_text(self):
        """Error output is plain text."""
        result = await _store_ls("/tmp", 500)
        # No JSON braces or XML tags in error output
        assert not result.strip().startswith("{")
        assert not result.strip().startswith("<")

    @pytest.mark.asyncio
    async def test_read_error_is_plain_text(self):
        """Read error is plain text."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = await _store_read(tmpdir, 20)
            assert not result.strip().startswith("{")
            assert not result.strip().startswith("<")


HASH = "0123456789abcdfghijklmnpqrsvwxyz"


@pytest.mark.unit
class TestResolveStorePath:
    """Only paths that end up inside a real store object are served."""

    @pytest.mark.parametrize("path", [f"/nix/store/{HASH}-hello-1.0", f"/nix/store/{HASH}-hello-1.0/bin/hello"])
    def test_store_objects(self, path):
        assert _resolve_store_path(path) == path

    @pytest.mark.parametrize(
        "path",
        [
            "/etc/passwd",
            "/nix/store",
            "/nix/store/",
            "/nix/store/.links",
            "/nix/store/.links/abc",
            "/nix/store/abc-short-hash",
            f"/nix/store/{HASH}",
            f"/nix/store/{HASH}-",
            f"/nix/store/{HASH}-hello/../../../etc/passwd",
            f"/nix/store/{HASH.replace('0', 'e')}-not-a-nix-hash",
            f"/nix/store/{HASH}-nul\0byte",
        ],
    )
    def test_everything_else(self, path):
        assert _resolve_store_path(path) is None

    def test_a_link_is_judged_by_where_it_points(self, tmp_path):
        inside, outside = tmp_path / "inside", tmp_path / "outside"
        inside.symlink_to(f"/nix/store/{HASH}-hello")
        outside.symlink_to("/etc")
        assert _resolve_store_path(str(inside)) == f"/nix/store/{HASH}-hello"
        assert _resolve_store_path(str(outside)) is None

    @pytest.mark.asyncio
    async def test_other_folders_of_the_store_are_refused(self):
        assert "INVALID_PATH" in await _store_ls("/nix/store/.links", 5)
        assert "INVALID_PATH" in await _store_read("/nix/store/.links/abc", 5)

    @pytest.mark.asyncio
    async def test_the_resolved_path_is_the_one_opened(self, tmp_path):
        """The path is not looked up a second time after the check."""
        (tmp_path / "real").mkdir()
        (tmp_path / "real" / "f").write_text("checked")
        with patch("mcp_nixos.sources.store._resolve_store_path", return_value=str(tmp_path / "real")):
            assert "  f (7 B)" in await _store_ls("/somewhere/else", 5)
        with patch("mcp_nixos.sources.store._resolve_store_path", return_value=str(tmp_path / "real" / "f")):
            assert "checked" in await _store_read("/somewhere/else", 5)


@pytest.mark.unit
class TestLimits:
    def test_links_are_shown_and_not_followed(self, tmp_path):
        (tmp_path / "sub").mkdir()
        (tmp_path / "file").write_text("x")
        (tmp_path / "link").symlink_to("/etc")
        (tmp_path / "long").symlink_to("x" * 300)
        result = _list_directory(str(tmp_path), "label", 10)
        assert result.startswith("Contents of label (1 dirs, 1 files, 2 links):")
        assert "  sub/\n" in result
        assert "  link -> /etc\n" in result
        assert "  long -> " + "x" * 200 + "..." in result

    def test_a_huge_folder_stops_at_the_entry_limit(self, tmp_path, monkeypatch):
        for i in range(10_050):
            (tmp_path / f"f{i}").touch()
        looked_at = []
        real = os.lstat
        monkeypatch.setattr(os, "lstat", lambda path, **kw: looked_at.append(path) or real(path, **kw))
        result = _list_directory(str(tmp_path), "label", 5)
        assert "stopped after 10000 entries" in result
        assert "showing 5 of 10000" in result
        assert len(looked_at) == 5

    def test_one_long_line_stops_at_the_byte_limit(self, tmp_path):
        (tmp_path / "f").write_text("\u00e9" * (512 * 1024))
        result = _read_text(str(tmp_path / "f"), "label", 2000)
        assert "Stopped after 256.0 KB" in result
        assert 255 * 1024 < len(result.encode()) < 257 * 1024
        assert "\ufffd" not in result

    def test_many_lines_stop_at_the_byte_limit(self, tmp_path):
        (tmp_path / "f").write_text(("x" * 499 + "\n") * 1500)
        result = _read_text(str(tmp_path / "f"), "label", 2000)
        assert "Stopped after 256.0 KB" in result
        assert len(result.encode()) < 257 * 1024

    def test_a_line_that_fills_the_limit_exactly(self, tmp_path):
        (tmp_path / "f").write_text("x" * (256 * 1024) + "\nnext")
        result = _read_text(str(tmp_path / "f"), "label", 2000)
        assert "(Showing 1 of 2 lines)" in result
        assert "Stopped after 256.0 KB" in result
        assert result.endswith("x")

    def test_a_file_over_the_size_limit_is_refused(self, tmp_path):
        (tmp_path / "f").write_text("x" * (1024 * 1024 + 1))
        assert "FILE_TOO_LARGE" in _read_text(str(tmp_path / "f"), "label", 5)

    def test_only_regular_files_are_read(self, tmp_path):
        os.mkfifo(tmp_path / "pipe")
        assert "NOT_A_FILE" in _read_text(str(tmp_path / "pipe"), "label", 5)

    def test_text_file(self, tmp_path):
        (tmp_path / "f").write_bytes(b"one\r\ntwo\nthree")
        assert _read_text(str(tmp_path / "f"), "label", 5) == "File: label\nSize: 14 B\n\none\ntwo\nthree"
        assert "(Showing 2 of 3 lines)\n\none\ntwo" in _read_text(str(tmp_path / "f"), "label", 2)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_a_long_store_listing_can_be_shown_in_full(tmp_path):
    for i in range(600):
        (tmp_path / f"f{i:03}").write_text("x")
    with patch("mcp_nixos.sources.store._resolve_store_path", side_effect=str):
        default = await nix_fn(action="store", type="ls", query=str(tmp_path))
        full = await nix_fn(action="store", type="ls", query=str(tmp_path), limit=2000)
    assert "showing 500 of 600" in default
    assert "showing" not in full
    assert len([ln for ln in full.splitlines() if ln.startswith("  f")]) == 600
