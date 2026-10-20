"""Generic page-mining helpers shared by every store provider.

Stores publish their price and rating in wildly different ways, so extraction is
attempted in order of reliability and the first hit wins per field:

    1. schema.org JSON-LD ``Product``   - structured, unambiguous, author intent
    2. ``og:`` / ``product:`` meta tags - semi-structured, widely present
    3. a guarded rupee-amount regex     - last resort, sanity-checked by range

Every reader returns a plain dict that may be partially filled; a store that
publishes only a price still yields a usable offer.
"""
from __future__ import annotations

import json
import re

# A "price" outside this band on an Indian shopping page is a parsing accident
# (a delivery fee, a warranty year, an EMI tenure) rather than a product price.
MIN_SANE_PRICE = 20
MAX_SANE_PRICE = 5_000_000

_RUPEE_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*([\d][\d,]*(?:\.\d{1,2})?)", re.I)
# Rating/review patterns are deliberately NARROW. Flipkart pages carry a star
# histogram with `"ratingValue": 1, 2, 3, 4, 5` and "1/5" labels, so a loose
# pattern reports a 1.0 rating for a 4.4-star product. The same page yielded a
# review count of "0026" out of a timestamp. A confidently wrong rating is worse
# than no rating, so only an explicit "4.3 out of 5 stars" counts here.
_RATING_OUT_OF_5_RE = re.compile(
    r"([0-5](?:\.\d)?)\s*(?:out of|/)\s*5\s*(?:stars?|rating)", re.I
)


def to_float(value) -> float | None:
    """Coerce '1,299.00' / '₹1,299' / 1299 / '4.3 out of 5' to a float."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(",", "").replace("₹", "").strip()
    m = re.search(r"\d+(?:\.\d+)?", text)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def to_int(value) -> int | None:
    num = to_float(value)
    return int(num) if num is not None else None


def sane_price(value) -> float | None:
    price = to_float(value)
    if price is None or not (MIN_SANE_PRICE <= price <= MAX_SANE_PRICE):
        return None
    return price


def sane_rating(value) -> float | None:
    rating = to_float(value)
    if rating is None or not (0 < rating <= 5):
        return None
    return round(rating, 1)


def from_json_ld(html: str) -> dict:
    """Pull a schema.org `Product` out of the page's JSON-LD blocks."""
    out: dict = {}
    product = None
    for block in re.finditer(
        r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I
    ):
        raw = block.group(1).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            # Some stores emit slightly broken JSON-LD (trailing commas); a
            # tolerant retry beats discarding an otherwise good product block.
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw))
            except Exception:
                continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue
            types = node.get("@type")
            types = types if isinstance(types, list) else [types]
            if any(str(t).lower() == "product" for t in types if t):
                product = node
                break
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        if product:
            break
    if not product:
        return out

    offers = product.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict):
        offers = {}
    price = sane_price(
        offers.get("price") or offers.get("lowPrice") or offers.get("highPrice")
    )
    if price is not None:
        out["price"] = price
    currency = offers.get("priceCurrency")
    if isinstance(currency, str) and currency.strip():
        out["currency"] = currency.strip().upper()

    availability = str(offers.get("availability") or "")
    if availability:
        out["availability"] = (
            "in_stock" if "InStock" in availability
            else "out_of_stock" if "OutOfStock" in availability
            else "unknown"
        )

    rating = product.get("aggregateRating")
    if isinstance(rating, list):
        rating = rating[0] if rating else {}
    if isinstance(rating, dict):
        value = sane_rating(rating.get("ratingValue"))
        if value is not None:
            out["rating"] = value
        count = to_int(rating.get("ratingCount") or rating.get("reviewCount"))
        if count is not None:
            out["review_count"] = count

    image = product.get("image")
    if isinstance(image, list):
        image = image[0] if image else ""
    if isinstance(image, dict):
        image = image.get("url", "")
    if isinstance(image, str) and image:
        out["image_url"] = image

    name = product.get("name")
    if isinstance(name, str) and name.strip():
        out["title"] = name.strip()
    out["_source"] = "jsonld"
    return out


def _meta(html: str, *names: str) -> str:
    for name in names:
        m = re.search(
            r'<meta[^>]+(?:property|name|itemprop)=["\']%s["\'][^>]*content=["\']'
            r'([^"\']*)' % re.escape(name), html, re.I,
        )
        if not m:
            m = re.search(
                r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name|itemprop)'
                r'=["\']%s["\']' % re.escape(name), html, re.I,
            )
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ""


def from_meta(html: str) -> dict:
    """`og:` / `product:` meta tags - the second-choice source."""
    out: dict = {}
    price = sane_price(
        _meta(html, "product:price:amount", "og:price:amount",
              "product:sale_price:amount", "twitter:data1")
    )
    if price is not None:
        out["price"] = price
    rating = sane_rating(_meta(html, "og:rating:value", "product:rating:value"))
    if rating is not None:
        out["rating"] = rating
    count = to_int(_meta(html, "product:rating:count", "og:rating:count"))
    if count is not None:
        out["review_count"] = count
    image = _meta(html, "og:image:secure_url", "og:image", "twitter:image")
    if image:
        out["image_url"] = image
    title = _meta(html, "og:title", "twitter:title")
    if title:
        out["title"] = title
    if out:
        out["_source"] = "meta"
    return out


def from_regex(html: str) -> dict:
    """Guarded last resort: a rupee-anchored price, and only an explicit rating.

    Kept deliberately thin. A currency marker (₹ / Rs / INR) is a real signal
    that a number is a price, so that is safe to use. Ratings and review counts
    are NOT mined here: without structure they match star histograms and
    timestamps, and reporting a wrong rating is worse than reporting none. The
    JSON-LD, meta and store-specific readers are the sources for those.
    """
    out: dict = {}
    for m in _RUPEE_RE.finditer(html):
        price = sane_price(m.group(1))
        if price is not None:
            out["price"] = price
            break
    m = _RATING_OUT_OF_5_RE.search(html)
    if m:
        rating = sane_rating(m.group(1))
        if rating is not None:
            out["rating"] = rating
    if out:
        out["_source"] = "regex"
    return out


def merge(*layers: dict) -> dict:
    """First non-empty value wins, in the order the layers were given."""
    result: dict = {}
    for layer in layers:
        for key, value in layer.items():
            if value in (None, ""):
                continue
            if result.get(key) not in (None, ""):
                continue
            result[key] = value
    return result

