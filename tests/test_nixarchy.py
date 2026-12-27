"""Tests for the nixarchy options and manual sources."""

import json
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from threading import Barrier, Event
from unittest.mock import MagicMock, patch

import pytest
import requests
from mcp_nixos.caches import nixarchy_docs_cache, nixarchy_options_cache
from mcp_nixos.server import nix
from mcp_nixos.sources.base import _browse_options
from mcp_nixos.sources.nixarchy import (
    _info_nixarchy_docs,
    _info_nixarchy_options,
    _search_nixarchy_docs,
    _search_nixarchy_options,
    _stats_nixarchy_options,
)

OPTIONS = {
    "programs.nixarchy.enable": {
        "type": "boolean",
        "description": "  Whether to enable nixarchy.  ",
        "default": {"_type": "literalExpression", "text": "false"},
        "declarations": ["/nix/store/x-nixarchy/modules/default.nix"],
    },
    "programs.nixarchy.mcp": {
        "type": "submodule",
        "description": "MCP server settings for the nixarchy assistant.",
        "example": {"text": "{ enable = true; }"},
        "declarations": [
            {"name": "<nixarchy/modules/nixos.nix>", "url": "https://example.org/modules/nixos.nix"},
            {"name": "<nixarchy/modules/mcp.nix>"},
            "modules/plain.nix",
        ],
    },
    "home-manager.users.<name>.programs.nixarchy.neovim.enable": {
        "type": "boolean",
        "description": "Enable the nixarchy Neovim setup.",
    },
}


@pytest.fixture(autouse=True)
def fresh_cache(tmp_path, monkeypatch):
    path = tmp_path / "options.json"
    path.write_text(json.dumps(OPTIONS))
    monkeypatch.setenv("MCP_NIXARCHY_OPTIONS", str(path))
    nixarchy_options_cache.__init__()
    yield path
    nixarchy_options_cache.__init__()


@pytest.mark.unit
def test_search_ranks_exact_name_first():
    result = _search_nixarchy_options("programs.nixarchy.mcp", 5)
    assert next(line for line in result.splitlines() if line.startswith("* ")) == "* programs.nixarchy.mcp"
    assert "Type: submodule" in result


@pytest.mark.unit
def test_info_fields():
    result = _info_nixarchy_options("programs.nixarchy.enable")
    assert "Option: programs.nixarchy.enable" in result
    assert "Type: boolean" in result
    assert "Description: Whether to enable nixarchy." in result
    assert "Default: false" in result
    assert "Declared in: /nix/store/x-nixarchy/modules/default.nix" in result
    assert "Example:" not in result
    assert "Example: { enable = true; }" in _info_nixarchy_options("programs.nixarchy.mcp")


@pytest.mark.unit
def test_info_declared_in_reads_urls_names_and_paths():
    result = _info_nixarchy_options("programs.nixarchy.mcp")
    assert "Declared in: https://example.org/modules/nixos.nix, <nixarchy/modules/mcp.nix>, modules/plain.nix" in result


@pytest.mark.unit
def test_browse_categories_say_where_the_data_came_from(fresh_cache):
    result = _browse_options("nixarchy", "")
    assert result.startswith(f"Source: custom ({fresh_cache})")


@pytest.mark.unit
def test_info_not_found_suggests():
    result = _info_nixarchy_options("programs.nixarchy.m")
    assert "NOT_FOUND" in result
    assert "programs.nixarchy.mcp" in result


@pytest.mark.unit
def test_browse_prefix():
    result = _browse_options("nixarchy", "programs.nixarchy")
    assert "nixarchy options with prefix 'programs.nixarchy' (2 found)" in result
    assert "* programs.nixarchy.enable" in result


@pytest.mark.unit
def test_stats_reports_origin(fresh_cache):
    result = _stats_nixarchy_options()
    assert "Total options: 3" in result
    assert f"* Source: custom ({fresh_cache})" in result


@pytest.mark.unit
def test_url_override_uses_http_get(monkeypatch):
    monkeypatch.setenv("MCP_NIXARCHY_OPTIONS", "https://example.test/options.json")
    resp = MagicMock()
    resp.json.return_value = OPTIONS
    with patch("mcp_nixos.caches.HTTP.get", return_value=resp) as get:
        assert "Total options: 3" in _stats_nixarchy_options()
    get.assert_called_once_with("https://example.test/options.json", timeout=30)


