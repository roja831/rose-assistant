"""The one internal product shape every provider must return.

Flutter does not care whether an offer came from Amazon or Flipkart, so the
provider contract is deliberately narrow:

    product_id, title, image_url, price, currency, rating, review_count,
    store, product_url, availability

Anything provider-specific stays inside the provider.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


# Availability values, kept to a small closed set so the app can filter on them
# without having to understand each store's wording.
IN_STOCK = "in_stock"
OUT_OF_STOCK = "out_of_stock"
UNKNOWN = "unknown"


@dataclass
class ProductOffer:
    """A single product listing on a single store."""

    product_id: str
    title: str
    image_url: str
    price: float | None
    currency: str
    rating: float | None
    review_count: int | None
    store: str
    product_url: str
    availability: str = UNKNOWN

    # ── Internal bookkeeping (not part of the provider contract) ────────────
    # `store_key` is the stable machine name ("amazon"), `source` the provider
    # that produced the row ("amazon" / "searxng"), `identity` the parsed
    # comparison key, and `group_key` the key used to group equivalent offers
    # across stores.
    store_key: str = ""
    source: str = ""
    identity: dict[str, Any] = field(default_factory=dict)
    group_key: str = ""
    recommendation_score: float = 0.0

    # ── Derived helpers ────────────────────────────────────────────────────
    @property
    def has_price(self) -> bool:
        return self.price is not None and self.price > 0

    @property
    def has_rating(self) -> bool:
        return self.rating is not None and self.rating > 0

    def to_dict(self) -> dict[str, Any]:
        """Public JSON. Sorted-name stable so the app can rely on the keys."""
        return {
            "product_id": self.product_id,
            "title": self.title,
            "image_url": self.image_url,
            "price": self.price,
            "price_value": self.price,          # kept for older app builds
            "currency": self.currency,
            "rating": self.rating,
            "review_count": self.review_count,
            "store": self.store,
            "store_key": self.store_key,
            "product_url": self.product_url,
            "url": self.product_url,            # kept for older app builds
            "availability": self.availability,
            "recommendation_score": self.recommendation_score,
            # Backwards-compatible aliases the existing Flutter screen reads.
            "id": self.product_id,
            "name": self.title,
            "summary": self.identity.get("model", "") or "",
            "price_formatted": self.price_formatted(),
        }

    def price_formatted(self) -> str:
        """`₹2,299` - the form the shopping card prints."""
        if self.price is None:
            return ""
        symbol = "₹" if self.currency == "INR" else f"{self.currency} "
        whole = int(self.price) if float(self.price).is_integer() else self.price
        if isinstance(whole, int):
            return f"{symbol}{whole:,}"
        return f"{symbol}{whole:,.2f}"


#: The public `GET /api/v1/search` schema: `id` and `merchant_name` are the
#: renamed internal `product_id` and `store`.
def to_api_row(row: dict[str, Any]) -> dict[str, Any]:
    """Reshape an internal offer row into the documented v1 schema.

    The mapping is written out explicitly (rather than spreading the internal
    dict) so the external contract cannot silently drift when `to_dict()` grows
    an internal field - which it already has several times.
    """
    return {
        "id": row.get("product_id") or row.get("id") or "",
        "title": row.get("title") or "",
        "price": row.get("price"),
        "currency": row.get("currency") or "INR",
        "image_url": row.get("image_url") or "",
        "merchant_name": row.get("store") or "",
        "rating": row.get("rating"),
        "review_count": row.get("review_count"),
        "product_url": row.get("product_url") or "",
    }


@dataclass
class SearchFilters:
    """Everything the Shopping page's filter bar can ask for.

    Parsed from the query string by the router; kept here so the service and any
    provider can see the same, already-validated view of the request.
    """

    query: str
    stores: list[str] = field(default_factory=list)   # store_keys; empty = all
    sort: str = "recommended"
    min_price: float | None = None
    max_price: float | None = None
    min_rating: float | None = None
    in_stock_only: bool = False
    limit: int = 40
    request_id: str | None = None

    VALID_SORTS = (
        "recommended",
        "price_low",
        "price_high",
        "rating",
        "reviews",
    )

    def wants_store(self, store_key: str) -> bool:
        return not self.stores or store_key in self.stores
