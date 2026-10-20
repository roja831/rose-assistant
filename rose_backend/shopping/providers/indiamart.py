"""IndiaMART provider.

IndiaMART product pages look like `indiamart.com/proddetail/<slug>-<id>.html`.
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider


class IndiaMARTProvider(SiteSearchProvider):
    key = "indiamart"
    label = "IndiaMART"
    domain = "indiamart.com"
    # Matches URLs like: https://www.indiamart.com/proddetail/tide-plus-jasmine-and-rose-washing-powder-26154546597.html
    url_pattern = re.compile(r"indiamart\.com/proddetail/.+")
