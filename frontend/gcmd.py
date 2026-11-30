"""GCMD Science Keywords support.

The keyword list offered on the edit page is the GCMD thesaurus of the
GeoNetwork the datasets are published to (external.theme.gcmd-sciencekeywords),
so a keyword picked in the CMS is exactly the concept the ISO export links to.
ERDDAP ships an older GCMD version: its list is only the fallback when
GeoNetwork cannot be reached, and its CF standard_name -> GCMD table (used for
suggestions and by GenerateDatasetsXml) is converted to GeoNetwork's paths.
"""
import os
import re
import time
import xml.etree.ElementTree as ET
from functools import lru_cache

import requests

from logger_config import logger

ERDDAP_UTIL_DIR = "/usr/local/tomcat/webapps/erddap/WEB-INF/classes/gov/noaa/pfel/erddap/util"
GCMD_KEYWORDS_FILE = os.path.join(ERDDAP_UTIL_DIR, "gcmdScienceKeywords.txt")
CF_TO_GCMD_FILE = os.path.join(ERDDAP_UTIL_DIR, "CfToGcmd.txt")

GCMD_VOCABULARY = "GCMD Science Keywords"
GN_THESAURUS_KEY = "external.theme.gcmd-sciencekeywords"


@lru_cache(maxsize=1)
def erddap_gcmd_keywords():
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
  """GCMD keywords suggested for a list of CF standard_names, without duplicates.

  The table is ERDDAP's (older GCMD version): each keyword is written as
  GeoNetwork's path, and dropped if GeoNetwork has no single concept for it.
  """
  table = _cf_to_gcmd()
  suggestions = []
  for name in standard_names:
    for keyword in table.get((name or "").strip(), []):
      keyword = to_geonetwork_path(keyword)
      if keyword and keyword not in suggestions:
        suggestions.append(keyword)
  return suggestions


def split_keywords(value):
  """The ACDD `keywords` attribute as a list (comma-separated, blanks dropped)."""
  if not isinstance(value, str):
    return []
  return [k.strip() for k in value.split(",") if k.strip()]


# standard_name values that say where/when/which station a value is, or how
# good it is, not what the data are about: not useful as keywords
NOT_TOPIC_STANDARD_NAMES = {
  "time", "latitude", "longitude", "depth", "altitude", "height",
  "platform_id", "platform_name", "station_id", "station_name",
}


def topic_standard_names(names):
  """standard_name values worth exporting as keywords: coordinates, station
  ids and quality/status flags (time, latitude, depth, platform_id,
  quality_flag, aggregate_quality_flag, ...) are left out."""
  result = []
  for name in names:
    key = name.strip().lower().replace(" ", "_")
    if key in NOT_TOPIC_STANDARD_NAMES or key.endswith("_flag") or key.endswith("_flags"):
      continue
    result.append(name)
  return result


def gcmd_leaf(keyword):
  """The last level of a GCMD path, which is the label GeoNetwork's thesaurus uses."""
  return keyword.split(">")[-1].strip()


_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_SKOS = "{http://www.w3.org/2004/02/skos/core#}"
_XML = "{http://www.w3.org/XML/1998/namespace}"
_THESAURUS_TTL = 24 * 3600
_thesaurus_cache = {}


def _norm_path(path):
  """ "Earth Science > Oceans > Salinity/Density" -> "EARTH SCIENCE > OCEANS > SALINITY/DENSITY" """
  return " > ".join(level.strip() for level in path.split(">")).upper()


def parse_thesaurus(rdf_bytes):
  """Index GeoNetwork's GCMD thesaurus (SKOS RDF).

  Returns (by_path, by_leaf): by_path maps the full upper-case path, starting
  at "EARTH SCIENCE" like ERDDAP's keywords, to (label, uri); by_leaf maps a
  label to every (label, uri) that carries it, since GCMD repeats the same
  label in several branches (SALINITY is under Oceans, Sea Ice, Cryosphere...).
  """
  root = ET.fromstring(rdf_bytes)
  # rdf:about is relative to xml:base, broader points to the bare id
  key = lambda ref: ref.rstrip("/").split("/")[-1]
  label, uri, parents = {}, {}, {}
  for concept in root.iter(_SKOS + "Concept"):
    about = concept.get(_RDF + "about") or ""
    k = key(about)
    labels = concept.findall(_SKOS + "prefLabel")
    if not k or not labels:
      continue
    english = [l.text for l in labels if l.get(_XML + "lang") in ("en", None) and l.text]
    label[k] = (english or [labels[0].text or ""])[0].strip()
    uri[k] = about if "://" in about else (concept.get(_XML + "base") or "") + about
    parents[k] = [key(b.get(_RDF + "resource") or "") for b in concept.findall(_SKOS + "broader")]

  def paths(k, seen=()):
    if not parents.get(k) or k in seen:
      return [[label.get(k, "")]]
    return [p + [label.get(k, "")] for b in parents[k] for p in paths(b, seen + (k,))]

  by_path, by_leaf = {}, {}
  for k in label:
    concept = (label[k], uri[k])
    by_leaf.setdefault(label[k].upper(), []).append(concept)
    for p in paths(k):
      levels = [level.strip().upper() for level in p]
      if "EARTH SCIENCE" in levels:
        by_path[" > ".join(levels[levels.index("EARTH SCIENCE"):])] = concept
  return by_path, by_leaf


