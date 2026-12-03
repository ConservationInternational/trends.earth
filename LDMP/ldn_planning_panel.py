"""Editable LDN planning setups and completed runs."""

import copy
import json
import math
import uuid
from pathlib import Path

from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt import QtCore, QtWidgets
from te_algorithms.gdal.land_deg.ldn_planning_inputs import area_checksum
from te_schemas.jobs import JobStatus

from .jobs.manager import job_manager
from .ldn_planning_actions import (
    arr_factory,
    land_types_factory,
    launch_calculate_dialog,
    open_excel_report,
    priority_factory,
    selection_factory,
)

SETTINGS_KEY = "trends_earth/ldn_planning_setups"
VIEW_SETTINGS_KEY = "trends_earth/ldn_planning_view"
RESULTS = (
    ("arr", "Avoid / Reduce / Reverse", "ldn-planning-arr", (1,)),
    ("land_types", "Land types (optional)", "ldn-planning-land-types", (1,)),
    ("priority", "Priority layers", "ldn-planning-priority", (1, 2, 3)),
    ("candidate", "Priority selections", "ldn-planning-selection", (1,)),
    ("scenario", "Completed run", "ldn-planning-projection", (1, 2, 3)),
)
AVAILABLE = (JobStatus.DOWNLOADED, JobStatus.GENERATED_LOCALLY)
AOI_FILTERED_RESULTS = ("arr", "land_types", "priority")
AUTO_SELECT_RESULT_KEYS = {
    "ldn-planning-arr": "arr",
    "ldn-planning-land-types": "land_types",
    "ldn-planning-selection": "candidate",
}