@pytest.mark.unit
def test_installed_path_then_github_fallback(monkeypatch):
    monkeypatch.delenv("MCP_NIXARCHY_OPTIONS")
    with (
        patch("mcp_nixos.caches.os.path.isfile", return_value=False),
        patch("mcp_nixos.caches.HTTP.get", side_effect=OSError("offline")),
    ):
        result = _stats_nixarchy_options()
    assert "not available" in result
    assert "/etc/nixarchy/options.json" in result


@pytest.mark.unit
def test_search_info_browse_state_origin():
    for result in (
        _search_nixarchy_options("nixarchy", 5),
        _info_nixarchy_options("programs.nixarchy.enable"),
        _browse_options("nixarchy", "programs.nixarchy"),
    ):
        assert "Source: custom (" in result


@pytest.mark.unit
def test_older_raw_values_and_bad_entries(monkeypatch, tmp_path):
    path = tmp_path / "old.json"
    path.write_text(
        json.dumps(
            {
                "programs.nixarchy.voice": {
                    "type": "boolean",
                    "description": {"_type": "mdDoc", "text": "Voice input."},
                    "default": True,
                    "example": ["a", "b"],
                    "declarations": "modules/nixos.nix",
                },
                "broken": "not an option object",
            }
        )
    )
    monkeypatch.setenv("MCP_NIXARCHY_OPTIONS", str(path))
    result = _info_nixarchy_options("programs.nixarchy.voice")
    assert "Description: Voice input." in result
    assert "Default: true" in result
    assert 'Example: ["a", "b"]' in result
    assert "Declared in: modules/nixos.nix" in result


