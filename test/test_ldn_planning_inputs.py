import copy
import datetime as dt
import functools
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (
    QgsRasterLayer,
)
from qgis.PyQt import QtCore, QtWidgets
from qgis.PyQt.QtGui import QColor
from te_algorithms.gdal.land_deg import config as ld_config

from LDMP import layers
from LDMP.calculate_counterbalancing import DlgCalculateCounterbalancing
from LDMP.calculate_ldn_planning import (
    DlgCalculateLDNPlanningARR,
    DlgCalculateLDNPlanningHotspots,
    DlgCalculateLDNPlanningLandTypes,
)
from LDMP.conf import KNOWN_SCRIPTS
from LDMP.jobs.manager import JobManager, job_manager


def make_raster(path, values):
    driver = gdal.GetDriverByName("GTiff")
    values = np.array(values, dtype=np.float32)
    dataset = driver.Create(
        str(path), values.shape[1], values.shape[0], 1, gdal.GDT_Float32
    )
    dataset.SetGeoTransform((0, 0.01, 0, 1, 0, -0.01))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    dataset.SetProjection(srs.ExportToWkt())
    dataset.GetRasterBand(1).SetNoDataValue(-32768)
    dataset.GetRasterBand(1).WriteArray(values)
    dataset = None


class PlanningDatasetTests(unittest.TestCase):
    def coverage_aoi(self, wkt):
        from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry

        from LDMP.areaofinterest import AOI

        aoi = AOI(QgsCoordinateReferenceSystem("EPSG:4326"))
        aoi.update_from_geojson(json.loads(QgsGeometry.fromWkt(wkt).asJson()))
        return aoi

    def test_dataset_footprint_coverage_uses_exact_aoi_polygons(self):
        from LDMP.data_io import _dataset_footprint_coverage

        aoi = self.coverage_aoi(
            "MULTIPOLYGON (((0 0, 1 0, 1 1, 0 1, 0 0)), ((2 0, 3 0, 3 1, 2 1, 2 0)))"
        )
        result = SimpleNamespace(get_extents=lambda: [(0, 0, 1, 1)])

        coverage = _dataset_footprint_coverage(aoi, result)

        self.assertAlmostEqual(coverage, 0.5, places=2)

    def test_footprint_coverage_reuses_measurements_and_invalidates_with_geometry(self):
        from qgis.core import QgsDistanceArea

        from LDMP.data_io import _dataset_footprint_coverage
        from LDMP.ldn_planning_panel import _cached_area_checksum

        aoi = self.coverage_aoi("POLYGON ((0 0, 2 0, 2 1, 0 1, 0 0))")
        original_checksum = _cached_area_checksum(aoi)
        result = SimpleNamespace(get_extents=lambda: [(0, 0, 1, 1)])
        measurement = Mock(wraps=QgsDistanceArea())
        with patch("LDMP.data_io.qgis.core.QgsDistanceArea", return_value=measurement):
            self.assertAlmostEqual(_dataset_footprint_coverage(aoi, result), 0.5, 2)
            self.assertEqual(measurement.measureArea.call_count, 2)
            for _ in range(10):
                self.assertAlmostEqual(_dataset_footprint_coverage(aoi, result), 0.5, 2)
            self.assertEqual(measurement.measureArea.call_count, 2)
            # A different footprint reuses the AOI's geodesic area.
            tiled = SimpleNamespace(
                get_extents=lambda: [(0, 0, 0.75, 1), (0.25, 0, 1, 1)]
            )
            self.assertAlmostEqual(_dataset_footprint_coverage(aoi, tiled), 0.5, 2)
            self.assertEqual(measurement.measureArea.call_count, 3)
            aoi.update_from_geojson(
                {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [4, 0], [4, 1], [0, 1], [0, 0]]],
                }
            )
            self.assertAlmostEqual(_dataset_footprint_coverage(aoi, result), 0.25, 2)
            self.assertEqual(measurement.measureArea.call_count, 5)
            self.assertNotEqual(_cached_area_checksum(aoi), original_checksum)

    def test_covering_footprints_do_not_remeasure_the_whole_polygon(self):
        from qgis.core import QgsDistanceArea

        from LDMP.data_io import _dataset_footprint_coverage

        aoi = self.coverage_aoi("POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))")
        measurement = Mock(wraps=QgsDistanceArea())
        with patch("LDMP.data_io.qgis.core.QgsDistanceArea", return_value=measurement):
            for padding in range(10):
                result = SimpleNamespace(
                    get_extents=lambda p=padding: [(-p, -p, 1 + p, 1 + p)]
                )
                self.assertEqual(_dataset_footprint_coverage(aoi, result), 1.0)
            self.assertEqual(measurement.measureArea.call_count, 1)

    def test_value_source_picker_filters_by_aoi_coverage(self):
        from te_schemas.results import RasterResults, VectorResults

        from LDMP import ldn_planning_assets

        aoi = Mock()
        band = SimpleNamespace(
            band_info=SimpleNamespace(
                name="Land cover", metadata={"nesting": "legend"}
            ),
            job=SimpleNamespace(task_name="Land", id="land"),
        )

        def job(name, result_type, coverage):
            result = SimpleNamespace(coverage=coverage)
            return SimpleNamespace(
                id=name,
                task_name=name,
                get_first_result_by_type=lambda kind: (
                    result if kind is result_type else None
                ),
            )

        jobs = [
            job("raster-cover", RasterResults, 0.99),
            job("raster-partial", RasterResults, 0.989),
            job("raster-unknown", RasterResults, None),
            job("vector-cover", VectorResults, 1.0),
            job("vector-partial", VectorResults, 0.5),
            job("vector-unknown", VectorResults, None),
        ]
        shown = []

        def inspect_picker(picker):
            tree = picker.findChild(QtWidgets.QTreeWidget)
            for index in range(tree.topLevelItemCount()):
                group = tree.topLevelItem(index)
                shown.append(
                    [group.child(i).text(0) for i in range(group.childCount())]
                )
            return QtWidgets.QDialog.Rejected

        with (
            patch("LDMP.areaofinterest.try_prepare_area_of_interest", return_value=aoi),
            patch("LDMP.data_io._get_usable_bands", return_value=[band]) as bands,
            patch(
                "LDMP.data_io._dataset_footprint_coverage",
                side_effect=lambda _aoi, result, _job: result.coverage,
            ),
            patch(
                "LDMP.ldn_planning_assets.vector_footprint_coverage",
                side_effect=lambda _aoi, result: result.coverage,
            ),
            patch.object(job_manager, "get_planning_input_jobs", return_value=jobs),
            patch.object(job_manager, "ensure_results_loaded", return_value=True),
            patch(
                "LDMP.ldn_planning_assets.input_display_name",
                side_effect=lambda j: j.task_name,
            ),
            patch.object(QtWidgets.QDialog, "exec", inspect_picker),
        ):
            self.assertIsNone(ldn_planning_assets.choose_value_source())
        bands.assert_called_once_with(band_name="any", aoi=aoi)
        # Imported inputs, then land cover (values per class), then other bands.
        self.assertEqual(shown, [["raster-cover", "vector-cover"], ["Land"], []])

    def test_vector_footprint_coverage_transforms_projected_extent(self):
        from LDMP.ldn_planning_assets import vector_footprint_coverage

        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "input.gpkg")
            source = ogr.GetDriverByName("GPKG").CreateDataSource(path)
            srs = osr.SpatialReference()
            srs.ImportFromEPSG(3857)
            layer = source.CreateLayer("input", srs, ogr.wkbPolygon)
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(
                ogr.CreateGeometryFromWkt(
                    "POLYGON ((0 0, 111319 0, 111319 111325, 0 111325, 0 0))"
                )
            )
            layer.CreateFeature(feature)
            feature = layer = source = None
            aoi = Mock()
            aoi.calc_frac_overlap.return_value = 0.99
            result = SimpleNamespace(uri=SimpleNamespace(uri=path))
            self.assertEqual(vector_footprint_coverage(aoi, result), 0.99)
            extent = aoi.calc_frac_overlap.call_args.args[0].boundingBox()
            self.assertAlmostEqual(extent.xMaximum(), 1, places=4)
            self.assertAlmostEqual(extent.yMaximum(), 1, places=4)

    def test_arr_description_labels_wrap_without_manual_breaks(self):
        parent = QtWidgets.QWidget()
        parent.cache_refresh_about_to_begin = Mock()
        parent.cache_refresh_finished = Mock()
        parent.refreshing_filesystem_cache = False
        dialog = DlgCalculateLDNPlanningARR(
            Mock(),
            KNOWN_SCRIPTS[DlgCalculateLDNPlanningARR.LOCAL_SCRIPT_NAME],
            parent,
        )
        try:
            descriptions = [
                label
                for label in dialog.findChildren(QtWidgets.QLabel)
                if label.text().startswith("Optional:")
            ]
            self.assertEqual(len(descriptions), 2)
            for description in descriptions:
                self.assertNotIn("\n", description.text())
                self.assertTrue(description.wordWrap())
            lpd_text = next(
                description.text()
                for description in descriptions
                if "Land Productivity Dynamics" in description.text()
            )
            self.assertIn("class 3", lpd_text)
            self.assertIn("at risk", lpd_text)
            risk_text = next(
                description.text()
                for description in descriptions
                if "risk threshold" in description.text()
            )
            self.assertIn("unclassified", risk_text)
            sidebar_text = " ".join(
                browser.toPlainText()
                for browser in dialog.findChildren(QtWidgets.QTextBrowser)
            )
            self.assertIn("default to Avoid", sidebar_text)
            self.assertIn("unclassified", sidebar_text)
        finally:
            dialog.close()
            parent.close()

    def test_arr_loss_probability_option_records_risk_band(self):
        parent = QtWidgets.QWidget()
        parent.cache_refresh_about_to_begin = Mock()
        parent.cache_refresh_finished = Mock()
        parent.refreshing_filesystem_cache = False
        dialog = DlgCalculateLDNPlanningARR(
            Mock(),
            KNOWN_SCRIPTS[DlgCalculateLDNPlanningARR.LOCAL_SCRIPT_NAME],
            parent,
        )
        selected = SimpleNamespace(
            path=Path("/input/status.tif"),
            band_index=1,
            band_info=SimpleNamespace(name=ld_config.SDG_BAND_NAME, metadata={}),
            job=SimpleNamespace(id="status-job"),
        )
        dialog.aoi = None
        dialog.combo_status.get_current_band = Mock(return_value=selected)
        dialog.chk_use_risk.setChecked(True)
        dialog._risk_path = "/input/risk.tif"
        dialog.spin_risk_band.setValue(2)
        dialog.chk_risk_probability.setChecked(True)
        try:
            with (
                patch("LDMP.calculate.DlgCalculateBase.btn_calculate", return_value=True),
                patch.object(job_manager, "submit_local_job_as_qgstask") as submit,
                patch.object(
                    QtWidgets.QMessageBox,
                    "question",
                    return_value=QtWidgets.QMessageBox.Yes,
                ),
            ):
                dialog.btn_calculate()
            params = submit.call_args.args[0]
            self.assertEqual(params["risk_layer_path"], "/input/risk.tif")
            self.assertEqual(params["risk_band_index"], 2)
            self.assertTrue(params["risk_probability_for_loss"])
        finally:
            dialog.close()
            parent.close()

    def test_planning_dialogs_record_encoding_from_selected_band(self):
        parent = QtWidgets.QWidget()
        parent.cache_refresh_about_to_begin = Mock()
        parent.cache_refresh_finished = Mock()
        parent.refreshing_filesystem_cache = False

        def band(name, index):
            return SimpleNamespace(
                path=Path("/input.tif"),
                band_index=index,
                band_info=SimpleNamespace(name=name, metadata={}),
                job=SimpleNamespace(id=f"source-{index}"),
            )

        indicator = band(ld_config.SDG_BAND_NAME, 2)
        status = band(ld_config.SDG_STATUS_BAND_NAME, 3)
        with (
            patch(
                "LDMP.calculate.download.get_admin_bounds", return_value={"country": {}}
            ),
            patch("LDMP.calculate.download.get_cities", return_value={"city": {}}),
            patch("LDMP.calculate.DlgCalculateBase.btn_calculate", return_value=True),
            patch.object(job_manager, "submit_local_job_as_qgstask") as submit,
            patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.Yes,
            ),
            patch.object(QtWidgets.QMessageBox, "critical") as critical,
        ):
            for dialog_type in (
                DlgCalculateLDNPlanningARR,
                DlgCalculateLDNPlanningHotspots,
            ):
                for selected, expected in ((indicator, "3class"), (status, "7class")):
                    dialog = dialog_type(
                        Mock(), KNOWN_SCRIPTS[dialog_type.LOCAL_SCRIPT_NAME], parent
                    )
                    dialog.aoi = None
                    dialog.combo_status.get_current_band = Mock(return_value=selected)
                    if dialog_type is DlgCalculateLDNPlanningHotspots:
                        dialog.rb_zones_grid.setChecked(True)
                    submit.reset_mock()
                    dialog.btn_calculate()
                    params = submit.call_args.args[0]
                    self.assertEqual(params["status_type"], expected)
                    self.assertEqual(params["status_band_index"], selected.band_index)
                    if dialog_type is DlgCalculateLDNPlanningARR:
                        self.assertEqual(params["status_job_id"], str(selected.job.id))
                    dialog.close()

            dialog = DlgCalculateLDNPlanningARR(
                Mock(),
                KNOWN_SCRIPTS[DlgCalculateLDNPlanningARR.LOCAL_SCRIPT_NAME],
                parent,
            )
            dialog.aoi = None
            dialog.combo_status.get_current_band = Mock(return_value=band("Unknown", 1))
            submit.reset_mock()
            dialog.btn_calculate()
            submit.assert_not_called()
            critical.assert_called_once()
            dialog.close()
        parent.close()

    def test_lazy_loaded_planning_results_appear_in_dropdown_lookups(self):
        from te_schemas.jobs import JobStatus
        from te_schemas.results import (
            URI,
            DataType,
            Raster,
            RasterFileType,
            RasterResults,
        )
        from te_schemas.results import Band as JobBand

        from LDMP.data_io import _get_usable_bands
        from LDMP.ldn_planning_assets import planning_raster_jobs

        band = JobBand(name="LDN Planning - Avoid/Reduce/Reverse", metadata={})
        uri = URI(uri=Path("/arr.tif"))
        result = RasterResults(
            name="ldn-planning-arr",
            uri=uri,
            rasters={
                DataType.INT16.value: Raster(
                    uri=uri,
                    bands=[band],
                    datatype=DataType.INT16,
                    filetype=RasterFileType.GEOTIFF,
                )
            },
        )
        job = SimpleNamespace(
            id="arr",
            status=JobStatus.GENERATED_LOCALLY,
            results=None,
            params={},
            start_date=dt.datetime.now(),
            _cached_band_names=(band.name,),
        )
        job.is_raster = lambda: job.results is not None
        job.get_first_result_by_type = lambda _type: job.results

        def load_results(item):
            item.results = result
            return True

        manager = SimpleNamespace(
            relevant_jobs=[job],
            ensure_results_loaded=load_results,
            ensure_params_loaded=lambda _job: True,
        )
        _get_usable_bands.cache_clear()
        try:
            with (
                patch("LDMP.ldn_planning_assets.job_manager", manager),
                patch("LDMP.data_io.job_manager", manager),
            ):
                self.assertEqual(planning_raster_jobs("ldn-planning-arr"), [job])
                # Like other dataset dropdowns, require 99% AOI coverage.
                aoi = Mock()
                for coverage, expected in ((0.995, [job]), (0.5, []), (None, [])):
                    with patch(
                        "LDMP.data_io._dataset_footprint_coverage",
                        return_value=coverage,
                    ):
                        self.assertEqual(
                            planning_raster_jobs("ldn-planning-arr", aoi=aoi),
                            expected,
                        )
                for coverage, expected_count in ((0.989, 0), (0.99, 1), (None, 0)):
                    _get_usable_bands.cache_clear()
                    with patch(
                        "LDMP.data_io._dataset_footprint_coverage",
                        return_value=coverage,
                    ):
                        self.assertEqual(
                            len(_get_usable_bands(band_name=band.name, aoi=aoi)),
                            expected_count,
                        )
                job.results = None
                bands = _get_usable_bands(band_name=band.name)
                self.assertEqual(len(bands), 1)
                self.assertEqual(bands[0].job.id, "arr")
        finally:
            _get_usable_bands.cache_clear()

    def test_local_task_preserves_parameters_recorded_during_execution(self):
        from te_schemas.jobs import JobStatus

        from LDMP.jobs.manager import LocalJobTask
        from LDMP.jobs.models import Job

        job = Job(
            id=uuid.uuid4(),
            params={"input": "original"},
            progress=0,
            start_date=dt.datetime.now(dt.UTC),
            status=JobStatus.RUNNING,
        )
        task = LocalJobTask("planning", job, None)
        task.job_copy.params["aoi_checksum"] = "recorded-area"
        task.results = None
        emitted = []
        task.processed_job.connect(emitted.append)
        task.finished(True)
        self.assertEqual(emitted[0].params["aoi_checksum"], "recorded-area")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "job.json"
            manager = Mock()
            manager.get_job_file_path.return_value = path
            manager._encoding = "utf-8"
            JobManager.write_job_metadata_file(manager, emitted[0])
            with path.open(encoding="utf-8") as source:
                self.assertEqual(
                    json.load(source)["params"]["aoi_checksum"], "recorded-area"
                )

    def test_completed_lazy_jobs_refresh_panel_and_restore_selection(self):
        from te_schemas.jobs import JobStatus
        from te_schemas.results import RasterResults

        from LDMP.ldn_planning_panel import PlanningPanel

        class JobSignals(QtCore.QObject):
            imported_job = QtCore.pyqtSignal(object)
            downloaded_job_results = QtCore.pyqtSignal(object)
            submitted_local_job = QtCore.pyqtSignal(object)
            processed_local_job = QtCore.pyqtSignal(object)
            failed_local_job = QtCore.pyqtSignal(object)
            deleted_job = QtCore.pyqtSignal(object)

            def __init__(self):
                super().__init__()
                self.relevant_jobs = []

            def ensure_results_loaded(self, job):
                job.results = job.saved_result
                return True

            def ensure_params_loaded(self, job):
                return True

        def make_job(identifier, result_name):
            job = SimpleNamespace(
                id=identifier,
                task_name=identifier,
                status=JobStatus.GENERATED_LOCALLY,
                results=None,
                params={"aoi_checksum": "area-a"},
                saved_result=RasterResults(name=result_name, rasters={}, uri=None),
            )
            job.get_first_result_by_type = lambda _type: job.results
            return job

        manager = JobSignals()
        area = {"name": "Region A", "sha256": "area-a"}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("LDMP.region_selector.download.get_admin_bounds", return_value={}),
            patch("LDMP.region_selector.get_admin_bbox", return_value=None),
            patch("LDMP.ldn_planning_panel.job_manager", manager),
            patch("LDMP.ldn_planning_assets.job_manager", manager),
            patch("LDMP.ldn_planning_panel.current_area", return_value=area),
            patch("LDMP.ldn_planning_panel.baseline_bands", return_value=[]),
        ):
            settings = QtCore.QSettings(
                str(Path(directory) / "settings.ini"), QtCore.QSettings.Format.IniFormat
            )
            panel = PlanningPanel(Mock(), settings=settings)
            panel.show()
            QtWidgets.QApplication.processEvents()
            panel._inputs()["selections"] = {
                "land_types": {"job_id": "land", "area_sha256": "area-a"}
            }
            panel.refresh()
            self.assertIn("Unavailable", panel.combos["land_types"].currentText())
            land = make_job("land", "ldn-planning-land-types")
            arr = make_job("arr", "ldn-planning-arr")
            for job in (land, arr):
                manager.relevant_jobs.append(job)
                manager.processed_local_job.emit(job)
                QtWidgets.QApplication.processEvents()
                QtWidgets.QApplication.processEvents()
            self.assertEqual(panel.combos["land_types"].currentText(), "land")
            arr_index = panel.combos["arr"].findData("arr")
            self.assertGreater(arr_index, 0)
            panel.combos["arr"].setCurrentIndex(arr_index)
            for key in ("arr", "land_types"):
                with self.subTest(key=key):
                    self.assertEqual(
                        panel.status_icons[key].property("lineage_state"), "match"
                    )
                    self.assertTrue(panel.status_labels[key].isHidden())
                    self.assertTrue(panel.status_icons[key].isHidden())

            land.params.clear()
            panel.refresh()
            self.assertIn(
                "analysis area was not recorded",
                panel.status_labels["land_types"].text(),
            )
            self.assertFalse(panel.status_labels["land_types"].isHidden())
            self.assertFalse(panel.status_icons["land_types"].isHidden())
            panel.dispose()
            panel.close()

    def test_planning_workflow_dialogs_initialize_with_registered_scripts(self):
        parent = QtWidgets.QWidget()
        parent.cache_refresh_about_to_begin = Mock()
        parent.cache_refresh_finished = Mock()
        parent.refreshing_filesystem_cache = False
        with (
            patch(
                "LDMP.calculate.download.get_admin_bounds", return_value={"country": {}}
            ),
            patch("LDMP.calculate.download.get_cities", return_value={"city": {}}),
        ):
            for dialog_type in (
                DlgCalculateLDNPlanningARR,
                DlgCalculateLDNPlanningHotspots,
                DlgCalculateLDNPlanningLandTypes,
                DlgCalculateCounterbalancing,
            ):
                dialog = dialog_type(
                    Mock(), KNOWN_SCRIPTS[dialog_type.LOCAL_SCRIPT_NAME], parent
                )
                self.assertTrue(
                    dialog.button_box.button(QtWidgets.QDialogButtonBox.Ok).isEnabled()
                )
                help_browser = dialog.splitter.widget(1)
                self.assertIsInstance(help_browser, QtWidgets.QTextBrowser)
                self.assertTrue(help_browser.toPlainText().strip())
                self.assertIn("ldnplanning.html", help_browser.toHtml())
                self.assertTrue(help_browser.openExternalLinks())
                self.assertFalse(
                    any(
                        "notes" in label.text().lower()
                        for label in dialog.findChildren(QtWidgets.QLabel)
                    )
                )
                dialog.close()
        parent.close()


