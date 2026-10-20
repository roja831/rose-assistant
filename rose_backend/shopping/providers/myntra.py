"""Myntra provider.

Myntra product pages are `/buy` URLs and carry a `window.__myx` state blob with
the selling price and rating counts. There is usually no JSON-LD, so the store
reader below is the primary source and the generic readers back it up.
"""
from __future__ import annotations

import re

from shopping.providers import extraction
from shopping.providers.site_search import SiteSearchProvider

# Only Myntra-specific keys. Bare field names like `"price"` or `"rating"` are
# NOT used: on a large store page they match unrelated config blobs, which is
# exactly how a Flipkart card previously ended up titled "Electronics" with a
# 1.0 rating. A missing rating is honest; a wrong one is not.
_PRICE_RE = re.compile(
    r'"discountedPrice"\s*:\s*(\d+)|"sellingPrice"\s*:\s*(\d+)'
)
_RATING_COUNT_RE = re.compile(r'"ratingCount"\s*:\s*(\d+)')
_TITLE_RE = re.compile(r'"productName"\s*:\s*"([^"]{6,200})"')
_IMAGE_RE = re.compile(
    r'"(?:imageURL|imageUrl|src)"\s*:\s*"(https?://assets\.myntassets[^"]+)"'
)


class MyntraProvider(SiteSearchProvider):
    key = "myntra"
    label = "Myntra"
    domain = "myntra.com"
    url_pattern = re.compile(r"myntra\.com/.+/\d+/buy")

    def store_readers(self, html: str) -> list[dict]:
        out: dict = {}
        m = _PRICE_RE.search(html)
        if m:
            price = extraction.sane_price(next(g for g in m.groups() if g))
            if price is not None:
                out["price"] = price
        m = _RATING_COUNT_RE.search(html)
        if m:
            count = extraction.to_int(m.group(1))
            if count is not None:
                out["review_count"] = count
        m = _TITLE_RE.search(html)
        if m:
            out["title"] = m.group(1).strip()
        m = _IMAGE_RE.search(html)
        if m:
            out["image_url"] = m.group(1)
        return [out] if out else []
