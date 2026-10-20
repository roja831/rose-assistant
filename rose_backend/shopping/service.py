"""The Shopping service: fan out to providers, then normalize and rank.

Flow, exactly as the page needs it:

    providers (concurrent, each with its own timeout)
        -> hydrate (clean fields + parse comparison identity)
        -> dedupe (one row per store page, best data wins)
        -> filter (store / price range / rating / availability)
        -> fallback to the generic web provider if nothing matched
        -> score + sort (plain arithmetic, never an LLM)
        -> build comparison groups (same product across stores)

A provider failing is a normal outcome, not an error: the service simply gets an
empty list back from it and carries on with the rest.
"""
from __future__ import annotations

import asyncio
import re
import time

from loguru import logger

from shopping.models import IN_STOCK, OUT_OF_STOCK, ProductOffer, SearchFilters
from shopping.normalizer import dedupe_offers, hydrate_offer
from shopping.providers import get_discovery_providers, providers_for
from shopping.ranking import (
    SORT_LABELS,
    build_comparison_groups,
    score_offers,
    sort_offers,
)

#: Comparison groups are a bonus panel, not the main list.
_MAX_GROUPS = 6

_SEARCH_CACHE: dict[str, tuple[float, list[ProductOffer]]] = {}

# Words too generic to prove a result is about what was asked for.
_QUERY_STOPWORDS = {
    "the", "a", "an", "for", "with", "and", "of", "in", "on", "to", "at", "by",
    "buy", "online", "best", "price", "prices", "new", "india", "indian",
    "under", "below", "cheap", "cheapest", "offer", "offers", "deal", "deals",
    "show", "me", "find", "get", "some", "any", "good", "top", "from", "near",
}


_SYNONYMS = {
    "shoe": {"shoes", "sneaker", "sneakers", "heel", "heels", "sandal", "sandals", "boot", "boots", "loafer", "loafers", "footwear"},
    "shoes": {"shoes", "sneaker", "sneakers", "heel", "heels", "sandal", "sandals", "boot", "boots", "loafer", "loafers", "footwear"},
    "tv": {"tv", "television", "smarttv"},
    "television": {"tv", "television", "smarttv"},
    "phone": {"phone", "smartphone", "mobile"},
    "mobile": {"phone", "smartphone", "mobile"},
    "laptop": {"laptop", "notebook", "macbook"},
    "bedsheet": {"bedsheet", "sheet", "sheets", "bedcover"},
}

def _query_tokens(query: str) -> list[str]:
    raw_tokens = [
        t for t in re.findall(r"[a-z0-9]+", query.lower())
        if len(t) >= 3 and t not in _QUERY_STOPWORDS
    ]
    expanded = set(raw_tokens)
    for t in raw_tokens:
        if t in _SYNONYMS:
            expanded.update(_SYNONYMS[t])
    return list(expanded)


def _is_relevant(title: str, identity: dict, tokens: list[str]) -> bool:
    """True when the offer plausibly matches what was searched for.

    Stores return *something* for every query: asking Meesho for washing powder
    happily yields a dining-table placemat, which is what made the page look
    broken. A token match against the title or the parsed brand/model is enough
    to keep a row, with prefix matching both ways so "washing" accepts "wash"
    and "dresses" accepts "dress".
    """
    if not tokens:
        return True
    haystack = " ".join([
        title or "",
        identity.get("brand") or "",
        identity.get("model") or "",
        identity.get("category") or "",
    ]).lower()
    words = re.findall(r"[a-z0-9]+", haystack)
    for token in tokens:
        for word in words:
            if len(word) >= 3 and (word.startswith(token) or token.startswith(word)):
                return True
    return False


