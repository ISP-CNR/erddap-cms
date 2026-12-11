from functools import wraps
from flask import session, abort, redirect, request, url_for, has_request_context, render_template
from utils import *
from main import app
from main import multipass
from werkzeug.local import LocalProxy
from werkzeug.security import check_password_hash
from flask_multipass.providers.static import StaticAuthProvider
from flask_multipass.data import AuthInfo
from flask_multipass.exceptions import InvalidCredentials
from flask_multipass.providers.sqlalchemy import SQLAlchemyAuthProviderBase, SQLAlchemyIdentityProviderBase
from flask_sqlalchemy import SQLAlchemy
from passlib.hash import scrypt
import re
import json

db = SQLAlchemy()

class Permission(db.Model):
    __tablename__ = 'permissions'
    __table_args__ = (
        db.UniqueConstraint('dataset_id', 'user_id'),
      )

    id = db.Column(db.Integer, primary_key=True)
    dataset_id = db.Column(db.String(80))
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    user = db.relationship("User", backref=db.backref("user", uselist=False))

class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    email = db.Column(db.String)
    affiliation = db.Column(db.String)
    admin = db.Column(db.Boolean, db.ColumnDefault(False))
    active = db.Column(db.Boolean, db.ColumnDefault(False))
    permissions = db.relationship(Permission, backref='permissions', lazy='dynamic')


    def is_admin(self):
        return self.admin

    def is_active(self):
        return self.active

    def editable_password(self):
        return False

    def can_read(self, dataset):
        if self.is_admin() or self.permissions.filter_by(dataset_id=dataset).count():
            return True
        return False

    def __repr__(self):
        return self.name

class Dataset(db.Model):
    __tablename__ = 'datasets'
    id = db.Column(db.String, primary_key=True)
    validated = db.Column(db.Boolean, db.ColumnDefault(False))
    # whether a non-admin already asked an admin to enable+publish this
    # dataset (see api.py's reload()) - avoids emailing the admin again every
    # time the same user clicks "Request publish". Reset to False once the
    # dataset is actually enabled (see api.py's save()).
    publish_requested = db.Column(db.Boolean, db.ColumnDefault(False))
    # UUID of this dataset's GeoNetwork record, set at the first ISO export:
    # every export reuses it, so re-importing into GeoNetwork updates the same
    # record (and keeps its DOI, whose suffix is this UUID). The dataset XML
    # carries a public copy as the global attribute metadata_link, which the
    # CMS rewrites from here (see api.py's save() and dataset_generate_iso19139())
    iso_uuid = db.Column(db.String)
    # keywords written by the last ISO export, as JSON {block kind: [labels]}
    # (ISO19139.exported_keywords): the next export removes them from the GN
    # record before adding the current ones, so keywords added in GeoNetwork
    # stay and keywords removed from ERDDAP go
    iso_keywords = db.Column(db.Text)
    # title, abstract and contacts the last ISO export took from ERDDAP (JSON,
    # see ISO19139.exported_fields): tells a GN edit from an old CMS value
    iso_exported = db.Column(db.Text)

class ErddapUser(db.Model):
    # A login account for ERDDAP itself (ERDDAP's "custom" authentication,
    # see setup.xml), separate from the CMS's own User model above. These are
    # for people who need to download data from a private/accessibleTo-restricted
    # dataset - they don't necessarily have (or need) a CMS account.
    __tablename__ = 'erddap_users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String, unique=True, nullable=False)
    password_hash = db.Column(db.String, nullable=False)  # UEPMD5, see utils.erddap_password_hash
    roles = db.Column(db.String)  # comma-separated, e.g. "IADC,GUESTS" - matches <accessibleTo> values

    def __repr__(self):
        return self.username

class Identity(db.Model):
    __tablename__ = 'identities'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    provider = db.Column(db.String)
    identifier = db.Column(db.String, unique=True, nullable=False)
    password = db.Column(db.String)
    multipass_data = db.Column(db.Text)
    user = db.relationship(User, backref='identities')

    @property
    def provider_impl(self):
        return multipass.identity_providers[self.provider]

class LocalAuthProvider(SQLAlchemyAuthProviderBase):
    identity_model = Identity
    provider_column = Identity.provider
    identifier_column = Identity.identifier

    def check_password(self, identity, password):
        return password and scrypt.verify(password, identity.password)    

