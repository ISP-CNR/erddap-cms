"""
Stable UUID for a dataset's ISO 19139 / GeoNetwork record.

The ISO export writes this UUID as gmd:fileIdentifier: GeoNetwork uses it to
decide whether an import updates an existing record or creates a new one, and
on IADC/NADC the DOI suffix is that same UUID. So once a dataset has a record,
every later export must reuse its UUID.

The UUID is kept in the CMS database (datasets.iso_uuid), set at the first
export. The dataset XML carries a public copy as the ACDD global attribute
metadata_link (the GN record URL), which the CMS writes from the database:
only admins can change it (see metadata_link_on_save()). For datasets exported
before this existed, the first export looks the record up on GeoNetwork instead
of inventing a new UUID (see find_gn_records()).

No Flask/DB imports here, so the logic can be tested on its own.
"""
import html
import re
import uuid
from urllib.parse import urlparse
from xml.sax.saxutils import escape

import requests
import xmltodict

UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


class GeoNetworkUnavailable(Exception):
    """GeoNetwork could not be searched (network error, bad answer)."""


class SharedRecordOnly(Exception):
    """The dataset only appears in GN records shared with other datasets
    (paper/project/collection records): exporting creates its own new record,
    which the user must confirm. shared: list of (uuid, title)."""

    def __init__(self, shared):
        super().__init__(", ".join(u for u, _ in shared))
        self.shared = shared


class Found(list):
    """find_gn_records() result: the dataset's own record(s), plus in
    .shared the records shared with other datasets that also link it."""
    shared = ()


class AmbiguousRecord(Exception):
    """More than one GeoNetwork record links to the dataset."""

    def __init__(self, uuids):
        super().__init__(", ".join(uuids))
        self.uuids = uuids


def normalize_uuid(value):
    """A pasted UUID, lowercased and trimmed; None if empty.

    Accepts the bare UUID or a GN/DOI URL ending with it (people paste the
    record link or the DOI link). Raises ValueError for anything else."""
    value = (value or "").strip().lower()
    if not value:
        return None
    candidate = value.rstrip("/").rsplit("/", 1)[-1]
    if not UUID_RE.match(candidate):
        raise ValueError(f"'{value}' is not a UUID")
    return candidate


