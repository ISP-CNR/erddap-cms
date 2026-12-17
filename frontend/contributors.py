"""
Contributors of a dataset: the ERDDAP global attributes contributor_name,
contributor_email, contributor_institution and contributor_role are
";"-separated lists, parallel by position (one entry per person).

contributor_role holds ISO 19115 CI_RoleCode values (the same codes
GeoNetwork uses). A missing role, or a value that is not an ISO code (ISP's
EMSO datasets have DataCite types such as "DataManager"), counts as
"author", as before roles existed. EMSO/OceanSITES datasets separate their
roles with spaces ("DataManager Supervisor Researcher"): see split_roles.

Also the name suggestions of the edit page: people already written in the
other datasets of this CMS, with their email and institution.
"""
import glob
import os
import re
import unicodedata

import iso_uuid

# ISO 19115 CI_RoleCode values offered on the edit page, with a short
# explanation for the role menu
ISO_ROLES = {
    "author": "wrote it",
    "principalInvestigator": "principal investigator",
    "originator": "collected the data",
    "processor": "processed the data",
    "custodian": "manages the data",
    "pointOfContact": "contact for questions",
    "resourceProvider": "provides the data",
    "owner": "owns the data",
}
DEFAULT_ROLE = "author"

# DOI (DataCite): these roles are creators (authors), every other role is a
# DataCite contributor of the given contributorType. Same tables as the
# GeoNetwork DataCite crosswalk that writes the DOIs (iso19139
# formatter/datacite/view.xsl: creatorRoles and contributorTypes).
DOI_AUTHOR_ROLES = ("author", "principalInvestigator", "pointOfContact", "custodian", "originator")
DATACITE_CONTRIBUTOR_TYPES = {
    "processor": "DataCurator",
    "resourceProvider": "Distributor",
    "owner": "RightsHolder",
}

_ROLE_BY_LOWER = {code.lower(): code for code in ISO_ROLES}

# EMSO datasets: contributor_role from the DataCite contributorType
# vocabulary, space-separated (EMSO Metadata Specifications), with a short
# explanation for the role menu
DATACITE_ROLES = {
    "Researcher": "researcher",
    "Supervisor": "supervisor",
    "ProjectLeader": "project leader",
    "ProjectMember": "project member",
    "ProjectManager": "project manager",
    "WorkPackageLeader": "work package leader",
    "DataManager": "manages the data",
    "DataCurator": "curates the data",
    "DataCollector": "collected the data",
    "ContactPerson": "contact for questions",
    "Producer": "produced the data",
    "Editor": "edited the data",
    "Distributor": "distributes the data",
    "HostingInstitution": "hosts the data",
    "RightsHolder": "owns the rights",
    "Sponsor": "funded the work",
    "RelatedPerson": "related person",
    "ResearchGroup": "research group",
    "Other": "other",
}
DEFAULT_DATACITE_ROLE = "Researcher"
_DATACITE_BY_LOWER = {code.lower(): code for code in DATACITE_ROLES}


def role_vocabulary(title, network, conventions, roles, count):
    """"datacite" for EMSO datasets ("EMSO" in network, Conventions or the
    title) and for datasets whose roles are all DataCite types; "iso"
    otherwise."""
    if any(isinstance(v, str) and "emso" in v.lower() for v in (network, conventions, title)):
        return "datacite"
    entries = [r for r in split_roles(roles, count) if r]
    if entries and all(r.lower() in _DATACITE_BY_LOWER and r.lower() not in _ROLE_BY_LOWER for r in entries):
        return "datacite"
    return "iso"

# ORCID iD, bare or as a link: 0000-0002-1825-0097, https://orcid.org/0000-0002-1825-0097
_ORCID_RE = re.compile(r"^(?:https?://(?:www\.)?orcid\.org/)?(\d{4})-?(\d{4})-?(\d{4})-?(\d{3}[\dX])/?$", re.I)
ORCID_URL = "https://orcid.org/"


def _orcid_check_digit(digits):
    """ISO 7064 MOD 11-2 check character of the first 15 digits."""
    total = 0
    for d in digits:
        total = (total + int(d)) * 2
    result = (12 - total % 11) % 11
    return "X" if result == 10 else str(result)


def normalize_orcid(value):
    """An ORCID iD as 0000-0002-1825-0097 (from the bare iD or its orcid.org
    link); "" when empty, None when it is not a valid ORCID (wrong format or
    check digit)."""
    if not isinstance(value, str) or not value.strip():
        return ""
    match = _ORCID_RE.match(value.strip())
    if not match:
        return None
    groups = [g.upper() for g in match.groups()]
    digits = "".join(groups)
    if _orcid_check_digit(digits[:15]) != digits[15]:
        return None
    return "-".join(groups)


def iso_role(value):
    """The ISO CI_RoleCode for one contributor_role entry: the code itself
    (any case), "author" when missing or not an ISO code."""
    if not isinstance(value, str):
        return DEFAULT_ROLE
    return _ROLE_BY_LOWER.get(value.strip().lower(), DEFAULT_ROLE)


def creator_is_organisation(creator_type):
    """ACDD creator_type "institution" or "group": the creator is not a
    person (creator_name is the name of the organisation)."""
    return isinstance(creator_type, str) and creator_type.strip().lower() in ("institution", "group")


def split_list(value):
    """A ";"-separated attribute as a list of stripped entries ([] when
    missing; ERDDAP gives None, pandas NaN)."""
    if not isinstance(value, str) or not value.strip():
        return []
    return [item.strip() for item in value.split(";")]


def _space_separated_roles(value, count):
    """True for EMSO/OceanSITES contributor_role: no ";" and exactly one
    space-separated word per contributor (DataCite types have no spaces)."""
    return (isinstance(value, str) and ";" not in value and count > 1
            and len(value.split()) == count)


