"""JioMart provider.

JioMart product pages look like `jiomart.com/p/<category>/<slug>/<id>`.
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider


class JioMartProvider(SiteSearchProvider):
    key = "jiomart"
    label = "JioMart"
    domain = "jiomart.com"
    # Matches URLs like: https://www.jiomart.com/p/groceries/surf-excel-matic-top-load-liquid-detergent-3-2-l/590393284
    url_pattern = re.compile(r"jiomart\.com/p/.+")
