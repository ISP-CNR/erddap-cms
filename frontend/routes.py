import os, xmltodict, subprocess, json, datetime
from flask import render_template, request, url_for, redirect, session, abort, flash, send_from_directory,jsonify
from utils import *
from main import app, SIMPLE_CAPTCHA
import multiauth
import iso_uuid
#import plotly.graph_objects as go
#from plotly.subplots import make_subplots
import plotly.io 
import numpy as np
import pandas as pd
import xarray as xr

import standardnames
import gcmd
import contributors


from flask_mail import Mail, Message


mail = Mail(app)

## Site routing

# endpoints a user with an incomplete profile can still reach
PROFILE_EXEMPT_ENDPOINTS = {'profile', 'login', 'logout', 'static'}

def missing_profile_fields(user):
  # ORCID and SSO logins don't always give us an email or an affiliation,
  # and an admin can enable such a user without them: the user fills them in
  missing = []
  if not user.email:
    missing.append('email')
  if not user.affiliation:
    missing.append('affiliation')
  return missing

@app.before_request
def require_complete_profile():
  if request.endpoint is None or request.endpoint in PROFILE_EXEMPT_ENDPOINTS:
    return None
  if 'identifier' not in session:
    return None
  user = multiauth.current_user
  if user is None or not user.is_active():
    return None
  missing = missing_profile_fields(user)
  if not missing:
    return None
  message = f"Please complete your profile before continuing: {', '.join(missing)} missing."
  if request.path.startswith(f"{URL_PATH}/api/"):
    return jsonify({'error': message}), 403
  flash(message, 'warning')
  return redirect(url_for('profile'))

@app.route(f"{URL_PATH}/")
@multiauth.login_required
@multiauth.load_and_authorize_datasets
def index(datasets):
  status_counts = {}
  for dataset in datasets:
    dataset.status_label, dataset.status_class = dataset_status(dataset)
    status_counts[dataset.status_label] = status_counts.get(dataset.status_label, 0) + 1

  # link to the dataset's GeoNetwork record under its title, only when the
  # record is really in the catalogue (one search for the whole list; if
  # GeoNetwork can't be asked, the known links are shown unchecked)
  geonetwork_url = os.environ.get('GEONETWORK_URL', '')
  def record_uuid_of(dataset):
    stored = multiauth.get_dataset_iso_uuid(dataset.id)
    if stored:
      return stored
    try:   # not linked yet: an admin may have set metadata_link by hand
      link = dataset._get_global_attribute('metadata_link')
    except (KeyError, TypeError):
      link = ""
    return iso_uuid.uuid_from_metadata_link(link, geonetwork_url)
  record_uuids = {d.id: record_uuid_of(d) for d in datasets} if geonetwork_url else {}
  existing = iso_uuid.existing_records(geonetwork_url, list(record_uuids.values())) if geonetwork_url else set()
  for dataset in datasets:
    record_uuid = record_uuids.get(dataset.id)
    dataset.metadata_url = (iso_uuid.record_page_url(geonetwork_url, record_uuid)
                            if record_uuid and (existing is None or record_uuid in existing) else None)

  data = { "datasets" : datasets,
            "status_counts" : status_counts,
            "url_path" : URL_PATH }

  return render_template('index.html', data=data)


# One label for a dataset's state in the list, from the three flags the CMS
# keeps. published can also be the string "Unknown" when ERDDAP can't be
# reached, hence the "is True" / "is False" checks.
def dataset_status(dataset):
  if dataset.published is True:
    return 'Live', 'status-live'
  if getattr(dataset, 'publish_requested', False):
    return 'Waiting for admin', 'status-waiting'
  if dataset.validated:
    return 'Ready to publish', 'status-ready'
  if dataset.published is False:
    return 'Not validated', 'status-draft'
  return 'Unknown', 'status-draft'

@app.route(f"{URL_PATH}/xml/files")
@multiauth.login_required
@multiauth.active_required

@multiauth.load_and_authorize_dataset
def files(dataset):
    back_path = url_for('index')
    file_list = get_dataset_files(dataset)
    expected_columns = dataset.expected_source_names()

    # the file's mtime - close enough to "when it was uploaded", since these
    # files are only ever written once (upload) and never edited in place
    file_uploaded_at = {
        name: datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(dataset.files_dir, name))).strftime("%Y-%m-%d %H:%M")
        for name in file_list
    }

    data = { "url_path" : URL_PATH, "file_list": file_list, "id": dataset.id, "expected_columns": expected_columns, "file_uploaded_at": file_uploaded_at }

    return render_template('files.html', data=data, dataset=dataset, back_path=back_path, dashboard_url=DASHBOARD_URL)

