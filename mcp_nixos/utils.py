"""Utility functions for MCP-NixOS server."""

import os
import re
import textwrap
from contextlib import suppress
from datetime import UTC, datetime
from http.cookiejar import DefaultCookiePolicy
from types import TracebackType
from typing import Any, TypedDict

import requests
from bs4 import BeautifulSoup
from bs4.element import CData, NavigableString, PageElement, Tag
from requests.adapters import HTTPAdapter
from urllib3.exceptions import ProtocolError, ReadTimeoutError
from urllib3.util.retry import Retry

from .config import DocumentParseError

_ERROR_BODY_CHUNK_SIZE = 65_536
_ERROR_BODY_DRAIN_LIMIT = 262_144  # 256 KiB cap before discarding the socket
_HTTP_ALLOWED_METHODS = frozenset({"GET", "HEAD", "POST"})


class _Retry(Retry):
    """Status/keep-alive retry policy that propagates read timeouts and bounds error-body draining."""

    def increment(
        self,
        method: str | None = None,
        url: str | None = None,
        response: Any = None,
        error: Exception | None = None,
        _pool: Any = None,
        _stacktrace: TracebackType | None = None,
    ) -> Retry:
        # Never retry read timeouts; re-raise directly so requests maps them to requests.Timeout.
        if isinstance(error, ReadTimeoutError):
            raise error.with_traceback(_stacktrace)
        # Drain retryable error bodies here so a stalled body raises ReadTimeoutError instead of
        # being swallowed by urllib3's drain_conn(), while capping bytes so huge/trickling bodies
        # cannot hold a worker thread indefinitely.
        if response is not None and response.status in self.status_forcelist and self.total:
            drained = 0
            with suppress(ProtocolError):  # a cut-off body is still retried
                while chunk := response.read(_ERROR_BODY_CHUNK_SIZE, decode_content=False):
                    drained += len(chunk)
                    if drained >= _ERROR_BODY_DRAIN_LIMIT:
                        response.close()
                        response.release_conn()
                        break
        return super().increment(method, url, response, error, _pool, _stacktrace)


# One stateless session for all requests: reuses connections and retries transient 502/503/504
# plus a single stale keep-alive ProtocolError (e.g. RemoteDisconnected).
# - Cookie persistence is disabled so HTTP remains stateless and thread-safe across workers.
# - connect=0, other=0: unreachable hosts and TLS errors fail fast without tripling timeouts.
# - read=1: allows one retry on stale keep-alive disconnects; ReadTimeoutError is re-raised above.
# - raise_on_status=False: callers get the last response so raise_for_status() still decides.
# - respect_retry_after_header=False: a long Retry-After must not hold up a worker thread.
HTTP = requests.Session()
HTTP.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
_adapter = HTTPAdapter(
    pool_connections=16,
    max_retries=_Retry(
        total=2,
        connect=0,
        read=1,
        other=0,
        backoff_factor=0.3,
        status_forcelist=(502, 503, 504),
        allowed_methods=_HTTP_ALLOWED_METHODS,
        raise_on_status=False,
        respect_retry_after_header=False,
    ),
)
HTTP.mount("https://", _adapter)
HTTP.mount("http://", _adapter)


def strip_html(html: str | None) -> str:
    """Strip HTML tags and clean up text for plain text output."""
    if not html:
        return ""
    return _extract_inline_text(BeautifulSoup(html, "html.parser"))


def error(msg: str, code: str = "ERROR") -> str:
    msg = str(msg) if msg is not None else ""
    return f"Error ({code}): {msg}"


def _option_matches(name: str, query: str, prefix: str) -> bool:
    """Return whether an option name matches the requested filters."""
    if query and query.lower() not in name.lower():
        return False
    if not prefix or name == prefix:
        return True
    prefix_dot = prefix if prefix.endswith(".") else prefix + "."
    return name.startswith(prefix_dot)


