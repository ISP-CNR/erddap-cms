"""
Tests for the dataset creator: ACDD creator_type in the ISO 19139 export
(ISO19139.set_creator / set_party_name) and the "one creator" rule on save
(creator.creator_name_error).
"""
import os
import sys
import types

import pytest
import xmltodict

sys.modules.setdefault("main", types.SimpleNamespace(app=None))
os.environ.setdefault("GEONETWORK_URL", "https://metadata.iadc.cnr.it/geonetwork")
import ISO19139 as iso_module  # noqa: E402
from creator import creator_kind, creator_name_error  # noqa: E402

iso_module.filepath = os.path.join(os.path.dirname(__file__), "static", "xml", "iso19139.xml")

REC = "c3d19249-3ba3-491b-acc8-1b7f55a15d5a"
ISP = "Italian National Research Council - Institute of Polar Sciences"


def parties(m):
    """metadata contact, then every resource pointOfContact, as (keys, values)."""
    md = m.mydict["gmd:MD_Metadata"]
    result = [md["gmd:contact"]["gmd:CI_ResponsibleParty"]]
    pocs = md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"]
    result += [p["gmd:CI_ResponsibleParty"] for p in pocs]
    return result


def text(party, key):
    node = party.get(key)
    return node["gco:CharacterString"] if node else None


def role(party):
    return party["gmd:role"]["gmd:CI_RoleCode"]["@codeListValue"]


def exported(creator_type, contributors=()):
    m = iso_module.ISO19139(REC)
    m.set_creator("CREATOR", "creator@cnr.it", ISP, creator_type)
    for name, email, org in contributors:
        m.addPoC(name, email, org)
    m.drop_unused_contributor_poc()
    return m


class TestCreatorKind:
    @pytest.mark.parametrize("value, kind", [
        ("person", "person"), ("Person", "person"), ("", "person"), (None, "person"),
        (float("nan"), "person"), ("something else", "person"),
        ("institution", "organisation"), (" Institution ", "organisation"),
        ("group", "organisation"), ("position", "position"),
    ])
    def test_kind(self, value, kind):
        assert creator_kind(value) == kind


class TestCreatorNameError:
    @pytest.mark.parametrize("name, email", [
        ("Jim Doe", "jim.doe@example.org"),
        ("Italian National Research Council - Institute of Polar Sciences", ""),
        ("", ""), (None, None),
    ])
    def test_one_creator(self, name, email):
        assert creator_name_error(name, email) is None

    def test_several_names(self):
        error = creator_name_error("Jill Doe; Jack Doe", "a@cnr.it")
        assert "creator_name" in error and "contributor_name" in error

    def test_several_emails(self):
        error = creator_name_error("Jill Doe", "a@cnr.it; e@cnr.it")
        assert "creator_email" in error


class TestSetCreator:
    @pytest.mark.parametrize("creator_type", ["person", None, ""])
    def test_person(self, creator_type):
        contact, pi, author = parties(exported(creator_type))
        for party in (contact, pi, author):
            assert text(party, "gmd:individualName") == "CREATOR"
            assert text(party, "gmd:organisationName") == ISP
            assert "gmd:positionName" not in party
        assert (role(pi), role(author)) == ("principalInvestigator", "author")

    @pytest.mark.parametrize("creator_type", ["institution", "group"])
    def test_organisation_is_not_a_person(self, creator_type):
        contact, pi, author = parties(exported(creator_type))
        for party in (contact, pi, author):
            assert "gmd:individualName" not in party
            assert text(party, "gmd:organisationName") == "CREATOR"
            email = party["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]
            assert email["gmd:electronicMailAddress"]["gco:CharacterString"] == "creator@cnr.it"
        # still the principal investigator and the first author
        assert (role(pi), role(author)) == ("principalInvestigator", "author")

    def test_position(self):
        contact, pi, author = parties(exported("position"))
        for party in (contact, pi, author):
            assert "gmd:individualName" not in party
            assert text(party, "gmd:positionName") == "CREATOR"
            assert text(party, "gmd:organisationName") == ISP
            # ISO element order: organisationName, positionName, contactInfo, role
            keys = list(party)
            assert keys.index("gmd:organisationName") < keys.index("gmd:positionName") < keys.index("gmd:contactInfo")

    def test_contributors_stay_people(self):
        m = exported("institution", [("Jim Doe", "s@cnr.it", ISP)])
        names = [(text(p, "gmd:individualName"), text(p, "gmd:organisationName"), role(p))
                 for p in parties(m)[1:]]
        assert names == [(None, "CREATOR", "principalInvestigator"),
                         (None, "CREATOR", "author"),
                         ("Jim Doe", ISP, "author")]

    def test_no_creator_no_author(self):
        m = iso_module.ISO19139(REC)
        m.set_creator("", "", ISP, "institution")
        m.addPoC("Jim Doe", "s@cnr.it", ISP)
        m.drop_unused_contributor_poc()
        authors = [p for p in parties(m)[1:] if role(p) == "author"]
        assert [text(p, "gmd:individualName") for p in authors] == ["Jim Doe"]

    def test_xml_has_no_empty_person(self):
        m = exported("institution")
        xml = xmltodict.unparse(m.mydict, full_document=False)
        assert "<gmd:individualName>" not in xml
        assert xml.count("<gmd:organisationName><gco:CharacterString>CREATOR</gco:CharacterString>") == 3


class TestCreatorWithContributorRoles:
    # creator_type together with the contributors editor (roles, ORCID)
    ORCID = "0000-0002-1825-0097"

    def export(self, creator_type, orcid=None):
        m = iso_module.ISO19139(REC)
        m.set_creator("CREATOR", "creator@cnr.it", ISP, creator_type, orcid=orcid)
        m.addPoC("Doe, John", "g@cnr.it", ISP, "processor", orcid=self.ORCID)
        m.addPoC("", "", ISP, "custodian")   # an organisation as contributor
        m.drop_unused_contributor_poc()
        return parties(m)

    def test_person_creator_orcid_on_pi_and_author_not_on_contact(self):
        contact, pi, author, processor, custodian = self.export("person", self.ORCID)
        assert text(contact, "gmd:individualName") == "CREATOR"
        link = {"@xlink:href": f"https://orcid.org/{self.ORCID}", "#text": "CREATOR"}
        assert pi["gmd:individualName"]["gmx:Anchor"] == link
        assert author["gmd:individualName"]["gmx:Anchor"] == link
        assert (role(author), role(processor), role(custodian)) == ("author", "processor", "custodian")
        assert processor["gmd:individualName"]["gmx:Anchor"]["#text"] == "Doe, John"
        assert "gmd:individualName" not in custodian and text(custodian, "gmd:organisationName") == ISP

    def test_institution_creator_is_an_organisation_with_roles_kept(self):
        contact, pi, author, processor, custodian = self.export("institution")
        for party in (contact, pi, author):
            assert "gmd:individualName" not in party
            assert text(party, "gmd:organisationName") == "CREATOR"
        assert role(pi) == "principalInvestigator" and role(author) == "author"
        assert role(processor) == "processor"
