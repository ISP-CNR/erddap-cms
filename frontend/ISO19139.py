import xmltodict
import uuid
import datetime
from main import app
from pathlib import Path
import os

filepath = '/var/www/html/frontend/static/xml/iso19139.xml'

class ISO19139:
  mydict = None
  id = None
  geonetwork_url = None
  link = None

  def __init__(self):
    iso8601timestamp = datetime.datetime.now().replace(microsecond=0).isoformat()
    self.id = str(uuid.uuid4())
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
    self.mydict["gmd:MD_Metadata"]["gmd:contact"]["gmd:CI_ResponsibleParty"]["gmd:individualName"]["gco:CharacterString"] = value

  def metadata_organization_name(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:contact"]["gmd:CI_ResponsibleParty"]["gmd:organisationName"]["gco:CharacterString"] = value

  def metadata_creator_email(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:contact"]["gmd:CI_ResponsibleParty"]["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = value

  def title(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:title"]["gco:CharacterString"] = value
  
  def dataset_creation_date(self,value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:date"][0]["gmd:CI_Date"]["gmd:date"]["gco:Date"] = value

  # needed for DOI request
  def dataset_publication_date(self,value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:citation"]["gmd:CI_Citation"]["gmd:date"][1]["gmd:CI_Date"]["gmd:date"]["gco:Date"] = value

  def abstract(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:abstract"]["gco:CharacterString"] = value

  def purpose(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:purpose"]["gco:CharacterString"] = value

  def PIfullname(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:pointOfContact"][0]["gmd:CI_ResponsibleParty"]["gmd:individualName"]["gco:CharacterString"] = value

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

  def addPoC(self, name, email, organisation):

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

        poc["gmd:individualName"]["gco:CharacterString"] = name

        poc["gmd:organisationName"]["gco:CharacterString"] = organisation

        poc["gmd:contactInfo"]["gmd:CI_Contact"]["gmd:address"]["gmd:CI_Address"]["gmd:electronicMailAddress"]["gco:CharacterString"] = email

        self._first_poc_used = True

        return

    # All following contributors:
    # Create a new pointOfContact.
    point_of_contacts.append(
        {
            "gmd:CI_ResponsibleParty": {
                "gmd:individualName": {
                    "gco:CharacterString": name
                },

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
                        "@codeListValue": "author"
                    }
                }
            }
        }
    )
 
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

  def add_link(self, link=None, protocol=None, name=None, description=None):
    if "gmd:transferOptions" not in self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"].keys():
      self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"].update({"gmd:transferOptions": {"gmd:MD_DigitalTransferOptions" : [] }})
    
    self.mydict["gmd:MD_Metadata"]["gmd:distributionInfo"]["gmd:MD_Distribution"]["gmd:transferOptions"]["gmd:MD_DigitalTransferOptions"].append({
      "gmd:onLine" : {
        "gmd:CI_OnlineResource" : {
          "gmd:linkage" : { "gmd:URL" : link },
          "gmd:protocol" : { "gco:CharacterString" : protocol },
          "gmd:name" : { "gco:CharacterString" :  name },
          "gmd:description" : { "gco:CharacterString" :  description }
        }
      }
    })

  def keywords_freetext(self, value):
    self.mydict["gmd:MD_Metadata"]["gmd:identificationInfo"]["gmd:MD_DataIdentification"]["gmd:descriptiveKeywords"]["gmd:MD_Keywords"]["gmd:keyword"]["gco:CharacterString"] = value


  def generateXML(self, filename):
    text = xmltodict.unparse(self.mydict, pretty=True, full_document=False)
    Path('/var/www/html/frontend/metadata').mkdir(parents=False, exist_ok=True)
    f = open(f'/var/www/html/frontend/metadata/{filename}.xml', 'w')
    f.write(text)
    f.close()