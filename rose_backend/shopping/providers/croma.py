"""Croma provider.

Croma product pages are `/<slug>/p/<id>`. Croma blocks non-browser clients with
HTTP 403, so this provider typically contributes the photo, title and link only.
Kept in the registry because it is the right provider for appliances and
electronics queries, and it starts contributing prices automatically if a
`ROSE_CROMA_*` credentialed feed is ever added.
"""
from __future__ import annotations

import re

from shopping.providers.site_search import SiteSearchProvider


class CromaProvider(SiteSearchProvider):
    key = "croma"
    label = "Croma"
    domain = "croma.com"
    url_pattern = re.compile(r"croma\.com/[^/]+/p/\d+")
