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


def test_unknown_value_is_kept_and_marked():
    html = render("bool")
    assert selected(html) == ["bool"]
    assert "(not an ERDDAP type)" in html


def test_no_value_selects_nothing_explicitly():
    # the browser then shows the first option (int), as before
    assert selected(render(None)) == []
    assert selected(render("")) == []