@app.route(f"{URL_PATH}/xml/files/download")
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def files_download(dataset):
    raw_filename = request.args.get('filename')
    if not raw_filename:
        abort(400, "Missing 'filename' parameter")
    filename = clean_user_input(raw_filename)
    return send_from_directory(dataset.files_dir, filename, as_attachment=True)

@app.route(f"{URL_PATH}/xml/files_show")
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def files_show(dataset):
    back_path = url_for('files')+'?id='+dataset.id
    pd.set_option('colheader_justify', 'center')
    
    filename = os.path.join(dataset.files_dir, clean_user_input(request.args.get('filename')))
    file_stats = os.stat(filename)
  
    split_tup = os.path.splitext(filename)
    if(split_tup[1]==".csv"):
      df = pd.read_csv(filename, sep = find_delimiter(filename))
      for c in [x for x in df.columns if 'time' in x.lower()]:
        
        df[c]=pd.to_datetime(df[c],errors="coerce")
        df=df.dropna()
        df.set_index(c,inplace=True)
        #TO DO units of unixtimestamp
        datecolumn = c
    else:
      #pass
      df = xr.open_dataset(filename).to_dataframe()
  
    # Define a custom formatting function for scientific notation
    large_number_threshold = 1e6
    numeric_columns = df.select_dtypes(include=['number']).columns
    large_number_columns = [col for col in numeric_columns if df[col].max() >= large_number_threshold]


    pd.set_option('display.float_format', lambda x: "{:.2e}".format(x) if x >= large_number_threshold else "{:.4f}".format(x))

    
    
    desc=df.describe()

    # desc is float64 throughout (from describe()); newer pandas refuses to
    # implicitly cast the int-as-string 'count' row into a float64 column
    # ("Invalid value '56' for dtype 'float64'") - widen to object dtype first
    # so a row of strings can coexist with the other (still-numeric) rows
    desc = desc.astype(object)
    desc.loc['count'] = desc.loc['count'].astype(int).astype(str)
    
    #df = df.astype(str)
    #desc.iloc[1:] = desc.iloc[1:].applymap('{:.4f}'.format)
    

    '''
    df_num = df.select_dtypes(include=[float])
    cols=int((len(df_num.columns)+1)/2)
    fig = make_subplots(rows=cols-1, cols=cols)
    
    for i,column in enumerate(df_num):
      fig.add_trace(
          go.Histogram(x=df[column],nbinsx=20,name=column),
          row=i//cols+1, col=i%cols+1
      )
    fig.update_layout(legend=dict(
                              orientation='h',
                              y=1.2,
                              xanchor="center",
                              x=0.5))

    plots=plotly.io.to_html(fig,include_plotlyjs=False, full_html=False)
    
    '''
    data = { "filename": request.args.get('filename'),"filedim":np.round(file_stats.st_size / (1024 * 1024),2), "plots":"Disabled",\
      "describe": desc.to_html(classes='table table-stripped overflow-x-auto text-center')}

    return render_template('files_show.html', data=data, dataset=dataset, back_path=back_path)

# standard_name options on the edit page: every name of the CF table plus its
# aliases (old names CF still accepts), each with the canonical units
CF_STANDARD_NAME_OPTIONS = {}
for _name, _entry in standardnames.CF_STANDARD_NAMES.items():
  CF_STANDARD_NAME_OPTIONS[_name] = {'canonical_units': _entry['canonical_units']}
  for _alias in _entry['alias']:
    CF_STANDARD_NAME_OPTIONS.setdefault(_alias, {'canonical_units': _entry['canonical_units']})
CF_STANDARD_NAME_OPTIONS = dict(sorted(CF_STANDARD_NAME_OPTIONS.items()))

