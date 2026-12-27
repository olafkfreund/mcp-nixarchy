"""Small slips in the input must still find what was meant, and an exact name must always win."""

from unittest.mock import AsyncMock, patch

import pytest
from mcp_nixos.server import nix, nix_versions

nix_fn = getattr(nix, "fn", nix)
nix_versions_fn = getattr(nix_versions, "fn", nix_versions)

NAMES = [
    "programs.bun.enableGitIntegration",
    "programs.git.enable",
    "programs.git.signing.key",
    "programs.ssh.settings.<name>.port",
    "programs.ssh.settings.special.port",
    'programs.x."a.b".*.y',
    "servers.*.enable",
    "servers.<name>.enable",
    "tools.a.settings",
    "tools.b.settings.skin",
]
CATALOGUE = [{"name": n, "type": "boolean", "description": f"About {n}."} for n in NAMES]


@pytest.fixture(params=["home-manager", "darwin", "nixvim"])
def source(request):
    cache = {"home-manager": "home_manager_cache", "darwin": "darwin_cache", "nixvim": "nixvim_cache"}[request.param]
    with patch(f"mcp_nixos.caches.{cache}.get_options", return_value=CATALOGUE):
        yield request.param


@pytest.mark.unit
class TestOptionNames:
    @pytest.mark.parametrize("name", ["programs.git.enable.", "Programs.Git.Enable", "  programs.git.enable "])
    async def test_info(self, source, name):
        result = await nix_fn(action="info", source=source, query=name)
        assert "Option: programs.git.enable\n" in result

    @pytest.mark.parametrize("prefix", ["programs.git.", "Programs.Git", " programs.git "])
    async def test_browse(self, source, prefix):
        result = await nix_fn(action="browse", source=source, query=prefix)
        assert "* programs.git.enable\n" in result
        assert "* programs.git.signing.key\n" in result
        assert "bun" not in result

    @pytest.mark.parametrize(
        ("asked", "documented"),
        [
            ("programs.ssh.settings.myhost.port", "programs.ssh.settings.<name>.port"),
            ('programs.ssh.settings."my.host".port', "programs.ssh.settings.<name>.port"),
            ('programs.x."a.b".0.y', 'programs.x."a.b".*.y'),
            ("servers.mine.enable", "servers.<name>.enable"),  # Nixvim: `*` holds the defaults for all servers
        ],
    )
    async def test_real_name_for_a_placeholder(self, source, asked, documented):
        result = await nix_fn(action="info", source=source, query=asked)
        assert result.startswith(f"Note: '{asked}' is documented as '{documented}'.\n")
        assert f"Option: {documented}\n" in result

    async def test_nvf_placeholder(self):
        option = dict.fromkeys(("type", "description", "default", "example", "url"), "") | {"declarations": []}
        with patch("mcp_nixos.caches.nvf_cache.get_options", return_value=[option | {"name": "vim.x._name_.enable"}]):
            result = await nix_fn(action="info", source="nvf", query="programs.nvf.settings.vim.x.nixd.enable")
        assert result.startswith("Note: 'vim.x.nixd.enable' is documented as 'vim.x._name_.enable'.\n")

    async def test_exact_name_wins_over_a_placeholder(self, source):
        result = await nix_fn(action="info", source=source, query="programs.ssh.settings.special.port")
        assert "Option: programs.ssh.settings.special.port\n" in result
        assert "Note" not in result

    async def test_browse_below_a_real_name(self, source):
        result = await nix_fn(action="browse", source=source, query="programs.ssh.settings.myhost")
        assert "* programs.ssh.settings.<name>.port\n" in result
        assert "special" not in result

    async def test_prefix_lists_its_own_options_first(self, source):
        result = await nix_fn(action="info", source=source, query="programs.git")
        assert "Similar: programs.git.enable, programs.git.signing.key" in result

    async def test_typo_suggests_close_names(self, source):
        result = await nix_fn(action="info", source=source, query="programs.gti.enable")
        assert "Similar: programs.git.enable" in result

    async def test_placeholder_for_a_real_name_is_suggested(self, source):
        result = await nix_fn(action="info", source=source, query="programs.<name>.enable")
        assert "Similar: programs.git.enable" in result
        result = await nix_fn(action="info", source=source, query="tools.<name>.settings.skin")
        assert result.endswith("Similar: tools.b.settings.skin")

    @pytest.mark.parametrize("action", ["info", "browse"])
    async def test_unknown_name_is_still_not_found(self, source, action):
        result = await nix_fn(action=action, source=source, query="zzz.qqq")
        assert "ound" in result
        assert "*" not in result


