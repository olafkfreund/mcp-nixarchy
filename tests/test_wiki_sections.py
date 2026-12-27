"""Wiki pages: the list of sections, one section, and misses that lead somewhere."""

from unittest.mock import Mock, patch

import pytest
from mcp_nixos.sources.wiki import _info_wiki, _wiki_html_to_text

SECTIONS = [
    {"index": "1", "tocLevel": 1, "line": "Enabling", "anchor": "Enabling"},
    {"index": "2", "tocLevel": 1, "line": "Configuring <i>it</i>", "anchor": "Configuring_it"},
    {"index": "3", "tocLevel": 2, "line": "Power management", "anchor": "Power_management"},
    {"index": "4", "tocLevel": 3, "line": "Suspend", "anchor": "Suspend"},
    {"index": "5", "tocLevel": 1, "line": "Enabling", "anchor": "Enabling_2"},
    {"index": "T-1", "tocLevel": 1, "line": "Shared help", "anchor": "Shared_help"},
    {"index": "6", "tocLevel": 1, "line": "7", "anchor": "7"},
    {"index": "7", "tocLevel": 1, "line": "Last", "anchor": "Last"},
]
TEXT = {
    "0": "<p>The intro.</p>",
    "2": '<div class="mw-parser-output"><div class="mw-heading mw-heading2"><h2>Configuring it</h2></div>'
    '<p>Set <code>x</code>.</p><div class="mw-highlight"><pre>{\n  hardware.x = true;\n}\n</pre></div></div>',
    "3": f"<p>{'long ' * 500}</p>",
}


@pytest.fixture
def wiki():
    """Answer the wiki API for the page NVIDIA; yields the requests made."""
    seen = []

    def get(_url, params, **_kwargs):
        seen.append(params)
        if params["action"] == "opensearch":
            body = [params["search"], ["Home Assistant", "Home Manager", "Homelab"], [], []]
        elif params["page"].casefold() != "nvidia":
            body = {"error": {"code": "missingtitle", "info": "no page"}}
        elif params["prop"] == "tocdata":
            body = {"parse": {"title": "NVIDIA", "tocdata": {"sections": SECTIONS}}}
        else:
            body = {"parse": {"title": "NVIDIA", "text": {"*": TEXT.get(params["section"], "<p>Other.</p>")}}}
        return Mock(json=Mock(return_value=body))

    with patch("mcp_nixos.sources.wiki.HTTP.get", side_effect=get):
        yield seen


@pytest.mark.unit
class TestWikiSections:
    def test_page_lists_its_sections(self, wiki):
        assert _info_wiki("NVIDIA").split("\n") == [
            "Wiki: NVIDIA",
            "URL: https://wiki.nixos.org/wiki/NVIDIA",
            "",
            "The intro.",
            "",
            "Sections (read one with 'NVIDIA#2' or 'NVIDIA#Configuring it'):",
            "1. Enabling",
            "2. Configuring it",
            "  3. Power management",
            "    4. Suspend",
            "5. Enabling",
            "- Shared help (from a template)",
            "6. 7",
            "7. Last",
        ]

    @pytest.mark.parametrize("wanted", ["Configuring it", "configuring_IT", "2", " Configuring it "])
    def test_one_section_keeps_its_code(self, wiki, wanted):
        assert _info_wiki(f"nvidia#{wanted}") == (
            "Wiki: NVIDIA\nURL: https://wiki.nixos.org/wiki/NVIDIA#Configuring_it\n\n"
            "Configuring it\n\nSet x.\n\n{\n  hardware.x = true;\n}"
        )

    def test_repeated_name_shows_the_first_and_an_anchor_the_second(self, wiki):
        _info_wiki("NVIDIA#Enabling")
        _info_wiki("NVIDIA#Enabling_2")
        assert [p["section"] for p in wiki if p.get("prop") == "text"] == ["1", "5"]

    def test_long_section_is_cut_and_names_its_subsections(self, wiki):
        result = _info_wiki("NVIDIA#3")
        assert result.endswith("...\n\nThe section is longer. Its subsections:\n4. Suspend")
        assert len(result) < 1700

    def test_a_number_means_the_listed_number(self, wiki):
        assert "/NVIDIA#Last\n" in _info_wiki("NVIDIA#7")

    @pytest.mark.parametrize(
        ("html", "expected"),
        [
            ("<p>Run:</p><dl><dd>Indented <code>text</code>.</dd></dl>", "Run:\n\nIndented text."),
            ("<p>&lt;translate&gt; &lt;!--T:4--&gt; Content&lt;/translate&gt;</p>", "Content"),
        ],
    )
    def test_section_text(self, html, expected):
        assert _wiki_html_to_text(html, keep_blocks=True) == expected

    def test_unknown_section_names_the_available_ones(self, wiki):
        result = _info_wiki("NVIDIA#Nope")
        assert result.startswith(
            "Error (NOT_FOUND): Section 'Nope' not found on wiki page 'NVIDIA'. Sections:\n1. Enabling"
        )

    def test_empty_section_is_the_page(self, wiki):
        assert "The intro." in _info_wiki("NVIDIA#")

    @pytest.mark.parametrize("title", ["Home Manger", "Home Manger#Usage"])
    def test_unknown_page_suggests_titles(self, wiki, title):
        assert _info_wiki(title).startswith(
            "Error (NOT_FOUND): Wiki page 'Home Manger' not found. Similar: Home Manager"
        )


@pytest.mark.integration
@pytest.mark.flaky(reruns=3)
class TestWikiSectionsLive:
    def test_sections_and_one_section(self):
        page = _info_wiki("NVIDIA")
        assert "Sections (read one with" in page
        name = page.split("\n1. ")[1].split("\n")[0]
        assert name in _info_wiki("NVIDIA#1")