def new_setup(area=None):
    return {
        "id": str(uuid.uuid4()),
        "targets": [],
        "targets_layer_job_id": None,
        "task_name": "New setup",
        "comparison_job_id": None,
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
        or not set(selections)
        <= {"arr", "land_types", "priority", "candidate", "baseline", "land_cover"}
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
        or not isinstance(setup.get("targets"), list)
        or not isinstance(setup.get("targets_layer_job_id"), (str, type(None)))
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
    for target in setup["targets"]:
        if (
            not isinstance(target, dict)
            or target.get("intervention") not in ("avoid", "reduce", "reverse")
            or not isinstance(target.get("effectiveness"), (int, float))
            or not math.isfinite(target["effectiveness"])
            or not 0 <= target["effectiveness"] <= 1
            or not isinstance(target.get("wkt_geometry"), str)
            or not target["wkt_geometry"]
            or not isinstance(target.get("geometry_crs"), str)
            or not target["geometry_crs"]
        ):
            raise ValueError("Invalid spatial target.")


def current_area():
    """Fingerprint the actual analysis geometry, not just its display name."""
    from .areaofinterest import prepare_area_of_interest
    from .conf import Setting, settings_manager

    aoi = prepare_area_of_interest(show_errors=False)
    if aoi is None:
        raise ValueError("Select a valid area of interest in Trends.Earth settings.")
    return {
        "name": settings_manager.get_value(Setting.AREA_NAME) or "",
        "sha256": area_checksum(aoi.get_geojson()),
    }


def baseline_bands():
    from te_algorithms.gdal.land_deg import config as ld_config

    from .areaofinterest import try_prepare_area_of_interest
    from .data_io import _get_usable_bands

    aoi = try_prepare_area_of_interest(use_cache=False)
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
        scroll.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        body = QtWidgets.QWidget()
        body.setMinimumWidth(0)
        body.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        body_layout = QtWidgets.QVBoxLayout(body)
        note = QtWidgets.QLabel(
            self.tr(
                "Prepare inputs, optionally select priority layers and pixels, "
                "then load spatial targets. Spatial targets define interventions "
                "and effectiveness; priorities rank pixels only within them."
            )
        )
        note.setWordWrap(True)
        body_layout.addWidget(note)
        self.section_groups = {}
        self.section_layouts = {}
        self.section_titles = {}
        for key, title in (
            ("prepare", self.tr("1  Prepare inputs")),
            ("ranking", self.tr("2  Select priority layers")),
            ("candidates", self.tr("3  Select priority pixels")),
            ("targets", self.tr("4  Spatial targets")),
            ("scenario", self.tr("5  Scenario setup and run")),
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
        self.breakdown_combo = QtWidgets.QComboBox()
        for label, value in (
            (self.tr("No land-type breakdown"), "none"),
            (self.tr("Saved land types"), "saved"),
            (self.tr("Land cover"), "land_cover"),
        ):
            self.breakdown_combo.addItem(label, value)
        breakdown_layout = QtWidgets.QFormLayout()
        breakdown_layout.setRowWrapPolicy(
            QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows
        )
        input_context_layout.addLayout(breakdown_layout)
        breakdown_layout.addRow(self.tr("Land-type breakdown"), self.breakdown_combo)
        self.breakdown_combo.currentIndexChanged.connect(self._context_changed)
        self.land_cover_combo = QtWidgets.QComboBox()
        self._land_cover_bands = {}
        breakdown_layout.addRow(self.tr("Land cover dataset"), self.land_cover_combo)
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
        self.scenario_layout.addWidget(self.context_group)

        self.combos = {}
        self.status_labels = {}
        self.status_icons = {}
        self.step_buttons = {}
        self.map_buttons = {}
        self.result_summary_labels = {}
        self.export_buttons = {}
        self._lineage_states = {}
        for key, label, _result, bands in RESULTS:
            group = (
                QtWidgets.QWidget()
                if key == "scenario"
                else QtWidgets.QGroupBox(self.tr(label))
            )
            inner = QtWidgets.QVBoxLayout(group)
            if key == "scenario":
                inner.setContentsMargins(0, 0, 0, 0)
            combo = QtWidgets.QComboBox()
            combo.currentIndexChanged.connect(
                lambda _index, k=key: self._selection_changed(k)
            )
            inner.addWidget(combo)
            status = QtWidgets.QLabel()
            status.setWordWrap(True)
            status_row = QtWidgets.QHBoxLayout()
            status_icon = QtWidgets.QLabel()
            status_icon.setFixedSize(18, 18)
            status_row.addWidget(status_icon)
            status_row.addWidget(status, 1)
            inner.addLayout(status_row)
            result_summary = QtWidgets.QLabel()
            result_summary.setWordWrap(True)
            inner.addWidget(result_summary)
            step_button = QtWidgets.QPushButton()
            step_button.clicked.connect(lambda _checked=False, k=key: self._run_step(k))
            step_button.setToolTip(
                self.tr(
                    "Open the tool with the current setup selections. "
                    "Inspect its settings before creating a new result."
                )
            )
            inner.addWidget(step_button)
            row = QtWidgets.QVBoxLayout()
            map_button = QtWidgets.QPushButton(
                self.tr("Open map") if key == "scenario" else self.tr("Map")
            )
            map_button.clicked.connect(
                lambda _checked=False, k=key, b=bands: self._show_map(k, b)
            )
            row.addWidget(map_button)
            export_button = QtWidgets.QPushButton(self.tr("Open report"))
            export_button.clicked.connect(
                lambda _checked=False, k=key: self._export_scenario_report(k)
            )
            export_button.setVisible(key == "scenario")
            row.addWidget(export_button)
            inner.addLayout(row)
            self.combos[key] = combo
            self.status_labels[key] = status
            self.status_icons[key] = status_icon
            self.step_buttons[key] = step_button
            self.map_buttons[key] = map_button
            self.result_summary_labels[key] = result_summary
            self.export_buttons[key] = export_button
            section_key = {
                "arr": "prepare",
                "land_types": "prepare",
                "priority": "ranking",
                "candidate": "candidates",
                "scenario": "scenario",
            }[key]
            if key == "scenario":
                self._build_scenario_editor()
            target_layout = (
                self.results_layout
                if key == "scenario"
                else self.section_layouts[section_key]
            )
            target_layout.addWidget(group)
        self.section_layouts["prepare"].addWidget(self.input_context_group)
        self.results_layout.addLayout(self.comparison_layout)
        self.scroll = scroll
        body_layout.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        for widget in body.findChildren(QtWidgets.QWidget):
            widget.setMinimumWidth(0)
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
        for section_key, section in self.section_groups.items():
            section.collapsedStateChanged.connect(
                lambda _checked, key=section_key: self._save_view_state(key)
            )
            section.collapsedStateChanged.connect(
                lambda _checked, key=section_key: self._update_section_title(key)
            )
        self._view_save_timer = QtCore.QTimer(self)
        self._view_save_timer.setSingleShot(True)
        self._view_save_timer.setInterval(300)
        self._view_save_timer.timeout.connect(self._save_view_state)
        self.scroll.verticalScrollBar().valueChanged.connect(
            lambda _value: self._view_save_timer.start()
        )
        for combo in self.findChildren(QtWidgets.QComboBox):
            combo.setMinimumContentsLength(10)
            combo.setSizeAdjustPolicy(
                QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
        self._signals = (
            job_manager.imported_job,
            job_manager.downloaded_job_results,
            job_manager.processed_local_job,
            job_manager.deleted_job,
            main_dock.cache_refresh_finished,
        )
        for signal in self._signals:
            signal.connect(self.refresh, QtCore.Qt.ConnectionType.QueuedConnection)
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
        self._disposed = True
        for signal in self._signals:
            signal.disconnect(self.refresh)
        job_manager.submitted_local_job.disconnect(self._submitted_result)
        job_manager.processed_local_job.disconnect(self._completed)
        job_manager.failed_local_job.disconnect(self._failed_result)

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "data") and not self._disposed:
            self.refresh()

    def _inputs(self):
        setup = self._setup()
        return setup["inputs"] if setup is not None else None

    def _save(self):
        try:
            save_setups(self._settings, self.data)
            return True
        except (OSError, TypeError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot save planning setup"), str(exc)
            )
            return False

    def _current_area(self):
        try:
            return current_area()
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
        area = self._current_area()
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
            inputs["area"] = area
            self._save()
            self.refresh()

    def _selection_changed(self, key):
        if self._changing:
            return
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
            if job_id:
                inputs["context"]["breakdown"] = "saved"
            elif inputs["context"]["breakdown"] == "saved":
                inputs["context"]["breakdown"] = "none"
            blocked = self.breakdown_combo.blockSignals(True)
            self.breakdown_combo.setCurrentIndex(
                self.breakdown_combo.findData(inputs["context"]["breakdown"])
            )
            self.breakdown_combo.blockSignals(blocked)
        self._save()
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
        self._save()
        self._update_status()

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
        defaults = {
            "prepare": True,
            "ranking": False,
            "candidates": False,
            "targets": True,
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
        elif key == "priority":
            classes = summary.get("classes", {})
            classes = classes if isinstance(classes, dict) else {}
            items = []
            for name in ("avoid", "reduce", "reverse"):
                value = classes.get(name, {})
                value = value if isinstance(value, dict) else {}
                scored = area(self.tr(name.title()), value.get("scored_area_km2"))
                coverage = value.get("coverage_fraction")
                if scored:
                    items.append(scored)
                if (
                    isinstance(coverage, (int, float))
                    and not isinstance(coverage, bool)
                    and math.isfinite(coverage)
                ):
                    items.append(
                        self.tr("%s coverage: %s%%")
                        % (name.title(), f"{coverage * 100:.1f}")
                    )
                else:
                    items.append(self.tr("%s coverage: Not available") % name.title())
            items.append(self.tr("Scores compare only within each class."))
        elif key == "candidate":
            selections = summary.get("selections", {})
            selections = selections if isinstance(selections, dict) else {}
            items = [
                area(
                    self.tr(name.title()),
                    (
                        selection.get("selected_area_km2")
                        if isinstance(selection := selections.get(name), dict)
                        else None
                    ),
                )
                for name in ("avoid", "reduce", "reverse")
            ]
            if job_manager.ensure_params_loaded(job):
                settings = (job.params or {}).get("selections")
                if isinstance(settings, dict):
                    for name in ("avoid", "reduce", "reverse"):
                        setting = settings.get(name)
                        if not isinstance(setting, dict):
                            continue
                        method = {
                            "area": self.tr("area limit"),
                            "threshold": self.tr("minimum score"),
                        }.get(setting.get("mode"), self.tr("Not available"))
                        items.append(self.tr("%s: %s") % (name.title(), method))
                else:
                    items.append(self.tr("Selection method: Not available."))
            else:
                items.append(self.tr("Selection method: Not available."))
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
        return (
            "  •  ".join(items)
            if items
            else self.tr("Result details are not available.")
        )

    def _build_scenario_editor(self):
        from .calculate_ldn_planning import ScenarioTargetsWidget

        inner = self.scenario_layout
        self.scenario_editor = ScenarioTargetsWidget(self)
        self.scenario_editor.changed.connect(self._store_editor)
        self.section_layouts["targets"].addWidget(self.scenario_editor)
        setup_note = QtWidgets.QLabel(
            self.tr(
                "A setup includes choices from every step. Edits are saved "
                "automatically; loading a setup does not run it."
            )
        )
        setup_note.setWordWrap(True)
        inner.addWidget(setup_note)
        inner.addWidget(QtWidgets.QLabel(self.tr("Active setup")))
        self.setup_combo = QtWidgets.QComboBox()
        self.setup_combo.currentIndexChanged.connect(self._setup_changed)
        inner.addWidget(self.setup_combo)
        name_label = QtWidgets.QLabel(self.tr("Setup name"))
        self.setup_name_edit = QtWidgets.QLineEdit()
        self.setup_name_edit.setPlaceholderText(self.tr("Name this setup"))
        self.setup_name_edit.setToolTip(
            self.tr("Used for the saved setup and its scenario runs.")
        )
        name_label.setBuddy(self.setup_name_edit)
        inner.addWidget(name_label)
        inner.addWidget(self.setup_name_edit)
        self.setup_name_edit.textChanged.connect(self._store_editor)
        draft_menu = QtWidgets.QMenu(self)
        draft_menu.addAction(self.tr("New setup"), self._new_setup)
        draft_menu.addSeparator()
        draft_menu.addAction(self.tr("Save setup to file..."), self._export_setup)
        draft_menu.addAction(self.tr("Load setup from file..."), self._import_setup)
        self.setup_menu_button = QtWidgets.QPushButton(self.tr("Setup actions"))
        self.setup_menu_button.setMenu(draft_menu)
        inner.addWidget(self.setup_menu_button)
        self.setup_save_status = QtWidgets.QLabel()
        self.setup_save_status.setWordWrap(True)
        inner.addWidget(self.setup_save_status)
        self.comparison_label = QtWidgets.QLabel()
        self.comparison_label.setWordWrap(True)
        inner.addWidget(self.comparison_label)
        self.clear_comparison_button = QtWidgets.QPushButton(
            self.tr("Clear comparison reference")
        )
        self.clear_comparison_button.clicked.connect(self._clear_comparison)
        inner.addWidget(self.clear_comparison_button)
        self.readiness_label = QtWidgets.QLabel()
        self.readiness_label.setWordWrap(True)
        self.readiness_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self.readiness_label.linkActivated.connect(self._focus_section)
        inner.addWidget(self.readiness_label)
        self.step_buttons["scenario"].setToolTip(
            self.tr("Run this scenario as a new saved result.")
        )
        inner.addWidget(self.step_buttons["scenario"])
        self.comparison_layout = QtWidgets.QVBoxLayout()
        self.copy_setup_button = QtWidgets.QPushButton(
            self.tr("Create setup from this run...")
        )
        self.copy_setup_button.clicked.connect(self._alternative)
        self.comparison_layout.addWidget(self.copy_setup_button)
        self.compare_button = QtWidgets.QPushButton(
            self.tr("Use as comparison reference")
        )
        self.compare_button.setToolTip(
            self.tr(
                "Select a reference for the next Run scenario. This does not start a run."
            )
        )
        self.compare_button.clicked.connect(self._compare)
        self.comparison_layout.addWidget(self.compare_button)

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
        self.context_group.setEnabled(inputs is not None)
        self.section_groups["targets"].setEnabled(inputs is not None)
        self.scenario_group.setEnabled(inputs is not None)
        self.results_group.setEnabled(inputs is not None)
        self.setup_combo.clear()
        if inputs is None:
            self.setup_name_edit.clear()
            self.scenario_editor.restore(new_setup())
            return
        context = inputs["context"]
        self._set_year_controls(self._baseline_year_range(), context)
        self.breakdown_combo.setCurrentIndex(
            self.breakdown_combo.findData(context["breakdown"])
        )
        self.land_cover_combo.setEnabled(context["breakdown"] == "land_cover")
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
        self.setup_name_edit.setText(self._setup()["task_name"])
        self.scenario_editor.restore(self._setup())
        combo = self.scenario_editor.combo_targets_layer
        blocked = combo.blockSignals(True)
        combo.setCurrentIndex(-1)
        combo.blockSignals(blocked)
        self.scenario_editor._refresh_targets_combo(
            self._setup().get("targets_layer_job_id")
        )

    def _setup_changed(self, _index):
        if self._changing or self.data is None or self.setup_combo.currentIndex() < 0:
            return
        self.data["current"] = self.setup_combo.currentData()
        self._save()
        self.refresh()

    def _new_setup(self):
        inputs = self._inputs()
        if inputs is None:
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
        self.data["setups"].append(setup)
        self.data["current"] = setup["id"]
        self._save()
        self.refresh()
        self._focus_section("scenario")
        self.setup_name_edit.setFocus()
        self.setup_name_edit.selectAll()

    def _store_editor(self, *_args):
        if self._changing or self._inputs() is None:
            return
        self.scenario_editor._refresh_target_list()
        self._setup().update(self.scenario_editor.draft_values())
        self._setup()["task_name"] = self.setup_name_edit.text()
        self.setup_combo.setItemText(
            self.setup_combo.currentIndex(),
            self._setup()["task_name"] or self.tr("Unnamed setup"),
        )
        saved = self._save()
        self.setup_save_status.setText(
            self.tr("Changes saved.") if saved else self.tr("Changes were not saved.")
        )
        self._update_status()

    def _context_changed(self, changed_year=None, *_args):
        if self._changing or self._inputs() is None:
            return
        inputs = self._inputs()
        context = inputs["context"]
        context.update(
            {
                **{
                    key: spin.value() if spin.value() != 1979 else None
                    for key, spin in self.years.items()
                },
                "breakdown": self.breakdown_combo.currentData(),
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
        self.land_cover_combo.setEnabled(
            self.breakdown_combo.currentData() == "land_cover"
        )
        self._save()
        self._update_status()

    def _export_setup(self):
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
        inputs = self._inputs()
        if inputs is None:
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Load setup from file"),
            "",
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
        self.data["setups"].append(setup)
        self.data["current"] = setup["id"]
        self._save()
        self.refresh()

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
            "ranking": self.combos["priority"],
            "priority": self.combos["priority"],
            "candidate": self.combos["candidate"],
            "candidates": self.section_groups["candidates"],
            "context": self.context_group,
            "breakdown": self.input_context_group,
            "targets": self.scenario_editor,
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
        from te_algorithms.common.checksum import file_checksum
        from te_algorithms.gdal.util import dataset_checksums

        from .calculate_ldn_planning import ScenarioTargetsWidget, _status_type
        from .calculate_ldn_priority import job_raster_path

        inputs = self._inputs()
        if inputs is None:
            raise ValueError(self.tr("Select a setup."))
        if not self._setup()["task_name"].strip():
            raise ValueError(self.tr("Enter a setup name before running."))
        if current_area()["sha256"] != inputs["area"]["sha256"]:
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
            "aoi_checksum": inputs["area"]["sha256"],
        }
        arr_checksums = (arr.params or {}).get("status_input_checksums")
        if not arr_checksums:
            raise ValueError(
                self.tr("ARR input checksums are missing. Recreate the classification.")
            )
        params["arr_status_input_path"] = str(source.path)
        params["arr_status_input_checksums"] = copy.deepcopy(arr_checksums)
        if check_files and dataset_checksums(source.path) != arr_checksums:
            raise ValueError(
                self.tr("The ARR status input changed since classification.")
            )
        if context["breakdown"] == "saved":
            land = self._selected("land_types")
            if land is None or self._lineage_states.get("land_types") == "stale":
                raise ValueError(
                    self.tr(
                        "Choose matching saved land types or explicitly choose no breakdown."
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
                        str(k): v for k, v in ScenarioTargetsWidget._LC_LABELS.items()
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
        targets = []
        priority_selection = None
        selection_job = self._selected("candidate")
        spatial_targets = setup["targets"]
        if (
            spatial_targets
            and selection_job is None
            and inputs["selections"].get("candidate")
        ):
            raise ValueError(self.tr("Select an available priority selection."))
        if selection_job is not None and spatial_targets:
            if self._lineage_states.get("candidate") == "stale":
                raise ValueError(
                    self.tr(
                        "Priority inputs differ; update the priority selection before running."
                    )
                )
            if not job_manager.ensure_params_loaded(selection_job):
                raise ValueError(
                    self.tr("Priority selection settings are unavailable.")
                )
            selection_params = selection_job.params or {}
            priority = self._selected("priority")
            if priority is None or not job_manager.ensure_params_loaded(priority):
                raise ValueError(
                    self.tr("Select the priority layer used to create this selection.")
                )
            if selection_params.get("priority_job_id") != str(priority.id):
                raise ValueError(
                    self.tr(
                        "The priority selection was created from a different "
                        "priority layer. Recreate it from the selected layer."
                    )
                )
            score_path, _priority_result = job_raster_path(priority)
            if selection_params.get("score_path") != score_path:
                raise ValueError(
                    self.tr(
                        "The priority layer no longer matches this selection. "
                        "Recreate the priority selection."
                    )
                )
            selections = selection_params.get("selections")
            if not isinstance(selections, dict) or not selections:
                raise ValueError(
                    self.tr("The priority selection has no saved class settings.")
                )
            _selection_path, selection_result = job_raster_path(selection_job)
            score_sha256 = (
                (selection_result.data or {})
                .get("report", {})
                .get("summary", {})
                .get("score_sha256")
            )
            if check_files and (
                not score_sha256 or file_checksum(score_path) != score_sha256
            ):
                raise ValueError(
                    self.tr(
                        "The priority layer changed since selection. Recreate "
                        "the priority selection."
                    )
                )
            priority_selection = {
                "score_path": score_path,
                "score_sha256": score_sha256,
                "coverage_path": selection_params.get("coverage_path"),
                "selections": copy.deepcopy(selections),
                "priority_job_id": str(priority.id),
                "selection_job_id": str(selection_job.id),
            }
        if spatial_targets:
            targets.extend(copy.deepcopy(spatial_targets))
        if priority_selection:
            params["priority_selection"] = priority_selection
        params.update(
            {
                "targets": targets,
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
                    "jurisdictions_path",
                )
                if params.get(key)
            }
        return params

    def _update_readiness(self):
        if not hasattr(self, "scenario_editor"):
            return
        try:
            self._scenario_params()
            comparison_id = self._setup().get("comparison_job_id")
            if comparison_id and comparison_id not in self._jobs:
                raise ValueError(
                    self.tr("Comparison reference unavailable; clear or replace it.")
                )
        except (ValueError, OSError, RuntimeError) as exc:
            import html

            self._readiness_state = self.tr("Needs attention")
            message = str(exc)
            lowered = message.lower()
            if "priority target" in lowered or "spatial target" in lowered:
                focus, label = "targets", self.tr("Configure targets")
            elif "candidate" in lowered or "selection" in lowered:
                focus, label = "candidates", self.tr("Review priority selection")
            elif "priority" in lowered or "ranking" in lowered:
                focus, label = "ranking", self.tr("Review priority layers")
            elif (
                "baseline" in lowered
                or "jurisdiction" in lowered
                or "breakdown" in lowered
            ):
                focus, label = "breakdown", self.tr("Review inputs")
            elif "year" in lowered:
                focus, label = "context", self.tr("Review projection period")
            elif "comparison" in lowered:
                focus, label = "scenario", self.tr("Review comparison reference")
            elif "setup name" in lowered:
                focus, label = "scenario", self.tr("Name this setup")
            elif "region" in lowered or "area" in lowered:
                focus, label = "area", self.tr("Review setup area")
            elif "arr" in lowered:
                focus, label = "prepare", self.tr("Review inputs")
            else:
                focus, label = "targets", self.tr("Review scenario targets")
            self.readiness_label.setText(
                self.tr("Needs attention: %s") % html.escape(message)
                + f' <a href="{focus}">{label}</a>'
            )
        else:
            required = ["arr"]
            if self._inputs()["context"]["breakdown"] == "saved":
                required.append("land_types")
            has_spatial_targets = bool(self._setup()["targets"])
            if has_spatial_targets and self._selected("candidate") is not None:
                required.append("candidate")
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
            if not has_spatial_targets:
                ready_text = self.tr("No spatial targets")
            elif self._selected("candidate") is not None:
                ready_text = self.tr(
                    "Spatial targets define interventions; the priority selection will rank pixels only within those targets."
                )
            else:
                ready_text = self.tr(
                    "Spatial targets define intervention locations, types, and effectiveness."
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

    def _clear_comparison(self):
        if self._inputs() is None:
            return
        self._setup()["comparison_job_id"] = None
        self._save()
        self._update_status()

    def refresh(self, *_args):
        if self._disposed:
            return
        from .calculate_ldn_priority import planning_raster_jobs

        blocked = self.region_selector.blockSignals(True)
        try:
            self.region_selector._update_current_region()
        finally:
            self.region_selector.blockSignals(blocked)
        self._ensure_setup()
        self._changing = True
        try:
            inputs = self._inputs()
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
            aoi = try_prepare_area_of_interest(use_cache=False) if inputs else None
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
            self._restore_editor(inputs)
            self.input_context_group.setEnabled(inputs is not None)
            self._restore_view_state(inputs)
        finally:
            self._changing = False
        self._update_status()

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
            self.compare_button.setEnabled(False)
            self.copy_setup_button.setEnabled(False)
            self.comparison_label.clear()
            self.clear_comparison_button.setVisible(False)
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
                "arr": (
                    self.tr("Classify land..."),
                    self.tr("Revise classification..."),
                ),
                "land_types": (
                    self.tr("Define land types..."),
                    self.tr("Revise land types..."),
                ),
                "priority": (
                    self.tr("Create priority layers..."),
                    self.tr("Revise priority layers..."),
                ),
                "candidate": (
                    self.tr("Create priority selection..."),
                    self.tr("Revise priority selection..."),
                ),
                "scenario": (self.tr("Run scenario"), self.tr("Run scenario")),
            }
            button.setText(button_labels[key][bool(selection)])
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
        setup = self._setup()
        comparison_id = setup.get("comparison_job_id") if setup else None
        comparison_job = self._jobs.get(comparison_id)
        self.comparison_label.setText(
            self.tr("Comparison reference: %s")
            % (comparison_job.task_name or comparison_id)
            if comparison_job is not None
            else (
                self.tr("Comparison reference unavailable: %s") % comparison_id
                if comparison_id
                else ""
            )
        )
        self.clear_comparison_button.setVisible(comparison_id is not None)
        self.compare_button.setEnabled(self._selected("scenario") is not None)
        self.copy_setup_button.setEnabled(self._selected("scenario") is not None)
        self._update_readiness()

    def _update_section_title(self, key):
        if key == "results":
            return
        if key == "scenario":
            state_label = getattr(self, "_readiness_state", self.tr("Needs attention"))
        elif key == "targets":
            state_label = (
                self.tr("Loaded")
                if (self._setup() or {}).get("targets")
                else self.tr("No spatial targets")
            )
        else:
            result_key = {
                "prepare": "arr",
                "ranking": "priority",
                "candidates": "candidate",
            }[key]
            state = self._lineage_states.get(result_key, "empty")
            state_label = {
                "match": self.tr("Ready"),
                "stale": self.tr("Needs update"),
                "unknown": self.tr("Check input"),
                "processing": self.tr("Running"),
                "failed": self.tr("Failed"),
                "empty": (
                    self.tr("Optional")
                    if key in ("ranking", "candidates")
                    else self.tr("Select inputs")
                ),
            }[state]
            if (
                key in ("ranking", "candidates")
                and state in ("stale", "unknown")
                and not (
                    (self._setup() or {}).get("targets")
                    and self._inputs()["selections"].get("candidate")
                )
            ):
                state_label = self.tr("Not used")
        self.section_groups[key].setTitle(
            f"{self.section_titles[key]}  ·  {state_label}"
        )

    def _set_lineage_status(self, key, state, text):
        self._lineage_states[key] = state
        labels = {
            "match": (
                self.tr("Analysis area matches")
                if key in ("arr", "land_types")
                else self.tr("Selected inputs match")
            ),
            "stale": self.tr("Needs update"),
            "unknown": self.tr("Not verified"),
            "processing": self.tr("Result processing"),
            "failed": self.tr("Failed"),
        }
        if key == "scenario":
            self.status_labels[key].setText(text)
        elif state in labels:
            label = labels[state]
            self.status_labels[key].setText(f"{label}: {text}" if text else label)
        else:
            self.status_labels[key].setText(text)
        icon = self.status_icons[key]
        icon.setProperty("lineage_state", state)
        icon.setToolTip(self.status_labels[key].text())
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

        if key == "priority":
            if not selections.get("arr"):
                missing.append(
                    self.tr("Select an ARR classification to check its input.")
                )
            for selection_key, path_key, band_key, job_key in (
                ("arr", "arr_layer_path", "arr_band_index", "arr_job_id"),
                ("land_types", "land_type_path", None, "land_type_job_id"),
            ):
                mismatch = check_raster(selection_key, path_key, band_key, job_key)
                if mismatch:
                    return "stale", mismatch
        elif key == "candidate":
            priority = self._selected("priority")
            recorded = params.get("priority_job_id")
            if not recorded:
                missing.append(
                    self.tr("Priority lineage not recorded; inspect this result.")
                )
            if priority is None:
                missing.append(self.tr("Source priority: %s") % (recorded or "unknown"))
            elif recorded and recorded != str(priority.id):
                return "stale", self.tr(
                    "Uses different priority layers; revise or clear the selection."
                )
            elif self._lineage_states.get("priority") == "stale":
                return "stale", self.tr(
                    "The selected priority layers need updating; revise or clear the selection."
                )
            elif self._lineage_states.get("priority") != "match":
                missing.append(self.tr("The selected priority input is not verified."))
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
        elif key == "priority":
            self._prioritize()
        elif key == "candidate":
            self._select_candidates()
        elif key == "scenario":
            self._scenario()

    def _require_area(self):
        inputs = self._inputs()
        area = self._current_area()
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
                selection_factory: "candidate",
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

    def _prioritize(self):
        arr = self._selected("arr")
        if arr is None:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Select ARR"),
                self.tr("Choose an ARR classification first."),
            )
            return
        kwargs = {"draft_name": "priority-" + self._setup()["id"]}
        land_types = self._selected("land_types")
        if self._inputs()["selections"].get("land_types") and land_types is None:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Dataset unavailable"),
                self.tr(
                    "The selected land types are unavailable. Restore or replace them."
                ),
            )
            return
        previous = self._selected("priority")
        if previous is not None:
            if not job_manager.ensure_params_loaded(previous):
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Settings unavailable"),
                    self.tr("The selected priority settings cannot be loaded."),
                )
                return
            kwargs["preselect_priority_settings"] = copy.deepcopy(previous.params or {})
        self._launch(priority_factory, **kwargs)

    def _select_candidates(self):
        priority = self._selected("priority")
        if priority is None:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Select priority"),
                self.tr("Create or select priority layers first."),
            )
            return
        kwargs = {"preselect_priority_job_id": str(priority.id)}
        previous = self._selected("candidate")
        if previous is not None:
            if not job_manager.ensure_params_loaded(previous):
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Settings unavailable"),
                    self.tr(
                        "The selected priority-selection settings cannot be loaded."
                    ),
                )
                return
            selections = (previous.params or {}).get("selections")
            if not isinstance(selections, dict) or not selections:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Settings unavailable"),
                    self.tr(
                        "The selected priority-selection settings are missing. "
                        "Clear the selection to create a new priority selection."
                    ),
                )
                return
            kwargs["preselect_selections"] = copy.deepcopy(selections)
        self._launch(selection_factory, **kwargs)

    def _scenario(self, comparison=None):
        self._update_status()
        if not self._require_area() or not self._save():
            return
        from te_algorithms.gdal.land_deg.ldn_planning import compare_scenarios
        from te_schemas.results import RasterResults

        from .areaofinterest import prepare_area_of_interest

        snapshot = copy.deepcopy((self._inputs(), self._setup()))
        try:
            params = self._scenario_params(check_files=True)
            comparison_id = self._setup().get("comparison_job_id")
            if comparison is None and comparison_id:
                comparison = self._jobs.get(comparison_id)
                if comparison is None:
                    raise ValueError(
                        self.tr(
                            "Comparison result is unavailable. Clear or replace it."
                        )
                    )
            if comparison is not None:
                job_manager.ensure_results_loaded(comparison)
                if not job_manager.ensure_params_loaded(comparison):
                    raise ValueError(self.tr("Comparison parameters are unavailable."))
                result = comparison.get_first_result_by_type(RasterResults)
                if result is None:
                    raise ValueError(self.tr("Comparison result has no raster data."))
                params["comparison"] = {
                    "job_id": str(comparison.id),
                    "task_name": comparison.task_name,
                    "projection": (result.data or {}).get("projection"),
                    "parameters": comparison.params,
                }
                # The helper checks reference inputs before calculating differences.
                compare_scenarios(params, params["comparison"]["projection"])
            if (
                not params["targets"]
                and QtWidgets.QMessageBox.question(
                    self,
                    self.tr("No targets"),
                    self.tr(
                        "This scenario has no interventions and will produce no changes. Run it anyway?"
                    ),
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.No,
                )
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return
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
                script_name="ldn-planning-projection",
                area_of_interest=aoi,
            )
        except (ValueError, OSError, RuntimeError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot run scenario"), str(exc)
            )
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
                    self.refresh()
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
            self.refresh()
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
        self.data["setups"].append(setup)
        self.data["current"] = setup["id"]
        self._save()
        self.refresh()
        self._focus_section("scenario")
        self.setup_name_edit.setFocus()
        self.setup_name_edit.selectAll()

    def _compare(self):
        scenario = self._selected("scenario")
        if scenario is None:
            QtWidgets.QMessageBox.information(
                self, self.tr("Select run"), self.tr("Choose a completed run first.")
            )
            return
        self._setup()["comparison_job_id"] = str(scenario.id)
        self._save()
        self._update_status()
        self._focus_section("scenario")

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
    main_dock.planning_panel.refresh()
    return main_dock.planning_panel