@pytest.mark.unit
def test_missing_path_not_available(monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_NIXARCHY_OPTIONS", str(tmp_path / "missing.json"))
    assert "not available" in _search_nixarchy_options("nixarchy", 5)


@pytest.mark.unit
def test_failed_options_download_is_not_repeated_for_a_minute(monkeypatch):
    monkeypatch.setenv("MCP_NIXARCHY_OPTIONS", "https://options.test/options.json")
    good = MagicMock()
    good.json.return_value = OPTIONS
    with (
        patch("mcp_nixos.caches.HTTP.get", side_effect=[requests.ConnectionError("offline"), good]) as get,
        patch("mcp_nixos.caches.time.monotonic", return_value=1000.0) as clock,
    ):
        first = _search_nixarchy_options("nixarchy", 5)
        assert "offline" in first
        assert _search_nixarchy_options("nixarchy", 5) == first
        assert get.call_count == 1
        clock.return_value = 1061.0
        assert "programs.nixarchy.enable" in _search_nixarchy_options("nixarchy", 5)


@pytest.fixture
def docs_dir(tmp_path, monkeypatch):
    manual = tmp_path / "docs" / "manual"
    manual.mkdir(parents=True)
    (manual / "ai.md").write_text("# AI assistants\n\nnixarchy ships an MCP server for assistants.\n")
    (manual / "gaming.md").write_text("# Gaming\n\nSteam and friends. One mention of mcp here.\n")
    (manual / "big.md").write_text("# Big page\n" + "\n".join(f"line {i}" for i in range(600)))
    (tmp_path / "docs" / "llms.txt").write_text("# nixarchy\n\nIndex of the manual.\n")
    monkeypatch.setenv("MCP_NIXARCHY_DOCS", str(tmp_path / "docs"))
    nixarchy_docs_cache.__init__()
    yield tmp_path / "docs"
    nixarchy_docs_cache.__init__()


@pytest.mark.unit
class TestDocsSearchWords:
    """Terms match where a word begins; a page with every term comes first."""

    @pytest.fixture
    def search(self, docs_dir):
        def run(query: str, **pages: str) -> list[str]:
            for name, text in pages.items():
                (docs_dir / "manual" / f"{name}.md").write_text(text)
            nixarchy_docs_cache.__init__()
            return re.findall(r"^\* (\S+) —", _search_nixarchy_docs(query, 20), re.MULTILINE)

        return run

    def test_a_term_inside_a_word_is_no_match(self, search):
        assert search("ape", tape="# Tape\ntape shape", apes="# Zoo\nTwo apes.") == ["apes"]

    def test_a_page_with_every_term_comes_first(self, search):
        pages = {"many": "# Steam Steam\n" + "steam " * 50, "both": "# Other\nsteam controller"}
        assert search("steam controller", **pages)[:2] == ["both", "many"]

    @pytest.mark.parametrize(
        "term", ["home-manager", "C++", ".config", "--flake", "(beta)", "programs.nixarchy", "$HOME"]
    )
    def test_terms_with_symbols(self, search, term):
        assert search(term, page=f"# Page\nabout {term} here") == ["page"]
        assert search(term, page=f"# Page\nsee `{term}`") == ["page"]

    def test_a_repeated_term_counts_twice(self, search):
        pages = {"a": "# A\nsteam " + "controller " * 4, "b": "# B\n" + "steam " * 3 + "controller"}
        assert search("steam steam controller", **pages)[:2] == ["b", "a"]

    def test_a_word_after_a_symbol_or_underscore(self, search):
        assert search("manager", page="# Page\nhome-manager") == ["page"]
        assert search("allow", page="# Page\nMCP_ALLOW_X") == ["page"]

    def test_the_excerpt_shows_the_match(self, search):
        search("ape", page="# Page\ntape " + "x " * 300 + "ape found")
        assert "ape found" in _search_nixarchy_docs("ape", 5)


@pytest.mark.unit
def test_docs_search_ranks_title_hit_first(docs_dir):
    result = _search_nixarchy_docs("ai", 5)
    assert f"Source: custom ({docs_dir})" in result
    assert "* ai — AI assistants" in result
    mcp = _search_nixarchy_docs("mcp", 5)
    assert mcp.index("* ai —") < mcp.index("* gaming —")
    assert "No nixarchy manual pages" in _search_nixarchy_docs("zzzzz", 5)


@pytest.mark.unit
@pytest.mark.parametrize("page", ["ai", "manual/ai.md", "ai.md", "docs/manual/ai"])
def test_docs_info_normalises_id(docs_dir, page):
    assert "nixarchy ships an MCP server" in _info_nixarchy_docs(page)


@pytest.mark.unit
def test_docs_info_truncates_and_suggests(docs_dir):
    big = _info_nixarchy_docs("big")
    assert "... truncated (101 more lines)" in big
    missing = _info_nixarchy_docs("gam")
    assert "NOT_FOUND" in missing
    assert "gaming" in missing
    assert "Index of the manual" in _info_nixarchy_docs("llms")


@pytest.mark.unit
def test_docs_github_fallback(monkeypatch):
    monkeypatch.delenv("MCP_NIXARCHY_DOCS", raising=False)
    nixarchy_docs_cache.__init__()
    listing = MagicMock()
    listing.json.return_value = [
        {"name": "ai.md", "download_url": "https://raw.test/ai.md"},
        {"name": "gaming.md", "download_url": "https://raw.test/gaming.md"},
        {"name": "img", "download_url": None},
    ]
    texts = {"https://raw.test/ai.md": "# AI\nmcp", "https://raw.test/gaming.md": "# Gaming\nsteam"}

    def fake_get(url, **_kw):
        if url.endswith("/contents/docs/manual"):
            return listing
        if url in texts:
            return MagicMock(text=texts[url])
        raise requests.ConnectionError("no llms.txt")

    try:
        with (
            patch("mcp_nixos.caches.os.path.isdir", return_value=False),
            patch("mcp_nixos.caches.HTTP.get", side_effect=fake_get),
        ):
            result = _search_nixarchy_docs("mcp", 5)
        assert "* ai — AI" in result
        assert "GitHub olafkfreund/nixarchy" in result
        assert sorted(nixarchy_docs_cache.get_pages()[0]) == ["ai", "gaming"]
    finally:
        nixarchy_docs_cache.__init__()


@pytest.fixture
def github_docs(monkeypatch):
    """Serve the manual from a fake GitHub; tests change `replies` (url ending -> text, response or error)."""
    monkeypatch.delenv("MCP_NIXARCHY_DOCS", raising=False)
    listing = MagicMock()
    listing.json.return_value = [{"name": n, "download_url": f"https://raw.test/{n}"} for n in ("ai.md", "gaming.md")]
    replies = {
        "/contents/docs/manual": listing,
        "/ai.md": "# AI\nmcp",
        "/gaming.md": "# Gaming\nsteam",
        "/llms.txt": MagicMock(status_code=404, **{"raise_for_status.side_effect": requests.HTTPError("404")}),
    }

    def fake_get(url, **_kw):
        reply = next(r for ending, r in replies.items() if url.endswith(ending))
        if isinstance(reply, Exception):
            raise reply
        return MagicMock(status_code=200, text=reply) if isinstance(reply, str) else reply

    nixarchy_docs_cache.__init__()
    with (
        patch("mcp_nixos.caches.os.path.isdir", return_value=False),
        patch("mcp_nixos.caches.HTTP.get", side_effect=fake_get) as get,
    ):
        yield MagicMock(replies=replies, get=get)
    nixarchy_docs_cache.__init__()


OFFLINE = requests.ConnectionError("offline")


@pytest.mark.unit
def test_failed_manual_download_is_not_repeated_for_a_minute(github_docs):
    listing = github_docs.replies["/contents/docs/manual"]
    github_docs.replies["/contents/docs/manual"] = OFFLINE
    with patch("mcp_nixos.caches.time.monotonic", return_value=1000.0) as clock:
        first = _search_nixarchy_docs("mcp", 5)
        assert "offline" in first
        github_docs.replies["/contents/docs/manual"] = listing
        assert _search_nixarchy_docs("mcp", 5) == first
        assert github_docs.get.call_count == 1
        clock.return_value = 1061.0
        assert "* ai — AI" in _search_nixarchy_docs("mcp", 5)


@pytest.mark.unit
def test_waiting_request_does_not_repeat_a_failed_manual_download(github_docs):
    def slow_failure(*_args, **_kw):
        time.sleep(0.2)
        raise OFFLINE

    github_docs.get.side_effect = slow_failure
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(_search_nixarchy_docs, "mcp", 5) for _ in range(2)]
        assert all("offline" in f.result(timeout=5) for f in futures)
    assert github_docs.get.call_count == 1


