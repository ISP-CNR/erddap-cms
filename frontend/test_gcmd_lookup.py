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


# --- the picker list comes from GeoNetwork's thesaurus ---------------------

ORPHAN_RDF = RDF.replace(b"</rdf:RDF>", f"""
  <skos:Concept rdf:about="hum" xml:base="{BASE}"><skos:prefLabel xml:lang="en">HUMIDITY</skos:prefLabel><skos:broader rdf:resource="missing-parent"/></skos:Concept>
</rdf:RDF>""".encode())

ERDDAP_LIST = [
  "Earth Science > Atmosphere > Atmospheric Temperature > Air Temperature",
  "Earth Science > Atmosphere > Atmospheric Water Vapor > Humidity",
  "Earth Science > Oceans > Salinity/Density > Salinity",
]


def with_geonetwork(monkeypatch, rdf=ORPHAN_RDF):
  idx = gcmd.parse_thesaurus(rdf)
  monkeypatch.setattr(gcmd, "_geonetwork_index", lambda: idx)
  monkeypatch.setattr(gcmd, "erddap_gcmd_keywords", lambda: ERDDAP_LIST)
  gcmd._paths_cache.clear()
  gcmd._terms_cache.clear()
  return idx


def test_picker_lists_geonetwork_paths_written_like_erddap(monkeypatch):
  with_geonetwork(monkeypatch)
  keywords = gcmd.gcmd_keywords()
  assert "Earth Science > Atmosphere > Atmospheric Temperature > Surface Temperature > Air Temperature" in keywords
  assert "Earth Science > Oceans > Sea Ice > Salinity" in keywords
  # ERDDAP's older path is not offered any more
  assert "Earth Science > Atmosphere > Atmospheric Temperature > Air Temperature" not in keywords


def test_concept_without_parent_gets_erddap_path(monkeypatch):
  with_geonetwork(monkeypatch)
  assert "Earth Science > Atmosphere > Atmospheric Water Vapor > Humidity" in gcmd.gcmd_keywords()


def test_erddap_path_converted_to_geonetwork_path(monkeypatch):
  with_geonetwork(monkeypatch)
  assert gcmd.to_geonetwork_path("Earth Science > Atmosphere > Atmospheric Temperature > Air Temperature") == \
    "Earth Science > Atmosphere > Atmospheric Temperature > Surface Temperature > Air Temperature"
  assert gcmd.to_geonetwork_path("SALINITY") is None  # two branches


def test_old_and_new_paths_are_both_gcmd(monkeypatch):
  with_geonetwork(monkeypatch)
  assert gcmd.is_gcmd("Earth Science > Atmosphere > Atmospheric Temperature > Air Temperature")
  assert gcmd.is_gcmd("Earth Science > Atmosphere > Atmospheric Temperature > Surface Temperature > Air Temperature")
  assert not gcmd.is_gcmd("temperature")


def test_without_geonetwork_the_erddap_list_is_used(monkeypatch):
  monkeypatch.setattr(gcmd, "_geonetwork_index", lambda: ({}, {}))
  monkeypatch.setattr(gcmd, "erddap_gcmd_keywords", lambda: ERDDAP_LIST)
  gcmd._terms_cache.clear()
  assert gcmd.gcmd_keywords() == ERDDAP_LIST
  assert gcmd.to_geonetwork_path(ERDDAP_LIST[0]) == ERDDAP_LIST[0]


def test_topic_standard_names_drop_coordinates_and_flags():
    names = ["time", "depth", "eastward_sea_water_velocity", "aggregate_quality_flag",
             "quality control flags", "sea_water_temperature", "quality_flag", "latitude",
             "longitude", "platform_id", "status_flag"]
    assert gcmd.topic_standard_names(names) == ["eastward_sea_water_velocity", "sea_water_temperature"]


def _dataset(keywords, extra_atts=(), source_atts=()):
  atts = [{"@name": "keywords", "#text": keywords}] + [{"@name": n, "#text": v} for n, v in extra_atts]
  dataset = {"addAttributes": {"att": atts},
             "dataVariable": [{"sourceName": "sea_water_temperature", "destinationName": "sea_water_temperature"}]}
  if source_atts:
    dataset["sourceAttributes"] = {"att": [{"@name": n, "#text": v} for n, v in source_atts]}
  return dataset


EMSO_KEYWORDS = "E2M3A, EARTH SCIENCE > OCEANS > OCEAN TEMPERATURE > WATER TEMPERATURE, mooring, sea_water_temperature"
EMSO_URIS = ("https://w3id.org/earthsemantics/OSO#E2M3A "
             "https://gcmd.earthdata.nasa.gov/kms/concept/46206e8c-8def-406f-9e62-da4e74633a58 "
             "http://vocab.nerc.ac.uk/collection/L06/current/48/ "
             "http://vocab.nerc.ac.uk/collection/P07/current/CFSN0335/")


def test_keywords_with_uris_are_left_as_they_are(monkeypatch):
  with_geonetwork(monkeypatch)
  # each keyword is paired by position with a URI: nothing may be dropped or rewritten
  assert gcmd.reduce_generated_keywords(_dataset(EMSO_KEYWORDS, [("keywords_uri", EMSO_URIS)])) is None
  # GenerateDatasetsXml may leave keywords_uri only among the file's own attributes
  assert gcmd.reduce_generated_keywords(_dataset(EMSO_KEYWORDS, source_atts=[("keywords_uri", EMSO_URIS)])) is None


def test_keywords_without_uris_are_still_reduced(monkeypatch):
  with_geonetwork(monkeypatch)
  reduced = gcmd.reduce_generated_keywords(_dataset(EMSO_KEYWORDS, [("keywords_uri", "  ")]))
  assert reduced is not None and "sea_water_temperature" not in reduced
