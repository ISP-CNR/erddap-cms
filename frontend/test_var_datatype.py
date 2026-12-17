"""The edit page's dataType select must keep the variable's type on save."""
import os
import re

import pytest
from jinja2 import Environment, FileSystemLoader

TEMPLATES = os.path.join(os.path.dirname(__file__), "templates")
ERDDAP_TYPES = ["byte", "ubyte", "short", "ushort", "int", "uint", "long",
                "ulong", "float", "double", "char", "String", "boolean"]


def render(value):
    env = Environment(loader=FileSystemLoader(TEMPLATES))
    return env.get_template("edit/var_dataType.html").render(
        field_value=value, field_id="var_1_dataType", field_label="dataType", var_num=1)


def selected(html):
    return re.findall(r'<option value="([^"]*)"\s*selected', html)


@pytest.mark.parametrize("dtype", ERDDAP_TYPES)
def test_every_erddap_type_is_selected(dtype):
    assert selected(render(dtype)) == [dtype]


def test_every_erddap_type_is_offered_once():
    values = re.findall(r'<option value="([^"]*)"', render("int"))
    assert sorted(values) == sorted(ERDDAP_TYPES)


def test_whitespace_around_the_value_is_ignored():
    assert selected(render(" boolean\n")) == ["boolean"]


def test_unknown_value_cannot_be_saved():
    # only ERDDAP types: the unknown value is not offered, an empty required
    # choice is selected instead, so the form is invalid until one is picked
    html = render("bool")
    assert selected(html) == [""]
    assert '<option value="bool"' not in html
    assert re.search(r'<option value="" selected disabled>', html)
    assert re.search(r'<select[^>]*\srequired>', html)
    assert "is-invalid" in html


def test_erddap_type_is_not_marked_invalid():
    assert "is-invalid" not in render("boolean")
    assert 'value="" selected' not in render("boolean")


def test_no_value_selects_nothing_explicitly():
    # the browser then shows the first option (int), as before
    assert selected(render(None)) == []
    assert selected(render("")) == []
