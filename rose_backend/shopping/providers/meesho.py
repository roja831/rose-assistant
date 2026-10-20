"""Meesho provider.

Meesho product pages are `/<slug>/p/<code>`. Meesho answers HTTP 403 to
non-browser clients, so in practice this provider usually contributes the
photo, title and link from discovery while the price stays unknown - and the
service treats a missing price as "unknown", never as zero.
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider


class MeeshoProvider(SiteSearchProvider):
    key = "meesho"
    label = "Meesho"
    domain = "meesho.com"
    url_pattern = re.compile(r"meesho\.com/[a-z0-9-]+/p/")

    # Meesho publishes no JSON-LD and blocks scraping, so the generic readers
    # are all that is worth running.