INCOMPLETE = "manual is incomplete (not downloaded: "


@pytest.mark.unit
@pytest.mark.parametrize(
    "reply",
    [
        lambda: _search_nixarchy_docs("mcp", 5),
        lambda: _search_nixarchy_docs("zzzzz", 5),
        lambda: _info_nixarchy_docs("ai"),
        lambda: _info_nixarchy_docs("gaming"),
    ],
    ids=["found", "no match", "page", "page not found"],
)
def test_incomplete_manual_is_said_in_every_reply(github_docs, reply):
    github_docs.replies["/gaming.md"] = OFFLINE
    assert INCOMPLETE + "gaming.md)" in reply()


@pytest.mark.unit
def test_failed_llms_txt_is_missing_but_a_404_is_not(github_docs):
    assert INCOMPLETE not in _search_nixarchy_docs("mcp", 5)
    nixarchy_docs_cache.__init__()
    github_docs.replies["/llms.txt"] = OFFLINE
    assert INCOMPLETE + "llms.txt)" in _search_nixarchy_docs("mcp", 5)
    nixarchy_docs_cache.__init__()
    github_docs.replies["/llms.txt"] = "# nixarchy"
    assert INCOMPLETE not in _search_nixarchy_docs("mcp", 5)


@pytest.fixture
def partial_manual(github_docs):
    """A manual loaded at t=1000 without gaming.md; the network works again afterwards."""
    good = github_docs.replies["/gaming.md"]
    with patch("mcp_nixos.caches.time.monotonic", return_value=1000.0) as clock:
        github_docs.replies["/gaming.md"] = OFFLINE
        assert INCOMPLETE + "gaming.md)" in _search_nixarchy_docs("mcp", 5)
        github_docs.replies["/gaming.md"] = good
        github_docs.get.reset_mock()
        github_docs.clock = clock
        yield github_docs


def _attempts(docs):
    return sum(call.args[0].endswith("/contents/docs/manual") for call in docs.get.call_args_list)


@pytest.mark.unit
def test_incomplete_manual_is_completed_after_ten_minutes(partial_manual):
    partial_manual.clock.return_value = 1599.0
    assert INCOMPLETE in _info_nixarchy_docs("ai")
    assert _attempts(partial_manual) == 0
    partial_manual.clock.return_value = 1600.0
    result = _info_nixarchy_docs("gaming")
    assert "steam" in result
    assert INCOMPLETE not in result


@pytest.mark.unit
def test_two_partial_downloads_add_up(partial_manual):
    partial_manual.replies["/ai.md"] = OFFLINE
    partial_manual.clock.return_value = 1600.0
    assert "steam" in _info_nixarchy_docs("gaming")
    result = _info_nixarchy_docs("ai")
    assert "mcp" in result
    assert INCOMPLETE not in result


