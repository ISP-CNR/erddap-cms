"""
Tests for linking GCMD keywords to GeoNetwork's GCMD thesaurus (gcmd.match_concepts).

GCMD repeats the same label in several branches (SALINITY is under Oceans >
Salinity/Density, Oceans > Sea Ice, Cryosphere > Sea Ice...): a keyword must
be linked to the concept with the same full path, not the first label match.
"""
import gcmd

BASE = "https://gcmdservices.gsfc.nasa.gov/kms/concept/"

RDF = f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:skos="http://www.w3.org/2004/02/skos/core#">
  <skos:Concept rdf:about="root" xml:base="{BASE}"><skos:prefLabel xml:lang="en">Science Keywords</skos:prefLabel></skos:Concept>
  <skos:Concept rdf:about="es" xml:base="{BASE}"><skos:prefLabel xml:lang="en">EARTH SCIENCE</skos:prefLabel><skos:broader rdf:resource="root"/></skos:Concept>
  <skos:Concept rdf:about="oc" xml:base="{BASE}"><skos:prefLabel xml:lang="en">OCEANS</skos:prefLabel><skos:broader rdf:resource="es"/></skos:Concept>
  <skos:Concept rdf:about="si" xml:base="{BASE}"><skos:prefLabel xml:lang="en">SEA ICE</skos:prefLabel><skos:broader rdf:resource="oc"/></skos:Concept>
  <skos:Concept rdf:about="sal-ice" xml:base="{BASE}"><skos:prefLabel xml:lang="en">SALINITY</skos:prefLabel><skos:broader rdf:resource="si"/></skos:Concept>
  <skos:Concept rdf:about="sd" xml:base="{BASE}"><skos:prefLabel xml:lang="en">SALINITY/DENSITY</skos:prefLabel><skos:broader rdf:resource="oc"/></skos:Concept>
  <skos:Concept rdf:about="sal-ocean" xml:base="{BASE}"><skos:prefLabel xml:lang="en">SALINITY</skos:prefLabel><skos:broader rdf:resource="sd"/></skos:Concept>
  <skos:Concept rdf:about="at" xml:base="{BASE}"><skos:prefLabel xml:lang="en">ATMOSPHERE</skos:prefLabel><skos:broader rdf:resource="es"/></skos:Concept>
  <skos:Concept rdf:about="att" xml:base="{BASE}"><skos:prefLabel xml:lang="en">ATMOSPHERIC TEMPERATURE</skos:prefLabel><skos:broader rdf:resource="at"/></skos:Concept>
  <skos:Concept rdf:about="st" xml:base="{BASE}"><skos:prefLabel xml:lang="en">SURFACE TEMPERATURE</skos:prefLabel><skos:broader rdf:resource="att"/></skos:Concept>
  <skos:Concept rdf:about="airt" xml:base="{BASE}"><skos:prefLabel xml:lang="en">AIR TEMPERATURE</skos:prefLabel><skos:broader rdf:resource="st"/></skos:Concept>
</rdf:RDF>""".encode()


def index():
  return gcmd.parse_thesaurus(RDF)


def test_full_path_picks_the_right_branch():
  found = gcmd.match_concepts(["Earth Science > Oceans > Salinity/Density > Salinity"], *index())
  assert found == {"Earth Science > Oceans > Salinity/Density > Salinity": ("SALINITY", BASE + "sal-ocean")}


def test_moved_keyword_uses_the_only_concept_with_that_label():
  # ERDDAP's older GCMD list has Air Temperature directly under Atmospheric Temperature
  k = "Earth Science > Atmosphere > Atmospheric Temperature > Air Temperature"
  assert gcmd.match_concepts([k], *index()) == {k: ("AIR TEMPERATURE", BASE + "airt")}


def test_ambiguous_or_unknown_keywords_are_not_linked():
  keywords = [
    "Earth Science > Cryosphere > Sea Ice > Salinity",  # path not there, label in 2 branches
    "SALINITY",  # bare label in 2 branches
    "Earth Science > Atmosphere > Atmospheric Temperature > Surface Air Temperature",
  ]
  assert gcmd.match_concepts(keywords, *index()) == {}
