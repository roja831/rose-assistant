"""Nykaa Fashion provider.

Product pages are `/<slug>/p/<id>`. Like Meesho, Nykaa answers HTTP 403 to
non-browser clients, so the card is usually built from the discovery photo and
title with the price left unknown.
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider


class NykaaFashionProvider(SiteSearchProvider):
    key = "nykaafashion"
    label = "Nykaa Fashion"
    domain = "nykaafashion.com"
    url_pattern = re.compile(r"nykaafashion\.com/.+/p/\d+")
