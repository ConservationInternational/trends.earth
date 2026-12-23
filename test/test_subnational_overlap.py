import json
import os
import tempfile
import unittest
from unittest.mock import patch

from qgis.core import (
    QgsApplication,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QMessageBox

from LDMP import areaofinterest, calculate_ldn, settings

BUTTONS = QMessageBox.StandardButton


class SubnationalOverlapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QgsApplication.instance() is None:
            cls.app = QgsApplication([], True)
            cls.app.initQgis()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _unit(self, name, x0, x1, wkt=None):
        """A unit stored on disk, covering x0..x1 (Kenya: around 37E, 0N)."""
        wkt = wkt or f"POLYGON(({x0} 0,{x1} 0,{x1} 1,{x0} 1,{x0} 0))"
        path = os.path.join(self.tmp.name, f"{name}.geojson")
        feature = {
            "type": "Feature",
            "properties": {},
            "geometry": json.loads(QgsGeometry.fromWkt(wkt).asJson()),
        }
        with open(path, "w") as f:
            json.dump({"type": "FeatureCollection", "features": [feature]}, f)
        return {"id": name, "name": name, "stored_geometry_path": path}

    def test_partial_overlap_is_reported(self):
        units = [self._unit("A", 36, 38), self._unit("B", 37, 38.5)]

        (overlap,) = areaofinterest.find_unit_overlaps(units)

        self.assertEqual((overlap.first, overlap.second), (0, 1))
        # 1 degree out of the 1.5 of the smaller unit; about 111 x 111 km
        self.assertAlmostEqual(overlap.pct_of_smaller, 66.7, delta=0.5)
        self.assertAlmostEqual(overlap.area_km2, 12300, delta=100)

    def test_contained_unit_is_reported(self):
        units = [self._unit("A", 36, 40), self._unit("B", 37, 38)]

        (overlap,) = areaofinterest.find_unit_overlaps(units)

        self.assertAlmostEqual(overlap.pct_of_smaller, 100, places=3)

    def test_neighbours_and_border_slivers_are_not_reported(self):
        units = [
            self._unit("A", 36, 37),
            self._unit("B", 37, 38),
            self._unit("C", 37.995, 39),
        ]

        self.assertEqual(areaofinterest.find_unit_overlaps(units), [])

    def test_invalid_geometry_is_repaired(self):
        bowtie = "POLYGON((36 0,38 1,38 0,36 1,36 0))"
        units = [self._unit("A", 36, 38), self._unit("B", 0, 0, wkt=bowtie)]

        self.assertEqual(len(areaofinterest.find_unit_overlaps(units)), 1)

    def test_unreadable_unit_is_skipped(self):
        units = [
            {"id": "x", "name": "X"},
            self._unit("A", 36, 38),
            self._unit("B", 37, 39),
        ]

        (overlap,) = areaofinterest.find_unit_overlaps(units)

        self.assertEqual((overlap.first, overlap.second), (1, 2))

    def _drawn_units(self, *wkts):
        """Units picked from a loaded layer, not yet saved to disk."""
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "drawn", "memory")
        for wkt in wkts:
            feature = QgsFeature()
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            layer.dataProvider().addFeature(feature)
        QgsProject.instance().addMapLayer(layer)
        self.addCleanup(QgsProject.instance().removeMapLayer, layer.id())
        return [
            {"name": f"U{f.id()}", "layer_id": layer.id(), "feature_ids": [f.id()]}
            for f in layer.getFeatures()
        ]

    def test_two_drawn_polygons(self):
        units = self._drawn_units(
            "POLYGON((36 0,38 0,38 1,36 1,36 0))",
            "POLYGON((37 0.5,39 0.5,39 2,37 2,37 0.5))",
        )

        self.assertEqual(len(areaofinterest.find_unit_overlaps(units)), 1)

    def test_drawn_invalid_polygon_does_not_raise(self):
        units = self._drawn_units(
            "POLYGON((36 0,38 0,38 1,36 1,36 0))",
            "POLYGON((36 0,38 1,38 0,36 1,36 0))",
        )

        self.assertEqual(len(areaofinterest.find_unit_overlaps(units)), 1)

    def test_long_list_is_shortened(self):
        units = [{"name": str(n)} for n in range(13)]
        overlaps = [areaofinterest.UnitOverlap(0, n, 1.0, 5.0) for n in range(1, 13)]

        text = areaofinterest.describe_unit_overlaps(units, overlaps)

        self.assertIn("and 2 more", text)

    def test_calculation_warning_follows_the_answer(self):
        units = [self._unit("A", 36, 38), self._unit("B", 37, 39)]
        for answer, expected in ((BUTTONS.Yes, True), (BUTTONS.No, False)):
            with patch.object(
                calculate_ldn.QtWidgets.QMessageBox, "warning", return_value=answer
            ) as warning:
                self.assertIs(
                    calculate_ldn.confirm_unit_overlaps(None, units), expected
                )
            self.assertIn("'A' and 'B'", warning.call_args.args[2])
            self.assertIn("lower in the unit list", warning.call_args.args[2])

    def test_calculation_without_overlap_does_not_ask(self):
        units = [self._unit("A", 36, 37), self._unit("B", 37, 38)]
        with patch.object(calculate_ldn.QtWidgets.QMessageBox, "warning") as warning:
            self.assertTrue(calculate_ldn.confirm_unit_overlaps(None, units))
        warning.assert_not_called()

    def _confirm_in_settings(self, units, changed, allow):
        with patch.object(settings.QtWidgets, "QMessageBox") as box_class:
            box = box_class.return_value
            keep, discard = object(), object()
            box.addButton.side_effect = [keep, discard]
            box.clickedButton.return_value = keep if allow else discard

            class Widget:
                def tr(self, text):
                    return text

            kept = settings.AreaWidget._confirm_unit_overlaps(Widget(), units, changed)
        return [unit["name"] for unit in kept], box.exec.called

    def test_settings_discards_only_overlapping_new_units(self):
        units = [
            self._unit("A", 36, 38),
            self._unit("B", 37, 39),
            self._unit("C", 40, 41),
        ]

        self.assertEqual(
            self._confirm_in_settings(units, [1, 2], allow=False), (["C"], True)
        )
        self.assertEqual(
            self._confirm_in_settings(units, [1, 2], allow=True), (["B", "C"], True)
        )

    def test_settings_ignores_overlaps_between_unchanged_units(self):
        units = [
            self._unit("A", 36, 38),
            self._unit("B", 37, 39),
            self._unit("C", 40, 41),
        ]

        self.assertEqual(
            self._confirm_in_settings(units, [2], allow=False), (["C"], False)
        )


if __name__ == "__main__":
    unittest.main()
