"""
Tests for the stable ISO 19139 record UUID (iso_uuid.py): reuse of the stored
UUID, adoption of an existing GeoNetwork record, the link check and the
manual-entry normalization. GeoNetwork is faked with a patched requests.post.
"""
from unittest.mock import patch, MagicMock

import pytest
import requests
import xmltodict

import iso_uuid

ERDDAP = "https://data.iadc.cnr.it"
GN = "https://metadata.iadc.cnr.it/geonetwork"
DS = "b041b7f8-f46e-4327-bad5-5342ec5743d0"
REC = "c3d19249-3ba3-491b-acc8-1b7f55a15d5a"


def gn_hit(record_uuid, *urls, title=None):
    source = {"uuid": record_uuid, "link": [{"urlObject": {"default": u}} for u in urls]}
    if title:
        source["resourceTitleObject"] = {"default": title}
    return {"_source": source}


def fake_gn(hits):
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"hits": {"hits": hits}}
    return patch("iso_uuid.requests.post", return_value=response)


class TestLinksToDataset:
    @pytest.mark.parametrize("url", [
        f"{ERDDAP}/erddap/tabledap/{DS}",
        f"{ERDDAP}/erddap/tabledap/{DS}.html",
        f"{ERDDAP}/erddap/tabledap/{DS}.nc",
        f"{ERDDAP}/erddap/griddap/{DS}.csv?time",
        f"{ERDDAP}/erddap/info/{DS}/index.html",
        f"http://data.iadc.cnr.it/erddap/tabledap/{DS}",
    ])
    def test_matches(self, url):
        assert iso_uuid.links_to_dataset(url, ERDDAP, DS)

    @pytest.mark.parametrize("url", [
        f"{ERDDAP}/erddap/tabledap/{DS}_extra",
        f"{ERDDAP}/erddap/tabledap/other{DS}",
        f"https://other.host/erddap/tabledap/{DS}",
        f"{GN}/srv/api/records/{DS}",
        f"{ERDDAP}/erddap/search/index.html?searchFor={DS}",
        "",
        None,
    ])
    def test_rejects(self, url):
        assert not iso_uuid.links_to_dataset(url, ERDDAP, DS)