def score_option_match(name: str, description: str, query: str) -> int:
    """Score how well an option matches a query, prioritizing path matches.

    Tiers: exact path (100), leading path prefix (80), complete dot-separated
    path segment(s) (70 minus the segment position, floored at 62), name
    substring (60), description substring (20). A query of several words also
    matches word by word, in any order: every word a path segment (58 minus the
    path depth, floored at 51), every word in the name (50), every word in the
    name or description (10). The segment tier ranks
    ``programs.git.enable`` above ``programs.bun.enableGitIntegration`` for
    the query ``git``, and the position penalty ranks it above deeper segment
    matches such as ``programs.difftastic.git.enable``.
    """
    query_cf = query.casefold()
    if not query_cf:
        return 0
    name_cf = name.casefold()

    if name_cf == query_cf:
        return 100
    if name_cf.startswith(query_cf + "."):
        return 80

    name_parts = name_cf.split(".")
    query_parts = query_cf.split(".")
    for start in range(len(name_parts) - len(query_parts) + 1):
        if name_parts[start : start + len(query_parts)] == query_parts:
            return 70 - min(start, 8)

    if query_cf in name_cf:
        return 60

    words = query_cf.split()
    if len(words) > 1:
        if all(w in name_parts for w in words):
            return max(58 - len(name_parts), 51)
        if all(w in name_cf for w in words):
            return 50
    description_cf = description.casefold()
    if query_cf in description_cf:
        return 20
    if len(words) > 1 and all(w in name_cf or w in description_cf for w in words):
        return 10
    return 0


def _extract_heading_option_name(node: Tag) -> str:
    """Extract an option name from an mdBook heading without corrupting `__x__`.

    mdBook renders markdown emphasis inside option names (turning `__config__`
    into `<strong>config</strong>` and `_foo_` into `<em>foo</em>`). Rebuilding
    those wrappers recovers the canonical option name while keeping rendered
    `<name>` placeholders intact.
    """
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, Tag):
            inner = _extract_heading_option_name(child)
            if child.name == "strong":
                parts.append(f"__{inner}__")
            elif child.name == "em":
                parts.append(f"_{inner}_")
            else:
                parts.append(inner)
        else:
            parts.append(str(child))
    return "".join(parts).strip()


_INLINE_BREAK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "caption",
        "dd",
        "details",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)
_INLINE_SKIP_TAGS = frozenset({"script", "style", "template"})
_INLINE_TEXT_TYPES = (NavigableString, CData)


def _extract_inline_text(source: Tag | list[PageElement]) -> str:
    """Extract readable text of a tag or a run of nodes without splitting inline tags like <code>."""
    parts: list[str] = []
    stack: list[PageElement | None] = list(reversed(source.contents if isinstance(source, Tag) else source))
    while stack:
        node = stack.pop()
        if node is None:
            parts.append(" ")
        elif isinstance(node, Tag):
            if node.name in _INLINE_SKIP_TAGS:
                continue
            if node.name in _INLINE_BREAK_TAGS:
                parts.append(" ")
                stack.append(None)
            href = str(node.get("href", "")) if node.name == "a" else ""
            if href.startswith("#opt-") and not node.get_text(strip=True):
                # The page fills these links in later; the address holds the option name.
                parts.append(re.sub(r"(?<![^.])_(?![^.])", "*", href[5:].replace("_name_", "<name>")))
            stack.extend(reversed(node.contents))
        elif type(node) in _INLINE_TEXT_TYPES:
            parts.append(str(node))
    return " ".join("".join(parts).split())


def _extract_code_block_text(tag: Tag) -> str:
    """Extract code block text preserving newlines and indentation."""
    raw = tag.get_text("").replace("\xa0", " ")
    return "\n".join(line.rstrip() for line in raw.splitlines()).strip("\n")


_BLOCK_CONTAINERS = frozenset({"div", "blockquote"})
_BLOCK_TAGS = _BLOCK_CONTAINERS | {"p", "pre", "dl", "ul", "ol"}
_ADMONITIONS = frozenset({"note", "tip", "important", "caution", "warning"})
_STRAIGHT_QUOTES = str.maketrans("“”‘’", "\"\"''")


def _extract_item_text(item: Tag) -> str:
    """Extract a list item: one line, or indented lines when it contains a code block."""
    if item.find("pre") is None:
        return _extract_inline_text(item)
    return textwrap.indent(_extract_blocks(item.contents), "  ").strip()


