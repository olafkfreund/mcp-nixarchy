"""nixarchy options and manual sources."""

import re

from ..caches import nixarchy_docs_cache, nixarchy_options_cache
from ..config import DEFAULT_LINE_LIMIT
from ..utils import error
from .base import _info_html_options, _search_html_options, _stats_html_options


def _search_nixarchy_options(query: str, limit: int) -> str:
    """Search nixarchy module options, ranked by match quality."""
    return _search_html_options(nixarchy_options_cache, query, limit)


def _info_nixarchy_options(name: str) -> str:
    """Get detailed info for a nixarchy option."""
    return _info_html_options(nixarchy_options_cache, name)


def _stats_nixarchy_options() -> str:
    """Get nixarchy option counts, top categories and where the data came from."""
    return _stats_html_options(nixarchy_options_cache)


def _term_pattern(term: str) -> re.Pattern[str]:
    """Match a term where a word begins. A term that starts with a symbol, such as `--flake`, matches anywhere."""
    return re.compile((r"(?<![^\W_])" if term[0].isalnum() else "") + re.escape(term))


def _search_nixarchy_docs(query: str, limit: int) -> str:
    """Search the nixarchy manual: pages with every term first; title hits weigh five times a body hit."""
    try:
        pages, warning = nixarchy_docs_cache.get_pages()
        note = f"\n\n{warning}" if warning else ""
        terms = [_term_pattern(t) for t in dict.fromkeys(query.casefold().split())]
        scored = []
        for page_id, (title, body) in pages.items():
            title_cf, body_cf = title.casefold(), body.casefold()
            scores = [5 * len(t.findall(title_cf)) + len(t.findall(body_cf)) for t in terms]
            if any(scores):
                scored.append((not all(scores), -sum(scores), page_id))
        scored.sort()
        if not scored:
            return f"No nixarchy manual pages found matching '{query}'{note}"

        results = [f"Found {min(len(scored), limit)} nixarchy manual pages matching '{query}':", ""]
        results.append(f"Source: {nixarchy_docs_cache.origin}\n")
        for _partial, _score, page_id in scored[:limit]:
            title, body = pages[page_id]
            flat = " ".join(body.split())
            hit = min((m.start() for t in terms if (m := t.search(flat.casefold()))), default=0)
            start = max(0, hit - 100)
            results.append(f"* {page_id} — {title}")
            results.append(f"  ...{flat[start : start + 200]}...")
            results.append("")
        return "\n".join(results).strip() + note
    except Exception as e:
        return error(str(e))


def _info_nixarchy_docs(page: str) -> str:
    """Return one nixarchy manual page as markdown, truncated to DEFAULT_LINE_LIMIT lines."""
    try:
        pages, warning = nixarchy_docs_cache.get_pages()
        note = f"\n\n{warning}" if warning else ""
        page_id = page.strip().removeprefix("docs/").removeprefix("manual/")
        for suffix in (".md", ".txt"):
            page_id = page_id.removesuffix(suffix)
        if page_id not in pages:
            similar = sorted(p for p in pages if page_id and (page_id in p or p in page_id))[:5]
            hint = f" Similar: {', '.join(similar)}" if similar else f" Available: {', '.join(sorted(pages)[:5])}"
            return error(f"Page '{page}' not found.{hint}{note}", "NOT_FOUND")

        title, body = pages[page_id]
        lines = body.splitlines()
        text = "\n".join(lines[:DEFAULT_LINE_LIMIT])
        if len(lines) > DEFAULT_LINE_LIMIT:
            text += f"\n\n... truncated ({len(lines) - DEFAULT_LINE_LIMIT} more lines)"
        return f"{title} ({page_id}, source: {nixarchy_docs_cache.origin})\n\n{text}{note}"
    except Exception as e:
        return error(str(e))
