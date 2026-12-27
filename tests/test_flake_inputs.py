"""Tests for flake-inputs functionality."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from mcp_nixos.server import (
    _check_nix_available,
    _flake_inputs_list,
    _flake_inputs_ls,
    _flake_inputs_read,
    _format_size,
    _run_nix_command,
    nix,
)
from mcp_nixos.sources.flake_inputs import _fetch_expression, _inside_input

# Get underlying function from MCP tool wrapper.
# FastMCP 2.x wrapped @mcp.tool() functions as FunctionTool (with .fn); FastMCP 3.x
# and later return the plain async function. Support both.
nix_fn = getattr(nix, "fn", nix)

HASH = "0123456789abcdfghijklmnpqrsvwxyz"
GITHUB = {"type": "github", "owner": "o", "repo": "r", "rev": "0" * 40, "narHash": "sha256-x"}
LOCK_WITH_ONE_INPUT = json.dumps(
    {"version": 7, "root": "root", "nodes": {"root": {"inputs": {"a": "a"}}, "a": {"locked": GITHUB}}}
)


@pytest.mark.unit
class TestCheckNixAvailable:
    """Test _check_nix_available helper."""

    @patch("mcp_nixos.sources.flake_inputs.shutil.which")
    def test_nix_available(self, mock_which):
        mock_which.return_value = "/nix/var/nix/profiles/default/bin/nix"
        assert _check_nix_available() is True
        mock_which.assert_called_once_with("nix")

    @patch("mcp_nixos.sources.flake_inputs.shutil.which")
    def test_nix_not_available(self, mock_which):
        mock_which.return_value = None
        assert _check_nix_available() is False


@pytest.mark.unit
class TestFormatSize:
    """Test _format_size helper."""

    def test_bytes(self):
        assert _format_size(0) == "0 B"
        assert _format_size(512) == "512 B"
        assert _format_size(1023) == "1023 B"

    def test_kilobytes(self):
        assert _format_size(1024) == "1.0 KB"
        assert _format_size(1536) == "1.5 KB"
        assert _format_size(1024 * 1023) == "1023.0 KB"

    def test_megabytes(self):
        assert _format_size(1024 * 1024) == "1.0 MB"
        assert _format_size(int(1.5 * 1024 * 1024)) == "1.5 MB"

    def test_gigabytes(self):
        assert _format_size(1024 * 1024 * 1024) == "1.0 GB"
        assert _format_size(int(2.5 * 1024 * 1024 * 1024)) == "2.5 GB"


@pytest.mark.unit
class TestInsideInput:
    """`input:path` cannot leave the input it names."""

    INPUT = f"/nix/store/{HASH}-source"

    def test_paths_in_the_input(self):
        assert _inside_input(self.INPUT, "") == self.INPUT
        assert _inside_input(self.INPUT, "lib/../flake.nix") == f"{self.INPUT}/flake.nix"

    @pytest.mark.parametrize("subpath", ["..", f"../{HASH}-other/f", f"../{HASH}-source2", "../../../etc/passwd"])
    def test_paths_outside_the_input(self, subpath):
        assert _inside_input(self.INPUT, subpath) is None

    def test_an_input_outside_the_store(self):
        assert _inside_input("/etc", "passwd") is None


@pytest.mark.unit
class TestRunNixCommand:
    """Test _run_nix_command helper."""

    @pytest.mark.asyncio
    async def test_successful_command(self):
        with patch("mcp_nixos.server.asyncio.create_subprocess_exec") as mock_exec:
            mock_process = AsyncMock()
            mock_process.communicate.return_value = (b"output", b"")
            mock_process.returncode = 0
            mock_exec.return_value = mock_process

            success, stdout, stderr = await _run_nix_command(["--version"])
            assert success is True
            assert stdout == "output"
            assert stderr == ""

    @pytest.mark.asyncio
    async def test_failed_command(self):
        with patch("mcp_nixos.server.asyncio.create_subprocess_exec") as mock_exec:
            mock_process = AsyncMock()
            mock_process.communicate.return_value = (b"", b"error message")
            mock_process.returncode = 1
            mock_exec.return_value = mock_process

            success, stdout, stderr = await _run_nix_command(["invalid"])
            assert success is False
            assert stderr == "error message"

    @pytest.mark.asyncio
    async def test_nix_not_found(self):
        with patch("mcp_nixos.server.asyncio.create_subprocess_exec") as mock_exec:
            mock_exec.side_effect = FileNotFoundError()

            success, stdout, stderr = await _run_nix_command(["--version"])
            assert success is False
            assert "not found" in stderr.lower()


def lock_with(**nodes: object) -> dict:
    """A lock file whose root has the given inputs; a dict is `locked`, a tuple is (locked, inputs)."""
    result: dict = {"root": {"inputs": {name: name for name in nodes if "_" not in name}}}
    for name, value in nodes.items():
        locked, inputs = value if isinstance(value, tuple) else (value, {})
        result[name] = {"locked": locked, "inputs": inputs}
    return {"version": 7, "root": "root", "nodes": result}


def remote(kind: str, url: str, **more: object) -> dict:
    return {"type": kind, "url": url, "narHash": "sha256-x", **more}


@pytest.fixture
def project(tmp_path):
    """Return a function that writes a project with the given lock and returns its folder."""
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "flake.nix").write_text("throw ''never evaluated''")

    def write(lock: dict) -> str:
        (folder / "flake.lock").write_text(json.dumps(lock))
        return str(folder)

    return write


@pytest.fixture
def fake_nix():
    """Answer each fetch with one store path per entry, and record what nix was asked."""
    asked: list[list[dict]] = []

    async def run(args, stdin=None, timeout=60):
        assert args == ["eval", "--json", "--file", "-"]
        prefix, suffix = "map (entry: (builtins.fetchTree entry).outPath) (builtins.fromJSON ", ")"
        assert stdin.startswith(prefix) and stdin.endswith(suffix)
        entries = json.loads(json.loads(stdin[len(prefix) : -len(suffix)].replace("\\${", "${")))
        asked.append(entries)
        return True, json.dumps([f"/nix/store/{HASH}-{i}" for i in range(len(entries))]), ""

    with (
        patch("mcp_nixos.server._check_nix_available", return_value=True),
        patch("mcp_nixos.server._run_nix_command", side_effect=run),
    ):
        yield asked


LOCAL = {
    "absolute path": {"type": "path", "path": "/home/someone/folder", "narHash": "sha256-x"},
    "path without a path": {"type": "path", "narHash": "sha256-x"},
    "git file url": remote("git", "file:///home/someone/repo"),
    "git plain path": remote("git", "/home/someone/repo"),
    "git scp-like address": remote("git", "someone@host:repo"),
    "git other helper": remote("git", "ext::something"),
    "option-like host": remote("git", "ssh://-something/repo"),
    "hg file url": remote("hg", "file:///home/someone/repo"),
    "tarball file url": remote("tarball", "file:///home/someone/x.tar.gz"),
    "file url in capitals": remote("file", "FILE:///etc/passwd"),
    "url with a space in front": remote("file", " file:///etc/passwd"),
    "no url": {"type": "file", "narHash": "sha256-x"},
    "registry name": {"type": "indirect", "id": "nixpkgs", "narHash": "sha256-x"},
    "unknown type": {"type": "new", "narHash": "sha256-x"},
    "no narHash": {k: v for k, v in GITHUB.items() if k != "narHash"},
    "nested value": {**GITHUB, "owner": {"x": 1}},
    "nothing locked": None,
}


@pytest.mark.unit
class TestRefusedInputs:
    @pytest.mark.parametrize("locked", LOCAL.values(), ids=LOCAL)
    async def test_one_bad_input_refuses_the_project(self, project, fake_nix, locked):
        direct = project(lock_with(good=GITHUB, bad=locked))
        for result in (
            await _flake_inputs_list(direct),
            await _flake_inputs_ls(direct, "good", 5),
            await _flake_inputs_read(direct, "good:flake.nix", 5),
        ):
            assert "Error (FLAKE_ERROR)" in result
            assert "Input 'bad'" in result
        nested = project(lock_with(good=(GITHUB, {"bad": "bad_node"}), bad_node=locked))
        assert "Input 'good.bad'" in await _flake_inputs_list(nested)
        assert fake_nix == [], "nix must not be started"

    @pytest.mark.parametrize(
        "locked",
        [
            GITHUB,
            {**GITHUB, "type": "gitlab", "host": "gitlab.example.org"},
            {**GITHUB, "type": "sourcehut"},
            remote("git", "https://example.org/r", rev="0" * 40, revCount=3),
            remote("git", "ssh://git@example.org/r"),
            remote("git", "git://example.org/r"),
            remote("hg", "https://example.org/r"),
            remote("tarball", "https://example.org/x.tar.gz", lastModified=1),
            remote("file", "http://example.org/x"),
        ],
    )
    async def test_remote_inputs_are_fetched(self, project, fake_nix, locked):
        result = await _flake_inputs_list(project(lock_with(a=locked)))
        assert f"* a\n  /nix/store/{HASH}-0" in result
        assert fake_nix == [[locked]]


@pytest.mark.unit
class TestLockFile:
    async def test_names_follows_and_duplicates(self, project, fake_nix):
        other = {**GITHUB, "repo": "other"}
        lock = lock_with(a=(GITHUB, {"n": "n_1", "f": ["b"]}), b=other, n_1={**GITHUB, "dir": "sub"})
        result = await _flake_inputs_list(project(lock))
        assert "(3 found)" in result
        assert [line[2:] for line in result.splitlines() if line.startswith("* ")] == ["a", "a.n", "b"]
        assert len(fake_nix[0]) == 2, "`dir` is dropped, so a and a.n are the same entry"

    async def test_ls_and_read_fetch_only_the_named_input(self, project, fake_nix):
        folder = project(lock_with(a=GITHUB, b={**GITHUB, "repo": "other"}))
        await _flake_inputs_ls(folder, "b", 5)
        await _flake_inputs_read(folder, "b:f", 5)
        assert [[entry["repo"] for entry in entries] for entries in fake_nix] == [["other"], ["other"]]

    @pytest.mark.parametrize(
        ("locked", "note"),
        [
            ({"type": "path", "path": "./sub"}, "part of the flake that names it: ./sub"),
            (remote("git", "https://example.org/r", submodules=True), "it uses git submodules"),
            (remote("git", "https://example.org/r", lfs=True), "it uses git LFS"),
        ],
    )
    async def test_some_inputs_are_only_listed(self, project, fake_nix, locked, note):
        folder = project(lock_with(a=GITHUB, b=locked))
        assert note in await _flake_inputs_list(folder)
        for result in (await _flake_inputs_ls(folder, "b", 5), await _flake_inputs_read(folder, "b:f", 5)):
            assert "NOT_FETCHED" in result
            assert note in result
        assert fake_nix == [[GITHUB]]

    async def test_only_listed_inputs_need_no_nix(self, project, fake_nix):
        assert "* a\n  (part of" in await _flake_inputs_list(project(lock_with(a={"type": "path", "path": "./s"})))
        assert fake_nix == []

    async def test_a_project_without_inputs(self, project, fake_nix):
        assert "No inputs found" in await _flake_inputs_list(project(lock_with()))

    async def test_without_a_lock(self, project, fake_nix):
        folder = project({})
        os.unlink(os.path.join(folder, "flake.lock"))
        result = await _flake_inputs_list(folder)
        assert "nix flake lock" in result
        assert os.listdir(folder) == ["flake.nix"]

    async def test_without_a_flake(self, tmp_path, fake_nix):
        assert "no flake.nix found" in await _flake_inputs_list(str(tmp_path))

    @pytest.mark.parametrize(
        "text",
        [
            "secret",
            "[]",
            "{}",
            "[" * 100_000,
            '{"nodes": {"root": {"inputs": {"a": "gone"}}}, "root": "root"}',
            '{"nodes": {"root": {"inputs": {"a": {}}}}, "root": "root"}',
            '{"nodes": [], "root": "root"}',
            '"' + "x" * (1024 * 1024) + '"',
        ],
        ids=range(8),
    )
    async def test_broken_locks(self, project, fake_nix, text):
        folder = project({})
        Path(folder, "flake.lock").write_text(text)
        result = await _flake_inputs_list(folder)
        assert "Error (FLAKE_ERROR): flake.lock" in result
        assert "secret" not in result
        assert fake_nix == []

    async def test_a_lock_that_refers_to_itself_ends(self, project, fake_nix):
        for name in ("a", "a" * 900):
            lock = {"root": "root", "nodes": {"root": {"inputs": {name: "a"}}, "a": {"locked": GITHUB}}}
            lock["nodes"]["a"]["inputs"] = {name: "a", "b": "a"}
            assert "more than 1000 inputs" in await _flake_inputs_list(project(lock))
        assert fake_nix == []

    def test_values_cannot_leave_the_string(self):
        value = '${x} "; \\${y} $${z} \n é'
        expression = _fetch_expression([{"a": value}])
        assert not re.search(r"(?<!\\)\$\{", expression)
        assert "\n" not in expression

    @pytest.mark.parametrize(
        "answer", ["null", "[]", "[1]", f'{{"/nix/store/{HASH}-x": 1}}', '["/etc/passwd"]', "nonsense"]
    )
    async def test_unexpected_answers_from_nix(self, project, answer):
        with (
            patch("mcp_nixos.server._check_nix_available", return_value=True),
            patch("mcp_nixos.server._run_nix_command", return_value=(True, answer, "")),
        ):
            assert "Unexpected answer from nix" in await _flake_inputs_list(project(lock_with(a=GITHUB)))

    async def test_a_failed_fetch_is_reported(self, project):
        with (
            patch("mcp_nixos.server._check_nix_available", return_value=True),
            patch("mcp_nixos.server._run_nix_command", return_value=(False, "", "error: no network")),
        ):
            assert "no network" in await _flake_inputs_list(project(lock_with(a=GITHUB)))


@pytest.mark.unit
class TestFlakeInputsLs:
    async def test_input_not_found(self, project, fake_nix):
        result = await _flake_inputs_ls(project(lock_with(nixpkgs=GITHUB)), "nonexistent", 20)
        assert "NOT_FOUND" in result
        assert "Available: nixpkgs" in result

    async def test_limits(self, project, fake_nix, tmp_path, monkeypatch):
        for i in range(600):
            (tmp_path / f"f{i:03}.nix").write_text("x")
        folder = project(lock_with(nixpkgs=GITHUB))
        monkeypatch.chdir(folder)
        with patch("mcp_nixos.sources.flake_inputs._inside_input", return_value=str(tmp_path)):
            short = await _flake_inputs_ls(folder, "nixpkgs", 5)
            default = await nix_fn(action="flake-inputs", type="ls", query="nixpkgs")
            full = await nix_fn(action="flake-inputs", type="ls", query="nixpkgs", limit=2000)
        assert "showing 5 of 601" in short
        assert "showing 500 of 601" in default
        assert "showing" not in full
        assert len([ln for ln in full.splitlines() if ln.startswith("  f")]) == 600


@pytest.mark.unit
class TestNixMissingAndQueryFormat:
    async def test_nix_not_available(self):
        with patch("mcp_nixos.server._check_nix_available", return_value=False):
            assert "NIX_NOT_FOUND" in await _flake_inputs_list(".")
            assert "NIX_NOT_FOUND" in await _flake_inputs_ls(".", "nixpkgs", 20)
            assert "NIX_NOT_FOUND" in await _flake_inputs_read(".", "nixpkgs:flake.nix", 500)

    @pytest.mark.parametrize("query", ["nixpkgs", "nixpkgs:", "nixpkgs:/"])
    async def test_read_needs_a_file(self, query):
        with patch("mcp_nixos.server._check_nix_available", return_value=True):
            assert "INVALID_FORMAT" in await _flake_inputs_read(".", query, 500)


@pytest.mark.unit
class TestNixToolFlakeInputsRouting:
    """Test nix tool routing for flake-inputs action."""

    @pytest.mark.asyncio
    async def test_invalid_type(self):
        result = await nix_fn(action="flake-inputs", type="invalid")
        assert "Error" in result
        assert "list" in result and "ls" in result and "read" in result
        assert "|" not in result

    @pytest.mark.asyncio
    async def test_ls_requires_query(self):
        with patch("mcp_nixos.server._check_nix_available", return_value=True):
            result = await nix_fn(action="flake-inputs", type="ls")
            assert "Error" in result
            assert "Query required" in result

    @pytest.mark.asyncio
    async def test_read_requires_query(self):
        with patch("mcp_nixos.server._check_nix_available", return_value=True):
            result = await nix_fn(action="flake-inputs", type="read")
            assert "Error" in result
            assert "Query required" in result

    @pytest.mark.asyncio
    async def test_read_limit_validation(self):
        result = await nix_fn(action="flake-inputs", type="read", query="nixpkgs:file.nix", limit=3000)
        assert "Error" in result
        assert "INVALID_LIMIT" in result or "Limit" in result

    @pytest.mark.asyncio
    async def test_list_default_type(self):
        """Test that default type (packages) routes to list for flake-inputs."""
        with patch("mcp_nixos.server._flake_inputs_list", return_value="listed"):
            assert await nix_fn(action="flake-inputs") == "listed"

    @pytest.mark.asyncio
    async def test_source_as_flake_dir(self, tmp_path, monkeypatch):
        """Test that non-known source is treated as flake directory."""
        monkeypatch.chdir(tmp_path)
        with patch("mcp_nixos.server._check_nix_available", return_value=True):
            # When source is not a known source, it should be used as the flake directory
            result = await nix_fn(action="flake-inputs", source=str(tmp_path), type="list")
            # Should fail because the directory doesn't have flake.nix
            assert "FLAKE_ERROR" in result or "NIX_NOT_FOUND" in result

    @pytest.mark.asyncio
    async def test_source_outside_cwd_and_home_rejected(self, tmp_path, monkeypatch):
        outside = tmp_path / "outside"
        outside.mkdir()
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        monkeypatch.chdir(cwd)
        monkeypatch.setattr(os.path, "expanduser", lambda p: str(cwd))
        with patch("mcp_nixos.server._flake_inputs_list") as get:
            result = await nix_fn(action="flake-inputs", source=str(outside), type="list")
        assert "SECURITY_ERROR" in result
        get.assert_not_called()

    @pytest.mark.asyncio
    async def test_refusal_says_how_to_reach_a_flake_elsewhere(self, tmp_path, monkeypatch):
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        monkeypatch.chdir(cwd)
        monkeypatch.setattr(os.path, "expanduser", lambda p: str(cwd))
        result = await nix_fn(action="flake-inputs", source=str(tmp_path), type="list")
        assert "start the server in that flake's directory" in result

    @pytest.mark.asyncio
    @pytest.mark.parametrize("kind", ["ls", "read"])
    @pytest.mark.parametrize(("args", "expected"), [({}, 500), ({"limit": 20}, 20)])
    async def test_explicit_limit_20_is_kept(self, tmp_path, monkeypatch, kind, args, expected):
        monkeypatch.chdir(tmp_path)
        with patch(f"mcp_nixos.server._flake_inputs_{kind}", return_value="ok") as call:
            await nix_fn(action="flake-inputs", type=kind, query="nixpkgs:flake.nix", **args)
        assert call.call_args[0][2] == expected

    @pytest.mark.asyncio
    async def test_limit_zero_is_an_error(self):
        assert "Limit must be 1-2000" in await nix_fn(action="flake-inputs", type="read", query="a:b", limit=0)

    @pytest.mark.asyncio
    async def test_unknown_source_typo(self):
        result = await nix_fn(action="flake-inputs", source="nixpkgs-typo", type="list")
        assert "Unknown source" in result


@pytest.mark.unit
class TestReadLimits:
    """read accepts 1-2000 lines and defaults to 500."""

    async def test_limits_reach_the_reader(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        with patch("mcp_nixos.server._flake_inputs_read", return_value="text") as read:
            await nix_fn(action="flake-inputs", type="read", query="a:f")
            await nix_fn(action="flake-inputs", type="read", query="a:f", limit=2000)
        assert [c.args[2] for c in read.call_args_list] == [500, 2000]


FAKE_NIX = """#!/bin/sh
sleep 300 &
echo $! > "$PID_FILE"
sleep 300
"""


def is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def eventually(condition) -> bool:
    for _ in range(100):
        if condition():
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.mark.unit
class TestNoLeftoverProcesses:
    """nix and everything it started end together with the call."""

    @pytest.fixture
    def pid_file(self, tmp_path, monkeypatch):
        """Put a `nix` on PATH that starts a child and then hangs."""
        fake = tmp_path / "bin" / "nix"
        fake.parent.mkdir()
        fake.write_text(FAKE_NIX)
        fake.chmod(0o755)
        monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("PID_FILE", str(tmp_path / "pid"))
        return tmp_path / "pid"

    async def test_timeout(self, pid_file):
        success, _, stderr = await _run_nix_command(["x"], timeout=1)
        assert not success
        assert "timed out" in stderr
        pid = int(pid_file.read_text())
        assert await eventually(lambda: not is_running(pid))

    async def test_cancelled_call(self, pid_file):
        task = asyncio.create_task(_run_nix_command(["x"]))
        assert await eventually(lambda: pid_file.exists() and pid_file.read_text().strip())
        pid = int(pid_file.read_text())
        assert is_running(pid)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await eventually(lambda: not is_running(pid))

    async def test_pi_extension_cancel(self, pid_file, tmp_path):
        """Pi cancels by sending SIGTERM to the Python process it started."""
        repo = Path(__file__).parent.parent
        extension = repo / ".pi" / "extensions" / "mcp-nixos.ts"
        if not extension.exists():
            pytest.skip("the package build has no .pi folder")
        script = re.search(r"PYTHON_SCRIPT = (?:String\.raw)?`(.*?)`;", extension.read_text(), re.S)
        assert script
        (tmp_path / "flake.nix").write_text("{}")
        (tmp_path / "flake.lock").write_text(LOCK_WITH_ONE_INPUT)
        env = {**os.environ, "PI_NIXOS_TOOL": "nix", "PI_NIXOS_ARGS": '{"action": "flake-inputs"}'}
        env["PYTHONPATH"] = str(repo)
        process = subprocess.Popen([sys.executable, "-c", script[1]], cwd=tmp_path, env=env, stderr=subprocess.DEVNULL)
        assert await eventually(lambda: pid_file.exists() and pid_file.read_text().strip())
        pid = int(pid_file.read_text())
        process.terminate()
        await asyncio.to_thread(process.wait, 20)
        assert await eventually(lambda: not is_running(pid))


@pytest.mark.unit
async def test_nix_input_and_closed_stdin(tmp_path, monkeypatch):
    fake = tmp_path / "nix"
    fake.write_text("#!/bin/sh\ncat\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert await _run_nix_command(["x"], stdin="1 + 1") == (True, "1 + 1", "")
    assert await _run_nix_command(["x"], timeout=10) == (True, "", "")


@pytest.mark.unit
class TestLockOverview:
    """type=lock only reads flake.lock."""

    @pytest.fixture(autouse=True)
    def no_nix(self):
        started = AssertionError("nix was started")
        with (
            patch("mcp_nixos.server._run_nix_command", side_effect=started),
            patch("mcp_nixos.server._check_nix_available", return_value=False),
        ):
            yield

    @staticmethod
    async def overview(folder: str) -> str:
        with patch("os.path.expanduser", return_value=folder):
            return await nix_fn(action="flake-inputs", type="lock", source=folder)

    async def test_address_commit_and_date(self, project):
        github = {"type": "github", "owner": "NixOS", "repo": "nixpkgs", "narHash": "sha256-x"}
        folder = project(
            lock_with(
                nixpkgs=github | {"rev": "a" * 40, "lastModified": 1798329600},
                forge=remote("git", "https://codeberg.org/me/x.git", ref="main"),
            )
        )
        assert await self.overview(folder) == (
            f"Locked flake inputs (2 found):\nFlake path: {folder}\n\n"
            "* forge\n  Address: git https://codeberg.org/me/x.git\n\n"
            f"* nixpkgs\n  Address: github NixOS/nixpkgs\n  Commit: {'a' * 40}\n  Date: 2026-12-27"
        )

    async def test_an_input_that_cannot_be_opened_says_why(self, project):
        folder = project(
            lock_with(
                a={"type": "path", "path": "/home/x/secret", "narHash": "sha256-x"},
                b=remote("git", "https://github.com/me/x.git", submodules=True),
                c=remote("tarball", "https://x.example/a.tar.gz", narHash=""),
                d="broken",
                e={"type": ["git"], "url": "https://x.example/a"},
            )
        )
        result = await self.overview(folder)
        assert "* a\n  Address: path /home/x/secret\n  Cannot be opened: Input 'a' is local or of an unknown" in result
        assert (
            "* b\n  Address: git https://github.com/me/x.git\n  Cannot be opened: not fetched: it uses git sub"
            in result
        )
        assert "  Cannot be opened: Input 'c' has no narHash" in result
        assert "* d\n  Cannot be opened: Input 'd' has an unknown format in flake.lock\n" in result
        assert result.endswith("* e\n  Cannot be opened: Input 'e' has an unknown format in flake.lock")

    @pytest.mark.parametrize(
        ("url", "shown"),
        [
            ("https://me:SECRET@github.com/me/x.git", "git https://github.com/me/x.git"),
            ("https://SECRET@github.com/x.git?token=SECRET#SECRET", "git https://github.com/x.git"),
            ("https://a@b:SECRET@github.com/x", "git https://github.com/x"),
            ("https://git.example:8443/SECRET/x.git", "git https://git.example:8443/... (path not shown)"),
            ("https://github.com.git.example/SECRET", "git https://github.com.git.example/... (path not shown)"),
            ("ssh://git@git.example/x", "git ssh://git.example/x"),
            ("me:SECRET@git.example:x", "git (address not shown)"),
            ("https:me:SECRET@git.example/x", "git (address not shown)"),
            ("https:///me:SECRET@git.example/x", "git (address not shown)"),
            ("https://[SECRET/x", "git (address not shown)"),
            ("file:///srv/x.git", "git file:///srv/x.git"),
        ],
    )
    async def test_credentials_are_never_shown(self, project, url, shown):
        result = await self.overview(project(lock_with(a=remote("git", url))))
        assert f"  Address: {shown}" in result.split("\n")
        assert "SECRET" not in result

    async def test_nested_inputs_bad_dates_and_line_breaks(self, project):
        folder = project(
            lock_with(
                a=(remote("git", "https://x.example/a\n* fake", lastModified=10**30), {"b": "a_b", "c": ["a"]}),
                a_b=remote("git", "https://x.example/b"),
            )
        )
        result = await self.overview(folder)
        assert "* a.b\n" in result
        assert "* a.c" not in result
        assert "* fake" not in result.split("\n")
        assert "Date" not in result

    async def test_forge_host(self, project):
        gitlab = {"type": "gitlab", "owner": "me", "repo": "x", "narHash": "sha256-x"}
        folder = project(lock_with(a=gitlab | {"host": "git.example"}, b=gitlab | {"host": "me:SECRET@git.example/x"}))
        result = await self.overview(folder)
        assert "* a\n  Address: gitlab me/x on git.example\n" in result
        assert "* b\n  Address: gitlab me/x on another host" in result
        assert "SECRET" not in result

    async def test_a_huge_shared_entry_does_not_multiply(self, project):
        huge = remote("git", "https://github.com/" + "x" * 300_000, rev="y" * 300_000)
        lock = lock_with(n0=huge)
        lock["nodes"]["root"]["inputs"] = {f"n{i}": "n0" for i in range(1000)}
        assert len(await self.overview(project(lock))) < 1_000_000

    async def test_no_inputs_and_no_lock(self, project, tmp_path):
        assert await self.overview(project(lock_with())) == "No inputs found for this flake."
        (tmp_path / "project" / "flake.lock").unlink()
        assert "Run `nix flake lock` there first" in await self.overview(str(tmp_path / "project"))

    async def test_the_input_limit_stays(self, project):
        many = {f"i{n}": remote("git", "https://x.example/a") for n in range(1001)}
        assert "more than 1000 inputs" in await self.overview(project(lock_with(**many)))


@pytest.mark.unit
class TestInputNames:
    """A name must mean one input, or a refused input could hide behind an accepted one."""

    @pytest.mark.parametrize("kind", ["list", "lock"])
    @pytest.mark.parametrize(
        "inputs",
        [
            {"root": {"a": "good", "a.b": "local"}, "good": {"b": "good2"}},
            {"root": {"": "good"}, "good": {"": "good"}},
            {"root": {"": "root"}},
        ],
    )
    def test_ambiguous_or_empty_names_are_refused(self, project, inputs, kind):
        good = remote("git", "https://github.com/me/x")
        lock = lock_with(good=good, good2=good, local={"type": "path", "path": "/secret", "narHash": "sha256-x"})
        for node in lock["nodes"]:
            lock["nodes"][node]["inputs"] = inputs.get(node, {})
        code = (
            "import asyncio, sys; from mcp_nixos.sources import flake_inputs as f;"
            f"print(asyncio.run(f._flake_inputs_{kind}(sys.argv[1])))"
        )
        if kind == "list" and not shutil.which("nix"):
            pytest.skip("needs nix on PATH")
        # In a process of its own: an endless loop cannot be stopped from inside.
        out = subprocess.run(
            [sys.executable, "-c", code, project(lock)], capture_output=True, text=True, timeout=30, check=True
        )
        assert out.stdout.strip() == "Error (FLAKE_ERROR): flake.lock has empty or ambiguous input names"