def _extract_block_text(elem: Tag) -> str:
    """Extract one block element, keeping lists, code and cautions readable."""
    if elem.name == "pre":
        return _extract_code_block_text(elem)
    if elem.name == "dl":
        items: list[str] = []
        term = ""
        for node in elem.find_all(["dt", "dd"], recursive=False):
            if node.name == "dt":
                if term:
                    items.append(f"- {term}")
                term = _extract_inline_text(node)
            elif text := _extract_item_text(node):
                items.append(f"- {term}: {text}" if term else text)
                term = ""
        if term:
            items.append(f"- {term}")
        return "\n".join(items)
    if elem.name in {"ul", "ol"}:
        return "\n".join(f"- {text}" for li in elem.find_all("li", recursive=False) if (text := _extract_item_text(li)))
    if elem.name in _BLOCK_CONTAINERS:
        kind = next((c for c in elem.get("class") or [] if c in _ADMONITIONS), "")
        text = _extract_blocks([n for n in elem.contents if not (kind and isinstance(n, Tag) and n.name == "h3")])
        if not kind and (marker := re.match(r"\[!(\w+)\]\s*", text)):
            kind, text = marker[1], text[marker.end() :]
        return f"{kind.capitalize()}: {text}" if kind and text else text
    return _extract_inline_text(elem)


def _extract_blocks(nodes: list[PageElement]) -> str:
    """Extract block elements and the loose text between them, in document order."""
    parts: list[str] = []
    loose: list[PageElement] = []
    for node in nodes:
        if isinstance(node, Tag) and node.name in _BLOCK_TAGS:
            parts += [_extract_inline_text(loose), _extract_block_text(node)]
            loose = []
        else:
            loose.append(node)
    parts.append(_extract_inline_text(loose))
    return "\n\n".join(part for part in parts if part)


