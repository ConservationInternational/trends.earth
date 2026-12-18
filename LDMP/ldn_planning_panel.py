"""Editable LDN planning setups and completed runs."""

import copy
import json
import math
import uuid
from html import escape
from pathlib import Path

from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt import QtCore, QtWidgets
from te_algorithms.gdal.land_deg.ldn_planning_inputs import area_checksum
from te_schemas.jobs import JobStatus

from .jobs.manager import job_manager
from .ldn_plan_editor import LDNPlanEditor
from .ldn_planning_actions import (
    arr_factory,
    choose_input_files,
    land_types_factory,
    launch_calculate_dialog,
    open_excel_report,
)

SETTINGS_KEY = "trends_earth/ldn_planning_setups"
VIEW_SETTINGS_KEY = "trends_earth/ldn_planning_view"
RESULTS = (
    ("arr", "Avoid / Reduce / Reverse", "ldn-planning-arr", (1,)),
    ("land_types", "Land types (optional)", "ldn-planning-land-types", (1,)),
    ("scenario", "Completed plan", "ldn-planning-plan", (1, 2, 3)),
)
AVAILABLE = (JobStatus.DOWNLOADED, JobStatus.GENERATED_LOCALLY)
AOI_FILTERED_RESULTS = ("arr", "land_types")
AUTO_SELECT_RESULT_KEYS = {
    "ldn-planning-arr": "arr",
    "ldn-planning-land-types": "land_types",
}


def new_setup(area=None):
    return {
        "id": str(uuid.uuid4()),
        "interventions": LDNPlanEditor.default_interventions(),
        "goals": [],
        "value_layers": [],
        "exclusions": {},
        "regions": {},
        "scope_land_cover": None,
        "comparison_job_id": None,
        "optimization_settings": {
            "objective": "min_cost",
            "budget": None,
            "planning_unit_target_cells": 500_000,
            "solver_backend": "scipy",
            "max_run_seconds": 600,
            "threads": 0,
            "worker_threads": 1,
            "compactness_mode": "balanced",
        },
        "task_name": "New setup",
        "inputs": {
            "area": copy.deepcopy(area)
            if area is not None
            else {"name": "", "sha256": ""},
            "selections": {},
            "context": {
                "breakdown": "none",
                "year_initial": None,
                "year_final": None,
                "target_year": None,
                "jurisdictions": "none",
                "jurisdictions_path": None,
            },
            "rate_arr_job_id": None,
            "rate_source_period": None,
        },
    }


def validate_context(context):
    if (
        not isinstance(context, dict)
        or context.get("breakdown") not in ("none", "saved", "land_cover")
        or context.get("jurisdictions") not in ("none", "admin", "file")
        or not isinstance(context.get("jurisdictions_path"), (str, type(None)))
        or any(
            key not in context
            for key in (
                "year_initial",
                "year_final",
                "target_year",
                "jurisdictions_path",
            )
        )
        or any(
            value is not None and (type(value) is not int or not 1980 <= value <= 2100)
            for value in (
                context.get(k) for k in ("year_initial", "year_final", "target_year")
            )
        )
    ):
        raise ValueError("Invalid setup context.")


def validate_selections(selections):
    if (
        not isinstance(selections, dict)
        or not set(selections) <= {"arr", "land_types", "baseline", "land_cover"}
        or any(
            not isinstance(selection, dict)
            or not isinstance(selection.get("job_id"), str)
            or not isinstance(selection.get("area_sha256"), str)
            for selection in selections.values()
        )
    ):
        raise ValueError("Invalid setup selections.")


def validate_setup(setup):
    if (
        not isinstance(setup, dict)
        or not isinstance(setup.get("id"), str)
        or not isinstance(setup.get("task_name"), str)
        or not isinstance(setup.get("interventions"), list)
        or not isinstance(setup.get("goals"), list)
        or not isinstance(setup.get("regions"), dict)
        or not isinstance(setup.get("optimization_settings"), dict)
        or not isinstance(setup.get("comparison_job_id"), (str, type(None)))
    ):
        raise TypeError("Invalid scenario setup.")
    inputs = setup.get("inputs")
    if not isinstance(inputs, dict):
        raise TypeError("Invalid scenario inputs.")
    if not isinstance(inputs.get("area"), dict) or not isinstance(
        inputs["area"].get("sha256"), str
    ):
        raise TypeError("Invalid scenario area.")
    if not isinstance(inputs["area"].get("admin_country"), (str, type(None))):
        raise TypeError("Invalid scenario administrative country.")
    if not isinstance(inputs.get("rate_arr_job_id"), (str, type(None))):
        raise TypeError("Invalid scenario ARR reference.")
    period = inputs.get("rate_source_period")
    if period is not None and (
        not isinstance(period, list)
        or len(period) != 2
        or any(type(year) is not int for year in period)
    ):
        raise ValueError("Invalid scenario rate period.")
    validate_selections(inputs.get("selections"))
    validate_context(inputs.get("context"))


def _cached_area_checksum(aoi):
    if aoi._geojson_checksum is None:
        aoi._geojson_checksum = area_checksum(aoi.get_geojson())
    return aoi._geojson_checksum


def current_area(use_cache=False):
    """Fingerprint the actual analysis geometry, not just its display name."""
    from .areaofinterest import (
        prepare_area_of_interest,
        try_prepare_area_of_interest,
    )
    from .conf import AreaSetting, Setting, settings_manager

    aoi = (
        try_prepare_area_of_interest()
        if use_cache
        else prepare_area_of_interest(show_errors=False)
    )
    if aoi is None:
        raise ValueError("Select a valid area of interest in Trends.Earth settings.")
    return {
        "name": settings_manager.get_value(Setting.AREA_NAME) or "",
        "sha256": (
            _cached_area_checksum(aoi)
            if use_cache
            else area_checksum(aoi.get_geojson())
        ),
        "admin_country": (
            settings_manager.get_value(Setting.COUNTRY_ID)
            if settings_manager.get_value(Setting.AREA_FROM_OPTION)
            == AreaSetting.COUNTRY_REGION.value
            and not settings_manager.get_value(Setting.REGION_ID)
            else None
        ),
    }


def baseline_bands():
    from te_algorithms.gdal.land_deg import config as ld_config

    from .areaofinterest import try_prepare_area_of_interest
    from .data_io import _get_usable_bands

    aoi = try_prepare_area_of_interest()
    if aoi is None:
        return []
    return _get_usable_bands(
        band_name=(ld_config.SDG_BAND_NAME, ld_config.SDG_STATUS_BAND_NAME), aoi=aoi
    )


def band_period(band, reporting=False):
    """Return the (start, end) years recorded in an SDG band's metadata.

    Indicator bands record ``year_initial``/``year_final``. Status bands
    compare a reporting period against the baseline, so they span the
    baseline start to the baseline end (or the reporting end for reporting).
    Degraded classes in either band are cumulative over this period.
    """
    if band is None:
        return None
    metadata = getattr(getattr(band, "band_info", band), "metadata", None)
    if not isinstance(metadata, dict):
        return None
    end_key = "reporting_year_final" if reporting else "baseline_year_final"
    years = []
    for keys in (
        ("year_initial", "baseline_year_initial"),
        ("year_final", end_key),
    ):
        value = next((metadata[k] for k in keys if metadata.get(k) is not None), None)
        if isinstance(value, bool):
            return None
        try:
            year = int(value)
            if year != float(value):
                return None
        except (TypeError, ValueError):
            return None
        years.append(year)
    start, end = years
    if not 1980 <= start < end < 2100:
        return None
    return start, end


def load_setups(settings):
    raw = settings.value(SETTINGS_KEY, "")
    if not raw:
        return {"version": 1, "setups": [], "current": None, "selected_run_id": None}
    try:
        data = json.loads(raw)
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or "current" not in data
            or not isinstance(data["current"], (str, type(None)))
            or not isinstance(data.get("setups"), list)
            or "selected_run_id" not in data
            or not isinstance(data["selected_run_id"], (str, type(None)))
        ):
            raise ValueError("Invalid planning setup data.")
        for setup in data["setups"]:
            validate_setup(setup)
        ids = [setup["id"] for setup in data["setups"]]
        if len(ids) != len(set(ids)) or (
            data["current"] is not None and data["current"] not in ids
        ):
            raise ValueError("Invalid current planning setup.")
        return data
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Cannot load planning setups: {exc}") from exc


def save_setups(settings, data):
    settings.setValue(SETTINGS_KEY, json.dumps(data, allow_nan=False))
    settings.sync()
    if settings.status() != QtCore.QSettings.Status.NoError:
        raise OSError("Could not save planning setups in QGIS settings.")


