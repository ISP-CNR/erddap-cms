"""
Tests for how the CMS finds (or creates) the station of a TimeSeries /
TimeSeriesProfile dataset: the station column rules shared by the upload
preview and fix_generated_xml, the coordinate-spread notice, and the
synthetic station_id used when the file has no station column.
"""
import os

# utils.py reads these at import time
os.environ.setdefault("URL_PATH", "")
os.environ.setdefault("ERDDAP_baseUrl", "http://localhost:8080/erddap")
os.environ.setdefault("PUBLISHER_NAME", "Test Publisher")
os.environ.setdefault("PUBLISHER_URL", "http://example.org")

import netCDF4 as nc
import pytest
import xmltodict

import utils


class TestPickStationColumn:
    def test_exact_name_preferred_over_contains_station(self):
        columns = [("station_depth_code", False), ("site", False), ("temperature", True)]
        assert utils.pick_station_column(columns) == "site"

    def test_exact_name_ignores_case_and_spaces(self):
        assert utils.pick_station_column([("time", False), ("Station ID", False)]) == "Station ID"

    def test_falls_back_to_contains_station(self):
        assert utils.pick_station_column([("my_station_code", False)]) == "my_station_code"

    def test_float_column_never_picked(self):
        assert utils.pick_station_column([("station_depth", True), ("value", True)]) is None

    def test_no_candidate(self):
        assert utils.pick_station_column([("time", False), ("temperature", True)]) is None


class TestCoordinatesSummary:
    def test_same_point_with_different_precision_is_not_a_spread(self):
        positions, spread = utils.coordinates_summary(["45.1", "45.10", "45.100"], ["10.0", "10", "10.00"])
        assert positions == 1
        assert spread == 0

    def test_spread_in_metres(self):
        # 0.01 degrees of latitude ~ 1113 m
        positions, spread = utils.coordinates_summary([45.0, 45.01], [10.0, 10.0])
        assert positions == 2
        assert 1100 < spread < 1125

    def test_nan_ignored(self):
        positions, spread = utils.coordinates_summary([45.0, float("nan")], [10.0, 10.0])
        assert positions == 1
        assert spread == 0


def _preview(path):
    return utils.generate_dataset_preview(str(path), os.path.getsize(path))


class TestPreviewStationInfo:
    def test_csv_with_station_column(self, tmp_path):
        path = tmp_path / "with_site.csv"
        path.write_text(
            "time,site,latitude,longitude,temperature\n"
            + "".join(f"2024-01-{d:02d}T00:00:00Z,S{d % 2},45.0{d % 2},10.0,1.{d}\n" for d in range(1, 12))
        )
        station = _preview(path)["station"]
        assert station["column"] == "site"
        assert station["coordinates_vary"] is False
        assert station["positions"] is None

    def test_csv_without_station_same_point(self, tmp_path):
        path = tmp_path / "one_point.csv"
        path.write_text(
            "time,latitude,longitude,temperature\n"
            + "".join(f"2024-01-{d:02d}T00:00:00Z,45.1{'0' * (d % 3)},10.0,1.{d}\n" for d in range(1, 12))
        )
        station = _preview(path)["station"]
        assert station["column"] is None
        assert station["has_latitude"] and station["has_longitude"]
        assert station["positions"] == 1
        assert station["coordinates_vary"] is False
        assert station["default_station_id"] == "site_1"

    def test_csv_without_station_spread_out(self, tmp_path):
        # a small grid of plots ~ 200-300 m apart
        path = tmp_path / "grid.csv"
        path.write_text(
            "time,latitude,longitude,temperature\n"
            + "".join(f"2024-01-{d:02d}T00:00:00Z,78.92{d % 3},11.89,1.{d}\n" for d in range(1, 12))
        )
        station = _preview(path)["station"]
        assert station["column"] is None
        assert station["positions"] == 3
        assert station["coordinates_vary"] is True
        assert 200 < station["spread_m"] < 250

    def test_csv_without_coordinates(self, tmp_path):
        path = tmp_path / "no_coords.csv"
        path.write_text(
            "time,temperature\n"
            + "".join(f"2024-01-{d:02d}T00:00:00Z,1.{d}\n" for d in range(1, 12))
        )
        station = _preview(path)["station"]
        assert station["column"] is None
        assert station["has_latitude"] is False and station["has_longitude"] is False
        assert station["coordinates_vary"] is False

    def test_netcdf_cf_role_wins_over_name(self, tmp_path):
        path = tmp_path / "cfrole.nc"
        with nc.Dataset(path, "w", format="NETCDF4") as ds:
            ds.createDimension("obs", 3)
            platform = ds.createVariable("platform_code_x", str, ("obs",))
            platform.cf_role = "timeseries_id"
            platform[:] = __import__("numpy").array(["A", "B", "C"], dtype=object)
            ds.createVariable("station", "i4", ("obs",))[:] = [1, 2, 3]
        assert _preview(path)["station"]["column"] == "platform_code_x"


