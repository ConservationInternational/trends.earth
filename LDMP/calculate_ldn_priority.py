"""Priority-layer configuration and pixel selection for LDN Planning."""

import copy
import json
import logging
import math
import typing
from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt import QtCore, QtWidgets
from te_schemas.jobs import JobStatus
from te_schemas.results import RasterResults

from .calculate import DlgCalculateBase
from .calculate_ldn_planning import (
    _add_region_buttons,
    _add_task_name,
    _build_splitter_with_ok_cancel,
    _make_group,
)
from .jobs.manager import job_manager

CLASSES = ("avoid", "reduce", "reverse")
logger = logging.getLogger(__name__)


def _vector_footprint_coverage(aoi, result):
    uri = result.uri
    if uri is None or uri.uri is None:
        return None
    layer = QgsVectorLayer(str(uri.uri), "planning input", "ogr")
    if not layer.isValid() or not layer.crs().isValid() or layer.extent().isEmpty():
        return None
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    transform = QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance())
    try:
        extent = transform.transformBoundingBox(layer.extent())
    except QgsCsException:
        logger.exception("Could not transform planning input extent: %s", uri.uri)
        return None
    from .data_io import _extent_as_geom

    geometry = _extent_as_geom(
        (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
    )
    return aoi.calc_frac_overlap(geometry) if geometry is not None else None


def _current_aoi_checksum():
    from .areaofinterest import try_prepare_area_of_interest

    aoi = try_prepare_area_of_interest(use_cache=False)
    if aoi is None:
        return None
    from te_algorithms.gdal.land_deg.ldn_planning_inputs import area_checksum

    return area_checksum(aoi.get_geojson())


def planning_raster_jobs(result_name, aoi=None, min_aoi_coverage=0.99):
    """Return available planning raster jobs, optionally only those covering ``aoi``.

    Coverage uses the same raster-footprint check as other dataset dropdowns.
    """
    from .data_io import _cached_extent_overlaps_aoi, _dataset_footprint_coverage

    jobs = []
    for job in job_manager.relevant_jobs:
        if job.status not in (JobStatus.DOWNLOADED, JobStatus.GENERATED_LOCALLY):
            continue
        if aoi is not None and _cached_extent_overlaps_aoi(job, aoi) is False:
            continue
        if not job_manager.ensure_results_loaded(job):
            continue
        result = job.get_first_result_by_type(RasterResults)
        if result is None or result.name != result_name:
            continue
        if aoi is not None:
            coverage = _dataset_footprint_coverage(aoi, result, job)
            if coverage is None or coverage < min_aoi_coverage:
                continue
        jobs.append(job)
    return jobs


def job_raster_path(job):
    job_manager.ensure_results_loaded(job)
    result = job.get_first_result_by_type(RasterResults)
    if result is None or result.uri is None or result.uri.uri is None:
        raise ValueError("The selected job has no readable raster result.")
    path = Path(result.uri.uri)
    if not path.is_file():
        raise ValueError(f"Raster file is missing: {path}")
    return str(path), result


def priority_coverage_path(result):
    """Return the coverage raster that marks excluded priority locations."""
    from te_schemas.results import DataType

    rasters = getattr(result, "rasters", None) or {}
    raster = rasters.get(DataType.BYTE.value)
    uri = getattr(getattr(raster, "uri", None), "uri", None)
    if uri is None or not Path(uri).is_file():
        raise ValueError(
            "The priority coverage raster is missing. Recreate the "
            "priority layers before creating a priority selection."
        )
    return str(uri)


class DlgPriorityCriterion(QtWidgets.QDialog):
    def __init__(self, parent=None, criterion=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Priority criterion"))
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.fields = {}
        for key, label in (
            ("name", self.tr("Name")),
            ("path", self.tr("Raster or polygon file")),
            ("field", self.tr("Polygon numeric field (leave empty for raster)")),
            ("source", self.tr("Source / attribution (optional)")),
            ("date", self.tr("Dataset date (optional)")),
            ("units", self.tr("Units (optional)")),
            ("license", self.tr("License / usage rights (optional)")),
        ):
            widget = QtWidgets.QLineEdit()
            self.fields[key] = widget
            form.addRow(label, widget)
        browse = QtWidgets.QPushButton(self.tr("Browse..."))
        browse.clicked.connect(self._browse)
        form.addRow("", browse)
        self.band = QtWidgets.QSpinBox()
        self.band.setRange(1, 10000)
        form.addRow(self.tr("Raster band"), self.band)
        self.arr_class = QtWidgets.QComboBox()
        for key, label in (
            ("avoid", self.tr("Avoid")),
            ("reduce", self.tr("Reduce")),
            ("reverse", self.tr("Reverse")),
        ):
            self.arr_class.addItem(label, key)
        form.addRow(self.tr("Eligible ARR class"), self.arr_class)
        self.weight = QtWidgets.QDoubleSpinBox()
        self.weight.setRange(0, 1e6)
        self.weight.setDecimals(6)
        self.weight.setValue(1)
        form.addRow(self.tr("Relative importance within this class"), self.weight)
        self.direction = QtWidgets.QComboBox()
        self.direction.addItem(self.tr("Higher preferred"), "higher")
        self.direction.addItem(self.tr("Lower preferred"), "lower")
        form.addRow(self.tr("Direction"), self.direction)
        self.minimum = QtWidgets.QDoubleSpinBox()
        self.maximum = QtWidgets.QDoubleSpinBox()
        for widget in (self.minimum, self.maximum):
            widget.setRange(-1e12, 1e12)
            widget.setDecimals(6)
        self.maximum.setValue(1)
        form.addRow(self.tr("Normalization minimum"), self.minimum)
        form.addRow(self.tr("Normalization maximum"), self.maximum)
        self.categories = QtWidgets.QLineEdit()
        self.categories.setPlaceholderText('{"1": 0.2, "2": 0.8}')
        form.addRow(
            self.tr("Category scores (JSON; empty for continuous)"), self.categories
        )
        self.excluded = QtWidgets.QLineEdit()
        self.excluded.setPlaceholderText("3, 7")
        form.addRow(
            self.tr("Excluded category codes (comma-separated, optional)"),
            self.excluded,
        )
        self.exclude_all = QtWidgets.QCheckBox(
            self.tr("Apply exclusions to all responses (Avoid, Reduce, Reverse)")
        )
        form.addRow("", self.exclude_all)
        self.resampling = QtWidgets.QComboBox()
        self.resampling.addItems(["bilinear", "nearest", "average"])
        form.addRow(self.tr("Continuous resampling"), self.resampling)
        layout.addLayout(form)
        note = QtWidgets.QLabel(
            self.tr(
                "Scores are relative preferences, not success probabilities. Values outside "
                "the normalization range are clamped. Category scores must be in [0,1]; "
                "categories without a custom score default to zero. Missing required "
                "data remain unscored. Excluded categories receive priority zero and are "
                "never selected. No datasets or custom value judgments are supplied "
                "by default."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if criterion:
            for key, widget in self.fields.items():
                widget.setText(str(criterion.get(key, "")))
            self.band.setValue(criterion.get("band_index", 1))
            self.arr_class.setCurrentIndex(CLASSES.index(criterion["arr_class"]))
            self.weight.setValue(criterion["weight"])
            self.direction.setCurrentIndex(
                self.direction.findData(criterion.get("direction", "higher"))
            )
            self.minimum.setValue(criterion.get("minimum", 0))
            self.maximum.setValue(criterion.get("maximum", 1))
            if criterion.get("categories"):
                self.categories.setText(json.dumps(criterion["categories"]))
            self.excluded.setText(
                ", ".join(
                    str(code) for code in criterion.get("excluded_categories", [])
                )
            )
            self.exclude_all.setChecked(criterion.get("exclude_scope") == "all")
            self.resampling.setCurrentText(criterion.get("resampling", "bilinear"))
        self.criterion = None

    def _browse(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Criterion dataset"),
            "",
            self.tr("Spatial files (*.tif *.tiff *.vrt *.gpkg *.geojson *.shp)"),
        )
        if path:
            self.fields["path"].setText(path)

    def _accept(self):
        try:
            criterion = {
                key: widget.text().strip() for key, widget in self.fields.items()
            }
            for key in ("name", "path"):
                if not criterion[key]:
                    raise ValueError(self.tr("Name and file are required."))
            # Metadata is optional; record missing entries explicitly.
            for key in ("source", "date", "units", "license"):
                criterion[key] = criterion[key] or "Not specified"
            if not Path(criterion["path"]).is_file():
                raise ValueError(self.tr("The criterion file does not exist."))
            criterion.update(
                arr_class=self.arr_class.currentData(),
                band_index=self.band.value(),
                weight=self.weight.value(),
                direction=self.direction.currentData(),
                resampling=self.resampling.currentText(),
                minimum=self.minimum.value(),
                maximum=self.maximum.value(),
            )
            excluded = [
                code.strip() for code in self.excluded.text().split(",") if code.strip()
            ]
            for code in excluded:
                if not math.isfinite(float(code)):
                    raise ValueError(self.tr("Excluded codes must be finite numbers."))
            if excluded:
                criterion["excluded_categories"] = excluded
                criterion["exclude_scope"] = (
                    "all" if self.exclude_all.isChecked() else "class"
                )
            if self.categories.text().strip() or excluded:
                categories = json.loads(self.categories.text().strip() or "{}")
                if not isinstance(categories, dict) or (
                    not categories and not excluded
                ):
                    raise ValueError(
                        self.tr("Category scores must be a non-empty JSON object.")
                    )
                for key, value in categories.items():
                    if not math.isfinite(float(key)) or not math.isfinite(float(value)):
                        raise ValueError(
                            self.tr("Category values and scores must be finite.")
                        )
                    if not 0 <= float(value) <= 1:
                        raise ValueError(
                            self.tr("Category scores must be between 0 and 1.")
                        )
                criterion["categories"] = categories
                criterion["resampling"] = "nearest"
            elif criterion["minimum"] >= criterion["maximum"]:
                raise ValueError(self.tr("Normalization maximum must exceed minimum."))
        except (ValueError, TypeError) as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Invalid criterion"), str(exc))
            return
        self.criterion = criterion
        self.accept()


class DlgCalculateLDNPlanningPriority(DlgCalculateBase):
    LOCAL_SCRIPT_NAME = "ldn-planning-priority"
    DRAFT_NAME = "priority"
    CLASS_LABELS: typing.ClassVar[dict[str, str]] = {
        "avoid": "Avoid",
        "reduce": "Reduce",
        "reverse": "Reverse",
    }

    def __init__(self, iface, script, parent=None, draft_name=None):
        super().__init__(iface, script, parent)
        if draft_name is not None:
            self.DRAFT_NAME = draft_name
        # Each entry is either
        #   {"kind": "managed", "job_id": ..., "profile": {...}, "arr_class": ...,
        #    "weight": ..., "enabled": ...}
        # or the advanced escape hatch
        #   {"kind": "file", "criterion": {...}, "enabled": ...}
        self.entries: list[dict] = []
        layout = QtWidgets.QVBoxLayout()
        self.region_la, self.region_button = _add_region_buttons(layout)
        header = QtWidgets.QHBoxLayout()
        header.addStretch()
        self.help_button = QtWidgets.QPushButton(self.tr("Show help"))
        self.help_button.clicked.connect(self.splitter_toggled)
        header.addWidget(self.help_button)
        settings_menu = QtWidgets.QMenu(self)
        settings_menu.addAction(
            self.tr("Advanced: add from file..."),
            lambda: self._add(self._current_class()),
        )
        settings_menu.addAction(self.tr("Import settings..."), self._load_settings)
        settings_menu.addAction(self.tr("Export settings..."), self._save_settings)
        settings_button = QtWidgets.QPushButton(self.tr("Settings"))
        settings_button.setMenu(settings_menu)
        header.addWidget(settings_button)
        layout.addLayout(header)

        self.tabs = QtWidgets.QTabWidget()

        self.criteria_lists = {}
        self.criteria_scroll_areas = {}
        self.criteria_contents = {}
        self._criterion_controls = {}
        self.class_add_buttons = {}
        self.class_status_labels = {}
        class_descriptions = {
            "avoid": self.tr("Protect non-degraded land."),
            "reduce": self.tr("Manage at-risk non-degraded land."),
            "reverse": self.tr("Restore degraded land."),
        }
        for arr_class in CLASSES:
            page = QtWidgets.QWidget()
            class_layout = QtWidgets.QVBoxLayout(page)
            description = QtWidgets.QLabel(class_descriptions[arr_class])
            description.setWordWrap(True)
            class_layout.addWidget(description)
            status = QtWidgets.QLabel()
            status.setWordWrap(True)
            self.class_status_labels[arr_class] = status
            class_layout.addWidget(status)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            cards_widget = QtWidgets.QWidget()
            cards_layout = QtWidgets.QVBoxLayout(cards_widget)
            cards_layout.setSizeConstraint(
                QtWidgets.QLayout.SizeConstraint.SetMinimumSize
            )
            cards_layout.setContentsMargins(2, 2, 2, 2)
            cards_layout.setSpacing(6)
            scroll.setWidget(cards_widget)
            self.criteria_lists[arr_class] = cards_layout
            self.criteria_scroll_areas[arr_class] = scroll
            self.criteria_contents[arr_class] = cards_widget
            class_layout.addWidget(scroll, 1)

            row = QtWidgets.QHBoxLayout()
            add_menu = QtWidgets.QMenu(self)
            add_menu.addAction(
                self.tr("Use existing dataset..."),
                lambda checked=False, key=arr_class: self._choose_existing_dataset(key),
            )
            add_menu.addAction(
                self.tr("Import custom dataset..."),
                lambda checked=False, key=arr_class: self._import_input(key),
            )
            add_button = QtWidgets.QPushButton(self.tr("Add criterion..."))
            add_button.setMenu(add_menu)
            self.class_add_buttons[arr_class] = add_button
            row.addWidget(add_button)
            equal_button = QtWidgets.QPushButton(self.tr("Set equal importance"))
            equal_button.clicked.connect(
                lambda checked=False, key=arr_class: self._set_equal_importance(key)
            )
            row.addWidget(equal_button)
            class_layout.addLayout(row)
            self.tabs.addTab(page, self.tr(self.CLASS_LABELS[arr_class]))
        layout.addWidget(self.tabs, 1)

        output_row = QtWidgets.QHBoxLayout()
        output_row.addWidget(QtWidgets.QLabel(self.tr("Task name")))
        self.execution_name_le = QtWidgets.QLineEdit(
            self.tr("LDN Planning - Priority layers")
        )
        output_row.addWidget(self.execution_name_le, 1)
        layout.addLayout(output_row)
        self.summary_label = QtWidgets.QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setAccessibleName(self.tr("Ranking configuration status"))
        layout.addWidget(self.summary_label)
        self.dataset_aoi_warning = QtWidgets.QLabel()
        self.dataset_aoi_warning.setWordWrap(True)
        self.dataset_aoi_warning.hide()
        layout.addWidget(self.dataset_aoi_warning)
        left = QtWidgets.QWidget()
        left.setLayout(layout)
        self.splitter, self.button_box = _build_splitter_with_ok_cancel(
            self,
            left,
            self.tr(
                "<h3>Create priority layers</h3>"
                "<p>Use the Avoid, Reduce, and Reverse tabs to configure a "
                "ranking for each response. Add criteria and choose their "
                "inputs and scoring priorities.</p>"
                "<p>Set each criterion's relative importance. Importance "
                "shares are normalized within the selected response, so only "
                "the ratios affect its ranking. Use <b>Set equal importance</b> "
                "to give active criteria equal shares.</p>"
                "<p>Enter a task name. The status line shows "
                "which responses have criteria. Select <b>Create priority "
                "scores</b> to run the rankings.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/training/ldnplanning.html'>"
                "LDN planning tutorial</a></p>"
            ),
        )
        self._finish_initialization()
        self.button_box.button(QtWidgets.QDialogButtonBox.Ok).setText(
            self.tr("Create priority scores")
        )
        self.setWindowTitle(self.tr("Create priority layers"))
        self.resize(900, 650)
        self.splitter_toggled()
        self.changed_region.connect(self._update_source_area_warning)
        self._refresh()
        self._restore_draft()

    def showEvent(self, event):
        super().showEvent(event)
        settings = getattr(self, "preselect_priority_settings", None)
        if settings is not None:
            self.preselect_priority_settings = None
            if "entries" not in settings:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Settings unavailable"),
                    self.tr(
                        "The saved priority has no editable criteria settings. "
                        "Inspect the current priority settings before running."
                    ),
                )
            else:
                self.entries = copy.deepcopy(settings["entries"])
                self._refresh()
        if getattr(self, "setup_inputs", None):
            self.region_button.hide()
            self.region_la.hide()
        self._update_source_area_warning()

    def closeEvent(self, event):
        self._store_draft()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Draft persistence
    # ------------------------------------------------------------------

    def _store_draft(self):
        from . import ldn_planning_assets

        try:
            ldn_planning_assets.save_draft(self.DRAFT_NAME, self._settings())
        except (OSError, ValueError, TypeError):
            pass

    def _restore_draft(self):
        from . import ldn_planning_assets

        try:
            draft = ldn_planning_assets.load_draft(self.DRAFT_NAME)
        except (OSError, ValueError, TypeError):
            draft = None
        if not draft:
            return
        self.entries = draft.get("entries", [])
        self._refresh()

    # ------------------------------------------------------------------
    # Criteria table
    # ------------------------------------------------------------------

    def _entry_details(self, entry) -> tuple[str, str, str, str]:
        from . import ldn_planning_assets

        if entry["kind"] == "managed":
            job = self._find_input_job(entry["job_id"])
            input_name = (
                ldn_planning_assets.input_display_name(job)
                if job is not None
                else self.tr("Missing input %s — relink or re-import") % entry["job_id"]
            )
            profile = entry["profile"]
            profile_name = profile.get("name", "?")
            if job is not None:
                try:
                    path = ldn_planning_assets.input_path(job)
                except (OSError, ValueError) as exc:
                    path = self.tr("Unavailable: %s") % exc
            else:
                path = ""
            settings = profile
            provenance = job.params.get("provenance") or {} if job is not None else {}
            if not isinstance(provenance, dict):
                provenance = {}
        else:
            criterion = entry["criterion"]
            input_name = self.tr("Direct file")
            profile_name = criterion.get("name", "?")
            path = criterion.get("path", "")
            settings = criterion
            provenance = criterion

        if settings.get("field"):
            band_or_field = self.tr("Field: %s") % settings["field"]
        elif settings.get("source_band_name"):
            band_or_field = settings["source_band_name"]
        else:
            band_or_field = self.tr("Band %s") % settings.get("band_index", 1)
        excluded = settings.get("excluded_categories") or []
        if settings.get("categories") or excluded:
            parts = [
                self.tr("%d custom scores; other categories default to 0")
                % len(settings.get("categories") or {})
            ]
            if excluded:
                parts.append(
                    (
                        self.tr("%d excluded (all responses)")
                        if settings.get("exclude_scope") == "all"
                        else self.tr("%d excluded")
                    )
                    % len(excluded)
                )
            scoring = "; ".join(parts)
        else:
            direction = settings.get("direction", "higher")
            if direction == "lower":
                preference = self.tr("lower values preferred")
            else:
                preference = self.tr("higher values preferred")
            minimum = settings.get("minimum", 0)
            maximum = settings.get("maximum", 1)
            scoring = self.tr("%s; range %s to %s, values outside are clamped") % (
                preference,
                minimum,
                maximum,
            )
        summary = f"{band_or_field}; {scoring}"
        details = "\n".join(
            (
                self.tr("Input: %s") % input_name,
                self.tr("Priority: %s") % profile_name,
                self.tr("Source: %s") % (path or self.tr("Unavailable")),
                self.tr("ARR class: %s") % self._entry_class(entry).title(),
                self.tr("Relative importance: %s") % self._entry_weight(entry),
                self.tr("Scoring: %s") % summary,
                self.tr("Source / attribution: %s")
                % provenance.get("source", self.tr("Not specified")),
                self.tr("Dataset date: %s")
                % provenance.get("date", self.tr("Not specified")),
                self.tr("Units: %s")
                % provenance.get("units", self.tr("Not specified")),
                self.tr("License / usage rights: %s")
                % provenance.get("license", self.tr("Not specified")),
            )
        )
        return input_name, profile_name, summary, details

    def _find_input_job(self, job_id: str):
        for job in job_manager.relevant_jobs:
            if str(job.id) == str(job_id):
                return job
        return None

    def _refresh(self):
        current_tab = self.tabs.currentIndex()
        scroll_positions = {
            key: scroll.verticalScrollBar().value()
            for key, scroll in self.criteria_scroll_areas.items()
        }
        for cards_layout in self.criteria_lists.values():
            while cards_layout.count():
                item = cards_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().hide()
                    item.widget().deleteLater()
        for content in self.criteria_contents.values():
            content.setMinimumHeight(0)
        self._criterion_controls.clear()

        for index, entry in enumerate(self.entries):
            arr_class = self._entry_class(entry)
            cards_layout = self.criteria_lists[arr_class]
            card = QtWidgets.QFrame()
            card.setFrameShape(QtWidgets.QFrame.StyledPanel)
            card_layout = QtWidgets.QVBoxLayout(card)
            card_layout.setSizeConstraint(
                QtWidgets.QLayout.SizeConstraint.SetMinimumSize
            )
            card_layout.setContentsMargins(8, 6, 8, 6)
            heading = QtWidgets.QHBoxLayout()
            enabled = QtWidgets.QCheckBox()
            enabled.setChecked(entry.get("enabled", True))
            heading.addWidget(enabled)
            input_name, profile_name, summary, details = self._entry_details(entry)
            title = QtWidgets.QLabel(profile_name)
            font = title.font()
            font.setBold(True)
            title.setFont(font)
            title.setWordWrap(True)
            title.setMinimumWidth(0)
            title.setSizePolicy(
                QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred
            )
            heading.addWidget(title, 1)
            actions = QtWidgets.QToolButton()
            actions.setText(self.tr("Actions"))
            actions.setPopupMode(QtWidgets.QToolButton.InstantPopup)
            menu = QtWidgets.QMenu(actions)
            menu.addAction(
                self.tr("Edit priority...")
                if entry["kind"] == "managed"
                else self.tr("Edit scoring..."),
                lambda checked=False, i=index: self._edit_entry(i),
            )
            move_menu = menu.addMenu(self.tr("Move to..."))
            for other_class in CLASSES:
                if other_class == arr_class:
                    continue
                move_menu.addAction(
                    self.tr(self.CLASS_LABELS[other_class]),
                    lambda checked=False, i=index, key=other_class: self._move_entry(
                        i, key
                    ),
                )
            menu.addAction(
                self.tr("Remove"),
                lambda checked=False, i=index: self._remove_entry(i),
            )
            actions.setMenu(menu)
            heading.addWidget(actions)
            card_layout.addLayout(heading)

            criterion_label = QtWidgets.QLabel(f"{input_name} — {summary}")
            criterion_label.setWordWrap(True)
            criterion_label.setToolTip(details)
            card_layout.addWidget(criterion_label)

            importance_row = QtWidgets.QHBoxLayout()
            importance_label = QtWidgets.QLabel(self.tr("Relative importance"))
            importance_row.addWidget(importance_label)
            weight = QtWidgets.QDoubleSpinBox()
            weight.setRange(0, 1e6)
            weight.setDecimals(3)
            weight.setValue(self._entry_weight(entry))
            weight.setMinimumWidth(100)
            weight.setToolTip(
                self.tr("Only weight ratios within this ARR class affect its score.")
            )
            importance_row.addWidget(weight)
            share = QtWidgets.QLabel()
            share.setWordWrap(True)
            importance_row.addWidget(share, 1)
            card_layout.addLayout(importance_row)
            cards_layout.addWidget(card)

            enabled.setAccessibleName(
                self.tr("Use %s in %s ranking")
                % (input_name, self.CLASS_LABELS[arr_class])
            )
            weight.setAccessibleName(self.tr("Relative importance for %s") % input_name)
            enabled.toggled.connect(
                lambda checked, i=index: self._entry_changed(i, enabled=checked)
            )
            weight.valueChanged.connect(
                lambda value, i=index: self._entry_changed(i, weight=value)
            )
            self._criterion_controls[index] = {
                "enabled": enabled,
                "weight": weight,
                "share": share,
            }

        for arr_class, cards_layout in self.criteria_lists.items():
            if not any(self._entry_class(entry) == arr_class for entry in self.entries):
                empty_state = QtWidgets.QLabel(
                    self.tr(
                        "No criteria for this class. Add a criterion below to rank "
                        "locations for this response."
                    )
                )
                empty_state.setWordWrap(True)
                empty_state.setAlignment(QtCore.Qt.AlignCenter)
                empty_state.setMinimumHeight(72)
                cards_layout.addWidget(empty_state)
            cards_layout.addStretch()

        for arr_class, cards_layout in self.criteria_lists.items():
            cards_layout.activate()
            content = self.criteria_contents[arr_class]
            content.adjustSize()
            content.setMinimumHeight(cards_layout.sizeHint().height())

        self.tabs.setCurrentIndex(current_tab)
        for key, value in scroll_positions.items():
            self.criteria_scroll_areas[key].verticalScrollBar().setValue(value)
        self._update_weight_shares()

    def _current_class(self):
        index = self.tabs.currentIndex()
        if 0 <= index < len(CLASSES):
            return CLASSES[index]
        return "avoid"

    def _update_source_area_warning(self, *_):
        source_checksums = [
            entry.get("source_aoi_checksum")
            for entry in self.entries
            if entry.get("kind") == "managed" and entry.get("source_aoi_checksum")
        ]
        if not source_checksums:
            self.dataset_aoi_warning.hide()
            return
        current_checksum = _current_aoi_checksum()
        if any(checksum != current_checksum for checksum in source_checksums):
            self.dataset_aoi_warning.setText(
                self.tr(
                    "The area of interest changed since one or more datasets were "
                    "selected. Criteria have been retained; reselect compatible "
                    "datasets or remove outdated criteria before creating scores."
                )
            )
            self.dataset_aoi_warning.show()
        else:
            self.dataset_aoi_warning.hide()

    def _focus_validation_issue(self, error):
        message = str(error).casefold()
        arr_class = next((key for key in CLASSES if key in message), None)
        if arr_class is None:
            arr_class = next(
                (
                    self._entry_class(entry)
                    for entry in self.entries
                    if entry.get("enabled", True)
                ),
                "avoid",
            )
        self.tabs.setCurrentIndex(CLASSES.index(arr_class))
        index = next(
            (
                index
                for index, entry in enumerate(self.entries)
                if self._entry_class(entry) == arr_class
            ),
            None,
        )
        if index is None:
            self.class_add_buttons[arr_class].setFocus()
        else:
            self._criterion_controls[index]["enabled"].setFocus()

    def splitter_toggled(self):
        super().splitter_toggled()
        self.help_button.setText(
            self.tr("Hide help")
            if not self.splitter_collapsed
            else self.tr("Show help")
        )

    def _update_class_status(self):
        summaries = []
        for arr_class in CLASSES:
            class_entries = [
                entry for entry in self.entries if self._entry_class(entry) == arr_class
            ]
            active = [entry for entry in class_entries if entry.get("enabled", True)]
            positive = [
                entry
                for entry in active
                if self._entry_weight(entry) > 0
                and not self._entry_excludes_only(entry)
            ]
            if not class_entries:
                # The empty list already explains how to add a criterion.
                text = ""
                summaries.append(
                    self.tr("%s: not ranked") % self.tr(self.CLASS_LABELS[arr_class])
                )
            elif not active:
                text = self.tr("No criteria used. Check one to rank this response.")
                summaries.append(
                    self.tr("%s: not ranked") % self.tr(self.CLASS_LABELS[arr_class])
                )
            elif not positive and all(
                self._entry_excludes_only(entry) for entry in active
            ):
                text = self.tr(
                    "Only exclusions defined. Add a scored criterion to rank the "
                    "remaining locations."
                )
                summaries.append(
                    self.tr("%s: exclusions only")
                    % self.tr(self.CLASS_LABELS[arr_class])
                )
            elif not positive:
                text = self.tr(
                    "No positive importance. Increase at least one used criterion "
                    "above zero."
                )
                summaries.append(
                    self.tr("%s: no positive importance")
                    % self.tr(self.CLASS_LABELS[arr_class])
                )
            else:
                text = self.tr(
                    "%d criteria used. Locations missing any positive-importance "
                    "criterion remain unscored."
                ) % len(active)
                summaries.append(
                    self.tr("%s: %d used")
                    % (self.tr(self.CLASS_LABELS[arr_class]), len(active))
                )
            self.class_status_labels[arr_class].setText(text)
            self.class_status_labels[arr_class].setVisible(bool(text))
        self.summary_label.setText("  |  ".join(summaries))

    def _entry_class(self, entry) -> str:
        if entry["kind"] == "managed":
            return entry.get("arr_class", "avoid")
        return entry["criterion"].get("arr_class", "avoid")

    def _entry_weight(self, entry) -> float:
        if entry["kind"] == "managed":
            return float(entry.get("weight", 1))
        return float(entry["criterion"].get("weight", 1))

    def _entry_changed(self, index, enabled=None, arr_class=None, weight=None):
        entry = self.entries[index]
        if enabled is not None:
            entry["enabled"] = enabled
        if arr_class is not None:
            if entry["kind"] == "managed":
                entry["arr_class"] = arr_class
            else:
                entry["criterion"]["arr_class"] = arr_class
        if weight is not None:
            if entry["kind"] == "managed":
                entry["weight"] = weight
            else:
                entry["criterion"]["weight"] = weight
        if enabled is not None:
            self._criterion_controls[index]["weight"].setEnabled(enabled)
        self._update_weight_shares()

    @staticmethod
    def _entry_excludes_only(entry) -> bool:
        settings = (
            entry["profile"] if entry["kind"] == "managed" else entry["criterion"]
        )
        return bool(settings.get("excluded_categories")) and not settings.get(
            "categories"
        )

    def _update_weight_shares(self):
        totals: dict[str, float] = {}
        positive_counts: dict[str, int] = {}
        for entry in self.entries:
            if (
                entry.get("enabled", True)
                and self._entry_weight(entry) > 0
                and not self._entry_excludes_only(entry)
            ):
                arr_class = self._entry_class(entry)
                totals[arr_class] = totals.get(arr_class, 0.0) + self._entry_weight(
                    entry
                )
                positive_counts[arr_class] = positive_counts.get(arr_class, 0) + 1
        for index, controls in self._criterion_controls.items():
            entry = self.entries[index]
            arr_class = self._entry_class(entry)
            enabled = entry.get("enabled", True)
            weight = self._entry_weight(entry)
            if not enabled:
                text = self.tr("Not used")
            elif self._entry_excludes_only(entry):
                text = self.tr("Exclusions only; no score contribution")
            elif weight <= 0:
                text = self.tr("No score contribution")
            elif positive_counts.get(arr_class) == 1:
                text = self.tr("100% of this class score")
            else:
                total = totals.get(arr_class, 0.0)
                text = self.tr("%d%% of this class score") % round(100 * weight / total)
            controls["share"].setText(text)
            controls["weight"].setEnabled(enabled)
        self._update_class_status()

    def _set_equal_importance(self, arr_class):
        for entry in self.entries:
            if self._entry_class(entry) == arr_class and entry.get("enabled", True):
                if entry["kind"] == "managed":
                    entry["weight"] = 1.0
                else:
                    entry["criterion"]["weight"] = 1.0
        self._refresh()

    # ------------------------------------------------------------------
    # Adding and removing criteria
    # ------------------------------------------------------------------

    def _import_input(self, arr_class="avoid"):
        from .ldn_planning_assets import DlgImportPlanningInput

        dialog = DlgImportPlanningInput(self)
        if dialog.exec() == QtWidgets.QDialog.Accepted and dialog.job is not None:
            self._offer_add_imported_dataset_to_map(dialog.job)
            self._configure_entry_for_job(dialog.job, arr_class)

    def _choose_existing_dataset(self, arr_class="avoid"):
        from .areaofinterest import try_prepare_area_of_interest
        from .data_io import (
            _dataset_footprint_coverage,
            _get_usable_bands,
        )
        from .ldn_planning_assets import input_display_name

        aoi = try_prepare_area_of_interest(use_cache=False)
        if aoi is None:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("No area selected"),
                self.tr("Select an area of interest before choosing a dataset."),
            )
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self.tr("Use an existing dataset"))
        layout = QtWidgets.QVBoxLayout(dialog)
        tree = QtWidgets.QTreeWidget()
        tree.setHeaderLabels([self.tr("Dataset"), self.tr("Band / year")])
        tree.setMinimumWidth(680)
        layout.addWidget(tree)
        sources = []

        def add_group(title):
            group = QtWidgets.QTreeWidgetItem([title])
            tree.addTopLevelItem(group)
            group.setExpanded(True)
            return group

        land_cover_group = add_group(self.tr("Land cover"))
        for band in _get_usable_bands(band_name="any", aoi=aoi):
            band_name = band.band_info.name.casefold()
            if not band_name.startswith("land cover") or any(
                excluded in band_name for excluded in ("transition", "degradation")
            ):
                continue
            metadata = band.band_info.metadata or {}
            nesting = metadata.get("nesting")
            if not nesting:
                continue
            year = metadata.get("year")
            item = QtWidgets.QTreeWidgetItem(
                [
                    band.job.task_name or str(band.job.id),
                    f"{band.band_info.name} ({year})" if year else band.band_info.name,
                ]
            )
            land_cover_group.addChild(item)
            sources.append(("band", band))
            item.setData(0, QtCore.Qt.UserRole, len(sources) - 1)

        imported_group = add_group(self.tr("Previously imported prioritization inputs"))
        from te_schemas.results import RasterResults, VectorResults

        for job in job_manager.get_planning_input_jobs():
            if not job_manager.ensure_results_loaded(job):
                continue
            result = job.get_first_result_by_type(RasterResults)
            if result is not None:
                coverage = _dataset_footprint_coverage(aoi, result, job)
            else:
                vector_result = job.get_first_result_by_type(VectorResults)
                if vector_result is None:
                    continue
                coverage = _vector_footprint_coverage(aoi, vector_result)
            if coverage is None:
                logger.warning(
                    "Cannot determine AOI coverage for planning input %s", job.id
                )
                continue
            if coverage < 0.99:
                continue
            item = QtWidgets.QTreeWidgetItem(
                [input_display_name(job), self.tr("Raster or vector")]
            )
            imported_group.addChild(item)
            sources.append(("job", job))
            item.setData(0, QtCore.Qt.UserRole, len(sources) - 1)

        if not sources:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("No compatible datasets"),
                self.tr(
                    "No compatible land-cover or imported prioritization datasets "
                    "cover at least 99% of this area."
                ),
            )
            return

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText(self.tr("Choose dataset"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        first_item = land_cover_group.child(0)
        if first_item is None:
            first_item = imported_group.child(0)
        tree.setCurrentItem(first_item)
        tree.itemDoubleClicked.connect(lambda *_: dialog.accept())
        dialog.resize(780, 420)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        item = tree.currentItem()
        source_index = item.data(0, QtCore.Qt.UserRole) if item else None
        if source_index is None:
            return
        source_type, source = sources[int(source_index)]
        if source_type == "band":
            self._configure_entry_for_job(source.job, arr_class, source_band=source)
        else:
            self._configure_entry_for_job(source, arr_class)

    def _offer_add_imported_dataset_to_map(self, job):
        if (
            QtWidgets.QMessageBox.question(
                self,
                self.tr("Add imported dataset to map"),
                self.tr("Would you like to add this dataset to the map now?"),
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        from qgis.core import QgsProject, QgsRasterLayer
        from te_schemas.results import RasterResults, VectorResults

        job_manager.ensure_results_loaded(job)
        raster_result = job.get_first_result_by_type(RasterResults)
        if raster_result is not None and raster_result.uri is not None:
            layer = QgsRasterLayer(str(raster_result.uri.uri), job.task_name, "gdal")
            if not layer.isValid():
                QtWidgets.QMessageBox.critical(
                    self,
                    self.tr("Cannot add dataset to map"),
                    self.tr("The imported raster could not be opened in QGIS."),
                )
                return
            layer.setCustomProperty("job_id", str(job.id))
            QgsProject.instance().addMapLayer(layer)
            return
        vector_result = job.get_first_result_by_type(VectorResults)
        if vector_result is not None and vector_result.uri is not None:
            from . import layers

            layer = layers.add_vector_layer(
                str(vector_result.uri.uri), vector_result.name
            )
            if layer is not None:
                layer.setCustomProperty("job_id", str(job.id))
                return
        QtWidgets.QMessageBox.critical(
            self,
            self.tr("Cannot add dataset to map"),
            self.tr("The imported dataset has no readable raster or vector result."),
        )

    def _configure_entry_for_job(self, job, arr_class="avoid", source_band=None):
        from .ldn_planning_assets import (
            DlgScoringProfile,
            input_params,
            scoring_profiles,
        )

        try:
            input_params(job)
            profiles = scoring_profiles(job)
        except ValueError as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot use input"), str(exc))
            return
        if source_band is not None:
            profiles = [
                profile
                for profile in profiles
                if int(profile.get("band_index", 1)) == source_band.band_index
            ]
        profile = None
        if profiles:
            names = [p["name"] for p in profiles]
            labels = [
                f"{name} ({index + 1})" if names.count(name) > 1 else name
                for index, name in enumerate(names)
            ] + [self.tr("New priority...")]
            label, ok = QtWidgets.QInputDialog.getItem(
                self,
                self.tr("Priority"),
                self.tr("Use priority"),
                labels,
                0,
                False,
            )
            if not ok:
                return
            if label != self.tr("New priority..."):
                profile = profiles[labels.index(label)]
        if profile is None:
            try:
                dialog = DlgScoringProfile(job, self, source_band=source_band)
            except (OSError, ValueError) as exc:
                QtWidgets.QMessageBox.critical(
                    self, self.tr("Cannot use input"), str(exc)
                )
                return
            if dialog.exec() != QtWidgets.QDialog.Accepted or dialog.profile is None:
                return
            profile = dialog.profile
        duplicate = any(
            entry["kind"] == "managed"
            and entry.get("enabled", True)
            and str(entry.get("job_id")) == str(job.id)
            and entry.get("arr_class", "avoid") == arr_class
            and entry.get("profile") == profile
            for entry in self.entries
        )
        if duplicate and (
            QtWidgets.QMessageBox.question(
                self,
                self.tr("Criterion already used"),
                self.tr(
                    "This input and scoring rule are already active in %s. "
                    "Adding it again gives that preference extra importance. "
                    "Add another copy anyway?"
                )
                % arr_class.title(),
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        self.entries.append(
            {
                "kind": "managed",
                "job_id": str(job.id),
                "profile": profile,
                "arr_class": arr_class,
                "weight": 1.0,
                "enabled": True,
                "source_aoi_checksum": _current_aoi_checksum(),
            }
        )
        self._refresh()

    def _add(self, arr_class=None):
        dialog = DlgPriorityCriterion(self)
        if arr_class is not None:
            dialog.arr_class.setCurrentIndex(CLASSES.index(arr_class))
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.entries.append(
                {"kind": "file", "criterion": dialog.criterion, "enabled": True}
            )
            self._refresh()

    def _remove_entry(self, index):
        del self.entries[index]
        self._refresh()

    def _move_entry(self, index, arr_class):
        entry = self.entries[index]
        if entry["kind"] == "managed":
            entry["arr_class"] = arr_class
        else:
            entry["criterion"]["arr_class"] = arr_class
        self._refresh()

    def _edit_entry(self, index):
        entry = self.entries[index]
        if entry["kind"] == "managed":
            from .ldn_planning_assets import DlgScoringProfile

            job = self._find_input_job(entry["job_id"])
            if job is None:
                QtWidgets.QMessageBox.critical(
                    self,
                    self.tr("Cannot edit criterion"),
                    self.tr("The source input is unavailable. Re-import it first."),
                )
                return
            try:
                dialog = DlgScoringProfile(job, self, profile=entry["profile"])
            except (OSError, ValueError) as exc:
                QtWidgets.QMessageBox.critical(
                    self, self.tr("Cannot edit criterion"), str(exc)
                )
                return
            if (
                dialog.exec() == QtWidgets.QDialog.Accepted
                and dialog.profile is not None
            ):
                profile_id = entry["profile"].get("id")
                for other in self.entries:
                    if (
                        other is entry
                        or other["kind"] == "managed"
                        and str(other.get("job_id")) == str(entry["job_id"])
                        and profile_id
                        and other["profile"].get("id") == profile_id
                    ):
                        other["profile"] = dialog.profile
        else:
            dialog = DlgPriorityCriterion(self, criterion=entry["criterion"])
            if dialog.exec() == QtWidgets.QDialog.Accepted:
                entry["criterion"] = dialog.criterion
        self._refresh()

    def _browse(self, widget):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Optional spatial input"),
            "",
            self.tr("Spatial files (*.tif *.tiff *.vrt *.gpkg *.shp *.geojson)"),
        )
        if path:
            widget.setText(path)

    def _load_settings(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, self.tr("Load priority settings"), "", self.tr("JSON (*.json)")
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as source:
                settings = json.load(source)
            self.entries = settings["entries"]
            self._refresh()
        except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot load settings"), str(exc)
            )

    def _save_settings(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, self.tr("Save priority settings"), "", self.tr("JSON (*.json)")
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as target:
                json.dump(self._settings(), target, indent=2, allow_nan=False)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot save settings"), str(exc)
            )

    def _settings(self):
        settings = {
            "entries": self.entries,
            "zones_source": "none",
            "land_type_job_id": None,
            "zones_path": None,
        }
        if getattr(self, "setup_inputs", None):
            state = self.setup_inputs["state"]
            context = state["context"]
            settings["land_type_job_id"] = (
                (state["selections"].get("land_types") or {}).get("job_id")
                if context["breakdown"] == "saved"
                else None
            )
            settings["zones_source"] = {
                "none": "none",
                "file": "file",
                "admin": "admin_level_1",
            }[context["jurisdictions"]]
            settings["zones_path"] = context["jurisdictions_path"]
        return settings

    def _build_criteria(self) -> list[dict]:
        from .ldn_planning_assets import build_criterion

        criteria = []
        has_area_bound_inputs = any(
            entry.get("source_aoi_checksum") for entry in self.entries
        )
        current_aoi = _current_aoi_checksum() if has_area_bound_inputs else None
        for entry in self.entries:
            if not entry.get("enabled", True):
                continue
            if entry["kind"] == "managed":
                source_aoi = entry.get("source_aoi_checksum")
                if source_aoi and source_aoi != current_aoi:
                    raise ValueError(
                        self.tr(
                            "The area of interest changed since this dataset was "
                            "selected. Reselect compatible datasets or remove the "
                            "criterion; the existing configuration was retained."
                        )
                    )
                job = self._find_input_job(entry["job_id"])
                if job is None:
                    raise ValueError(
                        self.tr(
                            "Input %s is no longer available. Re-import it or "
                            "remove the criterion."
                        )
                        % entry["job_id"]
                    )
                criteria.append(
                    build_criterion(
                        job,
                        entry["profile"],
                        entry.get("arr_class", "avoid"),
                        float(entry.get("weight", 1)),
                    )
                )
            else:
                criteria.append(dict(entry["criterion"]))
        return criteria

    def btn_calculate(self):
        if not super().btn_calculate():
            return
        try:
            from .ldn_planning_actions import validate_setup_dialog

            if not getattr(self, "setup_inputs", None):
                raise ValueError(
                    self.tr("Open this operation from the LDN Planning panel.")
                )
            validate_setup_dialog(self)
            arr_job = self.setup_inputs["panel"]._selected("arr")
            if arr_job is None:
                raise ValueError(
                    self.tr("The setup's ARR classification is unavailable.")
                )
            arr_path, _ = job_raster_path(arr_job)
            from te_algorithms.gdal.land_deg.ldn_priority import validate_criteria

            settings = self._settings()
            criteria = validate_criteria(self._build_criteria())
            zones_path = None
            if settings["zones_source"] == "file":
                zones_path = settings["zones_path"]
                if not zones_path or not Path(zones_path).is_file():
                    raise ValueError(
                        self.tr("Choose an existing polygon layer for jurisdictions.")
                    )
            land_type_path = None
            land_type_labels = None
            land_type_job_id = settings["land_type_job_id"]
            if land_type_job_id is not None:
                land_type_job = next(
                    (
                        job
                        for job in job_manager.get_ldn_land_types_jobs()
                        if str(job.id) == land_type_job_id
                    ),
                    None,
                )
                if land_type_job is None:
                    raise ValueError(
                        self.tr("The selected land-types dataset is unavailable.")
                    )
                land_type_path, land_type_result = job_raster_path(land_type_job)
                units = (
                    (getattr(land_type_result, "data", None) or {}).get(
                        "land_types_key"
                    )
                    or {}
                ).get("units", {})
                land_type_labels = {
                    str(key): unit.get("label", str(key))
                    for key, unit in units.items()
                    if isinstance(unit, dict)
                }
        except (ValueError, ImportError) as exc:
            self._focus_validation_issue(exc)
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot prioritize"), str(exc))
            return
        if settings["zones_source"] == "admin_level_1":
            # Shows its own error dialogs and returns None on failure.
            from .calculate_ldn_planning import _resolve_admin_zones

            zones_path = _resolve_admin_zones(self)
            if zones_path is None:
                return
        params = dict(
            settings,
            criteria=criteria,
            zones_path=zones_path,
            land_type_path=land_type_path,
            land_type_labels=land_type_labels,
            task_name=self.execution_name_le.text(),
            task_notes="",
            arr_layer_path=str(arr_path),
            arr_band_index=1,
            arr_job_id=str(arr_job.id),
        )
        self._store_draft()
        self.close()
        job_manager.submit_local_job_as_qgstask(
            params, script_name=self.LOCAL_SCRIPT_NAME, area_of_interest=self.aoi
        )


class DlgCalculateLDNPlanningSelection(DlgCalculateBase):
    LOCAL_SCRIPT_NAME = "ldn-planning-selection"

    def __init__(self, iface, script, parent=None):
        super().__init__(iface, script, parent)
        layout = QtWidgets.QVBoxLayout()
        source = _make_group(self.tr("Priority layers"), layout)
        self.source_group = source.parentWidget()
        self.combo_priority = QtWidgets.QComboBox()
        source.addWidget(self.combo_priority)
        self.source_note = QtWidgets.QLabel()
        self.source_note.setText(
            self.tr(
                "Scores are relative only within an ARR class. Priority selection "
                "chooses pixels from these layers; spatial targets supply "
                "interventions and effectiveness."
            )
        )
        self.source_note.setWordWrap(True)
        source.addWidget(self.source_note)
        self.rows = {}
        self.estimate_labels = {}
        for key, label in (
            ("avoid", self.tr("Avoid")),
            ("reduce", self.tr("Reduce")),
            ("reverse", self.tr("Reverse")),
        ):
            inner = _make_group(label, layout)
            mode = QtWidgets.QComboBox()
            mode.addItem(
                self.tr("Choose all scored locations meeting a minimum priority score"),
                "threshold",
            )
            mode.addItem(
                self.tr("Choose highest-priority locations up to an area limit"),
                "area",
            )
            threshold_label = QtWidgets.QLabel(
                self.tr("Minimum priority score (0-1; not a percentile)")
            )
            threshold = QtWidgets.QDoubleSpinBox()
            threshold.setRange(0, 1)
            threshold.setDecimals(6)
            threshold.setValue(0.8)
            area_label = QtWidgets.QLabel(self.tr("Maximum physical area (km²)"))
            area = QtWidgets.QDoubleSpinBox()
            area.setRange(0, 1e9)
            area.setDecimals(6)
            area.setValue(100)
            for control in (mode, threshold, area):
                control.setMinimumSize(control.minimumSizeHint())
            for widget in (mode, threshold_label, threshold, area_label, area):
                inner.addWidget(widget)

            def _mode_changed(
                index=None,
                mode=mode,
                threshold_label=threshold_label,
                threshold=threshold,
                area_label=area_label,
                area=area,
            ):
                by_area = mode.currentData() == "area"
                threshold_label.setVisible(not by_area)
                threshold.setVisible(not by_area)
                area_label.setVisible(by_area)
                area.setVisible(by_area)

            mode.currentIndexChanged.connect(_mode_changed)
            _mode_changed()
            self.rows[key] = (mode, threshold, area)
            estimate = QtWidgets.QLabel("")
            estimate.setWordWrap(True)
            inner.addWidget(estimate)
            self.estimate_labels[key] = estimate
        estimate_button = QtWidgets.QPushButton(self.tr("Estimate selected area"))
        estimate_button.clicked.connect(self._estimate_selection)
        layout.addWidget(estimate_button)
        self.estimate_status = QtWidgets.QLabel()
        self.estimate_status.setWordWrap(True)
        layout.addWidget(self.estimate_status)
        self._estimate_signature = None
        self.combo_priority.currentIndexChanged.connect(self._invalidate_estimates)
        for mode, threshold, area in self.rows.values():
            mode.currentIndexChanged.connect(self._invalidate_estimates)
            threshold.valueChanged.connect(self._invalidate_estimates)
            area.valueChanged.connect(self._invalidate_estimates)
        note = QtWidgets.QLabel(
            self.tr(
                "Scores are relative preferences within each ARR class, not "
                "percentiles or success probabilities. A threshold keeps every "
                "scored pixel at or above the score; an area limit selects the "
                "highest-scoring whole pixels up to that per-class limit. Ties "
                "are deterministic and the actual area can be smaller. Review "
                "the output map and selected area. Priority layers rank pixels; "
                "they do not define interventions or effectiveness. "
                "When spatial targets are loaded, priority selection is "
                "recalculated only inside their geometry union, and each target "
                "supplies its intervention and effectiveness. This step never "
                "changes completed runs."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.execution_name_le = _add_task_name(
            layout, "LDN Planning - Priority selection"
        )
        self.region_la, self.region_button = _add_region_buttons(layout)
        left = QtWidgets.QWidget()
        left.setLayout(layout)
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinAndMaxSize)
        self.form_scroll = QtWidgets.QScrollArea()
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setWidget(left)
        self.form_scroll.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.form_scroll.setMinimumWidth(
            left.minimumSizeHint().width()
            + 2 * self.form_scroll.frameWidth()
            + self.style().pixelMetric(QtWidgets.QStyle.PixelMetric.PM_ScrollBarExtent)
        )
        self.form_scroll.setMinimumHeight(320)
        self.splitter, self.button_box = _build_splitter_with_ok_cancel(
            self,
            self.form_scroll,
            self.tr(
                "<h3>Select priority pixels</h3>"
                "<p>ARR determines the eligible response class. The selected "
                "priority map ranks locations only within that class; choose "
                "a minimum priority score or an area limit for each class.</p>"
                "<p>This creates a pixel selection from priority layers; it does "
                "not set intervention effectiveness. When spatial targets are "
                "loaded in a scenario, the selection is restricted to their "
                "geometry.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/training/ldnplanning.html'>"
                "LDN planning tutorial</a></p>"
            ),
        )
        self.splitter.setCollapsible(0, False)
        self._finish_initialization()
        self.button_box.button(QtWidgets.QDialogButtonBox.Ok).setText(
            self.tr("Create priority selection")
        )
        self.setWindowTitle(self.tr("LDN Planning - Select priority pixels"))
        self.resize(650, 750)

    def showEvent(self, event):
        super().showEvent(event)
        selections = getattr(self, "preselect_selections", None)
        if selections is not None:
            self.preselect_selections = None
            try:
                for key, (mode, threshold, area) in self.rows.items():
                    selected = selections.get(key)
                    if selected is not None:
                        index = mode.findData(selected["mode"])
                        if index < 0:
                            raise ValueError(
                                self.tr("Unknown priority selection mode.")
                            )
                        mode.setCurrentIndex(index)
                        threshold.setValue(selected["threshold"])
                        area.setValue(selected["area_km2"])
            except (KeyError, TypeError, ValueError) as exc:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Settings unavailable"),
                    self.tr("Cannot restore priority-selection settings: %s")
                    % str(exc),
                )
        preselect = getattr(self, "preselect_priority_job_id", None)
        previous = preselect or self.combo_priority.currentData()
        self.preselect_priority_job_id = None
        from .areaofinterest import try_prepare_area_of_interest

        aoi = try_prepare_area_of_interest(use_cache=False)
        self.jobs = planning_raster_jobs("ldn-planning-priority", aoi=aoi)
        self.combo_priority.clear()
        for job in self.jobs:
            self.combo_priority.addItem(job.task_name or str(job.id), str(job.id))
        if previous is not None:
            index = self.combo_priority.findData(previous)
            if index >= 0:
                self.combo_priority.setCurrentIndex(index)
            elif preselect:
                self.combo_priority.setCurrentIndex(-1)
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Dataset unavailable"),
                    self.tr("The selected priority layers are unavailable."),
                )
        if getattr(self, "setup_inputs", None):
            self.source_group.hide()
            self.region_button.hide()
            self.region_la.hide()

    def _invalidate_estimates(self, *_args):
        had_estimate = bool(
            self._estimate_signature is not None
            or any(label.text() for label in self.estimate_labels.values())
        )
        self._estimate_signature = None
        for label in self.estimate_labels.values():
            label.clear()
        self.estimate_status.setText(
            self.tr("Settings changed; estimate again.") if had_estimate else ""
        )

    def _estimate_selection(self):
        """Sampled per-class estimate of selection size; the run stays exact."""
        from te_algorithms.gdal.land_deg.ldn_priority_inputs import estimate_selection

        index = self.combo_priority.currentIndex()
        if index < 0 or not self.jobs:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("No priority layers"),
                self.tr("First create and choose priority layers."),
            )
            return
        job = self.jobs[index]
        try:
            path, result = job_raster_path(job)
        except ValueError as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot estimate"), str(exc))
            return
        class_stats = (
            (result.data or {}).get("report", {}).get("summary", {}).get("classes", {})
        )
        for band_index, key in enumerate(CLASSES, start=1):
            mode, threshold, area = self.rows[key]
            label = self.estimate_labels[key]
            scored = class_stats.get(key, {}).get("scored_area_km2")
            try:
                estimate = estimate_selection(
                    path,
                    band_index,
                    mode.currentData(),
                    threshold.value(),
                    area.value(),
                    scored,
                )
            except (ValueError, OSError) as exc:
                label.setText(self.tr("Preview failed: %s") % exc)
                continue
            if not estimate["has_scores"]:
                label.setText(
                    self.tr("No scored pixels found for this class in the sample.")
                )
                continue
            parts = []
            if estimate.get("selected_area_km2") is not None:
                parts.append(
                    self.tr("≈ %.1f of %.1f scored km² selected")
                    % (estimate["selected_area_km2"], scored)
                )
            elif estimate.get("selected_fraction") is not None:
                parts.append(
                    self.tr("≈ %.0f%% of scored pixels selected")
                    % (100 * estimate["selected_fraction"])
                )
            else:
                parts.append(
                    self.tr(
                        "Scored area unknown for this dataset; rerun the "
                        "ranking to enable area estimates."
                    )
                )
            if estimate.get("binding_score") is not None:
                parts.append(
                    self.tr("area cap binds near score %.3f")
                    % estimate["binding_score"]
                )
            label.setText(
                self.tr("Sampled estimate: %s. The final run is exact.")
                % "; ".join(parts)
            )
        self._estimate_signature = self._current_selection_signature()
        self.estimate_status.setText(
            self.tr("Sampled estimate. The final selection uses the exact algorithm.")
        )

    def _current_selection_signature(self):
        return (
            self.combo_priority.currentData(),
            tuple(
                (key, mode.currentData(), threshold.value(), area.value())
                for key, (mode, threshold, area) in self.rows.items()
            ),
        )

    def btn_calculate(self):
        if not super().btn_calculate():
            return
        try:
            from .ldn_planning_actions import validate_setup_dialog

            validate_setup_dialog(self)
            index = self.combo_priority.currentIndex()
            if index < 0:
                raise ValueError(self.tr("First create priority layers."))
            if getattr(self, "setup_inputs", None):
                selected_id = self.setup_inputs["state"]["selections"]["priority"][
                    "job_id"
                ]
                job = next(
                    (job for job in self.jobs if str(job.id) == selected_id), None
                )
                if job is None:
                    raise ValueError(
                        self.tr("The setup's priority layers are unavailable.")
                    )
            else:
                job = self.jobs[index]
            path, result = job_raster_path(job)
            coverage_path = priority_coverage_path(result)
            if not job_manager.ensure_params_loaded(job):
                raise ValueError(
                    self.tr("Priority settings are missing from this dataset.")
                )
            selections = {
                key: {
                    "mode": mode.currentData(),
                    "threshold": threshold.value(),
                    "area_km2": area.value(),
                }
                for key, (mode, threshold, area) in self.rows.items()
            }
        except ValueError as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot create priority selection"), str(exc)
            )
            return
        params = {
            "task_name": self.execution_name_le.text(),
            "task_notes": "",
            "score_path": path,
            "coverage_path": coverage_path,
            "selections": selections,
            "priority_job_id": str(job.id),
            "priority_params": job.params,
        }
        self.close()
        job_manager.submit_local_job_as_qgstask(
            params, script_name=self.LOCAL_SCRIPT_NAME, area_of_interest=self.aoi
        )
