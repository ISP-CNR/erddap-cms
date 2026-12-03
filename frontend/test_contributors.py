"""
Tests for contributors.py: roles (contributor_role, ISO CI_RoleCode), the
rows of the edit page's contributors table and the name suggestions taken
from the other datasets' XMLs (api/contributors/suggest).
"""
import os

import pytest

import contributors


def dataset_xml(dataset_id, **atts):
    body = "".join(f'<att name="{k}">{v}</att>' for k, v in atts.items())
    return (f'<dataset type="EDDTableFromAsciiFiles" datasetID="{dataset_id}" active="true">'
            f'<addAttributes>{body}</addAttributes>'
            f'<dataVariable><sourceName>time</sourceName><addAttributes>'
            f'<att name="creator_name">not global</att></addAttributes></dataVariable></dataset>')


@pytest.mark.parametrize("value, expected", [
    ("processor", "processor"),
    (" pointOfContact ", "pointOfContact"),
    ("POINTOFCONTACT", "pointOfContact"),
    ("principalInvestigator", "principalInvestigator"),
    ("DataManager", "author"),      # EMSO, not ISO
    ("", "author"),
    (None, "author"),
    (float("nan"), "author"),
])
def test_iso_role(value, expected):
    assert contributors.iso_role(value) == expected


def test_roles_menu_and_doi_split_cover_every_role():
    roles = set(contributors.ISO_ROLES)
    assert roles == set(contributors.DOI_AUTHOR_ROLES) | set(contributors.DATACITE_CONTRIBUTOR_TYPES)
    assert not set(contributors.DOI_AUTHOR_ROLES) & set(contributors.DATACITE_CONTRIBUTOR_TYPES)


def test_rows_without_role_are_author():
    rows = contributors.contributor_rows("John Doe; Joël Doe", "g@cnr.it; i@cnr.it", "ISP; ISP", None)
    assert [(r["name"], r["email"], r["institution"], r["role"], r["raw_role"]) for r in rows] == [
        ("John Doe", "g@cnr.it", "ISP", "author", ""), ("Joël Doe", "i@cnr.it", "ISP", "author", "")]


def test_rows_keep_raw_non_iso_role():
    rows = contributors.contributor_rows("A; B; C", "a@x.it; b@x.it; c@x.it", "ISP;ISP;ISP",
                                         "DataManager; processor; Researcher")
    assert [(r["role"], r["raw_role"]) for r in rows] == [
        ("author", "DataManager"), ("processor", "processor"), ("author", "Researcher")]


def test_rows_uneven_lists_and_empty_entries():
    rows = contributors.contributor_rows("A; B;", "a@x.it", None, "custodian")
    assert [(r["name"], r["email"], r["institution"], r["role"]) for r in rows] == [
        ("A", "a@x.it", "", "custodian"), ("B", "", "", "author")]
    assert contributors.contributor_rows(None, None, None, None) == []


def test_people_in_xml_creator_and_contributors_global_only():
    xml = dataset_xml("d1", creator_name="Jane Doe", creator_email="t@cnr.it", institution="ISP",
                      contributor_name="John Doe; Joël Doe, Rossi", contributor_email="g@cnr.it; x@cnr.it",
                      contributor_institution="ISP; ISP")
    # the "Joël Doe, Rossi" entry (two people in one) is not suggested
    assert contributors.people_in_xml(xml) == [("Jane Doe", "t@cnr.it", "ISP", ""), ("John Doe", "g@cnr.it", "ISP", "")]


def test_collect_people_merges_case_and_prefers_capitals():
    texts = [
        dataset_xml("d1", contributor_name="john doe", contributor_email="g@cnr.it",
                    contributor_institution="ISP"),
        dataset_xml("d2", contributor_name="John Doe", contributor_email="G@cnr.it",
                    contributor_institution="Institute of Polar Sciences"),
        dataset_xml("d3", contributor_name="John Doe", contributor_email="g@cnr.it",
                    contributor_institution="Institute of Polar Sciences"),
        dataset_xml("d4", creator_name="Jane Doe", creator_email="t@cnr.it", institution="ISP"),
    ]
    people = contributors.collect_people(texts)
    assert people[0] == {"name": "John Doe", "email": "g@cnr.it",
                         "institution": "Institute of Polar Sciences", "orcid": "", "count": 3}
    assert people[1]["name"] == "Jane Doe"


def test_match_people_needs_three_letters_and_matches_words():
    people = [{"name": "John Doe", "email": "g", "institution": "", "count": 1},
              {"name": "Joël Doe", "email": "i", "institution": "", "count": 1}]
    assert contributors.match_people(people, "gi") == []
    assert [p["name"] for p in contributors.match_people(people, "joh")] == ["John Doe"]
    assert [p["name"] for p in contributors.match_people(people, "JOHN")] == ["John Doe"]
    assert [p["name"] for p in contributors.match_people(people, "joel")] == ["Joël Doe"]
    assert contributors.match_people(people, "lio") == []   # word starts only


