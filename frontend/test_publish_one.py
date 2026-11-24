"""
Tests for publish_one.py: finding a dataset's block in datasets.xml, the
unpublished-changes check, replacing one block, and waiting for ERDDAP to
serve the saved metadata (ERDDAP faked with info DataFrames).
"""
import pandas as pd
import pytest

import publish_one as p


def dataset_xml(dataset_id, title="A title", keywords="snow, ice", std="sea_water_temperature",
                extra=""):
    return f"""<dataset type="EDDTableFromAsciiFiles" datasetID="{dataset_id}" active="true">
    <fileDir>/datasets_data/{dataset_id}/</fileDir>
    <addAttributes>
        <att name="title">{title}</att>
        <att name="keywords">{keywords}</att>
        <att name="history">null</att>
        {extra}
    </addAttributes>
    <dataVariable>
        <sourceName>TEMP</sourceName>
        <destinationName>temp</destinationName>
        <addAttributes>
            <att name="standard_name">{std}</att>
        </addAttributes>
    </dataVariable>
</dataset>

"""


def live_xml(*blocks):
    return "<erddapDatasets>\n<!-- <dataset datasetID=\"a\"> old copy -->\n" + "".join(blocks) + "</erddapDatasets>\n"


def info(rows):
    return pd.DataFrame(
        [("attribute", v, a, "String", val) for v, a, val in rows],
        columns=["Row Type", "Variable Name", "Attribute Name", "Data Type", "Value"])


# --- blocks ----------------------------------------------------------------

def test_block_found_and_comment_skipped():
    a, b = dataset_xml("a"), dataset_xml("b")
    live = live_xml(a, b)
    start, end = p.dataset_block(live, "a")
    assert live[start:end] == a.rstrip()
    assert p.dataset_block(live, "c") is None


def test_block_with_nested_child_dataset():
    parent = ('<dataset type="EDDGridSideBySide" datasetID="parent">\n'
              '  <dataset type="EDDGridFromNcFiles" datasetID="child1"><x/></dataset>\n'
              '  <dataset type="EDDGridFromNcFiles" datasetID="child2"><x/></dataset>\n'
              '</dataset>')
    live = live_xml(parent + "\n\n", dataset_xml("b"))
    start, end = p.dataset_block(live, "parent")
    assert live[start:end] == parent
    start, end = p.dataset_block(live, "child2")
    assert live[start:end].endswith("<x/></dataset>")


def test_id_prefix_is_not_a_match():
    live = live_xml(dataset_xml("abc"))
    assert p.dataset_block(live, "ab") is None


def test_unpublished_changes():
    saved = dataset_xml("a", title="New title")
    live = live_xml(dataset_xml("a"), dataset_xml("b"))
    assert p.has_unpublished_changes(saved, live, "a") is True
    assert p.has_unpublished_changes(dataset_xml("a"), live, "a") is False
    with pytest.raises(p.NotPublished):
        p.has_unpublished_changes(dataset_xml("c"), live, "c")


def test_replace_block_touches_only_that_dataset():
    other_live = dataset_xml("b")
    live = live_xml(dataset_xml("a"), other_live)
    saved = dataset_xml("a", title="New title")
    new_live = p.replace_block(live, saved, "a")
    assert "New title" in new_live
    assert other_live in new_live
    assert p.has_unpublished_changes(saved, new_live, "a") is False
    # the commented-out copy is kept as it was
    assert '<!-- <dataset datasetID="a"> old copy -->' in new_live


def test_write_live_block(tmp_path):
    path = tmp_path / "datasets.xml"
    path.write_text(live_xml(dataset_xml("a"), dataset_xml("b")))
    saved = dataset_xml("a", title="New title")
    assert p.write_live_block(saved, "a", live_path=str(path)) is True
    assert "New title" in path.read_text()
    assert p.write_live_block(saved, "a", live_path=str(path)) is False


def test_touch_flag_rejects_paths(tmp_path):
    p.touch_flag("ok_id-1", flag_dir=str(tmp_path))
    assert (tmp_path / "ok_id-1").exists()
    with pytest.raises(ValueError):
        p.touch_flag("../x", flag_dir=str(tmp_path))


# --- comparison with what ERDDAP serves -------------------------------------

def test_expected_metadata():
    expected = p.expected_metadata(dataset_xml("a", extra='<att name="summary">Two\n   lines</att>'))
    assert expected[("NC_GLOBAL", "title")] == "A title"
    assert expected[("NC_GLOBAL", "summary")] == "Two lines"
    assert expected[("temp", "standard_name")] == "sea_water_temperature"
    assert ("NC_GLOBAL", "history") not in expected   # not read by the ISO export