FAKE_ASCII_XML = '''<dataset type="EDDTableFromAsciiFiles" datasetID="x">
    <fileDir>/tmp/</fileDir>
    <addAttributes></addAttributes>
    {variables}
</dataset>'''

def _var(name, data_type="String"):
    return (f"<dataVariable><sourceName>{name}</sourceName><destinationName>{name}</destinationName>"
            f"<dataType>{data_type}</dataType><addAttributes></addAttributes></dataVariable>")

@pytest.fixture
def data_csv(tmp_path):
    # fix_generated_xml also reads the uploaded file (subsetVariables): any small CSV will do
    path = tmp_path / "data.csv"
    path.write_text("time,temperature\n2024-01-01T00:00:00Z,1.0\n2024-01-02T00:00:00Z,2.0\n")
    return str(path)

def _fix(data_csv, variables, station_id=""):
    fixed = utils.fix_generated_xml(
        FAKE_ASCII_XML.format(variables="".join(variables)), "dsid", station_id, "TimeSeries",
        "Alice", "a@a.com", '="45.0"', '="10.0"', "/datasets_data/dsid/", "Inst", "http://info",
        data_csv,
    )
    dataset = xmltodict.parse(f"<root>{fixed}</root>", force_list=utils.FORCE_LIST)["root"]["dataset"]
    variables = {v["destinationName"]: v for v in dataset["dataVariable"]}
    timeseries_variables = utils.get_att_value(dataset["addAttributes"], "cdm_timeseries_variables")
    return variables, timeseries_variables


class TestFixGeneratedXmlStation:
    def test_no_station_column_uses_default(self, data_csv):
        variables, ts = _fix(data_csv, [_var("time", "double"), _var("temperature", "float")])
        assert variables["station_id"]["sourceName"] == '="site_1"'
        assert ts.split(",")[0] == "station_id"

    def test_no_station_column_uses_code_from_form(self, data_csv):
        variables, _ = _fix(data_csv, [_var("time", "double"), _var("temperature", "float")], station_id="CCT")
        assert variables["station_id"]["sourceName"] == '="CCT"'

    def test_site_column_picked_and_tagged(self, data_csv):
        variables, ts = _fix(data_csv, [_var("time", "double"), _var("site"), _var("temperature", "float")])
        assert "station_id" not in variables
        assert ts.split(",")[0] == "site"
        assert utils.has_cf_role(variables["site"])

    def test_float_station_depth_not_picked(self, data_csv):
        variables, ts = _fix(data_csv, [_var("time", "double"), _var("station_depth", "float")])
        assert not utils.has_cf_role(variables["station_depth"])
        assert ts.split(",")[0] == "station_id"
        assert variables["station_id"]["sourceName"] == '="site_1"'


def test_netcdf_lat_lon_with_standard_name_count_as_coordinates(tmp_path):
    path = tmp_path / "latlon.nc"
    with nc.Dataset(path, "w", format="NETCDF4") as ds:
        ds.createDimension("obs", 3)
        lat = ds.createVariable("lat", "f8", ("obs",))
        lat.standard_name = "latitude"
        lat[:] = [45.0, 45.0, 45.0]
        lon = ds.createVariable("lon", "f8", ("obs",))
        lon[:] = [10.0, 10.0, 10.0]
        ds.createVariable("temperature", "f4", ("obs",))[:] = [1.0, 2.0, 3.0]
    station = _preview(path)["station"]
    assert station["has_latitude"] and station["has_longitude"]
    assert station["column"] is None
    assert station["positions"] == 1


def test_spread_of_a_ship_crossing_hemispheres_stays_on_earth():
    # Brest -> Antarctica -> Pacific: never more than half the circumference
    positions, spread = utils.coordinates_summary([48.38, -78.0, -60.0], [-4.45, 170.0, -170.0])
    assert positions == 3
    assert spread < 20_100_000


def test_netcdf_string_station_variable_without_cf_role(tmp_path):
    # variable-length string variables have dtype `str` (no .kind): must not break detection
    import numpy as np
    path = tmp_path / "strstation.nc"
    with nc.Dataset(path, "w", format="NETCDF4") as ds:
        ds.createDimension("obs", 3)
        st = ds.createVariable("station_name", str, ("obs",))
        st[:] = np.array(["A", "B", "C"], dtype=object)
        ds.createVariable("temperature", "f4", ("obs",))[:] = [1.0, 2.0, 3.0]
    assert _preview(path)["station"]["column"] == "station_name"