class IdentityProvider(SQLAlchemyIdentityProviderBase):
    user_model = User
    identity_user_relationship = Identity.user

# login decorator
def login_required(func):
    @wraps(func)
    def decorated_view(*args, **kwargs):
        if "identifier" not in session:
            return redirect(url_for("login", provider="local"))
        # flask 1.x compatibility
        # current_app.ensure_sync is only available in Flask >= 2.0
        if callable(getattr(app, "ensure_sync", None)):
            return app.ensure_sync(func)(*args, **kwargs)
        return func(*args, **kwargs)

    return decorated_view

# handle post login
@multipass.identity_handler
def identity_handler(identity_info):
    identity = Identity.query.filter_by(identifier=identity_info.identifier, provider=identity_info.provider.name).first()
    if not identity:
        identity = Identity(provider=identity_info.provider.name, identifier=identity_info.identifier)
        db.session.add(identity)
    new_user = None
    if not identity.user:
        user_data = identity_info.data.to_dict()        
        if identity_info.provider.name == "cnr":
            user_data["affiliation"] = "National Research Council"
            
        if identity_info.provider.name == "orcid":
            user_data["name"] = user_data["first_name"]+" "+user_data["surname"]
            user_data.pop("first_name")
            user_data.pop("surname")
     
        user_data = {"name":f"{identity_info.identifier}@{identity_info.provider.name}"} |user_data
        user_data = {k:v for k,v in user_data.items() if k in ['email', 'name', 'affiliation']}
        user = User(**user_data)
        db.session.add(user)
        user.identities.append(identity)
        new_user = user
    session['identifier'] = identity_info.identifier
    session['provider'] = identity_info.provider.name
    db.session.commit()

    # notify admin only when the user is created (first login), never on later logins
    if new_user is not None:
        try:
            subject = f'[{ERDDAP_BASE_URL}] Hello from ERDDAP CMS!'
            sender = os.environ['ERDDAP_emailSender']
            recipients = [os.environ['ERDDAP_emailEverythingTo']]
            message = (f"Hey admin, user id {new_user.id} ({new_user.name}, "
                       f"{new_user.email or 'email not set'}) just registered "
                       f"via {identity_info.provider.name} ({identity_info.identifier})!")
            send_mail(app.mailer, subject, message, sender, recipients)
        except Exception as e:
            # a mail failure must not block the login
            app.logger.warning(f"New user notification mail failed: {e}")

# handle logout
@app.route(f"{URL_PATH}/logout")
def logout():
  return multipass.logout(url_for('index'), clear_session=True)


multipass.register_provider(LocalAuthProvider, 'localdb')
multipass.register_provider(IdentityProvider, 'localdb')

# current user
current_user = LocalProxy(lambda: _get_user())

def _get_user():
    if has_request_context():
        if "identifier" in session:
            # identity_info.provider.get_identity_groups(identity_info.identifier)
            return Identity.query.filter_by(identifier=session["identifier"], provider=session["provider"]).first().user

    return None

def _user_context_processor():
    return dict(current_user=_get_user())

app.context_processor(_user_context_processor)

