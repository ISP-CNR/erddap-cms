import os, xmltodict
from flask import request, send_from_directory, jsonify
from utils import *
from main import app
import multiauth
from Dataset import Dataset, FORCE_LIST
from ISO19139 import ISO19139
import iso_uuid
import publish_one
import doi_metadata
import standardnames
import urllib.parse
import gcmd
import units_check
import contributors
import ror
import base64
import tempfile
import netCDF4 as nc
from datetime import datetime
import uuid
from erddapy import ERDDAP
import shutil
import requests
from pathlib import Path
from logger_config import logger

@app.after_request
def after_request(response):
  if request.path == f"{URL_PATH}/api/dataset/iso19139":
    # missing when no XML was written (e.g. dataset not published)
    shutil.rmtree('/var/www/html/frontend/metadata', ignore_errors=True)
    
  return response

## Site API

@app.route(f"{URL_PATH}/api/dataset/xml/validate")
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def validate(dataset):
    cd_output, cd_error = compile_datasets_xml()
    output, error = validate_dataset(dataset.id)

    blocks = split_asterisks_blocks(output.splitlines())
    # DasDds.sh produced no stdout at all (e.g. it failed before printing
    # anything) - fall back to stderr instead of crashing on an empty list.
    last_error = blocks[-1] if blocks else error
    successfully = os.stat("/erddapData/logs/DasDds.out").st_size != 0

    error_summary = None if successfully else summarize_validation_error(output)

    multiauth.set_dataset_validity(dataset.id, successfully)

    # Flask will automatically call Jsonify to trasform this dict into JSON response
    return { "output": trim_dasdds_startup(output), "error": error, "successfully": successfully, "relevant_error": last_error, "error_summary": error_summary}

