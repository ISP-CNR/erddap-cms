"""GCMD Science Keywords support.

The keyword list and the CF standard_name -> GCMD table come from the ERDDAP
installed in the same container, so the CMS offers exactly the keywords ERDDAP
knows. The ISO export then links each keyword to the GCMD thesaurus that the
GeoNetwork instance already has (external.theme.gcmd-sciencekeywords).
"""
import os
import re
from functools import lru_cache

import requests

from logger_config import logger

ERDDAP_UTIL_DIR = "/usr/local/tomcat/webapps/erddap/WEB-INF/classes/gov/noaa/pfel/erddap/util"
GCMD_KEYWORDS_FILE = os.path.join(ERDDAP_UTIL_DIR, "gcmdScienceKeywords.txt")
CF_TO_GCMD_FILE = os.path.join(ERDDAP_UTIL_DIR, "CfToGcmd.txt")

GCMD_VOCABULARY = "GCMD Science Keywords"
GN_THESAURUS_KEY = "external.theme.gcmd-sciencekeywords"


@lru_cache(maxsize=1)
def gcmd_keywords():
  """All GCMD Science Keywords as ERDDAP writes them ("Earth Science > ... > Leaf").

  The few keywords that contain a comma are left out: the ACDD `keywords`
  attribute is a comma-separated list, so they would split into two.
  """
  try:
    with open(GCMD_KEYWORDS_FILE, encoding="utf-8") as f:
      return [line.strip() for line in f if line.strip() and "," not in line]
  except OSError as e:
    logger.error("Cannot read GCMD keyword list %s: %s", GCMD_KEYWORDS_FILE, e)
    return []


@lru_cache(maxsize=1)
def _cf_to_gcmd():
  """CF standard_name -> list of GCMD keywords (ERDDAP's CfToGcmd.txt).

  The file is a sequence of blocks: a standard_name line followed by its GCMD
  keywords, blocks separated by an empty line.
  """
  table = {}
  try:
    with open(CF_TO_GCMD_FILE, encoding="utf-8") as f:
      current = None
      for line in f:
        line = line.strip()
        if not line:
          current = None
        elif current is None:
          current = line
          table[current] = []
        elif "," not in line:
          table[current].append(line)
  except OSError as e:
    logger.error("Cannot read CF to GCMD table %s: %s", CF_TO_GCMD_FILE, e)
  return table


def suggest_from_standard_names(standard_names):
  """GCMD keywords suggested for a list of CF standard_names, without duplicates."""
  table = _cf_to_gcmd()
  suggestions = []
  for name in standard_names:
    for keyword in table.get((name or "").strip(), []):
      if keyword not in suggestions:
        suggestions.append(keyword)
  return suggestions


def split_keywords(value):
  """The ACDD `keywords` attribute as a list (comma-separated, blanks dropped)."""
  if not isinstance(value, str):
    return []
  return [k.strip() for k in value.split(",") if k.strip()]


def gcmd_leaf(keyword):
  """The last level of a GCMD path, which is the label GeoNetwork's thesaurus uses."""
  return keyword.split(">")[-1].strip()


def lookup_in_geonetwork(geonetwork_url, keywords):
  """Map each keyword to (label, uri) in GeoNetwork's GCMD thesaurus.

  Returns {keyword: (label, uri)} for the keywords the thesaurus knows; the
  others are simply missing from the result. A GeoNetwork that cannot be
  reached gives an empty result, so the export still works (as free text).
  """
  url = f"{geonetwork_url}/srv/api/registries/vocabularies/search"
  found = {}
  for keyword in keywords:
    leaf = gcmd_leaf(keyword)
    try:
      response = requests.get(url, params={
        "type": "MATCH", "thesaurus": GN_THESAURUS_KEY,
        "q": leaf, "rows": 5, "lang": "eng",
      }, headers={"Accept": "application/json"}, timeout=10)
      response.raise_for_status()
      for concept in response.json():
        if concept.get("value", "").upper() == leaf.upper() and concept.get("uri"):
          found[keyword] = (concept["value"], concept["uri"])
          break
    except Exception as e:
      logger.warning("GCMD lookup of %r in GeoNetwork failed: %s", leaf, e)
  return found