def html_to_text(html: str | None) -> str:
    """Render an HTML fragment as text, keeping paragraphs, lists and the line breaks of code."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    if any(isinstance(node, Tag) and node.name in _BLOCK_TAGS for node in soup.contents):
        return _extract_blocks(soup.contents)
    # Outside <pre> the parser drops the indentation of code.
    return _extract_code_block_text(BeautifulSoup(f"<pre>{html}</pre>", "html.parser")).strip()


def _extract_option_fields(elements: list[Tag]) -> dict[str, str]:
    """Extract description, type, default, example and declarations from option body elements."""
    description_parts: list[str] = []
    type_info = ""
    default_info = ""
    example_info = ""
    declared: list[str] = []
    section = "description"

    for elem in elements:
        if elem.name == "p":
            label_tag = elem.find("em")
            label_text = label_tag.get_text(" ", strip=True) if isinstance(label_tag, Tag) else ""
            full_text = _extract_inline_text(elem)

            if label_text == "Type:" or full_text.startswith("Type:"):
                section = "type"
                type_info = full_text.removeprefix("Type:").strip()
                continue
            if label_text == "Default:" or full_text.startswith("Default:"):
                section = "default"
                default_info = full_text.removeprefix("Default:").strip() or default_info
                continue
            if label_text == "Example:" or full_text.startswith("Example:"):
                section = "example"
                example_info = full_text.removeprefix("Example:").strip() or example_info
                continue
            if label_text in {"Declared by:", "Defined by:"} or full_text.startswith(("Declared by:", "Defined by:")):
                section = "declared"
                continue
        elif elem.name == "span" and "term" in (elem.get("class") or []) and "Type:" in elem.get_text():
            section = "type"
            type_info = _extract_inline_text(elem).removeprefix("Type:").strip()
            continue

        if section == "declared":
            declared += [str(link["href"]) for link in elem.find_all("a", href=True)]
        elif elem.name in _BLOCK_TAGS and (text := _extract_block_text(elem)):
            if section == "description":
                description_parts.append(text)
            elif section == "default":
                default_info = default_info or text
            elif section == "example":
                example_info = example_info or text

    fields: dict[str, str] = {
        "description": "\n\n".join(description_parts),
        "type": type_info,
    }
    if default_info:
        fields["default"] = default_info
    if example_info:
        fields["example"] = example_info
    if declared:
        fields["declared_in"] = ", ".join(declared)
    return fields


def _parse_home_manager_mdbook(soup: BeautifulSoup, query: str, prefix: str, limit: int | None) -> list[dict[str, str]]:
    """Parse options from an mdBook-style document (Home Manager docs)."""
    options: list[dict[str, str]] = []

    for heading in soup.select('h2[id^="opt-"]'):
        anchor = heading.find("a", class_="header")
        target = anchor if isinstance(anchor, Tag) else heading
        name = _extract_heading_option_name(target).translate(_STRAIGHT_QUOTES)
        if not name or not _option_matches(name, query, prefix):
            continue

        body_elements: list[Tag] = []
        for sibling in heading.next_siblings:
            if not isinstance(sibling, Tag):
                continue
            if sibling.name in {"h1", "h2"}:
                break
            body_elements.append(sibling)

        option: dict[str, str] = {"name": name, **_extract_option_fields(body_elements)}
        options.append(option)
        if limit is not None and len(options) >= limit:
            break

    return options


def parse_html_options(url: str, query: str = "", prefix: str = "", limit: int | None = 100) -> list[dict[str, str]]:
    try:
        resp = HTTP.get(url, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content, "html.parser")

        # Dispatch on document structure, not URL: mdBook option docs (Home
        # Manager) mark each option with an h2 "opt-" heading, while DocBook
        # manuals (nix-darwin) use dt/dd definition lists.
        if soup.select_one('h2[id^="opt-"]') is not None:
            return _parse_home_manager_mdbook(soup, query, prefix, limit)

        options: list[dict[str, str]] = []
        has_opt_anchors = soup.select_one('dt a[id^="opt-"]') is not None
        dts = soup.find_all("dt")

        for dt in dts:
            # Skip nested <dl>/<dt> lists inside an option's <dd> description
            # (e.g. nix-darwin enum value descriptions like Background/Standard).
            if dt.find_parent("dd") is not None:
                continue

            opt_anchor = dt.find("a", id=re.compile(r"^opt-"))
            if has_opt_anchors and opt_anchor is None:
                continue

            name = ""
            if "home-manager" in url:
                anchor = dt.find("a", id=True)
                if anchor:
                    anchor_id = str(anchor.get("id", ""))
                    if anchor_id.startswith("opt-"):
                        name = anchor_id[4:]
                        name = name.replace("_name_", "<name>")
                else:
                    name_elem = dt.find(string=True, recursive=False)
                    if name_elem:
                        name = name_elem.strip()
                    else:
                        name = dt.get_text(strip=True)
            else:
                name = dt.get_text(strip=True)

            if "." not in name and len(name.split()) > 1:
                continue
            if not _option_matches(name, query, prefix):
                continue

            dd = dt.find_next_sibling("dd")
            if dd:
                direct_tags = [child for child in dd.children if isinstance(child, Tag)]
                fields = _extract_option_fields(direct_tags)
                if not fields["description"]:
                    text = dd.get_text(strip=True)
                    fields["description"] = text.split("\n")[0] if text else ""
                if not fields["type"]:
                    type_elem = dd.find("span", class_="term")
                    if type_elem and "Type:" in type_elem.get_text():
                        fields["type"] = _extract_inline_text(type_elem).removeprefix("Type:").strip()

                options.append({"name": name, **fields})
                if limit is not None and len(options) >= limit:
                    break
        return options
    except Exception as exc:
        raise DocumentParseError(f"Failed to fetch docs: {str(exc)}") from exc


# =============================================================================
# Version helpers
# =============================================================================


def _version_key(version_str: str) -> tuple[int, int, int]:
    try:
        parts = version_str.split(".")
        numeric_parts = []
        for part in parts[:3]:
            numeric = ""
            for char in part:
                if char.isdigit():
                    numeric += char
                else:
                    break
            numeric_parts.append(int(numeric) if numeric else 0)
        while len(numeric_parts) < 3:
            numeric_parts.append(0)
        return (numeric_parts[0], numeric_parts[1], numeric_parts[2])
    except Exception:
        return (0, 0, 0)


def _format_release(release: dict[str, Any], package_name: str | None = None) -> list[str]:
    """Format a single release entry with version, date, platforms, and commit info.

    Handles v1/pkg format where:
    - platforms is an array of system names ["x86_64-linux", ...]
    - commit_hash is at the release level
    - systems is a dict with system info including attr_paths
    - last_updated is an epoch timestamp (int)
    """
    results: list[str] = []
    version = release.get("version", "unknown")

    results.append(f"* {version}")

    # Handle last_updated as either ISO string or epoch timestamp
    last_updated = release.get("last_updated")
    if last_updated:
        try:
            if isinstance(last_updated, int | float):
                # Epoch timestamp - use UTC to match NixHub's timezone
                dt = datetime.fromtimestamp(last_updated, tz=UTC)
            else:
                # ISO string
                dt = datetime.fromisoformat(str(last_updated).replace("Z", "+00:00"))
            results.append(f"  Updated: {dt.strftime('%Y-%m-%d')}")
        except Exception:
            pass  # Skip malformed timestamps; omit Updated line rather than failing

    # Platforms can be either:
    # 1. Array of system names: ["x86_64-linux", "aarch64-darwin", ...]
    # 2. Array of dicts with "system" key (old format)
    platforms = release.get("platforms", [])
    if platforms:
        platform_systems: set[str] = set()
        for p in platforms:
            if isinstance(p, str):
                # Direct system name
                platform_systems.add(p)
            elif isinstance(p, dict):
                # Dict with "system" key
                sys = p.get("system", "")
                if sys:
                    platform_systems.add(sys)

        if platform_systems:
            # Simplify platform display
            has_linux = any("linux" in s for s in platform_systems)
            has_darwin = any("darwin" in s for s in platform_systems)
            if has_linux and has_darwin:
                results.append("  Platforms: Linux and macOS")
            elif has_linux:
                results.append("  Platforms: Linux")
            elif has_darwin:
                results.append("  Platforms: macOS")
            else:
                results.append(f"  Platforms: {', '.join(sorted(platform_systems))}")

    # Show commit info - in v1/pkg format, commit_hash is at release level
    commit = release.get("commit_hash", "")
    if commit and re.match(r"^[a-fA-F0-9]{40}$", commit):
        results.append(f"  Nixpkgs commit: {commit}")

        # Get attribute path from systems dict
        systems_dict = release.get("systems", {})
        if isinstance(systems_dict, dict):
            for sys_info in systems_dict.values():
                if isinstance(sys_info, dict):
                    attr_paths = sys_info.get("attr_paths", [])
                    if attr_paths:
                        results.append(f"  Attribute: {attr_paths[0]}")
                        break
    return results


def _format_size(size: int) -> str:
    """Format file size in human-readable form."""
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    elif size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    else:
        return f"{size / (1024 * 1024 * 1024):.1f} GB"


# =============================================================================
# NarInfo parsing
# =============================================================================


class NarInfo(TypedDict, total=False):
    """Typed dictionary for parsed narinfo data."""

    file_size: int
    nar_size: int
    compression: str
    store_path: str
    url: str


def _parse_narinfo(text: str) -> NarInfo:
    """Parse a narinfo file and return key fields."""
    result: NarInfo = {}
    for line in text.split("\n"):
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()

        if key == "filesize":
            try:
                result["file_size"] = int(value)
            except ValueError:
                pass  # Skip malformed values; omit field rather than failing parse
        elif key == "narsize":
            try:
                result["nar_size"] = int(value)
            except ValueError:
                pass  # Skip malformed values; omit field rather than failing parse
        elif key == "compression":
            result["compression"] = value
        elif key == "storepath":
            result["store_path"] = value
        elif key == "url":
            result["url"] = value

    return result


# =============================================================================
# Path validation and file utilities
# =============================================================================


# Nix's base-32 alphabet has no e, o, t or u.
_STORE_OBJECT_RE = re.compile(r"/nix/store/[0-9a-df-np-sv-z]{32}-[0-9A-Za-z+\-._?=]+(/.*)?", re.DOTALL)


def _resolve_store_path(path: str) -> str | None:
    """Resolve a path once; return it only if it ends up inside a store object."""
    try:
        resolved = os.path.realpath(path)
    except (OSError, ValueError):
        return None
    return resolved if _STORE_OBJECT_RE.fullmatch(resolved) else None
