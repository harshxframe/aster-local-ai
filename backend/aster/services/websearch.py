"""Optional web search.

Two independent switches must both be ON before a single byte leaves this Mac:
privacy.allow_network (master) and tools.web_search.enabled. Everything is
routed through `WebSearchService.available()` so there is one place to audit.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, asdict
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

logger = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122 Safari/537.36"
SEARCH_ENDPOINT = "https://html.duckduckgo.com/html/"
MAX_PAGE_BYTES = 400_000


class WebSearchDisabled(Exception):
    """Raised when a search is attempted while the switches are off."""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    content: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clean_ddg_url(href: str) -> str:
    """DuckDuckGo wraps results in /l/?uddg=<encoded>."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return href


class WebSearchService:
    def __init__(self, settings_store: Any) -> None:
        self.settings = settings_store

    def config(self) -> dict[str, Any]:
        settings = self.settings.all()
        tool = settings.get("tools", {}).get("web_search", {})
        return {
            "enabled": bool(tool.get("enabled")),
            "allow_network": bool(settings.get("privacy", {}).get("allow_network")),
            "max_results": int(tool.get("max_results", 5)),
            "require_approval": bool(tool.get("require_approval", False)),
            "provider": tool.get("provider", "duckduckgo"),
        }

    def available(self) -> tuple[bool, str]:
        config = self.config()
        if not config["allow_network"]:
            return False, "Network access is turned off in Privacy settings."
        if not config["enabled"]:
            return False, "Web search is turned off in Tools settings."
        return True, ""

    def search(self, query: str, max_results: int | None = None, fetch_pages: bool = True) -> list[SearchResult]:
        ok, reason = self.available()
        if not ok:
            raise WebSearchDisabled(reason)

        import httpx
        from bs4 import BeautifulSoup

        limit = max_results or self.config()["max_results"]
        try:
            response = httpx.post(
                SEARCH_ENDPOINT, data={"q": query, "kl": "wt-wt"},
                headers={"User-Agent": USER_AGENT}, timeout=15.0, follow_redirects=True,
            )
            response.raise_for_status()
        except Exception as exc:
            logger.warning("Web search failed: %s", exc)
            raise RuntimeError(f"Search request failed: {exc}") from exc

        soup = BeautifulSoup(response.text, "html.parser")
        results: list[SearchResult] = []
        seen: set[str] = set()
        # DuckDuckGo nests .result__body inside .web-result, so a combined
        # selector yields each hit twice; dedupe on the resolved URL.
        for node in soup.select(".result__body, .web-result"):
            link = node.select_one("a.result__a")
            if not link:
                continue
            url = _clean_ddg_url(link.get("href", ""))
            if not url.startswith("http") or url in seen:
                continue
            seen.add(url)
            snippet_node = node.select_one(".result__snippet")
            results.append(SearchResult(
                title=link.get_text(" ", strip=True)[:200],
                url=url,
                snippet=snippet_node.get_text(" ", strip=True)[:600] if snippet_node else "",
            ))
            if len(results) >= limit:
                break

        if fetch_pages:
            for result in results[:3]:
                result.content = self._fetch_page(result.url)
        return results

    def _fetch_page(self, url: str) -> str:
        import httpx
        from bs4 import BeautifulSoup
        try:
            with httpx.stream("GET", url, headers={"User-Agent": USER_AGENT},
                              timeout=12.0, follow_redirects=True) as response:
                response.raise_for_status()
                if "html" not in response.headers.get("content-type", "text/html"):
                    return ""
                chunks, total = [], 0
                for piece in response.iter_bytes():
                    chunks.append(piece)
                    total += len(piece)
                    if total > MAX_PAGE_BYTES:
                        break
                html = b"".join(chunks).decode("utf-8", errors="replace")
        except Exception as exc:
            logger.debug("Could not fetch %s: %s", url, exc)
            return ""
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "form", "aside"]):
            tag.decompose()
        text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n"))
        return re.sub(r"[ \t]{2,}", " ", text).strip()[:6000]