def test_erddap_rewrites_are_not_differences():
    # what ERDDAP 2.31 serves for saved values (seen on ISP, NADC, IADC)
    saved = dataset_xml(
        "a", title="Ny-Ålesund data",
        keywords="EARTH SCIENCE > OCEANS > OCEAN TEMPERATURE; radon, Ny-Ålesund",
        std="Quality control flags",
        extra='<att name="summary">Line one\nline two</att>')
    served = info([
        ("NC_GLOBAL", "title", "Ny-\\u00c5lesund data"),
        ("NC_GLOBAL", "keywords", "Earth Science > Oceans > Ocean Temperature, Ny-\\Ålesund, radon, added by erddap"),
        ("NC_GLOBAL", "summary", "Line one\\nline two"),
        ("temp", "standard_name", "quality control flags"),
    ])
    assert p.mismatches(p.expected_metadata(saved), p.served_metadata(served)) == []


def test_real_differences_are_found():
    saved = dataset_xml("a", title="New title", keywords="snow, ice, firn")
    served = info([
        ("NC_GLOBAL", "title", "Old title"),
        ("NC_GLOBAL", "keywords", "ice, snow"),
        ("temp", "standard_name", "sea_water_temperature"),
    ])
    assert p.mismatches(p.expected_metadata(saved), p.served_metadata(served)) == [
        ("NC_GLOBAL", "keywords"), ("NC_GLOBAL", "title")]


def test_removed_attribute_must_be_absent():
    saved = dataset_xml("a", extra='<att name="doi">null</att>')
    old = info([("NC_GLOBAL", "title", "A title"), ("NC_GLOBAL", "keywords", "snow, ice"),
                ("NC_GLOBAL", "doi", "10.1/x"), ("temp", "standard_name", "sea_water_temperature")])
    assert p.mismatches(p.expected_metadata(saved), p.served_metadata(old)) == [("NC_GLOBAL", "doi")]


# --- waiting for the reload --------------------------------------------------

class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


OLD = info([("NC_GLOBAL", "title", "Old title"), ("NC_GLOBAL", "keywords", "snow, ice"),
            ("temp", "standard_name", "sea_water_temperature")])
NEW = info([("NC_GLOBAL", "title", "New title"), ("NC_GLOBAL", "keywords", "snow, ice"),
            ("temp", "standard_name", "sea_water_temperature")])
SAVED = dataset_xml("a", title="New title")


def wait(tmp_path, get_info, clock, **kw):
    return p.wait_until_loaded("a", SAVED, get_info, flag_dir=str(tmp_path),
                               sleep=clock.sleep, clock=clock, **kw)


def test_waits_for_flag_then_new_metadata(tmp_path, monkeypatch):
    (tmp_path / "a").touch()
    clock = FakeClock()
    calls = []

    def get_info(dataset_id):
        calls.append(clock.now)
        return NEW if clock.now >= 10 else OLD

    # ERDDAP takes the flag at t=4
    monkeypatch.setattr(p.os.path, "exists", lambda path: clock.now < 4)
    result, differs = wait(tmp_path, get_info, clock)
    assert result is NEW and differs == []
    assert calls[0] >= 4   # ERDDAP was not asked before it took the flag
    assert clock.now >= 10


def test_dataset_dropped_by_erddap(tmp_path):
    clock = FakeClock()

    def get_info(dataset_id):
        raise OSError("HTTP Error 404")

    with pytest.raises(p.ReloadFailed, match="could not load"):
        wait(tmp_path, get_info, clock)


def test_one_miss_while_replaced_is_tolerated(tmp_path):
    clock = FakeClock()
    answers = iter([None, NEW])

    def get_info(dataset_id):
        value = next(answers)
        if value is None:
            raise OSError("HTTP Error 404")
        return value

    result, differs = wait(tmp_path, get_info, clock)
    assert result is NEW and differs == []


def test_flag_never_taken(tmp_path):
    (tmp_path / "a").touch()
    clock = FakeClock()
    with pytest.raises(p.ReloadFailed, match="not started"):
        wait(tmp_path, lambda dataset_id: OLD, clock, timeout=20)


def test_unforeseen_rewrite_does_not_block_after_grace(tmp_path):
    clock = FakeClock()
    result, differs = wait(tmp_path, lambda dataset_id: OLD, clock, grace=30)
    assert result is OLD and differs == [("NC_GLOBAL", "title")]
    assert 30 <= clock.now < 40