@lru_cache(maxsize=1)
def _gcmd_terms():
  """Every GCMD path and every level label of it (upper case), to recognise a
  keyword written either as a full path or as a bare thesaurus label such as
  "AIR TEMPERATURE" or "OCEANS"."""
  terms = set()
  for path in gcmd_keywords():
    terms.add(path.upper())
    terms.update(level.strip().upper() for level in path.split(">")[1:])
  return terms


def is_gcmd(keyword):
  keyword = keyword.strip()
  if ">" in keyword:
    return keyword.upper() in _gcmd_terms()
  # a bare label counts only if written as GCMD writes it ("AIR TEMPERATURE",
  # "Air Temperature"): ERDDAP's automatic keywords are lower case words
  # ("atmosphere", "temperature") that would otherwise match a GCMD level
  return keyword != keyword.lower() and keyword.upper() in _gcmd_terms()


def split_gcmd(value):
  """The `keywords` attribute split into (GCMD keywords, other keywords)."""
  keywords = split_keywords(value)
  return [k for k in keywords if is_gcmd(k)], [k for k in keywords if not is_gcmd(k)]


# generic words that never make a useful keyword on their own: ERDDAP adds
# "data", "earth", "science" to every dataset, the others come from
# institution names and from variable names split into words
GENERIC_WORDS = {
  "data", "earth", "science", "sciences", "institute", "institution",
  "a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on",
  "or", "over", "per", "since", "the", "to", "with", "expressed",
}


def _as_list(value):
  if value is None:
    return []
  return value if isinstance(value, list) else [value]


def _unescape(text):
  """ERDDAP writes non-ASCII letters of generated keywords as "\\u00e5":
  turn them back into the letter ("ny-\\u00e5lesund" -> "ny-ålesund")."""
  return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text or "")


def _words(text):
  # unicode-aware: "Ny-Ålesund" -> ["ny", "ålesund"]
  return [w for w in re.split(r"[\W_]+", _unescape(text).lower()) if w]


def reduce_generated_keywords(dataset_dict):
  """The `keywords` GenerateDatasetsXml wrote, reduced to the useful ones.

  ERDDAP fills `keywords` with every variable name, every word of the
  variable names, title and institution, plus "data, earth, science" - often
  60+ entries. Kept: all GCMD keywords, and the other keywords whose words
  all appear in the title (summary and standard names are not used: the
  summary is often generated from title and institution, and the standard
  names are already covered by the GCMD keywords ERDDAP derives from them).
  Dropped: variable names copied whole, generic words, and words that only
  come from variable names (abbreviations like "nee", "gpp", "tke") unless
  the title uses them. Escaped letters ("\\u00e5") are written as letters.
  `dataset_dict` is the parsed <dataset> node; returns the new value, or
  None if the dataset has no keywords.
  """
  atts = {a.get("@name"): a.get("#text") or "" for a in _as_list((dataset_dict.get("addAttributes") or {}).get("att"))}
  if not atts.get("keywords"):
    return None
  allowed = set(_words(atts.get("title")))
  names = set()
  for kind in ("axisVariable", "dataVariable"):
    for var in _as_list(dataset_dict.get(kind)):
      for key in ("sourceName", "destinationName"):
        if isinstance(var.get(key), str):
          names.add(var[key].lower())
  kept = []
  for k in split_keywords(_unescape(atts["keywords"])):
    words = _words(k)
    if is_gcmd(k) or (
        k.lower() not in names and k.lower() not in GENERIC_WORDS
        and words and all(w in allowed for w in words)):
      if k not in kept:
        kept.append(k)
  # a single word already inside a kept compound keyword is a duplicate
  # ("ålesund" next to "ny-ålesund")
  compounds = [k for k in kept if not is_gcmd(k) and len(_words(k)) > 1]
  kept = [k for k in kept
          if is_gcmd(k) or len(_words(k)) > 1
          or not any(_words(k)[0] in _words(c) for c in compounds)]
  return ", ".join(kept)
