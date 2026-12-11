"""
Which accounts may have no email (update_user on the admin's user page):
only ORCID ones, since ORCID can keep the email private. Local accounts
type it in and the CNR login always provides it.
"""
import os

# utils.py reads these at import time
os.environ.setdefault("URL_PATH", "")
os.environ.setdefault("ERDDAP_baseUrl", "http://localhost:8080/erddap")
os.environ.setdefault("PUBLISHER_NAME", "Test Publisher")
os.environ.setdefault("PUBLISHER_URL", "http://example.org")

import utils


def test_orcid_accounts_may_have_no_email():
  assert utils.email_required("orcid") is False


def test_local_and_cnr_accounts_need_an_email():
  assert utils.email_required("local") is True
  assert utils.email_required("cnr") is True