@app.route(f"{URL_PATH}/xml/edit")
@multiauth.login_required
@multiauth.active_required
@multiauth.load_and_authorize_dataset
def edit(dataset):
    back_path = url_for('index')
    filepath = xmldir+"/"+dataset.filename

    data = { "id": dataset.id, "dataset": dataset, "text": None, "xml": None , "json": None }

    with open(filepath, 'r') as f:
      text = f.read()
      data['text'] = text
      data['xml'] = dataset.mydict
      data['json'] = json.dumps(data['xml'])
      data['current_user'] = multiauth.current_user

    # GCMD keywords suggested from the variables' standard_name attributes
    names = []
    for kind in ('axisVariable', 'dataVariable'):
      variables = data['xml']['dataset'].get(kind) or []
      if isinstance(variables, dict):
        variables = [variables]
      for var in variables:
        atts = (var.get('addAttributes') or {}).get('att') or []
        if isinstance(atts, dict):
          atts = [atts]
        names += [a.get('#text') for a in atts if a.get('@name') == 'standard_name']
    gcmd_suggestions = gcmd.suggest_from_standard_names(names)

    # contributors table: one row per person from the parallel ";" lists
    def global_attribute(name):
      try:
        return iso_uuid.get_global_attribute(text, name)
      except Exception:
        return None
    contributor_role = global_attribute('contributor_role')
    contributor_count = len(contributors.split_list(global_attribute('contributor_name')))
    role_vocabulary = contributors.role_vocabulary(
      global_attribute('title'), global_attribute('network'), global_attribute('Conventions'),
      contributor_role, contributor_count)
    contributor_rows = contributors.contributor_rows(
      global_attribute('contributor_name'), global_attribute('contributor_email'),
      global_attribute('contributor_institution'), contributor_role,
      global_attribute('contributor_orcid'))
    contributors_data = {
      "rows": contributor_rows,
      # written back as it was unless a role is changed (EMSO values)
      "original_role": contributor_role,
      # EMSO datasets use the DataCite contributor types, space-separated
      # (EMSO Metadata Specifications); every other dataset the ISO codes
      "role_vocabulary": role_vocabulary,
      "role_separator": " " if role_vocabulary == "datacite" else contributors.role_separator(
        contributor_role, contributor_count),
      "datacite_roles": contributors.DATACITE_ROLES,
      # creator_orcid is edited in the table's creator row
      "creator_orcid": global_attribute('creator_orcid') or "",
      "roles": contributors.ISO_ROLES,
    }

    return render_template('edit.html', data=data, standard_names=CF_STANDARD_NAME_OPTIONS, cf_standard_name_vocabulary=standardnames.CF_STANDARD_NAME_VOCABULARY, gcmd_suggestions=gcmd_suggestions, split_gcmd_keywords=gcmd.split_gcmd, contributors_data=contributors_data, back_path=back_path, dashboard_url=DASHBOARD_URL)

@app.route(f"{URL_PATH}/guide")
@multiauth.login_required
@multiauth.active_required
def guide():
  back_path = url_for('index')
  return render_template('guide.html', back_path=back_path, erddap_base_url=ERDDAP_BASE_URL)

@app.route(f"{URL_PATH}/users")
@multiauth.login_required
@multiauth.admin_required
@multiauth.active_required
def users():
  back_path = url_for('index')
  users = multiauth.get_users()
  dataset_titles = get_dataset_titles()
  return render_template('users.html', users=users, dataset_titles=dataset_titles, back_path=back_path)

@app.route(f"{URL_PATH}/users/<id>", methods=['GET', 'POST'])
@multiauth.login_required
@multiauth.admin_required
@multiauth.active_required
def user(id):
  back_path = url_for('users')
  user = multiauth.get_user(id)
  provider=multiauth.get_user_provider(id)
  if request.method == 'POST':
    was_active = bool(user.active)
    user.admin = 'admin' in request.form and request.form['admin'] == "on"
    user.active = 'active' in request.form and request.form['active'] == "on"
    permissions = set(request.form.getlist('datasets[]'))
    current_permissions = set([p.dataset_id for p in user.permissions])
    if provider=="local":
      user.name = request.form['name']
      user.affiliation = request.form['affiliation']
              
    elif provider=="orcid":
      user.email = request.form.get('email')
      user.affiliation = request.form['affiliation']
     
    else:
       user.affiliation = request.form['affiliation'] 
      

    for dataset_id in permissions - current_permissions:
      multiauth.add_user_to_dataset(user.id, dataset_id)
    for dataset_id in current_permissions - permissions:
      multiauth.remove_user_from_dataset(user.id, dataset_id)

    new_password = request.form.get('password', None)
    result = multiauth.update_user(user, new_password)

    if result == "ok":
      flash('User successfully updated', 'info')
      # tell the user their account was enabled, so they don't have to keep
      # trying to log in; best-effort, the update is already saved
      if user.active and not was_active:
        if user.email:
          try:
            subject = f'[{ERDDAP_BASE_URL}] ERDDAP CMS: your account was enabled'
            sender = os.environ['ERDDAP_emailSender']
            login_url = f"{ERDDAP_BASE_URL}{URL_PATH}/"
            message = (
              f"Hello {user.name},\n\n"
              f"your account on the ERDDAP CMS has been enabled by an admin. "
              f"You can now log in here:\n{login_url}\n"
            )
            send_mail(app.mailer, subject, message, sender, [user.email])
          except Exception as e:
            app.logger.warning(f"Account enabled notification mail failed: {e}")
        else:
          flash('User has no email on file, no notification was sent', 'warning')
    else:
      flash(result, 'danger')

  return render_template('user.html', user=user, datasets=get_datasets_list(multiauth.current_user), back_path=back_path)


