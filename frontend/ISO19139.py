import re
import xmltodict
import uuid
import datetime
from main import app
from pathlib import Path
import os
import doi_metadata
from creator import creator_kind

filepath = '/var/www/html/frontend/static/xml/iso19139.xml'

def iso_date(value):
  """gco:Date takes a date only (YYYY-MM-DD): Dataset.created_at is
  "YYYY-MM-DD HH:MM", which GeoNetwork imports without complaint but is not
  valid ISO 19139 and reaches DataCite as the Created date."""
  if isinstance(value, (datetime.date, datetime.datetime)):
    return value.strftime("%Y-%m-%d")
  match = re.match(r"\s*(\d{4}-\d{2}-\d{2})", value or "")
  return match.group(1) if match else value


class ISO19139:
  mydict = None
  id = None
  geonetwork_url = None
  link = None

  def __init__(self, record_uuid=None):
    iso8601timestamp = datetime.datetime.now().replace(microsecond=0).isoformat()
    # the dataset's stable record UUID (see iso_uuid.py): reusing it is what
    # makes a GeoNetwork re-import update the record instead of adding one
    self.id = record_uuid or str(uuid.uuid4())
    self._first_poc_used = False
    self.geonetwork_url = os.environ['GEONETWORK_URL']
    self.link = f"{self.geonetwork_url}/srv/api/records/{self.id}"
    with open(filepath, 'r') as f:
      text = f.read()
      self.mydict = xmltodict.parse(text)
      self.mydict["gmd:MD_Metadata"]["gmd:fileIdentifier"]["gco:CharacterString"] = self.id
      self.mydict["gmd:MD_Metadata"]["gmd:dateStamp"]["gco:DateTime"] = iso8601timestamp
      self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:identifier"]["gmd:MD_Identifier"]["gmd:code"]["gco:CharacterString"] = self.link
  
  def metadata_creator_name(self, value):
    # empty: an organisation (creator_type institution), no person's name
    party = self.mydict["gmd:MD_Metadata"]["gmd:contact"]["gmd:CI_ResponsibleParty"]
    if value:
      party["gmd:individualName"] = {"gco:CharacterString": value}
    else:
      party.pop("gmd:individualName", None)

  def metadata_organization_name(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:contact"]["gmd:CI_ResponsibleParty"]["gmd:organisationName"]["gco:CharacterString"] = value

  def metadata_creator_email(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:contact"]["gmd:CI_ResponsibleParty"]["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = value

  def title(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:title"]["gco:CharacterString"] = value
  
  def dataset_creation_date(self,value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:date"][0]["gmd:CI_Date"]["gmd:date"]["gco:Date"] = iso_date(value)

  # needed for DOI request
  def dataset_publication_date(self,value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:date"][1]["gmd:CI_Date"]["gmd:date"]["gco:Date"] = iso_date(value)

  def abstract(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:abstract"]["gco:CharacterString"] = value

  def purpose(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:purpose"]["gco:CharacterString"] = value

  def PIfullname(self, value, orcid=None):
    party = self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][0]["gmd:CI_ResponsibleParty"]
    if value:
      party["gmd:individualName"] = individual_name(value, orcid)
    else:
      # an organisation (creator_type institution): organisationName only,
      # so DataCite gets an organizational author, not a person
      party.pop("gmd:individualName", None)

  def PIorganisation(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][0]["gmd:CI_ResponsibleParty"]["gmd:organisationName"]["gco:CharacterString"] = value

  def PIemail(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][0]["gmd:CI_ResponsibleParty"]["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = value

  def drop_unused_contributor_poc(self):
    # the template ships one empty "author" pointOfContact that addPoC fills
    # with the first contributor; with no contributors it would stay in the
    # record as a blank author, so remove it
    if self._first_poc_used:
      return
    point_of_contacts = self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"]
    del point_of_contacts[1]

  def addPoC(self, name, email, organisation, role="author", orcid=None, creator_type=None):
    # role: an ISO CI_RoleCode (contributors.iso_role); the creator and
    # contributors without a role are "author". orcid: a valid ORCID iD
    # (contributors.normalize_orcid) or None. creator_type: the ACDD
    # creator_type of the creator (see set_party_name), None for a contributor

    data_identification = (
        self.mydict["gmd:MD_Metadata"]
        ["gmd:identificationInfo"]
        ["gmd:MD_DataIdentification"]
    )

    point_of_contacts = data_identification["gmd:pointOfContact"]

    # First contributor:
    # Use the empty pointOfContact already present in the XML template.
    if not self._first_poc_used:

        poc = point_of_contacts[1]["gmd:CI_ResponsibleParty"]

        poc["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = email

        poc["gmd:role"]["gmd:CI_RoleCode"]["@codeListValue"] = role
        set_party_name(poc, name, organisation, creator_type, orcid)

        self._first_poc_used = True

        return

    # All following contributors:
    # Create a new pointOfContact.
    point_of_contacts.append(
        {
            "gmd:CI_ResponsibleParty": {
                "gmd:individualName": individual_name(name, orcid),

                "gmd:organisationName": {
                    "gco:CharacterString": organisation
                },

                "gmd:contactInfo": {
                    "gmd:CI_Contact": {
                        "gmd:address": {
                            "gmd:CI_Address": {
                                "gmd:electronicMailAddress": {
                                    "gco:CharacterString": email
                                }
                            }
                        }
                    }
                },

                "gmd:role": {
                    "gmd:CI_RoleCode": {
                        "@codeList": "http://standards.iso.org/iso/19139/resources/gmxCodelists.xml#CI_RoleCode",
                        "@codeListValue": role
                    }
                }
            }
        }
    )
    set_party_name(point_of_contacts[-1]["gmd:CI_ResponsibleParty"], name, organisation, creator_type, orcid)

  def set_creator(self, name, email, organisation, creator_type=None, orcid=None):
    """The dataset creator (ACDD creator_name/_email/_type) as the metadata
    contact, the principal investigator and the first author (GeoNetwork's
    "Cite dataset" and the DataCite crosswalk list only author-like roles).
    An institution or group is written as an organisation and a position as
    a position name, never as a person (see set_party_name). orcid: the
    person's ORCID iD, written on the principal investigator and the author
    (not on the metadata contact)."""
    md = self.mydict["gmd:MD_Metadata"]
    parties = [md["gmd:contact"]["gmd:CI_ResponsibleParty"],
               md["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][0]["gmd:CI_ResponsibleParty"]]
    for party, party_orcid in zip(parties, (None, orcid)):
      party["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = email
      set_party_name(party, name, organisation, creator_type, party_orcid)
    if name:
      self.addPoC(name, email, organisation, orcid=orcid, creator_type=creator_type)
 
  #def PoCfullname(self, value, index):
  #  self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][1]["gmd:CI_ResponsibleParty"]["gmd:individualName"]["gco:CharacterString"] = value

  #def PoCorganisation(self, value, index):
  #  self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][1]["gmd:CI_ResponsibleParty"]["gmd:organisationName"]["gco:CharacterString"] = value

  #def PoCemail(self, value, index):
  #  self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][1]["gmd:CI_ResponsibleParty"]["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = value

  def west_bound_longitude(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:extent"]["gmd:EX_Extent"]["gmd:geographicElement"]["gmd:EX_GeographicBoundingBox"]["gmd:westBoundLongitude"]["gco:Decimal"] = value

  def east_bound_longitude(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:extent"]["gmd:EX_Extent"]["gmd:geographicElement"]["gmd:EX_GeographicBoundingBox"]["gmd:eastBoundLongitude"]["gco:Decimal"] = value

  def north_bound_latitude(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:extent"]["gmd:EX_Extent"]["gmd:geographicElement"]["gmd:EX_GeographicBoundingBox"]["gmd:northBoundLatitude"]["gco:Decimal"] = value

  def south_bound_latitude(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:extent"]["gmd:EX_Extent"]["gmd:geographicElement"]["gmd:EX_GeographicBoundingBox"]["gmd:southBoundLatitude"]["gco:Decimal"] = value

  def distributionFormat(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:distributionFormat"]["gmd:MD_Format"]["gmd:name"]["gco:CharacterString"] = value

  def publisher_name(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:distributor"]["gmd:MD_Distributor"]["gmd:distributorContact"]["gmd:CI_ResponsibleParty"]["gmd:organisationName"]["gco:CharacterString"] = value

  def publisher_url(self, url, url_name):
    self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:distributor"]["gmd:MD_Distributor"]["gmd:distributorContact"]["gmd:CI_ResponsibleParty"]["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:onlineResource"]["gmd:CI_OnlineResource"]["gmd:linkage"]["gmd:URL"] = url
    self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:distributor"]["gmd:MD_Distributor"]["gmd:distributorContact"]["gmd:CI_ResponsibleParty"]["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:onlineResource"]["gmd:CI_OnlineResource"]["gmd:name"]["gco:CharacterString"] = url_name

  LICENSE_INFO = {
    "CC0-1.0": ("CC0 1.0 Universal (Public Domain Dedication)", "https://creativecommons.org/publicdomain/zero/1.0/"),
    "CC-BY-4.0": ("Creative Commons CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"),
    "CC-BY-SA-4.0": ("Creative Commons CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
    "CC-BY-NC-4.0": ("Creative Commons CC BY-NC 4.0", "https://creativecommons.org/licenses/by-nc/4.0/"),
    "CC-BY-NC-SA-4.0": ("Creative Commons CC BY-NC-SA 4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
  }

  def license(self, value):
    # value is ERDDAP's own `license` global attribute - one of the CC codes
    # the CMS's creation form now offers, or (for datasets created before that,
    # or hand-edited since) arbitrary free text / ERDDAP's own "[standard]"
    # disclaimer keyword. The static template this class starts from always
    # hardcoded CC BY-NC-SA 4.0 here, regardless of what the dataset actually
    # declared - write the real value instead. Known CC codes get a proper
    # Creative Commons URL (gmx:Anchor, same shape the template always used);
    # anything else is written as plain text, since there's no reliable URL
    # for free text or "[standard]".
    legal_constraints = self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:resourceConstraints"]["gmd:MD_LegalConstraints"]
    if value in self.LICENSE_INFO:
      name, url = self.LICENSE_INFO[value]
      legal_constraints["gmd:useLimitation"] = {
        "gmx:Anchor": {"@xlink:href": url, "#text": name}
      }
    else:
      legal_constraints["gmd:useLimitation"] = {
        "gco:CharacterString": value
      }

  def set_embargo(self, note):
    # marks the record as under embargo/restricted access (e.g. the dataset has
    # an ERDDAP <accessibleTo>) - standard ISO 19115 practice: an accessConstraints
    # code plus a human-readable note, alongside the existing useLimitation (license)
    legal_constraints = self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:resourceConstraints"]["gmd:MD_LegalConstraints"]
    legal_constraints["gmd:accessConstraints"] = {
      "gmd:MD_RestrictionCode": {
        "@codeList": "http://standards.iso.org/iso/19139/resources/gmxCodelists.xml#MD_RestrictionCode",
        "@codeListValue": "otherRestrictions"
      }
    }
    legal_constraints["gmd:otherConstraints"] = { "gco:CharacterString": note }

  def lineage(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:dataQualityInfo"]["gmd:DQ_DataQuality"]["gmd:lineage"]["gmd:LI_Lineage"]["gmd:statement"]["gco:CharacterString"] = value

  def begin_time_period(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:extent"]["gmd:EX_Extent"]["gmd:temporalElement"]["gmd:EX_TemporalExtent"]["gmd:extent"]["gml:TimePeriod"]["gml:beginPosition"] = value
  
  def end_time_period(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:extent"]["gmd:EX_Extent"]["gmd:temporalElement"]["gmd:EX_TemporalExtent"]["gmd:extent"]["gml:TimePeriod"]["gml:endPosition"] = value

  def own_data_links(self, urls):
    """The dataset's own ERDDAP links (data access and info page), whether
    this export writes them or not: on a re-export, those the CMS doesn't
    write now are dropped from the GeoNetwork record (see
    keep_from_existing_record), e.g. the download links of a dataset that
    went under embargo."""
    self.owned_link_urls = {_url_key(u) for u in urls if u}

  def add_link(self, link=None, protocol=None, name=None, description=None):
    if "gmd:transferOptions" not in self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"].keys():
      self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"].update({"gmd:transferOptions": {"gmd:MD_DigitalTransferOptions" : [] }})
    
    resource = {
      "gmd:linkage" : { "gmd:URL" : link },
      "gmd:protocol" : { "gco:CharacterString" : protocol },
      "gmd:name" : { "gco:CharacterString" :  name },
    }
    if description is not None:
      resource["gmd:description"] = { "gco:CharacterString" :  description }
    self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"].append({
      "gmd:onLine" : { "gmd:CI_OnlineResource" : resource }
    })

  def keywords(self, freetext, gcmd_concepts):
    # freetext: list of plain keywords; gcmd_concepts: list of (label, uri)
    # found in GeoNetwork's GCMD thesaurus. Each keyword gets its own
    # gmd:keyword; the GCMD ones go in their own block that cites the
    # thesaurus, with a gmx:Anchor to the concept, so GeoNetwork treats them
    # as thesaurus keywords and not as free text.
    blocks = []
    if freetext:
      blocks.append({"gmd:MD_Keywords": {
        "gmd:keyword": [{"gco:CharacterString": k} for k in freetext],
      }})
    if gcmd_concepts:
      thesaurus = "external.theme.gcmd-sciencekeywords"
      blocks.append({"gmd:MD_Keywords": {
        "gmd:keyword": [{"gmx:Anchor": {"@xlink:href": uri, "#text": label}} for label, uri in gcmd_concepts],
        "gmd:type": {"gmd:MD_KeywordTypeCode": {
          "@codeList": "http://standards.iso.org/iso/19139/resources/gmxCodelists.xml#MD_KeywordTypeCode",
          "@codeListValue": "theme",
        }},
        "gmd:thesaurusName": {"gmd:CI_Citation": {
          "gmd:title": {"gco:CharacterString": "GCMD - Science Keywords"},
          "gmd:date": {"gmd:CI_Date": {
            "gmd:date": {"gco:Date": "2015-07-17"},
            "gmd:dateType": {"gmd:CI_DateTypeCode": {
              "@codeList": "http://standards.iso.org/iso/19139/resources/gmxCodelists.xml#CI_DateTypeCode",
              "@codeListValue": "publication",
            }},
          }},
          "gmd:identifier": {"gmd:MD_Identifier": {"gmd:code": {"gmx:Anchor": {
            "@xlink:href": f"{self.geonetwork_url}/srv/api/registries/vocabularies/{thesaurus}",
            "#text": f"geonetwork.thesaurus.{thesaurus}",
          }}}},
        }},
      }})
    if not blocks:
      blocks.append({"gmd:MD_Keywords": {"gmd:keyword": {"@gco:nilReason": "missing", "gco:CharacterString": None}}})
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:descriptiveKeywords"] = blocks


  def add_dois(self, value, lookup=None):
    """DOIs from the ERDDAP attribute `doi` (one or more, ';'-separated).

    A DOI of the data themselves (Zenodo, PANGAEA, ...) becomes a DOI link
    and a citation identifier, the way GeoNetwork's own DOI workflow writes
    them, so the record shows that the data already have a DOI (and nobody
    asks GeoNetwork for a second one). A DOI of something else (a paper, a
    report) is only a "Related publication" link: it is not the dataset's
    identifier.

    lookup(doi) returns doi_metadata.fetch()'s dict or None: its title goes
    in the link description and its type tells the two cases apart. Without
    it (doi.org not reachable) a DOI counts as the data's, as before."""
    dois = parse_dois(value)
    if not dois:
      return []
    citation = self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"] \
      ["gmd:citation"]["gmd:CI_Citation"]
    identifiers = _as_list(citation.get("gmd:identifier"))
    for doi in dois:
      url = f"https://doi.org/{doi}"
      meta = lookup(doi) if lookup else None
      description = doi_metadata.link_description(meta)
      if meta and not meta["is_data"]:
        self.add_link(url, "WWW:LINK-1.0-http--link", "Related publication", description)
        continue
      self.add_link(url, "DOI", "Digital Object Identifier (DOI)", description)
      identifiers.append({"gmd:MD_Identifier": {"gmd:code": {
        "gmx:Anchor": {"@xlink:href": url, "#text": doi}}}})
    if identifiers:
      citation["gmd:identifier"] = identifiers
    return dois

  def exported_keywords(self):
    """The keywords this export writes, by block kind (see _keyword_key):
    saved by the CMS after the export, so the next one knows which keywords
    of the GN record came from the CMS and which were added in GeoNetwork."""
    blocks = self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"] \
      .get("gmd:descriptiveKeywords")
    exported = {}
    for block in _as_list(blocks):
      labels = [_keyword_label(k) for k in _keyword_items(block)]
      labels = [l for l in labels if l]
      if labels:
        exported.setdefault(_keyword_key(block), []).extend(labels)
    return exported

  def exported_fields(self):
    """Title, abstract and contacts as this export takes them from ERDDAP,
    normalized (see _field_values): saved by the CMS after the export, so
    the next one can tell a value edited in GeoNetwork from one the CMS sent
    earlier (see keep_from_existing_record)."""
    return _field_values(self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"])

  def keep_from_existing_record(self, extras, previous_keywords=None, previous_fields=None):
    """Merge the CMS export into the existing GeoNetwork record (see
    iso_uuid.gn_record_extras): an overwrite import replaces the whole
    record, so whatever the CMS doesn't fill itself must be in this file.

    The CMS replaces only what it derives from ERDDAP and the CMS: file
    identifier, metadata contact and date stamp, title and its creation/
    publication dates, abstract, points of contact, license/embargo
    constraints, extent, its own free-text keyword block, distribution format
    and distributor, its own links, lineage statement. Everything else of the
    GN record stays as it is: DOI (citation identifier and link), other links,
    thesaurus and hand-made keywords, overview image, topic category,
    associations, parent record, status, maintenance, other citation dates
    and responsible parties, other dataQualityInfo blocks, any element the CMS
    template doesn't have. Template defaults (language, status, spatial
    resolution, ...) are used only when the GN record has none.

    previous_keywords: exported_keywords() of the previous export (None if
    unknown), see _merge_keywords().

    Title, abstract and contacts come from the CMS unless they were edited
    in GeoNetwork: the GN value is kept when it differs both from what this
    export would write and from what the CMS wrote last time
    (previous_fields, exported_fields() of the previous export; None if the
    CMS never exported this dataset, e.g. records written by hand, whose
    differing values are then all kept). self.kept_from_gn lists the fields
    kept, for the message shown after the download."""
    self.kept_from_gn = []
    gn = extras.get("record")
    if not gn:
      return
    cms = self.mydict["gmd:MD_Metadata"]
    cms_values = _field_values(cms.get("gmd:identificationInfo"))
    gn_values = _field_values(gn.get("gmd:identificationInfo"))
    for field in ("title", "abstract", "contacts"):
      if _gn_edited(field, cms_values.get(field), gn_values.get(field), previous_fields):
        self.kept_from_gn.append(field)
    keep = set(self.kept_from_gn)
    self.mydict["gmd:MD_Metadata"] = _merge(cms, gn, MD_METADATA_ORDER, MD_METADATA_OWNED, {
      "gmd:identificationInfo": lambda c, g: _merge_identification(c, g, previous_keywords, keep),
      "gmd:distributionInfo": lambda c, g: _merge_distribution(c, g, getattr(self, "owned_link_urls", None)),
      "gmd:dataQualityInfo": _merge_data_quality,
    })

  def link_organisations(self, resolve, known=None):
    """Write every organisationName that resolve(name) identifies (ror.lookup:
    an https://ror.org/... link, or None) as a gmx:Anchor to it, like an
    ORCID on a person's name: GeoNetwork shows the name, MET Norway's
    iso-to-mmd (SIOS) reads the link. known: {name: url} given by the
    dataset itself (EMSO institution_ror_uri), used before resolve."""
    known = {k.strip(): v for k, v in (known or {}).items() if isinstance(k, str) and v}
    links = {}

    def link(name):
      if name not in links:
        links[name] = known.get(name) or resolve(name)
      return links[name]

    def walk(node):
      if isinstance(node, list):
        for item in node:
          walk(item)
      elif isinstance(node, dict):
        org = node.get("gmd:organisationName")
        if isinstance(org, dict) and isinstance(org.get("gco:CharacterString"), str):
          name = org["gco:CharacterString"].strip()
          url = link(name) if name else None
          if url:
            node["gmd:organisationName"] = {"gmx:Anchor": {"@xlink:href": url, "#text": name}}
        for key, value in node.items():
          if key != "gmd:organisationName":
            walk(value)

    walk(self.mydict)

  def generateXML(self, filename):
    text = xmltodict.unparse(self.mydict, pretty=True, full_document=False)
    Path('/var/www/html/frontend/metadata').mkdir(parents=False, exist_ok=True)
    f = open(f'/var/www/html/frontend/metadata/{filename}.xml', 'w')
    f.write(text)
    f.close()

def individual_name(name, orcid=None):
  """gmd:individualName content: the name, as a gmx:Anchor linking to the
  person's ORCID when there is one. Stock GeoNetwork 4.4 drops an Anchor
  name from the index (the record page shows no name) and its DataCite
  crosswalk ignores the link: both need our patched index.xsl and
  datacite/view.xsl (both on NADC since 2026-12-03)."""
  if orcid:
    return {"gmx:Anchor": {"@xlink:href": f"https://orcid.org/{orcid}", "#text": name}}
  return {"gco:CharacterString": name}


# ISO 19139 element order (xmltodict keeps dict order = XML order)
MD_METADATA_ORDER = [
  "gmd:fileIdentifier", "gmd:language", "gmd:characterSet", "gmd:parentIdentifier",
  "gmd:hierarchyLevel", "gmd:hierarchyLevelName", "gmd:contact", "gmd:dateStamp",
  "gmd:metadataStandardName", "gmd:metadataStandardVersion", "gmd:dataSetURI", "gmd:locale",
  "gmd:spatialRepresentationInfo", "gmd:referenceSystemInfo", "gmd:metadataExtensionInfo",
  "gmd:identificationInfo", "gmd:contentInfo", "gmd:distributionInfo", "gmd:dataQualityInfo",
  "gmd:portrayalCatalogueInfo", "gmd:metadataConstraints", "gmd:applicationSchemaInfo",
  "gmd:metadataMaintenance", "gmd:series", "gmd:describes", "gmd:propertyType",
  "gmd:featureType", "gmd:featureAttribute"]
MD_METADATA_OWNED = {"gmd:fileIdentifier", "gmd:contact", "gmd:dateStamp"}

DATA_IDENTIFICATION_ORDER = [
  "gmd:citation", "gmd:abstract", "gmd:purpose", "gmd:credit", "gmd:status", "gmd:pointOfContact",
  "gmd:resourceMaintenance", "gmd:graphicOverview", "gmd:resourceFormat",
  "gmd:descriptiveKeywords", "gmd:resourceSpecificUsage", "gmd:resourceConstraints",
  "gmd:aggregationInfo", "gmd:spatialRepresentationType", "gmd:spatialResolution",
  "gmd:language", "gmd:characterSet", "gmd:topicCategory", "gmd:environmentDescription",
  "gmd:extent", "gmd:supplementalInformation"]
DATA_IDENTIFICATION_OWNED = {"gmd:abstract", "gmd:pointOfContact", "gmd:extent"}

CITATION_ORDER = [
  "gmd:title", "gmd:alternateTitle", "gmd:date", "gmd:edition", "gmd:editionDate",
  "gmd:identifier", "gmd:citedResponsibleParty", "gmd:presentationForm", "gmd:series",
  "gmd:otherCitationDetails", "gmd:collectiveTitle", "gmd:ISBN", "gmd:ISSN"]

DISTRIBUTION_ORDER = ["gmd:distributionFormat", "gmd:distributor", "gmd:transferOptions"]
DISTRIBUTION_OWNED = {"gmd:distributionFormat", "gmd:distributor"}

_MISSING = object()


def set_party_name(party, name, organisation, creator_type=None, orcid=None):
  """Write who a gmd:CI_ResponsibleParty is, by ACDD creator_type
  (see creator.creator_kind): a person as individualName with the
  organisation; an institution or group as organisationName only, with no
  individualName (so GeoNetwork and the DataCite crosswalk see an
  organisation, not a person called like one); a position as positionName,
  with the organisation. orcid: a person's ORCID iD, written as a link on
  individualName (see individual_name). Element order is ISO's: individualName,
  organisationName, positionName, then the rest."""
  kind = creator_kind(creator_type)
  if kind == "organisation":
    individual, org, position = None, name, None
  elif kind == "position":
    individual, org, position = None, organisation, name
  else:
    individual, org, position = name, organisation, None
  rest = [(k, v) for k, v in party.items()
          if k not in ("gmd:individualName", "gmd:organisationName", "gmd:positionName")]
  party.clear()
  if individual:   # an empty name is an organisation: organisationName only
    party["gmd:individualName"] = individual_name(individual, orcid)
  party["gmd:organisationName"] = {"gco:CharacterString": org or ""}
  if position is not None:
    party["gmd:positionName"] = {"gco:CharacterString": position}
  party.update(rest)


def _as_list(value):
  if value is None:
    return []
  return value if isinstance(value, list) else [value]


def _merge(cms, gn, order, owned, special=None):
  """One element merged: keys in `owned` come from the CMS, keys in
  `special` from special[key](cms_value, gn_value), any other key from the GN
  record when it has it (else the CMS template's). Attributes (namespaces...)
  from both. Keys are written in schema `order`; keys not in it (another
  schema's elements) keep their place after the known ones."""
  special = special or {}
  cms = cms if isinstance(cms, dict) else {}
  gn = gn if isinstance(gn, dict) else {}
  result = {}
  for key, value in gn.items():
    if key.startswith("@"):
      result[key] = value
  for key, value in cms.items():
    if key.startswith("@") and key not in result:
      result[key] = value
  keys = [k for k in order if k in cms or k in gn]
  keys += [k for k in list(gn) + list(cms)
           if not k.startswith("@") and k not in order and k not in keys]
  for key in keys:
    if key in special:
      value = special[key](cms.get(key), gn.get(key))
    elif key in owned:
      value = cms.get(key, _MISSING)
    elif key in gn:
      value = gn[key]
    else:
      value = cms.get(key, _MISSING)
    if value is not _MISSING and value is not None:
      result[key] = value
  return result


def _single(value):
  """The first item of a maybe-list element (the CMS writes one)."""
  items = _as_list(value)
  return items[0] if items else None


def _merge_identification(cms_info, gn_info, previous_keywords=None, keep=frozenset()):
  # keep: fields edited in GeoNetwork ("title", "abstract", "contacts"),
  # taken from the GN record instead of the CMS
  cms = (_single(cms_info) or {}).get("gmd:MD_DataIdentification")
  gn_items = _as_list(gn_info)
  gn_first = _single(gn_info) or {}
  gn = gn_first.get("gmd:MD_DataIdentification")
  if not isinstance(gn, dict):   # e.g. srv:SV_ServiceIdentification: not ours to merge
    return cms_info
  owned = set(DATA_IDENTIFICATION_OWNED)
  if "abstract" in keep:
    owned.discard("gmd:abstract")
  if "contacts" in keep:
    owned.discard("gmd:pointOfContact")
  merged = _merge(cms, gn, DATA_IDENTIFICATION_ORDER, owned, {
    "gmd:citation": lambda c, g: _merge_citation(c, g, "title" in keep),
    "gmd:descriptiveKeywords": lambda c, g: _merge_keywords(c, g, previous_keywords),
    "gmd:resourceConstraints": _merge_constraints,
  })
  first = dict(gn_first, **{"gmd:MD_DataIdentification": merged})
  return [first] + gn_items[1:] if len(gn_items) > 1 else first


def _node_text(node):
  """Text of a gco:CharacterString / gmx:Anchor element (or a plain string)."""
  if isinstance(node, str):
    return node
  if not isinstance(node, dict):
    return ""
  for key in ("gco:CharacterString", "gmx:Anchor"):
    value = node.get(key)
    if isinstance(value, dict):
      value = value.get("#text")
    if isinstance(value, str):
      return value
  return ""


def _norm(text):
  return " ".join((text or "").split())


def _contact_values(point_of_contacts):
  """Contacts as sorted [name, organisation, email, role(, orcid link)] lists, normalized
  (case and spaces), so the same people in another order compare equal."""
  result = []
  for item in _as_list(point_of_contacts):
    party = (item or {}).get("gmd:CI_ResponsibleParty") if isinstance(item, dict) else None
    if not isinstance(party, dict):
      continue
    contact = ((party.get("gmd:contactInfo") or {}).get("gmd:CI_Contact") or {})
    address = ((contact.get("gmd:address") or {}).get("gmd:CI_Address") or {})
    role = ((party.get("gmd:role") or {}).get("gmd:CI_RoleCode") or {})
    values = [_norm(_node_text(party.get("gmd:individualName"))).lower(),
              _norm(_node_text(party.get("gmd:organisationName"))).lower(),
              _norm(_node_text(address.get("gmd:electronicMailAddress"))).lower(),
              (role.get("@codeListValue") or "") if isinstance(role, dict) else ""]
    # the ORCID link of the name, only when there is one: contacts saved
    # by earlier exports (4 values) still compare equal
    anchor = (party.get("gmd:individualName") or {}).get("gmx:Anchor") if isinstance(party.get("gmd:individualName"), dict) else None
    href = anchor.get("@xlink:href") if isinstance(anchor, dict) else None
    if href:
      values.append(href.strip())
    result.append(values)
  return sorted(result)


def _field_values(identification_info):
  """{"title", "abstract", "contacts"} of a gmd:identificationInfo, normalized."""
  di = (_single(identification_info) or {}).get("gmd:MD_DataIdentification")
  if not isinstance(di, dict):
    return {}
  citation = ((di.get("gmd:citation") or {}).get("gmd:CI_Citation") or {})
  return {"title": _norm(_node_text(citation.get("gmd:title"))),
          "abstract": _norm(_node_text(di.get("gmd:abstract"))),
          "contacts": _contact_values(di.get("gmd:pointOfContact"))}


def _gn_edited(field, cms_value, gn_value, previous_fields):
  """True when the GN record's value of field was edited in GeoNetwork and
  must be kept: GN has one, it differs from what the CMS writes now, and it
  is not what the CMS wrote last time (unknown: the CMS never exported it)."""
  if not gn_value or gn_value == cms_value:
    return False
  if previous_fields is not None and previous_fields.get(field) == gn_value:
    return False
  return True


def _merge_citation(cms_value, gn_value, keep_title=False):
  cms = (cms_value or {}).get("gmd:CI_Citation") or {}
  gn = (gn_value or {}).get("gmd:CI_Citation") or {}

  def dates(cms_dates, gn_dates):
    # the CMS's creation/publication dates, plus GN's other dates (revision...)
    own = _as_list(cms_dates)
    types = {_date_type(d) for d in own}
    return own + [d for d in _as_list(gn_dates) if _date_type(d) not in types] or None

  def identifier(cms_id, gn_id):
    # the CMS's identifiers (record page, DOIs written in ERDDAP) plus GN's
    # others (the DOI registered by GN's DOI workflow, ...), no doubles
    result, seen = [], set()
    for item in _as_list(cms_id) + _as_list(gn_id):
      key = _identifier_key(item)
      if item and key not in seen:
        seen.add(key)
        result.append(item)
    return (result if len(result) > 1 else result[0]) if result else None

  merged = _merge(cms, gn, CITATION_ORDER, set() if keep_title else {"gmd:title"},
                  {"gmd:date": dates, "gmd:identifier": identifier})
  return dict(gn_value or {}, **{"gmd:CI_Citation": merged})


_DOI_RE = re.compile(r'(10\.\d{4,9}/\S+)', re.I)


def parse_dois(value):
    """'10.5281/zenodo.1', 'https://doi.org/10.5281/zenodo.1', 'doi:10...',
    several separated by ';' or spaces -> ['10.5281/zenodo.1', ...]"""
    if not isinstance(value, str):
      return []
    dois = []
    for part in re.split(r'[;\s]+', value):
      match = _DOI_RE.search(part)
      if match:
        doi = match.group(1).rstrip('.,)')
        if doi.lower() not in [d.lower() for d in dois]:
          dois.append(doi)
    return dois


def _identifier_key(item):
    """What an identifier identifies: its code (text or link), normalized;
    a DOI counts the same as https://doi.org/<DOI>."""
    try:
      code = item["gmd:MD_Identifier"]["gmd:code"]
    except (KeyError, TypeError):
      return repr(item)
    anchor = code.get("gmx:Anchor") if isinstance(code, dict) else None
    if isinstance(anchor, dict):
      text = anchor.get("@xlink:href") or anchor.get("#text")
    else:
      text = code.get("gco:CharacterString") if isinstance(code, dict) else code
    if not isinstance(text, str):
      return repr(item)
    text = text.strip().rstrip("/").lower()
    dois = parse_dois(text)
    return f"doi:{dois[0].lower()}" if dois and "doi" in text else text


def _date_type(ci_date):
  try:
    return ci_date["gmd:CI_Date"]["gmd:dateType"]["gmd:CI_DateTypeCode"]["@codeListValue"]
  except (KeyError, TypeError):
    return None


_STANDARD_NAMES_RE = re.compile(r'^[a-z0-9_]+$')


def _is_cms_keyword_block(block):
  """The free-text block the CMS writes: ONE keyword holding the
  comma-separated standard_name values of the dataset, no thesaurus, no
  keyword type. Last export's version of it is replaced by the current one,
  not kept next to it - also when the names have changed since (e.g. fixed
  to CF names). A block made in the GeoNetwork editor has one keyword per
  element, so a single keyword is the CMS's when it holds a comma-separated
  list, or one CF-style name."""
  keywords = (block or {}).get("gmd:MD_Keywords")
  if not isinstance(keywords, dict):
    return False
  if keywords.get("gmd:thesaurusName") or keywords.get("gmd:type"):
    return False
  items = _as_list(keywords.get("gmd:keyword"))
  if len(items) != 1:
    return False
  item = items[0]
  text = item.get("gco:CharacterString") if isinstance(item, dict) else item
  if isinstance(text, dict):
    text = text.get("#text")
  if text is None:
    return True
  if not isinstance(text, str):
    return False
  text = text.strip()
  return not text or "," in text or bool(_STANDARD_NAMES_RE.match(text))


def _keyword_items(block):
  keywords = (block or {}).get("gmd:MD_Keywords")
  return _as_list(keywords.get("gmd:keyword")) if isinstance(keywords, dict) else []


def _keyword_label(item):
  """Text of a gmd:keyword (gco:CharacterString or gmx:Anchor)."""
  if not isinstance(item, dict):
    return item.strip() if isinstance(item, str) else None
  for key in ("gco:CharacterString", "gmx:Anchor"):
    value = item.get(key)
    if isinstance(value, dict):
      value = value.get("#text")
    if isinstance(value, str) and value.strip():
      return value.strip()
  return None


def _text(value):
  if isinstance(value, dict):
    value = value.get("gco:CharacterString") or value.get("gmx:Anchor")
    if isinstance(value, dict):
      value = value.get("#text")
  return value.strip() if isinstance(value, str) else ""


def _keyword_key(block):
  """Which kind of keyword block this is: thesaurus title + keyword type,
  e.g. "gcmd - science keywords|theme", or "|" for free text without type.
  Blocks of the same kind are merged keyword by keyword."""
  keywords = (block or {}).get("gmd:MD_Keywords") or {}
  if not isinstance(keywords, dict):
    return "|"
  citation = ((keywords.get("gmd:thesaurusName") or {}).get("gmd:CI_Citation") or {}) \
    if isinstance(keywords.get("gmd:thesaurusName"), dict) else {}
  title = _text(citation.get("gmd:title")).lower()
  code = keywords.get("gmd:type") or {}
  code = (code.get("gmd:MD_KeywordTypeCode") or {}) if isinstance(code, dict) else {}
  kind = code.get("@codeListValue", "") if isinstance(code, dict) else ""
  return f"{title}|{kind}"


def _merge_keywords(cms_value, gn_value, previous_keywords=None):
  """GN's keyword blocks with the CMS's keywords merged in, by block kind
  (same thesaurus and type):

      result = GN keywords - keywords of the previous CMS export + this export

  so keywords added in GeoNetwork stay, keywords removed from ERDDAP go,
  nothing is doubled, and a GN block of the same kind (e.g. the GCMD Science
  Keywords someone completed in GN) gets the CMS's keywords instead of a
  second GCMD block next to it. A block left empty is dropped.

  previous_keywords None (record never exported with this CMS version):
  the old free-text block of the CMS (one comma-separated keyword) is
  recognised by its shape and replaced; everything else is kept."""
  cms_blocks = [b for b in _as_list(cms_value) if b]
  previous = {k: {l.lower() for l in v} for k, v in (previous_keywords or {}).items()}
  result = []
  for block in _as_list(gn_value):
    if not block:
      continue
    if previous_keywords is None and _is_cms_keyword_block(block):
      continue
    gone = previous.get(_keyword_key(block), set())
    if gone:
      items = [k for k in _keyword_items(block) if (_keyword_label(k) or "").lower() not in gone]
      if not items:
        continue
      block = dict(block, **{"gmd:MD_Keywords": dict(block["gmd:MD_Keywords"], **{"gmd:keyword": items})})
    result.append(block)
  new_blocks = []   # CMS blocks of a kind GN doesn't have: they go first
  for cms_block in cms_blocks:
    items = [k for k in _keyword_items(cms_block) if _keyword_label(k)]
    if not items:   # the template's empty block: only when there is nothing else
      continue
    key = _keyword_key(cms_block)
    target = next((i for i, b in enumerate(result) if _keyword_key(b) == key), None)
    if target is None:
      new_blocks.append(cms_block)
      continue
    block = result[target]
    present = {(_keyword_label(k) or "").lower() for k in _keyword_items(block)}
    added = [k for k in items if _keyword_label(k).lower() not in present]
    if added:
      merged = _keyword_items(block) + added
      result[target] = dict(block, **{"gmd:MD_Keywords": dict(block["gmd:MD_Keywords"], **{"gmd:keyword": merged})})
  result = new_blocks + result
  if not result and cms_blocks:
    return cms_blocks   # nothing anywhere: keep the template's empty block
  return result or None


def _merge_constraints(cms_value, gn_value):
  # the CMS writes the license (and embargo) as MD_LegalConstraints: that
  # replaces GN's legal constraints, other kinds (security, ...) stay
  others = [c for c in _as_list(gn_value) if c and "gmd:MD_LegalConstraints" not in c]
  merged = _as_list(cms_value) + others
  return merged or None


def _merge_distribution(cms_info, gn_info, owned_urls=None):
  cms = (cms_info or {}).get("gmd:MD_Distribution") or {}
  gn_first = _single(gn_info) or {}
  gn = gn_first.get("gmd:MD_Distribution") or {}

  def transfer(cms_options, gn_options):
    # the CMS's links, then every GN link with another URL (DOI, project
    # pages, ...), all in one MD_DigitalTransferOptions. GN links to the
    # dataset's own ERDDAP pages (owned_urls) that the CMS doesn't write
    # this time are dropped: e.g. .csv/.nc after the dataset went under
    # embargo, the info page after the embargo ended
    def onlines_of(blocks):
      for block in _as_list(blocks):
        for options in _as_list((block or {}).get("gmd:MD_DigitalTransferOptions")):
          for online in _as_list((options or {}).get("gmd:onLine")):
            if online and online.get("gmd:CI_OnlineResource"):
              yield online
    cms_onlines = list(onlines_of(cms_options))
    written = {_url_key(_link_url(o)) for o in cms_onlines}
    onlines = cms_onlines + [o for o in onlines_of(gn_options)
                             if not (owned_urls and _url_key(_link_url(o)) in owned_urls
                                     and _url_key(_link_url(o)) not in written)]
    seen, kept = {}, []
    for online in onlines:
      url = _link_url(online)
      if url in seen:
        # the CMS's link wins, but a description written in GeoNetwork (e.g.
        # the DOI title, when doi.org could not be asked) is not dropped
        first = seen[url]["gmd:CI_OnlineResource"]
        other = online["gmd:CI_OnlineResource"]
        if (isinstance(first, dict) and isinstance(other, dict)
            and "gmd:description" not in first and "gmd:description" in other):
          first["gmd:description"] = other["gmd:description"]
        continue
      online = dict(online)
      if isinstance(online["gmd:CI_OnlineResource"], dict):
        online["gmd:CI_OnlineResource"] = dict(online["gmd:CI_OnlineResource"])
      seen[url] = online
      kept.append({"gmd:onLine": online})
    return {"gmd:MD_DigitalTransferOptions": kept} if kept else None

  merged = _merge(cms, gn, DISTRIBUTION_ORDER, DISTRIBUTION_OWNED, {"gmd:transferOptions": transfer})
  return dict(gn_first, **{"gmd:MD_Distribution": merged})


def _merge_data_quality(cms_info, gn_info):
  # the CMS owns the lineage statement (ERDDAP's history) of the first
  # DQ_DataQuality: GN's other blocks, scope, reports, process steps and
  # sources stay
  cms = (_single(cms_info) or {}).get("gmd:DQ_DataQuality") or {}
  gn_items = [i for i in _as_list(gn_info) if i]
  if not gn_items:
    return cms_info
  first = gn_items[0].get("gmd:DQ_DataQuality")
  if not isinstance(first, dict):
    return gn_info
  first = dict(first)
  cms_lineage = (cms.get("gmd:lineage") or {}).get("gmd:LI_Lineage") or {}
  gn_lineage = dict((first.get("gmd:lineage") or {}).get("gmd:LI_Lineage") or {})
  if "gmd:statement" in cms_lineage:
    items = [("gmd:statement", cms_lineage["gmd:statement"])]
    items += [(k, v) for k, v in gn_lineage.items() if k != "gmd:statement"]
    attrs = [(k, v) for k, v in items if k.startswith("@")]
    gn_lineage = dict(attrs + [(k, v) for k, v in items if not k.startswith("@")])
  lineage = dict(first.get("gmd:lineage") or {}, **{"gmd:LI_Lineage": gn_lineage})
  first = _merge(cms, first, ["gmd:scope", "gmd:report", "gmd:lineage"], set(),
                 {"gmd:lineage": lambda c, g: lineage})
  merged = [dict(gn_items[0], **{"gmd:DQ_DataQuality": first})] + gn_items[1:]
  return merged if len(merged) > 1 else merged[0]


def _url_key(url):
  """A URL compared without scheme, case of the host or final slash: an
  old export may link ERDDAP over http, a newer one over https."""
  if not isinstance(url, str):
    return None
  url = re.sub(r"^https?://", "", url.strip().rstrip("/"))
  host, sep, rest = url.partition("/")
  return host.lower() + sep + rest


def _link_url(online):
  """Normalized URL of a gmd:onLine fragment, for comparing links."""
  try:
    url = online["gmd:CI_OnlineResource"]["gmd:linkage"]["gmd:URL"]
  except (KeyError, TypeError):
    return None
  if isinstance(url, dict):
    url = url.get("#text")
  return url.strip().rstrip("/") if isinstance(url, str) else None
