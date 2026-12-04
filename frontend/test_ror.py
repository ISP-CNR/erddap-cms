"""ROR lookup (ror.py) and organisation links in the ISO export."""
import sys
import types

import requests

import ror


class Response:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def answer(items, status=200):
    calls = []

    def get(url, params=None, timeout=None):
        calls.append(params["affiliation"])
        return Response(status, {"items": items})
    return get, calls


def setup_function(_):
    ror._cache.clear()


def test_lookup_takes_the_chosen_match():
    get, _ = answer([
        {"chosen": False, "organization": {"id": "https://ror.org/0000000a1"}},
        {"chosen": True, "organization": {"id": "https://ror.org/05d49bv37"}},
    ])
    assert ror.lookup("Istituto di Scienze Polari", get=get) == "https://ror.org/05d49bv37"


def test_lookup_without_a_sure_match_or_errors_is_none():
    get, _ = answer([{"chosen": False, "organization": {"id": "https://ror.org/0000000a1"}}])
    assert ror.lookup("Italian Arctic Data Center", get=get) is None
    ror._cache.clear()
    get, _ = answer([], status=500)
    assert ror.lookup("x", get=get) is None
    ror._cache.clear()

    def down(*a, **k):
        raise requests.ConnectionError("down")
    assert ror.lookup("x", get=down) is None
    assert ror.lookup("", get=down) is None and ror.lookup(None, get=down) is None


def test_lookup_is_cached():
    get, calls = answer([{"chosen": True, "organization": {"id": "https://ror.org/05d49bv37"}}])
    ror.lookup("Istituto di Scienze Polari", get=get)
    ror.lookup("Istituto  di Scienze Polari ", get=get)
    assert calls == ["Istituto di Scienze Polari"]


# ---- ISO19139.link_organisations

from test_iso_uuid import iso_module, REC  # noqa: E402  (stubs main/app for ISO19139)


def test_organisations_become_ror_anchors():
    m = iso_module.ISO19139(REC)
    m.metadata_organization_name("Istituto di Scienze Polari")
    m.PIorganisation("Istituto di Scienze Polari")
    m.addPoC("Jane Doe", "t@cnr.it", "Istituto di Scienze Polari")
    m.addPoC("Rossi", "r@x.org", "Somewhere not in ROR")
    m.publisher_name("Italian Arctic Data Center")
    asked = []

    def resolve(name):
        asked.append(name)
        return "https://ror.org/05d49bv37" if name == "Istituto di Scienze Polari" else None
    m.link_organisations(resolve)
    text = iso_module.xmltodict.unparse(m.mydict)
    anchor = '<gmx:Anchor xlink:href="https://ror.org/05d49bv37">Istituto di Scienze Polari</gmx:Anchor>'
    assert text.count(anchor) == 3      # metadata contact, PI, contributor
    assert "<gco:CharacterString>Somewhere not in ROR</gco:CharacterString>" in text
    assert "<gco:CharacterString>Italian Arctic Data Center</gco:CharacterString>" in text
    assert asked.count("Istituto di Scienze Polari") == 1     # one lookup per name


def test_known_ror_from_the_dataset_wins():
    m = iso_module.ISO19139(REC)
    m.metadata_organization_name("CNR - ISP")
    m.link_organisations(lambda name: None, known={"CNR - ISP": "https://ror.org/05d49bv37"})
    assert '<gmx:Anchor xlink:href="https://ror.org/05d49bv37">CNR - ISP</gmx:Anchor>' in \
        iso_module.xmltodict.unparse(m.mydict)
