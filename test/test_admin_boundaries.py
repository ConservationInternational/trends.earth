import unittest
from unittest.mock import Mock, patch

from qgis.core import QgsApplication

app = QgsApplication.instance()
if app is None:
    app = QgsApplication([], False)
    app.initQgis()

from LDMP.areaofinterest import prepare_area_of_interest
from LDMP.conf import AreaSetting, Setting
from LDMP.region_selector import RegionSelector
from LDMP.visualization import get_admin_bbox


def polygon(x):
    return {
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]],
        },
    }


class TestAdminBoundaries(unittest.TestCase):
    @patch("LDMP.download.download_boundary_geojson")
    def test_country_geometry_includes_all_geoboundaries_features(self, download):
        download.return_value = {
            "type": "FeatureCollection",
            "features": [polygon(0), polygon(3)],
        }

        geometry = get_admin_bbox("KEN")

        self.assertEqual(geometry.area(), 2)
        self.assertEqual(geometry.boundingBox().xMaximum(), 4)
        download.assert_called_once_with("KEN", admin_level=0, shape_id=None)

    @patch("LDMP.download.download_boundary_geojson")
    def test_region_geometry_uses_geoboundaries_shape_id(self, download):
        download.return_value = {
            "type": "FeatureCollection",
            "features": [polygon(3)],
        }

        geometry = get_admin_bbox("KEN", "region-id")

        download.assert_called_once_with("KEN", admin_level=1, shape_id="region-id")
        self.assertEqual(geometry.area(), 1)
        self.assertEqual(geometry.boundingBox().xMinimum(), 3)

    @patch("LDMP.download.download_boundary_geojson")
    def test_missing_or_unusable_boundary_raises(self, download):
        for shape_id in (None, "region-id"):
            for payload in (
                None,
                {"type": "FeatureCollection", "features": []},
                {
                    "type": "FeatureCollection",
                    "features": [polygon(0), {"type": "Feature", "geometry": None}],
                },
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [0, 0]},
                        }
                    ],
                },
            ):
                with self.subTest(shape_id=shape_id, payload=payload):
                    download.return_value = payload
                    with self.assertRaisesRegex(
                        RuntimeError, r"geoBoundaries geometry for KEN"
                    ):
                        get_admin_bbox("KEN", shape_id)

    @patch("LDMP.download.download_boundary_geojson", return_value=None)
    @patch("LDMP.areaofinterest.conf.settings_manager.get_value")
    def test_analysis_boundary_failure_reports_the_selected_region(
        self, get_setting, download
    ):
        get_setting.side_effect = {
            Setting.AREA_FROM_OPTION: AreaSetting.COUNTRY_REGION.value,
            Setting.COUNTRY_ID: "KEN",
            Setting.REGION_ID: "region-id",
        }.get

        for payload in (
            None,
            {"type": "FeatureCollection", "features": [{"geometry": None}]},
        ):
            with self.subTest(payload=payload):
                download.return_value = payload
                with self.assertRaisesRegex(RuntimeError, r"KEN ADM1 \(region-id\)"):
                    prepare_area_of_interest(show_errors=False)
                download.assert_called_with("KEN", admin_level=1, shape_id="region-id")

    @patch("LDMP.region_selector.iface")
    @patch("LDMP.download.get_admin_bounds", return_value={})
    @patch("LDMP.download.download_boundary_geojson", return_value=None)
    @patch("LDMP.region_selector.settings_manager")
    def test_region_selector_reports_load_failure_and_can_retry(
        self, settings, download, _admin_bounds, iface
    ):
        values = {
            Setting.AREA_FROM_OPTION: AreaSetting.POINT.value,
            Setting.AREA_NAME: "Study site",
            Setting.COUNTRY_ID: "KEN",
        }
        settings.get_value.side_effect = values.get
        selector = RegionSelector()
        self.addCleanup(selector.deleteLater)
        download.assert_not_called()
        on_change = Mock()
        selector.region_changed.connect(on_change)

        values[Setting.AREA_FROM_OPTION] = AreaSetting.COUNTRY_REGION.value
        values[Setting.AREA_NAME] = "Kenya"
        selector.on_run_settings()
        iface.messageBar().pushCritical.assert_called_once()
        self.assertIn("KEN ADM0", iface.messageBar().pushCritical.call_args.args[1])
        on_change.assert_not_called()

        download.return_value = {
            "type": "FeatureCollection",
            "features": [polygon(0)],
        }
        selector.on_run_settings()
        on_change.assert_called_once()
        self.assertEqual(on_change.call_args.args[0].geom.area(), 1)