@app.route(f"{URL_PATH}/erddap-users")
@multiauth.login_required
@multiauth.admin_required
@multiauth.active_required
def erddap_users():
  back_path = url_for('index')
  erddap_users = multiauth.get_erddap_users()
  return render_template('erddap_users.html', erddap_users=erddap_users, back_path=back_path)

def _roles_from_form():
  # the roles-select TomSelect (create:true) lets the admin both pick
  # existing dataset-specific roles/ADMIN and type new ones - either way
  # they all end up as <option>s on submit, read the same way
  return ','.join(dict.fromkeys(request.form.getlist('roles')))  # dict.fromkeys: dedupe, keep order

@app.route(f"{URL_PATH}/erddap-users/new", methods=['GET', 'POST'])
@multiauth.login_required
@multiauth.admin_required
@multiauth.active_required
def erddap_user_new():
  back_path = url_for('erddap_users')
  if request.method == 'POST':
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    roles = _roles_from_form()
    result, erddap_user = multiauth.add_erddap_user(username, password, roles)

    if result == "ok":
      flash('ERDDAP user successfully created', 'info')
      return redirect(url_for('erddap_users'))
    else:
      flash(result, 'danger')

  return render_template('erddap_user.html', erddap_user=None, private_dataset_roles=get_private_dataset_roles(), back_path=back_path)

@app.route(f"{URL_PATH}/erddap-users/<id>", methods=['GET', 'POST'])
@multiauth.login_required
@multiauth.admin_required
@multiauth.active_required
def erddap_user(id):
  back_path = url_for('erddap_users')
  erddap_user = multiauth.get_erddap_user(id)
  if request.method == 'POST':
    new_password = request.form.get('password', '')
    roles = _roles_from_form()
    result = multiauth.update_erddap_user(erddap_user, new_password, roles)

    if result == "ok":
      flash('ERDDAP user successfully updated', 'info')
    else:
      flash(result, 'danger')

  return render_template('erddap_user.html', erddap_user=erddap_user, private_dataset_roles=get_private_dataset_roles(), back_path=back_path)


@app.route(f"{URL_PATH}/profile", methods=['GET', 'POST'])
@multiauth.login_required
@multiauth.active_required
def profile():
  back_path = url_for('index')
  user = multiauth.current_user
  provider=multiauth.get_user_provider(user.id)
  if request.method == 'POST':
    if provider=="local":
      user.name = request.form['name']
      user.affiliation = request.form['affiliation']
      new_password = request.form.get('password')
              
    elif provider=="orcid":
      user.email = (request.form.get('email') or '').strip()
      user.affiliation = request.form.get('affiliation', '')
     
    else:
       user.affiliation = request.form.get('affiliation', '')
   
    new_password = request.form.get('password')

    # on their own profile everyone needs an email and an affiliation
    # (the admin's user page lets them be empty, see update_user)
    missing = missing_profile_fields(user)
    if missing:
      result = f"Please fill in: {', '.join(missing)}"
    else:
      result = multiauth.update_user(user, new_password)

    if result == "ok":
      flash('User successfully updated', "info")
    else:
      flash(result, 'danger')

  return render_template('user.html', user=user, self_edit=True, datasets=get_datasets_list(multiauth.current_user), back_path=back_path)


@app.route(f"{URL_PATH}/register", methods=['GET', 'POST'])
def register():
    back_path = url_for('index')
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip()
        password = request.form['password']
        affiliation = request.form['affiliation'].strip()
                
        c_hash = request.form.get('captcha-hash')
        c_text = request.form.get('captcha-text')
        captcha_result = SIMPLE_CAPTCHA.verify(c_text, c_hash)

        result, user = multiauth.add_user(name, email, password, affiliation, captcha_result)

        if result == "ok":

          flash('Registration successful! You can now log in.', 'success')
          #send email
          subject = f'[{ERDDAP_BASE_URL}] Hello from ERDDAP CMS!'
          sender = os.environ['ERDDAP_emailSender']
          recipients = [os.environ['ERDDAP_emailEverythingTo']]
          message = f"Hey admin, user id {user.id} ({user.name or 'email not setted'}) just registered!"
          send_mail(app.mailer, subject, message, sender, recipients)

          return redirect(url_for('login', provider="local"))
        else:
          flash(result, 'danger')
          new_captcha_dict = SIMPLE_CAPTCHA.create()
          return render_template('register.html', captcha = new_captcha_dict, back_path=back_path, name=name,
                                  email=email, password=password, affiliation=affiliation)
    else:
      new_captcha_dict = SIMPLE_CAPTCHA.create()
      return render_template('register.html', captcha = new_captcha_dict, back_path=back_path)

@app.route(f"{URL_PATH}/nc/<path:filename>")
def static_nc(filename):
  print(filename, file=sys.stderr)
  return send_from_directory('static/nc', filename, as_attachment=True)
