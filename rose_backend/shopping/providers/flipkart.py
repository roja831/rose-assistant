"""Flipkart provider.

WHAT THE LIVE PAGE ACTUALLY CONTAINS (verified)
-----------------------------------------------
Flipkart publishes a complete schema.org JSON-LD `Product` on every product
page:

    {"@type": "Product",
     "name": "Tide Plus Detergent Powder (Jasmine & Rose)",
     "brand": {"name": "Tide"},
     "aggregateRating": {"ratingValue": 4.4, "reviewCount": 630,
                         "ratingCount": 15667},
     "offers": {"price": 588, "priceCurrency": "INR",
                "availability": "https://schema.org/InStock"}}

so the generic readers already get everything, with no store-specific code.

EARLIER BUG, AND WHY THERE IS NO LOOSE REGEX HERE
-------------------------------------------------
This provider used to mine the page with broad patterns like
``"title": "..."`` and ``"average": 4.2``. On a 1.3 MB Flipkart page those
matched the *navigation* configuration - which is how a card for Tide washing
powder ended up titled "Electronics" with a 1.0 rating and an unrelated price.
Broad field names are simply not safe on these pages, and a confidently wrong
price is worse than no price, so the only thing kept here is the one signal the
generic readers cannot give us: availability wording.

Flipkart also serves its "all of India is here" rate-limit page under load. That
page carries no JSON-LD at all, which degrades cleanly to "photo + title + link,
price unknown" instead of a fabricated number.
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider

# Only unambiguous availability wording: no prices, no ratings, no titles.
_OUT_OF_STOCK_RE = re.compile(
    r'"availability"\s*:\s*"?[^",]*(?:outofstock|out_of_stock)'
    r'|currently out of stock|sold out',
    re.I,
)
_IN_STOCK_RE = re.compile(r'"availability"\s*:\s*"?[^",]*instock|in stock', re.I)


class FlipkartProvider(SiteSearchProvider):
    key = "flipkart"
    label = "Flipkart"
    domain = "flipkart.com"
    # Flipkart product ids always start with `itm`; search and category pages
    # have no single price and are excluded before we spend a request on them.
    url_pattern = re.compile(r"flipkart\.com/[^/]*/p/itm")

    def store_readers(self, html: str) -> list[dict]:
        out: dict = {}
        if _OUT_OF_STOCK_RE.search(html):
            out["availability"] = "out_of_stock"
        elif _IN_STOCK_RE.search(html):
            out["availability"] = "in_stock"
        return [out] if out else []