@pytest.mark.unit
def test_failed_completion_keeps_the_partial_manual(partial_manual):
    partial_manual.replies["/contents/docs/manual"] = OFFLINE
    partial_manual.clock.return_value = 1600.0
    result = _info_nixarchy_docs("ai")
    assert "mcp" in result
    assert INCOMPLETE in result
    assert "Error" not in result
    assert _attempts(partial_manual) == 1
    # A caller that saw the copy as due before that attempt must not download again.
    partial_manual.clock.return_value = 1601.0
    nixarchy_docs_cache._complete()
    assert _attempts(partial_manual) == 1


@pytest.mark.unit
def test_empty_completion_keeps_the_partial_manual(partial_manual):
    partial_manual.replies["/contents/docs/manual"].json.return_value = []
    partial_manual.clock.return_value = 1600.0
    result = _info_nixarchy_docs("ai")
    assert "mcp" in result
    assert INCOMPLETE in result
    assert _attempts(partial_manual) == 1


@pytest.mark.unit
def test_one_request_completes_the_manual_and_the_others_do_not_wait(partial_manual):
    together, release = Barrier(2), Event()
    answer = partial_manual.get.side_effect

    def held(url, **kw):
        release.wait(5)
        return answer(url, **kw)

    def ask():
        together.wait(5)
        return _info_nixarchy_docs("ai")

    partial_manual.get.side_effect = held
    partial_manual.clock.return_value = 1600.0
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(ask) for _ in range(2)]
        try:
            done, waiting = wait(futures, timeout=3, return_when=FIRST_COMPLETED)
            assert (len(done), len(waiting)) == (1, 1)
            assert INCOMPLETE in done.pop().result()
        finally:
            release.set()
        assert INCOMPLETE not in waiting.pop().result(timeout=5)
    assert _attempts(partial_manual) == 1


@pytest.mark.unit
def test_due_request_does_not_wait_for_the_lock(partial_manual):
    partial_manual.clock.return_value = 1600.0
    with ThreadPoolExecutor(1) as pool, nixarchy_docs_cache._init_lock:
        assert INCOMPLETE in pool.submit(_info_nixarchy_docs, "ai").result(timeout=3)
    assert _attempts(partial_manual) == 0


@pytest.mark.integration
@pytest.mark.flaky(reruns=3)
def test_nixarchy_docs_github_search_finds_ai_page(monkeypatch):
    monkeypatch.delenv("MCP_NIXARCHY_DOCS", raising=False)
    nixarchy_docs_cache.__init__()
    try:
        with patch("mcp_nixos.caches.os.path.isdir", return_value=False):
            result = _search_nixarchy_docs("mcp", 10)
        if "rate limit" in result:
            pytest.skip("GitHub API rate limit exceeded")
        assert "* ai —" in result
    finally:
        nixarchy_docs_cache.__init__()


nix_fn = getattr(nix, "fn", nix)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("kwargs", "target"),
    [
        ({"action": "search", "source": "nixarchy", "query": "mcp"}, "_search_nixarchy_options"),
        ({"action": "info", "source": "nixarchy", "query": "programs.nixarchy.mcp"}, "_info_nixarchy_options"),
        ({"action": "stats", "source": "nixarchy"}, "_stats_nixarchy_options"),
        ({"action": "search", "source": "nixarchy-docs", "query": "mcp"}, "_search_nixarchy_docs"),
        ({"action": "info", "source": "nixarchy-docs", "query": "ai"}, "_info_nixarchy_docs"),
    ],
)
async def test_nix_routes_nixarchy_sources(kwargs, target):
    with patch(f"mcp_nixos.server.{target}", return_value="routed") as handler:
        assert await nix_fn(**kwargs) == "routed"
    handler.assert_called_once()


@pytest.mark.unit
async def test_nix_browse_nixarchy_uses_options_browser():
    with patch("mcp_nixos.server._browse_options", return_value="browsed") as browse:
        result = await nix_fn(action="browse", source="nixarchy", query="programs.nixarchy")
    assert result == "browsed"
    browse.assert_called_once_with("nixarchy", "programs.nixarchy")


@pytest.mark.unit
async def test_nix_stats_nixarchy_docs_not_available():
    assert "Stats not available" in await nix_fn(action="stats", source="nixarchy-docs")


@pytest.mark.unit
@pytest.mark.parametrize("action", ["search", "info", "stats"])
async def test_nix_unknown_source_names_nixarchy(action):
    result = await nix_fn(action=action, source="bogus", query="x")
    assert "nixarchy" in result
    if action != "stats":
        assert "nixarchy-docs" in result
