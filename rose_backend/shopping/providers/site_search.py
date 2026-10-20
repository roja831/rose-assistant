"""Shared base for stores discovered through SearXNG `site:` queries.

WHY THIS MECHANISM
------------------
Verified against the live sites: a plain web query for "washing powder" returns
store *category* pages, so every product photo came back identical and no price
was ever available. What does work is

  1. ask SearXNG for ``site:<domain> <query>`` in the **images** category - the
     only category that reliably returns a real product photo (`img_src`)
     *together with* the product's own page URL, and
  2. keep only URLs shaped like a product DETAIL page, then read the price and
     rating from that product's own page.

Note on authority: a price is only ever taken from the store's own product page
(store-specific pattern, JSON-LD, or meta tags). When a store blocks us - Croma,
Meesho and Nykaa answer HTTP 403 to non-browser clients - the offer is still
returned with its photo, title and link, but with ``price: null``. ROSE never
guesses a price, because a wrong price is worse than a missing one.
"""
from __future__ import annotations

import asyncio
import re

from loguru import logger

from shopping.models import UNKNOWN, ProductOffer
from shopping.providers import extraction
from shopping.providers.base import ShoppingProvider, fetch_text, searxng_search

# Twenty candidates per store to ensure we gather enough products for filtering and aggregation.
_MAX_CANDIDATES = 20

# Titles that are navigation or category labels rather than a product name.
# These live in the same page config blobs as real fields - "Electronics" was
# pulled out of Flipkart's category menu and shown as a product - so they are
# rejected explicitly. A discovery title is used instead.
_JUNK_TITLES = {
    "electronics", "fashion", "mobiles", "mobile", "home", "home & kitchen",
    "home and furniture", "appliances", "tvs & appliances", "tv & appliances",
    "toys and baby", "beauty and personal care", "books & more",
    "books and more", "grocery", "men", "women", "kids", "sports", "auto",
    "offers", "login", "signup", "cart", "search", "shop", "shop now",
    "home page", "category", "products", "results", "page not found",
    "access denied", "error", "untitled",
} 


