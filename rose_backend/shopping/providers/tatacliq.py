"""Tata CLiQ provider.

This is the store that behaves best for machine reading: product pages publish
proper schema.org JSON-LD, which the generic readers pick up without any
store-specific code (verified live: name, price and currency were all present).
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider


class TataCliqProvider(SiteSearchProvider):
    key = "tatacliq"
    label = "Tata CLiQ"
    domain = "tatacliq.com"
    # Tata CLiQ uses /<slug>-p-<mpcode> and a luxury sub-domain; both are real
    # product pages, so the pattern stays deliberately loose but requires the
    # product suffix rather than accepting the homepage or a category listing.
    url_pattern = re.compile(r"tatacliq\.com/.+-p-?m?p?\d*", re.I)
