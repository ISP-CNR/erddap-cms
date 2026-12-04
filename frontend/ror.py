"""
ROR (Research Organization Registry, ror.org) identifiers of the
institutions written in a dataset.

The edit page saves an institution as its ROR display name only (see
common.js, initInstituteSelect), so the ISO export finds the identifier
again by name with ROR's affiliation matching: a name ROR matches with
certainty ("chosen") gets its https://ror.org/... link; anything else
(a name written by hand, ROR unreachable) stays plain text, as before.

The link is written as gmd:organisationName/gmx:Anchor (ISO19139
link_organisations), the form MET Norway's iso-to-mmd.xsl reads for SIOS.
"""
import logging
import time

import requests

logger = logging.getLogger(__name__)

API = "https://api.ror.org/v2/organizations"
_TTL = 7 * 24 * 3600          # a found identifier: one week
_TTL_MISS = 3600              # no match or ROR unreachable: retry after an hour
_cache = {}                   # name -> (expires, url or None)


def _match(name, get, timeout):
    response = get(API, params={"affiliation": name}, timeout=timeout)
    if response.status_code != 200:
        logger.info("ROR %r: api.ror.org answered %s", name, response.status_code)
        return None
    for item in (response.json() or {}).get("items") or []:
        if item.get("chosen"):
            url = (item.get("organization") or {}).get("id")
            if isinstance(url, str) and url.startswith("https://ror.org/"):
                return url
    return None


def lookup(name, get=requests.get, timeout=5, now=time.time):
    """The https://ror.org/... identifier of an institution name, or None."""
    if not isinstance(name, str) or not name.strip():
        return None
    key = " ".join(name.split())
    cached = _cache.get(key)
    if cached and cached[0] > now():
        return cached[1]
    try:
        url = _match(key, get, timeout)
    except (requests.RequestException, ValueError) as e:
        logger.info("ROR %r: no answer from api.ror.org (%s)", key, e)
        url = None
    _cache[key] = (now() + (_TTL if url else _TTL_MISS), url)
    return url
