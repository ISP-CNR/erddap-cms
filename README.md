# ERDDAP-CMS

[ERDDAP™](https://github.com/ERDDAP/erddap) is a data server that gives you a simple, consistent way to download subsets of gridded and tabular scientific datasets in common file formats and make graphs and maps. ERDDAP-CMS is a web application, developed at the Institute of Polar Sciences of the Italian National Research Council (ISP-CNR), to publish and manage datasets on ERDDAP without editing its XML configuration by hand.

## Table of contents

- [Why](#why)
- [Features](#features)
- [Screenshots](#screenshots)
- [Getting started](#getting-started)
- [How dataset creation works](#how-dataset-creation-works)
- [How users work](#how-users-work)
- [Miscellaneous](#miscellaneous)
- [Authors and acknowledgment](#authors-and-acknowledgment)
- [License](#license)
- [Project status](#project-status)

## Why

ERDDAP™ manages datasets through a single hand-edited `datasets.xml` file, a command-line tool (`GenerateDatasetsXml`) and a reload flag mechanism: powerful, but it requires ERDDAP-specific expertise and comfort editing raw XML. ERDDAP-CMS was built so that researchers who know their data, not ERDDAP internals, can publish a dataset themselves: upload a file, fill in a web form, and let the CMS handle metadata conventions (ACDD/CF), validation and access control.

By enforcing standard metadata conventions and controlled vocabularies from upload onward, it helps published datasets stay **FAIR** (Findable, Accessible, Interoperable, Reusable) and interoperable with other ERDDAP instances, GeoNetwork catalogues and data infrastructures.

## Features

**Datasets**
- Upload of new datasets from CSV, netCDF and HDF5 files, or from another ERDDAP instance.
- Dataset types Time Series, Time Series Profile, Grid and Other; for time series the station column is recognised (or created) and gets a site ID.
- One-click Validate (ERDDAP's own checks) and Publish; private datasets (for example under embargo) whose data can be downloaded only by the people granted access.
- Non-admin users ask an admin to publish; the dataset list shows what is live, waiting for approval, ready to publish or not validated yet.

**Metadata editor**
- Complete ACDD/CF metadata editor, with the required fields marked and a help note on every field.
- Licence picker with the official Creative Commons names (CC-BY-4.0 by default).
- Keywords from the GCMD Science Keywords, picked from a list grouped by category, plus free keywords.
- Variables: `standard_name` from the CF Standard Name Table, `units` checked with UDUNITS (including common mistakes in Java time formats such as `mm` for month), every data type ERDDAP supports.
- Contributors table: one row per person with institution, optional ORCID iD and role; the creator can be a person or an institution (ACDD `creator_type`).
- Institutions searched in the [Research Organization Registry (ROR)](https://ror.org).
- Save never writes XML that ERDDAP cannot read, and explains why when a save fails.

**Catalogues and DOIs**
- ISO 19139 (gmd) export compatible with GeoNetwork opensource: each dataset keeps the same record UUID across exports, and the export merges with the existing GeoNetwork record (title, abstract, contacts and keywords edited in GeoNetwork are kept).
- ORCID iDs and ROR institutions exported as links, roles mapped to the DataCite contributor types used by the GeoNetwork DataCite crosswalk, DOIs described from doi.org.
- Embargoed datasets link only to their ERDDAP information page, never to the data.

**Users**
- Login with local accounts, ORCID or other OAuth providers through [Flask-Multipass](https://github.com/indico/flask-multipass) (contact us for the CNR login).
- New accounts wait for an admin's approval; users are notified by email when they are enabled.
- Per-dataset permissions and management of ERDDAP users for private datasets.

See [docs/DATASET_WORKFLOW.md](docs/DATASET_WORKFLOW.md) for the whole workflow, from upload to publication. Complete documentation is under development.

## Screenshots

| Dataset list | Add new dataset | Edit page |
|---|---|---|
| ![Dataset list](docs/images/dataset_list.png) | ![Add new dataset](docs/images/add_dataset_form.png) | ![Edit page](docs/images/edit_page.png) |

| Keywords | Contributors |
|---|---|
| ![GCMD and free keywords](docs/images/keywords.png) | ![Contributors table](docs/images/contributors.png) |

## Getting started

ERDDAP-CMS is a Python Flask application and resides in the `frontend/` folder. It runs in one container together with ERDDAP (Tomcat), next to a PostgreSQL database.

### Configuration files

Files with passwords, keys and OAuth secrets are not in the repository, only a `.example` copy with empty values. Copy the ones you need and fill in the values:

| Example file | Copy to | Contents |
|---|---|---|
| `.env.example` | `.env` | database password used by the compose files |
| `0-dev.env.example` | `0-dev.env` | CMS and ERDDAP settings for development |
| `1-prod.env.example` | `1-prod.env` | CMS and ERDDAP settings for production |
| `2-no-multiauth.env.example` | `2-no-multiauth.env` | CMS and ERDDAP settings without external logins |
| `frontend/multipass.cfg.example` | `frontend/multipass-dev.cfg` (or `-local.cfg` / `-prod.cfg`, see `frontend/main.py`) | login providers (ORCID, OAuth) |

`SECRET_KEY` must be a long random value, different on every instance. `GEONETWORK_URL` is the GeoNetwork catalogue the ISO export is compared with; leave the example value if you do not use one.

### Compose files

| File | Use | Settings | Notes |
|---|---|---|---|
| `docker-compose.yml` | development | `0-dev.env` | mounts `frontend/`, so code changes are picked up at once; opens the debugger port |
| `docker-compose-no-multiauth.yml` | quick try-out, small installations | `2-no-multiauth.env` | local accounts only (`NO_MULTIAUTH=True`): no ORCID or OAuth application to register |
| `docker-compose-prod.yml` | production built from source | `1-prod.env` | ORCID/OAuth logins, no debugger, database port not exposed; used by `scripts/run_production.sh` |

Each file builds its own target of the `Dockerfile` (`dev`, `no-multiauth`, `prod`) and pins the PostgreSQL version: keep it when you upgrade, since a database created by one major version does not start with the next one.

To launch the development setup:

```bash
docker compose up -d
```

or another setup with `docker compose -f docker-compose-no-multiauth.yml up -d`.

- ERDDAP is available at http://server-host:8080/erddap
- ERDDAP-CMS is available at http://server-host:5000/erddap-cms

At the first start the CMS creates an admin user with username `admin` and password `admin`: change the password right after the first login.

### Tests

```bash
cd frontend && python3 -m pytest -q
```

## How dataset creation works

See [docs/DATASET_WORKFLOW.md](docs/DATASET_WORKFLOW.md) for the full creation and publication of a dataset. Under the hood, each dataset is still an ERDDAP `<dataset>` XML definition: the CMS automates producing, checking and maintaining it.

1. **Draft generation.** On upload, the CMS calls ERDDAP's own `GenerateDatasetsXml` tool with every one of its interactive prompts pre-filled as command-line arguments, so it runs non-interactively, to draft the initial XML: `EDDTableFromAsciiFiles` for CSV, `EDDTableFromMultidimNcFiles` or `EDDGridFromNcFiles` for netCDF, depending on the chosen dataset type. The uploaded file is kept unchanged.
2. **Post-processing.** The CMS adjusts the draft for the dataset type. For **Time Series** / **Time Series Profile** it recognises latitude/longitude and station columns, sets `cf_role="timeseries_id"` on the station column (creating a `station_id` variable when there is none) and gives it a CF standard name. **Time Series Profile** also needs a time-like column (`cf_role="profile_id"`) and a depth-like column (used as `cdm_altitude_proxy` if not literally named `depth`), and the upload fails if either is missing. For every type it applies ACDD/CF defaults (creator, institution, publisher, licence, `cdm_data_type`, etc.) and keeps only meaningful keywords.
3. **Storage.** Each dataset's XML is kept as its own file under `custom/datasets_xml_parts/active/`, independent from every other dataset.
4. **Validate.** Runs ERDDAP's own `DasDds.sh` against that one dataset's definition, the same check ERDDAP performs when loading a dataset, without touching the live `datasets.xml`. Any error ERDDAP reports (missing required attribute, malformed value, etc.) is shown in the edit page; the dataset is marked valid only once this succeeds.
5. **Publish/Reload.** Concatenates every active dataset's XML file (plus `start.xml`, `end.xml` and `users.xml`) into ERDDAP's single `datasets.xml`, declared as UTF-8, and sets ERDDAP's reload flag, so the change is picked up without restarting the server.
6. **ISO export (optional).** After a passed Validate, *Publish and export* produces the ISO 19139 record of the dataset for GeoNetwork, with a UUID that stays the same at every export.

## How users work

CMS accounts are separate from ERDDAP's own user system; see [docs/DATASET_WORKFLOW.md](docs/DATASET_WORKFLOW.md#2-as-an-admin) for the admin side of managing them.

- **Login** supports several providers (local email/password, ORCID, other OAuth providers), all on top of the same account via [Flask-Multipass](https://github.com/indico/flask-multipass).
- **New accounts start inactive.** Registering (captcha-protected) or the first ORCID/OAuth login notifies an admin by email; the account can do nothing until an admin enables it, and the user is then notified by email. ORCID users without a public email complete their profile after the first login.
- **Two roles**: admin and regular user. Admins see and edit every dataset, manage accounts, and are the only ones who can enable a dataset on ERDDAP (see "Enable dataset" in [docs/DATASET_WORKFLOW.md](docs/DATASET_WORKFLOW.md)). Regular users see and edit only the datasets they have been granted, and ask an admin to publish them.
- **Per-dataset CMS permissions** are separate from ERDDAP's own `accessibleTo` roles used for private datasets: the former control who can edit a dataset in the CMS, the latter who can download its data from ERDDAP.

## Miscellaneous

Dataset configuration files and data are not tracked by git. Data is saved in the Docker volume `datasets_data`, dataset configuration files in the `datasets_xml` folder.

## Authors and acknowledgment

The project main authors are:

  - [Alice Cavaliere, Italian Institute of Polar Sciences](mailto:alice.cavaliere@cnr.it)
  - [Giulio Verazzo, Italian Institute of Polar Sciences](mailto:giulio.verazzo@cnr.it)

## License

This code is licensed under GPLv3.

## Project status

In production at the Institute of Polar Sciences (CNR) and under active development.
