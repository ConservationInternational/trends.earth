"""Integration tests for the embedded LDN Planning tab.

Every planning step is run from the panel through the real calculation dialogs,
the job manager's local task path, the on-disk job store and the panel's signal
handlers. Only network lookups and modal ``exec()``/``open()`` calls are replaced:
dialogs are shown and submitted with their OK/Save button; scenarios run from the tab.
"""

import contextlib
import copy
import json
import sys
import unittest
import uuid
from pathlib import Path
from traceback import format_exception
from unittest.mock import Mock, patch

import numpy as np
from e2e.harness import MainDockStub, isolated_plugin_state
from osgeo import gdal, osr
from qgis.PyQt import QtCore, QtWidgets
from te_algorithms.gdal.land_deg import config as ld_config
from te_algorithms.gdal.land_deg.ldn_planning_inputs import area_checksum
from te_schemas import jobs as te_jobs
from te_schemas.results import (
    URI,
    DataType,
    Raster,
    RasterFileType,
    RasterResults,
)
from te_schemas.results import Band as JobBand

from LDMP import conf, data_io
from LDMP.calculate import DlgCalculateBase
from LDMP.jobs.manager import job_manager
from LDMP.jobs.models import Job
from LDMP.ldn_planning_actions import (
    select_job_band,
)
from LDMP.ldn_planning_assets import DlgResolveDatasets
from LDMP.ldn_planning_panel import PlanningPanel

SIZE = 10
PIXEL = 0.01
ORIGIN = (0.0, 1.0)
CLASSES = ("avoid", "reduce", "reverse")
PANEL_KEYS = ("arr", "land_types", "scenario")
ALL_MATCH = dict.fromkeys(PANEL_KEYS, "match")
AOI_SETTINGS = (
    conf.Setting.AREA_FROM_OPTION,
    conf.Setting.AREA_NAME,
    conf.Setting.BUFFER_CHECKED,
    conf.Setting.BUFFER_SIZE,
    conf.Setting.COUNTRY_ID,
    conf.Setting.VECTOR_FILE_PATH,
)


def submit_plan_row(editor, kind, configure, identifier=None):
    from LDMP.ldn_plan_editor import PlanRowDialog

    def execute(dialog):
        dialog.show()
        configure(dialog)
        dialog.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save).click()
        if dialog.result() != QtWidgets.QDialog.DialogCode.Accepted:
            raise AssertionError(dialog.error.text())
        return dialog.result()

    with patch.object(PlanRowDialog, "open", new=execute):
        editor._edit_row(kind, identifier)


def write_raster(path, bands, gdal_type=gdal.GDT_Float32, nodata=-32768):
    bands = [np.asarray(values) for values in bands]
    rows, cols = bands[0].shape
    dataset = gdal.GetDriverByName("GTiff").Create(
        str(path), cols, rows, len(bands), gdal_type
    )
    dataset.SetGeoTransform((ORIGIN[0], PIXEL, 0, ORIGIN[1], 0, -PIXEL))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    dataset.SetProjection(srs.ExportToWkt())
    for index, values in enumerate(bands, start=1):
        band = dataset.GetRasterBand(index)
        band.SetNoDataValue(nodata)
        band.WriteArray(values)
    dataset = None
    return Path(path)


def write_aoi(path, west, south, east, north):
    geometry = {
        "type": "Polygon",
        "coordinates": [
            [[west, south], [east, south], [east, north], [west, north], [west, south]]
        ],
    }
    Path(path).write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "properties": {}, "geometry": geometry}
                ],
            }
        )
    )
    return Path(path)


def sdg_job(path, task_name, year_initial, year_final):
    """A downloaded SDG 15.3.1 indicator dataset as the panel would discover it."""
    band = JobBand(
        name=ld_config.SDG_BAND_NAME,
        no_data_value=-32768.0,
        metadata={"year_initial": year_initial, "year_final": year_final},
    )
    uri = URI(uri=path)
    extent = (
        ORIGIN[0],
        ORIGIN[1] - SIZE * PIXEL,
        ORIGIN[0] + SIZE * PIXEL,
        ORIGIN[1],
    )
    return Job(
        id=uuid.uuid4(),
        params={},
        progress=100,
        start_date=job_manager_now(),
        end_date=job_manager_now(),
        status=te_jobs.JobStatus.GENERATED_LOCALLY,
        local_context=te_jobs.JobLocalContext(
            base_dir=conf.settings_manager.get_value(conf.Setting.BASE_DIR),
            area_of_interest_name="Planning test area",
        ),
        results=RasterResults(
            name="sdg-15-3-1-summary",
            uri=uri,
            rasters={
                DataType.INT16.value: Raster(
                    uri=uri,
                    bands=[band],
                    datatype=DataType.INT16,
                    filetype=RasterFileType.GEOTIFF,
                    extent=extent,
                )
            },
        ),
        task_name=task_name,
        task_notes="",
        script=conf.KNOWN_SCRIPTS["sdg-15-3-1-summary"],
    )


def job_manager_now():
    import datetime as dt

    return dt.datetime.now(dt.UTC)


def run_task_synchronously(task):
    """Run a submitted QgsTask on the calling thread, like the task manager."""
    task.finished(task.run())
    return True


def add_west_region(workflow, editor):
    """Add a 'West' jurisdiction covering the western half of the test area."""
    from qgis.core import QgsVectorLayer

    from LDMP.planning_regions import jurisdiction_regions_from_layer

    path = workflow.inputs / "planning_jurisdictions.geojson"
    path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"code": "west", "name": "West"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [[0, 0.9], [0.05, 0.9], [0.05, 1], [0, 1], [0, 0.9]]
                            ],
                        },
                    }
                ],
            }
        )
    )
    layer = QgsVectorLayer(str(path), "Test jurisdictions", "ogr")
    regions = jurisdiction_regions_from_layer(layer, path, "code", "name")
    editor._add_regions(regions)
    return regions


def run_arr_from_panel(workflow):
    def configure_arr(dialog):
        select_job_band(
            dialog.combo_status, workflow.baselines["baseline"].id, dialog, "status"
        )

    workflow.dialog_actions.append(configure_arr)
    workflow.panel.step_buttons["arr"].click()
    QtWidgets.QApplication.processEvents()
    workflow.assertion.assertEqual(workflow.exceptions + workflow.errors, [])
    arr_job = workflow.submitted[-1]
    workflow.assertion.assertEqual(arr_job.status, te_jobs.JobStatus.GENERATED_LOCALLY)
    workflow.select_baseline("baseline")
    workflow.panel.years["target_year"].setValue(2030)
    return arr_job


class PlanningWorkflow(contextlib.ExitStack):
    """Isolated plugin state, inputs, an open panel and dialog automation."""

    def __enter__(self):
        super().__enter__()
        self.base_dir = self.enter_context(isolated_plugin_state())
        saved = {s: conf.settings_manager.get_value(s) for s in AOI_SETTINGS}
        self.callback(
            lambda: [conf.settings_manager.write_value(s, v) for s, v in saved.items()]
        )
        self.inputs = self.base_dir / "inputs"
        self.inputs.mkdir()
        self.aoi_path = write_aoi(self.inputs / "aoi.geojson", 0, 0.9, 0.1, 1.0)
        self.other_aoi_path = write_aoi(
            self.inputs / "other.geojson", 0.02, 0.92, 0.08, 0.98
        )
        self.set_area(self.aoi_path)
        conf.settings_manager.write_value(
            conf.Setting.AREA_FROM_OPTION, conf.AreaSetting.VECTOR_LAYER.value
        )
        conf.settings_manager.write_value(conf.Setting.BUFFER_CHECKED, False)
        conf.settings_manager.write_value(conf.Setting.COUNTRY_ID, "")
        conf.settings_manager.write_value(conf.Setting.AREA_NAME, "Planning area")

        self.errors = []
        self.exceptions = []
        # PyQt reports slot exceptions through a custom excepthook instead of
        # aborting the interpreter.
        self.enter_context(
            patch.object(
                sys,
                "excepthook",
                lambda *exc: self.exceptions.append("".join(format_exception(*exc))),
            )
        )
        self.warnings = []
        self.dialog_actions = []
        self.submitted = []
        for target, value in (
            # calculate and region_selector share LDMP.download.
            ("LDMP.download.get_admin_bounds", {"country": {}}),
            ("LDMP.download.get_cities", {"city": {}}),
            ("LDMP.region_selector.get_admin_bbox", None),
        ):
            self.enter_context(patch(target, return_value=value))
        self.enter_context(patch("LDMP.jobs.manager.iface", Mock()))
        self.enter_context(
            patch.object(job_manager.tm, "addTask", side_effect=run_task_synchronously)
        )
        self.enter_context(
            patch.object(QtWidgets.QMessageBox, "critical", side_effect=self._error)
        )
        self.enter_context(
            patch.object(QtWidgets.QMessageBox, "warning", side_effect=self._warning)
        )
        self.enter_context(
            patch.object(
                QtWidgets.QMessageBox, "information", side_effect=self._warning
            )
        )
        self.enter_context(
            patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.StandardButton.Yes,
            )
        )
        self.enter_context(
            patch.object(DlgCalculateBase, "exec", new=lambda dialog: self._run(dialog))
        )
        job_manager.submitted_local_job.connect(self.submitted.append)
        self.callback(job_manager.submitted_local_job.disconnect, self.submitted.append)

        self.main_dock = MainDockStub()
        self.main_dock.iface = Mock()
        self.main_dock.pause_scheduler = Mock()
        self.main_dock.resume_scheduler = Mock()
        self.main_dock.tabWidget = QtWidgets.QTabWidget(self.main_dock)
        for name in ("Algorithms", "Datasets", "News"):
            self.main_dock.tabWidget.addTab(QtWidgets.QWidget(), name)
        self.main_dock._PLANNING_TAB_PAGE = 2
        self.main_dock._NEWS_TAB_PAGE = 3
        self.callback(self._delete_widgets)
        self.settings = QtCore.QSettings(
            str(self.base_dir / "panel.ini"), QtCore.QSettings.Format.IniFormat
        )
        self._create_inputs()
        self.panel = self.open_panel()
        self.panel.setup_name_edit.setText("Plan")
        self.panel.setup_name_save_button.click()
        return self

    def open_panel(self):
        from LDMP.main_widget import MainWidget

        existing = getattr(self.main_dock, "planning_panel", None)
        if existing is not None:
            existing.dispose()
            index = self.main_dock.tabWidget.indexOf(existing)
            self.main_dock.tabWidget.removeTab(index)
        with patch(
            "LDMP.ldn_planning_panel.PlanningPanel",
            side_effect=lambda main, parent: PlanningPanel(main, parent, self.settings),
        ):
            MainWidget.setup_planning_tab(self.main_dock)
        panel = self.main_dock.planning_panel
        self.panel = panel
        self.callback(panel.deleteLater)
        self.callback(panel.dispose)
        self.main_dock.show()
        self.main_dock.tabWidget.show()
        self.main_dock.tabWidget.setCurrentWidget(panel)
        QtWidgets.QApplication.processEvents()
        return panel

    def _delete_widgets(self):
        # Delete Qt objects before interpreter shutdown; QGIS 4 can crash if
        # they are left for Python's finalizer.
        self.main_dock.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(
            None, QtCore.QEvent.Type.DeferredDelete
        )

    def set_area(self, path):
        from LDMP.areaofinterest import invalidate_aoi_cache

        conf.settings_manager.write_value(conf.Setting.VECTOR_FILE_PATH, str(path))
        invalidate_aoi_cache()
        data_io.invalidate_usable_data_caches()

    def area_checksum(self):
        from LDMP.areaofinterest import prepare_area_of_interest

        return area_checksum(prepare_area_of_interest().get_geojson())

    def _error(self, _parent, title, text, *args, **kwargs):
        self.errors.append(f"{title}: {text}")
        return QtWidgets.QMessageBox.StandardButton.Ok

    def _warning(self, _parent, title, text, *args, **kwargs):
        self.warnings.append(f"{title}: {text}")
        return QtWidgets.QMessageBox.StandardButton.Ok

    def _run(self, dialog):
        """Replacement for ``exec()``: show, configure, then press OK."""
        dialog.show()
        QtWidgets.QApplication.processEvents()
        action = self.dialog_actions.pop(0)
        if action(dialog) is False:
            dialog.reject()
            return QtWidgets.QDialog.DialogCode.Rejected
        dialog.button_box.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).click()
        QtWidgets.QApplication.processEvents()
        return QtWidgets.QDialog.DialogCode.Accepted

    def _create_inputs(self):
        rows = np.arange(SIZE)[:, None] * np.ones((1, SIZE))
        cols = np.ones((SIZE, 1)) * np.arange(SIZE)[None, :]
        # Degraded west, stable centre and improving east.
        baseline = np.where(cols < 3, -1, np.where(cols < 7, 0, 1))
        reporting = np.where(cols < 4, -1, np.where(cols < 7, 0, 1))
        later = np.where(cols < 2, -1, np.where(cols < 6, 0, 1))
        risk = np.where(rows < 5, 0.9, 0.1)
        self.land_cover = write_raster(
            self.inputs / "land_cover.tif",
            [np.where(rows < 5, 1, 2)],
            gdal.GDT_Int16,
            nodata=0,
        )
        self.soil = write_raster(
            self.inputs / "soil.tif", [np.where(cols < 5, 1, 2)], gdal.GDT_Int16, 0
        )
        self.risk = write_raster(self.inputs / "risk.tif", [risk])
        self.capital = write_raster(
            self.inputs / "capital.tif", [(rows * SIZE + cols) / (SIZE * SIZE - 1)]
        )
        self.baselines = {}
        for name, values, years in (
            ("baseline", baseline, (2000, 2015)),
            ("reporting", reporting, (2004, 2019)),
            ("alternate", later, (2000, 2015)),
        ):
            path = write_raster(self.inputs / f"{name}.tif", [values], gdal.GDT_Int16)
            job = sdg_job(path, f"SDG {name}", *years)
            job_manager.write_job_metadata_file(job)
            job_manager.import_job(job, job_manager.get_job_file_path(job))
            self.baselines[name] = job
        self.capital_input = job_manager.register_planning_input_job(
            str(self.capital), "Natural capital", "", {"source": "Test inventory"}
        )
        QtWidgets.QApplication.processEvents()

    # ------------------------------------------------------------------
    # Running steps
    # ------------------------------------------------------------------

    def run_step(self, key, action):
        """Click a panel section button and return the job it created."""
        before = len(self.submitted)
        section = {
            "arr": "prepare",
            "land_types": "prepare",
            "candidate": "candidates",
            "scenario": "scenario",
        }[key]
        self.panel.section_groups[section].setCollapsed(False)
        if key == "scenario":
            self.panel.section_groups["targets"].setCollapsed(False)
            action(self.panel.scenario_editor)
        else:
            self.dialog_actions.append(action)
        self.panel.step_buttons[key].click()
        QtWidgets.QApplication.processEvents()
        self.assertion.assertEqual(self.exceptions, [])
        self.assertion.assertEqual(self.dialog_actions, [])
        self.assertion.assertEqual(self.errors, [])
        created = self.submitted[before:]
        self.assertion.assertEqual(len(created), 1, f"{key} did not submit one job")
        job = created[0]
        self.assertion.assertEqual(
            job.status,
            te_jobs.JobStatus.GENERATED_LOCALLY,
            f"{key} failed: {job.status}",
        )
        if key in ("arr", "land_types", "candidate"):
            self.assertion.assertEqual(
                self.panel.combos[key].currentData(), str(job.id)
            )
        return job

    def select(self, key, job):
        combo = self.panel.combos[key]
        index = combo.findData(str(job.id))
        self.assertion.assertGreater(index, 0, f"{key} result missing from dropdown")
        combo.setCurrentIndex(index)

    def select_baseline(self, name, band_index=1):
        index = self.panel.baseline_combo.findData(
            f"{self.baselines[name].id}:{band_index}"
        )
        self.assertion.assertGreater(index, 0, f"{name} missing from baseline list")
        self.panel.baseline_combo.setCurrentIndex(index)

    def states(self):
        return {
            key: self.panel.status_icons[key].property("lineage_state")
            for key in PANEL_KEYS
        }

    def summary(self, key):
        """Return the compact inline details for a selected result."""
        return self.panel.result_summary_labels[key].text()


