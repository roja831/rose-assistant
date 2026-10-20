"""Provider registry.

`PROVIDERS` is the single place that decides which stores ROSE searches. Add a
module, import it here, and the Shopping page gains that store - the service,
normalizer, ranking and the Flutter app need no changes.

If a provider's official API or feed is not available for your account, leave it
out (or let it return [] at runtime); the module keeps working with the rest.
Credentials belong on the backend only, read from the environment
(`ROSE_AMAZON_*`, future `ROSE_FLIPKART_*`, ...) - never shipped to the app.
"""
from __future__ import annotations

from loguru import logger

from shopping.providers.base import ShoppingProvider
from shopping.providers.site_search import SiteSearchProvider

# Importing the store modules is what populates the list below.
from shopping.providers.amazon import AmazonProvider          # noqa: F401
from shopping.providers.flipkart import FlipkartProvider      # noqa: F401
from shopping.providers.myntra import MyntraProvider          # noqa: F401
from shopping.providers.ajio import AjioProvider              # noqa: F401
from shopping.providers.meesho import MeeshoProvider          # noqa: F401
from shopping.providers.nykaafashion import NykaaFashionProvider  # noqa: F401
from shopping.providers.croma import CromaProvider            # noqa: F401
from shopping.providers.tatacliq import TataCliqProvider      # noqa: F401
from shopping.providers.searxng import MerchantDiscoveryProvider # noqa: F401

#: Ordered store list. These are the chips the Shopping page filters on, so a
#: discovery source does NOT belong here - see DISCOVERY_PROVIDERS below.
PROVIDERS: list[ShoppingProvider] = [
    AmazonProvider(),
    FlipkartProvider(),
    MyntraProvider(),
    AjioProvider(),
    MeeshoProvider(),
    NykaaFashionProvider(),
    CromaProvider(),
    TataCliqProvider(),
]


#: Generic web search, used ONLY as a last resort when every store above
#: returned nothing usable. It is deliberately not part of PROVIDERS: a plain
#: web result has no trustworthy price, and querying SearXNG on every search
#: would add a second network round-trip to a page that already waits on eight
#: stores.
DISCOVERY_PROVIDERS: list[ShoppingProvider] = [
    MerchantDiscoveryProvider(),
]


def get_providers() -> list[ShoppingProvider]:
    return list(PROVIDERS)


def get_discovery_providers() -> list[ShoppingProvider]:
    """Enabled fallback sources - `[]` unless SearXNG is configured."""
    return [p for p in DISCOVERY_PROVIDERS if p.enabled]

def available_stores() -> list[dict]:
    """The store chips the Shopping page shows, including disabled stores."""
    return [
        {"key": p.key, "label": p.label, "domain": p.domain, "enabled": p.enabled}
        for p in PROVIDERS
    ]


def providers_for(store_keys: list[str]) -> list[ShoppingProvider]:
    """Filter the registry by the user's store selection (empty = all)."""
    if not store_keys:
        return get_providers()
    wanted = {k.lower() for k in store_keys}
    selected = [p for p in PROVIDERS if p.key in wanted]
    unknown = wanted - {p.key for p in selected}
    if unknown:
        logger.debug(f"[SHOPPING] ignoring unknown store keys: {sorted(unknown)}")
    return selected


__all__ = [
    "PROVIDERS",
    "DISCOVERY_PROVIDERS",
    "get_providers",
    "get_discovery_providers",
    "providers_for",
    "available_stores",
    "ShoppingProvider",
    "SiteSearchProvider",
]
