"""The HTTP transport, tested against a real server on a local port."""

import contextlib
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

START_WITH_MAIN = "from mcp_nixos.server import main; main()"
INITIALIZE = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
)


@contextlib.contextmanager
def running_server(code: str = START_WITH_MAIN, **settings: str) -> Iterator[int]:
    """Start a server in its own process and yield its port."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MCP_NIXOS_", "FASTMCP_"))}
    env |= {"MCP_NIXOS_TRANSPORT": "http", "MCP_NIXOS_PORT": str(port), "TEST_PORT": str(port), **settings}
    process = subprocess.Popen(
        [sys.executable, "-c", code], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        deadline = time.monotonic() + 60
        while True:
            assert process.poll() is None, "the server stopped while starting"
            assert time.monotonic() < deadline, "the server did not start"
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=1):
                break
            time.sleep(0.1)
        yield port
    finally:
        process.terminate()
        process.wait(timeout=20)


def status(port: int, host: str, origin: str | None = None) -> int:
    headers = {
        "Host": host.replace("PORT", str(port)),
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if origin:
        headers["Origin"] = origin.replace("PORT", str(port))
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        connection.request("POST", "/mcp", INITIALIZE, headers)
        return connection.getresponse().status
    finally:
        connection.close()


@pytest.fixture(scope="module")
def default_port() -> Iterator[int]:
    # The environment must not be able to turn the check off.
    with running_server(FASTMCP_HTTP_HOST_ORIGIN_PROTECTION="false") as port:
        yield port


@pytest.mark.parametrize(
    ("host", "origin", "expected"),
    [
        ("127.0.0.1:PORT", None, 200),
        ("localhost:PORT", None, 200),
        ("127.0.0.1:PORT", "http://127.0.0.1:PORT", 200),
        ("other.example", None, 421),
        ("127.0.0.1:PORT", "http://other.example", 403),
    ],
)
def test_only_local_names_are_accepted_by_default(default_port, host, origin, expected):
    assert status(default_port, host, origin) == expected


def test_listening_on_every_address_does_not_accept_every_name():
    with running_server(MCP_NIXOS_HOST="0.0.0.0") as port:
        assert status(port, "127.0.0.1:PORT") == 200
        assert status(port, "other.example") == 421


def test_the_readme_example_allows_a_proxy_name():
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    settings = dict(re.findall(r"^(FASTMCP_HTTP_ALLOWED_\w+)='(.+?)'", readme, re.M))
    assert set(settings) == {"FASTMCP_HTTP_ALLOWED_HOSTS", "FASTMCP_HTTP_ALLOWED_ORIGINS"}
    with running_server(**settings) as port:
        assert status(port, "mcp.example.org") == 200
        assert status(port, "mcp.example.org", "https://mcp.example.org") == 200
        assert status(port, "other.example") == 421
        assert status(port, "mcp.example.org", "https://other.example") == 403