def _thesaurus(geonetwork_url):
  """The GCMD thesaurus of a GeoNetwork, downloaded once a day (about 2.4 MB)."""
  cached = _thesaurus_cache.get(geonetwork_url)
  if cached and time.time() - cached[0] < _THESAURUS_TTL:
    return cached[1]
  url = f"{geonetwork_url}/srv/api/registries/vocabularies/{GN_THESAURUS_KEY}"
  try:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    index = parse_thesaurus(response.content)
  except Exception as e:
    logger.warning("Cannot load the GCMD thesaurus from %s: %s", url, e)
    # keep using an older copy rather than nothing, and don't try again for
    # 5 minutes: is_gcmd() needs the thesaurus for every keyword of a page
    index = cached[1] if cached else ({}, {})
    _thesaurus_cache[geonetwork_url] = (time.time() - _THESAURUS_TTL + 300, index)
    return index
  _thesaurus_cache[geonetwork_url] = (time.time(), index)
  return index


def match_concepts(keywords, by_path, by_leaf):
  """Map each keyword to the (label, uri) of the same concept in the thesaurus.

  A full path is matched as a whole: matching on the last level alone picks
  the wrong branch for labels GCMD repeats (SALINITY under Sea Ice instead
  of Salinity/Density). When the path is not there (GCMD moved some
  keywords between versions) or the keyword is a bare label, the label is
  used only if a single concept has it. Anything else is left out, so it is
  exported as free text rather than linked to a possibly wrong concept.
  """
  found = {}
  for keyword in keywords:
    concept = by_path.get(_norm_path(keyword)) if ">" in keyword else None
    if concept is None:
      candidates = by_leaf.get(gcmd_leaf(keyword).upper(), [])
      if len(candidates) == 1:
        concept = candidates[0]
    if concept:
      found[keyword] = concept
  return found


def lookup_in_geonetwork(geonetwork_url, keywords):
  """Map each keyword to (label, uri) in GeoNetwork's GCMD thesaurus.

  Returns {keyword: (label, uri)} for the keywords the thesaurus knows (see
  match_concepts); the others are missing from the result. A GeoNetwork
  that cannot be reached gives an empty result, so the export still works
  (as free text).
  """
  return match_concepts(keywords, *_thesaurus(geonetwork_url))


def _geonetwork_index():
  url = os.environ.get("GEONETWORK_URL")
  return _thesaurus(url) if url else ({}, {})


def _title_case(level, known):
  """GeoNetwork's labels are upper case: write them as ERDDAP does
  ("SALINITY/DENSITY" -> "Salinity/Density"), reusing ERDDAP's spelling when
  it has the same level ("pH", "Sea Surface Temperature")."""
  if level in known:
    return known[level]
  return re.sub(r"[A-Za-z]+", lambda m: m.group(0).capitalize(), level.lower())


_paths_cache = {}


def _geonetwork_paths(by_path, by_leaf):
  """({uri: path}, sorted paths) of GeoNetwork's thesaurus, written like
  ERDDAP's keywords ("Earth Science > Oceans > Salinity/Density > Salinity").

  Concepts whose path cannot be rebuilt (GeoNetwork's copy lacks some parent
  concepts, e.g. the parent of HUMIDITY) get ERDDAP's path when ERDDAP has a
  single keyword with that label. Paths shorter than Earth Science > Topic >
  Term, and those with a comma (`keywords` is comma-separated), are left out.
  """
  if _paths_cache.get("index") is by_path:
    return _paths_cache["result"]
  erddap = erddap_gcmd_keywords()
  known = {}
  for path in erddap:
    for level in path.split(">"):
      known.setdefault(level.strip().upper(), level.strip())
  by_uri = {}
  for path, (label, uri) in by_path.items():
    levels = path.split(" > ")
    if len(levels) >= 3 and "," not in path:
      by_uri.setdefault(uri, " > ".join(_title_case(l, known) for l in levels))
  erddap_by_leaf = {}
  for path in erddap:
    erddap_by_leaf.setdefault(gcmd_leaf(path).upper(), []).append(path)
  for leaf, concepts in by_leaf.items():
    for label, uri in concepts:
      if uri not in by_uri and len(concepts) == 1 and len(erddap_by_leaf.get(leaf, [])) == 1:
        by_uri[uri] = erddap_by_leaf[leaf][0]
  result = (by_uri, sorted(set(by_uri.values())))
  _paths_cache.update(index=by_path, result=result)
  return result


def gcmd_keywords():
  """The GCMD keywords offered on the edit page: GeoNetwork's thesaurus,
  or ERDDAP's list if GeoNetwork cannot be reached."""
  by_path, by_leaf = _geonetwork_index()
  if not by_path:
    return erddap_gcmd_keywords()
  return _geonetwork_paths(by_path, by_leaf)[1]