class PlanningPanel(QtWidgets.QWidget):
    def __init__(self, main_dock, parent=None, settings=None):
        super().__init__(parent)
        self._main_dock = main_dock
        self._settings = settings if settings is not None else QtCore.QSettings()
        self._jobs = {}
        self._baseline_bands = {}
        self._launching_result_key = None
        self._pending_results = {}
        self._failed_results = {}
        self._changing = False
        self._disposed = False
        self._refresh_pending = False
        self._jobs_signature = None
        self._display_area = None
        self._refresh_timer = QtCore.QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh_if_visible)
        self._view_setup_id = None
        self._pending_setup_name = None
        self._pending_setup_name_id = None
        self._scope_preview = None
        self._admin_region_cache = {}
        self.setObjectName("trends_earth_ldn_planning_panel")
        layout = QtWidgets.QVBoxLayout(self)
        from .region_selector import RegionSelector

        self.region_selector = RegionSelector()
        self.region_selector.lbl_region.setWordWrap(True)
        self.region_selector.region_changed.connect(self.refresh)
        layout.addWidget(self.region_selector)
        self.area_label = QtWidgets.QLabel()
        self.area_label.setWordWrap(True)
        layout.addWidget(self.area_label)
        self.adopt_area_button = QtWidgets.QPushButton(
            self.tr("Use current region for this setup...")
        )
        self.adopt_area_button.clicked.connect(self._adopt_area)
        self.adopt_area_button.setVisible(False)
        layout.addWidget(self.adopt_area_button)
        self.view_save_status = QtWidgets.QLabel()
        self.view_save_status.setWordWrap(True)
        self.view_save_status.setVisible(False)
        layout.addWidget(self.view_save_status)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        body = QtWidgets.QWidget()
        body_layout = QtWidgets.QVBoxLayout(body)
        note = QtWidgets.QLabel(
            self.tr(
                "Prepare inputs, define interventions, value layers, targets and "
                "objectives, then run an open-source allocation optimizer."
            )
        )
        note.setWordWrap(True)
        body_layout.addWidget(note)
        self._build_setup_controls(body_layout)
        self.section_groups = {}
        self.section_layouts = {}
        self.section_titles = {}
        for key, title in (
            ("prepare", self.tr("1  Prepare inputs")),
            ("goals", self.tr("2  Plan design")),
            ("scenario", self.tr("3  Run plan")),
        ):
            section = QgsCollapsibleGroupBox(title)
            section_layout = QtWidgets.QVBoxLayout(section)
            self._make_collapsible(section)
            self.section_groups[key] = section
            self.section_layouts[key] = section_layout
            self.section_titles[key] = title
            body_layout.addWidget(section)

        self.scenario_group = self.section_groups["scenario"]
        self.scenario_layout = self.section_layouts["scenario"]
        results_group = QgsCollapsibleGroupBox(self.tr("Completed runs"))
        self.results_group = results_group
        self.results_layout = QtWidgets.QVBoxLayout(results_group)
        self._make_collapsible(results_group)
        results_group.setCollapsed(True)
        self.section_groups["results"] = results_group
        self.section_titles["results"] = self.tr("Completed runs")
        body_layout.addWidget(results_group)

        self.input_context_group = QtWidgets.QGroupBox(
            self.tr("Baseline and reporting breakdowns")
        )
        input_context_layout = QtWidgets.QVBoxLayout(self.input_context_group)
        baseline_group = QtWidgets.QGroupBox(self.tr("Baseline indicator"))
        self.baseline_group = baseline_group
        baseline_layout = QtWidgets.QVBoxLayout(baseline_group)
        self.baseline_combo = QtWidgets.QComboBox()
        self.baseline_combo.currentIndexChanged.connect(self._baseline_changed)
        baseline_layout.addWidget(self.baseline_combo)
        self.baseline_status = QtWidgets.QLabel()
        self.baseline_status.setWordWrap(True)
        baseline_layout.addWidget(self.baseline_status)
        input_context_layout.addWidget(baseline_group)
        self.context_group = QtWidgets.QGroupBox(self.tr("Projection period"))
        context_layout = QtWidgets.QFormLayout(self.context_group)
        context_layout.setRowWrapPolicy(
            QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows
        )
        context_layout.setFieldGrowthPolicy(
            QtWidgets.QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint
        )
        context_layout.setFormAlignment(
            QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop
        )
        self.years = {}
        for key, label in (
            ("year_initial", self.tr("BAU rate period start year")),
            ("year_final", self.tr("BAU rate period end year")),
            ("target_year", self.tr("Projection target year")),
        ):
            spin = QtWidgets.QSpinBox()
            spin.setRange(1979, 2100)
            spin.setSpecialValueText(self.tr("Not configured"))
            context_layout.addRow(label, spin)
            self.years[key] = spin
            spin.valueChanged.connect(
                lambda _value, year_key=key: self._context_changed(year_key)
            )
        breakdown_layout = QtWidgets.QFormLayout()
        breakdown_layout.setRowWrapPolicy(
            QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows
        )
        input_context_layout.addLayout(breakdown_layout)
        # Selected land types always define the breakdown, so land cover is
        # only offered as a breakdown when no land types are selected.
        self.land_cover_combo = QtWidgets.QComboBox()
        self.land_cover_combo.setToolTip(
            self.tr(
                "Land cover dataset used to break down results when no land "
                "types are selected."
            )
        )
        self._land_cover_bands = {}
        self.land_cover_label = QtWidgets.QLabel(self.tr("Land-cover breakdown"))
        breakdown_layout.addRow(self.land_cover_label, self.land_cover_combo)
        self.land_cover_combo.currentIndexChanged.connect(
            lambda: self._band_changed(
                "land_cover", self.land_cover_combo, self._land_cover_bands
            )
        )
        self.jurisdictions_combo = QtWidgets.QComboBox()
        for label, value in (
            (self.tr("No jurisdictions"), "none"),
            (self.tr("Administrative units (level 1)"), "admin"),
            (self.tr("Choose polygon file..."), "file"),
        ):
            self.jurisdictions_combo.addItem(label, value)
        breakdown_layout.addRow(self.tr("Jurisdictions"), self.jurisdictions_combo)
        self.jurisdictions_combo.activated.connect(self._choose_jurisdictions)

        self.combos = {}
        self.status_labels = {}
        self.status_icons = {}
        self.step_buttons = {}
        self.map_buttons = {}
        self.result_summary_labels = {}
        self.export_buttons = {}
        self._lineage_states = {}
        self.input_group = QtWidgets.QGroupBox(self.tr("ARR and land types"))
        self.input_group.setObjectName("ldnPlanningInputs")
        self.input_layout = QtWidgets.QVBoxLayout(self.input_group)
        self.section_layouts["prepare"].addWidget(self.input_group)
        for key, label, _result, bands in RESULTS:
            group = QtWidgets.QWidget()
            inner = QtWidgets.QVBoxLayout(group)
            is_input = key in ("arr", "land_types")
            if is_input:
                inner.setContentsMargins(0, 0, 0, 0)
            combo = QtWidgets.QComboBox()
            combo.currentIndexChanged.connect(
                lambda _index, k=key: self._selection_changed(k)
            )
            if is_input:
                input_row = QtWidgets.QHBoxLayout()
                input_label = QtWidgets.QLabel(
                    self.tr("ARR") if key == "arr" else self.tr("Land types")
                )
                input_label.setMinimumWidth(80)
                input_row.addWidget(input_label)
                input_row.addWidget(combo, 1)
            else:
                inner.addWidget(combo)
            status = QtWidgets.QLabel()
            status.setWordWrap(True)
            status_row = QtWidgets.QHBoxLayout()
            status_icon = QtWidgets.QLabel()
            status_icon.setFixedSize(18, 18)
            status_row.addWidget(status_icon)
            status_row.addWidget(status, 1)
            result_summary = QtWidgets.QLabel()
            result_summary.setWordWrap(True)
            inner.addLayout(status_row)
            inner.addWidget(result_summary)
            step_button = QtWidgets.QPushButton()
            step_button.clicked.connect(lambda _checked=False, k=key: self._run_step(k))
            step_button.setToolTip(
                self.tr(
                    "Open the tool with the current setup selections. "
                    "Inspect its settings before creating a new result."
                )
            )
            map_button = QtWidgets.QPushButton(
                self.tr("Open map") if key == "scenario" else self.tr("Map")
            )
            map_button.clicked.connect(
                lambda _checked=False, k=key, b=bands: self._show_map(k, b)
            )
            export_button = QtWidgets.QPushButton(self.tr("Open report"))
            export_button.clicked.connect(
                lambda _checked=False, k=key: self._export_scenario_report(k)
            )
            export_button.setVisible(key == "scenario")
            if is_input:
                map_button.setToolTip(self.tr("Load the selected result onto the map."))
                map_button.setAccessibleName(self.tr("Map %s") % label)
                step_button.setText(
                    self.tr("Classify...") if key == "arr" else self.tr("Define...")
                )
                step_button.setAccessibleName(self.tr("Revise %s") % label)
                input_row.addWidget(map_button)
                input_row.addWidget(step_button)
                inner.insertLayout(0, input_row)
            else:
                inner.addWidget(step_button)
                row = QtWidgets.QHBoxLayout()
                row.addWidget(map_button)
                row.addWidget(export_button)
                inner.addLayout(row)
            self.combos[key] = combo
            self.status_labels[key] = status
            self.status_icons[key] = status_icon
            self.step_buttons[key] = step_button
            self.map_buttons[key] = map_button
            self.result_summary_labels[key] = result_summary
            self.export_buttons[key] = export_button
            if key == "scenario":
                self._build_scenario_editor()
            target_layout = (
                self.results_layout if key == "scenario" else self.input_layout
            )
            target_layout.addWidget(group)
        self.section_layouts["prepare"].addWidget(self.context_group)
        self.section_layouts["prepare"].addWidget(self.input_context_group)
        self.scroll = scroll
        body_layout.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        for widget in body.findChildren(QtWidgets.QWidget):
            if isinstance(widget, (QtWidgets.QGroupBox, QtWidgets.QPushButton)):
                widget.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Expanding,
                    widget.sizePolicy().verticalPolicy(),
                )
            elif isinstance(widget, QtWidgets.QComboBox):
                widget.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Expanding,
                    QtWidgets.QSizePolicy.Policy.Fixed,
                )
        for key in ("arr", "land_types"):
            for button in (self.step_buttons[key], self.map_buttons[key]):
                button.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Fixed,
                    QtWidgets.QSizePolicy.Policy.Fixed,
                )
        for section_key, section in self.section_groups.items():
            section.collapsedStateChanged.connect(
                lambda _checked, key=section_key: self._save_view_state(key)
            )
            section.collapsedStateChanged.connect(
                lambda _checked, key=section_key: self._update_section_title(key)
            )
        for combo in self.findChildren(QtWidgets.QComboBox):
            combo.setMinimumContentsLength(10)
            combo.setSizeAdjustPolicy(
                QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
        for key in ("arr", "land_types"):
            self.combos[key].setMinimumContentsLength(6)
        self._signals = (
            job_manager.imported_job,
            job_manager.downloaded_job_results,
            job_manager.processed_local_job,
            job_manager.deleted_job,
            main_dock.cache_refresh_finished,
        )
        for signal in self._signals:
            signal.connect(
                self._request_refresh, QtCore.Qt.ConnectionType.QueuedConnection
            )
        job_manager.submitted_local_job.connect(self._submitted_result)
        job_manager.processed_local_job.connect(
            self._completed, QtCore.Qt.ConnectionType.QueuedConnection
        )
        job_manager.failed_local_job.connect(
            self._failed_result, QtCore.Qt.ConnectionType.QueuedConnection
        )
        try:
            self.data = load_setups(self._settings)
        except ValueError as exc:
            self.data = None
            QtWidgets.QMessageBox.critical(self, self.tr("Planning setups"), str(exc))
        if self.data is not None and self._settings.value(SETTINGS_KEY, ""):
            self._save()
        self.refresh()

    def dispose(self):
        if self._disposed:
            return
        self._refresh_timer.stop()
        self._save_view_state()
        self._disposed = True
        if getattr(self, "_scope_preview", None) is not None:
            self._scope_preview.clear()
        for signal in self._signals:
            signal.disconnect(self._request_refresh)
        job_manager.submitted_local_job.disconnect(self._submitted_result)
        job_manager.processed_local_job.disconnect(self._completed)
        job_manager.failed_local_job.disconnect(self._failed_result)

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "data") and not self._disposed:
            if self._needs_refresh():
                self.refresh()
            else:
                self._restore_view_state(self._inputs())

    def hideEvent(self, event):
        self._refresh_timer.stop()
        if hasattr(self, "data") and not self._disposed:
            self._save_view_state()
        super().hideEvent(event)

    def _request_refresh(self, *_args, force=False):
        if self._disposed:
            return
        if force:
            self._jobs_signature = None
        self._refresh_pending = True
        if self.isVisible() and not self._refresh_timer.isActive():
            self._refresh_timer.start(0)

    def _refresh_if_visible(self):
        if self.isVisible() and self._needs_refresh():
            self.refresh()

    @staticmethod
    def _current_jobs_signature():
        return frozenset(
            tuple(
                getattr(job, name, None)
                for name in ("id", "status", "task_name", "end_date")
            )
            for job in job_manager.relevant_jobs
        )

    def _needs_refresh(self):
        # Periodic dataset polls notify every 30 s even when nothing changed.
        if self._current_area() != self._display_area:
            return True
        if not self._refresh_pending:
            return False
        if self._jobs_signature == self._current_jobs_signature():
            self._refresh_pending = False
            return False
        return True

    def _inputs(self):
        setup = self._setup()
        return setup["inputs"] if setup is not None else None

    def _save(self, data=None):
        try:
            save_setups(self._settings, self.data if data is None else data)
            return True
        except (OSError, TypeError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot save planning setup"), str(exc)
            )
            return False

    def _current_area(self, use_cache=True):
        try:
            return current_area(use_cache=use_cache)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            self.area_label.setText(self.tr("Area unavailable: %s") % str(exc))
            return None

    def _ensure_setup(self):
        if self.data is None:
            return
        if self._setup() is None:
            if not self.data["setups"]:
                self.data["setups"].append(new_setup(self._current_area()))
            self.data["current"] = self.data["setups"][0]["id"]
            self._save()
        setup = self._setup()
        if not setup["inputs"]["area"]["sha256"]:
            area = self._current_area()
            if area is not None:
                setup["inputs"]["area"] = area
                self._save()

    def _adopt_area(self):
        inputs = self._inputs()
        area = self._current_area(use_cache=False)
        if inputs is None or area is None:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Change setup area"),
            self.tr(
                "Use the current area for this setup? Existing results will "
                "not be changed and should be checked or rerun for the new area."
            ),
        )
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            self._clear_scope_preview()
            inputs["area"] = area
            self._save()
            self.refresh()

    def _selection_changed(self, key):
        if self._changing:
            return
        self._clear_scope_preview()
        inputs = self._inputs()
        if inputs is None:
            return
        self._failed_results.pop((self._setup()["id"], key), None)
        job_id = self.combos[key].currentData()
        if key == "scenario":
            self.data["selected_run_id"] = job_id
        elif job_id is None:
            inputs["selections"].pop(key, None)
        else:
            inputs["selections"][key] = {
                "job_id": job_id,
                "area_sha256": inputs["area"].get("sha256"),
            }
        if key == "arr":
            inputs["rate_arr_job_id"] = job_id
            self._select_recorded_baseline(inputs)
            self._sync_baseline_years(inputs, reset=True)
        if key == "land_types":
            self._sync_breakdown(inputs)
        self._save()
        if key == "land_types":
            self.scenario_editor.set_land_types(self._scope_land_type_options(inputs))
        self._update_status()

    def _baseline_changed(self, _index):
        if self._changing:
            return
        self._band_changed("baseline", self.baseline_combo, self._baseline_bands)
        inputs = self._inputs()
        if inputs is not None:
            self._sync_baseline_years(inputs)
            self._save()
            self._update_status()

    def _arr_source(self):
        arr = self._selected("arr")
        if arr is None or not job_manager.ensure_params_loaded(arr):
            return None
        params = arr.params or {}
        job_id = params.get("status_job_id")
        band_index = params.get("status_band_index")
        if job_id:
            band = self._baseline_bands.get(f"{job_id}:{band_index}")
            if band is not None:
                from .calculate_ldn_planning import _status_type

                if params.get("status_layer_path") == str(band.path) and params.get(
                    "status_type"
                ) == _status_type(band):
                    return band
            return None
        return None

    def _baseline_year_range(self):
        return band_period(self._arr_source(), reporting=True)

    def _baseline_verified(self, source, baseline):
        if (str(source.job.id), source.band_index) == (
            str(baseline.job.id),
            baseline.band_index,
        ):
            return True
        from te_algorithms.gdal.land_deg import config as ld_config

        candidates = [
            band
            for band in self._baseline_bands.values()
            if str(band.job.id) == str(source.job.id)
            and getattr(getattr(band, "band_info", None), "name", None)
            == ld_config.SDG_BAND_NAME
            and (getattr(band.band_info, "metadata", None) or {}).get("period")
            == "Baseline"
        ]
        return len(candidates) == 1 and candidates[0].band_index == baseline.band_index

    def _select_recorded_baseline(self, inputs):
        from .calculate_ldn_planning import _status_type

        source = self._arr_source()
        if (
            source is None
            or _status_type(source) != "7class"
            or inputs["selections"].get("baseline")
        ):
            return
        matches = [
            band
            for band in self._baseline_bands.values()
            if _status_type(band) == "3class" and self._baseline_verified(source, band)
        ]
        if len(matches) == 1:
            band = matches[0]
            inputs["selections"]["baseline"] = {
                "job_id": str(band.job.id),
                "band_index": band.band_index,
                "area_sha256": inputs["area"].get("sha256"),
            }
            blocked = self.baseline_combo.blockSignals(True)
            self.baseline_combo.setCurrentIndex(
                self.baseline_combo.findData(f"{band.job.id}:{band.band_index}")
            )
            self.baseline_combo.blockSignals(blocked)

    def _sync_baseline_years(self, inputs, reset=False):
        context = inputs["context"]
        supported_years = self._baseline_year_range()
        previous_period = inputs.get("rate_source_period")
        period = list(supported_years) if supported_years is not None else None
        changed = previous_period != period
        inputs["rate_source_period"] = period
        if previous_period is not None and supported_years is None:
            reset = True
        if supported_years is not None:
            initial, final = supported_years
            target = context["target_year"]
            if type(target) is not int or target <= final:
                target = max(2030, final + 1)
            defaults = {
                "year_initial": initial,
                "year_final": final,
                "target_year": target,
            }
            for key, value in defaults.items():
                if context[key] != value:
                    context[key] = value
                    changed = True
        else:
            if reset:
                for key in ("year_initial", "year_final"):
                    if context[key] is not None:
                        context[key] = None
                        changed = True
            initial = context["year_initial"]
            final = context["year_final"]
            if type(final) is int and final > 2099:
                context["year_final"] = final = 2099
                changed = True
            if type(initial) is int and type(final) is int and initial >= final:
                context["year_initial"] = initial = final - 1
                changed = True
            target = context["target_year"]
            if self._selected_baseline() is not None and (
                target is None
                or type(target) is not int
                or (type(final) is int and target <= final)
            ):
                target = max(2030, final + 1) if type(final) is int else 2030
                if context["target_year"] != target:
                    context["target_year"] = target
                    changed = True
        self._set_year_controls(supported_years, context)
        return changed

    def _set_year_controls(self, supported_years, context):
        if supported_years is None:
            limits = {
                "year_initial": (1979, 2098),
                "year_final": (1979, 2099),
            }
        else:
            # Degraded classes are cumulative over the band's period, so the
            # BAU rate is only valid for the exact period in its metadata.
            first_year, last_year = supported_years
            limits = {
                "year_initial": (first_year, first_year),
                "year_final": (last_year, last_year),
            }
        end_year = context["year_final"]
        target_minimum = max(1980, end_year + 1) if type(end_year) is int else 1979
        limits["target_year"] = (target_minimum, 2100)
        for key, spin in self.years.items():
            blocked = spin.blockSignals(True)
            spin.setSpecialValueText(
                self.tr("Not configured") if limits[key][0] == 1979 else ""
            )
            spin.setRange(*limits[key])
            spin.setValue(context[key] or 1979)
            if key != "target_year":
                spin.setEnabled(supported_years is None)
            spin.blockSignals(blocked)

    def _band_changed(self, key, combo, bands):
        if self._changing:
            return
        self._clear_scope_preview()
        inputs = self._inputs()
        if inputs is None:
            return
        band = bands.get(combo.currentData())
        if band is None:
            inputs["selections"].pop(key, None)
        else:
            inputs["selections"][key] = {
                "job_id": str(band.job.id),
                "band_index": band.band_index,
                "area_sha256": inputs["area"].get("sha256"),
            }
        if key == "land_cover":
            self._sync_breakdown(inputs)
        self._save()
        if key == "land_cover":
            self.scenario_editor.set_land_types(self._scope_land_type_options(inputs))
        self._update_status()

    def _sync_breakdown(self, inputs):
        """Derive the breakdown from the selected land types or land cover."""
        selections = inputs["selections"]
        if selections.get("land_types"):
            breakdown = "saved"
        elif selections.get("land_cover"):
            breakdown = "land_cover"
        else:
            breakdown = "none"
        changed = inputs["context"]["breakdown"] != breakdown
        inputs["context"]["breakdown"] = breakdown
        self._update_breakdown_controls(breakdown)
        return changed

    def _update_breakdown_controls(self, breakdown):
        visible = breakdown != "saved"
        self.land_cover_label.setVisible(visible)
        self.land_cover_combo.setVisible(visible)

    def _selected_baseline(self):
        from .calculate_ldn_planning import _status_type

        selected = self._baseline_bands.get(self.baseline_combo.currentData())
        if selected is not None or self.baseline_combo.currentData() is not None:
            return selected
        source = self._arr_source()
        return (
            source if source is not None and _status_type(source) == "3class" else None
        )

    def _selected(self, key):
        inputs = self._inputs()
        if inputs is None:
            return None
        if key == "scenario":
            return self._jobs.get(self.data["selected_run_id"])
        selection = inputs["selections"].get(key) or {}
        return self._jobs.get(selection.get("job_id"))

    def _populate_band_combo(self, combo, bands, key, inputs):
        combo.clear()
        combo.addItem(
            self.tr("Use the classification input")
            if key == "baseline"
            else self.tr("No land-cover breakdown")
            if key == "land_cover"
            else self.tr("Not selected"),
            None,
        )
        for band_id, band in bands.items():
            combo.addItem(band.get_name_info(), band_id)
        selected = (inputs or {}).get("selections", {}).get(key)
        if selected:
            band_id = f"{selected['job_id']}:{selected.get('band_index', 1)}"
            index = combo.findData(band_id)
            if index < 0:
                combo.addItem(self.tr("Unavailable: %s") % band_id, band_id)
                index = combo.count() - 1
            combo.setCurrentIndex(index)
        combo.setEnabled(inputs is not None)

    def _make_collapsible(self, group):
        group.setSaveCollapsedState(False)
        group.setCollapsed(False)

    def _save_view_state(self, _section_key=None):
        inputs = self._inputs()
        if inputs is None or getattr(self, "_restoring_view_state", False):
            return
        state = {
            "expanded": {
                key: not group.isCollapsed()
                for key, group in self.section_groups.items()
            },
            "scroll": self.scroll.verticalScrollBar().value(),
        }
        try:
            self._settings.setValue(
                f"{VIEW_SETTINGS_KEY}/{self._setup()['id']}", json.dumps(state)
            )
            self._settings.sync()
            if self._settings.status() != QtCore.QSettings.Status.NoError:
                raise OSError("Could not save LDN Planning view preferences.")
        except OSError as exc:
            self.view_save_status.setText(str(exc))
            self.view_save_status.setVisible(True)
        else:
            self.view_save_status.clear()
            self.view_save_status.setVisible(False)

    def _restore_view_state(self, inputs):
        setup_id = self._setup()["id"] if inputs is not None else None
        if setup_id is not None and setup_id == self._view_setup_id:
            return
        defaults = {
            "prepare": True,
            "goals": True,
            "scenario": True,
            "results": False,
        }
        state = {}
        if inputs is not None:
            raw = self._settings.value(
                f"{VIEW_SETTINGS_KEY}/{self._setup()['id']}",
                "",
            )
            try:
                state = json.loads(raw) if raw else {}
            except (TypeError, ValueError):
                state = {}
        expanded = state.get("expanded", {}) if isinstance(state, dict) else {}
        if not isinstance(expanded, dict):
            expanded = {}
        self._restoring_view_state = True
        try:
            for key, group in self.section_groups.items():
                value = expanded.get(key, defaults[key])
                group.setCollapsed(
                    not (value if type(value) is bool else defaults[key])
                )
            scroll = state.get("scroll", 0) if isinstance(state, dict) else 0
            if type(scroll) is int:
                self.scroll.verticalScrollBar().setValue(max(0, scroll))
            # A hidden panel has no final scrollbar range yet; restore again
            # on first show, but never replay saved positions during refreshes.
            if self.isVisible():
                self._view_setup_id = setup_id
        finally:
            self._restoring_view_state = False

    @staticmethod
    def _format_area(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not math.isfinite(value):
            return None
        return f"{value:,.2f} km²"

    def _result_metrics(self, key, job):
        if not hasattr(job, "results"):
            return self.tr("Result details are not available.")
        if not job_manager.ensure_results_loaded(job):
            return self.tr("Result details are unavailable.")
        data = getattr(job.results, "data", None) or {}
        report = data.get("report")
        if not isinstance(report, dict):
            return self.tr("Result details are not available.")
        summary = report.get("summary")
        summary = summary if isinstance(summary, dict) else {}

        def area(label, value):
            formatted = self._format_area(value)
            return (
                f"{label}: {formatted}"
                if formatted is not None
                else f"{label}: {self.tr('Not available')}"
            )

        if key == "arr":
            values = report.get("arr", {})
            values = values if isinstance(values, dict) else {}
            items = [
                area(self.tr(name.title()), values.get(f"{name}_km2"))
                for name in ("avoid", "reduce", "reverse")
            ]
        elif key == "land_types":
            values = report.get("land_types")
            values = values.get("land_types") if isinstance(values, dict) else None
            items = (
                [self.tr("Land types: %d") % len(values)]
                if isinstance(values, list)
                else [self.tr("Land types: Not available")]
            )
        else:
            projection = report.get("projection", {})
            projection = projection if isinstance(projection, dict) else {}
            scenario = report.get("scenario", {})
            scenario = scenario if isinstance(scenario, dict) else {}
            items = []
            target_year = projection.get("target_year")
            if target_year is not None:
                items.append(self.tr("Projection year: %s") % target_year)
            else:
                items.append(self.tr("Projection year: Not available"))
            for label, value in (
                (
                    self.tr("Expected gains"),
                    projection.get("scenario_gains_km2"),
                ),
                (
                    self.tr("Expected avoided losses"),
                    projection.get("scenario_avoided_losses_km2"),
                ),
            ):
                formatted = area(label, value)
                if formatted:
                    items.append(formatted)
            bau = projection.get("bau_projection_km2")
            formatted = area(self.tr("BAU projection"), bau)
            if formatted:
                items.append(formatted)
            if not items and scenario:
                total = area(
                    self.tr("Expected avoided losses"),
                    scenario.get("total_avoided_losses_km2"),
                )
                if total:
                    items.append(total)
            optimization = data.get("optimization")
            compactness = (
                optimization.get("compactness")
                if isinstance(optimization, dict)
                else None
            )
            if isinstance(compactness, dict) and compactness.get("exact_solve_skipped"):
                items.append(
                    self.tr(
                        "⚠ Exact compactness solve skipped; areas may be more "
                        "scattered (see report)"
                    )
                )
        return (
            "  •  ".join(items)
            if items
            else self.tr("Result details are not available.")
        )

    def _build_scenario_editor(self):
        inner = self.scenario_layout
        self.scenario_editor = LDNPlanEditor(self)
        self.scenario_editor.changed.connect(self._store_editor)
        self.scenario_editor.preview_requested.connect(self._preview_scope)
        self.section_layouts["goals"].addWidget(self.scenario_editor)
        comparison_label = QtWidgets.QLabel(
            self.tr("Compare with completed plan (optional)")
        )
        comparison_label.setWordWrap(True)
        inner.addWidget(comparison_label)
        self.comparison_combo = QtWidgets.QComboBox()
        self.comparison_combo.currentIndexChanged.connect(self._comparison_changed)
        inner.addWidget(self.comparison_combo)
        self.readiness_label = QtWidgets.QLabel()
        self.readiness_label.setWordWrap(True)
        self.readiness_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self.readiness_label.linkActivated.connect(self._focus_section)
        inner.addWidget(self.readiness_label)
        self.step_buttons["scenario"].setToolTip(
            self.tr("Optimize and evaluate this plan as a new saved result.")
        )
        inner.addWidget(self.step_buttons["scenario"])
        self.copy_setup_button = QtWidgets.QPushButton(
            self.tr("Copy completed run to new setup...")
        )
        self.copy_setup_button.clicked.connect(self._alternative)
        inner.addWidget(self.copy_setup_button)

    def _build_setup_controls(self, parent_layout):
        setup_group = QtWidgets.QGroupBox(self.tr("Plan setup"))
        self.setup_group = setup_group
        setup_layout = QtWidgets.QFormLayout(setup_group)
        setup_layout.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        setup_row = QtWidgets.QHBoxLayout()
        self.setup_combo = QtWidgets.QComboBox()
        self.setup_combo.setToolTip(
            self.tr("Select the saved setup to edit or use for a new plan run.")
        )
        self.setup_combo.currentIndexChanged.connect(self._setup_changed)
        setup_row.addWidget(self.setup_combo, 1)

        draft_menu = QtWidgets.QMenu(self)
        draft_menu.addAction(self.tr("New blank setup"), self._new_setup)
        draft_menu.addSeparator()
        draft_menu.addAction(self.tr("Save setup to file..."), self._export_setup)
        draft_menu.addAction(self.tr("Load setup from file..."), self._import_setup)
        draft_menu.addAction(
            self.tr("Reassign missing datasets..."),
            lambda: self._resolve_missing_datasets(report_none=True),
        )
        draft_menu.addSeparator()
        self.delete_setup_action = draft_menu.addAction(
            self.tr("Delete active setup..."), self._delete_setup
        )
        self.setup_menu_button = QtWidgets.QToolButton()
        self.setup_menu_button.setText("⚙")
        self.setup_menu_button.setToolTip(self.tr("Setup actions"))
        self.setup_menu_button.setAccessibleName(self.tr("Setup actions"))
        self.setup_menu_button.setPopupMode(
            QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.setup_menu_button.setMenu(draft_menu)
        self.setup_menu_button.setFixedWidth(34)
        setup_row.addWidget(self.setup_menu_button)
        setup_layout.addRow(self.tr("Active setup"), setup_row)

        self.setup_name_edit = QtWidgets.QLineEdit()
        self.setup_name_edit.setPlaceholderText(self.tr("Name this setup"))
        self.setup_name_edit.setToolTip(
            self.tr("Used for the saved setup and its scenario runs.")
        )
        name_row = QtWidgets.QHBoxLayout()
        name_row.addWidget(self.setup_name_edit, 1)
        self.setup_name_save_button = QtWidgets.QPushButton(self.tr("Save name"))
        self.setup_name_save_button.setEnabled(False)
        self.setup_name_save_button.clicked.connect(self._commit_setup_name)
        name_row.addWidget(self.setup_name_save_button)
        setup_layout.addRow(self.tr("Setup name"), name_row)
        self.setup_name_edit.textChanged.connect(self._setup_name_changed)
        self.setup_name_edit.returnPressed.connect(self._commit_setup_name)

        setup_note = QtWidgets.QLabel(
            self.tr(
                "Setup name changes are saved when you press Save name or Enter. "
                "Other edits are saved automatically. Loading or creating a "
                "setup does not run it."
            )
        )
        setup_note.setWordWrap(True)
        setup_layout.addRow(setup_note)
        self.setup_save_status = QtWidgets.QLabel()
        self.setup_save_status.setWordWrap(True)
        setup_layout.addRow(self.setup_save_status)
        parent_layout.addWidget(setup_group)

    def _setup_admin_country(self):
        from .conf import AreaSetting, Setting, settings_manager

        inputs = self._inputs()
        if inputs is None:
            return None
        area = inputs["area"]
        if "admin_country" in area:
            return area["admin_country"]
        # Older setups recorded only a fingerprint. Never use another area's country.
        if settings_manager.get_value(
            Setting.AREA_FROM_OPTION
        ) == AreaSetting.COUNTRY_REGION.value and not settings_manager.get_value(
            Setting.REGION_ID
        ):
            current = self._current_area()
            if current is not None and current["sha256"] == area["sha256"]:
                return settings_manager.get_value(Setting.COUNTRY_ID)
        return None

    def _load_admin_region_references(self):
        from . import download
        from .planning_regions import jurisdiction_regions_from_geojson

        country = self._setup_admin_country()
        if not country:
            raise ValueError(
                self.tr(
                    "Choose a country-level administrative area for this setup first."
                )
            )
        if country in self._admin_region_cache:
            return copy.deepcopy(self._admin_region_cache[country])
        geojson = download.download_boundary_geojson(
            country, admin_level=1, shape_id=None
        )
        if not geojson or not geojson.get("features"):
            raise ValueError(
                self.tr("No administrative units are available for this country.")
            )
        regions = jurisdiction_regions_from_geojson(geojson, str(country))
        if not regions:
            raise ValueError(
                self.tr("Administrative units have no stable identifiers.")
            )
        self._admin_region_cache[country] = regions
        return copy.deepcopy(regions)

    def _preview_scope(self, request):
        from qgis.utils import iface

        from .planning_regions import ScopePreview

        if self._scope_preview is None:
            self._scope_preview = ScopePreview(iface.mapCanvas())
        if not request.get("checked", True):
            self._scope_preview.clear()
            return
        scope = request["scope"]
        regions = self._setup().get("regions") or {}
        selected = [
            regions[region_id]
            for region_id in scope.get("region_ids") or []
            if region_id in regions
        ]
        aoi_region = None
        if not selected:
            from .areaofinterest import prepare_area_of_interest

            aoi = prepare_area_of_interest(show_errors=False)
            if aoi is not None:
                try:
                    aoi_geometry = aoi.get_unary_geometry()
                except RuntimeError as exc:
                    iface.messageBar().pushWarning(self.tr("LDN planning"), str(exc))
                    return
                aoi_region = {
                    "wkt_geometry": aoi_geometry.asWkt(),
                    "geometry_crs": "EPSG:4326",
                }
        if (selected or aoi_region) and not self._scope_preview.show(
            selected, aoi_region=aoi_region
        ):
            iface.messageBar().pushWarning(
                self.tr("LDN planning"),
                self.tr("The selected areas could not be displayed on the map."),
            )
        try:
            config = self._scope_preview_configuration(request)
            self._scope_preview.start_mask(config, self._scope_preview_finished)
        except (OSError, RuntimeError, ValueError) as exc:
            iface.messageBar().pushWarning(
                self.tr("LDN planning"),
                self.tr("Could not calculate the exact scope preview: %s") % str(exc),
            )

    def _scope_preview_configuration(self, request):
        from .ldn_planning_assets import job_raster_path

        arr = self._selected("arr")
        if arr is None:
            raise ValueError(self.tr("Select an available ARR classification first."))
        arr_path, _result = job_raster_path(arr)
        inputs = self._inputs()
        context = inputs["context"]
        land_type_path = None
        land_type_band_index = 1
        if context["breakdown"] == "saved":
            land_types = self._selected("land_types")
            if land_types is not None:
                land_type_path, _result = job_raster_path(land_types)
            elif request["scope"].get("land_types"):
                raise ValueError(
                    self.tr("The selected land-type breakdown is unavailable.")
                )
        elif context["breakdown"] == "land_cover":
            band = self._land_cover_bands.get(self.land_cover_combo.currentData())
            if band is not None:
                land_type_path = str(band.path)
                land_type_band_index = int(band.band_index)
            elif request["scope"].get("land_types"):
                raise ValueError(
                    self.tr("The selected land-cover breakdown is unavailable.")
                )

        scope_cover_path = None
        scope_cover_band_index = 1
        scope_cover = self._setup().get("scope_land_cover") or {}
        if scope_cover:
            cover_key = (
                f"{scope_cover.get('job_id')}:{scope_cover.get('band_index', 1)}"
            )
            cover_band = self._land_cover_bands.get(cover_key)
            if cover_band is not None:
                scope_cover_path = str(cover_band.path)
                scope_cover_band_index = int(cover_band.band_index)
            elif request["scope"].get("land_cover_classes"):
                raise ValueError(
                    self.tr("The selected scope land-cover layer is unavailable.")
                )
        elif request["scope"].get("land_cover_classes"):
            raise ValueError(self.tr("Select the land-cover layer used by this scope."))

        selected_region_ids = request["scope"].get("region_ids") or []
        regions = self._setup().get("regions") or {}
        uses_admin_regions = any(
            regions.get(region_id, {}).get("source") == "admin"
            for region_id in selected_region_ids
        )
        admin_path = None
        if uses_admin_regions:
            from .calculate_ldn_planning import _resolve_admin_zones

            admin_path = _resolve_admin_zones(self)
            if not admin_path:
                raise ValueError(
                    self.tr("Could not prepare cached administrative boundaries.")
                )

        return {
            "arr_path": arr_path,
            "arr_band_index": 1,
            "arr_classes": request.get("arr_classes"),
            "regions": copy.deepcopy(regions),
            "region_ids": list(selected_region_ids),
            "land_type_path": land_type_path,
            "land_type_band_index": land_type_band_index,
            "land_types": request["scope"].get("land_types"),
            "scope_land_cover_path": scope_cover_path,
            "scope_land_cover_band_index": scope_cover_band_index,
            "land_cover_classes": request["scope"].get("land_cover_classes"),
            "jurisdictions_path": context.get("jurisdictions_path"),
            "admin_jurisdictions_path": admin_path,
        }

    def _scope_preview_finished(self, error, area_km2):
        if self._disposed:
            return
        from qgis.utils import iface

        if error:
            iface.messageBar().pushWarning(
                self.tr("LDN planning"),
                self.tr("Scope preview failed: %s") % error,
            )
        elif area_km2 <= 0:
            iface.messageBar().pushWarning(
                self.tr("LDN planning"),
                self.tr("This row has no eligible area on the selected ARR grid."),
            )
        else:
            iface.messageBar().pushInfo(
                self.tr("LDN planning"),
                self.tr("Eligible area highlighted: %s km²")
                % QtCore.QLocale().toString(float(area_km2), "f", 2),
            )

    def _clear_scope_preview(self):
        if self._scope_preview is not None:
            self._scope_preview.clear()
        if hasattr(self, "scenario_editor"):
            self.scenario_editor.clear_preview_state()

    def _setup(self):
        if self.data is None:
            return None
        return next(
            (
                setup
                for setup in self.data["setups"]
                if setup["id"] == self.data["current"]
            ),
            None,
        )

    def _restore_editor(self, inputs):
        self.scenario_editor.set_jurisdiction_loader(
            self._load_admin_region_references if self._setup_admin_country() else None
        )
        self.context_group.setEnabled(inputs is not None)
        self.section_groups["goals"].setEnabled(inputs is not None)
        self.scenario_group.setEnabled(inputs is not None)
        self.results_group.setEnabled(inputs is not None)
        self.delete_setup_action.setEnabled(inputs is not None)
        self.setup_combo.clear()
        if inputs is None:
            self.setup_name_edit.clear()
            self._pending_setup_name = None
            self._pending_setup_name_id = None
            self.setup_name_save_button.setEnabled(False)
            self._set_setup_save_status("")
            self.scenario_editor.restore(new_setup())
            self._refresh_comparison_combo(None)
            self.comparison_combo.setEnabled(False)
            return
        context = inputs["context"]
        self._set_year_controls(self._baseline_year_range(), context)
        self._update_breakdown_controls(context["breakdown"])
        self.jurisdictions_combo.setCurrentIndex(
            self.jurisdictions_combo.findData(context["jurisdictions"])
        )
        self._update_jurisdiction_label(context)
        for setup in self.data["setups"]:
            self.setup_combo.addItem(
                setup["task_name"] or self.tr("Unnamed setup"), setup["id"]
            )
        self.setup_combo.setCurrentIndex(
            self.setup_combo.findData(self.data["current"])
        )
        setup = self._setup()
        name = setup["task_name"]
        if self._pending_setup_name_id == setup["id"]:
            name = self._pending_setup_name
        self.setup_name_edit.setText(name)
        self.setup_name_save_button.setEnabled(
            self._pending_setup_name_id == setup["id"]
        )
        scope_cover = self._setup().get("scope_land_cover") or {}
        self.scenario_editor.set_scope_choices(
            land_types=self._scope_land_type_options(inputs),
            land_cover_bands=self._land_cover_bands,
            selected=(
                f"{scope_cover.get('job_id')}:{scope_cover.get('band_index', 1)}"
                if scope_cover.get("job_id")
                else None
            ),
            selected_legend=scope_cover.get("class_legend"),
        )
        self.scenario_editor.restore(self._setup())
        self._refresh_comparison_combo(self._setup().get("comparison_job_id"))
        self.comparison_combo.setEnabled(True)

    def _scope_land_type_options(self, inputs):
        if inputs is None:
            return {}
        context = inputs["context"]
        if context["breakdown"] == "saved":
            land = self._selected("land_types")
            if land is None:
                return {}
            from te_schemas.results import RasterResults

            from .jobs.manager import job_manager

            job_manager.ensure_results_loaded(land)
            result = land.get_first_result_by_type(RasterResults)
            if result is None:
                return {}
            units = (result.data or {}).get("land_types_key", {}).get("units", {})
            return {
                int(code): value.get("label", str(code))
                if isinstance(value, dict)
                else str(value)
                for code, value in units.items()
            }
        if context["breakdown"] == "land_cover":
            band = self._land_cover_bands.get(self.land_cover_combo.currentData())
            return self._land_cover_class_labels(band)
        return {}

    @staticmethod
    def _land_cover_class_labels(band):
        if band is None:
            return {}
        metadata = getattr(getattr(band, "band_info", None), "metadata", {}) or {}
        nesting = metadata.get("nesting")
        if not nesting:
            return {}
        from te_schemas.land_cover import LCLegendNesting

        legend = LCLegendNesting.Schema().loads(nesting)
        return {
            int(item["value"]): item["label"]
            for item in legend.child.get_ramp_items()
            if item["value"] != legend.child.nodata.code
        }

    def _refresh_comparison_combo(self, selected_id):
        from .ldn_planning_assets import planning_raster_jobs

        blocked = self.comparison_combo.blockSignals(True)
        self.comparison_combo.clear()
        self.comparison_combo.addItem(self.tr("Do not compare"), None)
        jobs = sorted(
            planning_raster_jobs("ldn-planning-plan"),
            key=lambda job: job.start_date,
            reverse=True,
        )
        for job in jobs:
            if job.status in AVAILABLE:
                self.comparison_combo.addItem(job.task_name or str(job.id), str(job.id))
        if selected_id:
            index = self.comparison_combo.findData(selected_id)
            if index < 0:
                self.comparison_combo.addItem(
                    self.tr("Unavailable: %s") % selected_id, selected_id
                )
                index = self.comparison_combo.count() - 1
            self.comparison_combo.setCurrentIndex(index)
        else:
            self.comparison_combo.setCurrentIndex(0)
        self.comparison_combo.blockSignals(blocked)

    def _comparison_changed(self, _index):
        if self._changing or self._inputs() is None:
            return
        self._setup()["comparison_job_id"] = self.comparison_combo.currentData()
        saved = self._save()
        self._set_setup_save_status(
            self.tr("Changes saved.") if saved else self.tr("Changes were not saved.")
        )
        self._update_readiness()

    def _setup_changed(self, _index):
        if self._changing or self.data is None or self.setup_combo.currentIndex() < 0:
            return
        if not self._resolve_pending_setup_name():
            blocked = self.setup_combo.blockSignals(True)
            self.setup_combo.setCurrentIndex(
                self.setup_combo.findData(self.data["current"])
            )
            self.setup_combo.blockSignals(blocked)
            return
        self._save_view_state()
        self._clear_scope_preview()
        self.data["current"] = self.setup_combo.currentData()
        self._save()
        self.refresh()

    def _new_setup(self):
        inputs = self._inputs()
        if inputs is None or not self._resolve_pending_setup_name():
            return
        setup = new_setup()
        names = {item["task_name"] for item in self.data["setups"]}
        name = self.tr("New setup")
        setup["task_name"] = name
        suffix = 2
        while setup["task_name"] in names:
            setup["task_name"] = f"{name} {suffix}"
            suffix += 1
        setup["inputs"] = copy.deepcopy(inputs)
        self._save_view_state()
        self.data["setups"].append(setup)
        self.data["current"] = setup["id"]
        self._save()
        self.refresh()
        self._focus_section("scenario")
        self.setup_name_edit.setFocus()
        self.setup_name_edit.selectAll()

    def _delete_setup(self):
        data = self.data
        setup = self._setup()
        if data is None or setup is None:
            return
        buttons = QtWidgets.QMessageBox.StandardButton
        name = setup["task_name"] or self.tr("Unnamed setup")
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Delete active setup"),
            self.tr(
                '<p>Delete the active setup "%s"?</p>'
                "<p>This cannot be undone. Datasets and completed runs will "
                "not be deleted.</p>"
            )
            % escape(name),
            buttons.Yes | buttons.Cancel,
            buttons.Cancel,
        )
        if answer != buttons.Yes:
            return

        setup_id = setup["id"]
        remaining = [item for item in data["setups"] if item["id"] != setup_id]
        if not remaining:
            remaining.append(new_setup(self._current_area()))
        updated = {**data, "setups": remaining, "current": remaining[0]["id"]}
        if not self._save(updated):
            return

        self.data = updated
        self._pending_setup_name = None
        self._pending_setup_name_id = None
        self._clear_scope_preview()
        self._settings.remove(f"{VIEW_SETTINGS_KEY}/{setup_id}")
        self._settings.sync()
        if self._settings.status() != QtCore.QSettings.Status.NoError:
            self.view_save_status.setText(
                self.tr("Could not remove the deleted setup's view preferences.")
            )
            self.view_save_status.setVisible(True)
        self.refresh()
        self._set_setup_save_status(self.tr("Setup deleted."))

    def _setup_name_changed(self, name):
        if self._changing or self._inputs() is None:
            return
        setup = self._setup()
        if name == setup["task_name"]:
            self._pending_setup_name = None
            self._pending_setup_name_id = None
            self.setup_name_save_button.setEnabled(False)
            self.setup_save_status.setText("")
            return
        self._pending_setup_name = name
        self._pending_setup_name_id = setup["id"]
        self.setup_name_save_button.setEnabled(True)
        self._set_setup_save_status(self.tr("Setup name change not saved."))

    def _set_setup_save_status(self, message):
        if self._pending_setup_name_id is not None:
            message = self.tr("Setup name change not saved.")
        self.setup_save_status.setText(message)

    def _commit_setup_name(self, *_args):
        if self._pending_setup_name_id is None:
            return True
        setup = next(
            (
                item
                for item in self.data["setups"]
                if item["id"] == self._pending_setup_name_id
            ),
            None,
        )
        if setup is None:
            return False
        previous_name = setup["task_name"]
        setup["task_name"] = self._pending_setup_name
        if not self._save():
            setup["task_name"] = previous_name
            self._set_setup_save_status(self.tr("Setup name change not saved."))
            return False
        self._pending_setup_name = None
        self._pending_setup_name_id = None
        index = self.setup_combo.findData(setup["id"])
        if index >= 0:
            self.setup_combo.setItemText(
                index, setup["task_name"] or self.tr("Unnamed setup")
            )
        self.setup_name_save_button.setEnabled(False)
        self._set_setup_save_status(self.tr("Changes saved."))
        self._update_status()
        return True

    def _resolve_pending_setup_name(self):
        if self._pending_setup_name_id is None:
            return True
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Unsaved setup name"),
            self.tr("Save the changed setup name before continuing?"),
            QtWidgets.QMessageBox.StandardButton.Save
            | QtWidgets.QMessageBox.StandardButton.Discard
            | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Save,
        )
        if answer in (
            QtWidgets.QMessageBox.StandardButton.Save,
            QtWidgets.QMessageBox.StandardButton.Yes,
        ):
            return self._commit_setup_name()
        if answer in (
            QtWidgets.QMessageBox.StandardButton.Discard,
            QtWidgets.QMessageBox.StandardButton.No,
        ):
            setup = next(
                (
                    item
                    for item in self.data["setups"]
                    if item["id"] == self._pending_setup_name_id
                ),
                None,
            )
            if setup is None:
                return False
            self._pending_setup_name = None
            self._pending_setup_name_id = None
            self._changing = True
            try:
                self.setup_name_edit.setText(setup["task_name"])
            finally:
                self._changing = False
            self.setup_name_save_button.setEnabled(False)
            self._set_setup_save_status("")
            return True
        return False

    def _store_editor(self, *_args):
        if self._changing or self._inputs() is None:
            return
        self._clear_scope_preview()
        try:
            draft = self.scenario_editor.draft_values()
        except (ValueError, TypeError) as exc:
            self.scenario_editor.validation.setText(str(exc))
            saved = self._save()
            self._set_setup_save_status(
                self.tr("Changes saved.")
                if saved
                else self.tr("Changes were not saved.")
            )
            self._update_readiness()
            return
        self.scenario_editor.validation.clear()
        self._setup().update(draft)
        saved = self._save()
        self._set_setup_save_status(
            self.tr("Changes saved.") if saved else self.tr("Changes were not saved.")
        )
        self._update_status()

    def _context_changed(self, changed_year=None, *_args):
        if self._changing or self._inputs() is None:
            return
        self._clear_scope_preview()
        inputs = self._inputs()
        context = inputs["context"]
        context.update(
            {
                **{
                    key: spin.value() if spin.value() != 1979 else None
                    for key, spin in self.years.items()
                },
                "jurisdictions": self.jurisdictions_combo.currentData(),
            }
        )
        supported_years = self._baseline_year_range()
        if supported_years is not None:
            context["year_initial"], context["year_final"] = supported_years
        else:
            initial = context["year_initial"]
            final = context["year_final"]
            if (
                changed_year == "year_initial"
                and type(initial) is int
                and type(final) is int
                and initial >= final
            ):
                context["year_final"] = initial + 1
            elif (
                changed_year == "year_final"
                and type(initial) is int
                and type(final) is int
                and final <= initial
            ):
                context["year_initial"] = final - 1
        end_year = context["year_final"]
        target = context["target_year"]
        if type(end_year) is int and (target is None or target <= end_year):
            context["target_year"] = max(2030, end_year + 1)
        elif self._selected_baseline() is not None and target is None:
            context["target_year"] = 2030
        self._set_year_controls(supported_years, context)
        self._save()
        self._update_status()

    def _export_setup(self):
        if not self._resolve_pending_setup_name():
            return
        inputs = self._inputs()
        setup = self._setup()
        if inputs is None or setup is None:
            return
        if not setup["task_name"].strip():
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Setup name"),
                self.tr("Enter a setup name before saving."),
            )
            self.setup_name_edit.setFocus()
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            self.tr("Save setup to file"),
            f"{setup['task_name'] or 'scenario'}.json",
            self.tr("JSON files (*.json)"),
        )
        if not path:
            return
        data = {
            "format": "trends-earth-ldn-planning-setup",
            "version": 1,
            "setup": {
                key: copy.deepcopy(value)
                for key, value in setup.items()
                if key not in ("id", "latest_result_id")
            },
        }
        try:
            with open(path, "w", encoding="utf-8") as target:
                json.dump(data, target, indent=2, allow_nan=False)
        except (OSError, TypeError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot save setup"), str(exc))

    def _import_setup(self):
        if not self._resolve_pending_setup_name():
            return
        inputs = self._inputs()
        if inputs is None:
            return
        path = choose_input_files(
            self,
            self.tr("Load setup from file"),
            self.tr("JSON files (*.json)"),
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as source:
                data = json.load(source)
            if (
                not isinstance(data, dict)
                or data.get("format") != "trends-earth-ldn-planning-setup"
                or data.get("version") != 1
                or not isinstance(data.get("setup"), dict)
            ):
                raise ValueError(self.tr("Unsupported scenario settings file."))
            setup = copy.deepcopy(data["setup"])
            setup["id"] = str(uuid.uuid4())
            setup.pop("latest_result_id", None)
            validate_setup(setup)
        except (OSError, TypeError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot load setup"), str(exc))
            return
        self._save_view_state()
        self.data["setups"].append(setup)
        self.data["current"] = setup["id"]
        self._save()
        self.refresh()
        self._resolve_missing_datasets()

    def _resolve_missing_datasets(self, report_none=False):
        """Let the user replace datasets the current setup uses that are missing."""
        from . import ldn_planning_assets as assets
        from .areaofinterest import try_prepare_area_of_interest

        setup = self._setup()
        if setup is None:
            return
        references = assets.missing_dataset_references(setup, self._land_cover_bands)
        if not references:
            if report_none:
                QtWidgets.QMessageBox.information(
                    self,
                    self.tr("Reassign missing datasets"),
                    self.tr("All datasets used by this setup are available."),
                )
            return
        aoi = try_prepare_area_of_interest()
        candidates = (
            assets.candidate_datasets(aoi, self._land_cover_bands) if aoi else []
        )
        dialog = assets.DlgResolveDatasets(references, candidates, self)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        assignments = []
        for reference, band in dialog.assignments():
            band = dict(band)
            if reference["kind"] == "land_cover":
                band["class_legend"] = self._land_cover_class_labels(
                    self._land_cover_bands.get(
                        assets.land_cover_key(band["job_id"], band["band_index"])
                    )
                )
            assignments.append((reference, band))
        if not assignments:
            return
        updated, dropped = assets.reassign_dataset_references(setup, assignments)
        self.data["setups"][self.data["setups"].index(setup)] = updated
        self._save()
        self.refresh()
        if dropped:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Reassign missing datasets"),
                self.tr(
                    "Land-cover classes missing from the replacement legend were "
                    "removed:\n%s"
                )
                % "\n".join(
                    f"{name}: {', '.join(map(str, codes))}" for name, codes in dropped
                ),
            )

    def _update_jurisdiction_label(self, context):
        path = context["jurisdictions_path"]
        selected_file = context["jurisdictions"] == "file" and path
        self.jurisdictions_combo.setItemText(
            self.jurisdictions_combo.findData("file"),
            self.tr("Polygon file: %s (select to change)") % Path(path).name
            if selected_file
            else self.tr("Choose polygon file..."),
        )
        self.jurisdictions_combo.setToolTip(
            path if selected_file else self.tr("Choose a jurisdiction source.")
        )

    def _choose_jurisdictions(self, _index):
        inputs = self._inputs()
        if self._changing or inputs is None:
            return
        context = inputs["context"]
        if self.jurisdictions_combo.currentData() == "file":
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self,
                self.tr("Choose custom jurisdiction polygons"),
                context["jurisdictions_path"] or "",
                self.tr("Vector files (*.gpkg *.shp *.geojson);;All files (*)"),
            )
            if not path:
                self.jurisdictions_combo.setCurrentIndex(
                    self.jurisdictions_combo.findData(context["jurisdictions"])
                )
                return
            context["jurisdictions_path"] = path
        self._context_changed()
        self._update_jurisdiction_label(context)

    def _focus_section(self, section):
        widget = {
            "baseline": self.baseline_combo,
            "arr": self.combos["arr"],
            "prepare": self.section_groups["prepare"],
            "area": (
                self.adopt_area_button
                if self.adopt_area_button.isVisible()
                else self.region_selector
            ),
            "context": self.context_group,
            "breakdown": self.input_context_group,
            "goals": self.section_groups["goals"],
            "scenario": self.section_groups["scenario"],
        }.get(section, self.region_selector)
        ancestor = widget.parentWidget()
        while ancestor is not None and ancestor is not self:
            if isinstance(ancestor, QgsCollapsibleGroupBox):
                ancestor.setCollapsed(False)
            ancestor = ancestor.parentWidget()
        if isinstance(widget, QgsCollapsibleGroupBox):
            widget.setCollapsed(False)
        self.scroll.ensureWidgetVisible(widget)
        widget.setFocus()

    def _scenario_params(self, check_files=False):
        from te_algorithms.gdal.util import checksums_match, dataset_checksums

        from .calculate_ldn_planning import _status_type
        from .ldn_planning_assets import job_raster_path

        inputs = self._inputs()
        if inputs is None:
            raise ValueError(self.tr("Select a setup."))
        if not self._setup()["task_name"].strip():
            raise ValueError(self.tr("Enter a setup name before running."))
        if (
            current_area(use_cache=not check_files)["sha256"]
            != inputs["area"]["sha256"]
        ):
            raise ValueError(self.tr("Current region differs from the setup region."))
        arr = self._selected("arr")
        source = self._arr_source()
        baseline = self._selected_baseline()
        if arr is None:
            raise ValueError(self.tr("Select an available ARR classification."))
        if source is None:
            raise ValueError(
                self.tr(
                    "The ARR classification input is unavailable or its provenance "
                    "is missing. Restore the input or create a new classification."
                )
            )
        if baseline is None:
            raise ValueError(self.tr("Select an available baseline indicator."))
        if _status_type(baseline) != "3class":
            raise ValueError(self.tr("Select a three-class baseline indicator."))
        for key in ("arr", "baseline"):
            selection = inputs["selections"].get(key)
            if selection and selection["area_sha256"] != inputs["area"]["sha256"]:
                raise ValueError(
                    self.tr("Select %s again for the changed setup area.") % key
                )
        if self._lineage_states.get("arr") == "stale":
            raise ValueError(self.tr("ARR was created for a different region."))
        source_type = _status_type(source)
        baseline_period = band_period(baseline)
        source_period = band_period(source, reporting=True)
        if source_type == "7class":
            expected_baseline = band_period(source)
            if (
                baseline_period is not None
                and expected_baseline is not None
                and baseline_period != expected_baseline
            ):
                raise ValueError(
                    self.tr(
                        "The baseline period does not match the classification input."
                    )
                )
        if (
            not self._baseline_verified(source, baseline)
            and baseline_period is not None
            and source_period is not None
            and baseline_period[1] >= source_period[1]
        ):
            raise ValueError(
                self.tr(
                    "The separate baseline must end before the classification input."
                )
            )
        if not self._baseline_verified(source, baseline):
            expected_baseline = band_period(source) if source_type == "7class" else None
            if (
                baseline_period is None
                or (source_type == "7class" and expected_baseline is None)
                or (source_type != "7class" and source_period is None)
            ):
                raise ValueError(
                    self.tr(
                        "Baseline compatibility cannot be checked because period "
                        "metadata is unavailable. Select a baseline linked to the "
                        "classification input or restore its period metadata."
                    )
                )
        context = inputs["context"]
        years = [context[key] for key in ("year_initial", "year_final", "target_year")]
        if any(type(year) is not int or not 1980 <= year <= 2100 for year in years):
            raise ValueError(self.tr("Configure all three planning years."))
        if years[0] >= years[1] or years[2] <= years[1]:
            raise ValueError(
                self.tr(
                    "Initial year must precede reporting end; target year "
                    "must follow it."
                )
            )
        reporting = (
            None
            if self._baseline_verified(source, baseline)
            and (str(source.job.id), source.band_index)
            == (str(baseline.job.id), baseline.band_index)
            else source
        )
        arr_path, _ = job_raster_path(arr)
        params = {
            "arr_layer_path": arr_path,
            "arr_band_index": 1,
            "arr_job_id": str(arr.id),
            "status_baseline_path": str(baseline.path),
            "status_baseline_band_index": baseline.band_index,
            "status_baseline_job_id": str(baseline.job.id),
            "status_baseline_type": _status_type(baseline),
            "status_reporting_path": str(reporting.path) if reporting else None,
            "status_reporting_band_index": reporting.band_index if reporting else 1,
            "status_reporting_job_id": str(reporting.job.id) if reporting else None,
            "status_reporting_type": _status_type(reporting) if reporting else "3class",
            **{key: context[key] for key in self.years},
            "land_type_path": None,
            "land_type_band_index": 1,
            "land_type_job_id": None,
            "land_type_labels": None,
            "jurisdictions_path": None,
            "admin_jurisdictions_path": None,
            "aoi_checksum": inputs["area"]["sha256"],
        }
        arr_checksums = (arr.params or {}).get("status_input_checksums")
        if not arr_checksums:
            raise ValueError(
                self.tr("ARR input checksums are missing. Recreate the classification.")
            )
        params["arr_status_input_path"] = str(source.path)
        params["arr_status_input_checksums"] = copy.deepcopy(arr_checksums)
        if check_files and not checksums_match(
            arr_checksums, dataset_checksums(source.path)
        ):
            raise ValueError(
                self.tr("The ARR status input changed since classification.")
            )
        if context["breakdown"] == "saved":
            land = self._selected("land_types")
            if land is None or self._lineage_states.get("land_types") == "stale":
                raise ValueError(
                    self.tr(
                        "Choose matching saved land types or clear the land "
                        "types selection."
                    )
                )
            path, result = job_raster_path(land)
            units = (result.data or {}).get("land_types_key", {}).get("units", {})
            params.update(
                {
                    "land_type_path": path,
                    "land_type_job_id": str(land.id),
                    "land_type_labels": {
                        str(k): v.get("label", str(k))
                        if isinstance(v, dict)
                        else str(v)
                        for k, v in units.items()
                    },
                }
            )
        elif context["breakdown"] == "land_cover":
            land = self._land_cover_bands.get(self.land_cover_combo.currentData())
            if land is None:
                raise ValueError(self.tr("Select an available land cover dataset."))
            params.update(
                {
                    "land_type_path": str(land.path),
                    "land_type_band_index": land.band_index,
                    "land_type_job_id": str(land.job.id),
                    "land_type_labels": {
                        str(k): v
                        for k, v in self._land_cover_class_labels(land).items()
                    },
                }
            )
        if context["jurisdictions"] == "file":
            params["jurisdictions_path"] = context["jurisdictions_path"]
            if (
                not params["jurisdictions_path"]
                or not Path(params["jurisdictions_path"]).is_file()
            ):
                raise ValueError(
                    self.tr("Select an available jurisdiction polygon file.")
                )
        elif context["jurisdictions"] == "admin":
            from .conf import Setting, settings_manager

            if not settings_manager.get_value(Setting.COUNTRY_ID):
                raise ValueError(
                    self.tr("Select a country to use administrative jurisdictions.")
                )
            if check_files:
                from .calculate_ldn_planning import _resolve_admin_zones

                params["jurisdictions_path"] = _resolve_admin_zones(self)
                if params["jurisdictions_path"] is None:
                    raise ValueError(
                        self.tr("Could not prepare administrative jurisdictions.")
                    )
        setup = self._setup()
        comparison_job_id = setup.get("comparison_job_id")
        if comparison_job_id:
            comparison_job = next(
                (
                    job
                    for job in self._jobs.values()
                    if str(job.id) == comparison_job_id
                ),
                None,
            )
            if comparison_job is None:
                raise ValueError(
                    self.tr("The selected comparison plan is unavailable.")
                )
            if not job_manager.ensure_params_loaded(comparison_job):
                raise ValueError(
                    self.tr("Could not load the selected comparison plan parameters.")
                )
            if not job_manager.ensure_results_loaded(comparison_job):
                raise ValueError(
                    self.tr("Could not load the selected comparison plan report.")
                )
            report = (comparison_job.results.data or {}).get("report") or {}
            projection = report.get("projection")
            previous_params = copy.deepcopy(comparison_job.params or {})
            previous_params.pop("comparison", None)
            previous_params["input_checksums"] = report.get(
                "input_checksums", previous_params.get("input_checksums")
            )
            if not isinstance(projection, dict) or not previous_params.get(
                "input_checksums"
            ):
                raise ValueError(
                    self.tr(
                        "The selected plan has no projection or input provenance "
                        "for comparison."
                    )
                )
            params["comparison"] = {
                "job_id": str(comparison_job.id),
                "task_name": comparison_job.task_name or str(comparison_job.id),
                "projection": projection,
                "parameters": previous_params,
            }
        plan = self.scenario_editor.draft_values()
        if not plan["goals"]:
            raise ValueError(self.tr("Add at least one target or objective."))
        if not plan["interventions"]:
            raise ValueError(self.tr("Add at least one intervention."))
        arr_params = arr.params or {}
        if arr_params.get("risk_probability_for_loss") is True:
            risk_path = arr_params.get("risk_layer_path")
            if not risk_path:
                raise ValueError(
                    self.tr(
                        "The ARR classification marks a loss probability but has "
                        "no recorded risk raster. Recreate the classification."
                    )
                )
            risk_band_index = int(arr_params.get("risk_band_index", 1))
            if check_files:
                recorded_checksums = arr_params.get("risk_input_checksums")
                if not recorded_checksums:
                    raise ValueError(
                        self.tr(
                            "The ARR loss-probability input has no recorded "
                            "provenance. Recreate the classification."
                        )
                    )
                if not checksums_match(
                    recorded_checksums, dataset_checksums(risk_path)
                ):
                    raise ValueError(
                        self.tr(
                            "The ARR loss-probability raster changed after "
                            "classification. Recreate the classification."
                        )
                    )
        else:
            # Keep older setups working; new setups source loss probability
            # from the selected ARR classification instead.
            risk_path = plan["optimization_settings"].get("risk_raster_path")
            risk_band_index = 1
        if (
            any(
                goal.get("counting") in ("net_bau", "net_improvement_vs_bau")
                for goal in plan["goals"]
            )
            and not risk_path
        ):
            raise ValueError(
                self.tr(
                    "Net improvement vs BAU needs a 0–1 loss-probability raster. "
                    "Select a custom risk raster in ARR classification and mark it "
                    "as a loss probability."
                )
            )
        selected_region_ids = {
            region_id
            for row in [*plan["interventions"], *plan["goals"], plan["exclusions"]]
            for region_id in row.get("region_ids") or []
        }
        uses_admin_regions = any(
            (setup.get("regions") or {}).get(region_id, {}).get("source") == "admin"
            for region_id in selected_region_ids
        )
        if uses_admin_regions:
            if not params.get("admin_jurisdictions_path") and check_files:
                from .calculate_ldn_planning import _resolve_admin_zones

                params["admin_jurisdictions_path"] = _resolve_admin_zones(self)
            if check_files and not params.get("admin_jurisdictions_path"):
                raise ValueError(
                    self.tr("Could not prepare cached administrative boundaries.")
                )
        elif context["jurisdictions"] == "admin":
            params["admin_jurisdictions_path"] = params.get("jurisdictions_path")
        needs_land_cover = any(
            row.get("land_cover_classes")
            for row in [*plan["interventions"], *plan["goals"], plan["exclusions"]]
        ) or any(
            row.get("land_cover_transition_to") is not None
            for row in plan["interventions"]
        )
        if needs_land_cover:
            scope_cover = plan.get("scope_land_cover")
            if not scope_cover:
                raise ValueError(
                    self.tr(
                        "Select the land-cover layer used by scopes, exclusions, "
                        "or scenario transitions."
                    )
                )
            cover_key = f"{scope_cover['job_id']}:{scope_cover['band_index']}"
            cover_band = self._land_cover_bands.get(cover_key)
            if cover_band is None:
                raise ValueError(
                    self.tr(
                        "The land-cover layer used by scopes, exclusions, or "
                        "scenario transitions is unavailable."
                    )
                )
            params["scope_land_cover_path"] = str(cover_band.path)
            params["scope_land_cover_band_index"] = int(cover_band.band_index)
            params["scope_land_cover_job_id"] = str(cover_band.job.id)
            params["scope_land_cover_labels"] = {
                str(code): label
                for code, label in self._land_cover_class_labels(cover_band).items()
            }
        from .ldn_planning_assets import resolve_value_layer

        referenced_layers = {
            goal["value_layer_id"]
            for goal in plan["goals"]
            if goal.get("value_layer_id")
        }
        value_layers = [
            resolve_value_layer(layer, verify=check_files)
            for layer in plan["value_layers"]
            if layer["id"] in referenced_layers
        ]
        params.update(plan)
        params["value_layers"] = value_layers
        params["regions"] = copy.deepcopy(setup.get("regions") or {})
        params["region_source_paths"] = sorted(
            {
                params["regions"][region_id]["path"]
                for region_id in selected_region_ids
                if params["regions"].get(region_id, {}).get("source") == "file"
                and params["regions"][region_id].get("path")
            }
        )
        params["risk_raster_path"] = risk_path
        params["risk_raster_band_index"] = risk_band_index
        params.update(
            {
                "task_name": setup["task_name"],
                "task_notes": "",
                "planning_setup_id": setup["id"],
                "scenario_setup": copy.deepcopy(setup),
            }
        )
        if check_files:
            params["input_checksums"] = {
                key: dataset_checksums(params[key])
                for key in (
                    "arr_layer_path",
                    "status_baseline_path",
                    "status_reporting_path",
                    "land_type_path",
                    "scope_land_cover_path",
                    "jurisdictions_path",
                    "admin_jurisdictions_path",
                    "risk_raster_path",
                )
                if params.get(key)
            }
            params["input_checksums"].update(
                {
                    f"intervention_cost_{row['id']}": dataset_checksums(
                        row["cost_raster_path"]
                    )
                    for row in plan["interventions"]
                    if row.get("cost_raster_path")
                }
            )
            params["input_checksums"].update(
                {
                    f"intervention_effectiveness_{row['id']}": dataset_checksums(
                        row["effectiveness_raster_path"]
                    )
                    for row in plan["interventions"]
                    if row.get("effectiveness_raster_path")
                }
            )
            params["input_checksums"].update(
                {
                    f"region_source_{index}": dataset_checksums(path)
                    for index, path in enumerate(params["region_source_paths"])
                }
            )
            params["input_checksums"].update(
                {
                    f"value_layer_{layer['id']}": dataset_checksums(layer["path"])
                    for layer in value_layers
                }
            )
        return params

    def _update_readiness(self):
        if not hasattr(self, "scenario_editor"):
            return
        try:
            self._scenario_params()
        except (ValueError, OSError, RuntimeError) as exc:
            import html

            self._readiness_state = self.tr("Needs attention")
            message = str(exc)
            lowered = message.lower()
            if (
                "target" in lowered
                or "objective" in lowered
                or "intervention" in lowered
                or "value layer" in lowered
                or "exclusion" in lowered
            ):
                focus, label = (
                    "goals",
                    self.tr("Review plan design"),
                )
            elif (
                "baseline" in lowered
                or "jurisdiction" in lowered
                or "breakdown" in lowered
            ):
                focus, label = "breakdown", self.tr("Review inputs")
            elif "year" in lowered:
                focus, label = "context", self.tr("Review projection period")
            elif "setup name" in lowered:
                focus, label = "scenario", self.tr("Name this setup")
            elif "region" in lowered or "area" in lowered:
                focus, label = "area", self.tr("Review setup area")
            elif "arr" in lowered:
                focus, label = "prepare", self.tr("Review inputs")
            else:
                focus, label = (
                    "goals",
                    self.tr("Review plan design"),
                )
            self.readiness_label.setText(
                self.tr("Needs attention: %s") % html.escape(message)
                + f' <a href="{focus}">{label}</a>'
            )
        else:
            required = ["arr"]
            if self._inputs()["context"]["breakdown"] == "saved":
                required.append("land_types")
            unverified = any(
                self._lineage_states.get(key)
                in (
                    "unknown",
                    "processing",
                    "failed",
                )
                for key in required
            )
            self._readiness_state = (
                self.tr("Check inputs") if unverified else self.tr("Ready to run")
            )
            goals = self._setup().get("goals", [])
            objectives = sum(
                1 for goal in goals if goal.get("direction") in ("maximize", "minimize")
            )
            ready_text = self.tr(
                "%d targets, %d objectives, %d interventions and %d value layers "
                "configured."
            ) % (
                len(goals) - objectives,
                objectives,
                len(self._setup().get("interventions", [])),
                len(self._setup().get("value_layers", [])),
            )
            self.readiness_label.setText(
                self.tr(
                    "Scenario configured, but some source links or ARR input "
                    "contents are not verified. "
                    "Check the selected datasets before running."
                )
                if unverified
                else ready_text
            )
        self._update_section_title("scenario")

    def refresh(self, *_args):
        if self._disposed:
            return
        self._refresh_timer.stop()
        self._refresh_pending = False
        self._jobs_signature = self._current_jobs_signature()
        from .ldn_planning_assets import planning_raster_jobs

        blocked = self.region_selector.blockSignals(True)
        try:
            self.region_selector._update_current_region()
        finally:
            self.region_selector.blockSignals(blocked)
        self._ensure_setup()
        self._changing = True
        try:
            inputs = self._inputs()
            # Older setups could keep a land-cover selection while choosing no
            # breakdown; drop it so the derived breakdown stays unchanged.
            if (
                inputs is not None
                and inputs["context"]["breakdown"] != "land_cover"
                and not inputs["selections"].get("land_types")
                and inputs["selections"].pop("land_cover", None)
            ):
                self._save()
            self._jobs = {}
            self._baseline_bands = {}
            for band in baseline_bands() if inputs is not None else []:
                band_id = f"{band.job.id}:{band.band_index}"
                self._baseline_bands[band_id] = band
            from te_algorithms.gdal.land_deg import config as ld_config

            from .areaofinterest import try_prepare_area_of_interest
            from .data_io import _get_usable_bands

            indicators = {
                key: band
                for key, band in self._baseline_bands.items()
                if getattr(getattr(band, "band_info", None), "name", None)
                == ld_config.SDG_BAND_NAME
            }
            self._populate_band_combo(
                self.baseline_combo, indicators, "baseline", inputs
            )
            aoi = try_prepare_area_of_interest() if inputs else None
            self._land_cover_bands = {
                f"{band.job.id}:{band.band_index}": band
                for band in (
                    _get_usable_bands(
                        band_name=tuple(ld_config.LC_BAND_NAME)
                        if isinstance(ld_config.LC_BAND_NAME, list)
                        else ld_config.LC_BAND_NAME,
                        aoi=aoi,
                    )
                    if aoi
                    else []
                )
            }
            self._populate_band_combo(
                self.land_cover_combo, self._land_cover_bands, "land_cover", inputs
            )
            for key, _label, result_name, _bands in RESULTS:
                combo = self.combos[key]
                combo.clear()
                combo.addItem(self.tr("Not selected"), None)
                # ARR and land types must cover the inputs area, as in
                # other Trends.Earth dataset dropdowns.
                coverage_aoi = aoi if key in AOI_FILTERED_RESULTS else None
                jobs = planning_raster_jobs(result_name, aoi=coverage_aoi)
                if key == "scenario":
                    jobs = sorted(jobs, key=lambda job: job.start_date, reverse=True)
                for job in jobs:
                    if job.status not in AVAILABLE:
                        continue
                    job_id = str(job.id)
                    self._jobs[job_id] = job
                    combo.addItem(job.task_name or job_id, job_id)
                job_id = (
                    self.data["selected_run_id"]
                    if key == "scenario" and self.data is not None
                    else (inputs or {}).get("selections", {}).get(key, {}).get("job_id")
                )
                if job_id:
                    index = combo.findData(job_id)
                    if index < 0:
                        combo.addItem(self.tr("Unavailable: %s") % job_id, job_id)
                        index = combo.count() - 1
                    combo.setCurrentIndex(index)
                combo.setEnabled(inputs is not None)
            if inputs is not None:
                old_baseline = inputs["selections"].get("baseline")
                arr_id = inputs["selections"].get("arr", {}).get("job_id")
                source_changed = inputs.get("rate_arr_job_id") != arr_id
                baseline_changed = False
                if arr_id is None or self._selected("arr") is not None:
                    if source_changed:
                        inputs["rate_arr_job_id"] = arr_id
                    self._select_recorded_baseline(inputs)
                    baseline_changed = (
                        self._sync_baseline_years(inputs, reset=source_changed)
                        or old_baseline != inputs["selections"].get("baseline")
                        or source_changed
                    )
                if baseline_changed:
                    self._save()
                if self._sync_breakdown(inputs):
                    self._save()
            self._restore_editor(inputs)
            self.input_context_group.setEnabled(inputs is not None)
            self._restore_view_state(inputs)
        finally:
            self._changing = False
        self._update_status()
        self._display_area = self._current_area()

    def _update_status(self):
        inputs = self._inputs()
        self.adopt_area_button.setEnabled(inputs is not None)
        self._lineage_states = {}
        if inputs is None:
            self.area_label.setText(self.tr("Planning setups are unavailable."))
            self.adopt_area_button.setVisible(False)
            self.baseline_status.setText("")
            for key, _label, _result, _bands in RESULTS:
                self._set_lineage_status(key, "empty", "")
                self.step_buttons[key].setEnabled(False)
                self.map_buttons[key].setEnabled(False)
                self.result_summary_labels[key].clear()
                self.export_buttons[key].setEnabled(False)
            for key, group in self.section_groups.items():
                group.setTitle(self.section_titles[key])
            self.copy_setup_button.setEnabled(False)
            self.setup_save_status.clear()
            self._update_readiness()
            return
        area = self._current_area()
        area_matches = False
        if area is not None:
            if area["sha256"] == inputs["area"].get("sha256"):
                area_matches = True
                self.area_label.setText(
                    self.tr("Setup area: %s") % inputs["area"].get("name", "")
                )
            else:
                self.area_label.setText(
                    self.tr(
                        "Current area differs from setup area (%s). "
                        "Switch back or use the current region for this setup before running."
                    )
                    % inputs["area"].get("name", "")
                )
        self.adopt_area_button.setVisible(area is not None and not area_matches)
        baseline_selection = inputs["selections"].get("baseline")
        baseline = self._selected_baseline()
        source = self._arr_source()
        if source is None:
            self.baseline_status.setText(
                self.tr("The classification input is unavailable or not recorded.")
            )
        elif baseline is None and baseline_selection:
            self.baseline_status.setText(
                self.tr(
                    "Baseline unavailable for the current area; restore or replace it."
                )
            )
        elif baseline is None:
            self.baseline_status.setText(
                self.tr(
                    "Select the baseline indicator used to create the status input."
                )
            )
        elif baseline_selection and baseline_selection.get("area_sha256") != inputs[
            "area"
        ].get("sha256"):
            self.baseline_status.setText(
                self.tr("Selected before the setup area changed; update or replace.")
            )
        elif baseline_selection is None:
            period = band_period(baseline)
            self.baseline_status.setText(
                self.tr("Baseline period: %s–%s") % period
                if period
                else self.tr(
                    "Classification input period is not available in the dataset metadata."
                )
            )
        else:
            period = band_period(baseline)
            self.baseline_status.setText(
                self.tr("Baseline period: %s–%s") % period
                if period
                else self.tr(
                    "Baseline period is not available in the dataset metadata."
                )
            )
        if source is not None:
            from .calculate_ldn_planning import _status_type

            source_type = _status_type(source)
            expected_period = band_period(source) if source_type == "7class" else None
            if expected_period:
                self.baseline_status.setText(
                    self.baseline_status.text()
                    + " "
                    + self.tr("Status input baseline period: %s–%s") % expected_period
                )
            if baseline is not None and not self._baseline_verified(source, baseline):
                baseline_period = band_period(baseline)
                source_period = band_period(source, reporting=True)
                if (
                    source_type == "7class"
                    and expected_period is not None
                    and baseline_period is not None
                    and baseline_period != expected_period
                ):
                    self.baseline_status.setText(
                        self.baseline_status.text()
                        + " "
                        + self.tr(
                            "Selected baseline does not match the status baseline."
                        )
                    )
                elif (
                    source_type != "7class"
                    and baseline_period is not None
                    and source_period is not None
                    and baseline_period[1] >= source_period[1]
                ):
                    self.baseline_status.setText(
                        self.baseline_status.text()
                        + " "
                        + self.tr(
                            "Select a baseline ending before the classification period."
                        )
                    )
                elif (
                    baseline_period is None
                    or (source_type == "7class" and expected_period is None)
                    or (source_type != "7class" and source_period is None)
                ):
                    self.baseline_status.setText(
                        self.baseline_status.text()
                        + " "
                        + self.tr(
                            "Compatibility cannot be checked automatically because "
                            "period metadata is unavailable."
                        )
                    )
        for key, _label, _result, _bands in RESULTS:
            selection = (
                {
                    "job_id": self.data["selected_run_id"],
                    "area_sha256": inputs["area"]["sha256"],
                }
                if key == "scenario" and self.data["selected_run_id"]
                else inputs["selections"].get(key)
            )
            job = self._selected(key)
            button = self.step_buttons[key]
            button.setEnabled(True)
            button_labels = {
                "arr": (self.tr("Classify..."), self.tr("Revise...")),
                "land_types": (self.tr("Define..."), self.tr("Revise...")),
                "scenario": (
                    self.tr("Optimize and run plan"),
                    self.tr("Run plan again"),
                ),
            }
            button.setText(button_labels[key][bool(selection)])
            if key in ("arr", "land_types"):
                if key == "arr":
                    accessible_name = (
                        self.tr("Revise ARR classification")
                        if selection
                        else self.tr("Classify ARR")
                    )
                else:
                    accessible_name = (
                        self.tr("Revise land types")
                        if selection
                        else self.tr("Define land types")
                    )
                button.setAccessibleName(accessible_name)
            self.map_buttons[key].setEnabled(job is not None)
            self.export_buttons[key].setEnabled(job is not None)
            self.result_summary_labels[key].setText(
                self._result_metrics(key, job)
                if job is not None
                else self.tr("Select a saved result or create one.")
            )
            if pending := self._pending_result(key):
                self._set_lineage_status(
                    key, "processing", pending.get("task_name", "")
                )
                button.setEnabled(False)
                continue
            if failure := self._failed_results.get((self._setup()["id"], key)):
                self._set_lineage_status(key, "failed", failure)
                continue
            if not selection:
                state, text = "empty", self.tr("No result selected.")
            elif job is None:
                state, text = (
                    "unknown",
                    self.tr("Dataset unavailable; restore it or choose another."),
                )
            elif key == "scenario":
                state, text = "match", self.tr("Completed run")
            elif selection.get("area_sha256") != inputs["area"].get("sha256"):
                state, text = (
                    "stale",
                    self.tr("Selected before the setup area changed; update or rerun."),
                )
            else:
                state, text = self._lineage_status(key, job)
            self._set_lineage_status(key, state, text)
        for key in self.section_groups:
            self._update_section_title(key)
        self.copy_setup_button.setEnabled(self._selected("scenario") is not None)
        self._update_readiness()

    def _update_section_title(self, key):
        if key == "results":
            return
        if key == "scenario":
            state_label = getattr(self, "_readiness_state", self.tr("Needs attention"))
        elif key == "goals":
            state_label = (
                self.tr("Configured")
                if (self._setup() or {}).get("goals")
                else self.tr("Add targets or objectives")
            )
        else:
            result_key = {"prepare": "arr"}[key]
            state = self._lineage_states.get(result_key, "empty")
            state_label = {
                "match": self.tr("Ready"),
                "stale": self.tr("Needs update"),
                "unknown": self.tr("Check input"),
                "processing": self.tr("Running"),
                "failed": self.tr("Failed"),
                "empty": self.tr("Select inputs"),
            }[state]
        self.section_groups[key].setTitle(
            f"{self.section_titles[key]}  ·  {state_label}"
        )

    def _set_lineage_status(self, key, state, text):
        self._lineage_states[key] = state
        status = self.status_labels[key]
        icon = self.status_icons[key]
        icon.setProperty("lineage_state", state)
        hide_status = state == "match" and key in AOI_FILTERED_RESULTS
        status.setHidden(hide_status)
        icon.setHidden(hide_status)
        if hide_status:
            return

        labels = {
            "match": self.tr("Selected inputs match"),
            "stale": self.tr("Needs update"),
            "unknown": self.tr("Not verified"),
            "processing": self.tr("Result processing"),
            "failed": self.tr("Failed"),
        }
        if key != "scenario" and state in labels:
            label = labels[state]
            text = f"{label}: {text}" if text else label
        status.setText(text)
        icon.setToolTip(text)
        icon.setAccessibleName(labels.get(state, self.tr("No result selected")))
        icons = {
            "match": QtWidgets.QStyle.StandardPixmap.SP_DialogApplyButton,
            "stale": QtWidgets.QStyle.StandardPixmap.SP_DialogCancelButton,
            "unknown": QtWidgets.QStyle.StandardPixmap.SP_MessageBoxWarning,
            "processing": QtWidgets.QStyle.StandardPixmap.SP_BrowserReload,
            "failed": QtWidgets.QStyle.StandardPixmap.SP_MessageBoxCritical,
        }
        if state in icons:
            icon.setPixmap(self.style().standardIcon(icons[state]).pixmap(16, 16))
        else:
            icon.clear()

    def _lineage_status(self, key, job):
        if not job_manager.ensure_params_loaded(job):
            return (
                "unknown",
                self.tr(
                    "Recorded inputs are unavailable; inspect the dataset before use."
                ),
            )
        params = job.params or {}
        inputs = self._inputs()
        selections = inputs["selections"]
        missing = []
        recorded_area = params.get("aoi_checksum")
        if recorded_area and recorded_area != inputs["area"].get("sha256"):
            return "stale", self.tr("Created for a different setup area.")
        if not recorded_area:
            missing.append(self.tr("The dataset's analysis area was not recorded."))

        if key in ("arr", "land_types"):
            if missing:
                return "unknown", " ".join(missing)
            return "match", ""

        def check_raster(selection_key, path_key, band_key=None, job_key=None):
            selected = self._selected(selection_key)
            if selected is None:
                if selections.get(selection_key):
                    missing.append(
                        self.tr("Selected %s is unavailable.") % selection_key
                    )
                elif params.get(path_key):
                    missing.append(
                        self.tr("Select %s to check the recorded input.")
                        % selection_key
                    )
                return None
            if self._lineage_states.get(selection_key) == "stale":
                return self.tr("Selected %s needs updating.") % selection_key
            if self._lineage_states.get(selection_key) != "match":
                missing.append(self.tr("Selected %s is not verified.") % selection_key)
            recorded_id = params.get(job_key) if job_key else None
            if recorded_id:
                if str(recorded_id) != str(selected.id) or (
                    band_key is not None and params.get(band_key, 1) != 1
                ):
                    return (
                        self.tr("Uses a different %s dataset or band.") % selection_key
                    )
                return None
            return (
                self.tr("%s input ID is missing. Recreate this result.") % selection_key
            )

        if missing:
            return "unknown", " ".join(missing)
        return "match", self.tr(
            "Selected links match; file contents and dataset coverage are not verified."
        )

    def _run_step(self, key):
        if key == "arr":
            self._launch(arr_factory)
        elif key == "land_types":
            self._launch(land_types_factory)
        elif key == "scenario":
            self._scenario()

    def _require_area(self):
        inputs = self._inputs()
        area = self._current_area(use_cache=False)
        if inputs is None or area is None:
            return False
        if area["sha256"] != inputs["area"].get("sha256"):
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Different setup area"),
                self.tr(
                    "Switch to the setup area or explicitly use the current region."
                ),
            )
            return False
        return True

    def _launch(self, factory, **kwargs):
        if self._require_area():
            previous_result_key = self._launching_result_key
            self._launching_result_key = {
                arr_factory: "arr",
                land_types_factory: "land_types",
            }.get(factory)
            try:
                launch_calculate_dialog(
                    self._main_dock,
                    factory,
                    setup_inputs={"panel": self, "state": self.operation_context()},
                    **kwargs,
                )
            finally:
                self._launching_result_key = previous_result_key
            self.refresh()

    def _pending_result(self, key):
        pending = None
        for result in self._pending_results.values():
            if result["setup_id"] == self._setup()["id"] and result["key"] == key:
                pending = result
        return pending

    def _submitted_result(self, job):
        if self._disposed or self._launching_result_key is None:
            return
        script_name = getattr(getattr(job, "script", None), "name", None)
        if AUTO_SELECT_RESULT_KEYS.get(script_name) != self._launching_result_key:
            return
        inputs = self._inputs()
        if inputs is None:
            return
        key = self._launching_result_key
        self._failed_results.pop((self._setup()["id"], key), None)
        self._pending_results[str(job.id)] = {
            "key": key,
            "setup_id": self._setup()["id"],
            "area_sha256": inputs["area"].get("sha256"),
            "task_name": job.task_name or str(job.id),
        }
        self._update_status()

    def _failed_result(self, job):
        pending = self._pending_results.pop(str(job.id), None)
        if pending is None:
            return
        self._failed_results[(pending["setup_id"], pending["key"])] = self.tr(
            "Result processing failed; the current selection was not changed."
        )
        if self._inputs() is not None and self._setup()["id"] == pending["setup_id"]:
            self._update_status()

    def operation_context(self):
        inputs = self._inputs()
        return copy.deepcopy(
            {
                "setup_id": self._setup()["id"],
                "area": inputs["area"],
                "selections": inputs["selections"],
                "context": inputs["context"],
            }
        )

    def _scenario(self):
        if not self._resolve_pending_setup_name():
            return
        self._update_status()
        if not self._require_area() or not self._save():
            return
        from .areaofinterest import prepare_area_of_interest

        snapshot = copy.deepcopy((self._inputs(), self._setup()))
        try:
            params = self._scenario_params(check_files=True)
            aoi = prepare_area_of_interest()
            if aoi is None:
                raise ValueError(self.tr("Select a valid region before running."))
            if (
                snapshot != (self._inputs(), self._setup())
                or area_checksum(aoi.get_geojson()) != params["aoi_checksum"]
            ):
                raise ValueError(
                    self.tr(
                        "Setup inputs changed while preparing the run. "
                        "Update the inputs and try again."
                    )
                )
            job_manager.submit_local_job_as_qgstask(
                copy.deepcopy(params),
                script_name="ldn-planning-plan",
                area_of_interest=aoi,
            )
        except (ValueError, OSError, RuntimeError) as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot run plan"), str(exc))
        self._update_status()

    def _completed(self, job):
        if self._disposed or self.data is None:
            return
        pending = self._pending_results.pop(str(job.id), None)
        if pending is not None:
            for setup in self.data["setups"]:
                if setup["id"] != pending["setup_id"]:
                    continue
                key = pending["key"]
                selections = setup["inputs"]["selections"]
                selections[key] = {
                    "job_id": str(job.id),
                    "area_sha256": pending["area_sha256"],
                }
                if key == "land_types":
                    setup["inputs"]["context"]["breakdown"] = "saved"
                self._failed_results.pop((setup["id"], key), None)
                self._save()
                if self.data["current"] == setup["id"]:
                    self._request_refresh(force=True)
                break
        if not job_manager.ensure_params_loaded(job):
            return
        params = job.params or {}
        setup_id = params.get("planning_setup_id")
        if not setup_id:
            return
        for setup in self.data["setups"]:
            if setup["id"] != setup_id:
                continue
            previous = self._jobs.get(setup.get("latest_result_id"))
            if previous is not None and previous.start_date > job.start_date:
                return
            setup["latest_result_id"] = str(job.id)
            if self.data["current"] == setup["id"]:
                self.data["selected_run_id"] = str(job.id)
            self._save()
            self._request_refresh(force=True)
            return

    def _alternative(self):
        job = self._selected("scenario")
        inputs = self._inputs()
        if job is None or inputs is None:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Select run"),
                self.tr("Choose a completed run first."),
            )
            return
        if not job_manager.ensure_params_loaded(job):
            QtWidgets.QMessageBox.critical(
                self,
                self.tr("Cannot create alternative"),
                self.tr("Saved parameters are unavailable."),
            )
            return
        params = job.params or {}
        setup = copy.deepcopy(params.get("scenario_setup"))
        try:
            validate_setup(setup)
        except (TypeError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot create alternative"), str(exc)
            )
            return
        setup["id"] = str(uuid.uuid4())
        setup["task_name"] = (job.task_name or self.tr("Scenario")) + self.tr(
            " - alternative"
        )
        setup.pop("latest_result_id", None)
        if not self._resolve_pending_setup_name():
            return
        self._save_view_state()
        self.data["setups"].append(setup)
        self.data["current"] = setup["id"]
        self._save()
        self.refresh()
        self._focus_section("scenario")
        self.setup_name_edit.setFocus()
        self.setup_name_edit.selectAll()

    def _import_input(self):
        if not self._require_area():
            return
        from .ldn_planning_assets import DlgImportPlanningInput

        DlgImportPlanningInput(self).exec()
        self.refresh()

    def _show_map(self, key, bands):
        job = self._selected(key)
        if job is None:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("No dataset"),
                self.tr("Choose an available dataset first."),
            )
            return
        job_manager.ensure_results_loaded(job)
        job_manager.display_selected_job_results(job, list(bands))

    def _export_scenario_report(self, key):
        if key != "scenario":
            return
        job = self._selected(key)
        if job is None:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("No scenario result"),
                self.tr("Choose a saved scenario result first."),
            )
            return
        open_excel_report(job, self)


def open_panel(main_dock):
    main_dock.show()
    main_dock.raise_()
    main_dock.tabWidget.setCurrentWidget(main_dock.planning_panel)
    return main_dock.planning_panel