@pytest.mark.unit
class TestChannel:
    @pytest.mark.parametrize("channel", ["nixos-unstable", "nixpkgs-unstable", " Unstable "])
    async def test_channel_names_from_flakes(self, channel):
        with patch("mcp_nixos.server._info_nixos", return_value="ok") as info:
            assert await nix_fn(action="info", query=" firefox ", type="package", channel=channel) == "ok"
        info.assert_called_once_with("firefox", "package", "unstable")

    @pytest.mark.parametrize(
        ("source", "function"),
        [
            ("home-manager", "_search_home_manager"),
            ("darwin", "_search_darwin"),
            ("flakes", "_search_flakes"),
            ("flakehub", "_search_flakehub"),
            ("nixvim", "_search_nixvim"),
            ("nvf", "_search_nvf"),
            ("nixarchy", "_search_nixarchy_options"),
            ("nixarchy-docs", "_search_nixarchy_docs"),
            ("wiki", "_search_wiki"),
            ("nix-dev", "_search_nixdev"),
            ("noogle", "_search_noogle"),
        ],
    )
    async def test_ignored_channel_is_said(self, source, function):
        with patch(f"mcp_nixos.server.{function}", return_value="found"):
            result = await nix_fn(action="search", source=source, query="git", channel="26.05")
            assert result == f"Note: channel '26.05' was ignored; source={source} has no channels.\n\nfound"
            assert await nix_fn(action="search", source=source, query="git") == "found"

    async def test_ignored_channel_is_said_for_nixhub_and_cache(self):
        with patch("mcp_nixos.server._search_nixhub", AsyncMock(return_value="found")):
            result = await nix_fn(action="search", source="nixhub", query="git", channel="26.05")
        assert result.startswith("Note: channel '26.05' was ignored; source=nixhub has no channels.")
        with patch("mcp_nixos.server._check_binary_cache", AsyncMock(return_value="found")):
            result = await nix_fn(action="cache", query="git", channel="26.05")
        assert result.startswith("Note: channel '26.05' was ignored; action=cache has no channels.")

    async def test_stats_uses_the_channel_whatever_the_type(self):
        with patch("mcp_nixos.server._stats_nixos", return_value="counts") as stats:
            assert await nix_fn(action="stats", type="flakes", channel="stable") == "counts"
        stats.assert_called_once_with("stable")

    async def test_errors_stay_errors(self):
        assert (await nix_fn(action="search", source="nvf", channel="26.05")).startswith("Error")


@pytest.mark.unit
class TestQueryLength:
    async def test_too_long(self):
        result = await nix_fn(action="search", query="a" * 501)
        assert result == "Error (ERROR): Query too long (501 characters). The limit is 500."
        assert "too long" in await nix_versions_fn(package="a" * 501)

    async def test_paths_may_be_longer(self):
        with patch("mcp_nixos.server._over_http", return_value=False):
            result = await nix_fn(action="store", type="read", query="/nix/store/" + "a" * 600)
        assert "too long" not in result

    async def test_paths_keep_their_spaces(self):
        with (
            patch("mcp_nixos.server._over_http", return_value=False),
            patch("mcp_nixos.server._store_read", AsyncMock(return_value="text")) as read,
        ):
            await nix_fn(action="store", type="read", query="/nix/store/x/name ")
        assert read.call_args.args[0] == "/nix/store/x/name "

    async def test_versions_ignores_spaces(self):
        with patch("mcp_nixos.server._fetch_nixhub_pkg", return_value=("stop", None)) as fetch:
            assert await nix_versions_fn(package=" python ") == "stop"
        fetch.assert_called_once_with("python")