@app.route(f"{URL_PATH}/api/dataset/xml/save", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def save(dataset):
    was_private = bool(dataset.accessible_to)
    was_active = dataset.active

    filepath = xmldir+"/"+dataset.filename
    filecontent = request.json['text']

    try:
        new_dataset = xmltodict.parse(filecontent, force_list=FORCE_LIST)['dataset']
    except Exception:
        new_dataset = None

    if not multiauth.current_user.is_admin():
        # the custom "Accessible to (ERDDAP roles)" field and the
        # "Graphs & metadata are public" checkbox are admin-only in the
        # edit form (edit.html) - enforce that here too, since a non-admin
        # with edit access to this dataset could otherwise POST arbitrary
        # XML directly and set accessibleTo to anything (e.g. "ADMIN")
        if new_dataset is None:
            return {"error": "Invalid XML"}, 400

        new_accessible_to = new_dataset.get('accessibleTo')
        new_graphs = new_dataset.get('graphsAccessibleTo')
        default_accessible_to = f"PRIVATE_{dataset.id},ADMIN"

        if new_accessible_to and new_accessible_to != default_accessible_to:
            return {"error": "Only admins can set custom accessibleTo roles"}, 403
        if new_accessible_to and new_graphs != 'public':
            return {"error": "Only admins can restrict graphs/metadata access"}, 403
        if not new_accessible_to and new_graphs:
            return {"error": "graphsAccessibleTo without accessibleTo"}, 403

    if new_dataset is not None:
        # contributor_name/contributor_email/contributor_institution are
        # ";"-separated parallel lists (see edit.js's client-side check) -
        # the ISO19139/GeoNetwork export zips them by index, silently
        # leaving a blank email/institution for any contributor past the
        # end of the shorter list, so a mismatch here is a real data-quality
        # problem for the exported metadata rather than just a cosmetic one
        def _global_attribute(name):
            atts = new_dataset.get('addAttributes', {}).get('att', [])
            match = next((a for a in atts if isinstance(a, dict) and a.get('@name') == name), None)
            return match.get('#text', '') if match else ''

        def _entry_count(value):
            return len([v for v in value.split(';') if v.strip()])

        contributor_counts = {
            field: _entry_count(_global_attribute(field))
            for field in ('contributor_name', 'contributor_email', 'contributor_institution')
        }
        if len(set(contributor_counts.values())) > 1:
            return {
                "error": "contributor_name, contributor_email and contributor_institution must have "
                         f"the same number of ';'-separated entries (got {contributor_counts})"
            }, 400

        # contributor_role (ISO codes) is parallel to the names too, but an
        # old value kept as it was (EMSO roles, any length) is not checked
        roles = _global_attribute('contributor_role')
        role_count = len([r for r in contributors.split_roles(roles, contributor_counts['contributor_name']) if r])
        if roles and role_count != contributor_counts['contributor_name']:
            try:
                with open(filepath, encoding='utf-8') as previous:
                    previous_roles = iso_uuid.get_global_attribute(previous.read(), 'contributor_role')
            except OSError:
                previous_roles = None
            if roles != previous_roles:
                return {
                    "error": "contributor_role must have one entry per contributor_name "
                             f"(got {role_count} roles for {contributor_counts['contributor_name']} names)"
                }, 400

        # ORCID iDs (optional): one entry per contributor, each empty or a
        # valid ORCID (format and check digit)
        orcids = _global_attribute('contributor_orcid')
        if orcids:
            entries = [v.strip() for v in orcids.split(';')]
            if len(entries) != contributor_counts['contributor_name']:
                return {
                    "error": "contributor_orcid must have one entry (possibly empty) per contributor_name "
                             f"(got {len(entries)} for {contributor_counts['contributor_name']} names)"
                }, 400
        else:
            entries = []
        bad = [v for v in entries + [_global_attribute('creator_orcid').strip()]
               if v and contributors.normalize_orcid(v) is None]
        if bad:
            return {"error": f"not a valid ORCID iD: {', '.join(bad)} (expected e.g. 0000-0002-1825-0097)"}, 400

    # standard_name is optional and kept only if it is a CF standard name
    # (same rule as the edit page, here also for the XML tab)
    try:
        with open(filepath, encoding='utf-8') as previous:
            previous_content = previous.read()
    except OSError:
        previous_content = None
    filecontent, removed_standard_names = clean_standard_names(filecontent, previous_content)
    if removed_standard_names:
        logger.info("dataset %s: removed standard_name not in the CF table: %s", dataset.id, removed_standard_names)

    # standard_name_vocabulary names the CF table the CMS checks standard_name
    # against (standardnames.py): written only when the dataset has none, so
    # a value set on purpose ("CF Standard Name Table v95, SeaDataNet NERC")
    # is kept
    try:
        if not (iso_uuid.get_global_attribute(filecontent, 'standard_name_vocabulary') or '').strip():
            filecontent = iso_uuid.set_global_attribute(
                filecontent, 'standard_name_vocabulary', standardnames.CF_STANDARD_NAME_VOCABULARY)
    except ValueError:
        pass   # no global <addAttributes> (*FromErddap)

    # metadata_link (the GeoNetwork record URL) is written by the ISO export
    # from datasets.iso_uuid: only admins can change it (see
    # iso_uuid.metadata_link_on_save())
    save_warning = None
    if new_dataset is not None:
        try:
            previous_link = dataset._get_global_attribute('metadata_link')
        except (KeyError, TypeError):
            previous_link = ""
        geonetwork_url = os.environ.get('GEONETWORK_URL', '')
        link, new_uuid, save_warning = iso_uuid.metadata_link_on_save(
            multiauth.current_user.is_admin(), _global_attribute('metadata_link'), previous_link,
            multiauth.get_dataset_iso_uuid(dataset.id), geonetwork_url)
        if link is not iso_uuid.UNCHANGED:
            try:
                filecontent = (iso_uuid.set_metadata_link(filecontent, link) if link
                               else iso_uuid.remove_metadata_link(filecontent))
            except ValueError:
                pass   # no global <addAttributes>: nothing to protect
        if new_uuid is not iso_uuid.UNCHANGED:
            multiauth.set_dataset_iso_uuid(dataset.id, new_uuid)
            app.logger.info("ISO record UUID for %s set by %s: %s", dataset.id,
                            multiauth.current_user, new_uuid)
            if new_uuid:
                try:
                    record = iso_uuid.gn_record_extras(geonetwork_url, new_uuid)
                    if not record["exists"]:
                        save_warning = (f"GeoNetwork has no record {new_uuid}: the next ISO export "
                                        "will create it with this identifier. Check the link if you "
                                        "meant an existing record.")
                except iso_uuid.GeoNetworkUnavailable:
                    save_warning = (f"GeoNetwork could not be reached to check record {new_uuid}; "
                                    "the link was saved anyway.")

    # Append two new lines after the filecontent if not already present
    if (filecontent[-1] != '\n'):
        filecontent = filecontent + '\n\n'

    f = open(filepath, 'w')
    f.write(filecontent)
    f.close()

    multiauth.set_dataset_validity(dataset.id, False)

    # notify admins the first time a dataset becomes private, so they know
    # to set up ERDDAP user access for it (see multiauth.ErddapUser) -
    # nothing else surfaces this otherwise
    if new_dataset is not None:
        is_private_now = bool(new_dataset.get('accessibleTo'))
        is_active_now = new_dataset.get('@active') == 'true'
    else:
        is_private_now = False
        is_active_now = False

    if is_active_now and not was_active:
        # let whoever asked for this (via "Request publish") know it happened -
        # creator_email is what we've got, since the requester might not have
        # one on file (ORCID/CNR SSO logins don't always expose an email), but
        # creator_email is a required field on every dataset
        if multiauth.get_dataset_publish_requested(dataset.id) and dataset.creator_email:
            try:
                subject = f'[{ERDDAP_BASE_URL}] ERDDAP CMS: your dataset was enabled'
                sender = os.environ['ERDDAP_emailSender']
                edit_url = f"{ERDDAP_BASE_URL}{URL_PATH}/xml/edit?id={dataset.id}"
                message = (
                    f"Good news - your dataset has been enabled by an admin, and will be published to ERDDAP "
                    f"shortly:\n\n"
                    f"Title: {dataset.title}\n"
                    f"Dataset ID: {dataset.id}\n"
                    f"Summary: {dataset.summary}\n"
                    f"Institution: {dataset.creator_institution}\n"
                    f"Creator: {dataset.creator_name} <{dataset.creator_email}>\n\n"
                    f"You can still make changes if needed - click Reload on the dataset's edit page to push "
                    f"them live right away:\n{edit_url}"
                )
                send_mail(app.mailer, subject, message, sender, [dataset.creator_email])
            except Exception as e:
                logger.exception(e)
        # a fresh "Request publish" is meaningful again once the dataset is
        # disabled again in the future
        multiauth.set_dataset_publish_requested(dataset.id, False)

    if is_private_now and not was_private:
        # best-effort: the dataset is already saved at this point regardless
        # of whether this notification succeeds, so a missing env var or an
        # unreachable SMTP server shouldn't turn an otherwise-successful save
        # into a 500
        try:
            subject = f'[{ERDDAP_BASE_URL}] ERDDAP CMS: a dataset was marked private'
            sender = os.environ['ERDDAP_emailSender']
            recipients = [os.environ['ERDDAP_emailEverythingTo']]
            message = (
                f"Hey admin, user {multiauth.current_user.name or multiauth.current_user.id} just marked "
                f"dataset '{dataset.title}' (id {dataset.id}) as private.\n\n"
                f"Set up ERDDAP user access for it under \"ERDDAP users\" - unless a custom role was "
                f"picked, the default is PRIVATE_{dataset.id} (plus ADMIN, which can access every "
                f"private dataset)."
            )
            send_mail(app.mailer, subject, message, sender, recipients)
        except Exception as e:
            logger.exception(e)

    if save_warning:
        return { "result": "ok", "warning": save_warning }
    return "ok"

@app.route(f"{URL_PATH}/api/dataset/reload")
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def reload(dataset):
  # a disabled dataset is never actually served by ERDDAP regardless of how
  # many times it's reloaded - and only an admin can enable one (edit.html)
  # - so for a non-admin on a disabled dataset, "Publish" can't do anything
  # useful. Notify an admin to come enable it instead.
  if not multiauth.current_user.is_admin() and not dataset.active:
      already_requested = multiauth.get_dataset_publish_requested(dataset.id)
      if not already_requested:
          try:
              subject = f'[{ERDDAP_BASE_URL}] ERDDAP CMS: a dataset needs to be enabled'
              sender = os.environ['ERDDAP_emailSender']
              recipients = [os.environ['ERDDAP_emailEverythingTo']]
              message = (
                  f"Hey admin, user {multiauth.current_user.name or multiauth.current_user.id} "
                  f"requested that dataset '{dataset.title}' (id {dataset.id}) be published, but it's "
                  f"still disabled and only an admin can enable it.\n\n"
                  f"Enable it under \"Enable dataset\" on the dataset's edit page, then Publish it."
              )
              send_mail(app.mailer, subject, message, sender, recipients)
              multiauth.set_dataset_publish_requested(dataset.id, True)
          except Exception as e:
              logger.exception(e)
      return {"requested": True, "already_requested": already_requested}

  cd_output, cd_error = compile_datasets_xml()
  rd_output, rd_error = reload_dataset(dataset.id)

  # wait for the dataset to be actually reloaded
  time.sleep(5)

  # Flask will automatically call Jsonify to trasform this dict into JSON response
  return { 
    "compile_dataset_output": cd_output, 
    "compile_dataset_error": cd_error,
    "reload_dataset_output": rd_output,
    "reload_dataset_error": rd_error 
  } 


@app.route(f"{URL_PATH}/api/dataset/publishone", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def publish_single_dataset():
  """Publish only this dataset (see publish_one.py) and wait until ERDDAP
  serves it: used by "Publish and export" before the ISO export."""
  filename = os.path.basename(request.json['datasetFilename'])
  filepath = xmldir + "/" + filename
  dataset = Dataset(filepath)
  if not multiauth.current_user.can_read(dataset.id):
    return { "error" : "You don't have access to this dataset" }, 403
  if not dataset.active:
    return { "error" : "This dataset is disabled: an admin has to enable it first." }, 403
  # same rule as Publish on the edit page: a dataset ERDDAP cannot load
  # would be dropped from the catalogue
  if not multiauth.get_dataset_validity(dataset.id):
    return { "error" : "This dataset has not been validated since its last change: run "
             "Validate on its edit page, then export again." }, 409

  with open(filepath) as f:
    file_text = f.read()
  try:
    publish_one.write_live_block(file_text, dataset.id)
    publish_one.touch_flag(dataset.id)
  except publish_one.NotPublished:
    return { "error" : "This dataset is not in ERDDAP yet: use Publish on its edit page." }, 409

  def get_info(dataset_id):
    return get_dataset_info_from_ERDDAP(dataset_id)
  try:
    _, differs = publish_one.wait_until_loaded(dataset.id, file_text, get_info)
  except publish_one.ReloadFailed as e:
    app.logger.warning("publishone %s: %s", dataset.id, e)
    return { "error" : str(e) }, 502
  if differs:
    app.logger.warning("publishone %s: ERDDAP differs from the saved file on %s", dataset.id, differs)
  app.logger.info("publishone %s by %s", dataset.id, multiauth.current_user.id)
  return { "result": "ok" }


@app.route(f"{URL_PATH}/api/dataset/addvariable", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def addvariable(dataset):

    required=['cdm_data_type', 'title','Conventions','infoUrl','institution','summary','license']
  
    attribute_name=request.form["attribute_name"]
    attribute_value=request.form["attribute_value"]

    if attribute_name in required:
        return {"result": "error",
                    "message": "This attribute is required"
                }, 416
    else:            
        filepath = xmldir+"/"+dataset.filename  
        app.logger.info(filepath)
        with open(filepath, 'r') as f:
            text = f.read()
            mydict = dataset.mydict
            mydict['dataset']['addAttributes'] = edit_or_add_att(mydict['dataset']['addAttributes'], {'#text': attribute_value, '@name': attribute_name})
        
            text = xmltodict.unparse(mydict, pretty=True, full_document=False)

            f = open(filepath, 'w')
            f.write(text)
            f.close()     
    
        return{"result": "ok","message": "test"}

@app.route(f"{URL_PATH}/api/dataset/preview", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def dataset_preview():
    if 'file' not in request.files:
        return {"result": "error", "message": "No file provided"}, 416

    file = request.files['file']
    filename = clean_user_input(file.filename)

    if not validate_file_extension(filename, app.config['UPLOAD_EXTENSIONS']):
        return {"result": "error", "message": "File extension not allowed"}, 416

    with tempfile.TemporaryDirectory() as tempdir:
        temp_filename = f"{tempdir}/{filename}"
        file.save(temp_filename)
        strip_utf8_bom(temp_filename)
        file_size = os.path.getsize(temp_filename)

        try:
            preview = generate_dataset_preview(temp_filename, file_size)
        except UnicodeDecodeError as e:
            # normalize_text_encoding() gives up silently when even its
            # detected charset can't decode the file (e.g. a binary file
            # with a misleading .csv extension) - don't leak the raw
            # codec/byte-offset error to the user in that case
            logger.exception(e)
            return {"result": "error", "message": "This file doesn't look like a valid text/CSV file."}, 416
        except Exception as e:
            logger.exception(e)
            return {"result": "error", "message": f"Could not read file: {e}"}, 416

        return {"result": "ok", **preview}

@app.route(f"{URL_PATH}/api/dataset/newfromfile", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def dataset_create_newfromfile():
    dataset_name = clean_user_input(request.form['datasetNameInput'].strip())

    datasets_id_list = get_datasets_id_list()

    if dataset_name in datasets_id_list:
        return {"result": "error",
                 "message": "A dataset with the chosen name already exists, please choose another name."
               }, 416

    # if dataset_name == "":
    #     return {"result": "error",
    #              "message": "The dataset name cannot be empty."
    #            }, 416

    if not validate_file_extension(clean_user_input(request.files['file'].filename), app.config['UPLOAD_EXTENSIONS']):
        return { "result": "error",
                 "message": "File extension not allowed"
               }, 416


    title = request.form["title"]
    summary = request.form["summary"]
    institution = request.form["institution"]
    infoUrl = request.form["infoUrl"]
    license = request.form.get("license", "CC-BY-4.0")

    if not institution.strip():
        return { "result": "error",
                 "message": "The institution field cannot be empty."
               }, 416
    cdm_data_type = request.form["cdm_data_type"]
    creator_email = request.form["creator_email"]
    #creator_email = multiauth.current_user.email
    creator_name = multiauth.current_user.name.title() or ""
    
    latitude = '="0.0"' if "latitude" not in request.form else f"=\"{request.form['latitude']}\"" if request.form['latitude'].replace('.','',1).replace('-','',1).isnumeric() else request.form['latitude']
    longitude = '="0.00"'if "longitude" not in request.form else f"=\"{request.form['longitude']}\"" if request.form['longitude'].replace('.','',1).replace('-','',1).isnumeric() else request.form['longitude']

    # short station code, only sent (and only used) when the file has no station
    # column - empty means fix_generated_xml falls back to DEFAULT_STATION_ID
    station_id = request.form.get("station_id", "").strip()
    if station_id and not STATION_ID_PATTERN.match(station_id):
        return { "result": "error",
                 "message": "The site ID can only contain letters, numbers, '_' and '-' (max 32 characters)."
               }, 416

    # create temp folder
    with tempfile.TemporaryDirectory() as tempdir:

        temp_filename = f"{tempdir}/{clean_user_input(request.files['file'].filename)}"
        request.files['file'].save(temp_filename)
        strip_utf8_bom(temp_filename)

        # if the NetCDF already declares a supported CF featureType, trust it over
        # the form's cdm_data_type - the file already states what it is
        detected_cdm_data_type = detect_cdm_data_type_from_netcdf(temp_filename)
        if detected_cdm_data_type:
            cdm_data_type = detected_cdm_data_type

        # generate the datasetID
        datasetID = uuid.uuid4().hex

        try:
            xml_content = generate_dataset_xml(temp_filename, title, summary, institution, infoUrl, cdm_data_type, quiet=False)
            dataset_dir = f"{datasets_data_dir}/{datasetID}/"
            xml_content = fix_generated_xml(xml_content, datasetID, station_id, cdm_data_type, creator_name, creator_email, latitude, longitude, dataset_dir, institution, infoUrl, temp_filename, license)
        except Exception as e:
          logger.exception(e)
          return {
                  "result": "error",
                  "message": str(e)
              }, 500
        

        if not os.path.exists(dataset_dir):
            os.mkdir(dataset_dir)

        filename = f"{dataset_dir}/{clean_user_input(request.files['file'].filename) }"

        # save the file in the dataset folder - from temp_filename (BOM already
        # stripped), not the original upload stream, so the file ERDDAP actually
        # serves matches the charset GenerateDatasetsXml detected and declared
        shutil.copy(temp_filename, filename)

        filepath = xmldir+"/"+datasetID+".xml"
        with open(filepath, 'w') as f:
            f.write(xml_content)
            f.write("\n\n")
                    
        if not multiauth.current_user.is_admin():
            multiauth.add_user_to_dataset(multiauth.current_user.id, datasetID)
            #send mail
            subject = f'[{ERDDAP_BASE_URL}] Hello from ERDDAP CMS!'
            sender = os.environ['ERDDAP_emailSender']
            recipients = [os.environ['ERDDAP_emailEverythingTo']]
            message = f"Hey admin, user id {multiauth.current_user.id} ({multiauth.current_user.name or 'email not setted'}) just created a dataset {dataset_name} with id {datasetID}!"
            send_mail(app.mailer, subject, message, sender, recipients)
        return { "result" : "ok" }

@app.route(f"{URL_PATH}/api/dataset/delete", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def dataset_delete(dataset):
    if dataset.id not in get_datasets_id_list():
        return { 
                 "result" : "error",
                 "message" : "This dataset does not exists."
               }

    if dataset.files_dir:
      # delete all files if any
      dataset_files_dir = dataset.files_dir
      if not os.path.exists(dataset_files_dir):
          return {
              "result": "error",
              "message": "The files directory does not exists on the server."
          }


      # remove all the files first
      files = get_dataset_files(dataset)
      for file in files:
          os.remove(f"{dataset_files_dir}/{file}")
      
      # remove the directory
      os.rmdir(dataset_files_dir)

    filepath = xmldir+"/"+dataset.filename

    # set dataset as inactive
    with open(filepath, 'r') as f:
        text = f.read()
        mydict = dataset.mydict
        mydict['dataset']['@active'] = "false"
        text = xmltodict.unparse(mydict, pretty=True, full_document=False)

    f = open(filepath, 'w')
    f.write(text)
    f.close()

    # flag the dataset
    compile_datasets_xml()
    reload_dataset(dataset.id)

    # remove the xml file
    os.remove(filepath)

    # recreate datasets.xml
    compile_datasets_xml()

    multiauth.delete_dataset_permissions(dataset.id)

    return {
        "result": "ok",
        "message": "dataset deleted."
    }


#TODO: Error handling
@app.route(f"{URL_PATH}/api/dataset/file/upload", methods=['PUT'])
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def dataset_file_upload(dataset):
    # the 'file' key is the HTML <input name="file"> name attibute. 
    if not validate_file_extension(clean_user_input(request.files['file'].filename), app.config['UPLOAD_EXTENSIONS']):
        return { "result": "error",
                 "message": "File extension not allowed"
               }, 416
    file = request.files['file']

    filename = clean_user_input(file.filename)
    app.logger.info(filename)

    target_path = os.path.join(dataset.files_dir, filename)
    if os.path.exists(target_path):
        return { "result": "error",
                 "message": f"A file named '{filename}' already exists in this dataset"
               }, 416

    file.save(target_path)

    warning = check_new_file_matches_dataset_schema(target_path, dataset.expected_source_names())

    return { "result": "ok", "warning": warning }

@app.route(f"{URL_PATH}/api/dataset/file/delete", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def dataset_file_delete(dataset):
    filepath = clean_user_input(request.json['filename'])
    try:
        os.remove(os.path.join(dataset.files_dir, filepath))
    except FileNotFoundError:
        return { "result": "File not found" },404

    return { "result": "ok" }

@app.route(f"{URL_PATH}/api/users/delete", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
@multiauth.admin_required
def delete_user():
    multiauth.delete_user(request.json['id'])
    return { "result": "ok" }

@app.route(f"{URL_PATH}/api/erddap-users/delete", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
@multiauth.admin_required
def delete_erddap_user():
    multiauth.delete_erddap_user(request.json['id'])
    return { "result": "ok" }


@app.route(f"{URL_PATH}/api/dataset/iso19139", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def dataset_generate_iso19139():

  filename = os.path.basename(request.json['datasetFilename'])

  # get the dataset info
  filepath = xmldir+"/"+filename
  dataset = Dataset(filepath)

  # the export writes the record UUID into the CMS database and the dataset
  # XML (metadata_link): only for people who can see the dataset in the CMS
  if not multiauth.current_user.can_read(dataset.id):
    return { "error" : "You don't have access to this dataset" }, 403

  if dataset.published == False:
    return { "error" : "Dataset is not published" }, 403

  # one request to ERDDAP for all the attributes below
  info = get_dataset_info_from_ERDDAP(dataset.id)

  # the ISO record is made from what ERDDAP serves: saved but unpublished
  # changes would be missing from it. index.js then offers "Publish and
  # export" (publish_single_dataset below). Both checks are needed: the live
  # datasets.xml can already hold the saved file without ERDDAP having
  # reloaded it (Validate recompiles datasets.xml), and what ERDDAP serves
  # can only be compared for the attributes the file itself sets
  try:
    with open(filepath) as f:
      file_text = f.read()
    with open(publish_one.LIVE_DATASETS_XML) as f:
      live_text = f.read()
    # right after "Publish and export" ERDDAP has reloaded the file
    # (publish_single_dataset waited for it): a difference left is one of
    # ERDDAP's rewrites, asking again would loop
    just_published = bool(request.json.get('justPublished'))
    unpublished = (publish_one.has_unpublished_changes(file_text, live_text, dataset.id)
                   or (not just_published and
                       bool(publish_one.mismatches(publish_one.expected_metadata(file_text),
                                                   publish_one.served_metadata(info)))))
  except publish_one.NotPublished:
    unpublished = True
  if unpublished:
    # like Publish on the edit page, "Publish and export" needs a Validate
    # passed after the last save (Save resets it)
    return { "error" : "This dataset has saved changes that are not published yet: the ISO "
             "metadata are made from the published version, so publish it first.",
             "unpublished": True,
             "validated": bool(multiauth.get_dataset_validity(dataset.id)) }, 409

  def attribute(name):
    return get_attribute_from_info(info, name)

  # the same record UUID on every export, so re-importing into GeoNetwork
  # updates the existing record (and its DOI) instead of creating a new one.
  # The CMS database has it from the first export on; before that, an admin
  # may have set metadata_link by hand, else GeoNetwork is searched for a
  # record of this dataset, else a new UUID is made
  geonetwork_url = os.environ['GEONETWORK_URL']
  try:
    current_link = dataset._get_global_attribute('metadata_link')
  except (KeyError, TypeError):   # *FromErddap or empty <addAttributes/>
    current_link = ""
  link_uuid = iso_uuid.uuid_from_metadata_link(current_link, geonetwork_url)
  db_uuid = multiauth.get_dataset_iso_uuid(dataset.id)
  # a dataset not linked yet (see iso_uuid_backfill.py) whose record is on GN
  # is linked to it here, instead of getting a duplicate
  lookup_result = {}
  def lookup():
    lookup_result["found"] = iso_uuid.find_gn_records(geonetwork_url, ERDDAP_BASE_URL, dataset.id,
                                                      attribute('infoUrl'), attribute('title'))
    return lookup_result["found"]
  try:
    # one ERDDAP dataset = one GN record: a dataset only described by records
    # shared with other datasets (paper, project, mooring...) gets its own
    # record, the notice below says so
    record_uuid, is_new = iso_uuid.resolve_iso_uuid(db_uuid or link_uuid, lookup, confirm_new=True)
  except iso_uuid.AmbiguousRecord as e:
    return { "error" : "Several GeoNetwork records link to this dataset ("
             + ", ".join(e.uuids) + "). An admin has to set the dataset attribute metadata_link to "
             f"the right one ({geonetwork_url}/srv/api/records/<uuid>), then export again." }, 409
  except iso_uuid.GeoNetworkUnavailable as e:
    app.logger.warning("GeoNetwork lookup for %s failed: %s", dataset.id, e)
    return { "error" : "GeoNetwork could not be searched for an existing record of "
             "this dataset, so the export was stopped to avoid creating a duplicate. "
             "Retry later, or ask an admin to set the dataset attribute metadata_link to the "
             "record URL." }, 503
  # keep what GeoNetwork curators added to the record (DOI, links, thesaurus
  # keywords, associations, parent): an overwrite import would remove them
  try:
    gn_extras = iso_uuid.gn_record_extras(geonetwork_url, record_uuid)
  except iso_uuid.GeoNetworkUnavailable as e:
    app.logger.warning("GeoNetwork record read for %s failed: %s", record_uuid, e)
    return { "error" : "GeoNetwork could not be read for the existing record of this "
             "dataset, so the export was stopped (importing it would remove the DOI link, "
             "keywords and associations added in GeoNetwork). Retry later." }, 503
  if not db_uuid:
    app.logger.info("ISO record UUID for %s: %s", dataset.id, record_uuid)
    multiauth.set_dataset_iso_uuid(dataset.id, record_uuid)

  # public copy in the dataset XML, unless it already says the same or links
  # another catalog (an author's link: kept). The dataset has no unpublished
  # changes (checked above), so only this dataset's block goes online and
  # ERDDAP reloads it in the background
  link_note = ""
  if link_uuid != record_uuid and not (current_link and link_uuid is None):
    try:
      with open(filepath) as f:
        text = f.read()
      text = iso_uuid.set_metadata_link(text, iso_uuid.metadata_link_url(geonetwork_url, record_uuid))
      with open(filepath, 'w') as f:
        f.write(text)
      try:
        publish_one.write_live_block(text, dataset.id)
        publish_one.touch_flag(dataset.id)
        link_note = (" The record URL was saved in the dataset as metadata_link and is "
                     "published in ERDDAP.")
      except Exception as e:
        app.logger.warning("metadata_link of %s not published: %s", dataset.id, e)
        link_note = (" The record URL was saved in the dataset as metadata_link: ERDDAP shows "
                     "it after the next Publish.")
    except Exception as e:   # e.g. *FromErddap datasets have no attributes of their own
      app.logger.warning("metadata_link not written for %s: %s", dataset.id, e)

  # told to the user after the download (index.js), so the GN import is done
  # the right way
  if gn_extras["private"]:
    notice = (f"This updates the existing GeoNetwork record {record_uuid}, which is not "
              "public: the CMS could not read it, so DOI, keywords and links added in "
              "GeoNetwork are NOT in this file and an overwrite import would remove them. "
              "Make the record public first, or edit it in GeoNetwork.")
  elif gn_extras["exists"]:
    notice = (f"This updates the existing GeoNetwork record {record_uuid}. Import it with "
              "\"Overwrite metadata with same UUID\": its DOI, links, keywords and "
              "associations added in GeoNetwork are kept in this file.")
  elif not is_new:
    # the UUID was given out by an earlier export, but GN has no such record
    notice = (f"GeoNetwork has no record {record_uuid} yet. Import this file leaving "
              "\"Record identifier processing\" on \"None\". If you already imported an "
              "earlier export of this dataset, it was imported with \"Generate UUID\" and "
              "got another identifier: delete that record, it would be a duplicate.")
  else:
    notice = (f"This creates a new GeoNetwork record ({record_uuid}): import it leaving "
              "\"Record identifier processing\" on \"None\". Later exports of this "
              "dataset will update that same record.")
  shared = getattr(lookup_result.get("found"), "shared", None)
  if shared and is_new and not gn_extras["exists"]:
    notice += (" This dataset was only described by GeoNetwork record(s) shared with other "
               "datasets (" + ", ".join(f"{title or '?'} {uuid}" for uuid, title in shared) +
               "): it gets its own record, the shared one is not changed - you can link the "
               "two in GeoNetwork.")
  notice += link_note

  iso_metadata = ISO19139(record_uuid)

  # the publisher (GeoNetwork distributor, DataCite publisher, mandatory for a
  # DOI) is always this instance's data center, as for new datasets
  # (utils.py, PUBLISHER_NAME/PUBLISHER_URL): a dataset without publisher_name
  # used to export an empty one, and some datasets name a person there
  publisher = os.environ.get('PUBLISHER_NAME') or attribute('publisher_name')
  publisher_url = os.environ.get('PUBLISHER_URL') or attribute('publisher_url')
  iso_metadata.publisher_name(publisher)
  iso_metadata.publisher_url(publisher_url, publisher)

  iso_metadata.abstract(attribute('summary'))
  # the license code without the embargo note: the embargo is written as
  # accessConstraints by set_embargo() below
  iso_metadata.license(strip_embargo_note(attribute('license')))
  iso_metadata.distributionFormat("ERDDAP")
  iso_metadata.dataset_creation_date(dataset.created_at)
  iso_metadata.dataset_publication_date(dataset.created_at)
  iso_metadata.title(attribute('title'))
  iso_metadata.lineage(attribute('history'))

  # creator_type "institution" (or "group"): creator_name is an
  # organisation, written as organisationName only (no person's name), so
  # GeoNetwork and DataCite do not take it for a person
  creator_is_org = contributors.creator_is_organisation(attribute('creator_type'))
  creator_name = attribute('creator_name') if isinstance(attribute('creator_name'), str) else ""
  creator_org = creator_name if creator_is_org else attribute('institution')

  iso_metadata.metadata_creator_name("" if creator_is_org else creator_name)
  iso_metadata.metadata_organization_name(creator_org)
  iso_metadata.metadata_creator_email(attribute('creator_email'))

  # ORCID iDs: the name is written as a link to orcid.org (gmx:Anchor);
  # missing or not valid -> plain name. An organisation has none.
  creator_orcid = None if creator_is_org else (contributors.normalize_orcid(attribute('creator_orcid')) or None)
  iso_metadata.PIfullname("" if creator_is_org else creator_name, creator_orcid)
  iso_metadata.PIemail(attribute('creator_email'))
  iso_metadata.PIorganisation(creator_org)
  
  
  
  
  # contributors are optional: a missing attribute comes back from ERDDAP as
  # None (or NaN from pandas when the value is empty), which used to crash
  # .split() and turn the whole export into a 500
  def contributor_list(name):
    value = attribute(name)
    if not isinstance(value, str):
      return []
    return [item.strip() for item in value.split(";")]

  names = contributor_list('contributor_name')
  emails = contributor_list('contributor_email')
  institutions = contributor_list('contributor_institution')
  # ISO CI_RoleCode per contributor; missing or not ISO (EMSO's
  # "DataManager") -> author, as before roles existed
  roles = contributors.split_roles(attribute('contributor_role'), len(names))
  orcids = contributor_list('contributor_orcid')
  

  app.logger.info("contributor_institution: %r", institutions)

  # the creator is also the first author: GeoNetwork's "Cite dataset" lists
  # only the author contacts, so as principalInvestigator alone the creator
  # was missing from the citation (only the contributors were cited)
  creator = attribute('creator_name')
  creator = creator.strip() if isinstance(creator, str) else ""
  if creator:
    creator_email = attribute('creator_email')
    iso_metadata.addPoC(
        "" if creator_is_org else creator,
        creator_email if isinstance(creator_email, str) else "",
        creator_org if isinstance(creator_org, str) else "",
        orcid=creator_orcid
    )

  for i, name in enumerate(names):
    if not name or name.lower() == creator.lower():
      continue
    app.logger.info(
        "Name: %s, Email: %s",
        name,
        emails[i] if i < len(emails) else ""
    )

    iso_metadata.addPoC(
        name,
        emails[i] if i < len(emails) else "",
        institutions[i] if i < len(institutions) else "",
        contributors.iso_role(roles[i] if i < len(roles) else None),
        orcid=contributors.normalize_orcid(orcids[i] if i < len(orcids) else None) or None
    )

  iso_metadata.drop_unused_contributor_poc()

  # institutions known to ROR become links to ror.org (gmx:Anchor), as the
  # ORCID of a person; EMSO datasets give their institution's ROR themselves
  institution_ror = attribute('institution_ror_uri')
  iso_metadata.link_organisations(
      ror.lookup,
      known={attribute('institution'): institution_ror.strip()}
      if isinstance(institution_ror, str) and institution_ror.strip().startswith("https://ror.org/") else None)

  iso_metadata.add_link(iso_metadata.link, Protocol.webaddress.value, "Landing page", "Metadata landing page")
  # DOIs written in ERDDAP, described from doi.org (title; the data's own DOI
  # or a paper's): see doi_metadata and ISO19139.add_dois
  iso_metadata.add_dois(attribute('doi'), lookup=doi_metadata.fetch)
  iso_metadata.add_link(dataset.link, Protocol.opendap.value, "OPeNDAP URL", "Link to OPeNDAP URL")
  iso_metadata.add_link(dataset.link+".csv", Protocol.download.value, "Direct download", "Download a CSV version")
  iso_metadata.add_link(dataset.link+".nc", Protocol.download.value, "Direct download", "Download a NetCDF version")

  if dataset.accessible_to:
    # dataset is under an ERDDAP-login restriction: note the embargo in the
    # metadata even though the (still generated) data links require login
    iso_metadata.set_embargo(
      "Data access is temporarily restricted (embargo). Please contact the "
      "point of contact to request access."
    )

  lat_max = attribute('geospatial_lat_max')
  lat_min = attribute('geospatial_lat_min')
  lon_max = attribute('geospatial_lon_max')
  lon_min = attribute('geospatial_lon_min')

  iso_metadata.north_bound_latitude(attribute('geospatial_lat') if lat_max is None else lat_max) 
  iso_metadata.south_bound_latitude(attribute('geospatial_lat') if lat_min is None else lat_min)
  iso_metadata.west_bound_longitude(attribute('geospatial_lon') if lon_min is None else lon_min)
  iso_metadata.east_bound_longitude(attribute('geospatial_lon') if lon_max is None else lon_max)

  iso_metadata.begin_time_period(attribute('time_coverage_start'))
  iso_metadata.end_time_period(attribute('time_coverage_end'))

  # keywords: everything in the dataset's ACDD `keywords` is exported, as the
  # edit page shows it. The GCMD ones are linked to GeoNetwork's GCMD
  # thesaurus; the "Other keywords" (cleaned at creation, see
  # gcmd.reduce_generated_keywords) go as free text, followed by the
  # variables' standard_names and the GCMD keywords that could not be linked.
  # (same rule as the edit page: ERDDAP's lower case words like "atmosphere"
  # or "carbon" are not GCMD keywords even if a GCMD label matches them)
  user_keywords, other_keywords = gcmd.split_gcmd(attribute('keywords'))
  gcmd_found = gcmd.lookup_in_geonetwork(iso_metadata.geonetwork_url, user_keywords)
  # not linked (not in the thesaurus, or a label found in several branches):
  # kept as free text rather than lost
  gcmd_missing = [k for k in user_keywords if k not in gcmd_found]
  freetext, seen = [], set()
  for k in other_keywords + gcmd.topic_standard_names(gcmd.split_keywords(get_standard_names_from_info(info))) + gcmd_missing:
    if k.lower() not in seen:
      seen.add(k.lower())
      freetext.append(k)
  gcmd_concepts = list(dict.fromkeys(gcmd_found[k] for k in user_keywords if k in gcmd_found))
  iso_metadata.keywords(freetext, gcmd_concepts)
  exported_keywords = iso_metadata.exported_keywords()
  # title, abstract and contacts edited in GeoNetwork are kept: the CMS
  # compares the record with what it exported last time
  exported_fields = iso_metadata.exported_fields()
  iso_metadata.keep_from_existing_record(gn_extras, multiauth.get_dataset_iso_keywords(dataset.id),
                                         multiauth.get_dataset_iso_exported(dataset.id))
  kept = getattr(iso_metadata, "kept_from_gn", [])
  if kept:
    labels = {"title": "title", "abstract": "abstract", "contacts": "contacts (people and roles)"}
    notice += (" Kept from the GeoNetwork record because they were edited there: "
               + ", ".join(labels[f] for f in kept) + ". If the ERDDAP values should be "
               "used, edit the record in GeoNetwork to match them.")

  iso_metadata.generateXML(dataset.id)
  multiauth.set_dataset_iso_keywords(dataset.id, exported_keywords)
  multiauth.set_dataset_iso_exported(dataset.id, exported_fields)

  response = send_from_directory("/var/www/html/frontend/metadata", f"{dataset.id}.xml", as_attachment=True)
  # header values must be latin-1: percent-encode, index.js decodes it
  response.headers["X-ISO-Notice"] = urllib.parse.quote(notice)
  return response

@app.route(f"{URL_PATH}/api/dataset/newfromerddap", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def dataset_create_newfromerddap():

  # get the dataset url
  datasetURL = request.json['datasetURL']

  # check the url
  try:
    url, dataset_type, datasetID = check_erddap_url(datasetURL)
  except:
    return { "result": "error",
             "message": "The url provided is not a valid ERDDAP dataset url."}, 400

  filepath = '/var/www/html/frontend/static/xml/fromerddap_template.xml'
  datasetID = f"{datasetID}"

  with open(filepath, 'r') as f:
    text = f.read()
    xmldict = xmltodict.parse(text)
    xmldict["dataset"]["@datasetID"] = datasetID
    xmldict["dataset"]["sourceUrl"] = url
    xmldict["dataset"]["@type"] = dataset_type

    text = xmltodict.unparse(xmldict, pretty=True, full_document=False)
    f = open(f'{xmldir}/{datasetID}.xml', 'w')
    f.write(text)
    f.write("\n\n")
    f.close()

  return { "result": "ok" } 

@app.route(f"{URL_PATH}/api/dataset/downloadnc", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def dataset_downloadnc():

  nc_url = request.json['link']
  id = request.json['id']
  filename = f"{id}.nc"

  response = requests.get(nc_url)
  if response.status_code == 200:  # Check if the request was successful
    Path("/var/www/html/frontend/static/nc").mkdir(parents=True, exist_ok=True)
    with open(f'/var/www/html/frontend/static/nc/{filename}', 'wb') as file:
      file.write(response.content)
      print(f"Downloaded {filename} successfully.")
  else:
      print("Failed to download the file.")
    
  return { "link" : f"{request.host_url}{URL_PATH.strip('/')}/nc/{filename}" }

@app.route(f"{URL_PATH}/api/contributors/suggest")
@multiauth.login_required
@multiauth.active_required
def contributors_suggest():
  # edit page, contributors table: people already written in the other
  # datasets of this CMS (creator and contributors), with email and
  # institution, for 3+ letters of a name
  people = contributors.people_in_dir(xmldir, request.args.get('exclude'))
  return jsonify(contributors.match_people(people, request.args.get('q', '')))


@app.route(f"{URL_PATH}/api/gcmd/keywords")
@multiauth.login_required
@multiauth.active_required
def gcmd_keyword_list():
  # full GCMD Science Keywords list for the keyword picker on the edit page
  return jsonify(gcmd.gcmd_keywords())

@app.route(f"{URL_PATH}/api/units/check", methods=['POST'])
@multiauth.login_required
@multiauth.active_required
def units_check_api():
  # edit page: [{"units", "standard_name"}, ...] -> same order, None when the
  # units look right, else {"message", "suggestion"} (warnings only)
  items = (request.json or {}).get('items', [])[:2000]
  return jsonify([units_check.check(i.get('units'), i.get('standard_name')) for i in items])