def to_geonetwork_path(keyword, index=None):
  """The GeoNetwork path of a GCMD keyword written another way (ERDDAP's older
  path, a bare label), found as for the ISO export (see match_concepts).
  Returns None if GeoNetwork has no single concept for it, or the keyword
  unchanged if GeoNetwork cannot be reached."""
  by_path, by_leaf = index or _geonetwork_index()
  if not by_path:
    return keyword
  concept = match_concepts([keyword], by_path, by_leaf).get(keyword)
  return _geonetwork_paths(by_path, by_leaf)[0].get(concept[1]) if concept else None


def _gcmd_terms():
  """Every GCMD path and every level label of it (upper case), to recognise a
  keyword written either as a full path or as a bare thesaurus label such as
  "AIR TEMPERATURE" or "OCEANS". Both GeoNetwork's paths and ERDDAP's older
  ones count, so datasets written with either are recognised."""
  by_path, by_leaf = _geonetwork_index()
  if _terms_cache.get("index") is not by_path or "terms" not in _terms_cache:
    terms = set()
    for path in erddap_gcmd_keywords() + (_geonetwork_paths(by_path, by_leaf)[1] if by_path else []):
      terms.add(_norm_path(path))
      terms.update(level.strip().upper() for level in path.split(">")[1:])
    _terms_cache.update(index=by_path, terms=terms)
  return _terms_cache["terms"]


_terms_cache = {}


def is_gcmd(keyword):
  keyword = keyword.strip()
  if ">" in keyword:
    return _norm_path(keyword) in _gcmd_terms()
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
  """The dataset's `keywords` without the words ERDDAP generated on its own.

  GenerateDatasetsXml fills `keywords` with every variable name and every
  word of the variable names, long names, standard names, units, title,
  institution, summary and GCMD paths, plus "data, earth, science" - often
  60+ entries.
  Kept:
  - GCMD keywords;
  - keywords with a space (ERDDAP never generates phrases: a person wrote
    them);
  - words of the title;
  - words ERDDAP could not have generated (not found in the variables,
    institution, summary or GCMD paths): written by a person, e.g. a
    project name.
  Dropped: variable names copied whole, generic words, and the other words
  coming from the variables, institution, summary or GCMD paths; a single word already
  inside a kept compound ("ålesund" next to "ny-ålesund"). Escaped letters
  ("\\u00e5") are written as letters. Used at creation and for cleaning
  existing datasets. `dataset_dict` is the parsed <dataset> node; returns
  the new value, or None if the dataset has no keywords or must be left as
  it is.

  A dataset with `keywords_uri` (EMSO and other controlled-vocabulary
  datasets) is never touched: its keywords are written by hand, each one
  paired by position with a URI and a `keywords_type`, so dropping or
  rewriting any of them breaks those lists.
  """
  atts = {a.get("@name"): a.get("#text") or "" for a in _as_list((dataset_dict.get("addAttributes") or {}).get("att"))}
  if not atts.get("keywords"):
    return None
  source_atts = {a.get("@name"): a.get("#text") or "" for a in _as_list((dataset_dict.get("sourceAttributes") or {}).get("att"))}
  if (atts.get("keywords_uri") or source_atts.get("keywords_uri") or "").strip():
    return None
  title = set(_words(atts.get("title")))
  generated = set(_words(atts.get("institution")) + _words(atts.get("summary")))
  # ERDDAP also splits the GCMD paths it adds into single words
  # ("Earth Science > Atmosphere > ..." -> "atmosphere", "atmospheric"...)
  for k in split_keywords(_unescape(atts["keywords"])):
    if ">" in k:
      generated.update(_words(k))
  names = set()
  for kind in ("axisVariable", "dataVariable"):
    for var in _as_list(dataset_dict.get(kind)):
      for key in ("sourceName", "destinationName"):
        if isinstance(var.get(key), str):
          names.add(var[key].lower())
          generated.update(_words(var[key]))
      for att in _as_list((var.get("addAttributes") or {}).get("att")):
        if att.get("@name") in ("long_name", "standard_name", "units"):
          generated.update(_words(att.get("#text")))
  kept = []
  for k in split_keywords(_unescape(atts["keywords"])):
    words = _words(k)
    if is_gcmd(k) or " " in k.strip():
      keep = True
    elif not words or k.lower() in names or k.lower() in GENERIC_WORDS:
      keep = False
    else:
      keep = all(w in title for w in words) or not all(w in generated for w in words)
    if keep and ">" in k and is_gcmd(k):
      # ERDDAP writes its own (older) GCMD paths: use GeoNetwork's
      k = to_geonetwork_path(k) or k
    if keep and k not in kept:
      kept.append(k)
  # a single word already inside a kept compound keyword is a duplicate
  # ("ålesund" next to "ny-ålesund")
  compounds = [k for k in kept if not is_gcmd(k) and len(_words(k)) > 1]
  kept = [k for k in kept
          if is_gcmd(k) or len(_words(k)) > 1
          or not any(_words(k)[0] in _words(c) for c in compounds)]
  return ", ".join(kept)