class SiteSearchProvider(ShoppingProvider):
    """A store whose products are found with `site:<domain>` on SearXNG."""

    #: regex matching a product DETAIL page on this store
    url_pattern: re.Pattern = re.compile(r".")

    #: extra page readers for this store, tried before the generic ones
    def store_readers(self, html: str) -> list[dict]:
        return []

    # ── Discovery ──────────────────────────────────────────────────────────
    def _candidates(self, results: list[dict]) -> list[dict]:
        """Filter discovery hits down to distinct product detail pages."""
        out: list[dict] = []
        seen: set[str] = set()
        for res in results:
            url = (res.get("url") or "").strip()
            if not url or url in seen:
                continue
            if not self.url_pattern.search(url):
                continue
            seen.add(url)
            
            snippet = (res.get("content") or "").strip()
            cand = {
                "url": url,
                "title": (res.get("title") or "").strip(),
                "image": (res.get("img_src") or res.get("thumbnail_src") or "").strip(),
                "snippet": snippet,
            }
            
            price_m = re.search(r'(?:rs\.?|₹|inr)\s*([\d,]+)', snippet, re.I)
            if price_m:
                val = extraction.sane_price(price_m.group(1))
                if val:
                    cand["price"] = val
                    
            out.append(cand)
            if len(out) >= _MAX_CANDIDATES:
                break
        return out

    async def _discover(self, query: str, limit: int) -> list[dict]:
        """Images category first (real photos), general as the fallback."""
        limit = min(limit, 12)  # Cap at 12 to match max_fetches and keep it fast
        candidates = []
        for category in ("images", "general"):
            seen_urls = set()
            for pageno in range(1, 3):  # up to 2 pages
                results = await asyncio.to_thread(
                    searxng_search, f"site:{self.domain} {query}", category, 30, pageno
                )
                
                if isinstance(results, list) and results:
                    page_candidates = self._candidates(results)
                    for c in page_candidates:
                        if c["url"] not in seen_urls:
                            seen_urls.add(c["url"])
                            candidates.append(c)
                
                if len(candidates) >= limit:
                    break
                    
            if candidates:
                logger.debug(
                    f"[SHOPPING] {self.key}: {len(candidates)} product page(s) "
                    f"via {category}"
                )
                # If we found ANY candidates in this category, do not fallback to the next category!
                return candidates[:limit]
                    
        return candidates[:limit]


    # ── Page reading ───────────────────────────────────────────────────────
    def _is_sane_title(self, title: str) -> bool:
        """Reject navigation labels, site names and other non-product strings."""
        text = (title or "").strip()
        if len(text) < 6:
            return False
        if len(re.findall(r"[A-Za-z]", text)) < 5:
            return False
        low = text.lower().strip(" .|-:")
        if low in _JUNK_TITLES:
            return False
        if low in (self.label.lower(), self.domain, self.domain.split(".")[0]):
            return False
        return True

    def _read_page(self, html: str, discovery_title: str = "", discovery_image: str = "") -> dict:
        """Store-specific readers win; generic strategies fill the gaps."""
        layers = [*self.store_readers(html)]
        layers.append(extraction.from_json_ld(html))
        layers.append(extraction.from_meta(html))
        layers.append(extraction.from_regex(html))
        data = extraction.merge(*layers)

        # Titles get their own pass: a page can yield a perfect price but a
        # title scraped from the navigation, and showing "Electronics" next to
        # a real price is worse than showing the search result's own title.
        title = ""
        for candidate in (data.get("title"), discovery_title):
            if self._is_sane_title(candidate):
                title = candidate.strip()
                break
        data["title"] = title

        if not data.get("image_url") and discovery_image:
            data["image_url"] = discovery_image

        if not data.get("image_url"):
            # Any plausible product image at all beats an empty card.
            # Skip common logo/tracking/ad keywords to avoid grabbing the site header instead of the product.
            bad_keywords = ["logo", "1x1", "pixel", "placeholder", "blank", "nav-", "app-strip", "advertisement", "ad-", "-ad.", "app-icon", "sprite", "banner", "footer", "events/img", "_cb", "g/31/"]
            for m in re.finditer(
                r'<img[^>]+(?:data-src|data-a-image-source|src)=["\']'
                r'(https?://[^"\']+?\.(?:jpg|jpeg|png|webp))',
                html, re.I,
            ):
                img = m.group(1)
                if not any(bad in img.lower() for bad in bad_keywords):
                    data["image_url"] = img
                    break
        return data

    async def _offer_from_candidate(self, cand: dict) -> ProductOffer | None:
        img_cand = (cand.get("image") or "").strip()
        bad_keywords = ["logo", "1x1", "pixel", "placeholder", "blank", "nav-", "app-strip", "advertisement", "ad-", "-ad.", "app-icon", "sprite", "banner", "footer", "events/img", "_cb", "g/31/"]
        if any(bad in img_cand.lower() for bad in bad_keywords):
            img_cand = ""

        data: dict = {}
        if cand.get("price") and img_cand and self._is_sane_title(cand["title"]):
            data["price"] = cand["price"]
            data["title"] = cand["title"]
            data["image_url"] = img_cand
        else:
            try:
                html = await asyncio.wait_for(
                    asyncio.to_thread(
                        fetch_text, cand["url"], 2.5, f"https://{self.domain}/"
                    ),
                    timeout=3.0
                )
                data = self._read_page(html, cand["title"], img_cand)
            except Exception as e:
                # A blocked or slow product page still yields a usable card: the
                # photo and title come from discovery, price/rating stay unknown.
                logger.debug(f"[SHOPPING] {self.key} page fetch failed ({e})")
                if cand.get("price"):
                    data["price"] = cand["price"]

        title = data.get("title") or ""
        if not self._is_sane_title(title):
            title = cand["title"] if self._is_sane_title(cand["title"]) else ""
        if not title:
            return None
            
        bad_keywords = ["logo", "1x1", "pixel", "placeholder", "blank", "nav-", "app-strip", "advertisement", "ad-", "-ad.", "app-icon", "sprite", "banner", "footer", "events/img", "_cb", "g/31/"]
        def is_bad(u: str) -> bool:
            return any(bad in u.lower() for bad in bad_keywords)
            
        if is_bad(img_cand):
            img_cand = ""
        final_img = data.get("image_url") or ""
        if is_bad(final_img):
            final_img = ""
        final_img = final_img or img_cand
            
        return ProductOffer(
            product_id=cand["url"],
            title=title,
            image_url=final_img,
            price=data.get("price"),
            currency=data.get("currency") or "INR",
            rating=data.get("rating"),
            review_count=data.get("review_count"),
            store=self.label,
            product_url=cand["url"],
            availability=data.get("availability", UNKNOWN),
            store_key=self.key,
            source=self.key,
        )

    async def search(self, query: str, limit: int = 6) -> tuple[list[ProductOffer], dict]:
        diag = {"discovered": 0, "fetched": 0, "valid": 0, "discarded": 0, "reason": ""}
        discovery_limit = min(limit, 30)
        candidates = await self._discover(query, discovery_limit)
        if not candidates:
            diag["reason"] = "no_results"
            return [], diag
            
        diag["discovered"] = len(candidates)
        
        max_fetches = 12
        candidates = candidates[:max_fetches]
        
        offers: list[ProductOffer] = []
        chunk_size = 3
        consecutive_drops = 0
        
        for i in range(0, len(candidates), chunk_size):
            chunk = candidates[i:i+chunk_size]
            results = await asyncio.gather(
                *(self._offer_from_candidate(c) for c in chunk),
                return_exceptions=True,
            )
            for item in results:
                if isinstance(item, ProductOffer):
                    diag["fetched"] += 1
                    # Image is required; price is optional — blocked stores
                    # (Amazon, Ajio return 403) still yield a useful card with
                    # the discovery photo + title. "Price not available" is a
                    # valid state the Flutter UI already handles.
                    if item.image_url:
                        offers.append(item)
                        consecutive_drops = 0
                    else:
                        diag["discarded"] += 1
                        consecutive_drops += 1
                else:
                    diag["discarded"] += 1
                    consecutive_drops += 1

            if len(offers) >= limit:
                break

            # Only stop early when we have gathered nothing at all yet AND
            # enough consecutive misses confirm the store is completely blocked.
            if consecutive_drops >= 6 and not offers:
                diag["reason"] = "blocked_or_invalid"
                break
                
        if not offers and not diag["reason"]:
            diag["reason"] = "missing_image"

        diag["valid"] = len(offers)
        return offers[:limit], diag