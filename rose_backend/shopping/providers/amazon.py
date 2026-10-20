"""Amazon India provider.

Verified against live product pages: an Amazon.in `/dp/<ASIN>` page exposes

    price    class="a-price-whole">65</span>      (or "priceAmount":65)
    rating   "4.3 out of 5 stars"
    reviews  "4456 ratings"
    image    "landingImageUrl":"..."

Amazon answers search/listing URLs with a bot wall, but genuine product detail
pages render fine, which is why discovery is scoped to `/dp/<ASIN>` shape before
we spend a request. Listing pages are never treated as products - that was the
original bug that made every card show the same generic banner.
"""
from __future__ import annotations

import re

from shopping.providers import extraction
from shopping.providers.site_search import SiteSearchProvider

_PRICE_CLASS_RE = re.compile(r'class="a-price-whole">\s*([\d,]+)')
_PRICE_JSON_RE = re.compile(r'"priceAmount"\s*:\s*([\d.]+)')
_RATING_RE = re.compile(r'([0-5](?:\.\d)?)\s+out of 5 stars')
_REVIEWS_RE = re.compile(r'([\d,]+)\s+ratings?')
_IMAGE_RE = re.compile(r'"landingImageUrl"\s*:\s*"([^"]+)"')
_TITLE_RE = re.compile(r'<span[^>]+id="productTitle"[^>]*>(.*?)</span>', re.S)
_AVAIL_RE = re.compile(r'id="availability".*?<span[^>]*>(.*?)</span>', re.S)


class AmazonProvider(SiteSearchProvider):
    key = "amazon"
    label = "Amazon"
    domain = "amazon.in"
    url_pattern = re.compile(r"amazon\.(?:in|com)/(?:[^/]+/)?dp/[A-Z0-9]{10}")

    def store_readers(self, html: str) -> list[dict]:
        out: dict = {}

        price = None
        m = _PRICE_CLASS_RE.search(html) or _PRICE_JSON_RE.search(html)
        if m:
            price = extraction.sane_price(m.group(1))
        if price is not None:
            out["price"] = price

        m = _RATING_RE.search(html)
        if m:
            rating = extraction.sane_rating(m.group(1))
            if rating is not None:
                out["rating"] = rating

        m = _REVIEWS_RE.search(html)
        if m:
            count = extraction.to_int(m.group(1))
            if count is not None:
                out["review_count"] = count

        m = _IMAGE_RE.search(html)
        if m:
            out["image_url"] = m.group(1)

        m = _TITLE_RE.search(html)
        if m:
            title = re.sub(r"<[^>]+>", " ", m.group(1)).strip()
            if title:
                out["title"] = title

        m = _AVAIL_RE.search(html)
        if m:
            text = re.sub(r"<[^>]+>", " ", m.group(1)).lower()
            if "unavailable" in text or "out of stock" in text:
                out["availability"] = "out_of_stock"
            elif "in stock" in text:
                out["availability"] = "in_stock"

        if out:
            out["_source"] = "amazon"
        return [out]