def test_people_in_dir_excludes_edited_dataset_and_rereads_changes(tmp_path):
    (tmp_path / "a.xml").write_text(dataset_xml("aaa", creator_name="Jane Doe",
                                                 creator_email="t@cnr.it", institution="ISP"))
    (tmp_path / "b.xml").write_text(dataset_xml("bbb", creator_name="John Doe",
                                                 creator_email="g@cnr.it", institution="ISP"))
    names = lambda exclude=None: [p["name"] for p in contributors.people_in_dir(str(tmp_path), exclude)]
    assert sorted(names()) == ["Jane Doe", "John Doe"]
    assert names("aaa") == ["John Doe"]
    # file changed: read again
    b = tmp_path / "b.xml"
    b.write_text(dataset_xml("bbb", creator_name="Joël Doe", creator_email="i@cnr.it", institution="ISP"))
    os.utime(b, (os.path.getmtime(b) + 5,) * 2)
    assert names("aaa") == ["Joël Doe"]
    b.unlink()
    assert names("aaa") == []


@pytest.mark.parametrize("value, expected", [
    ("0000-0002-1825-0097", "0000-0002-1825-0097"),
    ("https://orcid.org/0000-0002-1825-0097", "0000-0002-1825-0097"),
    ("http://www.orcid.org/0000-0002-1825-0097/", "0000-0002-1825-0097"),
    ("0000000218250097", "0000-0002-1825-0097"),
    ("0000-0002-1694-233x", "0000-0002-1694-233X"),   # check digit X
    ("0000-0002-1825-0098", None),                    # wrong check digit
    ("0000-0002-1825-009", None),
    ("https://example.org/0000-0002-1825-0097", None),
    ("", ""),
    (None, ""),
])
def test_normalize_orcid(value, expected):
    assert contributors.normalize_orcid(value) == expected


def test_rows_and_people_carry_orcid():
    rows = contributors.contributor_rows("A; B", "a@x.it; b@x.it", "ISP; ISP", None, "; 0000-0002-1825-0097")
    assert [r["orcid"] for r in rows] == ["", "0000-0002-1825-0097"]
    xml = dataset_xml("d1", creator_name="Jane Doe", creator_email="t@cnr.it", institution="ISP",
                      creator_orcid="https://orcid.org/0000-0002-1694-233X",
                      contributor_name="A; B", contributor_email="a@x.it; b@x.it",
                      contributor_institution="ISP; ISP", contributor_orcid="0000-0002-1825-0098; 0000-0002-1825-0097")
    # a wrong ORCID is not suggested
    assert [p[3] for p in contributors.people_in_xml(xml)] == ["0000-0002-1694-233X", "", "0000-0002-1825-0097"]
    people = contributors.collect_people([xml, dataset_xml("d2", contributor_name="B", contributor_email="b@x.it",
                                                           contributor_institution="ISP")])
    assert next(p for p in people if p["name"] == "B")["orcid"] == "0000-0002-1825-0097"


@pytest.mark.parametrize("value, expected", [
    ("institution", True), (" Institution ", True), ("group", True),
    ("person", False), ("position", False), ("", False), (None, False),
])
def test_creator_is_organisation(value, expected):
    assert contributors.creator_is_organisation(value) is expected


# ---- EMSO/OceanSITES: contributor_role separated by spaces

EMSO_NAMES = "Francesco Paladini de Mendoza;Stefano Miserocchi;Leonardo Langone;Patrizia Giordano;Alessio Nogarotto"
EMSO_ROLES = "DataManager Supervisor Supervisor Researcher Researcher"


def test_split_roles_space_separated_one_per_contributor():
    assert contributors.split_roles(EMSO_ROLES, 5) == [
        "DataManager", "Supervisor", "Supervisor", "Researcher", "Researcher"]
    assert contributors.role_separator(EMSO_ROLES, 5) == " "


def test_split_roles_semicolons_and_mismatches_unchanged():
    assert contributors.split_roles("author;custodian", 2) == ["author", "custodian"]
    assert contributors.role_separator("author;custodian", 2) == ";"
    # words not matching the contributors: one entry, as before
    assert contributors.split_roles("DataManager Supervisor", 3) == ["DataManager Supervisor"]
    assert contributors.split_roles("author", 1) == ["author"]
    assert contributors.split_roles(None, 2) == []


def test_contributor_rows_emso_roles_per_person():
    rows = contributors.contributor_rows(
        EMSO_NAMES, "a@x.it;b@x.it;c@x.it;d@x.it;e@x.it", "ISP;ISP;ISP;ISP;ISP", EMSO_ROLES)
    assert [r["raw_role"] for r in rows] == [
        "DataManager", "Supervisor", "Supervisor", "Researcher", "Researcher"]
    assert {r["role"] for r in rows} == {"author"}


# ---- role vocabulary: DataCite for EMSO datasets, ISO otherwise

def test_role_vocabulary_emso_signals():
    v = contributors.role_vocabulary
    assert v("EMSO BB 567 SBE56", None, None, None, 0) == "datacite"
    assert v("Temperature records", "EMSO-ERIC", None, None, 0) == "datacite"
    assert v("Temperature records", None, "OceanSITES EMSO CF-1.8", None, 0) == "datacite"
    assert v("Snow height at Gruvebadet", None, "CF-1.6, ACDD-1.3", None, 0) == "iso"


def test_role_vocabulary_from_existing_roles():
    v = contributors.role_vocabulary
    assert v("x", None, None, EMSO_ROLES, 5) == "datacite"
    assert v("x", None, None, "author;custodian", 2) == "iso"
    # mixed or unknown values: ISO, as before
    assert v("x", None, None, "author;Researcher", 2) == "iso"
    assert v("x", None, None, "", 0) == "iso"