def uuid_from_metadata_link(value, geonetwork_url):
    """The GN record UUID in a metadata_link value, or None.

    Only a link to this GeoNetwork (any record URL ending with the UUID) or
    a doi.org link whose suffix is a UUID (IADC/NADC DOIs) counts: a
    metadata_link pointing to another catalog says nothing about our record."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    host = urlparse(value).hostname or ""
    ours = urlparse(geonetwork_url).hostname
    if host != ours and host not in ("doi.org", "dx.doi.org"):
        return None
    try:
        return normalize_uuid(value)
    except ValueError:
        return None


def metadata_link_url(geonetwork_url, record_uuid):
    """What the export writes as metadata_link (same URL as the ISO
    citation identifier and landing page link)."""
    return f"{geonetwork_url}/srv/api/records/{record_uuid}"


_DATASET_VARIABLE_RE = re.compile(r'<(dataVariable|axisVariable)\b')
_GLOBAL_ADD_RE = re.compile(r'<addAttributes\s*/>|<addAttributes\s*>(.*?)</addAttributes\s*>', re.S)
_METADATA_LINK_RE = re.compile(r'<att\s+name="metadata_link"\s*(?:/>|>.*?</att\s*>)', re.S)


def remove_metadata_link(xml_text):
    """xml_text without the global metadata_link attribute (line included)."""
    first_var = _DATASET_VARIABLE_RE.search(xml_text)
    limit = first_var.start() if first_var else len(xml_text)
    block = _GLOBAL_ADD_RE.search(xml_text, 0, limit)
    if block is None or block.group(1) is None:
        return xml_text
    inner = re.sub(r'\n?[ \t]*' + _METADATA_LINK_RE.pattern, "", block.group(1), count=1, flags=re.S)
    start, end = block.span(1)
    return xml_text[:start] + inner + xml_text[end:]


UNCHANGED = object()


def metadata_link_on_save(is_admin, submitted, previous, stored_uuid, geonetwork_url):
    """What a dataset save does with metadata_link.

    submitted: the value in the XML being saved; previous: the value in the
    file on disk; stored_uuid: datasets.iso_uuid. Returns (link, uuid, warning):
    link = the value to write in the saved XML (None = remove the attribute,
    UNCHANGED = keep what was submitted), uuid = the new datasets.iso_uuid
    (UNCHANGED = keep, None = clear), warning = text for the user or None.

    - Non-admins can't change it: the value goes back to the record URL from
      the database, or to what the file had if the database has nothing (a
      link to another catalog, or no link). So an edit page opened before the
      first export can't erase it, and nobody can point a dataset at another
      dataset's record.
    - Admins can: a link to this GeoNetwork (or a DOI) ending with a UUID sets
      the database; an empty value clears it (the next export looks the
      record up again); a link to another catalog is kept as it is and the
      CMS keeps using the record it had."""
    submitted = (submitted or "").strip() if isinstance(submitted, str) else ""
    previous = (previous or "").strip() if isinstance(previous, str) else ""
    if submitted == previous:
        return UNCHANGED, UNCHANGED, None
    if not is_admin:
        if stored_uuid and (not previous or uuid_from_metadata_link(previous, geonetwork_url)):
            target = metadata_link_url(geonetwork_url, stored_uuid)
        else:
            target = previous or None
        if (target or "") == submitted:
            return UNCHANGED, UNCHANGED, None
        return target, UNCHANGED, ("metadata_link is set by the CMS at the ISO export and can "
                                   "only be changed by an admin: it was left as it was.")
    if not submitted:
        return UNCHANGED, None, None
    new_uuid = uuid_from_metadata_link(submitted, geonetwork_url)
    if new_uuid is None:
        warning = ("metadata_link doesn't point to a record of this GeoNetwork, so the CMS doesn't "
                   "use it" + (f": ISO exports keep updating record {stored_uuid}." if stored_uuid else "."))
        return UNCHANGED, UNCHANGED, warning
    return UNCHANGED, new_uuid, None


def get_global_attribute(xml_text, name):
    """Value of the global attribute `name` in one dataset's XML (the last
    one if it is written twice: ERDDAP uses the last), or None."""
    first_var = _DATASET_VARIABLE_RE.search(xml_text)
    limit = first_var.start() if first_var else len(xml_text)
    block = _GLOBAL_ADD_RE.search(xml_text, 0, limit)
    if block is None or block.group(1) is None:
        return None
    inner = re.sub(r'<!--.*?-->', '', block.group(1), flags=re.S)
    values = re.findall(r'<att\s+name="' + re.escape(name) + r'"[^>]*>(.*?)</att\s*>', inner, re.S)
    return html.unescape(values[-1]) if values else None


def set_global_attribute(xml_text, name, value):
    """xml_text (one dataset's XML, as stored by the CMS) with the global
    attribute `name` set to value.

    Edits the text in place rather than re-serializing, so the rest of the
    file (comments, formatting, attribute order) stays exactly as it was.
    The global <addAttributes> is the one before the first variable."""
    first_var = _DATASET_VARIABLE_RE.search(xml_text)
    limit = first_var.start() if first_var else len(xml_text)
    block = _GLOBAL_ADD_RE.search(xml_text, 0, limit)
    att = f'<att name="{name}">{escape(value)}</att>'
    if block is None:
        raise ValueError("no global <addAttributes> in the dataset XML")
    if block.group(1) is None:   # <addAttributes/>
        new_block = f"<addAttributes>\n        {att}\n    </addAttributes>"
    else:
        inner = block.group(1)
        att_re = re.compile(r'<att\s+name="' + re.escape(name) + r'"\s*(?:/>|>.*?</att\s*>)', re.S)
        if att_re.search(inner):
            inner = att_re.sub(lambda m: att, inner, count=1)
        else:
            indent = re.match(r'\s*', inner).group(0) or "\n        "
            inner = indent + att + inner
        new_block = f"<addAttributes>{inner}</addAttributes>"
    return xml_text[:block.start()] + new_block + xml_text[block.end():]


def set_metadata_link(xml_text, url):
    """xml_text with the global attribute metadata_link set to url (see
    set_global_attribute)."""
    return set_global_attribute(xml_text, "metadata_link", url)


ERDDAP_SERVICES = ("tabledap", "griddap", "info", "files", "wms")
_LINK_RE = re.compile(
    r'/erddap/(' + "|".join(ERDDAP_SERVICES) + r')/([A-Za-z0-9_-]+)(?:\.[A-Za-z0-9]+)?(?:/.*)?$')


def linked_dataset_id(url, erddap_base_url, services=ERDDAP_SERVICES):
    """The ERDDAP datasetID a URL points at on this ERDDAP, or None.

    Matches .../erddap/<tabledap|griddap|info|files|wms>/<id> followed by
    nothing, a file extension, a query or a sub-path (info/<id>/index.html,
    files/<id>/), on the same host as erddap_base_url (http or https)."""
    if not url:
        return None
    parsed = urlparse(url.strip())
    base_host = urlparse(erddap_base_url).netloc.lower()
    if base_host and parsed.netloc.lower() != base_host:
        return None
    match = _LINK_RE.search(parsed.path)
    if not match or match.group(1) not in services:
        return None
    return match.group(2)


def links_to_dataset(url, erddap_base_url, dataset_id):
    return linked_dataset_id(url, erddap_base_url) == dataset_id


def _norm_title(value):
    return " ".join(value.split()).casefold() if isinstance(value, str) else ""


def choose_records(candidates, dataset_id, info_url=None, title=None):
    """Narrow the GN records that link to a dataset down to its own record.

    candidates: list of dicts with uuid, linked (ERDDAP datasetIDs the record
    links to), data_linked (the same, tabledap/griddap links only), has_doi
    and title. info_url/title: the dataset's ERDDAP infoUrl and title.
    Returns the remaining UUIDs: one means adopt it, several means an admin
    has to choose. Rules, in order (cases seen on IADC/NADC, 2026-11):
    - "collection" records (e.g. "MDI Mooring", "ORCA-2020") link the data
      of several datasets: never any single dataset's record, always dropped
      - adopting one would make the next import overwrite the collection
      with one dataset's metadata (no record left -> a new UUID). Only
      tabledap/griddap links count here: a dataset's own record may also
      link files/<dir>/, whose name isn't always the datasetID;
    - the record the ERDDAP infoUrl points to is the dataset's record (IADC
      aerosol_optical_gvb_2022: ec33ff69, not the project record 942bef94
      that links the same data and has a DOI);
    - else the record whose title is the ERDDAP title;
    - else, duplicates left by earlier re-imports (each export had a new
      UUID): the one with a DOI is the one people cite.
    """
    # ERDDAP attributes come through pandas: a missing one can be NaN
    info_url = info_url if isinstance(info_url, str) else None
    title = title if isinstance(title, str) else None
    linking = [c for c in candidates if dataset_id in c["linked"]]
    records = [c for c in linking if c["data_linked"] <= {dataset_id}]
    shared = [(c["uuid"], c.get("title") or "") for c in linking if c not in records]
    if len(records) > 1 and info_url:
        pointed = [c for c in records if c["uuid"].lower() in info_url.lower()]
        if len(pointed) == 1:
            records = pointed
    if len(records) > 1 and title:
        same_title = [c for c in records if _norm_title(c.get("title")) == _norm_title(title)]
        if len(same_title) == 1:
            records = same_title
    if len(records) > 1:
        with_doi = [c for c in records if c["has_doi"]]
        if len(with_doi) == 1:
            records = with_doi
    found = Found(c["uuid"] for c in records)
    found.shared = shared
    return found


def find_gn_records(geonetwork_url, erddap_base_url, dataset_id, info_url=None, title=None,
                    timeout=20):
    """UUIDs of the public GeoNetwork record(s) of this dataset.

    Searches GN's linkUrl index field (every URL of a record) for links that
    start with this dataset's ERDDAP URL: .../erddap/<tabledap|griddap|info|
    files|wms>/<dataset_id>, http or https. Prefix, not exact, because older
    records link the .html form, .csv?<query>, info/<id>/index.html or
    files/<id>/ rather than the bare OPeNDAP URL the CMS writes. A prefix
    also matches <dataset_id>_v2, so each candidate's links are then checked
    exactly (linked_dataset_id), and choose_records() picks the dataset's
    own record among several.

    Only records visible anonymously are found: an unpublished (private) GN
    record has to be linked by hand as the dataset's metadata_link."""
    host = urlparse(erddap_base_url).netloc
    prefixes = [f"{scheme}://{host}/erddap/{service}/{dataset_id}"
                for scheme in ("https", "http") for service in ERDDAP_SERVICES]
    query = {
        "size": 50,
        "_source": ["uuid", "link", "resourceTitleObject"],
        "query": {"bool": {
            "should": [{"prefix": {"linkUrl": prefix}} for prefix in prefixes],
            "minimum_should_match": 1,
        }},
    }
    try:
        response = requests.post(
            f"{geonetwork_url.rstrip('/')}/srv/api/search/records/_search",
            json=query,
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
        response.raise_for_status()
        hits = response.json()["hits"]["hits"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        raise GeoNetworkUnavailable(str(e)) from e

    candidates = {}
    for hit in hits:
        source = hit.get("_source", {})
        record_uuid = source.get("uuid")
        if not record_uuid or record_uuid in candidates:
            continue
        links = source.get("link") or []
        if isinstance(links, dict):
            links = [links]
        urls = [((link.get("urlObject") or {}).get("default") or link.get("url") or "")
                for link in links if isinstance(link, dict)]
        candidates[record_uuid] = {
            "uuid": record_uuid,
            "linked": {i for i in (linked_dataset_id(u, erddap_base_url) for u in urls) if i},
            "data_linked": {i for i in (linked_dataset_id(u, erddap_base_url, ("tabledap", "griddap"))
                                        for u in urls) if i},
            "has_doi": any("doi.org/" in u.lower() for u in urls),
            "title": (source.get("resourceTitleObject") or {}).get("default"),
        }
    return choose_records(list(candidates.values()), dataset_id, info_url, title)


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def gn_record_extras(geonetwork_url, record_uuid, timeout=30):
    """What the existing GN record has that the CMS export doesn't produce.

    A re-import with "overwrite" replaces the whole record, so anything
    curated in GeoNetwork would be lost: the DOI (link and citation
    identifier, added by GN's DOI workflow), links added by hand (project
    pages, ...), thesaurus keywords (GCMD, INSPIRE, SCAR gazetteer, ...),
    free-text keyword blocks added by hand, associations to other records
    (gmd:aggregationInfo) and the parent record. Returns {"links": [...],
    "doi_identifier": ..., "keywords": [...], "aggregation": [...],
    "parent": ...}
    as xmltodict fragments, empty if the record doesn't exist (yet) or isn't
    public. Raises GeoNetworkUnavailable on network/server errors, so the
    export stops instead of silently dropping them."""
    empty = {"keywords": [], "aggregation": [], "parent": None, "doi_identifier": None,
             "links": [], "exists": False, "private": False, "record": None}
    try:
        response = requests.get(
            f"{geonetwork_url.rstrip('/')}/srv/api/records/{record_uuid}/formatters/xml",
            headers={"Accept": "application/xml"}, timeout=timeout)
        if response.status_code == 404:
            return empty
        if response.status_code == 403:
            # exists but not public: nothing can be read to carry over
            return dict(empty, exists=True, private=True)
        response.raise_for_status()
        md = xmltodict.parse(response.content)["gmd:MD_Metadata"]
        ident = md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        raise GeoNetworkUnavailable(str(e)) from e
    except Exception as e:  # xml.parsers.expat.ExpatError and friends
        raise GeoNetworkUnavailable(f"unreadable record XML: {e}") from e
    # GN's DOI workflow writes the DOI as the citation identifier; the CMS
    # would put the GN landing page there instead
    citation = (ident.get("gmd:citation") or {}).get("gmd:CI_Citation") or {}
    doi_identifier = next((i for i in _as_list(citation.get("gmd:identifier"))
                           if i and "doi.org/" in xmltodict.unparse({"i": i}).lower()), None)
    # every online resource of the record (DOI link, project pages, ...);
    # keep_from_existing_record() keeps those the CMS doesn't write itself
    links = []
    distribution = ((md.get("gmd:distributionInfo") or {}).get("gmd:MD_Distribution") or {})
    for transfer in _as_list(distribution.get("gmd:transferOptions")):
        for options in _as_list((transfer or {}).get("gmd:MD_DigitalTransferOptions")):
            for online in _as_list((options or {}).get("gmd:onLine")):
                if online and online.get("gmd:CI_OnlineResource"):
                    links.append(online)
    return {
        "exists": True,
        "private": False,
        # the whole record: ISO19139.keep_from_existing_record() keeps every
        # element the CMS doesn't fill itself (overview image, topic
        # category, ...), the fields below are the ones it merges by hand
        "record": md,
        "links": links,
        "doi_identifier": doi_identifier,
        "keywords": [k for k in _as_list(ident.get("gmd:descriptiveKeywords")) if k],
        "aggregation": [a for a in _as_list(ident.get("gmd:aggregationInfo")) if a],
        "parent": md.get("gmd:parentIdentifier"),
    }


def resolve_iso_uuid(stored_uuid, lookup, confirm_new=False):
    """The UUID to export with, and whether it must be saved.

    stored_uuid: the UUID in the dataset's metadata_link (None if not set).
    lookup: callable returning the GN record UUIDs for the dataset
            (find_gn_records bound to this dataset); may raise GeoNetworkUnavailable.
    confirm_new: the user confirmed creating a new record although the
            dataset appears in shared records (see SharedRecordOnly).

    One ERDDAP dataset = one GN record; records grouping several datasets
    (paper, project, mooring) are made in GeoNetwork on top of those.
    - stored UUID -> reuse it, nothing to save
    - one GN record -> adopt its UUID (keeps the DOI), save it
    - only shared records -> SharedRecordOnly unless confirm_new: the user is
      told a new record will be created next to them
    - no GN record -> new random UUID, save it
    - several GN records -> AmbiguousRecord: someone has to set the right one
      as metadata_link (generating yet another UUID would add one more duplicate)
    - GN unreachable -> GeoNetworkUnavailable propagates, for the same reason
    """
    if stored_uuid:
        return stored_uuid, False
    found = lookup()
    if len(found) > 1:
        raise AmbiguousRecord(list(found))
    if len(found) == 1:
        return found[0], True
    if getattr(found, "shared", None) and not confirm_new:
        raise SharedRecordOnly(list(found.shared))
    return str(uuid.uuid4()), True


def plan_dataset(stored_uuid, link_value, geonetwork_url, lookup):
    """What iso_uuid_backfill.py does for one existing dataset.

    stored_uuid: datasets.iso_uuid; link_value: the dataset's metadata_link;
    lookup: find_gn_records bound to the dataset. Returns a dict with
    "status" and, when the dataset can be linked now, "uuid":
    - linked: already in the CMS database, nothing to do
    - metadata_link: an admin set metadata_link to a record of this GN -> link it
    - found: exactly one record of its own on GN -> link it
    - shared: only records shared with other datasets ("shared": [(uuid, title)])
      -> nothing now, its own record is made at the first export
    - none: no GN record links the dataset -> new record at the first export
    - ambiguous: several records of its own ("records": [...]) -> pick by hand
    - error: GeoNetwork could not be searched ("error": text)"""
    if stored_uuid:
        return {"status": "linked", "uuid": stored_uuid}
    link_uuid = uuid_from_metadata_link(link_value, geonetwork_url)
    if link_uuid:
        return {"status": "metadata_link", "uuid": link_uuid}
    try:
        found = lookup()
    except GeoNetworkUnavailable as e:
        return {"status": "error", "error": str(e)}
    if len(found) == 1:
        return {"status": "found", "uuid": found[0]}
    if len(found) > 1:
        return {"status": "ambiguous", "records": list(found)}
    shared = list(getattr(found, "shared", ()) or ())
    if shared:
        return {"status": "shared", "shared": shared}
    return {"status": "none"}


def find_title_candidates(geonetwork_url, title, erddap_base_url=None, dataset_id=None,
                          size=3, timeout=20):
    """GN records with a title like `title`: suggestions for a dataset no
    record links to (records written by hand, without the ERDDAP link). Only
    shown to the admin, never linked automatically. With erddap_base_url,
    records linking another ERDDAP dataset of this server are left out (they
    are that dataset's records). [(uuid, title)]"""
    if not isinstance(title, str) or not title.strip():
        return []
    query = {
        "size": size * 4 if erddap_base_url else size,
        "_source": ["uuid", "resourceTitleObject", "link"],
        "query": {"bool": {
            "must": [{"match": {"resourceTitleObject.default": {
                "query": title, "minimum_should_match": "60%"}}}],
            "filter": [{"term": {"isTemplate": "n"}}],
        }},
    }
    try:
        response = requests.post(
            f"{geonetwork_url.rstrip('/')}/srv/api/search/records/_search",
            json=query, headers={"Accept": "application/json"}, timeout=timeout)
        response.raise_for_status()
        hits = response.json()["hits"]["hits"]
    except (requests.RequestException, ValueError, KeyError) as e:
        raise GeoNetworkUnavailable(str(e)) from e
    result = []
    for hit in hits:
        source = hit.get("_source") or {}
        record_title = (source.get("resourceTitleObject") or {}).get("default") or ""
        if not source.get("uuid"):
            continue
        if erddap_base_url:
            urls = [((l or {}).get("urlObject") or {}).get("default") for l in _as_list(source.get("link"))]
            others = {linked_dataset_id(u, erddap_base_url, ("tabledap", "griddap")) for u in urls if u}
            others.discard(None)
            others.discard(dataset_id)
            if others:
                continue
        result.append((source["uuid"], record_title))
    return result[:size]


def existing_records(geonetwork_url, uuids, timeout=10):
    """The UUIDs in `uuids` that GeoNetwork has as public records, in one
    search (for the dataset list). None if GeoNetwork can't be asked: the
    caller then shows the links unchecked."""
    uuids = [u for u in dict.fromkeys(uuids) if u]
    if not uuids:
        return set()
    query = {"size": len(uuids), "_source": ["uuid"],
             "query": {"terms": {"uuid": uuids}}}
    try:
        response = requests.post(
            f"{geonetwork_url.rstrip('/')}/srv/api/search/records/_search",
            json=query, headers={"Accept": "application/json"}, timeout=timeout)
        response.raise_for_status()
        return {h["_source"]["uuid"] for h in response.json()["hits"]["hits"]}
    except (requests.RequestException, ValueError, KeyError):
        return None


def record_page_url(geonetwork_url, record_uuid):
    """The GeoNetwork page of a record, for people (not the API URL)."""
    return f"{geonetwork_url.rstrip('/')}/srv/eng/catalog.search#/metadata/{record_uuid}"