def load_and_authorize_dataset(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        dataset = get_dataset(clean_user_input(request.args.get('id') or request.form.get('id') or request.json.get('id')), current_user)
        # None: no such dataset, or the user can't read it -> 401 (it used to
        # be read before this check, a 500 for a user without access)
        if not dataset:
            abort(401)
        dataset.validated = get_dataset_validity(dataset.id)
        dataset.publish_requested = get_dataset_publish_requested(dataset.id)
        return f(dataset, *args, **kwargs)
    return wrapper

def load_and_authorize_datasets(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        datasets = get_datasets_list(current_user)
        for dataset in datasets:
            dataset.validated = get_dataset_validity(dataset.id)
            dataset.publish_requested = get_dataset_publish_requested(dataset.id)
            # skip orphan rows (user_id NULL, left by deleted users before
            # delete_user() removed them) so they don't show as "None"
            dataset.users = [x.user for x in get_dataset_permissions(dataset.id) if x.user is not None]
        return f(datasets, *args, **kwargs)
    return wrapper

# login decorator


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user.is_admin():
            abort(401, "This operation required admin permissions!")
        return f(*args, **kwargs)

    return wrapper

def active_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user.is_active():
            abort(401, "Your account needs to be activated by admin.")
        return f(*args, **kwargs)

    return wrapper    

def add_user_to_dataset(user_id, dataset_id):
    u = User.query.filter_by(id=user_id).first()
    permission = Permission(dataset_id=dataset_id)
    u.permissions.append(permission)
    db.session.add(u)
    db.session.commit()
    
def remove_user_from_dataset(user_id, dataset_id):
    permission = Permission.query.filter_by(user_id=user_id, dataset_id=dataset_id).first()
    db.session.delete(permission)
    db.session.commit()

def get_dataset_permissions(dataset_id):
    permissions = Permission.query.filter_by(dataset_id=dataset_id)
    db.session.commit()    
    return permissions

def get_dataset_validity(dataset_id):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset:
        dataset = Dataset(id=dataset_id)
        db.session.add(dataset)
    db.session.commit()
    return dataset.validated

def set_dataset_validity(dataset_id, validated):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset:
        dataset = Dataset(id=dataset_id)
        db.session.add(dataset)
    dataset.validated = validated
    db.session.commit()

def get_dataset_publish_requested(dataset_id):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    return bool(dataset and dataset.publish_requested)

def set_dataset_publish_requested(dataset_id, requested):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset:
        dataset = Dataset(id=dataset_id)
        db.session.add(dataset)
    dataset.publish_requested = requested
    db.session.commit()

def get_dataset_iso_uuid(dataset_id):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    return dataset.iso_uuid if dataset and dataset.iso_uuid else None

def set_dataset_iso_uuid(dataset_id, iso_uuid):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset:
        dataset = Dataset(id=dataset_id)
        db.session.add(dataset)
    dataset.iso_uuid = iso_uuid or None
    db.session.commit()

def get_dataset_iso_keywords(dataset_id):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset or not dataset.iso_keywords:
        return None
    try:
        return json.loads(dataset.iso_keywords)
    except ValueError:
        return None

def set_dataset_iso_keywords(dataset_id, keywords):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset:
        dataset = Dataset(id=dataset_id)
        db.session.add(dataset)
    dataset.iso_keywords = json.dumps(keywords)
    db.session.commit()

def get_dataset_iso_exported(dataset_id):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset or not dataset.iso_exported:
        return None
    try:
        return json.loads(dataset.iso_exported)
    except ValueError:
        return None

def set_dataset_iso_exported(dataset_id, fields):
    dataset = Dataset.query.filter_by(id=dataset_id).first()
    if not dataset:
        dataset = Dataset(id=dataset_id)
        db.session.add(dataset)
    dataset.iso_exported = json.dumps(fields)
    db.session.commit()

def add_user(name, email, password, affiliation, captcha_result):
    if email == "":
        return "Empty email", None
    if not re.match(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,7}\b', email):
        return "Email is not valid", None
    if affiliation == "":
        return "Empty affiliation", None
    if len(password) < 6:
        return "Password too short", None
    if captcha_result == False:
        return "Failed captcha, retry", None
    
    if Identity.query.filter_by(provider='local', identifier=email).count():
        return 'User with this email already exists. Please choose a different email.', None
    user = User(name=name, email=email, affiliation=affiliation)
    identity = Identity(provider='local', identifier=email, multipass_data='null', password=scrypt.hash(password))
    user.identities.append(identity)
    db.session.add(user)
    db.session.commit()
    return "ok", user

def delete_user(id):
    user = User.query.filter_by(id=id).first()
    if not user:
        return False
    # remove the user's dataset access rows too: deleting only the user makes
    # SQLAlchemy set permissions.user_id to NULL, leaving orphan rows that the
    # dataset list showed as a "None" user badge
    Permission.query.filter_by(user_id=user.id).delete()
    db.session.delete(user)
    db.session.commit()
    return True

def get_users():
    return User.query.all()

def get_user(id):
    return User.query.filter_by(id=id).first()


def get_user_provider(id):
    identity=Identity.query.filter_by(user_id=id).first()
    return identity.provider    



def update_user(user, new_password):
    if user.name == "":
        return "Empty name"
    # ORCID logins don't always expose an email: it may be empty only for
    # them (see utils.email_required), and is checked only when there is one
    if not user.email:
        user.email = None
        if email_required(get_user_provider(user.id)):
            return "Empty email"
    elif not re.match(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,7}\b', user.email):
        return "Email is not valid"
    if user.affiliation == "":
        return "Empty affiliation"
    
    if new_password:
        if len(new_password) < 6:
            return "Password too short"
        new_password = scrypt.hash(new_password)
        for user_local_identity in Identity.query.filter_by(user_id=user.id, provider='local'):
            user_local_identity.password = new_password 

    # db.session.update(user)
    db.session.commit()
    return "ok"

def get_erddap_users():
    return ErddapUser.query.order_by(ErddapUser.username).all()

def get_erddap_user(id):
    return ErddapUser.query.filter_by(id=id).first()

def add_erddap_user(username, password, roles):
    if not username:
        return "Empty username", None
    if ErddapUser.query.filter_by(username=username).first():
        return "A user with this username already exists", None
    if not password or len(password) < 6:
        return "Password too short", None

    erddap_user = ErddapUser(
        username=username,
        password_hash=erddap_password_hash(username, password),
        roles=roles or "",
    )
    db.session.add(erddap_user)
    db.session.commit()
    write_erddap_users_xml()
    compile_datasets_xml()
    return "ok", erddap_user

def update_erddap_user(erddap_user, new_password, roles):
    if new_password:
        if len(new_password) < 6:
            return "Password too short"
        erddap_user.password_hash = erddap_password_hash(erddap_user.username, new_password)

    erddap_user.roles = roles or ""
    db.session.commit()
    write_erddap_users_xml()
    compile_datasets_xml()
    return "ok"

def delete_erddap_user(id):
    erddap_user = ErddapUser.query.filter_by(id=id).first()
    if not erddap_user:
        return False
    db.session.delete(erddap_user)
    db.session.commit()
    write_erddap_users_xml()
    compile_datasets_xml()
    return True

def delete_dataset_permissions(dataset_id):
    for permission in Permission.query.filter_by(dataset_id=dataset_id).all():
        db.session.delete(permission)
    db.session.commit()

multipass.init_app(app)
db.init_app(app)
with app.app_context():
    db.create_all()
    # create_all() only creates missing TABLES, it doesn't ALTER existing
    # ones - add columns introduced after the table already existed here.
    db.session.execute(db.text(
        'ALTER TABLE datasets ADD COLUMN IF NOT EXISTS publish_requested BOOLEAN DEFAULT FALSE'
    ))
    db.session.execute(db.text(
        'ALTER TABLE datasets ADD COLUMN IF NOT EXISTS iso_uuid VARCHAR'
    ))
    db.session.execute(db.text(
        'ALTER TABLE datasets ADD COLUMN IF NOT EXISTS iso_keywords TEXT'
    ))
    db.session.execute(db.text(
        'ALTER TABLE datasets ADD COLUMN IF NOT EXISTS iso_exported TEXT'
    ))
    db.session.commit()
    # Guard on the actual login identifier, not the User's display name - a
    # deployment's "admin" login can belong to a User whose name is anything
    # (e.g. a real person's name), so checking name='admin' here doesn't
    # reliably detect that this identity already exists. Doing so meant this
    # block re-ran on every startup on such a deployment, trying to insert a
    # second Identity with the same identifier and crashing every worker on
    # the identities_identifier_key unique constraint.
    if not Identity.query.filter_by(provider='local', identifier='admin').count():
        user = User(name='admin', email='test@example.com', affiliation='CNR', admin=True, active=True)
        identity = Identity(provider='local', identifier='admin', multipass_data='null')
        identity.password = scrypt.hash('admin')
        user.identities.append(identity)
        db.session.add(user)
        db.session.commit()

    # users.xml (unlike the DB) isn't on a persistent volume - it's written
    # into the image's /datasets_xml_parts at runtime, so it's lost on every
    # container recreation. Regenerate it from the DB (the source of truth)
    # on every startup, so ERDDAP access for existing ErddapUsers survives
    # restarts/redeploys.
    write_erddap_users_xml()
    compile_datasets_xml()