def report(job):
    job_manager.ensure_results_loaded(job)
    return job.results.data["report"]


def class_areas(arr_report):
    return arr_report["arr_summary"]["class_areas_km2"]


class LDNPlanWorkflowTests(unittest.TestCase):
    def workflow(self):
        workflow = PlanningWorkflow()
        workflow.assertion = self
        return workflow

    def test_setup_controls_are_prominent_and_grouped(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            body_layout = panel.scroll.widget().layout()
            self.assertLess(
                body_layout.indexOf(panel.setup_group),
                body_layout.indexOf(panel.section_groups["prepare"]),
            )
            self.assertIs(
                panel.setup_combo.parentWidget(),
                panel.setup_menu_button.parentWidget(),
            )
            self.assertIsInstance(panel.setup_menu_button, QtWidgets.QToolButton)
            self.assertIsNotNone(panel.setup_menu_button.menu())

    def test_planning_panel_fits_a_narrow_dock_and_keeps_years_compact(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setParent(None)
            panel.show()
            for section in ("prepare", "goals"):
                panel.section_groups[section].setCollapsed(False)

            panel.resize(480, 700)
            QtWidgets.QApplication.processEvents()
            self.assertEqual(panel.scroll.horizontalScrollBar().maximum(), 0)

            panel.resize(960, 700)
            QtWidgets.QApplication.processEvents()
            for spin in panel.years.values():
                self.assertGreaterEqual(spin.width(), spin.sizeHint().width())
                self.assertLess(spin.width(), panel.context_group.width() // 3)

    def test_planning_input_dialogs_wrap_text_and_use_the_panel_region(self):
        from LDMP.ldn_planning_actions import (
            land_types_factory,
            launch_calculate_dialog,
        )

        with self.workflow() as workflow:
            panel = workflow.panel

            def inspect(dialog, show_region=False):
                dialog.resize(640, 380)
                QtWidgets.QApplication.processEvents()
                self.assertEqual(dialog.region_la.isVisible(), show_region)
                self.assertEqual(dialog.region_button.isVisible(), show_region)
                scroll = dialog.splitter.widget(0)
                self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                labels = [
                    label
                    for label in scroll.widget().findChildren(QtWidgets.QLabel)
                    if label.wordWrap() and label.isVisible()
                ]
                self.assertTrue(labels)
                for label in labels:
                    self.assertGreaterEqual(
                        label.height(),
                        label.heightForWidth(label.width()),
                        label.text(),
                    )
                if hasattr(dialog, "spin_risk_band"):
                    self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
                    dialog.resize(960, 600)
                    QtWidgets.QApplication.processEvents()
                    for spin in (dialog.spin_risk_band, dialog.spin_risk_threshold):
                        self.assertGreaterEqual(spin.width(), spin.sizeHint().width())
                        self.assertLess(spin.width(), scroll.viewport().width() // 2)
                return False

            for key in ("arr", "land_types"):
                with self.subTest(key=key):
                    workflow.dialog_actions.append(inspect)
                    panel.step_buttons[key].click()
                    self.assertEqual(workflow.dialog_actions, [])
                    self.assertEqual(workflow.exceptions, [])

            workflow.dialog_actions.append(lambda dialog: inspect(dialog, True))
            launch_calculate_dialog(workflow.main_dock, land_types_factory)
            self.assertEqual(workflow.dialog_actions, [])

    def test_plan_result_summary_flags_skipped_exact_compactness(self):
        def summary(compactness):
            job = Mock()
            job.results.data = {
                "report": {"projection": {"target_year": 2030}},
                "optimization": {"compactness": compactness},
            }
            with patch.object(job_manager, "ensure_results_loaded", return_value=True):
                return panel._result_metrics("scenario", job)

        with self.workflow() as workflow:
            panel = workflow.panel
            skipped = summary({"method": "greedy", "exact_solve_skipped": True})
            used = summary({"method": "milp", "exact_solve_skipped": False})
        self.assertIn("Exact compactness solve skipped", skipped)
        self.assertNotIn("compactness", used.lower())

    def test_setup_name_is_saved_only_on_explicit_action(self):
        from LDMP.ldn_planning_panel import save_setups

        with self.workflow() as workflow:
            panel = workflow.panel
            setup_id = panel._setup()["id"]
            original_save_setups = save_setups
            with patch(
                "LDMP.ldn_planning_panel.save_setups",
                wraps=original_save_setups,
            ) as save_mock:
                panel.setup_name_edit.setText("Plan draft")
                panel.setup_name_edit.setText("Plan draft 2")
                self.assertEqual(save_mock.call_count, 0)
                self.assertEqual(panel._setup()["task_name"], "Plan")
                self.assertTrue(panel.setup_name_save_button.isEnabled())

                panel.setup_name_save_button.click()

                self.assertEqual(save_mock.call_count, 1)
                self.assertEqual(panel._setup()["task_name"], "Plan draft 2")
                self.assertEqual(
                    panel.setup_combo.itemText(panel.setup_combo.findData(setup_id)),
                    "Plan draft 2",
                )
                self.assertFalse(panel.setup_name_save_button.isEnabled())
                panel.setup_name_edit.setText("Name saved with Enter")
                panel.setup_name_edit.returnPressed.emit()
                self.assertEqual(save_mock.call_count, 2)
                self.assertEqual(panel._setup()["task_name"], "Name saved with Enter")

    def test_pending_setup_name_survives_refresh_and_other_saves(self):
        from LDMP.ldn_planning_panel import load_setups

        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setup_name_edit.setText("Unsaved draft")
            panel.refresh()
            self.assertEqual(panel.setup_name_edit.text(), "Unsaved draft")
            self.assertTrue(panel.setup_name_save_button.isEnabled())

            self.assertTrue(panel._save())
            saved = load_setups(workflow.settings)
            self.assertEqual(saved["setups"][0]["task_name"], "Plan")
            self.assertEqual(
                panel.setup_save_status.text(), "Setup name change not saved."
            )

    def test_setup_switch_can_discard_or_cancel_pending_name(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            first_id = panel._setup()["id"]
            panel._new_setup()
            second_id = panel._setup()["id"]
            panel.setup_name_edit.setText("Unsaved second name")

            with patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.StandardButton.Cancel,
            ):
                panel.setup_combo.setCurrentIndex(panel.setup_combo.findData(first_id))
            self.assertEqual(panel.data["current"], second_id)
            self.assertEqual(panel.setup_name_edit.text(), "Unsaved second name")

            with patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.StandardButton.Discard,
            ):
                panel.setup_combo.setCurrentIndex(panel.setup_combo.findData(first_id))
            self.assertEqual(panel.data["current"], first_id)
            second = next(
                item for item in panel.data["setups"] if item["id"] == second_id
            )
            self.assertEqual(second["task_name"], "New setup")
            panel.setup_name_edit.setText("Saved before switching")
            with patch.object(
                QtWidgets.QMessageBox,
                "question",
                return_value=QtWidgets.QMessageBox.StandardButton.Save,
            ):
                panel.setup_combo.setCurrentIndex(panel.setup_combo.findData(second_id))
            self.assertEqual(panel.data["current"], second_id)
            first = next(
                item for item in panel.data["setups"] if item["id"] == first_id
            )
            self.assertEqual(first["task_name"], "Saved before switching")
            self.assertEqual(workflow.exceptions, [])

    def test_failed_setup_name_save_keeps_draft(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setup_name_edit.setText("Retry this name")
            with patch.object(panel, "_save", return_value=False):
                panel.setup_name_save_button.click()
            self.assertEqual(panel._setup()["task_name"], "Plan")
            self.assertEqual(panel.setup_name_edit.text(), "Retry this name")
            self.assertTrue(panel.setup_name_save_button.isEnabled())

    def test_delete_active_setup_confirms_and_persists(self):
        from LDMP.ldn_planning_panel import VIEW_SETTINGS_KEY, load_setups

        with self.workflow() as workflow:
            panel = workflow.panel
            first_id = panel.setup_combo.currentData()
            panel._new_setup()
            deleted_id = panel.setup_combo.currentData()
            panel.setup_name_edit.setText("Unsaved setup name")
            action = next(
                action
                for action in panel.setup_menu_button.menu().actions()
                if action.text() == "Delete active setup..."
            )
            panel._save_view_state()
            view_key = f"{VIEW_SETTINGS_KEY}/{deleted_id}"
            before = load_setups(workflow.settings)

            buttons = QtWidgets.QMessageBox.StandardButton
            with patch.object(
                QtWidgets.QMessageBox, "question", return_value=buttons.Cancel
            ) as confirm:
                action.trigger()
            self.assertIn("New setup", confirm.call_args.args[2])
            self.assertEqual(confirm.call_args.args[-1], buttons.Cancel)
            self.assertEqual(load_setups(workflow.settings), before)
            self.assertEqual(panel.setup_combo.currentData(), deleted_id)
            self.assertEqual(panel.setup_name_edit.text(), "Unsaved setup name")
            self.assertTrue(workflow.settings.contains(view_key))

            action.trigger()
            self.assertEqual(panel.setup_combo.currentData(), first_id)
            self.assertEqual(panel.setup_combo.findData(deleted_id), -1)
            panel = workflow.open_panel()
            stored = load_setups(workflow.settings)
            self.assertEqual([setup["id"] for setup in stored["setups"]], [first_id])
            self.assertEqual(panel.setup_combo.currentData(), first_id)
            self.assertEqual(panel.setup_name_edit.text(), "Plan")
            self.assertFalse(panel.setup_name_save_button.isEnabled())
            self.assertFalse(workflow.settings.contains(view_key))
            self.assertEqual(workflow.exceptions + workflow.errors, [])

    def test_delete_only_setup_opens_blank_setup_and_keeps_results(self):
        from LDMP.ldn_planning_panel import load_setups

        with self.workflow() as workflow:
            panel = workflow.panel
            original_id = panel.setup_combo.currentData()
            workflow.select_baseline("baseline")
            plan = sdg_job(workflow.risk, "Completed plan", 2000, 2015)
            plan.results.name = "ldn-planning-plan"
            job_manager.write_job_metadata_file(plan)
            job_manager.import_job(plan, job_manager.get_job_file_path(plan))
            panel.refresh()
            completed = panel.combos["scenario"]
            completed.setCurrentIndex(completed.findData(str(plan.id)))
            self.assertEqual(completed.currentData(), str(plan.id))

            panel._delete_setup()

            stored = load_setups(workflow.settings)
            self.assertEqual(len(stored["setups"]), 1)
            replacement = stored["setups"][0]
            self.assertNotEqual(replacement["id"], original_id)
            self.assertEqual(panel.setup_combo.currentData(), replacement["id"])
            self.assertEqual(replacement["inputs"]["selections"], {})
            self.assertGreaterEqual(
                panel.baseline_combo.findData(f"{workflow.baselines['baseline'].id}:1"),
                0,
            )
            self.assertEqual(completed.currentData(), str(plan.id))
            self.assertIsNotNone(panel._selected("scenario"))
            self.assertTrue(Path(plan.results.uri.uri).is_file())
            self.assertEqual(workflow.exceptions + workflow.errors, [])

    def test_failed_setup_deletion_leaves_active_setup_unchanged(self):
        from LDMP.ldn_planning_panel import load_setups

        with self.workflow() as workflow:
            panel = workflow.panel
            panel._new_setup()
            panel.setup_name_edit.setText("Unsaved name")
            before = load_setups(workflow.settings)
            with patch(
                "LDMP.ldn_planning_panel.save_setups", side_effect=OSError("Disk full")
            ):
                panel._delete_setup()

            self.assertEqual(load_setups(workflow.settings), before)
            self.assertEqual(panel.data, before)
            self.assertEqual(panel.setup_combo.currentData(), before["current"])
            self.assertEqual(panel.setup_combo.count(), 2)
            self.assertEqual(panel.setup_name_edit.text(), "Unsaved name")
            self.assertTrue(panel.setup_name_save_button.isEnabled())
            self.assertEqual(workflow.errors, ["Cannot save planning setup: Disk full"])

    def test_background_refresh_preserves_live_scroll_position(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setParent(None)
            panel.resize(480, 700)
            panel.show()
            QtWidgets.QApplication.processEvents()
            scrollbar = panel.scroll.verticalScrollBar()
            self.assertGreater(scrollbar.maximum(), 300)
            scrollbar.setValue(100)
            panel._save_view_state()
            panel.combos["land_types"].setFocus()
            scrollbar.setValue(300)
            changes = []
            scrollbar.valueChanged.connect(changes.append)

            for _ in range(3):
                panel._request_refresh(force=True)
                QtWidgets.QApplication.processEvents()
                self.assertEqual(scrollbar.value(), 300)
            self.assertEqual(changes, [])

            def configure(dialog):
                dialog._add_raster_paths([str(workflow.land_cover)])
                scrollbar.setValue(300)
                changes.clear()

            workflow.run_step("land_types", configure)
            self.assertEqual(scrollbar.value(), 300)
            self.assertEqual(changes, [])
            self.assertEqual(workflow.exceptions, [])

    def test_tab_switches_do_not_rebuild_unchanged_planning_panel(self):
        with self.workflow() as workflow:
            tabs = workflow.main_dock.tabWidget
            workflow.main_dock.show()
            tabs.show()
            tabs.setCurrentWidget(workflow.panel)
            QtWidgets.QApplication.processEvents()
            with patch.object(
                workflow.panel, "_restore_editor", wraps=workflow.panel._restore_editor
            ) as restore:
                for index in (0, 2, 1, 2, 0):
                    tabs.setCurrentIndex(index)
                    QtWidgets.QApplication.processEvents()
                restore.assert_not_called()
            self.assertEqual(workflow.exceptions, [])

    def test_dataset_notifications_rebuild_only_for_changes_while_visible(self):
        def add_dataset(name):
            path = workflow.baselines["baseline"].results.uri.uri
            job = sdg_job(path, name, 2000, 2015)
            job_manager.write_job_metadata_file(job)
            job_manager.import_job(job, job_manager.get_job_file_path(job))

        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setParent(None)
            panel.show()
            QtWidgets.QApplication.processEvents()
            with patch.object(
                panel, "_restore_editor", wraps=panel._restore_editor
            ) as restore:
                # Periodic polls that find no dataset changes do not rebuild.
                for _ in range(3):
                    job_manager.refresh_local_state()
                    workflow.main_dock.cache_refresh_finished.emit()
                    QtWidgets.QApplication.processEvents()
                restore.assert_not_called()
                add_dataset("New dataset")
                for _ in range(3):
                    workflow.main_dock.cache_refresh_finished.emit()
                for _ in range(3):
                    QtWidgets.QApplication.processEvents()
                self.assertEqual(restore.call_count, 1)
                restore.reset_mock()
                # A notification already queued before hiding must also wait.
                add_dataset("Another dataset")
                panel.hide()
                for _ in range(3):
                    workflow.main_dock.cache_refresh_finished.emit()
                    QtWidgets.QApplication.processEvents()
                restore.assert_not_called()
                panel.show()
                QtWidgets.QApplication.processEvents()
                self.assertEqual(restore.call_count, 1)
            self.assertEqual(workflow.exceptions, [])

    def test_display_refresh_reuses_aoi_but_run_validation_reads_it_afresh(self):
        from LDMP import areaofinterest
        from LDMP.ldn_planning_panel import current_area

        with self.workflow() as workflow:
            workflow.panel.refresh()
            with patch.object(
                areaofinterest,
                "prepare_area_of_interest",
                wraps=areaofinterest.prepare_area_of_interest,
            ) as prepare:
                workflow.panel.refresh()
                workflow.panel._update_readiness()
                prepare.assert_not_called()
                original = current_area()
                self.assertEqual(prepare.call_count, 1)
                write_aoi(workflow.aoi_path, 0.02, 0.92, 0.08, 0.98)
                self.assertNotEqual(current_area()["sha256"], original["sha256"])
            self.assertEqual(workflow.exceptions, [])

    def test_refresh_does_not_load_region_boundaries_for_the_label(self):
        with self.workflow() as workflow:
            conf.settings_manager.write_value(conf.Setting.COUNTRY_ID, "KEN")
            with (
                patch("LDMP.region_selector.get_admin_bbox") as bbox,
                patch("LDMP.download.get_cities") as cities,
            ):
                workflow.panel.refresh()
                bbox.assert_not_called()
                cities.assert_not_called()
            self.assertIn(
                "Planning area", workflow.panel.region_selector.lbl_region.text()
            )
            self.assertEqual(workflow.exceptions, [])

    def test_reopening_panel_restores_scroll_after_layout(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setParent(None)
            panel.resize(480, 700)
            panel.show()
            QtWidgets.QApplication.processEvents()
            scrollbar = panel.scroll.verticalScrollBar()
            self.assertGreater(scrollbar.maximum(), 300)
            with patch.object(panel._settings, "sync") as sync:
                for value in range(0, 301, 20):
                    scrollbar.setValue(value)
                    QtWidgets.QApplication.processEvents()
                sync.assert_not_called()

            panel = workflow.open_panel()
            panel.setParent(None)
            panel.resize(480, 700)
            panel.show()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(panel.scroll.verticalScrollBar().value(), 300)
            self.assertEqual(workflow.exceptions, [])

    def test_switching_setups_saves_and_restores_each_view(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            panel.setParent(None)
            panel.resize(480, 700)
            panel.show()
            QtWidgets.QApplication.processEvents()
            first_id = panel._setup()["id"]
            scrollbar = panel.scroll.verticalScrollBar()
            scrollbar.setValue(300)
            panel._new_setup()
            QtWidgets.QApplication.processEvents()
            second_id = panel._setup()["id"]
            panel.section_groups["results"].setCollapsed(False)
            QtWidgets.QApplication.processEvents()
            scrollbar.setValue(500)

            panel.setup_combo.setCurrentIndex(panel.setup_combo.findData(first_id))
            QtWidgets.QApplication.processEvents()
            self.assertEqual(scrollbar.value(), 300)
            self.assertTrue(panel.section_groups["results"].isCollapsed())
            panel.setup_combo.setCurrentIndex(panel.setup_combo.findData(second_id))
            QtWidgets.QApplication.processEvents()
            self.assertEqual(scrollbar.value(), 500)
            self.assertFalse(panel.section_groups["results"].isCollapsed())
            self.assertEqual(workflow.exceptions, [])

    def test_scope_preview_mask_intersects_area_and_land_filters(self):
        from qgis.core import QgsProject
        from qgis.gui import QgsMapCanvas

        from LDMP.planning_regions import ScopeMaskTask, ScopePreview

        with self.workflow() as workflow:
            arr = np.ones((SIZE, SIZE), dtype=np.int16)
            arr[4:, :] = 2
            arr_path = write_raster(
                workflow.inputs / "preview_arr.tif",
                [arr],
                gdal.GDT_Int16,
                nodata=-32768,
            )
            land_path = write_raster(
                workflow.inputs / "preview_land_types.tif",
                [np.where(np.indices((SIZE, SIZE))[1] < 4, 1, 2)],
                gdal.GDT_Int16,
                nodata=0,
            )
            cover_path = write_raster(
                workflow.inputs / "preview_land_cover.tif",
                [np.where(np.indices((SIZE, SIZE))[0] < 5, 2, 1)],
                gdal.GDT_Int16,
                nodata=0,
            )
            output_path = workflow.inputs / "scope_preview.tif"
            region = {
                "id": "test-west",
                "kind": "polygon",
                "source": "drawn",
                "wkt_geometry": ("POLYGON ((0 0.9, 0.05 0.9, 0.05 1, 0 1, 0 0.9))"),
                "geometry_crs": "EPSG:4326",
            }
            task = ScopeMaskTask(
                {
                    "arr_path": str(arr_path),
                    "arr_classes": [1],
                    "regions": {"test-west": region},
                    "region_ids": ["test-west"],
                    "land_type_path": str(land_path),
                    "land_types": [1],
                    "scope_land_cover_path": str(cover_path),
                    "land_cover_classes": [2],
                },
                str(output_path),
                lambda *_args: None,
            )

            self.assertTrue(task.run(), task.error)
            preview = gdal.Open(str(output_path))
            self.assertEqual(
                int(np.count_nonzero(preview.GetRasterBand(1).ReadAsArray())),
                16,
            )
            self.assertGreater(task.area_km2, 0)
            map_canvas = QgsMapCanvas()
            scope_preview = ScopePreview(map_canvas)
            self.assertTrue(scope_preview.show([region]))
            self.assertEqual(len(scope_preview._bands), 1)
            scope_preview._mask_task = task
            scope_preview._generation = 1
            result = []
            scope_preview._mask_finished(
                task, True, 1, lambda error, area: result.append((error, area))
            )
            self.assertIsNone(result[0][0])
            self.assertIsNotNone(scope_preview.mask_layer)
            renderer = scope_preview.mask_layer.renderer()
            self.assertEqual(renderer.type(), "paletted")
            self.assertEqual(
                [(item.value, item.label) for item in renderer.classes()],
                [(1, "Eligible area")],
            )
            self.assertEqual(
                [label for label, _color in renderer.legendSymbologyItems()],
                ["Eligible area"],
            )
            self.assertEqual(scope_preview._bands, [])
            # Removing the preview from the Layers panel deletes the layer.
            QgsProject.instance().removeMapLayer(scope_preview.mask_layer.id())
            self.assertIsNone(scope_preview.mask_layer)
            self.assertEqual(scope_preview._bands, [])
            scope_preview.clear()
            self.assertFalse(output_path.exists())
            map_canvas.deleteLater()

    def test_scope_preview_keeps_outline_when_no_area_is_eligible(self):
        from qgis.gui import QgsMapCanvas

        from LDMP.planning_regions import ScopePreview

        with self.workflow() as workflow:
            path = write_raster(
                workflow.inputs / "empty_scope_preview.tif",
                [np.zeros((SIZE, SIZE), dtype=np.int16)],
                gdal.GDT_Int16,
                nodata=0,
            )
            region = {
                "id": "test-west",
                "kind": "polygon",
                "source": "drawn",
                "wkt_geometry": "POLYGON ((0 0.9, 0.05 0.9, 0.05 1, 0 1, 0 0.9))",
                "geometry_crs": "EPSG:4326",
            }
            canvas = QgsMapCanvas()
            self.addCleanup(canvas.deleteLater)
            preview = ScopePreview(canvas)
            self.assertTrue(preview.show([region]))
            task = Mock(
                output_path=str(path),
                area_km2=0,
                error=None,
                isCanceled=Mock(return_value=False),
            )
            preview._mask_task = task
            preview._generation = 1

            preview._mask_finished(task, True, 1, lambda *_args: None)

            self.assertEqual(len(preview._bands), 1)
            self.assertTrue(preview._bands[0].isVisible())
            preview.clear()

    def test_file_jurisdictions_use_stable_feature_keys(self):
        from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsVectorLayer
        from qgis.gui import QgsMapCanvas
        from qgis.PyQt.QtCore import QVariant

        from LDMP.ldn_plan_editor import ScopeDialog
        from LDMP.planning_regions import (
            PolygonCaptureTool,
            ScopePreview,
            jurisdiction_regions_from_layer,
        )

        with self.workflow():
            layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "jurisdictions", "memory")
            provider = layer.dataProvider()
            provider.addAttributes(
                [
                    QgsField("code", QVariant.String),
                    QgsField("name", QVariant.String),
                ]
            )
            layer.updateFields()
            feature = QgsFeature(layer.fields())
            feature.setAttributes(["north", "Northern area"])
            feature.setGeometry(
                QgsGeometry.fromWkt("POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))")
            )
            provider.addFeature(feature)
            first = jurisdiction_regions_from_layer(
                layer, "/tmp/planning-jurisdictions.geojson", "code", "name"
            )
            second = jurisdiction_regions_from_layer(
                layer, "/tmp/planning-jurisdictions.geojson", "code", "name"
            )
            self.assertEqual(list(first), list(second))
            region = next(iter(first.values()))
            self.assertEqual(region["key_field"], "code")
            self.assertEqual(region["key"], "north")
            self.assertEqual(region["source"], "file")
            self.assertNotIn("wkt_geometry", region)

            scope_dialog = ScopeDialog(
                None,
                {
                    "north": {"name": "Northern district"},
                    "south": {"name": "Southern district"},
                },
                {1: "Forest", 2: "Grassland"},
                {10: "Cropland", 11: "Tree cover"},
                {},
                None,
                None,
            )
            scope_dialog._region_search.setText("north")
            self.assertFalse(scope_dialog._region_table.isRowHidden(0))
            self.assertTrue(scope_dialog._region_table.isRowHidden(1))
            areas_tab = scope_dialog.findChild(QtWidgets.QTabWidget).widget(0)
            self.assertIsNone(areas_tab.findChild(QtWidgets.QComboBox))
            buttons = [
                button.text()
                for button in areas_tab.findChildren(QtWidgets.QPushButton)
            ]
            self.assertNotIn("Rename...", buttons)
            self.assertNotIn("Remove", buttons)
            scope_dialog._land_type_search.setText("grass")
            self.assertTrue(scope_dialog._land_type_table.isRowHidden(0))
            self.assertFalse(scope_dialog._land_type_table.isRowHidden(1))
            scope_dialog._land_cover_search.setText("tree")
            self.assertTrue(scope_dialog._land_cover_table.isRowHidden(0))
            self.assertFalse(scope_dialog._land_cover_table.isRowHidden(1))
            scope_dialog.deleteLater()

            canvas = QgsMapCanvas()
            preview = ScopePreview(canvas)
            self.assertTrue(
                preview.show(
                    [
                        {
                            "wkt_geometry": feature.geometry().asWkt(),
                            "geometry_crs": "EPSG:4326",
                        }
                    ]
                )
            )
            self.assertEqual(len(preview._bands), 1)
            preview.clear()
            self.assertEqual(preview._bands, [])

            capture_tool = PolygonCaptureTool(
                canvas, None, lambda *_args: None, lambda: None
            )
            self.assertIsNotNone(capture_tool)
            canvas.deleteLater()

    def test_scope_tables_scroll_filter_and_preserve_hidden_selections(self):
        from LDMP.ldn_plan_editor import ScopeDialog

        with self.workflow():
            regions = {str(i): {"name": f"District {i:03d}"} for i in range(500)}
            choices = {i: f"Class {i:03d}" for i in range(500)}
            dialog = ScopeDialog(None, regions, choices, choices, {}, None, None)
            self.addCleanup(dialog.deleteLater)
            dialog.resize(540, 480)
            dialog.show()
            tabs = dialog.findChild(QtWidgets.QTabWidget)
            for index, table in enumerate(
                (
                    dialog._region_table,
                    dialog._land_type_table,
                    dialog._land_cover_table,
                )
            ):
                tabs.setCurrentIndex(index)
                QtWidgets.QApplication.processEvents()
                self.assertEqual(table.rowCount(), 500)
                self.assertLessEqual(table.height(), 220)
                self.assertGreater(table.verticalScrollBar().maximum(), 0)
                table.item(0, 0).setCheckState(QtCore.Qt.CheckState.Checked)
                table.filter("499")
                self.assertTrue(table.isRowHidden(0))
                self.assertFalse(table.isRowHidden(499))
                self.assertEqual(len(table.checked_data()), 1)
            self.assertLessEqual(dialog.height(), 480)
            self.assertLessEqual(dialog.minimumSizeHint().height(), 480)
            dialog._polygon_added("drawn", {"name": "Drawn area"})
            self.assertEqual(set(dialog.scope()["region_ids"]), {"0", "drawn"})
            self.assertEqual(dialog.scope()["land_types"], [0])
            self.assertEqual(dialog.scope()["land_cover_classes"], [0])
            self.assertNotIn("drawn", regions)

    def test_scope_areas_sorted_and_land_cover_uses_legend_colors(self):
        from LDMP.ldn_plan_editor import ScopeDialog

        with self.workflow():
            dialog = ScopeDialog(
                None,
                {
                    "b": {"name": "turkana"},
                    "a": {"name": "Baringo"},
                    "c": {"name": "Meru"},
                },
                {},
                {1: "Tree-covered", 2: "Grassland"},
                {},
                None,
                None,
                land_cover_colors={1: "#787F1B", 2: "#FFAC42"},
            )
            self.addCleanup(dialog.deleteLater)
            names = [
                dialog._region_table.item(row, 0).text()
                for row in range(dialog._region_table.rowCount())
            ]
            self.assertEqual(names, ["Baringo", "Meru", "turkana"])
            swatch = dialog._land_cover_table.item(1, 0).icon().pixmap(14, 14).toImage()
            self.assertEqual(swatch.pixelColor(7, 7).name().upper(), "#FFAC42")

    def test_land_type_choices_follow_panel_selection(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            editor = panel.scenario_editor
            land_job = Mock()
            land_job.get_first_result_by_type.return_value = Mock(
                data={
                    "land_types_key": {
                        "units": {"5": {"label": "Dry"}, "7": {"label": "Wet"}}
                    }
                }
            )
            selected = panel._selected
            combo = panel.combos["land_types"]
            blocked = combo.blockSignals(True)
            combo.addItem("Saved land types", "saved-land-types")
            combo.setCurrentIndex(combo.count() - 1)
            combo.blockSignals(blocked)
            self.assertEqual(editor._land_types, {})
            with (
                patch.object(
                    panel,
                    "_selected",
                    side_effect=lambda key: (
                        land_job if key == "land_types" else selected(key)
                    ),
                ),
                patch.object(job_manager, "ensure_results_loaded"),
                patch.object(panel, "_update_status"),
            ):
                panel._selection_changed("land_types")
            self.assertEqual(panel._inputs()["context"]["breakdown"], "saved")
            self.assertEqual(editor._land_types, {5: "Dry", 7: "Wet"})

    def test_land_types_tool_reads_class_keys_and_names_reach_scopes(self):
        from LDMP import layers
        from LDMP.ldn_plan_editor import ScopeDialog

        with self.workflow() as workflow:
            workflow.land_cover.with_suffix(".csv").write_text(
                '"Value","Class name"\n1,"Tree, covered"\n2,Cropland\n'
            )
            workflow.soil.with_suffix(".txt").write_text("1\tSandy loam\n2\tClay\n")

            def configure(dialog):
                dialog._add_raster_paths([str(workflow.land_cover), str(workflow.soil)])
                self.assertIn("land_cover.csv", dialog.raster_list.item(0).text())
                self.assertIn("soil.txt", dialog.raster_list.item(1).text())

            job = workflow.run_step("land_types", configure)
            editor = workflow.panel.scenario_editor
            self.assertTrue(editor._land_types, "Scope land types are empty")
            expected = {
                "Tree, covered / Sandy loam",
                "Tree, covered / Clay",
                "Cropland / Sandy loam",
                "Cropland / Clay",
            }
            self.assertEqual(set(editor._land_types.values()), expected)

            job_manager.ensure_results_loaded(job)
            units = job.results.data["land_types_key"]["units"]
            self.assertEqual({unit["label"] for unit in units.values()}, expected)
            self.assertTrue(
                all(len(unit["values"]) == 2 for unit in units.values()),
                units,
            )
            report_labels = {
                row["label"]
                for row in job.results.data["report"]["land_types"]["land_types"]
            }
            self.assertEqual(report_labels, expected)
            band = job.results.rasters["Int32"].bands[0]
            ramp = layers.create_land_types_color_ramp({"metadata": band.metadata})
            self.assertEqual({item.label for item in ramp[1:]}, expected)

            dialog = ScopeDialog(None, {}, editor._land_types, {}, {}, None, None)
            self.addCleanup(dialog.deleteLater)
            self.assertEqual(dialog._land_type_table.rowCount(), 4)

            panel = workflow.panel
            for stale_breakdown in ("none", "land_cover"):
                panel._inputs()["context"]["breakdown"] = stale_breakdown
                panel.refresh()
                self.assertEqual(panel._inputs()["context"]["breakdown"], "saved")
                self.assertTrue(panel.land_cover_combo.isHidden())
                self.assertEqual(set(editor._land_types.values()), expected)

            panel.combos["land_types"].setCurrentIndex(0)
            self.assertNotIn("land_types", panel._inputs()["selections"])
            self.assertEqual(panel._inputs()["context"]["breakdown"], "none")
            self.assertFalse(panel.land_cover_combo.isHidden())
            self.assertEqual(editor._land_types, {})

            band = Mock(band_index=1)
            band.job.id = uuid.uuid4()
            panel._land_cover_bands["cover:1"] = band
            panel.land_cover_combo.addItem("Land cover", "cover:1")
            with patch.object(panel, "_land_cover_class_labels", return_value={}):
                panel.land_cover_combo.setCurrentIndex(
                    panel.land_cover_combo.findData("cover:1")
                )
                self.assertEqual(panel._inputs()["context"]["breakdown"], "land_cover")
                panel.land_cover_combo.setCurrentIndex(0)
            self.assertEqual(panel._inputs()["context"]["breakdown"], "none")

    def test_file_import_copies_polygons_with_optional_stable_ids(self):
        from qgis.core import QgsVectorLayer

        from LDMP.ldn_plan_editor import ScopeDialog

        def write_areas(path, north_east):
            path.write_text(
                json.dumps(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {"code": code, "label": label},
                                "geometry": {
                                    "type": "Polygon",
                                    "coordinates": [
                                        [[0, y], [east, y], [east, y + 1], [0, y]]
                                    ],
                                },
                            }
                            for code, label, y, east in (
                                ("n", "North", 1, north_east),
                                ("s", "South", 0, 1),
                            )
                        ],
                    }
                )
            )

        with self.workflow() as workflow:
            path = workflow.inputs / "areas.geojson"
            write_areas(path, 1)
            dialog = ScopeDialog(None, {}, {}, {}, {}, None, None)
            self.addCleanup(dialog.deleteLater)
            actions = [
                action.text()
                for menu in dialog.findChildren(QtWidgets.QMenu)
                for action in menu.actions()
            ]
            self.assertIn("Import areas from file...", actions)
            self.assertFalse(any("jurisdiction" in text.lower() for text in actions))

            with patch.object(
                QtWidgets.QDialog,
                "exec",
                return_value=QtWidgets.QDialog.DialogCode.Accepted,
            ):
                self.assertEqual(
                    dialog._choose_import_fields(
                        QgsVectorLayer(str(path), "areas", "ogr")
                    ),
                    (None, None),
                )
            with (
                patch.object(
                    QtWidgets.QFileDialog,
                    "getOpenFileName",
                    return_value=(str(path), ""),
                ) as open_file,
                patch.object(
                    ScopeDialog, "_choose_import_fields", return_value=("label", "code")
                ),
            ):
                dialog._import_regions()
                first = copy.deepcopy(dialog._regions)
                write_areas(path, 2)
                dialog._import_regions()
            # An empty start folder opens Windows' crash-prone Explorer "Home".
            self.assertEqual(open_file.call_args.args[2], str(path.parent))
            self.assertEqual(workflow.warnings, [])
            self.assertEqual(set(dialog._regions), set(first))
            self.assertEqual(
                sorted(region["name"] for region in dialog._regions.values()),
                ["North", "South"],
            )
            for region in dialog._regions.values():
                self.assertNotIn("path", region)
                self.assertEqual(region["geometry_crs"], "EPSG:4326")
            north_id = next(
                key for key, region in first.items() if region["name"] == "North"
            )
            self.assertNotEqual(
                dialog._regions[north_id]["wkt_geometry"],
                first[north_id]["wkt_geometry"],
            )

            with (
                patch.object(
                    QtWidgets.QFileDialog,
                    "getOpenFileName",
                    return_value=(str(path), ""),
                ),
                patch.object(
                    ScopeDialog, "_choose_import_fields", return_value=(None, None)
                ),
            ):
                dialog._import_regions()
            self.assertEqual(len(dialog._regions), 4)

    def test_scope_previews_show_admin_units_and_whole_area(self):
        from qgis.gui import QgsMapCanvas

        from LDMP.planning_regions import ScopePreview

        geojson = {
            "features": [
                {
                    "properties": {"shapeID": "north"},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                    },
                }
            ]
        }
        with self.workflow() as workflow:
            canvas = QgsMapCanvas()
            self.addCleanup(canvas.deleteLater)
            preview = ScopePreview(canvas)
            with patch("LDMP.download.download_boundary_geojson", return_value=geojson):
                self.assertTrue(
                    preview.show(
                        [
                            {
                                "source": "admin",
                                "country": "KEN",
                                "key_field": "shapeID",
                                "key": "north",
                            }
                        ]
                    )
                )
            self.assertEqual(len(preview._bands), 1)
            preview.clear()

            iface = Mock()
            iface.mapCanvas.return_value = canvas
            with patch("qgis.utils.iface", iface):
                workflow.panel._preview_scope(
                    {
                        "scope": {
                            "region_ids": [],
                            "land_types": None,
                            "land_cover_classes": None,
                            "land_cover_layer_id": None,
                        },
                        "arr_classes": [1],
                    }
                )
                workflow.panel._scope_preview_finished(None, 1234.5)
            info = iface.messageBar.return_value.pushInfo.call_args.args[1]
            self.assertIn(QtCore.QLocale().toString(1234.5, "f", 2), info)
            self.assertEqual(len(workflow.panel._scope_preview._bands), 1)
            warnings = [
                str(call.args[1])
                for call in iface.messageBar.return_value.pushWarning.call_args_list
            ]
            self.assertFalse(any("could not be displayed" in text for text in warnings))
            workflow.panel._scope_preview.clear()

    def test_scope_preview_without_regions_does_not_claim_whole_area(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            panel._scope_preview = Mock()
            iface = Mock()
            for filters in (
                {"arr_classes": [1]},
                {"land_types": [1]},
                {"land_cover_classes": [3, 4]},
                {},
            ):
                with self.subTest(filters=filters):
                    iface.reset_mock()
                    request = {
                        "scope": {
                            "region_ids": [],
                            "land_types": filters.get("land_types"),
                            "land_cover_classes": filters.get("land_cover_classes"),
                        },
                        "arr_classes": filters.get("arr_classes"),
                    }
                    with (
                        patch("qgis.utils.iface", iface),
                        patch.object(
                            panel, "_scope_preview_configuration", return_value={}
                        ),
                    ):
                        panel._preview_scope(request)
                        iface.messageBar.return_value.pushInfo.assert_not_called()
                        panel._scope_preview_finished(None, 12.5)
                    iface.messageBar.return_value.pushInfo.assert_called_once()
                    self.assertIn(
                        "Eligible area highlighted",
                        iface.messageBar.return_value.pushInfo.call_args.args[1],
                    )

    def test_country_scope_loads_setup_admin_units_and_stages_changes(self):
        from LDMP.ldn_plan_editor import PlanRowDialog, ScopeDialog

        with self.workflow() as workflow:
            panel = workflow.panel
            editor = panel.scenario_editor
            panel._setup()["inputs"]["area"]["admin_country"] = "KEN"
            panel._restore_editor(panel._inputs())
            geojson = {
                "features": [
                    {"properties": {"shapeID": "north", "shapeName": "North"}},
                    {"properties": {"shapeID": "south", "shapeName": "South"}},
                ]
            }
            before = editor.draft_values()
            saved = workflow.settings.value("trends_earth/ldn_planning_setups")

            def choose_scope(dialog):
                self.assertEqual(dialog._region_table.rowCount(), 2)
                dialog._region_table.item(0, 0).setCheckState(
                    QtCore.Qt.CheckState.Checked
                )
                dialog.accept()
                return dialog.result()

            with (
                patch(
                    "LDMP.download.download_boundary_geojson", return_value=geojson
                ) as fetch,
                patch.object(ScopeDialog, "open", new=choose_scope),
            ):
                row_dialog = PlanRowDialog(
                    editor, "intervention", editor._intervention_rows[0]
                )
                row_dialog._edit_scope()
                self.assertEqual(len(row_dialog._regions), 2)
                self.assertEqual(len(row_dialog._scope["region_ids"]), 1)
                row_dialog._edit_scope()
                fetch.assert_called_once_with("KEN", admin_level=1, shape_id=None)
                row_dialog.reject()
                row_dialog.deleteLater()
                self.assertEqual(editor.draft_values(), before)
                self.assertEqual(
                    workflow.settings.value("trends_earth/ldn_planning_setups"), saved
                )

                submit_plan_row(
                    editor, "intervention", lambda dialog: dialog._edit_scope(), "avoid"
                )
                self.assertEqual(len(editor.draft_values()["regions"]), 2)
                self.assertEqual(
                    len(editor.draft_values()["interventions"][0]["region_ids"]), 1
                )

            restored = workflow.open_panel()
            self.assertEqual(
                restored.scenario_editor.draft_values()["interventions"],
                editor.draft_values()["interventions"],
            )
            failing = ScopeDialog(
                None,
                {},
                {},
                {},
                {},
                None,
                Mock(side_effect=OSError("Network unavailable")),
            )
            self.assertIn("Network unavailable", failing._region_status.text())
            failing.deleteLater()

    def test_row_add_edit_cancel_validation_and_delete_actions(self):
        from LDMP.ldn_plan_editor import PlanRowDialog

        with self.workflow() as workflow:
            editor = workflow.panel.scenario_editor
            before = editor.draft_values()
            changed = Mock()
            editor.changed.connect(changed)

            def cancel(dialog):
                dialog.name_edit.setText("Not saved")
                dialog._regions["discard"] = {"name": "Not saved"}
                dialog.reject()
                return dialog.result()

            with patch.object(PlanRowDialog, "open", new=cancel):
                editor.interventions.cellWidget(3, 0).click()
                editor.interventions.cellWidget(0, 2).findChild(
                    QtWidgets.QToolButton, "editRowButton"
                ).click()
            self.assertEqual(editor.draft_values(), before)
            changed.assert_not_called()

            def configure_goal(dialog):
                dialog.name_edit.setText("Restoration")
                dialog.unit.setCurrentIndex(dialog.unit.findData("custom"))
                self.assertFalse(dialog.conversion.isHidden())
                dialog.accept()
                self.assertEqual(dialog.result(), QtWidgets.QDialog.DialogCode.Rejected)
                self.assertIn("positive", dialog.error.text())
                dialog.conversion.setValue(50)

            submit_plan_row(editor, "target", configure_goal)
            self.assertEqual(changed.call_count, 1)
            identifier = editor.draft_values()["goals"][0]["id"]
            submit_plan_row(
                editor,
                "target",
                lambda dialog: dialog.name_edit.setText("Renamed"),
                identifier,
            )
            self.assertEqual(editor.draft_values()["goals"][0]["id"], identifier)
            editor.interventions.cellWidget(2, 2).findChild(
                QtWidgets.QToolButton, "deleteRowButton"
            ).click()
            self.assertIn("Renamed", workflow.warnings[-1])
            self.assertEqual(len(editor.draft_values()["interventions"]), 3)

            editor.interventions.cellWidget(0, 2).findChild(
                QtWidgets.QToolButton, "deleteRowButton"
            ).click()
            self.assertEqual(
                [row["id"] for row in editor.draft_values()["interventions"]],
                ["reduce", "reverse"],
            )
            workflow.panel.scenario_editor.preview_requested.disconnect(
                workflow.panel._preview_scope
            )
            previews = []
            editor.preview_requested.connect(previews.append)
            editor.interventions.cellWidget(1, 2).findChild(
                QtWidgets.QToolButton, "scopePreviewButton"
            ).click()
            self.assertEqual(previews[-1]["arr_classes"], [3])
            self.assertEqual(previews[-1]["row"], 1)
            submit_plan_row(
                editor,
                "intervention",
                lambda dialog: dialog.name_edit.setText("Restoration intervention"),
                "reverse",
            )
            self.assertIn(
                "Restoration intervention", editor.targets.item(0, 0).toolTip()
            )
            draft = editor.draft_values()
            editor.restore(draft)
            self.assertEqual(editor.draft_values(), draft)

            editor.targets.cellWidget(0, 2).findChild(
                QtWidgets.QToolButton, "deleteRowButton"
            ).click()
            self.assertEqual(editor.draft_values()["goals"], [])
            self.assertEqual(editor.targets.rowCount(), 0)
            self.assertTrue(editor.targets.isHidden())
            self.assertFalse(
                editor.findChild(QtWidgets.QPushButton, "addTargetButton").isHidden()
            )

    def test_targets_and_objectives_have_separate_editing_and_order(self):
        from LDMP.ldn_plan_editor import LDNPlanEditor, PlanRowDialog

        with self.workflow():
            editor = LDNPlanEditor()
            self.addCleanup(editor.deleteLater)
            editor.set_land_types({1: "Mountain", 2: "Plateau", 3: "Plain"})

            def add(kind, name, directions, land_type):
                def configure(dialog):
                    self.assertEqual(
                        [
                            dialog.direction.itemData(i)
                            for i in range(dialog.direction.count())
                        ],
                        directions,
                    )
                    self.assertEqual(dialog.amount.isHidden(), kind == "objective")
                    dialog.name_edit.setText(name)
                    dialog._scope["land_types"] = [land_type]
                    if kind == "target":
                        dialog.amount.setValue(20)
                    else:
                        dialog.weight.setValue(2)
                    dialog.accept()

                with patch.object(PlanRowDialog, "open", new=configure):
                    editor.findChild(
                        QtWidgets.QPushButton, f"add{kind.title()}Button"
                    ).click()

            add("objective", "Increase cover", ["maximize", "minimize"], 1)
            add("target", "Area limit", ["at_least", "at_most"], 2)
            add("objective", "Reduce losses", ["maximize", "minimize"], 3)
            initial = editor.draft_values()
            self.assertEqual(
                [goal["name"] for goal in initial["goals"]],
                ["Increase cover", "Area limit", "Reduce losses"],
            )
            target = editor.targets
            objectives = editor.objectives
            self.assertEqual((target.rowCount(), objectives.rowCount()), (1, 2))
            self.assertIn("Weight 2", objectives.item(0, 0).text())
            self.assertIsNone(
                objectives.cellWidget(0, 2).findChild(
                    QtWidgets.QToolButton, "moveDownButton"
                )
            )
            editor.combination.setCurrentIndex(editor.combination.findData("ordered"))
            self.assertTrue(
                objectives.item(0, 0).text().startswith("1. Increase cover")
            )
            self.assertNotIn("Weight", objectives.item(0, 0).text())
            self.assertTrue(target.item(0, 0).text().startswith("Area limit"))
            self.assertIsNone(
                target.cellWidget(0, 2).findChild(
                    QtWidgets.QToolButton, "moveDownButton"
                )
            )
            objectives.cellWidget(0, 2).findChild(
                QtWidgets.QToolButton, "moveDownButton"
            ).click()
            draft = editor.draft_values()
            first, limit, second = initial["goals"]
            self.assertEqual(draft["goals"], [second, limit, first])
            editor.restore(draft)
            self.assertEqual(editor.draft_values(), draft)
            self.assertTrue(objectives.item(0, 0).text().startswith("1. Reduce losses"))

            previews = []
            editor.preview_requested.connect(previews.append)
            for kind, table, land_type in (
                ("target", target, 2),
                ("objective", objectives, 3),
            ):
                table.cellWidget(0, 2).findChild(
                    QtWidgets.QToolButton, "scopePreviewButton"
                ).click()
                self.assertEqual(previews[-1]["row_kind"], kind)
                self.assertEqual(previews[-1]["row"], 0)
                self.assertEqual(previews[-1]["scope"]["land_types"], [land_type])

            def minimize(dialog):
                self.assertTrue(dialog.weight.isHidden())
                dialog.direction.setCurrentIndex(dialog.direction.findData("minimize"))
                dialog.accept()

            with patch.object(PlanRowDialog, "open", new=minimize):
                objectives.cellDoubleClicked.emit(0, 0)
            edited = editor.draft_values()["goals"][0]
            self.assertEqual(edited, {**second, "direction": "minimize"})

    def test_modal_drawing_does_not_cancel_the_row_edit(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry

        from LDMP.ldn_plan_editor import PlanRowDialog, ScopeDialog

        with self.workflow() as workflow:
            editor = workflow.panel.scenario_editor
            before = editor.draft_values()
            pending = []
            geometry = QgsGeometry.fromWkt("POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))")
            crs = QgsCoordinateReferenceSystem("EPSG:4326")

            def capture(dialog, finished):
                dialog.hide()
                pending.append(
                    lambda: (
                        dialog.show(),
                        finished(geometry, crs),
                    )
                )

            with (
                patch("LDMP.planning_regions.capture_polygon", side_effect=capture),
                patch.object(
                    QtWidgets.QInputDialog,
                    "getText",
                    side_effect=[
                        ("", False),
                        ("  ", True),
                        ("  Riparian buffer  ", True),
                    ],
                ),
            ):
                editor._edit_row("intervention", "reverse")
                row_dialog = editor.findChild(PlanRowDialog)
                row_dialog.name_edit.setText("Drawn intervention")
                row_dialog._edit_scope()
                scope_dialog = row_dialog.findChild(ScopeDialog)
                scope_dialog._start_drawing()
                QtWidgets.QApplication.processEvents()
                self.assertFalse(row_dialog.isVisible())
                self.assertFalse(scope_dialog.isVisible())
                self.assertEqual(editor.draft_values(), before)
                pending.pop()()
                self.assertTrue(scope_dialog.isVisible())
                self.assertEqual(scope_dialog.regions(), before["regions"])
                self.assertIsNone(scope_dialog.scope()["region_ids"])

                scope_dialog._start_drawing()
                pending.pop()()
                self.assertEqual(len(workflow.warnings), 1)
                self.assertIn("Enter a name", workflow.warnings[0])
                (region_id,) = scope_dialog.scope()["region_ids"]
                scope_dialog.accept()
                self.assertTrue(row_dialog.isVisible())
                self.assertEqual(editor.draft_values(), before)
                row_dialog.buttons.button(
                    QtWidgets.QDialogButtonBox.StandardButton.Save
                ).click()
                updated = editor.draft_values()
                self.assertEqual(
                    updated["interventions"][2]["name"], "Drawn intervention"
                )
                self.assertEqual(updated["interventions"][2]["region_ids"], [region_id])
                self.assertEqual(
                    updated["regions"][region_id]["name"], "Riparian buffer"
                )

    def test_intervention_outcomes_and_land_cover_transitions_round_trip(self):
        from LDMP.ldn_plan_editor import LDNPlanEditor, PlanRowDialog

        with self.workflow() as workflow:
            editor = LDNPlanEditor()
            self.addCleanup(editor.deleteLater)
            editor._scope_cover_key = "cover"
            editor._land_cover_classes["cover"] = {
                1: "Tree-covered",
                2: "Grassland",
            }
            cost_raster = write_raster(
                workflow.inputs / "avoid-costs.tif",
                [np.ones((SIZE, SIZE), dtype=np.float32)],
            )

            def configure_avoid(dialog):
                for raster in (dialog.effectiveness_raster, dialog.cost_raster):
                    labels = [
                        label.text()
                        for label in raster.findChildren(QtWidgets.QLabel)
                        if label.isVisible() and label.buddy() is raster.band
                    ]
                    self.assertIn("Band number:", labels)
                dialog.outcome_responses["productivity_gain"].setValue(0.1)
                dialog.land_cover_transition.setCurrentIndex(
                    dialog.land_cover_transition.findData(1)
                )
                self.assertFalse(dialog.cost_classes.isEnabled())
                dialog.cost_raster.path.setText(str(cost_raster))
                self.assertTrue(dialog.cost_classes.isEnabled())
                dialog.cost_classes.setValue(12)

            submit_plan_row(editor, "intervention", configure_avoid, "avoid")
            avoid = next(
                row
                for row in editor.draft_values()["interventions"]
                if row["id"] == "avoid"
            )
            self.assertEqual(avoid["cost_raster_path"], str(cost_raster))
            self.assertEqual(avoid["cost_classes"], 12)
            self.assertEqual(avoid["land_cover_transition_to"], 1)
            self.assertEqual(
                avoid["outcome_responses"]["productivity_gain"],
                {
                    "value_per_ha": 0.1,
                    "unit": "index points",
                    "period": "by target year",
                },
            )

            goal_record = {
                "id": "goal-test",
                "name": "Productivity response",
                "intervention_ids": ["avoid"],
                "value_layer_id": None,
                "outcome_id": None,
                "direction": "at_least",
                "amount": 0,
                "unit": "km2",
                "weight": 1.0,
                "counting": "treated_area",
                **editor._record_scope({}),
            }
            invalid_goal = PlanRowDialog(editor, "target", goal_record)
            counting = invalid_goal.counting
            item_tips = {
                counting.itemData(i): counting.itemData(
                    i, QtCore.Qt.ItemDataRole.ToolTipRole
                )
                for i in range(counting.count())
            }
            self.assertEqual(
                set(item_tips), {"treated_area", "effective_area", "net_bau"}
            )
            self.assertTrue(all(item_tips.values()))
            self.assertEqual(counting.toolTip(), item_tips["treated_area"])
            counting.setCurrentIndex(counting.findData("net_bau"))
            self.assertEqual(counting.toolTip(), item_tips["net_bau"])
            invalid_goal.intervention_choices.set_options(
                [(row["name"], row["id"]) for row in editor._intervention_rows],
                ["avoid", "reduce"],
            )
            invalid_goal.measure.setCurrentIndex(
                invalid_goal.measure.findData("outcome:productivity_gain")
            )
            self.assertIn("per treated hectare", counting.toolTip())
            invalid_goal.amount.setValue(10)
            invalid_goal.buttons.button(
                QtWidgets.QDialogButtonBox.StandardButton.Save
            ).click()
            self.assertEqual(
                invalid_goal.result(), QtWidgets.QDialog.DialogCode.Rejected
            )
            self.assertIn("Every selected intervention", invalid_goal.error.text())
            invalid_goal.deleteLater()

            def configure_reduce(dialog):
                dialog.outcome_responses["productivity_gain"].setValue(0.05)

            submit_plan_row(editor, "intervention", configure_reduce, "reduce")

            def configure_goal(dialog):
                dialog.intervention_choices.set_options(
                    [(row["name"], row["id"]) for row in editor._intervention_rows],
                    ["avoid", "reduce"],
                )
                dialog.measure.setCurrentIndex(
                    dialog.measure.findData("outcome:productivity_gain")
                )
                dialog.amount.setValue(10)
                self.assertFalse(dialog.counting.isEnabled())
                self.assertEqual(dialog.counting.currentData(), "treated_area")

            submit_plan_row(editor, "target", configure_goal)
            goal = editor.draft_values()["goals"][0]
            self.assertEqual(goal["outcome_id"], "productivity_gain")
            self.assertEqual(goal["unit"], "outcome")
            self.assertEqual(goal["amount"], 10)
            self.assertEqual(goal["counting"], "treated_area")

    def test_summary_tables_fit_480_pixel_editor(self):
        from qgis.PyQt import QtGui

        from LDMP.ldn_plan_editor import LDNPlanEditor, PlanRowDialog

        with self.workflow():
            editor = LDNPlanEditor()
            self.addCleanup(editor.deleteLater)
            editor._regions = {
                str(index): {"name": f"Long administrative district name {index}"}
                for index in range(20)
            }

            def configure_goal(dialog):
                dialog.name_edit.setText("A long restoration goal name " * 4)
                dialog.amount.setValue(25)
                dialog._scope["region_ids"] = list(editor._regions)

            submit_plan_row(editor, "target", configure_goal)
            for name in ("Increase cover", "Reduce degradation"):
                submit_plan_row(
                    editor,
                    "objective",
                    lambda dialog, name=name: dialog.name_edit.setText(name),
                )
            editor.combination.setCurrentIndex(editor.combination.findData("ordered"))
            editor.resize(480, 900)
            editor.show()
            for background, text in (("#ffffff", "#000000"), ("#252525", "#ffffff")):
                palette = editor.palette()
                palette.setColor(
                    QtGui.QPalette.ColorRole.Base, QtGui.QColor(background)
                )
                palette.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor(text))
                editor.setPalette(palette)
                QtWidgets.QApplication.processEvents()
                self.assertLessEqual(editor.width(), 480)
                for table in (editor.interventions, editor.targets, editor.objectives):
                    self.assertEqual(table.horizontalScrollBar().maximum(), 0)
                    for row in range(
                        table.rowCount() - int(table is editor.interventions)
                    ):
                        actions = table.cellWidget(row, 2)
                        for button in actions.findChildren(QtWidgets.QToolButton):
                            self.assertTrue(actions.rect().contains(button.geometry()))
                            self.assertFalse(button.icon().isNull())
                            self.assertTrue(button.accessibleName())
                        action_rect = table.visualRect(table.model().index(row, 2))
                        self.assertLessEqual(
                            action_rect.right(), table.viewport().width()
                        )
                        if table is not editor.interventions:
                            self.assertLess(
                                action_rect.bottom(), table.viewport().height()
                            )
            self.assertIn("(+18 more)", editor.targets.item(0, 1).text())
            self.assertIn("district name 19", editor.targets.item(0, 1).toolTip())
            dialog = PlanRowDialog(editor, "intervention", editor._intervention_rows[0])
            dialog.resize(540, 480)
            dialog.show()
            QtWidgets.QApplication.processEvents()
            self.assertLessEqual(dialog.height(), 480)
            self.assertLessEqual(dialog.minimumSizeHint().height(), 480)
            dialog.deleteLater()

    def test_panel_replaces_pixel_selection_and_spatial_targets_with_goals(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            self.assertEqual(
                set(panel.section_groups) - {"results"},
                {"prepare", "goals", "scenario"},
            )
            self.assertNotIn("candidate", panel.combos)
            self.assertEqual(panel.scenario_editor.interventions.rowCount(), 4)
            self.assertEqual(panel.scenario_editor.targets.rowCount(), 0)
            self.assertEqual(panel.scenario_editor.objectives.rowCount(), 0)
            self.assertEqual(panel.scenario_editor.draft_values()["goals"], [])

            def configure_goal(dialog):
                dialog.name_edit.setText("Restoration")
                dialog.amount.setValue(2)
                dialog.unit.setCurrentIndex(dialog.unit.findData("custom"))
                dialog.conversion.setValue(50)

            submit_plan_row(panel.scenario_editor, "target", configure_goal)
            draft = panel.scenario_editor.draft_values()
            self.assertEqual(draft["goals"][0]["hectares_per_unit"], 50)
            self.assertEqual(draft["optimization_settings"]["objective"], "min_cost")
            self.assertTrue(draft["optimization_settings"]["compactness"])
            self.assertIsNone(draft["optimization_settings"]["compactness_strength"])
            self.assertEqual(draft["optimization_settings"]["risk_bins"], 32)
            self.assertEqual(draft["optimization_settings"]["max_strata"], 2_000_000)
            self.assertEqual(
                draft["optimization_settings"]["compactness_mode"], "balanced"
            )
            self.assertEqual(draft["optimization_settings"]["threads"], 0)
            self.assertEqual(draft["optimization_settings"]["worker_threads"], 1)
            self.assertEqual(
                draft["optimization_settings"]["compactness_balance"], "auto"
            )
            self.assertEqual(
                draft["optimization_settings"]["compactness_max_loss_percent"], 10
            )
            weights = draft["optimization_settings"]["compactness_action_weights"]
            intervention_ids = [row["id"] for row in draft["interventions"]]
            self.assertTrue(intervention_ids)
            for intervention_id in intervention_ids:
                self.assertEqual(weights[intervention_id][intervention_id], 1.0)
            self.assertIsNone(
                draft["optimization_settings"]["compactness_time_limit_seconds"]
            )
            self.assertTrue(panel.scenario_editor.compactness_group.isEnabled())
            self.assertTrue(panel.scenario_editor.compactness_group.isCollapsed())
            self.assertEqual(panel.scenario_editor.compactness_time_limit.value(), 0)

            draft["optimization_settings"].update(
                compactness=False,
                compactness_mode="fast",
                threads=2,
                worker_threads=2,
                compactness_balance="efficient",
                compactness_max_loss_percent=12,
                compactness_action_weights={
                    intervention_ids[0]: {
                        intervention_ids[0]: 1.0,
                        intervention_ids[1]: 0.5,
                    },
                    intervention_ids[1]: {
                        intervention_ids[0]: 0.5,
                        intervention_ids[1]: 1.0,
                    },
                },
                compactness_time_limit_seconds=90,
                compactness_strength=2.5,
                compactness_weight=4.0,
                compactness_slack_percent=12.5,
                compactness_mip_gap=0.05,
                compactness_max_candidates=1000,
                cost_risk_bins=16,
                cost_raster_path=str(
                    write_raster(
                        workflow.inputs / "legacy-costs.tif",
                        [np.ones((SIZE, SIZE), dtype=np.float32)],
                    )
                ),
                max_strata=750_000,
            )
            del draft["optimization_settings"]["risk_bins"]
            del draft["optimization_settings"]["planning_unit_size_km"]
            panel.scenario_editor.restore(draft)
            self.assertTrue(panel.scenario_editor.compactness_group.isEnabled())
            self.assertFalse(panel.scenario_editor.compactness_balance.isEnabled())
            self.assertFalse(panel.scenario_editor.compactness_max_loss.isEnabled())
            restored = panel.scenario_editor.draft_values()
            settings = restored["optimization_settings"]
            self.assertFalse(settings["compactness"])
            self.assertEqual(settings["compactness_mode"], "fast")
            self.assertEqual(settings["threads"], 2)
            self.assertEqual(settings["worker_threads"], 2)
            self.assertEqual(settings["compactness_balance"], "efficient")
            self.assertEqual(settings["compactness_max_loss_percent"], 12)
            self.assertEqual(
                settings["compactness_action_weights"][intervention_ids[0]][
                    intervention_ids[1]
                ],
                0.5,
            )
            self.assertEqual(settings["compactness_time_limit_seconds"], 90)
            self.assertIsNone(settings["compactness_strength"])
            self.assertNotIn("compactness_weight", settings)
            self.assertNotIn("compactness_slack_percent", settings)
            self.assertNotIn("compactness_mip_gap", settings)
            # Settings without a widget survive editing.
            self.assertEqual(settings["compactness_max_candidates"], 1000)
            self.assertTrue(
                panel.scenario_editor.compactness_restore_defaults.isEnabled()
            )
            panel.scenario_editor.compactness_balance.setCurrentIndex(
                panel.scenario_editor.compactness_balance.findData("compact")
            )
            panel.scenario_editor.compactness_max_loss.setValue(30)
            panel.scenario_editor.compactness_action_weights.cellWidget(0, 1).setValue(
                0.8
            )
            self.assertEqual(
                panel.scenario_editor.compactness_action_weights.cellWidget(
                    1, 0
                ).value(),
                0.8,
            )
            panel.scenario_editor.compactness_time_limit.setValue(123)
            panel.scenario_editor.compactness_restore_defaults.click()
            restored_defaults = panel.scenario_editor.draft_values()[
                "optimization_settings"
            ]
            self.assertTrue(restored_defaults["compactness"])
            self.assertIsNone(restored_defaults["compactness_strength"])
            self.assertEqual(restored_defaults["compactness_balance"], "auto")
            self.assertEqual(restored_defaults["compactness_max_loss_percent"], 10)
            self.assertEqual(
                restored_defaults["compactness_action_weights"][intervention_ids[0]][
                    intervention_ids[1]
                ],
                0.0,
            )
            self.assertIsNone(restored_defaults["compactness_time_limit_seconds"])
            # Legacy plan-wide cost settings migrate to risk classes and to
            # every intervention's own cost raster.
            self.assertEqual(settings["risk_bins"], 16)
            self.assertNotIn("cost_risk_bins", settings)
            self.assertNotIn("cost_raster_path", settings)
            self.assertTrue(restored["interventions"])
            for row in restored["interventions"]:
                self.assertEqual(
                    row["cost_raster_path"],
                    str(workflow.inputs / "legacy-costs.tif"),
                )
                self.assertEqual(row["cost_classes"], 16)
            self.assertEqual(settings["max_strata"], 750_000)
            self.assertIsNone(settings["planning_unit_size_km"])

            panel.scenario_editor.set_scope_choices(
                selected="missing-job:1",
                selected_legend={"2": "Forest"},
            )
            self.assertEqual(
                panel.scenario_editor._land_cover_classes["missing-job:1"],
                {2: "Forest"},
            )
            self.assertEqual(
                panel.scenario_editor._scope_land_cover_value()["class_legend"],
                {"2": "Forest"},
            )

    def test_country_training_setups_load_run_and_export(self):
        setup_dir = (
            Path(__file__).resolve().parents[1]
            / "docs/source/for_users/training/ldn-setups"
        )
        nesting = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "LDMP/data/land_cover_nesting_unccd_esa.json"
            ).read_text()
        )
        nesting["child"] = copy.deepcopy(nesting["parent"])
        nesting["nesting"] = {
            str(item["code"]): [item["code"]] for item in nesting["child"]["key"]
        }
        nodata = nesting["child"]["nodata"]["code"]
        nesting["nesting"][str(nodata)] = [nodata]
        setup_paths = sorted(setup_dir.glob("*.json"))
        self.assertEqual(len(setup_paths), 6)
        for setup_path in setup_paths:
            with (
                self.subTest(setup=setup_path.name),
                patch(f"{__name__}.PIXEL", 0.1),
                self.workflow() as workflow,
            ):
                template = json.loads(setup_path.read_text())["setup"]
                workflow.set_area(
                    write_aoi(workflow.inputs / "country.geojson", 0, 0, 1, 1)
                )
                rows = np.broadcast_to(np.arange(SIZE)[:, None], (SIZE, SIZE))
                cover = np.where(rows < 3, 1, np.where(rows < 7, 2, 3))
                lpd = np.where(rows % 2 == 0, 3, 4)
                soc = np.broadcast_to(rows + 1.0, (SIZE, SIZE))
                female_population = np.broadcast_to(SIZE - rows + 1.0, (SIZE, SIZE))
                # Band numbers differ from both templates, with decoys of
                # the same name, so references can only match by metadata.
                arrays = [np.zeros((SIZE, SIZE))] * 56
                arrays[40] = lpd
                arrays[44] = cover
                arrays[45] = cover
                arrays[49] = soc
                arrays[54] = female_population
                path = write_raster(
                    workflow.inputs / "package.tif", arrays, gdal.GDT_Float32
                )
                package = sdg_job(path, "Public package stand-in", 2001, 2015)
                raster = next(iter(package.results.rasters.values()))
                raster.bands = [
                    JobBand(name="Unused training band", metadata={}) for _ in range(56)
                ]
                raster.bands[40] = JobBand(
                    name=ld_config.TE_LPD_BAND_NAME,
                    metadata={"year_initial": 2008, "year_final": 2023},
                )
                raster.bands[44] = JobBand(
                    name=ld_config.LC_BAND_NAME[0],
                    metadata={"year": 2015, "nesting": json.dumps(nesting)},
                )
                raster.bands[45] = JobBand(
                    name=ld_config.LC_BAND_NAME[0],
                    metadata={"year": 2022, "nesting": json.dumps(nesting)},
                )
                raster.bands[48] = JobBand(
                    name="Soil organic carbon",
                    metadata={"year": 2015},
                )
                raster.bands[49] = JobBand(
                    name="Soil organic carbon",
                    metadata={"year": 2022},
                )
                for index, sex in ((53, "male"), (54, "female")):
                    raster.bands[index] = JobBand(
                        name="Population (number of people)",
                        metadata={
                            "source": "WorldPop (gender breakdown)",
                            "type": sex,
                            "year": 2023,
                            "units": "people per hectare",
                        },
                    )
                job_manager.write_job_metadata_file(package)
                job_manager.import_job(package, job_manager.get_job_file_path(package))
                workflow.panel.refresh()
                old_cover = template["scope_land_cover"]
                new_cover_key = f"{package.id}:46"
                expected_band_indices = {
                    "Soil organic carbon": 50,
                    "Population (number of people)": 55,
                }
                setup_to_import = setup_path
                if setup_path.name in (
                    "colombia-02-silvopastoral.json",
                    "colombia-03-budget.json",
                ):
                    intervention_raster = write_raster(
                        workflow.inputs / "intervention-raster.tif",
                        [
                            np.full((SIZE, SIZE), 20.0),
                            np.broadcast_to(rows + 1.0, (SIZE, SIZE)),
                            np.broadcast_to((rows + 1.0) / SIZE, (SIZE, SIZE)),
                        ],
                    )
                    template["interventions"][-1].update(
                        effectiveness_raster_path=str(intervention_raster),
                        effectiveness_raster_band=3,
                        effectiveness_classes=4,
                    )
                    if setup_path.name == "colombia-02-silvopastoral.json":
                        template["interventions"][0].update(
                            cost_raster_path=str(intervention_raster),
                            cost_raster_band=2,
                            cost_classes=4,
                        )
                    else:
                        # The 0.1-degree test cells are much larger than the
                        # real planning grid, so give the test budget enough
                        # room to allocate at least one whole cell.
                        template["optimization_settings"]["budget"] = 10_000
                    setup_envelope = json.loads(setup_path.read_text())
                    setup_envelope["setup"] = template
                    setup_to_import = workflow.base_dir / "configured-input.json"
                    setup_to_import.write_text(json.dumps(setup_envelope))
                expected = json.loads(
                    json.dumps(template).replace(
                        f"{old_cover['job_id']}:{old_cover['band_index']}",
                        new_cover_key,
                    )
                )
                resolve_dialogs = []

                def resolve(dialog, resolve_dialogs=resolve_dialogs):
                    resolve_dialogs.append(dialog)
                    return QtWidgets.QDialog.DialogCode.Accepted

                with (
                    patch(
                        "LDMP.ldn_planning_panel.choose_input_files",
                        return_value=str(setup_to_import),
                    ),
                    patch.object(DlgResolveDatasets, "exec", new=resolve),
                ):
                    workflow.panel._import_setup()
                self.assertEqual(len(resolve_dialogs), 1)
                panel = workflow.panel
                setup = panel._setup()
                self.assertEqual(
                    (
                        setup["scope_land_cover"]["job_id"],
                        setup["scope_land_cover"]["band_index"],
                    ),
                    (str(package.id), 46),
                )
                for layer in setup["value_layers"]:
                    if layer.get("job_id") is None:
                        continue
                    self.assertEqual(layer["job_id"], str(package.id))
                    self.assertEqual(
                        layer["band_index"], expected_band_indices[layer["band_name"]]
                    )
                self.assertEqual(
                    panel._inputs()["area"]["sha256"], workflow.area_checksum()
                )
                self.assertEqual(panel._inputs()["selections"], {})
                self.assertEqual(setup["goals"], expected["goals"])
                editor = panel.scenario_editor
                for table, directions in (
                    (editor.targets, {"at_least", "at_most"}),
                    (editor.objectives, {"maximize", "minimize"}),
                ):
                    self.assertEqual(
                        [
                            table.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)
                            for row in range(table.rowCount())
                        ],
                        [
                            goal["id"]
                            for goal in template["goals"]
                            if goal["direction"] in directions
                        ],
                    )
                if setup_path.name in (
                    "colombia-03-budget.json",
                    "kenya-02-forest.json",
                ):
                    objectives = [
                        goal
                        for goal in template["goals"]
                        if goal["direction"] in ("maximize", "minimize")
                    ]
                    self.assertEqual(len(objectives), 2)
                    self.assertTrue(
                        all(goal["direction"] == "maximize" for goal in objectives)
                    )
                    self.assertEqual(
                        [goal["id"] for goal in objectives],
                        (
                            [
                                "maximize-anr-effective-area",
                                "maximize-women-on-treated-land",
                            ]
                            if setup_path.name == "colombia-03-budget.json"
                            else [
                                "maximize-soil-carbon",
                                "maximize-women-on-protected-land",
                            ]
                        ),
                    )
                    if setup_path.name == "colombia-03-budget.json":
                        self.assertEqual(objectives[0]["counting"], "effective_area")
                    self.assertEqual(
                        template["optimization_settings"]["objective_combination"],
                        "weighted",
                    )
                    population_layer = next(
                        layer
                        for layer in template["value_layers"]
                        if layer["id"] == "female-population-2023"
                    )
                    self.assertEqual(
                        population_layer["band_metadata"]["type"], "female"
                    )
                    self.assertEqual(population_layer["kind"], "density_per_ha")
                    self.assertEqual(population_layer["unit"], "women")
                restored = panel.scenario_editor.draft_values()["interventions"]
                self.assertEqual(len(restored), len(template["interventions"]))
                for actual, wanted in zip(restored, expected["interventions"]):
                    self.assertEqual({key: actual[key] for key in wanted}, wanted)

                def configure_arr(dialog, package=package, workflow=workflow):
                    select_job_band(
                        dialog.combo_status,
                        workflow.baselines["baseline"].id,
                        dialog,
                        "status",
                    )
                    dialog.chk_use_trajectory.setChecked(True)
                    select_job_band(
                        dialog.combo_lpd,
                        package.id,
                        dialog,
                        "lpd",
                        band_index=41,
                    )

                workflow.dialog_actions.append(configure_arr)
                panel.step_buttons["arr"].click()
                QtWidgets.QApplication.processEvents()
                workflow.select_baseline("baseline")
                before = len(workflow.submitted)
                panel.step_buttons["scenario"].click()
                QtWidgets.QApplication.processEvents()
                self.assertEqual(workflow.exceptions + workflow.errors, [])
                self.assertEqual(len(workflow.submitted), before + 1)
                plan = workflow.submitted[-1]
                self.assertEqual(plan.status, te_jobs.JobStatus.GENERATED_LOCALLY)
                self.assertTrue(Path(plan.results.uri.uri).is_file())
                if setup_path.name in (
                    "colombia-02-silvopastoral.json",
                    "colombia-03-budget.json",
                ):
                    scenario_bands = plan.results.rasters[DataType.INT16.value].bands
                    self.assertTrue(
                        any(
                            band.metadata.get("scenario_land_cover_transition")
                            for band in scenario_bands
                        )
                    )
                allocation = report(plan)["optimization"]["allocation"]
                settings = template["optimization_settings"]
                if settings["budget"] is not None:
                    self.assertLessEqual(
                        allocation["actual_cost"], settings["budget"] + 1e-6
                    )
                elif setup_path.name in (
                    "colombia-01-conservation.json",
                    "kenya-01-productivity.json",
                ):
                    self.assertEqual(allocation["status"], "whole_pixel_gap")
                    self.assertTrue(
                        all(
                            goal["satisfied"]
                            for goal in allocation["goals"]
                            if goal["direction"] == "at_most"
                        )
                    )
                    self.assertTrue(
                        any(
                            goal["direction"] == "at_least" and goal["shortfall"] > 0
                            for goal in allocation["goals"]
                        )
                    )
                else:
                    self.assertTrue(all(g["satisfied"] for g in allocation["goals"]))
                if settings["objective"] == "max_benefit":
                    self.assertGreater(
                        allocation["objectives"][0]["value"],
                        0,
                        allocation,
                    )
                if setup_path.name in (
                    "colombia-03-budget.json",
                    "kenya-02-forest.json",
                ):
                    self.assertEqual(len(allocation["objectives"]), 2)
                    self.assertTrue(
                        all(
                            objective["value"] > 0
                            and objective["share_of_best"] is not None
                            for objective in allocation["objectives"]
                        )
                    )
                if setup_path.name == "colombia-02-silvopastoral.json":
                    raster_input = report(plan)["optimization"]["intervention_rasters"][
                        "restore-pasture"
                    ]
                    self.assertEqual(raster_input["cost"]["band_index"], 2)
                    self.assertEqual(raster_input["effectiveness"]["band_index"], 3)
                    self.assertNotEqual(
                        raster_input["cost"]["area_weighted_mean_on_allocated_pixels"],
                        20.0,
                    )
                export_path = workflow.base_dir / "configured-setup.json"
                with patch.object(
                    QtWidgets.QFileDialog,
                    "getSaveFileName",
                    return_value=(str(export_path), ""),
                ):
                    panel._export_setup()
                exported = json.loads(export_path.read_text())
                self.assertEqual(exported["setup"]["goals"], expected["goals"])
                self.assertNotIn("id", exported["setup"])
                self.assertEqual(workflow.exceptions + workflow.errors, [])

    def test_plan_reuses_arr_loss_probability_and_band(self):
        with self.workflow() as workflow:
            panel = workflow.panel
            for key in ("arr", "land_types"):
                actions = (
                    panel.step_buttons[key].parentWidget().layout().itemAt(0).layout()
                )
                self.assertIsInstance(actions, QtWidgets.QHBoxLayout)
                self.assertLess(
                    actions.indexOf(panel.combos[key]),
                    actions.indexOf(panel.map_buttons[key]),
                )
                self.assertLess(
                    actions.indexOf(panel.map_buttons[key]),
                    actions.indexOf(panel.step_buttons[key]),
                )
            risk_path = write_raster(
                workflow.inputs / "loss-probability.tif",
                [
                    np.full((SIZE, SIZE), 0.2, dtype=np.float32),
                    np.full((SIZE, SIZE), 0.4, dtype=np.float32),
                ],
            )

            def configure_arr(dialog):
                select_job_band(
                    dialog.combo_status,
                    workflow.baselines["baseline"].id,
                    dialog,
                    "status",
                )
                dialog.chk_use_risk.setChecked(True)
                dialog._risk_path = str(risk_path)
                dialog.spin_risk_band.setValue(2)
                dialog.chk_risk_probability.setChecked(True)

            workflow.dialog_actions.append(configure_arr)
            panel.step_buttons["arr"].click()
            QtWidgets.QApplication.processEvents()
            workflow.select_baseline("baseline")
            panel.years["target_year"].setValue(2030)

            def configure_goal(dialog):
                dialog.name_edit.setText("Net improvement")
                dialog.amount.setValue(0.1)
                dialog.counting.setCurrentIndex(dialog.counting.findData("net_bau"))

            submit_plan_row(panel.scenario_editor, "target", configure_goal)
            editor = panel.scenario_editor
            self.assertFalse(hasattr(editor, "risk_path"))
            self.assertNotIn(
                "risk_raster_path",
                editor.draft_values()["optimization_settings"],
            )
            editor.compactness.setChecked(False)

            run_params = panel._scenario_params(check_files=True)
            self.assertEqual(run_params["risk_raster_path"], str(risk_path))
            self.assertEqual(run_params["risk_raster_band_index"], 2)
            self.assertIn("risk_raster_path", run_params["input_checksums"])

            panel.step_buttons["scenario"].click()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(workflow.exceptions + workflow.errors, [])
            plan = workflow.submitted[-1]
            self.assertEqual(plan.params["risk_raster_path"], str(risk_path))
            self.assertEqual(plan.params["risk_raster_band_index"], 2)

    def test_panel_runs_optimized_allocation_and_bau_evaluation(self):
        from importlib.util import find_spec

        if find_spec("te_algorithms.gdal.land_deg.ldn_optimization") is None:
            self.skipTest(
                "The installed te_algorithms package does not include LDN optimization yet."
            )
        with self.workflow() as workflow:
            run_arr_from_panel(workflow)

            editor = workflow.panel.scenario_editor
            regions = add_west_region(workflow, editor)
            region_id = next(iter(regions))
            scope = {
                "region_ids": [region_id],
                "land_types": None,
                "land_cover_classes": None,
                "land_cover_layer_id": None,
            }

            def configure_scope(dialog):
                dialog._scope = copy.deepcopy(scope)

            submit_plan_row(editor, "intervention", configure_scope, "reverse")

            def configure_goal(dialog):
                dialog.name_edit.setText("Restore degraded land")
                dialog.amount.setValue(0.1)
                dialog._scope = copy.deepcopy(scope)

            submit_plan_row(editor, "target", configure_goal)
            editor.planning_unit_size.setValue(3.25)
            setup = editor.draft_values()
            editor.planning_unit_size.setValue(0)
            self.assertIsNone(
                editor.draft_values()["optimization_settings"]["planning_unit_size_km"]
            )
            editor.restore(setup)
            editor.worker_threads.setValue(2)
            workflow.panel.setup_name_edit.setText("Optimized test plan")
            workflow.panel.setup_name_save_button.click()
            run_params = workflow.panel._scenario_params(check_files=True)
            self.assertEqual(len(run_params["region_source_paths"]), 1)
            self.assertIn("region_source_0", run_params["input_checksums"])
            workflow.panel.step_buttons["scenario"].click()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(workflow.exceptions + workflow.errors, [])

            plan = workflow.submitted[-1]
            self.assertEqual(plan.status, te_jobs.JobStatus.GENERATED_LOCALLY)
            self.assertEqual(plan.results.name, "ldn-planning-plan")
            report_data = plan.results.data["report"]
            self.assertIn("optimization", report_data)
            self.assertIn("projection", report_data)
            optimization = report_data["optimization"]
            self.assertEqual(optimization["settings"]["planning_unit_size_km"], 3.25)
            self.assertEqual(optimization["planning_units"]["cell_width_pixels"], 3)
            runtime = optimization["runtime_seconds"]
            self.assertGreaterEqual(runtime["planning_units"], 0)
            self.assertGreaterEqual(runtime["compactness"], 0)
            self.assertTrue(optimization["parallel_analysis_tasks"])
            self.assertIn("bau_evaluation", runtime)
            self.assertIn("scenario_evaluation", runtime)
            self.assertIn("timings_seconds", optimization["compactness"])
            self.assertEqual(
                report_data["optimization"]["scope_labels"]["goals"][
                    run_params["goals"][0]["id"]
                ]["applies_to"]["summary"],
                "West",
            )
            self.assertTrue(Path(plan.results.uri.uri).is_file())
            run_arr_from_panel(workflow)
            workflow.panel._setup()["comparison_job_id"] = str(plan.id)
            workflow.panel.step_buttons["scenario"].click()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(workflow.exceptions + workflow.errors, [])
            comparison_plan = workflow.submitted[-1]
            self.assertNotEqual(comparison_plan.id, plan.id)
            self.assertNotEqual(
                comparison_plan.params["arr_layer_path"], plan.params["arr_layer_path"]
            )
            self.assertEqual(
                comparison_plan.status, te_jobs.JobStatus.GENERATED_LOCALLY
            )
            comparison = comparison_plan.results.data["report"]["saved_plan_comparison"]
            self.assertEqual(comparison["previous_job_id"], str(plan.id))
            self.assertTrue(
                all(row["difference"] == 0 for row in comparison["metrics"])
            )

    def test_panel_maximizes_value_layer_on_share_of_land_with_exclusions(self):
        """'Maximize SOC by treating at most 30 % of land', outside the west."""
        from importlib.util import find_spec

        from LDMP import ldn_planning_assets
        from LDMP.ldn_plan_editor import ScopeDialog

        if find_spec("te_algorithms.gdal.land_deg.ldn_value_layers") is None:
            self.skipTest("The installed te_algorithms has no value layers yet.")
        with self.workflow() as workflow:
            run_arr_from_panel(workflow)
            editor = workflow.panel.scenario_editor
            regions = add_west_region(workflow, editor)

            def define_value_layer(dialog):
                dialog.name_edit.setText("Soil organic carbon")
                dialog.kind_combo.setCurrentIndex(
                    dialog.kind_combo.findData("density_per_ha")
                )
                dialog.unit_edit.setText("t C")
                self.assertEqual(dialog.bins.value(), 32)
                dialog.bins.setValue(64)
                dialog._accept()
                return dialog.result()

            with (
                patch.object(
                    ldn_planning_assets,
                    "choose_value_source",
                    return_value=(workflow.capital_input, None),
                ),
                patch.object(
                    ldn_planning_assets.DlgValueLayer, "exec", new=define_value_layer
                ),
            ):
                editor.value_layer_table.cellWidget(0, 0).click()
            layer_id = editor.draft_values()["value_layers"][0]["id"]

            def edit_value_layer(dialog):
                self.assertEqual(dialog.bins.value(), 64)
                dialog.bins.setValue(48)
                dialog._accept()
                return dialog.result()

            with patch.object(
                ldn_planning_assets.DlgValueLayer, "exec", new=edit_value_layer
            ):
                editor.value_layer_table.cellWidget(0, 2).findChild(
                    QtWidgets.QToolButton, "editValueLayerButton"
                ).click()
            draft = editor.draft_values()
            self.assertEqual(draft["value_layers"][0]["bins"], 48)
            editor.restore(draft)
            self.assertEqual(editor.draft_values()["value_layers"][0]["bins"], 48)
            self.assertIn("48", editor.value_layer_table.item(0, 1).text())

            def exclude_west(dialog):
                dialog._region_table.set_options(
                    [(region["name"], key) for key, region in regions.items()],
                    list(regions),
                )
                dialog.accept()

            with patch.object(ScopeDialog, "open", new=exclude_west):
                editor.exclusion_button.click()
            self.assertIn("West", editor.exclusion_summary.text())

            everywhere = ["avoid", "reduce", "reverse"]

            def limit_area(dialog):
                dialog.name_edit.setText("Treat at most 30 %")
                dialog.intervention_choices.set_options(
                    [(row["name"], row["id"]) for row in editor._intervention_rows],
                    everywhere,
                )
                dialog.direction.setCurrentIndex(dialog.direction.findData("at_most"))
                dialog.amount.setValue(30)
                dialog.unit.setCurrentIndex(dialog.unit.findData("percent_eligible"))

            def maximize_soc(dialog):
                dialog.name_edit.setText("Maximize SOC")
                dialog.intervention_choices.set_options(
                    [(row["name"], row["id"]) for row in editor._intervention_rows],
                    everywhere,
                )
                measure_index = dialog.measure.findData("value:" + layer_id)
                self.assertGreaterEqual(measure_index, 0)
                dialog.measure.setCurrentIndex(measure_index)
                dialog.direction.setCurrentIndex(dialog.direction.findData("maximize"))
                self.assertTrue(dialog.amount.isHidden())
                self.assertFalse(dialog.weight.isHidden())

            submit_plan_row(editor, "target", limit_area)
            submit_plan_row(editor, "objective", maximize_soc)
            editor.objective.setCurrentIndex(editor.objective.findData("max_benefit"))
            self.assertTrue(editor.combination.isHidden())
            # The 'at most' target limits the plan, so no budget is needed.
            self.assertTrue(editor.objective_hint.isHidden())
            editor.value_layer_table.cellWidget(0, 2).findChild(
                QtWidgets.QToolButton, "deleteValueLayerButton"
            ).click()
            self.assertIn("Maximize SOC", workflow.warnings[-1])

            workflow.panel.setup_name_edit.setText("Forest carbon plan")
            workflow.panel.setup_name_save_button.click()
            run_params = workflow.panel._scenario_params(check_files=True)
            self.assertEqual(
                run_params["value_layers"][0]["path"],
                ldn_planning_assets.input_path(workflow.capital_input),
            )
            self.assertIn(f"value_layer_{layer_id}", run_params["input_checksums"])
            self.assertEqual(run_params["value_layers"][0]["bins"], 48)
            self.assertEqual(run_params["exclusions"]["region_ids"], list(regions))
            workflow.panel.step_buttons["scenario"].click()
            QtWidgets.QApplication.processEvents()
            self.assertEqual(workflow.exceptions + workflow.errors, [])

            plan = workflow.submitted[-1]
            self.assertEqual(plan.status, te_jobs.JobStatus.GENERATED_LOCALLY)
            optimization = plan.results.data["report"]["optimization"]
            units = optimization["planning_units"]
            self.assertEqual(units["value_bins"], {layer_id: 48})
            self.assertGreater(units["excluded_area_km2"], 0)
            limit = optimization["allocation"]["goals"][0]
            self.assertTrue(limit["satisfied"])
            self.assertAlmostEqual(
                limit["target"], 0.3 * units["eligible_area_km2"], places=6
            )
            soc = optimization["allocation"]["objectives"][0]
            self.assertEqual(soc["value_layer_id"], layer_id)
            self.assertGreater(soc["value"], 0)
            self.assertLessEqual(limit["achieved"], limit["target"])
            # About 30 pixels fit the limit; the hard cap may cost one of them.
            self.assertGreater(soc["share_of_best"], 0.9)
