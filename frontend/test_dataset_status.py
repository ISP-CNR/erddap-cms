"""
Tests for dataset_status(), the label shown in the Status column of the
dataset list: a non-admin with a valid but disabled dataset sees
"Request publish" (only an admin can enable it), an admin "Ready to publish".
"""
import os

# utils.py reads these at import time
os.environ.setdefault("URL_PATH", "")
os.environ.setdefault("ERDDAP_baseUrl", "http://localhost:8080/erddap")
os.environ.setdefault("PUBLISHER_NAME", "Test Publisher")
os.environ.setdefault("PUBLISHER_URL", "http://example.org")

from types import SimpleNamespace

import pytest

import utils


def ds(published=False, validated=False, active=False, publish_requested=False):
    return SimpleNamespace(published=published, validated=validated,
                           active=active, publish_requested=publish_requested)


@pytest.mark.parametrize("is_admin", [True, False])
def test_live(is_admin):
    assert utils.dataset_status(ds(published=True, validated=True, active=True), is_admin) == ('Live', 'status-live')


@pytest.mark.parametrize("is_admin", [True, False])
def test_waiting_for_admin(is_admin):
    assert utils.dataset_status(ds(validated=True, publish_requested=True), is_admin) == \
        ('Waiting for admin', 'status-waiting')


def test_valid_disabled_non_admin_must_request():
    assert utils.dataset_status(ds(validated=True), is_admin=False) == ('Request publish', 'status-request')


def test_valid_disabled_admin_can_publish():
    assert utils.dataset_status(ds(validated=True), is_admin=True) == ('Ready to publish', 'status-ready')


def test_valid_enabled_non_admin_can_publish():
    # an enabled dataset is published directly by its owner, no admin needed
    assert utils.dataset_status(ds(validated=True, active=True), is_admin=False) == ('Ready to publish', 'status-ready')


def test_default_is_admin_view():
    assert utils.dataset_status(ds(validated=True)) == ('Ready to publish', 'status-ready')


@pytest.mark.parametrize("is_admin", [True, False])
def test_not_validated(is_admin):
    assert utils.dataset_status(ds(), is_admin) == ('Not validated', 'status-draft')


def test_erddap_unreachable():
    assert utils.dataset_status(ds(published="Unknown")) == ('Unknown', 'status-draft')