class TestCoordinateColumns:
    @pytest.mark.parametrize("names,lat,lon", [
        (["time", "lat", "lon"], "lat", "lon"),
        (["LAT", "LONG"], "LAT", "LONG"),
        (["Lat[degrees_north]", "Long[degrees_east]"], "Lat[degrees_north]", "Long[degrees_east]"),
        (["Latitude (deg)", "Longitude (deg E)"], "Latitude (deg)", "Longitude (deg E)"),
        (["lat_dd", "lon_dd"], "lat_dd", "lon_dd"),
        (["station_latitude", "station_longitude"], "station_latitude", "station_longitude"),
        # not coordinates, even though GenerateDatasetsXml would call some of them longitude
        (["longwave_in", "long_name", "lat_err", "latent_heat", "Relative humidity"], None, None),
    ])
    def test_rule(self, names, lat, lon):
        assert utils._find_coordinate_column(names, "latitude") == lat
        assert utils._find_coordinate_column(names, "longitude") == lon

    def test_preview_finds_lat_lon_columns(self, tmp_path):
        path = tmp_path / "latlon.csv"
        path.write_text(
            "time,lat,lon,longwave_in\n"
            + "".join(f"2024-01-{d:02d}T00:00:00Z,78.92{d % 3},11.89,30{d}\n" for d in range(1, 12))
        )
        station = _preview(path)["station"]
        assert station["has_latitude"] and station["has_longitude"]
        assert station["positions"] == 3
        assert station["coordinates_vary"] is True

    def test_fix_generated_xml_names_them_latitude_longitude(self, data_csv):
        variables, ts = _fix(data_csv, [_var("time", "double"), _var("lat", "float"), _var("lon", "float"),
                                        _var("longwave_in", "float"), _var("long_name", "float")])
        assert variables["latitude"]["sourceName"] == "lat"
        assert variables["longitude"]["sourceName"] == "lon"
        assert utils.get_att_value(variables["latitude"]["addAttributes"], "units") == "degrees_north"
        assert utils.get_att_value(variables["longitude"]["addAttributes"], "standard_name") == "longitude"
        # untouched, and no fixed-value latitude/longitude added from the form
        assert "longwave_in" in variables and "long_name" in variables
        assert ts == "station_id,latitude,longitude"
        assert sum(1 for v in variables.values() if str(v["sourceName"]).startswith('="') and v["destinationName"] in ("latitude", "longitude")) == 0

    def test_existing_latitude_variable_left_alone(self, data_csv):
        variables, _ = _fix(data_csv, [_var("time", "double"), _var("latitude", "double"), _var("longitude", "double"), _var("lat", "float")])
        assert variables["latitude"]["sourceName"] == "latitude"
        assert "lat" in variables


def test_subset_variables_follow_the_renamed_coordinates(data_csv):
    xml = FAKE_ASCII_XML.replace('<addAttributes></addAttributes>',
        '<addAttributes><att name="subsetVariables">lon, site</att></addAttributes>', 1).format(
        variables="".join([_var("time", "double"), _var("lat", "float"), _var("lon", "float"), _var("site")]))
    fixed = utils.fix_generated_xml(xml, "dsid", "", "TimeSeries", "A", "a@a.com", '="45.0"', '="10.0"',
                                    "/datasets_data/dsid/", "Inst", "http://info", data_csv)
    dataset = xmltodict.parse(f"<root>{fixed}</root>", force_list=utils.FORCE_LIST)["root"]["dataset"]
    assert utils.get_att_value(dataset["addAttributes"], "subsetVariables") == "longitude, site"


def test_unnamed_column_is_dropped(data_csv):
    # a CSV whose lines end with the delimiter ("...,Days_since_snowmelt,") has
    # a last column without a name: GenerateDatasetsXml lists it with an empty
    # sourceName (destinationName "a"), which ERDDAP rejects
    unnamed = ("<dataVariable><sourceName></sourceName><destinationName>a</destinationName>"
               "<dataType>String</dataType><addAttributes></addAttributes></dataVariable>")
    variables, _ = _fix(data_csv, [_var("time", "double"), _var("temperature", "double"), unnamed])
    assert "a" not in variables
    assert "time" in variables and "temperature" in variables


def test_drop_unnamed_variables():
    keep = {"sourceName": "x", "destinationName": "x"}
    assert utils.drop_unnamed_variables(
        [keep, {"sourceName": None}, {"sourceName": "  "}, {"destinationName": "a"}]) == [keep]


def test_new_dataset_creator_is_the_cms_user_as_a_person(data_csv):
    fixed = utils.fix_generated_xml(
        FAKE_ASCII_XML.format(variables=_var("time", "double")), "dsid", "", "TimeSeries",
        "Alice", "a@a.com", '="45.0"', '="10.0"', "/datasets_data/dsid/", "Inst", "http://info",
        data_csv,
    )
    dataset = xmltodict.parse(f"<root>{fixed}</root>", force_list=utils.FORCE_LIST)["root"]["dataset"]
    atts = dataset["addAttributes"]
    assert utils.get_att_value(atts, "creator_name") == "Alice"
    assert utils.get_att_value(atts, "creator_email") == "a@a.com"
    assert utils.get_att_value(atts, "creator_type") == "person"
