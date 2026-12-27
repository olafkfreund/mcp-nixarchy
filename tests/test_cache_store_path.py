"""action=cache with a /nix/store path asks the cache for exactly that path."""

from unittest.mock import Mock, patch

import pytest
from mcp_nixos.server import nix

nix_fn = getattr(nix, "fn", nix)
HASH = "0123456789abcdfghijklmnpqrsvwxyz"
PATH = f"/nix/store/{HASH}-ripgrep-16.0.0"


@pytest.mark.unit
class TestCacheStorePath:
    @pytest.mark.parametrize("query", [PATH, f" {PATH} ", f"{PATH}/bin/rg"])
    async def test_cached(self, query):
        found = Mock(status_code=200, text=f"StorePath: {PATH}\nFileSize: 1024\nNarSize: 4096\nCompression: xz\n")
        with (
            patch("mcp_nixos.sources.nixhub.HTTP.head", return_value=found) as head,
            patch("mcp_nixos.sources.nixhub.HTTP.get", return_value=found) as get,
        ):
            result = await nix_fn(action="cache", query=query)
        assert result.startswith(
            f"Binary Cache Status:\n\n  Store path: {PATH}\n  Status: CACHED\n  Download size: 1.0"
        )
        assert "System" not in result
        urls = [call.args[0] for call in (*head.call_args_list, *get.call_args_list)]
        assert urls == [f"https://cache.nixos.org/{HASH}.narinfo"] * 2

    async def test_same_hash_with_another_name(self):
        found = Mock(status_code=200, text=f"StorePath: {PATH}\nNarSize: 4096\n")
        with patch("mcp_nixos.sources.nixhub.HTTP.head", return_value=found):
            with patch("mcp_nixos.sources.nixhub.HTTP.get", return_value=found):
                result = await nix_fn(action="cache", query=f"/nix/store/{HASH}-ripgrpe-16.0.0")
        assert result.endswith(f"Status: NOT CACHED (the cache has this hash as {PATH})")

    async def test_not_cached(self):
        with patch("mcp_nixos.sources.nixhub.HTTP.head", return_value=Mock(status_code=404)):
            assert (await nix_fn(action="cache", query=PATH)).endswith("Status: NOT CACHED")

    @pytest.mark.parametrize(
        "query", ["/nix/store/", "/nix/store/short-x", f"/nix/store/{'e' * 32}-x", f"/nix/store/{HASH}"]
    )
    async def test_wrong_form_sends_nothing(self, query):
        with patch("mcp_nixos.sources.nixhub.HTTP") as http:
            result = await nix_fn(action="cache", query=query)
        assert result.startswith("Error (ERROR): Not a store path")
        assert http.mock_calls == []

    async def test_works_over_http(self):
        with (
            patch("mcp_nixos.server._over_http", return_value=True),
            patch("mcp_nixos.sources.nixhub.HTTP.head", return_value=Mock(status_code=404)),
        ):
            assert "NOT CACHED" in await nix_fn(action="cache", query=PATH)
