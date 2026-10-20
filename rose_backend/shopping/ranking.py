"""Sorting and comparison - deliberately plain code, never an LLM.

Sorting is arithmetic, so it is done here with `sort()` rather than being asked
of a language model. The one score ROSE computes (`recommendation_score`) is kept
transparent and is returned in the JSON alongside its inputs, so the Shopping
page can always explain *why* a row was ranked where it was:

    recommendation_score =
        0.50 * (rating / 5)
      + 0.30 * min(1, log10(1 + review_count) / log10(1 + 100_000))
      + 0.20 * (1 - price_position)          # cheapest in the result set wins

    price_position = (price - cheapest) / (dearest - cheapest)

Components that are missing (a store that published no rating, say) are dropped
and the remaining weights are re-normalised, so a row is never punished for
data its store simply does not publish.
"""
from __future__ import annotations

import math

from shopping.models import ProductOffer

_WEIGHT_RATING = 0.50
_WEIGHT_REVIEWS = 0.30
_WEIGHT_PRICE = 0.20

# Review counts are heavy-tailed (100 vs 100,000), so they are compared on a log
# scale and this is treated as "plenty of reviews".
_REVIEW_SATURATION = 100_000.0

VALID_SORTS = ("recommended", "price_low", "price_high", "rating", "reviews")

SORT_LABELS = {
    "recommended": "Recommended",
    "price_low": "Price: Low → High",
    "price_high": "Price: High → Low",
    "rating": "Rating: High → Low",
    "reviews": "Most Reviewed",
}


def score_offers(offers: list[ProductOffer]) -> None:
    """Fill in `recommendation_score` for every offer (in place)."""
    priced = [o.price for o in offers if o.has_price]
    if priced:
        cheapest, dearest = min(priced), max(priced)
        spread = dearest - cheapest
    else:
        cheapest, spread = 0.0, 0.0

    log_saturation = math.log10(1 + _REVIEW_SATURATION)
    for offer in offers:
        weighted = 0.0
        weight_used = 0.0

        if offer.has_rating:
            weighted += _WEIGHT_RATING * min(1.0, offer.rating / 5.0)
            weight_used += _WEIGHT_RATING

        if offer.review_count:
            ratio = math.log10(1 + offer.review_count) / log_saturation
            weighted += _WEIGHT_REVIEWS * min(1.0, ratio)
            weight_used += _WEIGHT_REVIEWS

        if offer.has_price and spread > 0:
            position = (offer.price - cheapest) / spread
            weighted += _WEIGHT_PRICE * (1.0 - min(1.0, max(0.0, position)))
            weight_used += _WEIGHT_PRICE
        elif offer.has_price and spread == 0:
            # Every priced row is the same price: the price component is a tie.
            weighted += _WEIGHT_PRICE * 0.5
            weight_used += _WEIGHT_PRICE

        offer.recommendation_score = (
            round(weighted / weight_used, 4) if weight_used else 0.0
        )


def sort_offers(offers: list[ProductOffer], sort: str) -> list[ProductOffer]:
    """Sort a copy of `offers`. Rows missing the sort key always go last."""
    rows = list(offers)
    sort = sort if sort in VALID_SORTS else "recommended"

    if sort == "price_low":
        rows.sort(key=lambda o: (o.price is None, o.price or 0.0))
    elif sort == "price_high":
        # Dearest first; unpriced rows last, not first.
        rows.sort(key=lambda o: (o.price is None, -(o.price or 0.0)))
    elif sort == "rating":
        rows.sort(key=lambda o: (o.rating is None, -(o.rating or 0.0)))
    elif sort == "reviews":
        rows.sort(key=lambda o: (not o.review_count, -(o.review_count or 0)))
    else:
        rows.sort(key=lambda o: -o.recommendation_score)
    return rows


def build_comparison_groups(
    offers: list[ProductOffer], min_stores: int = 2
) -> list[dict]:
    """Group the same product offered by different stores.

    Only groups that span at least `min_stores` distinct stores are returned -
    a "comparison" of one is just a product card.
    """
    buckets: dict[str, list[ProductOffer]] = {}
    for offer in offers:
        if offer.group_key:
            buckets.setdefault(offer.group_key, []).append(offer)

    groups: list[dict] = []
    for key, rows in buckets.items():
        by_store: dict[str, ProductOffer] = {}
        for row in rows:
            # One best row per store inside a comparison group.
            current = by_store.get(row.store_key)
            if current is None or row.recommendation_score > current.recommendation_score:
                by_store[row.store_key] = row
        members = list(by_store.values())
        if len(members) < min_stores:
            continue

        priced = [m for m in members if m.has_price]
        rated = [m for m in members if m.has_rating]
        cheapest = min(priced, key=lambda m: m.price) if priced else None
        best_rated = max(rated, key=lambda m: m.rating) if rated else None
        most_reviewed = (
            max(members, key=lambda m: m.review_count or 0)
            if any(m.review_count for m in members) else None
        )
        spread = (
            round(max(m.price for m in priced) - min(m.price for m in priced), 2)
            if len(priced) > 1 else 0.0
        )

        groups.append({
            "group_key": key,
            "title": _representative_title(members, rows[0].identity),
            "identity": {
                k: v for k, v in rows[0].identity.items() if k != "key" and v
            },
            "store_count": len(members),
            "price_spread": spread,
            "offers": [
                m.to_dict() for m in sorted(
                    members, key=lambda m: (m.price is None, m.price or 0.0)
                )
            ],
            "cheapest": cheapest.to_dict() if cheapest else None,
            "best_rated": best_rated.to_dict() if best_rated else None,
            "most_reviewed": most_reviewed.to_dict() if most_reviewed else None,
        })

    # The biggest saving first: that is the group worth looking at.
    groups.sort(key=lambda g: (-g["price_spread"], -g["store_count"]))
    return groups


def _representative_title(members: list[ProductOffer], identity: dict) -> str:
    """Shortest member title that still contains the brand+model being compared."""
    for needle in (identity.get("brand"), identity.get("model")):
        if not needle:
            continue
        candidates = [
            m.title for m in members if needle.lower() in m.title.lower()
        ]
        if candidates:
            return min(candidates, key=len)
    return min(members, key=lambda m: len(m.title)).title