class ShoppingService:
    async def search(self, filters: SearchFilters) -> dict:
        """Run one shopping search and return the normalized payload."""
        start_time = time.time()
        stores = filters.stores
        logger.info(
            f"[SHOPPING] query={filters.query!r} stores={stores or 'all'} "
            f"sort={filters.sort}"
        )
        providers = providers_for(stores)

        # Let each provider fetch up to the requested limit so we have enough after validation
        offers = await self._collect(providers, filters.query, limit=filters.limit)
        used_fallback = False

        # Relevance gate. Stores always return *something*, so without this a
        # "washing powder" search shows a dining-table placemat from the one
        # store that has no washing powder. Only applied when it leaves rows
        # behind, so an unusual query can never blank the page.
        tokens = _query_tokens(filters.query)
        relevant = []
        for o in offers:
            if _is_relevant(o.title, o.identity, tokens):
                relevant.append(o)
            else:
                logger.debug(f"[SHOPPING] relevance gate dropped: {o.title}")
                
        if relevant and len(relevant) < len(offers):
            logger.debug(
                f"[SHOPPING] relevance gate dropped "
                f"{len(offers) - len(relevant)}/{len(offers)} off-topic rows"
            )
        if relevant:
            offers = relevant

        offers = self._apply_filters(offers, filters)

        # Web discovery is the LAST resort, reached only when every store gave
        # us nothing usable - a niche query no listed store sells. It is never
        # run alongside the stores: a plain web result carries no trustworthy
        # price, and it would add a second round-trip to a page that already
        # waits on eight stores. Results are tagged `source="searxng"` and
        # `used_web_fallback` tells the app they are discovery rows.
        if not offers:
            discovered = await self._collect(
                get_discovery_providers(), filters.query, limit=filters.limit
            )
            # The user's own price/rating limits still apply to discovery rows;
            # unknown values are kept, exactly as they are for store rows.
            offers = self._apply_filters(discovered, filters)
            used_fallback = bool(offers)
            if used_fallback:
                logger.info(
                    f"[SHOPPING] stores empty; web discovery returned "
                    f"{len(offers)} rows"
                )

        score_offers(offers)

        groups = build_comparison_groups(offers)
        rows = sort_offers(offers, filters.sort)[: filters.limit]

        if not rows:
            logger.info("[SHOPPING] no valid store products")

        duration_ms = int((time.time() - start_time) * 1000)

        logger.info(
            f"[SHOPPING] COMPLETE\n"
            f"request_id={filters.request_id or 'none'}\n"
            f'query="{filters.query}"\n'
            f"providers_attempted={len(providers)}\n"
            f"valid_products={len(rows)}\n"
            f"fallback_products={len(rows) if used_fallback else 0}\n"
            f"duration_ms={duration_ms}"
        )

        return {
            "query": filters.query,
            "count": len(rows),
            "total_found": len(offers),
            "currency": "INR",
            "sort": filters.sort,
            "sort_label": SORT_LABELS.get(filters.sort, "Recommended"),
            "used_web_fallback": used_fallback,
            "stores_searched": [p.key for p in providers],
            "stores_with_results": sorted({o.store_key for o in rows if o.store_key}),
            "filters": {
                "stores": stores,
                "min_price": filters.min_price,
                "max_price": filters.max_price,
                "min_rating": filters.min_rating,
                "in_stock_only": filters.in_stock_only,
            },
            "results": [o.to_dict() for o in rows],
            "comparisons": groups[:_MAX_GROUPS],
        }

    async def _collect(
        self, providers, query: str, limit: int = 6
    ) -> list[ProductOffer]:
        """Query every provider concurrently and hydrate what comes back."""
        if not providers:
            return []
            
        cache_key = f"{query.lower()}:{limit}:{','.join(p.key for p in providers)}"
        if cache_key in _SEARCH_CACHE:
            ts, cached_offers = _SEARCH_CACHE[cache_key]
            if time.time() - ts < 300:  # 5 minutes TTL
                return list(cached_offers)

        batches = await asyncio.gather(
            *(p.safe_search(query, limit) for p in providers),
            return_exceptions=True,
        )
        
        offers: list[ProductOffer] = []
        diags = []
        for provider, batch in zip(providers, batches):
            if isinstance(batch, BaseException):
                logger.warning(f"[SHOPPING] provider {provider.key} raised: {batch}")
                diags.append({"provider": provider.key, "status": "error", "reason": "exception", "valid": 0})
                continue
            # The documented provider shape is `(offers, diag)`, but a provider
            # is third-party-shaped code: one that hands back a bare list, a
            # single offer, or a 1-tuple must not take the whole page down with
            # an unpacking error. Anything that is not a 2-tuple is read as the
            # offers themselves, with an empty diagnostic.
            if isinstance(batch, tuple) and len(batch) == 2:
                prov_offers, diag = batch
            else:
                prov_offers, diag = batch, {}

            if isinstance(prov_offers, ProductOffer):
                prov_offers = [prov_offers]
            prov_offers = list(prov_offers or [])

            if not isinstance(diag, dict):
                diag = {}
            diag.setdefault("provider", provider.key)
            diag.setdefault("valid", len(prov_offers))
            offers.extend(prov_offers)
            diags.append(diag)

        hydrated: list[ProductOffer] = []
        for offer in offers:
            try:
                hydrated.append(hydrate_offer(offer))
            except Exception as e:
                logger.debug(f"[SHOPPING] dropping malformed offer: {e}")
        out = dedupe_offers(hydrated)
        
        logger.info("[SHOPPING] provider phase complete")
        total_discovered = sum(d.get("discovered", 0) for d in diags)
        total_fetched = sum(d.get("fetched", 0) for d in diags)
        total_discarded = sum(d.get("discarded", 0) for d in diags)
        logger.info(f"[SHOPPING] discovered={total_discovered} fetched={total_fetched} valid={len(out)} discarded={total_discarded}")
        for d in diags:
            if d.get("status") in ("disabled", "timeout", "error"):
                logger.info(f" - {d['provider']}: {d.get('status')} ({d.get('reason', '')})")
            else:
                logger.info(f" - {d['provider']}: discovered={d.get('discovered',0)} valid={d.get('valid',0)} reason={d.get('reason','')}")

        _SEARCH_CACHE[cache_key] = (time.time(), list(out))
        return out

    @staticmethod
    def _apply_filters(
        offers: list[ProductOffer], filters: SearchFilters
    ) -> list[ProductOffer]:
        """User-facing filters.

        A row is kept when it does not *contradict* a filter: an offer with no
        published price is never dropped by a price range, because "unknown" is
        not "too expensive".
        """
        out: list[ProductOffer] = []
        for offer in offers:
            # A row is never dropped for MISSING data - only for contradicting
            # a filter. Meesho and AJIO routinely publish no price at all, and
            # many stores lazy-load images, so treating "unknown" as "fails the
            # filter" emptied the page for exactly those stores. Rows missing a
            # price or rating simply score lower in `score_offers`, which keeps
            # the complete cards on top without ever blanking the list.
            if offer.image_url:
                # A row that DOES have an image still gets dropped when that
                # image is a logo/placeholder/ad pixel rather than a product
                # photo, because such a card renders as broken.
                img_lower = offer.image_url.lower()
                if any(bad in img_lower for bad in ["logo", "1x1", "pixel", "placeholder", "blank", "nav-logo", "advertisement", "ad-", "-ad.", "app-icon"]):
                    continue

            if filters.min_price is not None and offer.has_price:
                if offer.price < filters.min_price:
                    continue
            if filters.max_price is not None and offer.has_price:
                if offer.price > filters.max_price:
                    continue
            if filters.min_rating is not None and offer.has_rating:
                if offer.rating < filters.min_rating:
                    continue
            if filters.in_stock_only:
                if offer.availability == OUT_OF_STOCK:
                    continue
                if offer.availability != IN_STOCK:
                    # Unknown availability: kept, since most stores never say.
                    pass
            out.append(offer)
        return out


_service: ShoppingService | None = None


def get_shopping_service() -> ShoppingService:
    """Process-wide service instance (providers are stateless)."""
    global _service
    if _service is None:
        _service = ShoppingService()
    return _service
