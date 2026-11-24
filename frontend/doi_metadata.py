"""
What a DOI points to, asked to doi.org by content negotiation (CSL JSON):
works for DataCite (Zenodo, PANGAEA, IT-IOOS...) and Crossref (papers)
DOIs, with no account. Used by the ISO export to describe the DOI links and
to tell a dataset DOI (the data's own identifier) from a paper's.

Any failure (doi.org down, unknown DOI, timeout) gives None: the export then
writes the DOI as before, it never stops on this.
"""
import requests

from logger_config import logger

CSL_JSON = "application/vnd.citationstyles.csl+json"

# CSL types of a DOI that identifies the data themselves
DATA_TYPES = {"dataset", "software"}


def _text(value):
  if isinstance(value, list):
    value = value[0] if value else None
  if not isinstance(value, str):
    return None
  value = " ".join(value.split())
  return value or None


def _year(issued):
  try:
    return int(issued["date-parts"][0][0])
  except (KeyError, IndexError, TypeError, ValueError):
    return None


def parse_csl(data):
  """The parts of a CSL JSON record the export uses, or None."""
  if not isinstance(data, dict):
    return None
  title = _text(data.get("title"))
  if not title:
    return None
  kind = _text(data.get("type")) or ""
  return {
    "type": kind,
    "is_data": kind.lower() in DATA_TYPES,
    "title": title,
    "publisher": _text(data.get("publisher")),
    "container": _text(data.get("container-title")),
    "year": _year(data.get("issued")),
  }


def fetch(doi, timeout=8, get=requests.get):
  """parse_csl() of the DOI's record, or None when it can't be had."""
  try:
    response = get(f"https://doi.org/{doi}", headers={"Accept": CSL_JSON},
                   timeout=timeout, allow_redirects=True)
    if response.status_code != 200:
      logger.info("DOI %s: doi.org answered %s", doi, response.status_code)
      return None
    return parse_csl(response.json())
  except (requests.RequestException, ValueError) as e:
    logger.info("DOI %s: no metadata from doi.org (%s)", doi, e)
    return None


def link_description(meta):
  """'Title (Publisher, 2026)' for the DOI link; a paper gets its journal."""
  if not meta:
    return None
  where = meta.get("container") if not meta["is_data"] else None
  where = where or meta.get("publisher")
  details = ", ".join(str(x) for x in (where, meta.get("year")) if x)
  return f"{meta['title']} ({details})" if details else meta["title"]
