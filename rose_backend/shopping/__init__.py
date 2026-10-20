"""ROSE Shopping - multi-store product search.

One internal product format, many pluggable providers
-----------------------------------------------------
Every provider (Amazon, Flipkart, Myntra, ... and a SearXNG discovery
fallback) returns ``ProductOffer`` objects in the *same* shape, so the Flutter
client never has to know where a product came from:

    Flutter  ->  /api/shopping/search  ->  ShoppingService
                                            ├── AmazonProvider
                                            ├── FlipkartProvider
                                            ├── MyntraProvider
                                            ├── ...              (pluggable)
                                            └── SearXNGProvider  (fallback)
                                                   ↓
                                        normalize → dedupe → group → rank
                                                   ↓
                                          normalized JSON

Providers are registered in ``shopping.providers.__init__``; a provider that
cannot reach its site (blocked, rate-limited, no credentials) simply returns an
empty list and never breaks the module - that is the whole point of keeping them
pluggable.

Credentials (`ROSE_AMAZON_*`, future `ROSE_FLIPKART_*`, ...) are read on the
backend only and are never shipped to the app.
"""
from shopping.models import ProductOffer, SearchFilters
from shopping.service import ShoppingService, get_shopping_service

__all__ = [
    "ProductOffer",
    "SearchFilters",
    "ShoppingService",
    "get_shopping_service",
]