class TestFindGnRecords:
    def test_one_record(self):
        with fake_gn([gn_hit(REC, f"{GN}/srv/api/records/{REC}",
                             f"{ERDDAP}/erddap/tabledap/{DS}")]) as post:
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC]
        assert post.call_args.args[0] == f"{GN}/srv/api/search/records/_search"
        should = post.call_args.kwargs["json"]["query"]["bool"]["should"]
        assert {"prefix": {"linkUrl": f"{ERDDAP}/erddap/tabledap/{DS}"}} in should
        assert {"prefix": {"linkUrl": f"http://data.iadc.cnr.it/erddap/files/{DS}"}} in should

    def test_text_mention_without_link_is_ignored(self):
        with fake_gn([gn_hit(REC, f"{GN}/srv/api/records/{REC}")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == []

    def test_files_link_counts(self):
        with fake_gn([gn_hit(REC, f"{ERDDAP}/erddap/files/{DS}/")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC]

    def test_collection_record_dropped(self):
        # "MDI Mooring" links every dataset of the mooring (IADC ac4adff6)
        collection = "ac4adff6-2fe7-4bee-ac04-29c692d5a288"
        with fake_gn([gn_hit(REC, f"{ERDDAP}/erddap/tabledap/{DS}", "https://doi.org/10.53132/X.52"),
                      gn_hit(collection, f"{ERDDAP}/erddap/tabledap/{DS}",
                             f"{ERDDAP}/erddap/tabledap/5lewcb")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC]

    def test_record_with_files_dir_link_is_not_a_collection(self):
        # a record linking tabledap/<id> and files/<other dir name>/ still
        # counts as a record of this dataset alone (DOI wins over the copy)
        old = "ec33ff69-6338-44cc-8673-05ed48bc579f"
        with fake_gn([gn_hit(REC, f"{ERDDAP}/erddap/files/f41d736ede4647aebed530383507ac3c/",
                             f"{ERDDAP}/erddap/tabledap/{DS}", f"https://doi.org/10.71761/{REC}"),
                      gn_hit(old, f"{ERDDAP}/erddap/tabledap/{DS}")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC]

    def aerosol_hits(self):
        # IADC aerosol_optical_gvb_2022: ec33ff69 is the dataset's record,
        # 942bef94 the BETHA-NyA project record linking the same data, with DOI
        own = "ec33ff69-6338-44cc-8673-05ed48bc579f"
        project = "942bef94-6eb7-4c4a-a71b-4b534e808cf9"
        hits = [gn_hit(project, f"{ERDDAP}/erddap/tabledap/{DS}.html",
                       f"{ERDDAP}/erddap/files/f41d736ede4647aebed530383507ac3c/",
                       f"https://doi.org/10.71761/{project}", title="Drivers of aerosol variability"),
                gn_hit(own, f"{ERDDAP}/erddap/tabledap/{DS}",
                       title="Aerosol absorption (AE33 aethalometer)  and scattering")]
        return own, project, hits

    def test_info_url_wins_over_doi(self):
        own, project, hits = self.aerosol_hits()
        with fake_gn(hits):
            assert iso_uuid.find_gn_records(
                GN, ERDDAP, DS, info_url=f"{GN}/srv/api/records/{own}") == [own]

    def test_title_wins_over_doi(self):
        own, project, hits = self.aerosol_hits()
        with fake_gn(hits):
            assert iso_uuid.find_gn_records(
                GN, ERDDAP, DS, title="aerosol absorption (AE33 aethalometer) and scattering") == [own]

    def test_nan_hints_ignored(self):
        own, project, hits = self.aerosol_hits()
        with fake_gn(hits):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS, info_url=float("nan"),
                                            title=float("nan")) == [project]

    def test_without_hints_doi_wins(self):
        own, project, hits = self.aerosol_hits()
        with fake_gn(hits):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [project]

    def test_collection_record_only_is_not_adopted(self):
        # IADC amspmf: the only record is "ORCA-2020", linking several
        # datasets; adopting it would overwrite the collection on import
        collection = "0e110925-1f3d-4013-b048-e5a47ca3be6f"
        with fake_gn([gn_hit(collection, f"{ERDDAP}/erddap/tabledap/{DS}",
                             f"{ERDDAP}/erddap/tabledap/5lewcb", title="ORCA-2020")]):
            found = iso_uuid.find_gn_records(GN, ERDDAP, DS)
        assert found == []
        assert found.shared == [(collection, "ORCA-2020")]

    def test_duplicate_without_doi_dropped(self):
        # NADC snow density: 389e77f8 (DOI) + e4d2683f (re-import, no DOI)
        dup = "e4d2683f-1633-4fdc-8b9b-3600004fb03e"
        with fake_gn([gn_hit(dup, f"{ERDDAP}/erddap/tabledap/{DS}"),
                      gn_hit(REC, f"{ERDDAP}/erddap/tabledap/{DS}",
                             f"https://doi.org/10.71761/{REC}")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC]

    def test_duplicates_without_doi_stay_ambiguous(self):
        # NADC domec_sp02: two records, neither with a DOI -> admin decides
        dup = "e294e653-3024-4a7a-b741-29f2af061a01"
        with fake_gn([gn_hit(REC, f"{ERDDAP}/erddap/tabledap/{DS}"),
                      gn_hit(dup, f"{ERDDAP}/erddap/tabledap/{DS}")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC, dup]

    def test_several_records(self):
        other = "2b9cf1c7-7b14-4c10-89e8-99efcf800945"
        with fake_gn([gn_hit(REC, f"{ERDDAP}/erddap/tabledap/{DS}"),
                      gn_hit(other, f"{ERDDAP}/erddap/tabledap/{DS}.nc")]):
            assert iso_uuid.find_gn_records(GN, ERDDAP, DS) == [REC, other]

    def test_network_error(self):
        with patch("iso_uuid.requests.post", side_effect=requests.ConnectionError("down")):
            with pytest.raises(iso_uuid.GeoNetworkUnavailable):
                iso_uuid.find_gn_records(GN, ERDDAP, DS)

    def test_bad_answer(self):
        response = MagicMock()
        response.raise_for_status.return_value = None
        response.json.side_effect = ValueError("not json")
        with patch("iso_uuid.requests.post", return_value=response):
            with pytest.raises(iso_uuid.GeoNetworkUnavailable):
                iso_uuid.find_gn_records(GN, ERDDAP, DS)


class TestResolveIsoUuid:
    def test_stored_uuid_is_reused_without_lookup(self):
        lookup = MagicMock()
        assert iso_uuid.resolve_iso_uuid(REC, lookup) == (REC, False)
        lookup.assert_not_called()

    def test_existing_gn_record_is_adopted(self):
        assert iso_uuid.resolve_iso_uuid(None, lambda: [REC]) == (REC, True)

    def test_no_record_gives_new_uuid(self):
        value, is_new = iso_uuid.resolve_iso_uuid(None, lambda: [])
        assert is_new and iso_uuid.UUID_RE.match(value)

    def test_several_records_stop_the_export(self):
        with pytest.raises(iso_uuid.AmbiguousRecord) as e:
            iso_uuid.resolve_iso_uuid(None, lambda: [REC, "x"])
        assert e.value.uuids == [REC, "x"]

    def test_shared_record_only_needs_confirmation(self):
        found = iso_uuid.Found()
        found.shared = [("0e110925", "ORCA-2020")]
        with pytest.raises(iso_uuid.SharedRecordOnly) as e:
            iso_uuid.resolve_iso_uuid(None, lambda: found)
        assert e.value.shared == [("0e110925", "ORCA-2020")]
        value, is_new = iso_uuid.resolve_iso_uuid(None, lambda: found, confirm_new=True)
        assert is_new and iso_uuid.UUID_RE.match(value)

    def test_lookup_failure_propagates(self):
        def down():
            raise iso_uuid.GeoNetworkUnavailable("down")
        with pytest.raises(iso_uuid.GeoNetworkUnavailable):
            iso_uuid.resolve_iso_uuid(None, down)

    def test_second_export_reuses_first(self):
        stored = None
        first, is_new = iso_uuid.resolve_iso_uuid(stored, lambda: [])
        assert is_new
        stored = first
        assert iso_uuid.resolve_iso_uuid(stored, lambda: []) == (first, False)


class TestNormalizeUuid:
    def test_bare(self):
        assert iso_uuid.normalize_uuid(f"  {REC.upper()} ") == REC

    def test_record_link(self):
        assert iso_uuid.normalize_uuid(f"{GN}/srv/api/records/{REC}/") == REC

    def test_doi_link(self):
        assert iso_uuid.normalize_uuid(f"https://doi.org/10.71761/{REC}") == REC

    def test_empty_clears(self):
        assert iso_uuid.normalize_uuid("") is None
        assert iso_uuid.normalize_uuid(None) is None

    def test_garbage(self):
        with pytest.raises(ValueError):
            iso_uuid.normalize_uuid("not-a-uuid")


# ---- carry-over of what GN curators added (keywords, associations, parent)

import sys
import types

sys.modules.setdefault("main", types.SimpleNamespace(app=None))
os_environ = __import__("os").environ
os_environ.setdefault("GEONETWORK_URL", GN)
import ISO19139 as iso_module  # noqa: E402

iso_module.filepath = __import__("os").path.join(
    __import__("os").path.dirname(__file__), "static", "xml", "iso19139.xml")

EXISTING = f"""<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd"
    xmlns:gco="http://www.isotc211.org/2005/gco" xmlns:gmx="http://www.isotc211.org/2005/gmx"
    xmlns:xlink="http://www.w3.org/1999/xlink">
  <gmd:fileIdentifier><gco:CharacterString>{REC}</gco:CharacterString></gmd:fileIdentifier>
  <gmd:parentIdentifier><gco:CharacterString>parent-uuid</gco:CharacterString></gmd:parentIdentifier>
  <gmd:identificationInfo><gmd:MD_DataIdentification>
    <gmd:citation><gmd:CI_Citation>
      <gmd:title><gco:CharacterString>t</gco:CharacterString></gmd:title>
      <gmd:identifier><gmd:MD_Identifier><gmd:code>
        <gmx:Anchor xlink:href="https://doi.org/10.71761/{REC}">10.71761/{REC}</gmx:Anchor>
      </gmd:code></gmd:MD_Identifier></gmd:identifier>
    </gmd:CI_Citation></gmd:citation>
    <gmd:descriptiveKeywords><gmd:MD_Keywords>
      <gmd:keyword><gco:CharacterString>sea_water_temperature</gco:CharacterString></gmd:keyword>
    </gmd:MD_Keywords></gmd:descriptiveKeywords>
    <gmd:descriptiveKeywords><gmd:MD_Keywords>
      <gmd:keyword><gco:CharacterString>SNOW DEPTH</gco:CharacterString></gmd:keyword>
      <gmd:thesaurusName><gmd:CI_Citation><gmd:title><gco:CharacterString>GCMD - Science Keywords</gco:CharacterString></gmd:title></gmd:CI_Citation></gmd:thesaurusName>
    </gmd:MD_Keywords></gmd:descriptiveKeywords>
    <gmd:aggregationInfo><gmd:MD_AggregateInformation>
      <gmd:aggregateDataSetIdentifier><gmd:MD_Identifier><gmd:code><gco:CharacterString>other-uuid</gco:CharacterString></gmd:code></gmd:MD_Identifier></gmd:aggregateDataSetIdentifier>
    </gmd:MD_AggregateInformation></gmd:aggregationInfo>
  </gmd:MD_DataIdentification></gmd:identificationInfo>
  <gmd:distributionInfo><gmd:MD_Distribution><gmd:transferOptions><gmd:MD_DigitalTransferOptions>
    <gmd:onLine><gmd:CI_OnlineResource>
      <gmd:linkage><gmd:URL>{GN}/srv/api/records/{REC}</gmd:URL></gmd:linkage>
      <gmd:protocol><gco:CharacterString>WWW:LINK-1.0-http--link</gco:CharacterString></gmd:protocol>
    </gmd:CI_OnlineResource></gmd:onLine>
    <gmd:onLine><gmd:CI_OnlineResource>
      <gmd:linkage><gmd:URL>https://www.researchinsvalbard.no/project/6622</gmd:URL></gmd:linkage>
    </gmd:CI_OnlineResource></gmd:onLine>
    <gmd:onLine><gmd:CI_OnlineResource>
      <gmd:linkage><gmd:URL>https://doi.org/10.71761/{REC}</gmd:URL></gmd:linkage>
      <gmd:protocol><gco:CharacterString>DOI</gco:CharacterString></gmd:protocol>
    </gmd:CI_OnlineResource></gmd:onLine>
  </gmd:MD_DigitalTransferOptions></gmd:transferOptions></gmd:MD_Distribution></gmd:distributionInfo>
</gmd:MD_Metadata>"""


def fake_record(status=200, body=EXISTING):
    response = MagicMock()
    response.status_code = status
    response.content = body.encode()
    response.raise_for_status.side_effect = (
        None if status < 400 else requests.HTTPError(str(status)))
    return patch("iso_uuid.requests.get", return_value=response)


class TestGnRecordExtras:
    def test_reads_keywords_associations_parent(self):
        with fake_record():
            extras = iso_uuid.gn_record_extras(GN, REC)
        assert len(extras["keywords"]) == 2
        assert len(extras["aggregation"]) == 1
        assert extras["parent"] == {"gco:CharacterString": "parent-uuid"}

    def test_missing_record(self):
        with fake_record(404, ""):
            extras = iso_uuid.gn_record_extras(GN, REC)
        assert not extras["exists"] and not extras["keywords"] and not extras["links"]

    def test_private_record(self):
        with fake_record(403, ""):
            extras = iso_uuid.gn_record_extras(GN, REC)
        assert extras["exists"] and extras["private"] and not extras["links"]

    def test_server_error_stops(self):
        with fake_record(500, ""):
            with pytest.raises(iso_uuid.GeoNetworkUnavailable):
                iso_uuid.gn_record_extras(GN, REC)

    def test_garbage_stops(self):
        with fake_record(200, "<html>oops"):
            with pytest.raises(iso_uuid.GeoNetworkUnavailable):
                iso_uuid.gn_record_extras(GN, REC)


class TestKeepFromExistingRecord:
    def export(self):
        with fake_record():
            extras = iso_uuid.gn_record_extras(GN, REC)
        m = iso_module.ISO19139(REC)
        m.keywords(["sea_water_temperature"], [])
        m.keep_from_existing_record(extras)
        return m.mydict["gmd:MD_Metadata"]

    def test_keywords_merged_without_duplicating_cms_block(self):
        ident = self.export()["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
        blocks = ident["gmd:descriptiveKeywords"]
        assert len(blocks) == 2
        assert "gmd:thesaurusName" in blocks[1]["gmd:MD_Keywords"]

    def test_links_kept_without_doubling_cms_links(self):
        with fake_record():
            extras = iso_uuid.gn_record_extras(GN, REC)
        assert len(extras["links"]) == 3
        m = iso_module.ISO19139(REC)
        m.add_link(m.link, "WWW:LINK-1.0-http--link", "Landing page", "Metadata landing page")
        m.add_link(f"{ERDDAP}/erddap/tabledap/{DS}", "WWW:LINK-1.0-http--opendap", "OPeNDAP URL", "")
        m.keep_from_existing_record(extras)
        options = m.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"][
            "gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"]
        urls = [iso_module._link_url(o["gmd:onLine"]) for o in options]
        assert urls == [f"{GN}/srv/api/records/{REC}", f"{ERDDAP}/erddap/tabledap/{DS}",
                        "https://www.researchinsvalbard.no/project/6622",
                        f"https://doi.org/10.71761/{REC}"]

    def reexport(self, old_links, new_links):
        # a previous CMS export of the dataset (old_links) is in GeoNetwork with
        # the project page and the DOI; the new export writes new_links
        data = f"{ERDDAP}/erddap/tabledap/{DS}"
        info = f"{ERDDAP}/erddap/info/{DS}/index.html"
        urls = {"opendap": data, "csv": data + ".csv", "nc": data + ".nc", "info": info}
        gn = iso_module.ISO19139(REC)
        for name in old_links:
            gn.add_link(urls[name], "WWW:LINK-1.0-http--link", name)
        gn.add_link("https://www.researchinsvalbard.no/project/6622", "WWW:LINK-1.0-http--link", "project")
        gn.add_link(f"https://doi.org/10.71761/{REC}", "DOI", "DOI")
        m = iso_module.ISO19139(REC)
        m.own_data_links(urls.values())
        for name in new_links:
            m.add_link(urls[name], "WWW:LINK-1.0-http--link", name)
        m.keep_from_existing_record({"record": gn.mydict["gmd:MD_Metadata"]})
        options = m.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"][
            "gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"]
        found = [iso_module._link_url(o["gmd:onLine"]) for o in options]
        names = {v: k for k, v in urls.items()}
        return [names.get(u, u) for u in found]

    def test_reexport_under_embargo_drops_the_data_links(self):
        # the dataset went under embargo: .csv/.nc/OPeNDAP answer 401 now
        assert self.reexport(["opendap", "csv", "nc"], ["info"]) == [
            "info", "https://www.researchinsvalbard.no/project/6622", f"https://doi.org/10.71761/{REC}"]

    def test_reexport_after_embargo_drops_the_info_page(self):
        assert self.reexport(["info"], ["opendap", "csv", "nc"]) == [
            "opendap", "csv", "nc",
            "https://www.researchinsvalbard.no/project/6622", f"https://doi.org/10.71761/{REC}"]

    def test_old_http_links_count_as_the_same(self):
        assert iso_module._url_key("http://ERDDAP.example.org/erddap/x/") == \
            iso_module._url_key("https://erddap.example.org/erddap/x")

    def test_doi_citation_identifier_kept(self):
        citation = self.export()["gmd:identificationInfo"]["gmd:MD_DataIdentification"][
            "gmd:citation"]["gmd:CI_Citation"]
        # record page (CMS) + the DOI registered by GN, as GN's DOI workflow writes them
        keys = [iso_module._identifier_key(i) for i in citation["gmd:identifier"]]
        assert keys == [f"{GN}/srv/api/records/{REC}".lower(), f"doi:10.71761/{REC}"]

    def test_landing_page_identifier_without_doi(self):
        m = iso_module.ISO19139(REC)
        m.keep_from_existing_record({"keywords": [], "aggregation": [], "parent": None,
                                     "doi_identifier": None, "links": [],
                                     "exists": False, "private": False})
        code = m.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"][
            "gmd:citation"]["gmd:CI_Citation"]["gmd:identifier"]["gmd:MD_Identifier"]["gmd:code"]
        assert code["gco:CharacterString"].endswith(f"/srv/api/records/{REC}")

    def test_element_order(self):
        md = self.export()
        keys = [k for k in md if not k.startswith("@")]
        assert keys.index("gmd:parentIdentifier") == keys.index("gmd:characterSet") + 1
        ident = [k for k in md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
                 if not k.startswith("@")]
        assert ident.index("gmd:resourceConstraints") < ident.index("gmd:aggregationInfo") \
            < ident.index("gmd:spatialRepresentationType")

    def test_nothing_to_keep(self):
        m = iso_module.ISO19139(REC)
        before = repr(m.mydict)
        m.keep_from_existing_record({"keywords": [], "aggregation": [], "parent": None,
                                     "doi_identifier": None, "links": [],
                                     "exists": False, "private": False})
        assert repr(m.mydict) == before


# --- metadata_link: where the record UUID is kept ---------------------------

@pytest.mark.parametrize("value, expected", [
    (f"{GN}/srv/api/records/{REC}", REC),
    (f"{GN}/srv/ita/catalog.search#/metadata/{REC}", REC),
    (f"https://doi.org/10.71761/{REC}", REC),
    (f"https://other.catalog.org/records/{REC}", None),   # another catalog
    (f"{GN}/srv/eng/catalog.search", None),                 # no UUID
    ("", None), (None, None), (float("nan"), None),
])
def test_uuid_from_metadata_link(value, expected):
    assert iso_uuid.uuid_from_metadata_link(value, GN) == expected


XML = f"""<dataset type="EDDTableFromAsciiFiles" datasetID="{DS}" active="true">
    <!-- keep me -->
    <reloadEveryNMinutes>10080</reloadEveryNMinutes>
    <addAttributes>
        <att name="title">T &amp; U</att>
        <att name="infoUrl">https://x.org</att>
    </addAttributes>
    <dataVariable>
        <sourceName>time</sourceName>
        <addAttributes>
            <att name="units">s</att>
        </addAttributes>
    </dataVariable>
</dataset>
"""


def _global_atts(text):
    import xmltodict
    d = xmltodict.parse(text, force_list=("att", "dataVariable"))["dataset"]
    return {a["@name"]: a.get("#text") for a in d["addAttributes"]["att"]}, d


def test_set_metadata_link_adds_to_global_block_only():
    url = iso_uuid.metadata_link_url(GN, REC)
    out = iso_uuid.set_metadata_link(XML, url)
    atts, d = _global_atts(out)
    assert atts["metadata_link"] == url
    assert atts["title"] == "T & U"
    assert [a["@name"] for a in d["dataVariable"][0]["addAttributes"]["att"]] == ["units"]
    assert "<!-- keep me -->" in out
    # only one line added, the rest of the file is untouched
    assert out.replace(f'        <att name="metadata_link">{url}</att>\n', "", 1) == XML


def test_set_metadata_link_replaces_existing():
    first = iso_uuid.set_metadata_link(XML, "https://old.example/x")
    url = iso_uuid.metadata_link_url(GN, REC)
    out = iso_uuid.set_metadata_link(first, url)
    assert out.count("metadata_link") == 1
    assert _global_atts(out)[0]["metadata_link"] == url


def test_set_metadata_link_empty_block_and_escaping():
    xml = f'<dataset datasetID="{DS}">\n    <addAttributes/>\n    <dataVariable><sourceName>a</sourceName></dataVariable>\n</dataset>\n'
    out = iso_uuid.set_metadata_link(xml, "https://g.org/r?a=1&b=2")
    assert _global_atts(out)[0]["metadata_link"] == "https://g.org/r?a=1&b=2"


def test_set_metadata_link_without_global_block_fails():
    xml = f'<dataset datasetID="{DS}">\n    <dataVariable><addAttributes><att name="u">s</att></addAttributes></dataVariable>\n</dataset>\n'
    with pytest.raises(ValueError):
        iso_uuid.set_metadata_link(xml, "https://g.org/r")


# --- merge: the CMS replaces only its own fields, the rest of GN stays -------

CURATED = f"""<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd"
    xmlns:gco="http://www.isotc211.org/2005/gco" xmlns:gmx="http://www.isotc211.org/2005/gmx"
    xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:gml="http://www.opengis.net/gml/3.2">
  <gmd:fileIdentifier><gco:CharacterString>{REC}</gco:CharacterString></gmd:fileIdentifier>
  <gmd:language><gmd:LanguageCode codeList="x" codeListValue="ita"/></gmd:language>
  <gmd:identificationInfo><gmd:MD_DataIdentification>
    <gmd:citation><gmd:CI_Citation>
      <gmd:title><gco:CharacterString>Title edited in GN</gco:CharacterString></gmd:title>
      <gmd:date><gmd:CI_Date><gmd:date><gco:Date>2020-01-01</gco:Date></gmd:date>
        <gmd:dateType><gmd:CI_DateTypeCode codeList="x" codeListValue="creation"/></gmd:dateType></gmd:CI_Date></gmd:date>
      <gmd:date><gmd:CI_Date><gmd:date><gco:Date>2026-05-05</gco:Date></gmd:date>
        <gmd:dateType><gmd:CI_DateTypeCode codeList="x" codeListValue="revision"/></gmd:dateType></gmd:CI_Date></gmd:date>
      <gmd:citedResponsibleParty><gmd:CI_ResponsibleParty>
        <gmd:organisationName><gco:CharacterString>Funder</gco:CharacterString></gmd:organisationName>
      </gmd:CI_ResponsibleParty></gmd:citedResponsibleParty>
    </gmd:CI_Citation></gmd:citation>
    <gmd:abstract><gco:CharacterString>Abstract edited in GN</gco:CharacterString></gmd:abstract>
    <gmd:status><gmd:MD_ProgressCode codeList="x" codeListValue="completed"/></gmd:status>
    <gmd:graphicOverview><gmd:MD_BrowseGraphic>
      <gmd:fileName><gco:CharacterString>{GN}/srv/api/records/{REC}/attachments/map.png</gco:CharacterString></gmd:fileName>
    </gmd:MD_BrowseGraphic></gmd:graphicOverview>
    <gmd:descriptiveKeywords><gmd:MD_Keywords>
      <gmd:keyword><gco:CharacterString>air_temperature, relative_humidity</gco:CharacterString></gmd:keyword>
    </gmd:MD_Keywords></gmd:descriptiveKeywords>
    <gmd:descriptiveKeywords><gmd:MD_Keywords>
      <gmd:keyword><gco:CharacterString>Ny-Alesund</gco:CharacterString></gmd:keyword>
      <gmd:keyword><gco:CharacterString>Svalbard</gco:CharacterString></gmd:keyword>
    </gmd:MD_Keywords></gmd:descriptiveKeywords>
    <gmd:resourceConstraints><gmd:MD_LegalConstraints>
      <gmd:useLimitation><gco:CharacterString>old license</gco:CharacterString></gmd:useLimitation>
    </gmd:MD_LegalConstraints></gmd:resourceConstraints>
    <gmd:resourceConstraints><gmd:MD_SecurityConstraints>
      <gmd:classification><gmd:MD_ClassificationCode codeList="x" codeListValue="unclassified"/></gmd:classification>
    </gmd:MD_SecurityConstraints></gmd:resourceConstraints>
    <gmd:topicCategory><gmd:MD_TopicCategoryCode>climatologyMeteorologyAtmosphere</gmd:MD_TopicCategoryCode></gmd:topicCategory>
    <gmd:supplementalInformation><gco:CharacterString>notes</gco:CharacterString></gmd:supplementalInformation>
  </gmd:MD_DataIdentification></gmd:identificationInfo>
  <gmd:dataQualityInfo><gmd:DQ_DataQuality>
    <gmd:lineage><gmd:LI_Lineage>
      <gmd:statement><gco:CharacterString>old lineage</gco:CharacterString></gmd:statement>
      <gmd:processStep><gmd:LI_ProcessStep><gmd:description><gco:CharacterString>calibrated</gco:CharacterString></gmd:description></gmd:LI_ProcessStep></gmd:processStep>
    </gmd:LI_Lineage></gmd:lineage>
  </gmd:DQ_DataQuality></gmd:dataQualityInfo>
</gmd:MD_Metadata>"""


# what the CMS exported last time, when GN still holds exactly that (the GN
# values of CURATED were written by an earlier CMS export)
CURATED_AS_EXPORTED = {"title": "Title edited in GN", "abstract": "Abstract edited in GN"}


class TestMergeWithCuratedRecord:
    def export(self, previous_fields=CURATED_AS_EXPORTED, contacts=()):
        with fake_record(body=CURATED):
            extras = iso_uuid.gn_record_extras(GN, REC)
        m = iso_module.ISO19139(REC)
        m.title("Title from ERDDAP")
        m.abstract("Abstract from ERDDAP")
        for name, email, org in contacts:
            m.addPoC(name, email, org)
        m.dataset_creation_date("2024-01-01")
        m.dataset_publication_date("2024-01-02")
        m.license("CC-BY-4.0")
        m.lineage("history from ERDDAP")
        m.keywords(["air_temperature", "wind_speed"], [])
        if previous_fields is CURATED_AS_EXPORTED:
            previous_fields = dict(CURATED_AS_EXPORTED,
                                   contacts=iso_module._field_values(extras["record"]["gmd:identificationInfo"])["contacts"])
        m.keep_from_existing_record(extras, previous_fields=previous_fields)
        self.kept = m.kept_from_gn
        text = xmltodict.unparse(m.mydict)   # must still serialize
        return xmltodict.parse(text)["gmd:MD_Metadata"]

    def ident(self, **kw):
        return self.export(**kw)["gmd:identificationInfo"]["gmd:MD_DataIdentification"]

    def test_cms_fields_replace_gn(self):
        # GN still has what the CMS sent last time: ERDDAP's new values win
        ident = self.ident()
        citation = ident["gmd:citation"]["gmd:CI_Citation"]
        assert citation["gmd:title"]["gco:CharacterString"] == "Title from ERDDAP"
        assert ident["gmd:abstract"]["gco:CharacterString"] == "Abstract from ERDDAP"
        assert self.kept == []

    def test_fields_edited_in_gn_are_kept(self):
        # the CMS sent other values last time: title and abstract were edited in GN
        ident = self.ident(previous_fields={"title": "Old CMS title", "abstract": "Old CMS abstract"})
        citation = ident["gmd:citation"]["gmd:CI_Citation"]
        assert citation["gmd:title"]["gco:CharacterString"] == "Title edited in GN"
        assert ident["gmd:abstract"]["gco:CharacterString"] == "Abstract edited in GN"
        assert set(self.kept) >= {"title", "abstract"}

    def test_never_exported_record_written_by_hand_is_kept(self):
        ident = self.ident(previous_fields=None)
        assert ident["gmd:abstract"]["gco:CharacterString"] == "Abstract edited in GN"
        assert "title" in self.kept and "abstract" in self.kept

    def test_same_value_is_not_reported_as_kept(self):
        # GN differs only in spaces from ERDDAP: nothing to keep
        assert not iso_module._gn_edited("title", "a title", "a title", None)
        assert iso_module._norm("  a\n  title ") == "a title"

    HAND_POC = ("<gmd:pointOfContact><gmd:CI_ResponsibleParty>"
                "<gmd:individualName><gco:CharacterString>Mario Rossi</gco:CharacterString></gmd:individualName>"
                "<gmd:role><gmd:CI_RoleCode codeList=\"x\" codeListValue=\"custodian\"/></gmd:role>"
                "</gmd:CI_ResponsibleParty></gmd:pointOfContact>")

    def export_with_hand_contact(self, previous_fields):
        record = CURATED.replace("<gmd:abstract>", self.HAND_POC + "<gmd:abstract>", 1)
        assert record != CURATED
        with fake_record(body=record):
            extras = iso_uuid.gn_record_extras(GN, REC)
        m = iso_module.ISO19139(REC)
        m.title("Title edited in GN")
        m.abstract("Abstract edited in GN")
        m.addPoC("Jake Doe", "a@cnr.it", "ISP")
        m.drop_unused_contributor_poc()
        gn_contacts = iso_module._field_values(extras["record"]["gmd:identificationInfo"])["contacts"]
        prev = previous_fields(gn_contacts) if callable(previous_fields) else previous_fields
        m.keep_from_existing_record(extras, previous_fields=prev)
        ident = xmltodict.parse(xmltodict.unparse(m.mydict))["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
        return str(ident.get("gmd:pointOfContact")), m.kept_from_gn

    def test_contacts_written_by_hand_are_kept(self):
        contacts, kept = self.export_with_hand_contact(None)
        assert kept == ["contacts"]
        assert "Mario Rossi" in contacts and "custodian" in contacts and "Jake Doe" not in contacts

    def test_contacts_sent_by_cms_are_updated(self):
        # GN still has the contacts the CMS sent last time: ERDDAP's win
        contacts, kept = self.export_with_hand_contact(lambda gn: {"contacts": gn})
        assert kept == []
        assert "Jake Doe" in contacts and "Mario Rossi" not in contacts

    def test_curated_fields_kept(self):
        ident = self.ident()
        assert "map.png" in str(ident["gmd:graphicOverview"])
        assert ident["gmd:topicCategory"]["gmd:MD_TopicCategoryCode"] == "climatologyMeteorologyAtmosphere"
        assert ident["gmd:status"]["gmd:MD_ProgressCode"]["@codeListValue"] == "completed"
        assert ident["gmd:supplementalInformation"]["gco:CharacterString"] == "notes"
        assert any("gmd:MD_SecurityConstraints" in c for c in ident["gmd:resourceConstraints"])
        citation = ident["gmd:citation"]["gmd:CI_Citation"]
        assert "Funder" in str(citation["gmd:citedResponsibleParty"])

    def test_dates_cms_plus_gn_revision(self):
        dates = self.ident()["gmd:citation"]["gmd:CI_Citation"]["gmd:date"]
        got = [(d["gmd:CI_Date"]["gmd:dateType"]["gmd:CI_DateTypeCode"]["@codeListValue"],
                d["gmd:CI_Date"]["gmd:date"]["gco:Date"]) for d in dates]
        assert got == [("creation", "2024-01-01"), ("publication", "2024-01-02"),
                       ("revision", "2026-05-05")]

    def test_old_cms_keyword_block_replaced_hand_block_kept(self):
        # old comma-separated CMS block dropped; the CMS free keywords join the
        # free block written by hand in GN (same kind: no thesaurus, no type)
        blocks = self.ident()["gmd:descriptiveKeywords"]
        blocks = blocks if isinstance(blocks, list) else [blocks]
        assert len(blocks) == 1
        labels = [iso_module._keyword_label(k) for k in iso_module._keyword_items(blocks[0])]
        assert labels == ["Ny-Alesund", "Svalbard", "air_temperature", "wind_speed"]

    def test_lineage_statement_replaced_process_steps_kept(self):
        lineage = self.export()["gmd:dataQualityInfo"]["gmd:DQ_DataQuality"]["gmd:lineage"]["gmd:LI_Lineage"]
        assert lineage["gmd:statement"]["gco:CharacterString"] == "history from ERDDAP"
        assert "calibrated" in str(lineage["gmd:processStep"])

    def test_gn_language_kept_template_defaults_fill_the_rest(self):
        md = self.export()
        assert md["gmd:language"]["gmd:LanguageCode"]["@codeListValue"] == "ita"
        assert "gmd:metadataStandardName" in md      # from the CMS template
        assert "gmd:spatialResolution" in md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]

    def test_schema_order(self):
        md = self.export()
        keys = [k for k in md if not k.startswith("@")]
        assert keys == [k for k in iso_module.MD_METADATA_ORDER if k in keys]
        ident = [k for k in md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
                 if not k.startswith("@")]
        assert ident == [k for k in iso_module.DATA_IDENTIFICATION_ORDER if k in ident]

    def test_namespaces_from_both(self):
        md = self.export()
        assert md["@xmlns:gml"] == "http://www.opengis.net/gml/3.2"
        assert "@xmlns:srv" in md   # template's


@pytest.mark.parametrize("text, expected", [
    ("sea_water_temperature, air_temperature", True),
    ("time, sensible heat flux, monin-obhukov length", True),   # pre-CF names (9f1d8399)
    ("air_temperature", True),
    ("", True),
    ("Svalbard", False),
    ("SNOW DEPTH", False),
])
def test_cms_keyword_block_detection(text, expected):
    block = {"gmd:MD_Keywords": {"gmd:keyword": {"gco:CharacterString": text or None}}}
    assert iso_module._is_cms_keyword_block(block) is expected


def test_thesaurus_block_never_taken_for_cms_block():
    block = {"gmd:MD_Keywords": {"gmd:keyword": {"gco:CharacterString": "air_temperature"},
                                 "gmd:thesaurusName": {"x": "y"}}}
    assert iso_module._is_cms_keyword_block(block) is False


# --- metadata_link on save ----------------------------------------------------

LINK = f"{GN}/srv/api/records/{REC}"
OTHER = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
U = iso_uuid.UNCHANGED


@pytest.mark.parametrize("admin, submitted, previous, stored, expected", [
    # nothing changed
    (False, LINK, LINK, REC, (U, U, False)),
    (True, "", "", None, (U, U, False)),
    # non-admin removes or changes it: put back from the database
    (False, "", LINK, REC, (LINK, U, True)),
    (False, f"{GN}/srv/api/records/{OTHER}", LINK, REC, (LINK, U, True)),
    # edit page opened before the first export (file got the link since): put back
    (False, "", LINK, REC, (LINK, U, True)),
    # non-admin adds one where there is none: removed
    (False, f"{GN}/srv/api/records/{OTHER}", "", None, (None, U, True)),
    # non-admin can't replace an author's link to another catalog
    (False, "", "https://other.org/x", REC, ("https://other.org/x", U, True)),
    # admin sets / changes it: database follows
    (True, f"{GN}/srv/api/records/{OTHER}", LINK, REC, (U, OTHER, False)),
    (True, f"https://doi.org/10.71761/{OTHER}", "", None, (U, OTHER, False)),
    # admin clears it: next export looks GN up again
    (True, "", LINK, REC, (U, None, False)),
    # admin writes a link to another catalog: kept, database untouched, warned
    (True, "https://other.org/x", LINK, REC, (U, U, True)),
])
def test_metadata_link_on_save(admin, submitted, previous, stored, expected):
    link, new_uuid, warning = iso_uuid.metadata_link_on_save(admin, submitted, previous, stored, GN)
    assert (link, new_uuid, bool(warning)) == expected


def test_remove_metadata_link():
    with_link = iso_uuid.set_metadata_link(XML, LINK)
    assert iso_uuid.remove_metadata_link(with_link) == XML
    assert iso_uuid.remove_metadata_link(XML) == XML


# --- keywords: GN - previous CMS export + this export, by block kind ---------

def kw_block(labels, thesaurus=None, kind=None):
    block = {"gmd:keyword": [{"gco:CharacterString": l} for l in labels]}
    if kind:
        block["gmd:type"] = {"gmd:MD_KeywordTypeCode": {"@codeList": "x", "@codeListValue": kind}}
    if thesaurus:
        block["gmd:thesaurusName"] = {"gmd:CI_Citation": {"gmd:title": {"gco:CharacterString": thesaurus}}}
    return {"gmd:MD_Keywords": block}


GCMD = "GCMD - Science Keywords"


def labels_by_kind(blocks):
    blocks = blocks if isinstance(blocks, list) else [blocks]
    return {iso_module._keyword_key(b): [iso_module._keyword_label(k) for k in iso_module._keyword_items(b)]
            for b in blocks}


def test_keywords_example_gcmd():
    gn = [kw_block(["HUMIDITY", "AIR TEMPERATURE", "SNOW DEPTH"], GCMD, "theme"),
          kw_block(["IADC_ID_818"], "IADC ID", "theme"),
          kw_block(["SVALBARD AND JAN MAYEN"], "GCMD - Locations", "place")]
    cms = [kw_block(["air_temperature"]), kw_block(["HUMIDITY", "WIND SPEED"], GCMD, "theme")]
    previous = {"gcmd - science keywords|theme": ["HUMIDITY", "AIR TEMPERATURE"],
                "|": ["air_temperature"]}
    got = labels_by_kind(iso_module._merge_keywords(cms, gn, previous))
    assert got == {
        "|": ["air_temperature"],                                          # new kind: first
        "gcmd - science keywords|theme": ["SNOW DEPTH", "HUMIDITY", "WIND SPEED"],
        "iadc id|theme": ["IADC_ID_818"],
        "gcmd - locations|place": ["SVALBARD AND JAN MAYEN"],
    }


def test_keywords_second_export_is_stable():
    cms = [kw_block(["air_temperature"]), kw_block(["HUMIDITY"], GCMD, "theme")]
    gn = [kw_block(["SNOW DEPTH"], GCMD, "theme")]
    first = iso_module._merge_keywords(cms, gn, None)
    previous = {"|": ["air_temperature"], "gcmd - science keywords|theme": ["HUMIDITY"]}
    second = iso_module._merge_keywords(cms, first, previous)
    assert labels_by_kind(second) == labels_by_kind(first) == {
        "|": ["air_temperature"], "gcmd - science keywords|theme": ["SNOW DEPTH", "HUMIDITY"]}


def test_keywords_removed_from_erddap_disappear_block_dropped_when_empty():
    gn = [kw_block(["old_name"]), kw_block(["OLD GCMD"], GCMD, "theme")]
    previous = {"|": ["old_name"], "gcmd - science keywords|theme": ["OLD GCMD"]}
    cms = [kw_block(["new_name"])]
    assert labels_by_kind(iso_module._merge_keywords(cms, gn, previous)) == {"|": ["new_name"]}


def test_keywords_free_place_block_not_mixed_with_cms_free_block():
    gn = [kw_block(["Ny-Alesund"], kind="place")]
    got = labels_by_kind(iso_module._merge_keywords([kw_block(["air_temperature"])], gn, {}))
    assert got == {"|": ["air_temperature"], "|place": ["Ny-Alesund"]}


def test_keywords_case_insensitive_no_doubles():
    gn = [kw_block(["Humidity"], GCMD, "theme")]
    got = labels_by_kind(iso_module._merge_keywords([kw_block(["HUMIDITY"], GCMD, "theme")], gn, {}))
    assert got == {"gcmd - science keywords|theme": ["Humidity"]}


def test_exported_keywords():
    m = iso_module.ISO19139(REC)
    m.keywords(["air_temperature", "Ny-Alesund"], [("HUMIDITY", "https://gcmd/humidity")])
    assert m.exported_keywords() == {"|": ["air_temperature", "Ny-Alesund"],
                                     "gcmd - science keywords|theme": ["HUMIDITY"]}


# --- backfill planning (iso_uuid_backfill.py) ---------------------------------

def _found(uuids, shared=()):
    f = iso_uuid.Found(uuids)
    f.shared = list(shared)
    return f


@pytest.mark.parametrize("stored, link, found, status", [
    (REC, "", None, "linked"),
    (None, f"{GN}/srv/api/records/{REC}", None, "metadata_link"),
    (None, "", _found([REC]), "found"),
    (None, "", _found([]), "none"),
    (None, "", _found([], [(REC, "ORCA")]), "shared"),
    (None, "", _found([REC, OTHER]), "ambiguous"),
    (None, "https://other.org/x", _found([]), "none"),   # foreign link: searched anyway
])
def test_plan_dataset(stored, link, found, status):
    def lookup():
        assert found is not None, "lookup must not run"
        return found
    plan = iso_uuid.plan_dataset(stored, link, GN, lookup)
    assert plan["status"] == status
    if status in ("linked", "metadata_link", "found"):
        assert plan["uuid"] == REC


def test_plan_dataset_gn_down():
    def lookup():
        raise iso_uuid.GeoNetworkUnavailable("timeout")
    assert iso_uuid.plan_dataset(None, "", GN, lookup) == {"status": "error", "error": "timeout"}


def test_find_title_candidates():
    hits = [{"_source": {"uuid": REC, "resourceTitleObject": {"default": "CCT soil"}}}]
    with fake_gn(hits) as post:
        assert iso_uuid.find_title_candidates(GN, "Climate Change Tower Soil") == [(REC, "CCT soil")]
    assert "resourceTitleObject.default" in str(post.call_args)
    assert iso_uuid.find_title_candidates(GN, "") == []


# --- DOIs written in ERDDAP (attribute doi) -----------------------------------

@pytest.mark.parametrize("value, expected", [
    ("https://doi.org/10.5281/zenodo.17514536", ["10.5281/zenodo.17514536"]),
    ("10.5281/zenodo.7473396", ["10.5281/zenodo.7473396"]),
    ("https://doi.org/10.5281/zenodo.7311090;https://doi.org/10.5281/zenodo.10604970",
     ["10.5281/zenodo.7311090", "10.5281/zenodo.10604970"]),
    ("doi:10.1594/PANGAEA.123", ["10.1594/PANGAEA.123"]),
    ("", []), (None, []), ("not a doi", []),
])
def test_parse_dois(value, expected):
    assert iso_module.parse_dois(value) == expected


def test_erddap_doi_link_and_identifier():
    m = iso_module.ISO19139(REC)
    m.add_link(m.link, "WWW:LINK-1.0-http--link", "Landing page", "x")
    m.add_dois("https://doi.org/10.5281/zenodo.17514536")
    md = m.mydict["gmd:MD_Metadata"]
    ids = md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:identifier"]
    assert [iso_module._identifier_key(i) for i in ids][-1] == "doi:10.5281/zenodo.17514536"
    links = md["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"]
    assert iso_module._link_url(links[-1]["gmd:onLine"]) == "https://doi.org/10.5281/zenodo.17514536"
    xmltodict.unparse(m.mydict)


def test_erddap_doi_merged_with_gn_record_no_doubles():
    with fake_record():
        extras = iso_uuid.gn_record_extras(GN, REC)
    m = iso_module.ISO19139(REC)
    m.add_link(m.link, "WWW:LINK-1.0-http--link", "Landing page", "x")
    m.add_dois("10.5281/zenodo.1")
    m.keep_from_existing_record(extras)
    md = xmltodict.parse(xmltodict.unparse(m.mydict))["gmd:MD_Metadata"]
    ids = md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:identifier"]
    keys = [iso_module._identifier_key(i) for i in ids]
    assert keys == [f"{GN}/srv/api/records/{REC}".lower(), "doi:10.5281/zenodo.1", f"doi:10.71761/{REC}"]
    options = md["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"]
    urls = [iso_module._link_url(o["gmd:onLine"]) for o in options]
    assert len(urls) == len(set(urls))
    assert "https://doi.org/10.5281/zenodo.1" in urls and f"https://doi.org/10.71761/{REC}" in urls


DATA_META = {"type": "dataset", "is_data": True, "title": "Acoustic data from MDI mooring",
             "publisher": "ISMAR-CNR", "container": None, "year": 2026}
PAPER_META = {"type": "article-journal", "is_data": False, "title": "Underwater noise at MDI",
              "publisher": "Copernicus", "container": "Ocean Science", "year": 2025}


def _doi_parts(m):
    md = xmltodict.parse(xmltodict.unparse(m.mydict))["gmd:MD_Metadata"]
    ids = md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"].get("gmd:identifier")
    options = md["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"]
    links = {iso_module._link_url(o["gmd:onLine"]): o["gmd:onLine"]["gmd:CI_OnlineResource"] for o in iso_module._as_list(options)}
    return [iso_module._identifier_key(i) for i in iso_module._as_list(ids)], links


def test_dataset_doi_described_with_its_title():
    m = iso_module.ISO19139(REC)
    m.add_dois("10.82175/IT-IOOS/P9NK-H566", lookup=lambda doi: DATA_META)
    ids, links = _doi_parts(m)
    assert "doi:10.82175/it-ioos/p9nk-h566" in [i.lower() for i in ids]
    link = links["https://doi.org/10.82175/IT-IOOS/P9NK-H566"]
    assert link["gmd:protocol"]["gco:CharacterString"] == "DOI"
    assert link["gmd:description"]["gco:CharacterString"] == "Acoustic data from MDI mooring (ISMAR-CNR, 2026)"


def test_paper_doi_is_a_related_publication_not_the_identifier():
    m = iso_module.ISO19139(REC)
    m.add_dois("10.5194/os-1-2025; 10.82175/IT-IOOS/P9NK-H566",
               lookup=lambda doi: PAPER_META if doi.startswith("10.5194") else DATA_META)
    ids, links = _doi_parts(m)
    assert not any("10.5194" in i for i in ids)
    paper = links["https://doi.org/10.5194/os-1-2025"]
    assert paper["gmd:name"]["gco:CharacterString"] == "Related publication"
    assert paper["gmd:description"]["gco:CharacterString"] == "Underwater noise at MDI (Ocean Science, 2025)"


def test_doi_without_metadata_counts_as_the_data_doi():
    m = iso_module.ISO19139(REC)
    m.add_dois("10.5281/zenodo.1", lookup=lambda doi: None)
    ids, links = _doi_parts(m)
    assert "doi:10.5281/zenodo.1" in ids
    assert "gmd:description" not in links["https://doi.org/10.5281/zenodo.1"]


def test_description_written_in_geonetwork_is_kept():
    # doi.org not reachable: the CMS link has no description, GN's stays
    with_description = EXISTING.replace(
        f"<gmd:linkage><gmd:URL>https://doi.org/10.71761/{REC}</gmd:URL></gmd:linkage>",
        f"<gmd:linkage><gmd:URL>https://doi.org/10.71761/{REC}</gmd:URL></gmd:linkage>"
        "<gmd:description><gco:CharacterString>Written by hand</gco:CharacterString></gmd:description>")
    assert with_description != EXISTING
    with fake_record(body=with_description):
        extras = iso_uuid.gn_record_extras(GN, REC)
    m = iso_module.ISO19139(REC)
    m.add_dois(f"10.71761/{REC}", lookup=lambda doi: None)
    m.keep_from_existing_record(extras)
    _, links = _doi_parts(m)
    assert links[f"https://doi.org/10.71761/{REC}"]["gmd:description"]["gco:CharacterString"] == "Written by hand"


def test_doi_metadata_parsing_and_failures():
    import doi_metadata
    meta = doi_metadata.parse_csl({"type": "dataset", "title": "  Acoustic   data ",
                                   "publisher": "ISMAR", "issued": {"date-parts": [[2026, 3]]}})
    assert meta["is_data"] and meta["title"] == "Acoustic data" and meta["year"] == 2026
    assert doi_metadata.parse_csl({"type": "dataset"}) is None
    assert doi_metadata.link_description(None) is None

    not_found = MagicMock(status_code=404)
    assert doi_metadata.fetch("10.1/x", get=lambda *a, **k: not_found) is None

    def timeout(*a, **k):
        raise requests.Timeout("slow")
    assert doi_metadata.fetch("10.1/x", get=timeout) is None

    ok = MagicMock(status_code=200)
    ok.json.return_value = {"type": "article-journal", "title": "A paper", "container-title": "J"}
    assert doi_metadata.fetch("10.1/x", get=lambda *a, **k: ok)["is_data"] is False


def test_creator_is_principal_investigator_and_first_author():
    # api.py: creator as PI, then as first author (GeoNetwork's citation lists
    # only authors), then the contributors
    m = iso_module.ISO19139(REC)
    m.PIfullname("Joan Doe")
    m.addPoC("Joan Doe", "joan.doe@example.org", "ISAC")
    m.addPoC("Jake Doe", "jake.doe@example.org", "ISP")
    m.drop_unused_contributor_poc()
    pocs = m.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"]
    got = [(p["gmd:CI_ResponsibleParty"]["gmd:individualName"]["gco:CharacterString"],
            p["gmd:CI_ResponsibleParty"]["gmd:role"]["gmd:CI_RoleCode"]["@codeListValue"]) for p in pocs]
    assert got == [("Joan Doe", "principalInvestigator"),
                   ("Joan Doe", "author"), ("Jake Doe", "author")]


def test_existing_records_one_search():
    hits = [{"_source": {"uuid": REC}}]
    with fake_gn(hits) as post:
        assert iso_uuid.existing_records(GN, [REC, OTHER, REC, None]) == {REC}
    assert post.call_count == 1
    assert iso_uuid.existing_records(GN, []) == set()


def test_existing_records_gn_down():
    with patch("iso_uuid.requests.post", side_effect=requests.ConnectionError("down")):
        assert iso_uuid.existing_records(GN, [REC]) is None


def test_record_page_url():
    assert iso_uuid.record_page_url(GN + "/", REC) == f"{GN}/srv/eng/catalog.search#/metadata/{REC}"


def test_set_global_attribute_replaces_or_adds_only_the_global_one():
    xml = ('<dataset type="EDDTableFromAsciiFiles" datasetID="x">\n'
           '    <addAttributes>\n'
           '        <att name="title">T</att>\n'
           '        <att name="standard_name_vocabulary">CF Standard Name Table v70</att>\n'
           '    </addAttributes>\n'
           '    <dataVariable>\n'
           '        <addAttributes>\n'
           '            <att name="standard_name_vocabulary">keep</att>\n'
           '        </addAttributes>\n'
           '    </dataVariable>\n'
           '</dataset>\n')
    out = iso_uuid.set_global_attribute(xml, "standard_name_vocabulary", "CF Standard Name Table v95")
    assert '<att name="standard_name_vocabulary">CF Standard Name Table v95</att>' in out
    assert "v70" not in out
    assert '<att name="standard_name_vocabulary">keep</att>' in out
    missing = xml.replace('        <att name="standard_name_vocabulary">CF Standard Name Table v70</att>\n', '', 1)
    out = iso_uuid.set_global_attribute(missing, "standard_name_vocabulary", "CF Standard Name Table v95")
    assert out.count("CF Standard Name Table v95") == 1
    assert out.index("v95") < out.index("<dataVariable>")


# ---- reading a global attribute from the dataset XML (save keeps a set
# standard_name_vocabulary, see api.save)

GLOBAL_XML = """<dataset type="EDDTableFromAsciiFiles" datasetID="x" active="true">
    <addAttributes>
        <att name="standard_name_vocabulary">CF_Standard_Name_Table_v70 SeaDataNet NERC</att>
        <!-- <att name="title">commented out</att> -->
        <att name="title">A &amp; B</att>
        <att name="standard_name_vocabulary">CF Standard Name Table v95, SeaDataNet NERC</att>
    </addAttributes>
    <dataVariable>
        <sourceName>t</sourceName>
        <addAttributes><att name="title">variable title</att></addAttributes>
    </dataVariable>
</dataset>
"""


def test_get_global_attribute_last_value_like_erddap():
    assert iso_uuid.get_global_attribute(GLOBAL_XML, "standard_name_vocabulary") == \
        "CF Standard Name Table v95, SeaDataNet NERC"


def test_get_global_attribute_ignores_comments_and_variables():
    assert iso_uuid.get_global_attribute(GLOBAL_XML, "title") == "A & B"
    assert iso_uuid.get_global_attribute(GLOBAL_XML, "missing") is None


def test_get_global_attribute_empty_block():
    assert iso_uuid.get_global_attribute('<dataset datasetID="x"><addAttributes/></dataset>', "title") is None


# ---- contributor roles (contributor_role, ISO CI_RoleCode) in the PoCs

import contributors  # noqa: E402


def exported_pocs(m):
    """[(name, role)] of the exported pointOfContacts, in order."""
    ident = xmltodict.parse(xmltodict.unparse(m.mydict))["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
    pocs = ident["gmd:pointOfContact"]
    pocs = pocs if isinstance(pocs, list) else [pocs]
    return [(p["gmd:CI_ResponsibleParty"]["gmd:individualName"]["gco:CharacterString"],
             p["gmd:CI_ResponsibleParty"]["gmd:role"]["gmd:CI_RoleCode"]["@codeListValue"]) for p in pocs]


def export_contacts(creator, names, roles):
    """What dataset_generate_iso19139 does with the creator and the
    ";"-separated contributor lists."""
    m = iso_module.ISO19139(REC)
    m.PIfullname(creator)
    m.addPoC(creator, "c@cnr.it", "ISP")
    role_list = contributors.split_list(roles)
    for i, name in enumerate(contributors.split_list(names)):
        if not name or name.lower() == creator.lower():
            continue
        m.addPoC(name, "", "", contributors.iso_role(role_list[i] if i < len(role_list) else None))
    m.drop_unused_contributor_poc()
    return exported_pocs(m)


def test_contributor_roles_in_exported_pocs():
    assert export_contacts("Jane Doe", "John Doe; Joël Doe", "pointOfContact; processor") == [
        ("Jane Doe", "principalInvestigator"), ("Jane Doe", "author"),
        ("John Doe", "pointOfContact"), ("Joël Doe", "processor")]


def test_first_contributor_role_set_on_template_poc():
    # the first addPoC fills the template's own (author) pointOfContact
    m = iso_module.ISO19139(REC)
    m.addPoC("John Doe", "g@cnr.it", "ISP", "custodian")
    m.drop_unused_contributor_poc()
    assert exported_pocs(m)[1] == ("John Doe", "custodian")


@pytest.mark.parametrize("roles", [None, "", "DataManager; Supervisor", "processor"])
def test_missing_or_non_iso_role_is_author(roles):
    # no contributor_role, EMSO roles, or fewer roles than names: author
    pocs = export_contacts("Jane Doe", "Rossi; Bianchi", roles)
    assert pocs[2] == ("Rossi", "processor" if roles == "processor" else "author")
    assert pocs[3] == ("Bianchi", "author")


def test_contributor_equal_to_creator_still_skipped_with_role():
    assert export_contacts("Jane Doe", "jane doe; John Doe", "custodian; owner") == [
        ("Jane Doe", "principalInvestigator"), ("Jane Doe", "author"), ("John Doe", "owner")]


def test_role_change_counts_as_contact_change():
    # what the CMS exported last time differs from now only by a role:
    # GN still has the old export -> the new roles are written
    m = iso_module.ISO19139(REC)
    m.addPoC("John Doe", "g@cnr.it", "ISP", "author")
    m.drop_unused_contributor_poc()
    before = iso_module._field_values(m.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"])["contacts"]
    m2 = iso_module.ISO19139(REC)
    m2.addPoC("John Doe", "g@cnr.it", "ISP", "pointOfContact")
    m2.drop_unused_contributor_poc()
    after = iso_module._field_values(m2.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"])["contacts"]
    assert before != after
    assert iso_module._gn_edited("contacts", after, before, {"contacts": before}) is False
    # a role changed by hand in GeoNetwork (CMS exported author, GN now
    # custodian) is a contact edited there: kept
    gn = [[*c[:3], "custodian"] if c[0].startswith("john doe") else c for c in before]
    assert gn != before
    assert iso_module._gn_edited("contacts", after, gn, {"contacts": before}) is True


# ---- ORCID: the name as a gmx:Anchor to orcid.org

def test_orcid_written_as_anchor_on_individual_name():
    m = iso_module.ISO19139(REC)
    m.PIfullname("Jane Doe", "0000-0002-1694-233X")
    m.addPoC("Jane Doe", "t@cnr.it", "ISP", orcid="0000-0002-1694-233X")
    m.addPoC("John Doe", "g@cnr.it", "ISP", "pointOfContact")
    m.drop_unused_contributor_poc()
    text = xmltodict.unparse(m.mydict)
    assert text.count('<gmx:Anchor xlink:href="https://orcid.org/0000-0002-1694-233X">Jane Doe</gmx:Anchor>') == 2
    # without ORCID the name stays a CharacterString, and names still read
    assert exported_pocs_names(text) == ["Jane Doe", "Jane Doe", "John Doe"]
    assert "<gco:CharacterString>John Doe</gco:CharacterString>" in text


def exported_pocs_names(text):
    ident = xmltodict.parse(text)["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]
    return [iso_module._node_text(p["gmd:CI_ResponsibleParty"]["gmd:individualName"]) for p in ident["gmd:pointOfContact"]]


def test_contacts_without_orcid_compare_as_before_and_orcid_counts_as_change():
    def contacts(orcid):
        m = iso_module.ISO19139(REC)
        m.addPoC("John Doe", "g@cnr.it", "ISP", "author", orcid=orcid)
        m.drop_unused_contributor_poc()
        return iso_module._field_values(m.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"])["contacts"]
    plain = contacts(None)
    assert all(len(c) == 4 for c in plain)      # what earlier exports stored
    with_orcid = contacts("0000-0002-1825-0097")
    assert with_orcid != plain
    assert ["john doe", "isp", "g@cnr.it", "author", "https://orcid.org/0000-0002-1825-0097"] in with_orcid
    # adding an ORCID in the CMS: GN still has the last export -> CMS wins
    assert iso_module._gn_edited("contacts", with_orcid, plain, {"contacts": plain}) is False


# ---- creator_type institution: the creator is an organisation

def test_organisation_creator_has_no_individual_name():
    # what dataset_generate_iso19139 does for creator_type "institution"
    org = "Italian National Research Council - Institute of Polar Sciences"
    m = iso_module.ISO19139(REC)
    m.metadata_creator_name("")
    m.metadata_organization_name(org)
    m.PIfullname("")
    m.PIorganisation(org)
    m.addPoC("", "f@cnr.it", org)
    m.addPoC("Francesco Paladini de Mendoza", "f@cnr.it", "CNR-ISP")
    m.drop_unused_contributor_poc()
    md = xmltodict.parse(xmltodict.unparse(m.mydict))["gmd:MD_Metadata"]
    assert "gmd:individualName" not in md["gmd:contact"]["gmd:CI_ResponsibleParty"]
    pocs = [p["gmd:CI_ResponsibleParty"] for p in md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"]]
    assert ["gmd:individualName" in p for p in pocs] == [False, False, True]
    assert [p["gmd:organisationName"]["gco:CharacterString"] for p in pocs[:2]] == [org, org]
    assert [p["gmd:role"]["gmd:CI_RoleCode"]["@codeListValue"] for p in pocs] == [
        "principalInvestigator", "author", "author"]


# ---- citation dates: gco:Date takes the date only

@pytest.mark.parametrize("value, expected", [
    ("2026-11-17 10:44", "2026-11-17"),
    ("2026-11-17", "2026-11-17"),
    ("2026-11-17T10:44:00Z", "2026-11-17"),
    (None, None),
    ("", ""),
])
def test_iso_date(value, expected):
    assert iso_module.iso_date(value) == expected


def test_citation_dates_written_without_time():
    m = iso_module.ISO19139(REC)
    m.dataset_creation_date("2026-09-29 10:30")
    m.dataset_publication_date("2026-09-29 10:30")
    text = xmltodict.unparse(m.mydict)
    assert "<gco:Date>2026-09-29</gco:Date>" in text
    assert "10:30" not in text
