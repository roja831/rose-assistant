"""AJIO provider.

AJIO product pages are `/<slug>/p/<id>` and embed a preloaded state blob with
the offer price and average rating. AJIO is also courteous enough to publish
JSON-LD on many pages, so the generic readers usually fill the gaps.
"""
from __future__ import annotations

import re

from shopping.providers import extraction
from shopping.providers.site_search import SiteSearchProvider

# Only AJIO-specific keys, for the same reason as Flipkart/Myntra: bare
# `"price"` / `"rating"` / `"name"` match unrelated blobs on a big page and
# produce confidently wrong cards. AJIO also publishes JSON-LD on many pages,
# which the generic readers pick up first anyway.
_PRICE_RE = re.compile(
    r'"(?:offerPrice|finalPrice)"\s*:\s*\{?[^{}]{0,40}?"value"\s*:\s*([\d.]+)'
)
_RATING_RE = re.compile(r'"averageRating"\s*:\s*([0-5](?:\.\d)?)')
_RATING_COUNT_RE = re.compile(
    r'"(?:ratingCount|totalReviews|reviewCount)"\s*:\s*(\d+)'
)
_TITLE_RE = re.compile(r'"productName"\s*:\s*"([^"]{6,200})"')
_IMAGE_RE = re.compile(
    r'"(?:url|imageUrl)"\s*:\s*"(https?://assets\.ajio\.com[^"]+)"'
)


class AjioProvider(SiteSearchProvider):
    key = "ajio"
    label = "AJIO"
    domain = "ajio.com"
    url_pattern = re.compile(r"ajio\.com/.+/p/")

    def store_readers(self, html: str) -> list[dict]:
        out: dict = {}
        m = _PRICE_RE.search(html)
        if m:
            price = extraction.sane_price(next(g for g in m.groups() if g))
            if price is not None:
                out["price"] = price
        m = _RATING_RE.search(html)
        if m:
            rating = extraction.sane_rating(m.group(1))
            if rating is not None:
                out["rating"] = rating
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
