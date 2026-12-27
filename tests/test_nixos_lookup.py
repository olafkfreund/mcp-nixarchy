"""A NixOS lookup that misses must lead to the right name instead of a dead end."""

import json
from unittest.mock import patch

import pytest
from mcp_nixos.config import APIError
from mcp_nixos.server import nix
from mcp_nixos.sources.nixos import _info_nixos, _search_nixos

nix_fn = getattr(nix, "fn", nix)


def _pkg(attr, pname=None, version="1.0", programs=(), score=0.0):
    source = {
        "type": "package",
        "package_attr_name": attr,
        "package_pname": pname or attr.rsplit(".", 1)[-1],
        "package_pversion": version,
        "package_programs": list(programs),
    }
    return {"_score": score, "_source": source}


def _opt(name):
    return {"_source": {"type": "option", "option_name": name, "option_type": "boolean"}}


@pytest.fixture
def es():
    """Answer es_query from a list of (text in the query, hits); record every query."""
    rules, seen = [], []

    def fake(_index, query, *_args, **_kwargs):
        text = json.dumps(query)
        seen.append(text)
        for needle, hits in rules:
            if needle in text:
                if isinstance(hits, Exception):
                    raise hits
                return hits
        return []

    with (
        patch("mcp_nixos.sources.nixos.es_query", side_effect=fake),
        patch("mcp_nixos.sources.nixos.get_channels", return_value={"unstable": "idx"}),
    ):
        yield rules, seen


PYTHON3 = ('{"term": {"package_attr_name": "python3"}}', [_pkg("python3", version="3.14.11")])


@pytest.mark.unit
class TestInfoMisses:
    @pytest.mark.parametrize("name", ["python3Packages.requests", "python3.pkgs.requests"])
    def test_python3_packages_alias(self, es, name):
        rules, _ = es
        rules += [PYTHON3, ('"package_attr_name": "python314Packages.requests"', [_pkg("python314Packages.requests")])]
        result = _info_nixos(name, "package", "unstable")
        assert result.startswith(f"Note: '{name}' is 'python314Packages.requests' in this channel.\n")
        assert "Attribute: python314Packages.requests" in result

    def test_python3_packages_alias_with_unknown_package(self, es):
        rules, seen = es
        rules.append(PYTHON3)
        result = _info_nixos("python3Packages.nonsense", "package", "unstable")
        assert result.startswith("Error (NOT_FOUND): Package 'python3Packages.nonsense' not found")
        assert len(seen) == 4

    def test_python3_packages_alias_suggests_from_the_real_set(self, es):
        rules, _ = es
        rules += [PYTHON3, ("python314packages.request", [_pkg("python314Packages.requests")])]
        result = _info_nixos("python3Packages.request", "package", "unstable")
        assert result.endswith("not found. Similar: python314Packages.requests")

    def test_python3_packages_alias_without_a_python3_version(self, es):
        _, seen = es
        assert "in this channel" not in _search_nixos("python3Packages.requests", "packages", 5, "unstable")
        seen.clear()
        assert "NOT_FOUND" in _info_nixos("python3Packages.requests", "package", "unstable")
        assert len(seen) == 3  # the name, python3's version, similar names

    def test_option_asked_for_as_a_package(self, es):
        rules, _ = es
        rules.append(('"option_name"', [_opt("services.openssh.enable")]))
        result = _info_nixos("services.openssh.enable", "package", "unstable")
        assert result.startswith("Note: 'services.openssh.enable' is a NixOS option, not a package.\n")
        assert "Option: services.openssh.enable" in result

    def test_option_asked_for_as_a_package_in_other_case(self, es):
        rules, _ = es
        rules.append(('"option_name"', [_opt("services.openssh.enable")]))
        result = _info_nixos("Services.Openssh.Enable", "package", "unstable")
        assert result.startswith("Note: 'services.openssh.enable' is a NixOS option, not a package.\n")

    def test_case_is_ignored_on_a_miss(self, es):
        rules, _ = es
        rules.append(('"case_insensitive": true', [_pkg("firefox")]))
        result = _info_nixos("Firefox", "package", "unstable")
        assert result.startswith("Note: no package 'Firefox'; showing 'firefox'.\n")

    def test_command_names_its_package(self, es):
        rules, _ = es
        rules.append(('"package_programs"', [_pkg("ripgrep", programs=["rg"]), _pkg("other", programs=["rga"])]))
        result = _info_nixos("rg", "package", "unstable")
        assert result.startswith("Note: no package 'rg'; the command 'rg' is provided by: ripgrep.\n")
        assert "Package: ripgrep" in result

    @pytest.mark.parametrize("info_type", ["package", "option"])
    def test_option_prefix_lists_its_children(self, es, info_type):
        rules, _ = es
        children = [_opt("services.openssh.enable"), _opt("services.openssh.ports")]
        rules.append(('"prefix": {"option_name"', children))
        result = _info_nixos("services.openssh", info_type, "unstable")
        assert result.startswith("'services.openssh' is not an option itself. Options below it")
        assert "* services.openssh.enable" in result
        assert "* services.openssh.ports" in result

    def test_unknown_name_stays_not_found_with_similar_names(self, es):
        rules, seen = es
        rules.append(("dis_max", [_pkg("firefox"), _pkg("firefox-esr")]))
        result = _info_nixos("firefoxx", "package", "unstable")
        assert result == "Error (NOT_FOUND): Package 'firefoxx' not found. Similar: firefox, firefox-esr"
        assert len(seen) == 4  # the two exact lookups, then one for other names and one for similar ones

    def test_unknown_name_without_similar_names(self, es):
        assert _info_nixos("xyzzy", "option", "unstable") == "Error (NOT_FOUND): Option 'xyzzy' not found"

    def test_exact_hit_needs_one_request_and_has_no_note(self, es):
        rules, seen = es
        rules.append(('"package_attr_name": "firefox"', [_pkg("firefox")]))
        assert _info_nixos("firefox", "package", "unstable").startswith("Package: firefox\n")
        assert len(seen) == 1

    def test_backend_error_is_not_reported_as_not_found(self, es):
        rules, _ = es
        rules.append(('"case_insensitive": true', APIError("API error: Connection timed out")))
        result = _info_nixos("Firefox", "package", "unstable")
        assert "timed out" in result
        assert "NOT_FOUND" not in result

    def test_name_match_prefers_the_popular_package_and_says_so(self, es):
        rules, _ = es
        hits = [_pkg("kodiPackages.requests", score=1.0), _pkg("python314Packages.requests", score=9.0)]
        rules.append(('"package_pname": "requests"', hits))
        result = _info_nixos("requests", "package", "unstable")
        assert result.startswith("Note: no top-level attribute 'requests'; closest match by name.\n")
        assert "Attribute: python314Packages.requests" in result

    def test_name_match_still_names_the_package_behind_the_command(self, es):
        rules, seen = es
        rules.append(('"package_pname": "rg"', [_pkg("emacsPackages.rg")]))
        rules.append(('"package_programs": "rg"', [_pkg("ripgrep", programs=["rg"])]))
        result = _info_nixos("rg", "package", "unstable")
        assert "Note: the command 'rg' is provided by: ripgrep.\n" in result
        assert len(seen) == 3