class PlanningInputTests(unittest.TestCase):
    """Managed LDN planning inputs."""

    def _patched_settings(self, directory):
        from LDMP import conf

        def get_value(setting, *args, **kwargs):
            if setting == conf.Setting.BASE_DIR:
                return str(directory)
            return "test"

        return patch.object(conf.settings_manager, "get_value", side_effect=get_value)

    def test_reassigning_missing_datasets_matches_bands_and_moves_scopes(self):
        from LDMP import ldn_planning_assets as assets

        setup = {
            "scope_land_cover": {
                "job_id": "old",
                "band_index": 32,
                "band_name": "Land cover",
                "band_metadata": {"year": 2022},
            },
            "value_layers": [
                {
                    "id": "soc",
                    "name": "SOC",
                    "job_id": "old",
                    "band_index": 36,
                    "band_name": "Soil organic carbon",
                    "band_metadata": {"year": 2022},
                    "checksum": "stale",
                },
                {"id": "regions", "job_id": "old", "field": "name"},
            ],
            "interventions": [
                {
                    "name": "Protect",
                    "land_cover_layer_id": "old:32",
                    "land_cover_classes": [1, 9],
                },
                {
                    "name": "Restore",
                    "land_cover_layer_id": "old:32",
                    "land_cover_classes": [9],
                },
            ],
            "goals": [{"id": "soc-goal", "value_layer_id": "soc"}],
        }
        with patch.object(assets, "find_value_layer_job", return_value=None):
            references = assets.missing_dataset_references(setup, [])
        self.assertEqual(
            [(ref["kind"], ref["id"]) for ref in references],
            [("land_cover", None), ("value_layer", "soc")],
        )
        bands = [
            {
                "job_id": "new",
                "band_index": index,
                "band_name": name,
                "band_metadata": {"year": year},
                "path": "/new.vrt",
                "land_cover": name == "Land cover",
            }
            for index, name, year in (
                (40, "Land cover", 2015),
                (45, "Land cover", 2022),
                (48, "Soil organic carbon", 2015),
                (49, "Soil organic carbon", 2022),
                (50, "Population", 2022),
            )
        ]
        matches = [assets.best_band_match(ref, bands) for ref in references]
        self.assertEqual(
            [(m[0]["band_index"], m[1]) for m in matches], [(45, []), (49, [])]
        )
        cover = dict(matches[0][0], class_legend={1: "Tree-covered"})
        updated, dropped = assets.reassign_dataset_references(
            setup, [(references[0], cover), (references[1], matches[1][0])]
        )
        self.assertEqual(
            updated["scope_land_cover"]["class_legend"], {"1": "Tree-covered"}
        )
        self.assertEqual(
            [
                (i["land_cover_layer_id"], i["land_cover_classes"])
                for i in updated["interventions"]
            ],
            [("new:45", [1]), (None, [])],
        )
        self.assertEqual(dropped, [("Protect", [9]), ("Restore", [9])])
        soc = updated["value_layers"][0]
        self.assertEqual(
            (soc["id"], soc["job_id"], soc["band_index"], soc["path"]),
            ("soc", "new", 49, "/new.vrt"),
        )
        self.assertNotIn("checksum", soc)
        self.assertEqual(updated["goals"], setup["goals"])
        self.assertEqual(setup["value_layers"][0]["checksum"], "stale")

    def test_empty_params_are_available_for_fresh_and_cached_datasets(self):
        from LDMP import ldn_planning_assets
        from LDMP.jobs.cache import JobCache

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "land-cover.tif"
            make_raster(source, [[10, 30]])
            with self._patched_settings(directory / "base"):
                job = job_manager.register_planning_input_job(
                    source_path=str(source),
                    task_name="Imported land cover",
                    task_notes="",
                    input_kind="raster",
                )
                # Imported land-cover datasets can legitimately have no params.
                job.params = {}
                self.assertEqual(ldn_planning_assets.input_params(job), {})
                self.assertEqual(ldn_planning_assets.input_kind(job), "raster")

                path = job_manager.get_job_file_path(job)
                cache = JobCache(directory / "base")
                self.assertTrue(cache.cache_job(path, 123, job))
                with patch.object(job_manager, "_job_cache", cache):
                    cached = cache.get_cached_job(path, 123, load_params=False)
                    self.assertEqual(ldn_planning_assets.input_params(cached), {})

                    missing = cache.get_cached_job(path, 123, load_params=False)
                    missing._cache_path = str(directory / "not-cached.json")
                    with self.assertRaisesRegex(ValueError, "metadata is unavailable"):
                        ldn_planning_assets.input_params(missing)
                cache.close()

    def test_raster_input_preserves_values_and_resolves_as_value_layer(self):
        from te_algorithms.gdal.util import dataset_checksums

        from LDMP import ldn_planning_assets

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "capital.tif"
            make_raster(source, [[0.25, 0.75, -32768]])
            with self._patched_settings(directory / "base"):
                job = job_manager.register_planning_input_job(
                    source_path=str(source),
                    task_name="Soil capital",
                    task_notes="",
                    provenance={
                        "source": "Inventory",
                        "date": "2025",
                        "units": "index",
                        "license": "CC BY",
                    },
                    input_kind="raster",
                )
                managed = ldn_planning_assets.input_path(job)
                dataset = gdal.Open(managed)
                band = dataset.GetRasterBand(1)
                self.assertEqual(gdal.GetDataTypeName(band.DataType), "Float32")
                self.assertEqual(band.GetNoDataValue(), -32768)
                self.assertEqual(band.ReadAsArray().tolist(), [[0.25, 0.75, -32768.0]])
                del dataset
                self.assertEqual(job.params["provenance"]["units"], "index")
                self.assertTrue(job.params["checksums"])

                layer = {
                    "id": "capital",
                    "name": "Soil capital",
                    "job_id": str(job.id),
                    "path": "/moved/elsewhere.tif",
                    "checksum": ldn_planning_assets.source_checksums(job),
                }
                with patch("LDMP.ldn_planning_assets._find_job", return_value=job):
                    # Managed inputs resolve through the job store.
                    resolved = ldn_planning_assets.resolve_value_layer(
                        layer, verify=True
                    )
                    self.assertEqual(resolved["path"], managed)
                    changed = dict(layer, checksum={"x": "different"})
                    with self.assertRaisesRegex(ValueError, "changed"):
                        ldn_planning_assets.resolve_value_layer(changed, verify=True)

            # Values from a file must still be present and unchanged.
            loose = {"id": "file", "name": "File", "path": str(source)}
            loose["checksum"] = dataset_checksums(str(source))
            resolved = ldn_planning_assets.resolve_value_layer(loose, verify=True)
            self.assertEqual(resolved["path"], str(source))
            with self.assertRaisesRegex(ValueError, "missing"):
                ldn_planning_assets.resolve_value_layer(
                    dict(loose, path=str(directory / "gone.tif"))
                )

    def test_vector_input_materializes_selected_sublayer(self):
        from LDMP import ldn_planning_assets

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "inputs.gpkg"
            srs = osr.SpatialReference()
            srs.ImportFromEPSG(4326)
            datasource = ogr.GetDriverByName("GPKG").CreateDataSource(str(source))
            for name, value in (("first", 1.0), ("habitat", 0.9)):
                layer = datasource.CreateLayer(name, srs=srs, geom_type=ogr.wkbPolygon)
                layer.CreateField(ogr.FieldDefn("value", ogr.OFTReal))
                feature = ogr.Feature(layer.GetLayerDefn())
                feature.SetGeometry(
                    ogr.CreateGeometryFromWkt("POLYGON((0 0,0 1,1 1,1 0,0 0))")
                )
                feature.SetField("value", value)
                layer.CreateFeature(feature)
            datasource.FlushCache()
            del datasource

            with self._patched_settings(directory / "base"):
                with self.assertRaisesRegex(ValueError, "Select which layer"):
                    job_manager.register_planning_input_job(
                        source_path=str(source),
                        task_name="Habitat",
                        task_notes="",
                        provenance={
                            "source": "Survey",
                            "date": "2024",
                            "units": "fraction",
                            "license": "CC BY",
                        },
                        input_kind="vector",
                    )
                job = job_manager.register_planning_input_job(
                    source_path=str(source),
                    task_name="Habitat",
                    task_notes="",
                    provenance={
                        "source": "Survey",
                        "date": "2024",
                        "units": "fraction",
                        "license": "CC BY",
                    },
                    input_kind="vector",
                    vector_layer_name="habitat",
                )
                managed = ldn_planning_assets.input_path(job)
                materialized = ogr.Open(managed, 0)
                self.assertEqual(materialized.GetLayerCount(), 1)
                self.assertEqual(materialized.GetLayer(0).GetName(), "habitat")
                value = materialized.GetLayer(0).GetNextFeature().GetField("value")
                self.assertEqual(value, 0.9)
                del materialized
                self.assertEqual(
                    [f["name"] for f in job.params["numeric_fields"]], ["value"]
                )

    def test_registration_metadata_is_optional_with_explicit_defaults(self):

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "capital.tif"
            make_raster(source, [[1.0, 2.0]])
            with self._patched_settings(directory / "base"):
                job = job_manager.register_planning_input_job(
                    source_path=str(source),
                    task_name="No metadata",
                    task_notes="",
                    input_kind="raster",
                )
                # Metadata is stored like the other import tools (.qmd sidecar).
                qmd = job_manager.get_job_file_path(job).with_suffix(".qmd")
                self.assertTrue(qmd.is_file())
                self.assertEqual(job.params["provenance"]["license"], "")
                self.assertEqual(job.params["provenance"]["source"], "")


