"""
Ollama Cloud Web Search & Web Fetch client.

Uses Ollama's hosted API for real-time web search and page fetching:
  POST https://ollama.com/api/web_search   — search results (title/url/content)
  POST https://ollama.com/api/web_fetch    — full page content for a URL

Authentication:
  Bearer token via OLLAMA_API_KEY env var. The key is NEVER logged or returned
  to the client.

Free tier: Ollama's web search is free for personal use; we do not impose any
application-level caps. We respect provider-side limits by timing out fast and
gracefully falling back to the existing DuckDuckGo/Wikipedia pipeline in
core/llm/web_search.py when Ollama is unavailable.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
from loguru import logger


OLLAMA_CLOUD_BASE = "https://ollama.com/api"
WEB_SEARCH_URL = f"{OLLAMA_CLOUD_BASE}/web_search"
WEB_FETCH_URL = f"{OLLAMA_CLOUD_BASE}/web_fetch"

# Hard ceiling on Ollama Cloud response time. Anything slower should fall back
# to the local DuckDuckGo/Wikipedia pipeline so the user never waits.
_TIMEOUT_SECONDS = float(os.environ.get("ROSE_OLLAMA_WEB_TIMEOUT", "6.0"))

# Default result count. Ollama's API accepts up to 10; we pick a tight number
# so the response stays fast and the LLM gets high-quality snippets.
_DEFAULT_MAX_RESULTS = int(os.environ.get("ROSE_OLLAMA_WEB_MAX_RESULTS", "5"))
_MAX_RESULTS_CAP = 10


def _get_api_key() -> str | None:
    """Return the Ollama API key from env, or None if not configured.

    We never log, print, or return this value outside of an outbound HTTPS
    Authorization header.
    """
    key = os.environ.get("OLLAMA_API_KEY", "").strip()
    return key or None


async def ollama_web_search(query: str, max_results: int | None = None) -> list[dict[str, Any]]:
    """
    Call Ollama's web search API. Returns a list of normalized result dicts:
        [{"title": ..., "url": ..., "content": ...}, ...]

    On any failure (missing key, network error, non-2xx, malformed body),
    returns an empty list. Callers fall back to the local search pipeline.
    """
    api_key = _get_api_key()
    if not api_key:
        logger.debug("[OLLAMA WEB] OLLAMA_API_KEY not set, skipping")
        return []

    if not query or not query.strip():
        return []

    n = max(1, min(max_results or _DEFAULT_MAX_RESULTS, _MAX_RESULTS_CAP))
    payload = {"query": query.strip(), "max_results": n}

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(WEB_SEARCH_URL, headers=headers, json=payload)
            if resp.status_code != 200:
                logger.warning(f"[OLLAMA WEB] search status {resp.status_code}")
                return []
            data = resp.json()
    except httpx.TimeoutException:
        logger.info("[OLLAMA WEB] search timed out, will fall back")
        return []
    except Exception as e:
        logger.warning(f"[OLLAMA WEB] search error: {e}")
        return []

    return _normalize_search_response(data, query)


async def ollama_web_fetch(url: str) -> dict[str, Any] | None:
    """
    Fetch a single page via Ollama's web_fetch API.
    Returns {"title", "content", "links"} or None on failure.

    Used sparingly — only when a search result looks promising but the snippet
    is too short to answer the user's question confidently.
    """
    api_key = _get_api_key()
    if not api_key:
        return None
    if not url or not url.strip():
        return None

    payload = {"url": url.strip()}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(WEB_FETCH_URL, headers=headers, json=payload)
            if resp.status_code != 200:
                logger.warning(f"[OLLAMA WEB] fetch status {resp.status_code} for {url}")
                return None
            data = resp.json()
    except httpx.TimeoutException:
        logger.info(f"[OLLAMA WEB] fetch timed out for {url}")
        return None
    except Exception as e:
        logger.warning(f"[OLLAMA WEB] fetch error for {url}: {e}")
        return None

    if not isinstance(data, dict):
        return None

    return {
        "title": (data.get("title") or "").strip(),
        "content": (data.get("content") or "").strip(),
        "links": data.get("links") or [],
    }


def _normalize_search_response(data: Any, original_query: str) -> list[dict[str, Any]]:
    """
    Accept both Ollama's documented response shape (`{"results": [...]}`)
    and the actual shape returned by the live API (a top-level list of dicts
    with title/url/content). Anything that doesn't match is dropped.
    """
    raw_list: list[Any] | None = None
    if isinstance(data, list):
        raw_list = data
    elif isinstance(data, dict):
        for key in ("results", "data", "items"):
            v = data.get(key)
            if isinstance(v, list):
                raw_list = v
                break

    if not raw_list:
        return []

    normalized: list[dict[str, Any]] = []
    for item in raw_list[:_MAX_RESULTS_CAP]:
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        url = (item.get("url") or item.get("link") or "").strip()
        content = (item.get("content") or item.get("snippet") or item.get("description") or "").strip()
        if not (title or content):
            continue
        normalized.append({"title": title, "url": url, "content": content, "query": original_query})

    return normalized


def format_for_llm(results: list[dict[str, Any]], query: str) -> str:
    """Format a normalized result list into the same text-block shape that
    core/llm/web_search.py already produces, so callers can swap providers
    transparently."""
    if not results:
        return ""

    from datetime import datetime
    timestamp = datetime.now().strftime("%A %d %b %Y at %I:%M %p")
    header = (
        f"━━━ FRESH WEB SEARCH RESULTS for '{query}' (retrieved {timestamp}) ━━━\n"
        "Use ONLY the verified information below. Ignore your training data for this topic.\n"
        "If the answer is not present above, say honestly: 'I couldn't verify that right now.'"
    )

    lines = ["Live Web Search Results (Ollama):"]
    for r in results:
        title = r.get("title") or "(untitled)"
        url = r.get("url") or ""
        content = r.get("content") or ""
        head = f"- {title}"
        if url:
            head += f" ({url})"
        lines.append(head)
        if content:
            # Cap snippet length so the LLM prompt stays compact.
            snippet = content if len(content) <= 400 else content[:400].rsplit(" ", 1)[0] + "..."
            lines.append(f"  {snippet}")

    return header + "\n\n" + "\n".join(lines)


async def search_with_optional_fetch(
    query: str,
    *,
    max_results: int | None = None,
    fetch_top: int = 0,
) -> list[dict[str, Any]]:
    """
    Convenience wrapper: perform a search, and (optionally) call web_fetch on
    the top N results to enrich their `content`. Used for ambiguous factual
    queries where snippets alone are not enough.
    """
    results = await ollama_web_search(query, max_results=max_results)
    if not results or fetch_top <= 0:
        return results

    enriched: list[dict[str, Any]] = []
    for i, r in enumerate(results):
        if i < fetch_top and r.get("url"):
            fetched = await ollama_web_fetch(r["url"])
            if fetched and fetched.get("content"):
                # Combine snippet with full content (cap total length).
                combined = (r.get("content") + "\n\n" + fetched["content"]).strip()
                if len(combined) > 1500:
                    combined = combined[:1500].rsplit(" ", 1)[0] + "..."
                r = {**r, "content": combined, "full_title": fetched.get("title") or r.get("title")}
        enriched.append(r)
    return enriched


def is_configured() -> bool:
    """True if OLLAMA_API_KEY is present in the environment."""
    return _get_api_key() is not None