@pytest.mark.unit
class TestInfoDetails:
    @staticmethod
    def _info(es, hit, kind="package"):
        es[0].append(("", [hit]))
        return _info_nixos("x", kind, "unstable").split("\n")

    def test_problems_are_warnings(self, es):
        hit = _pkg("x")
        hit["_source"]["package_problems"] = [
            {"kind": "broken", "message": "This package is broken.", "urls": []},
            {"kind": "deprecated", "message": "Discontinued.\nUse `y` instead.\n", "urls": ["https://y.example/"]},
            {"kind": "removal", "message": None, "urls": None},
            {"kind": "maintainerless", "message": "No maintainer.", "urls": []},
        ]
        assert self._info(es, hit)[:5] == [
            "Package: x",
            "Warning (broken): This package is broken.",
            "Warning (deprecated): Discontinued. Use `y` instead. https://y.example/",
            "Warning (removal): no details given",
            "Version: 1.0",
        ]

    def test_programs_outputs_and_source(self, es):
        hit = _pkg("x", programs=[f"p{n}" for n in range(22)])
        hit["_source"] |= {
            "package_mainProgram": "p0",
            "package_outputs": ["out", "man"],
            "package_position": "pkgs/by-name/x/x/package.nix:68",
        }
        assert self._info(es, hit)[2:] == [
            "Main program: p0",
            f"Programs: {', '.join(f'p{n}' for n in range(20))} (first 20 of 22)",
            "Outputs: out, man",
            "Source: pkgs/by-name/x/x/package.nix:68",
        ]

    def test_empty_fields_print_nothing(self, es):
        hit = _pkg("x")
        hit["_source"] |= dict.fromkeys(
            ("package_problems", "package_programs", "package_mainProgram", "package_outputs", "package_position")
        )
        assert self._info(es, hit) == ["Package: x", "Version: 1.0"]

    def test_option_declaration(self, es):
        hit = _opt("x")
        hit["_source"]["option_source"] = "nixos/modules/programs/x.nix"
        assert self._info(es, hit, "option")[-1] == "Declared in: nixos/modules/programs/x.nix"


@pytest.mark.integration
class TestLookupLive:
    def test_package_details(self):
        result = _info_nixos("ripgrep", "package", "unstable")
        for field in ("Main program: ", "Programs: ", "Outputs: ", "Source: pkgs/"):  # the values change with nixpkgs
            assert f"\n{field}" in result

    def test_python3_packages_alias(self):
        result = _info_nixos("python3Packages.requests", "package", "unstable")
        assert "is 'python3" in result
        assert "Package: requests" in result

    def test_option_asked_for_as_a_package(self):
        result = _info_nixos("services.openssh.enable", "package", "unstable")
        assert "is a NixOS option, not a package" in result
        assert "Type: boolean" in result


@pytest.mark.unit
class TestSearchSpelling:
    def test_program_search_ignores_wildcards(self, es):
        rules, _ = es
        rules.append(('"package_programs"', [_pkg("ripgrep", programs=["rg"])]))
        assert "* rg (provided by ripgrep)" in _search_nixos("rg*", "programs", 5, "unstable")

    def test_python3_packages_alias(self, es):
        rules, _ = es
        rules += [PYTHON3, ("python314packages.requests", [_pkg("python314Packages.requests")])]
        result = _search_nixos("python3Packages.requests", "packages", 5, "unstable")
        assert "* python314Packages.requests" in result
        assert "'python3Packages.requests' is 'python314Packages.requests' in this channel." in result

    @pytest.mark.parametrize("singular", ["package", "option", "program"])
    async def test_singular_type_is_accepted(self, singular):
        with patch("mcp_nixos.server._search_nixos", return_value="ok") as search:
            assert await nix_fn(action="search", query="x", type=singular) == "ok"
        assert search.call_args.args[1] == singular + "s"