class PlanningPanelTests(unittest.TestCase):
    """Workspace panel, dataset actions, previews and multi-raster loading."""

    @staticmethod
    def _make_multiband(path, bands, gdal_type=gdal.GDT_Float32):
        driver = gdal.GetDriverByName("GTiff")
        rows, cols = np.array(bands[0]).shape
        dataset = driver.Create(str(path), cols, rows, len(bands), gdal_type)
        dataset.SetGeoTransform((0, 0.01, 0, 1, 0, -0.01))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(4326)
        dataset.SetProjection(srs.ExportToWkt())
        for index, values in enumerate(bands, start=1):
            band = dataset.GetRasterBand(index)
            band.SetNoDataValue(-32768)
            band.WriteArray(np.array(values, dtype=np.float32))
        del dataset

    def test_display_selected_job_results_loads_band_from_owning_raster(self):
        from te_schemas.results import (
            URI,
            DataType,
            Raster,
            RasterFileType,
            RasterResults,
        )
        from te_schemas.results import Band as JobBand

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            score_path = directory / "score.tif"
            coverage_path = directory / "coverage.tif"
            self._make_multiband(score_path, [[[0.5]], [[0.6]], [[0.7]]])
            self._make_multiband(coverage_path, [[[1]], [[1]], [[1]]], gdal.GDT_Byte)
            result = RasterResults(
                name="ldn-planning-plan",
                uri=URI(uri=score_path),
                rasters={
                    "Float32": Raster(
                        uri=URI(uri=score_path),
                        bands=[
                            JobBand(name=f"score {key}", metadata={})
                            for key in ("avoid", "reduce", "reverse")
                        ],
                        datatype=DataType.FLOAT32,
                        filetype=RasterFileType.GEOTIFF,
                    ),
                    "Byte": Raster(
                        uri=URI(uri=coverage_path),
                        bands=[
                            JobBand(
                                name=f"coverage {key}",
                                metadata={},
                                add_to_map=False,
                            )
                            for key in ("avoid", "reduce", "reverse")
                        ],
                        datatype=DataType.BYTE,
                        filetype=RasterFileType.GEOTIFF,
                    ),
                },
            )
            job = SimpleNamespace(
                id="job", get_first_result_by_type=lambda _type: result
            )
            with patch("LDMP.jobs.manager.layers.add_layer") as add_layer:
                job_manager.display_selected_job_results(job, [2, 4])
            calls = [(call.args[0], call.args[1]) for call in add_layer.call_args_list]
            # Global band 2 -> score raster band 2; global band 4 -> coverage band 1.
            self.assertEqual(calls, [(str(score_path), 2), (str(coverage_path), 1)])

    def test_other_discrete_style_retains_configured_nodata_color(self):
        from te_schemas.results import Band as JobBand

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.tif"
            self._make_multiband(path, [[[20, -32768, -1, 0]]])
            band = JobBand(
                name="LDN Planning - Scenario P(restoration)",
                no_data_value=-32768,
                metadata={},
            )
            layer = QgsRasterLayer(str(path), "scenario")
            self.assertTrue(
                layers.style_layer(
                    str(path),
                    layer,
                    1,
                    layers.styles[band.name],
                    JobBand.Schema().dump(band),
                    in_process_alg=True,
                )
            )
            block = layer.renderer().block(1, layer.extent(), 4, 1)
            self.assertEqual(QColor.fromRgba(block.color(0, 0)).name(), "#c7e9c0")
            nodata = QColor.fromRgba(block.color(0, 1))
            self.assertEqual((nodata.name(), nodata.alpha()), ("#000000", 255))
            # Other ARR classes render as "not eligible", distinct from no data.
            self.assertEqual(QColor.fromRgba(block.color(0, 2)).name(), "#bdbdbd")
            self.assertEqual(QColor.fromRgba(block.color(0, 3)).name(), "#edf8e9")
            labels = [
                item.label
                for item in layer.renderer()
                .shader()
                .rasterShaderFunction()
                .colorRampItemList()
            ]
            self.assertIn("Not eligible (other ARR class)", labels)

    def test_default_and_dataset_loaders_render_scenario_from_owning_raster(self):
        from te_schemas.results import (
            URI,
            DataType,
            Raster,
            RasterFileType,
            RasterResults,
        )
        from te_schemas.results import Band as JobBand

        from LDMP.jobs.mvc import DatasetEditorWidget

        with tempfile.TemporaryDirectory() as directory:
            allocation_path = Path(directory) / "allocation.tif"
            scenario_path = Path(directory) / "scenario.tif"
            self._make_multiband(
                allocation_path,
                [
                    [[3, 0, 2, 0, 1, 0]],
                    [[1, 0, 2, 0, 3, 0]],
                    [[100, 0, 100, 0, 100, 0]],
                ],
                gdal.GDT_Int32,
            )
            self._make_multiband(
                scenario_path,
                [
                    [[60, 0, -32768, -32768, -32768, -32768]],
                    [[-32768, -32768, 40, 0, -32768, -32768]],
                    [[-32768, -32768, -32768, -32768, 80, 0]],
                ],
                gdal.GDT_Int16,
            )
            result = RasterResults(
                name="ldn-planning-plan",
                uri=URI(uri=allocation_path),
                rasters={
                    "Int32": Raster(
                        uri=URI(uri=allocation_path),
                        bands=[
                            JobBand(name=name, metadata={})
                            for name in (
                                "LDN Plan - Allocated ARR class",
                                "LDN Plan - Intervention ID",
                                "LDN Plan - Planning unit treated share (%)",
                            )
                        ],
                        datatype=DataType.INT32,
                        filetype=RasterFileType.GEOTIFF,
                    ),
                    "Int16": Raster(
                        uri=URI(uri=scenario_path),
                        bands=[
                            JobBand(
                                name=f"LDN Plan - Scenario P({outcome})",
                                metadata={},
                                add_to_map=outcome != "avoidance",
                            )
                            for outcome in ("restoration", "reduction", "avoidance")
                        ],
                        datatype=DataType.INT16,
                        filetype=RasterFileType.GEOTIFF,
                    ),
                },
            )
            job = SimpleNamespace(
                id="job",
                results=result,
                _get_results_list=lambda: [result],
            )
            widget = SimpleNamespace(job=job, _is_error_recode_job=lambda: False)
            for name, loader in (
                ("automatic", lambda: job_manager.display_default_job_results(job)),
                ("dataset", lambda: DatasetEditorWidget.load_rasters_layers(widget)),
            ):
                with (
                    self.subTest(loader=name),
                    patch.object(
                        job_manager, "ensure_results_loaded", return_value=True
                    ),
                    patch("LDMP.jobs.manager.layers.add_layer") as add_layer,
                ):
                    loader()
                    calls = add_layer.call_args_list
                    self.assertEqual(
                        [(call.args[0], call.args[1]) for call in calls],
                        [(str(allocation_path), index) for index in (1, 2, 3)]
                        + [(str(scenario_path), index) for index in (1, 2)],
                    )
                    path, index, info = calls[3].args
                    layer = QgsRasterLayer(path, "reverse")
                    self.assertTrue(
                        layers.style_layer(
                            path,
                            layer,
                            index,
                            layers.styles[info["name"]],
                            info,
                            in_process_alg=True,
                        )
                    )
                    block = layer.renderer().block(1, layer.extent(), 6, 1)
                    self.assertEqual(
                        QColor.fromRgba(block.color(0, 0)).name(), "#74c476"
                    )
                    self.assertEqual(
                        layers.get_band_title(info),
                        "LDN Plan - Scenario P(reverse) (%)",
                    )
                    del block, layer

    def test_ldn_plan_result_bands_have_styles_and_intervention_legend(self):
        from te_schemas.results import Band as JobBand

        bands = [
            JobBand(name="LDN Plan - Allocated ARR class", metadata={}),
            JobBand(
                name="LDN Plan - Intervention ID",
                metadata={
                    "interventions": {"agroforestry": 1, "grazing": 2},
                    "intervention_labels": {"1": "Agroforestry"},
                },
            ),
            JobBand(name="LDN Plan - Planning unit treated share (%)", metadata={}),
            JobBand(name="LDN Plan - Scenario P(restoration)", metadata={}),
            JobBand(name="LDN Plan - Scenario P(reduction)", metadata={}),
            JobBand(name="LDN Plan - Scenario P(avoidance)", metadata={}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.tif"
            self._make_multiband(path, [[[2, 0, -32768]]], gdal.GDT_Int32)
            layer = QgsRasterLayer(str(path), "plan")
            for band in bands:
                band_info = JobBand.Schema().dump(band)
                self.assertIn(band.name, layers.styles)
                self.assertTrue(
                    layers.style_layer(
                        str(path),
                        layer,
                        1,
                        layers.styles[band.name],
                        band_info,
                        in_process_alg=True,
                    ),
                    band.name,
                )
                if band.name == "LDN Plan - Intervention ID":
                    shader = layer.renderer().shader().rasterShaderFunction()
                    legend = {
                        int(item.value): item.label
                        for item in shader.colorRampItemList()
                    }
                    self.assertEqual(
                        legend, {0: "Untreated", 1: "Agroforestry", 2: "grazing"}
                    )
                    self.assertEqual(
                        layers.get_band_title(band_info), "LDN Plan - Intervention"
                    )

    def test_planning_actions_hide_panel_reports_but_keep_independent_reports(self):
        from te_schemas.jobs import JobStatus

        from LDMP.ldn_planning_actions import (
            DlgPlanningSummary,
            attach_planning_actions,
        )

        report = {
            "summary": {"classes": {"avoid": {"area_km2": 10.0}}},
            "parameters": {"task_name": "Plan"},
        }
        job = SimpleNamespace(
            id="plan-job",
            task_name="Plan",
            status=JobStatus.GENERATED_LOCALLY,
            script=SimpleNamespace(name="ldn-planning-plan", id="x"),
            results=SimpleNamespace(data={"report": report}),
        )
        button = QtWidgets.QPushButton()
        self.assertTrue(attach_planning_actions(button, job, Mock()))
        titles = [action.text() for action in button.menu().actions()]
        self.assertNotIn("View planning summary...", titles)
        self.assertNotIn("Open Excel report", titles)
        self.assertIn("Open report folder", titles)
        self.assertTrue(button.isEnabled())

        unrelated = SimpleNamespace(script=SimpleNamespace(name="productivity", id="y"))
        other_button = QtWidgets.QPushButton()
        self.assertFalse(attach_planning_actions(other_button, unrelated, Mock()))
        self.assertIsNone(other_button.menu())

        with patch(
            "LDMP.ldn_planning_actions.job_manager.ensure_results_loaded",
            return_value=True,
        ):
            independent_job = SimpleNamespace(
                id="hotspot-job",
                task_name="Hotspots",
                status=JobStatus.GENERATED_LOCALLY,
                script=SimpleNamespace(name="ldn-planning-hotspots", id="x"),
                results=SimpleNamespace(data={"report": report}),
            )
            hotspot_button = QtWidgets.QPushButton()
            self.assertTrue(
                attach_planning_actions(hotspot_button, independent_job, Mock())
            )
            hotspot_titles = [
                action.text() for action in hotspot_button.menu().actions()
            ]
            self.assertIn("View planning summary...", hotspot_titles)
            self.assertIn("Open Excel report", hotspot_titles)
            dialog = DlgPlanningSummary(independent_job)
        texts = [
            dialog.tree.topLevelItem(i).text(0)
            for i in range(dialog.tree.topLevelItemCount())
        ]
        self.assertIn("summary", texts)
        dialog.close()

    def test_planning_panel_refreshes_after_import_and_download(self):
        from te_schemas.jobs import JobStatus

        from LDMP.ldn_planning_panel import PlanningPanel

        class JobSignals(QtCore.QObject):
            imported_job = QtCore.pyqtSignal(object)
            downloaded_job_results = QtCore.pyqtSignal(object)
            submitted_local_job = QtCore.pyqtSignal(object)
            processed_local_job = QtCore.pyqtSignal(object)
            failed_local_job = QtCore.pyqtSignal(object)
            deleted_job = QtCore.pyqtSignal(object)

            def ensure_params_loaded(self, _job):
                return True

        signals = JobSignals()
        area = {"name": "Region A", "sha256": "area-a"}
        baselines = [
            SimpleNamespace(
                job=SimpleNamespace(id="baseline-1"),
                band_index=1,
                get_name_info=lambda: "Original baseline",
                band_info=SimpleNamespace(name=ld_config.SDG_BAND_NAME),
            )
        ]
        jobs = [
            SimpleNamespace(
                id="arr-1",
                task_name="Original ARR",
                status=JobStatus.GENERATED_LOCALLY,
                params={"aoi_checksum": "area-a"},
            )
        ]
        signals.relevant_jobs = jobs

        @functools.lru_cache(maxsize=1)
        def cached_baselines():
            return list(baselines)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("LDMP.region_selector.download.get_admin_bounds", return_value={}),
            patch("LDMP.region_selector.get_admin_bbox", return_value=None),
            patch("LDMP.ldn_planning_panel.job_manager", signals),
            patch("LDMP.ldn_planning_panel.current_area", return_value=area),
            patch("LDMP.ldn_planning_panel.baseline_bands", cached_baselines),
            patch(
                "LDMP.ldn_planning_assets.planning_raster_jobs",
                side_effect=lambda name, **_kwargs: (
                    jobs if name == "ldn-planning-arr" else []
                ),
            ),
        ):
            settings = QtCore.QSettings(
                str(Path(directory) / "settings.ini"), QtCore.QSettings.Format.IniFormat
            )
            panel = PlanningPanel(Mock(), settings=settings)
            panel.show()
            QtWidgets.QApplication.processEvents()
            panel.refresh()
            panel.baseline_combo.setCurrentIndex(
                panel.baseline_combo.findData("baseline-1:1")
            )
            panel.combos["arr"].setCurrentIndex(panel.combos["arr"].findData("arr-1"))
            # Cache invalidation can be connected after the panel.
            for signal in (signals.imported_job, signals.downloaded_job_results):
                signal.connect(lambda _job: cached_baselines.cache_clear())

            for suffix, signal in (
                ("imported", signals.imported_job),
                ("downloaded", signals.downloaded_job_results),
            ):
                baseline = SimpleNamespace(
                    job=SimpleNamespace(id=f"baseline-{suffix}"),
                    band_index=1,
                    get_name_info=lambda: "New baseline",
                    band_info=SimpleNamespace(name=ld_config.SDG_BAND_NAME),
                )
                baselines.append(baseline)
                job = SimpleNamespace(
                    id=f"arr-{suffix}",
                    task_name="New ARR",
                    status=JobStatus.DOWNLOADED,
                    params={"aoi_checksum": "area-a"},
                )
                jobs.append(job)
                signal.emit(job)
                QtWidgets.QApplication.processEvents()
                QtWidgets.QApplication.processEvents()
                self.assertGreaterEqual(
                    panel.baseline_combo.findData(f"baseline-{suffix}:1"), 0
                )
                self.assertGreaterEqual(panel.combos["arr"].findData(job.id), 0)
                self.assertEqual(panel.baseline_combo.currentData(), "baseline-1:1")
                self.assertEqual(panel.combos["arr"].currentData(), "arr-1")

            jobs.append(
                SimpleNamespace(
                    id="pending", task_name="Pending", status=JobStatus.DOWNLOADED
                )
            )
            signals.downloaded_job_results.emit(jobs[-1])
            panel.dispose()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(panel.combos["arr"].findData("pending"), -1)
            jobs.append(
                SimpleNamespace(
                    id="after-dispose", task_name="Later", status=JobStatus.DOWNLOADED
                )
            )
            signals.downloaded_job_results.emit(jobs[-1])
            QtWidgets.QApplication.processEvents()
            self.assertEqual(panel.combos["arr"].findData("after-dispose"), -1)
            panel.close()

    def test_unavailable_preselected_band_does_not_select_another(self):
        from LDMP.data_io import WidgetDataIOSelectTELayerExisting
        from LDMP.ldn_planning_actions import select_job_band

        widget = WidgetDataIOSelectTELayerExisting()
        widget.layer_list = [SimpleNamespace(job=SimpleNamespace(id="other"))]
        widget.comboBox_layers.addItem("other")
        with patch.object(QtWidgets.QMessageBox, "warning"):
            select_job_band(widget, "missing", widget, "ARR")
        self.assertEqual(widget.comboBox_layers.currentIndex(), -1)
        self.assertIsNone(widget.get_current_band())

    def test_invalid_setup_storage_is_not_replaced(self):
        from LDMP.ldn_planning_panel import SETTINGS_KEY, load_setups

        with tempfile.TemporaryDirectory() as directory:
            settings = QtCore.QSettings(
                str(Path(directory) / "settings.ini"), QtCore.QSettings.Format.IniFormat
            )
            settings.setValue(SETTINGS_KEY, "{broken")
            with self.assertRaises(ValueError):
                load_setups(settings)
            self.assertEqual(settings.value(SETTINGS_KEY), "{broken")

    def test_setup_storage_round_trip_and_invalid_context(self):
        from LDMP.ldn_planning_panel import (
            SETTINGS_KEY,
            load_setups,
            new_setup,
            save_setups,
        )

        with tempfile.TemporaryDirectory() as directory:
            settings = QtCore.QSettings(
                str(Path(directory) / "settings.ini"), QtCore.QSettings.Format.IniFormat
            )
            selections = {
                "baseline": {
                    "job_id": "baseline",
                    "band_index": 3,
                    "area_sha256": "area",
                },
            }
            setup = new_setup({"name": "Area", "sha256": "area"})
            setup["inputs"]["selections"] = selections
            data = {
                "version": 1,
                "current": setup["id"],
                "setups": [setup],
                "selected_run_id": None,
            }
            save_setups(settings, data)
            self.assertEqual(load_setups(settings), data)
            for invalid in (None, {"breakdown": "unknown"}):
                corrupted = copy.deepcopy(data)
                corrupted["setups"][0]["inputs"]["context"] = invalid
                settings.setValue(SETTINGS_KEY, json.dumps(corrupted))
                raw = settings.value(SETTINGS_KEY)
                with self.assertRaises(ValueError):
                    load_setups(settings)
                self.assertEqual(settings.value(SETTINGS_KEY), raw)

    def test_planning_tab_order_navigation_and_disposal(self):
        from LDMP import ldn_planning_panel
        from LDMP.main_widget import MainWidget

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("LDMP.region_selector.download.get_admin_bounds", return_value={}),
            patch("LDMP.region_selector.get_admin_bbox", return_value=None),
            patch("LDMP.ldn_planning_panel.baseline_bands", return_value=[]),
            patch("LDMP.ldn_planning_assets.planning_raster_jobs", return_value=[]),
        ):
            settings = QtCore.QSettings(
                str(Path(directory) / "settings.ini"), QtCore.QSettings.Format.IniFormat
            )
            dock = MainWidget.__new__(MainWidget)
            QtWidgets.QDockWidget.__init__(dock)
            dock.setupUi(dock)
            dock.iface = Mock()
            panel_type = ldn_planning_panel.PlanningPanel
            with patch.object(
                ldn_planning_panel,
                "PlanningPanel",
                side_effect=lambda main, parent: panel_type(main, parent, settings),
            ):
                dock.setup_planning_tab()
                panel = ldn_planning_panel.open_panel(dock)
                self.assertNotIsInstance(panel, QtWidgets.QDockWidget)
                self.assertEqual(
                    [dock.tabWidget.tabText(i) for i in range(dock.tabWidget.count())],
                    ["Algorithms", "Datasets", "LDN Planning", "News"],
                )
                self.assertIs(dock.tabWidget.currentWidget(), panel)
                dock.tabWidget.setCurrentIndex(1)
                self.assertIs(ldn_planning_panel.open_panel(dock), panel)
                dock._update_news_tab_style(True)
                self.assertIn("News", dock.tabWidget.tabText(3))
                self.assertEqual(dock.tabWidget.tabText(2), "LDN Planning")
                panel.dispose()
                panel.dispose()
                self.assertTrue(panel._disposed)
                dock.deleteLater()

    def test_histogram_text(self):
        from LDMP.ldn_planning_assets import histogram_text

        bars = histogram_text(np.array([0.1, 0.2, 1.0]))
        self.assertTrue(bars.startswith("0.1 |"))
        self.assertTrue(bars.endswith("| 1"))