def split_roles(value, count):
    """contributor_role as a list parallel to the count contributors:
    ";"-separated like the other lists, or one word per contributor when
    the dataset separates roles with spaces (EMSO: "DataManager Supervisor
    Researcher"); a single space-separated value that does not match the
    contributors stays one entry."""
    if _space_separated_roles(value, count):
        return value.split()
    return split_list(value)


def role_separator(value, count):
    """The separator to write contributor_role back with: " " for the
    EMSO/OceanSITES space-separated lists, ";" otherwise."""
    return " " if _space_separated_roles(value, count) else ";"


def contributor_rows(names, emails, institutions, roles, orcids=None):
    """One dict per person from the parallel attributes (strings or None):
    name, email, institution, orcid (as written), role (ISO code for the
    menu) and raw_role (the entry as written, kept on save unless the role
    is changed). Entries empty in name, email and institution are dropped."""
    names, emails, institutions, orcids = (
        split_list(v) for v in (names, emails, institutions, orcids))
    roles = split_roles(roles, len(names))
    rows = []
    for i in range(max(len(names), len(emails), len(institutions), 0)):
        def at(items):
            return items[i] if i < len(items) else ""
        row = {"name": at(names), "email": at(emails), "institution": at(institutions),
               "orcid": at(orcids), "raw_role": at(roles)}
        if not (row["name"] or row["email"] or row["institution"]):
            continue
        row["role"] = iso_role(row["raw_role"])
        rows.append(row)
    return rows


# ---- name suggestions -------------------------------------------------------

def _fold(text):
    """Lower case, without accents and extra spaces: "Dòe  A" -> "doe a"."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().split())


def people_in_xml(xml_text):
    """(name, email, institution, orcid) of the creator and the contributors
    of one dataset's XML; orcid is "" when missing or not valid. Entries with
    a comma ("A, B, C" in one badge) are left out: one person per entry."""
    def attr(name):
        try:
            return iso_uuid.get_global_attribute(xml_text, name)
        except Exception:
            return None

    people = []
    creator = (attr("creator_name") or "").strip()
    if creator:
        people.append((creator, (attr("creator_email") or "").strip(), (attr("institution") or "").strip(),
                       normalize_orcid(attr("creator_orcid")) or ""))
    for row in contributor_rows(attr("contributor_name"), attr("contributor_email"),
                                attr("contributor_institution"), None, attr("contributor_orcid")):
        people.append((row["name"], row["email"], row["institution"], normalize_orcid(row["orcid"]) or ""))
    return [p for p in people if p[0] and "," not in p[0]]


def collect_people(xml_texts=(), people_lists=None):
    """Distinct people of many datasets' XMLs (or of lists already taken
    from them with people_in_xml): [{name, email, institution, orcid, count}],
    most used first. The same name in different cases is one person, shown
    as its most used spelling with capitals; each different email of a
    person is its own suggestion."""
    if people_lists is None:
        people_lists = [people_in_xml(text) for text in xml_texts]
    groups = {}
    for listed in people_lists:
        for name, email, institution, orcid in listed:
            key = (_fold(name), email.lower())
            group = groups.setdefault(key, {"names": {}, "institutions": {}, "orcids": {},
                                            "email": email, "count": 0})
            group["names"][name] = group["names"].get(name, 0) + 1
            if institution:
                group["institutions"][institution] = group["institutions"].get(institution, 0) + 1
            if orcid:
                group["orcids"][orcid] = group["orcids"].get(orcid, 0) + 1
            group["count"] += 1

    def best(counts, prefer=lambda s: True):
        if not counts:
            return ""
        return max(counts, key=lambda s: (prefer(s), counts[s]))

    people = []
    for group in groups.values():
        people.append({
            # "mario rossi" is a typing slip, "Mario Rossi" the name
            "name": best(group["names"], prefer=lambda s: s != s.lower()),
            "email": group["email"],
            "institution": best(group["institutions"]),
            "orcid": best(group["orcids"]),
            "count": group["count"],
        })
    people.sort(key=lambda p: (-p["count"], _fold(p["name"])))
    return people


def match_people(people, query, limit=10):
    """People whose name (any word, or the whole name) starts with query,
    ignoring case and accents; nothing for fewer than 3 letters."""
    q = _fold(query)
    if len(q) < 3:
        return []
    found = []
    for p in people:
        name = _fold(p["name"])
        if name.startswith(q) or any(word.startswith(q) for word in re.split(r"[\s\-']+", name)):
            found.append(p)
    return found[:limit]


_DATASET_ID_RE = re.compile(r'<dataset\b[^>]*\bdatasetID="([^"]*)"')
_file_cache = {}   # path -> (mtime, datasetID, people)


def people_in_dir(xml_dir, exclude_dataset_id=None):
    """collect_people over every dataset XML in xml_dir, except the dataset
    exclude_dataset_id (the one being edited). Each file is read again only
    when it changes."""
    lists = []
    paths = glob.glob(os.path.join(xml_dir, "*.xml"))
    for path in paths:
        try:
            mtime = os.path.getmtime(path)
            cached = _file_cache.get(path)
            if not cached or cached[0] != mtime:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                match = _DATASET_ID_RE.search(text)
                cached = (mtime, match.group(1) if match else None, people_in_xml(text))
                _file_cache[path] = cached
        except OSError:
            continue
        if exclude_dataset_id and cached[1] == exclude_dataset_id:
            continue
        lists.append(cached[2])
    for gone in set(_file_cache) - set(paths):
        del _file_cache[gone]
    return collect_people(people_lists=lists)
