"""Generic web-search fallback - retained from the original module.

This is deliberately NOT the primary source. A plain web query for "washing
powder" returns category pages and blog posts, so prices taken from it would be
guesswork; the store providers exist precisely to avoid that.

It is kept for one honest job: when none of the store providers return anything
(a niche query no listed store sells), the user still gets clickable cards with
real photos, titles and links instead of an empty page. Rows from here are
tagged `source="searxng"` and carry a price only when the target page itself
publishes one.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlparse

from loguru import logger

from shopping.models import UNKNOWN, ProductOffer
from shopping.providers import extraction
from shopping.providers.base import (
    ShoppingProvider,
    fetch_text,
    searxng_search,
    searxng_base,
)

# Commerce-shaped pages only. Without this filter the fallback happily returns
# Wikipedia and Pinterest, which is exactly the noise the store providers avoid.
_SHOPPISH_RE = re.compile(
    r"/(?:dp|p|product|products|buy|item|shop|pd)/|/p/itm|/p/|-\d{5,}",
    re.I,
)
# Obvious non-shops, so a listed store's own marketing pages do not leak in.
_DENY_RE = re.compile(
    r"wikipedia\.org|pinterest\.|youtube\.com|facebook\.com|instagram\.com|"
    r"reddit\.com|quora\.com|blogspot\.|medium\.com|/blog/|/unboxed/|/stories/",
    re.I,
)

_MAX_CANDIDATES = 12


class MerchantDiscoveryProvider(ShoppingProvider):
    """Dynamic merchant discovery across the web index."""

    key = "web"
    label = "Web Discovery"

    @property
    def enabled(self) -> bool:
        return bool(searxng_base())

    @property
    def timeout_s(self) -> float:
        # Search + a few page fetches; kept short because it is only a backstop.
        return 18.0

    def _candidates(self, results: list[dict]) -> list[dict]:
        out: list[dict] = []
        seen: set[str] = set()
        for res in results:
            url = (res.get("url") or "").strip()
            if not url or url in seen:
                continue
            if _DENY_RE.search(url) or not _SHOPPISH_RE.search(url):
                continue
            seen.add(url)
            out.append({
                "url": url,
                "title": (res.get("title") or "").strip(),
                "image": (res.get("img_src") or res.get("thumbnail_src") or "").strip(),
                "snippet": (res.get("content") or "").strip(),
            })
            if len(out) >= _MAX_CANDIDATES:
                break
        return out

    @staticmethod
    def _store_label(url: str) -> str:
        try:
            host = urlparse(url).netloc.replace("www.", "")
            return host.split(".")[0].capitalize() or "Web"
        except Exception:
            return "Web"

    async def _offer_from_candidate(self, cand: dict) -> ProductOffer | None:
        data: dict = {}
        # The page is the only source of a price, so it is always fetched; the
        # discovery image is used only when the page offers nothing better.
        try:
            html = await asyncio.wait_for(
                asyncio.to_thread(fetch_text, cand["url"], 2.5),
                timeout=3.0
            )
            data = extraction.merge(
                extraction.from_json_ld(html),
                extraction.from_meta(html),
            )
        except Exception as e:
            logger.debug(f"[SHOPPING] web fallback fetch failed ({e})")

        title = data.get("title") or cand["title"]
        if not title:
            return None
        host = urlparse(cand["url"]).netloc.replace("www.", "")
        return ProductOffer(
            product_id=cand["url"],
            title=title,
            image_url=data.get("image_url") or cand["image"],
            price=data.get("price"),
            currency=data.get("currency") or "INR",
            rating=data.get("rating"),
            review_count=data.get("review_count"),
            store=self._store_label(cand["url"]),
            product_url=cand["url"],
            availability=data.get("availability", UNKNOWN),
            store_key=host,
            source="searxng",
        )

    async def search(self, query: str, limit: int = 6) -> tuple[list[ProductOffer], dict]:
        diag = {"discovered": 0, "fetched": 0, "valid": 0, "discarded": 0, "reason": ""}
        results = await asyncio.to_thread(
            searxng_search, f"{query} buy online India", "images", 30
        )
        if not results:
            results = await asyncio.to_thread(
                searxng_search, f"{query} buy online India", "general", 30
            )
        candidates = self._candidates(results)
        if not candidates:
            diag["reason"] = "no_results"
            return [], diag
            
        diag["discovered"] = len(candidates)
        rows = await asyncio.gather(
            *(self._offer_from_candidate(c) for c in candidates),
            return_exceptions=True,
        )
        
        offers = []
        for item in rows:
            if isinstance(item, ProductOffer):
                diag["fetched"] += 1
                # Require image only — price optional (many merchant pages
                # block robots so price extraction fails but the card is still
                # useful with a photo and a direct link).
                if item.image_url:
                    offers.append(item)
                else:
                    diag["discarded"] += 1
            else:
                diag["discarded"] += 1

        if not offers:
            diag["reason"] = "missing_image"
            
        diag["valid"] = len(offers)
        return offers[:limit], diag
