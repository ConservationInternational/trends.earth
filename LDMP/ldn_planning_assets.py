"""Managed prioritization inputs and reusable scoring profiles for LDN planning.

Planning inputs are imported once through the normal Trends.Earth dataset
workflow, keeping their raw values and provenance. Scoring profiles describe
how one band or numeric field is turned into a 0-1 priority score; they are
stored with the input and reused across plans, so users never retype dataset
properties or handwrite field names and category JSON.
"""

import json
import typing
import uuid
from pathlib import Path

import numpy as np
from qgis.PyQt import QtCore, QtGui, QtWidgets
from te_algorithms.gdal.util import (
    MAX_DISCOVERED_CATEGORIES,
    discover_categories,
    inspect_source,
    observed_band_stats,
    observed_field_stats,
    sampled_field_values,
    sampled_raster_values,
)

from .jobs.manager import job_manager

CLASSES = ("avoid", "reduce", "reverse")
PROFILE_VERSION = 1


def input_params(job) -> dict:
    if not job_manager.ensure_params_loaded(job):
        raise ValueError(
            QtCore.QCoreApplication.translate(
                "ldn_planning",
                "The dataset's saved metadata is unavailable.",
            )
        )
    return job.params


def input_kind(job) -> str:
    kind = input_params(job).get("input_kind")
    if kind in ("raster", "vector"):
        return kind
    if getattr(job, "is_raster", lambda: False)():
        return "raster"
    if getattr(job, "is_vector", lambda: False)():
        return "vector"
    else:
        raise ValueError(
            QtCore.QCoreApplication.translate(
                "ldn_planning", "The dataset's type is missing or invalid."
            )
        )


def input_path(job, band_index: int | None = None) -> str:
    """Resolve the current managed raster or vector file through the job store."""
    job_manager.ensure_results_loaded(job)
    if job.params.get("input_kind") in ("raster", "vector"):
        result = job.results
    elif input_kind(job) == "raster":
        from te_schemas.results import RasterResults

        result = job.get_first_result_by_type(RasterResults)
    else:
        from te_schemas.results import VectorResults

        result = job.get_first_result_by_type(VectorResults)
    uri = getattr(result, "uri", None)
    if uri is None or uri.uri is None:
        raise ValueError("The selected dataset has no readable managed file.")
    path = Path(uri.uri)
    if not path.is_file():
        raise ValueError(
            f"The managed file for dataset '{job.task_name}' is missing: {path}. "
            "Re-import or relink the dataset."
        )
    return str(path)


def input_display_name(job) -> str:
    try:
        kind = input_kind(job)
    except ValueError:
        return f"{job.task_name} ({QtCore.QCoreApplication.translate('ldn_planning', 'metadata unavailable')})"
    provenance = job.params.get("provenance") or {}
    source = provenance.get("source") if isinstance(provenance, dict) else None
    return (
        f"{job.task_name} ({kind}; {source})" if source else f"{job.task_name} ({kind})"
    )


def scoring_profiles(job) -> list[dict]:
    return list(input_params(job).get("scoring_profiles", []))


def source_checksums(job) -> dict:
    checksums = input_params(job).get("checksums")
    if checksums:
        return checksums
    from te_algorithms.gdal.util import dataset_checksums

    return dataset_checksums(input_path(job))


def contrasting_text_color(background: QtGui.QColor) -> QtGui.QColor:
    """Return black or white, whichever is more legible on ``background``."""
    luminance = (
        0.299 * background.red()
        + 0.587 * background.green()
        + 0.114 * background.blue()
    )
    return QtGui.QColor("black" if luminance > 128 else "white")


def centered_widget(widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
    container = QtWidgets.QWidget()
    layout = QtWidgets.QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setAlignment(QtCore.Qt.AlignCenter)
    layout.addWidget(widget)
    return container


HISTOGRAM_BLOCKS = " ▁▂▃▄▅▆▇█"


def histogram_text(values: np.ndarray, bins: int = 24) -> str:
    """Render a compact unicode histogram of the sampled value distribution."""
    values = values[np.isfinite(values)]
    if values.size == 0:
        return ""
    minimum = float(values.min())
    maximum = float(values.max())
    if maximum <= minimum:
        return f"{minimum:g} (constant)"
    counts, _ = np.histogram(values, bins=bins, range=(minimum, maximum))
    peak = counts.max()
    bars = "".join(
        HISTOGRAM_BLOCKS[round(count / peak * (len(HISTOGRAM_BLOCKS) - 1))]
        for count in counts
    )
    return f"{minimum:g} |{bars}| {maximum:g}"


def save_scoring_profile(job, profile: dict) -> dict:
    """Store a priority on the input dataset, replacing it in place when edited."""
    profiles = scoring_profiles(job)
    profile = dict(profile)
    profile.setdefault("id", str(uuid.uuid4()))
    profile["version"] = PROFILE_VERSION
    profile["source_job_id"] = str(job.id)
    profile["source_checksum"] = source_checksums(job)
    for index, existing in enumerate(profiles):
        if existing.get("id") == profile["id"]:
            profiles[index] = profile
            break
    else:
        profiles.append(profile)
    job_manager.save_planning_input_profiles(job, profiles)
    return profile


def build_criterion(job, profile: dict, arr_class: str, weight: float) -> dict:
    """Build an algorithm criterion from a managed input and a scoring profile.

    The path is resolved live through the job store; the scoring settings come
    from the profile snapshot, and provenance from the dataset. Extra keys
    identify the source for run provenance and are preserved by validation.
    """
    params = input_params(job)
    provenance = params.get("provenance", {})
    profile_job_id = profile.get("source_job_id")
    if str(profile_job_id) != str(job.id):
        raise ValueError(
            "The priority refers to a different source dataset. "
            "Choose a priority for this dataset."
        )
    profile_checksum = profile.get("source_checksum")
    if not profile_checksum:
        raise ValueError("The priority has no source checksums. Create a new priority.")
    if profile_checksum != source_checksums(job):
        raise ValueError(
            "The source dataset has changed since this priority was saved. "
            "Create a new priority before using it."
        )
    if profile.get("legend_snapshot") and not params.get("input_kind"):
        from te_algorithms.gdal.land_deg.ldn_priority_inputs import (
            land_cover_legend_classes,
        )
        from te_schemas.results import RasterResults

        result = job.get_first_result_by_type(RasterResults)
        bands = result.get_bands() if result is not None else []
        band_index = int(profile.get("band_index", 1))
        if band_index > len(bands):
            raise ValueError(
                "The source land-cover band is no longer available. "
                "Choose the dataset and create a new priority."
            )
        current_legend = (bands[band_index - 1].metadata or {}).get("nesting")
        if not current_legend or land_cover_legend_classes(
            current_legend
        ) != land_cover_legend_classes(profile["legend_snapshot"]):
            raise ValueError(
                "The source land-cover legend has changed since this priority was "
                "saved. Create a new priority for the current legend."
            )
    not_specified = "Not specified"
    criterion = {
        "name": f"{job.task_name}: {profile['name']}",
        "path": input_path(job, profile.get("band_index")),
        "field": profile.get("field", "") or "",
        "band_index": int(profile.get("band_index", 1) or 1),
        "arr_class": arr_class,
        "weight": weight,
        "direction": profile.get("direction", "higher"),
        "minimum": profile.get("minimum"),
        "maximum": profile.get("maximum"),
        "categories": profile.get("categories") or None,
        "excluded_categories": list(profile.get("excluded_categories") or []),
        "exclude_scope": profile.get("exclude_scope") or "class",
        "resampling": profile.get("resampling", "nearest"),
        # Metadata is optional at import; reports record missing entries
        # explicitly rather than requiring users to invent values.
        "source": provenance.get("source") or not_specified,
        "date": provenance.get("date") or not_specified,
        "units": provenance.get("units") or not_specified,
        "license": provenance.get("license") or not_specified,
        "input_job_id": str(job.id),
        "profile_id": profile.get("id"),
        "profile_name": profile.get("name"),
        "source_checksum": profile_checksum,
    }
    if profile.get("legend_snapshot") is not None:
        criterion["legend_snapshot"] = profile["legend_snapshot"]
    if profile.get("source_band_name"):
        criterion["source_band_name"] = profile["source_band_name"]
    return criterion


def drafts_dir() -> Path:
    from . import conf

    base = conf.settings_manager.get_value(conf.Setting.BASE_DIR)
    if not base:
        raise OSError("No Trends.Earth base data directory is configured.")
    directory = Path(base) / "planning_drafts"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def save_draft(name: str, draft: dict):
    draft = dict(draft)
    draft["draft_version"] = 1
    with open(drafts_dir() / f"{name}.json", "w", encoding="utf-8") as target:
        json.dump(draft, target, indent=2, allow_nan=False)


def load_draft(name: str) -> dict | None:
    try:
        path = drafts_dir() / f"{name}.json"
    except OSError:
        return None
    if not path.is_file():
        return None
    try:
        with open(path, encoding="utf-8") as source:
            draft = json.load(source)
    except (OSError, ValueError):
        return None
    if draft.get("draft_version") != 1:
        return None
    return draft


class DlgImportPlanningInput(QtWidgets.QDialog):
    """Import a prioritization input once, with discovered structure and provenance."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Import custom prioritization dataset"))
        self.job = None
        self._info = None
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        file_row = QtWidgets.QHBoxLayout()
        self.file_edit = QtWidgets.QLineEdit()
        self.file_edit.setReadOnly(True)
        browse = QtWidgets.QPushButton(self.tr("Browse..."))
        browse.clicked.connect(self._browse)
        file_row.addWidget(self.file_edit)
        file_row.addWidget(browse)
        form.addRow(self.tr("Raster or polygon file"), file_row)

        self.structure_label = QtWidgets.QLabel(
            self.tr("Choose a file to discover its bands or layers.")
        )
        self.structure_label.setWordWrap(True)
        form.addRow(self.tr("Detected structure"), self.structure_label)

        self.layer_combo = QtWidgets.QComboBox()
        self.layer_combo.setVisible(False)
        self.layer_label = QtWidgets.QLabel(self.tr("Vector layer to import"))
        self.layer_label.setVisible(False)
        form.addRow(self.layer_label, self.layer_combo)

        self.name_edit = QtWidgets.QLineEdit()
        form.addRow(self.tr("Dataset name"), self.name_edit)

        # Metadata follows the same approach as the other import tools: an
        # optional, preset-structured editor rather than required free fields.
        self.metadata = None
        metadata_button = QtWidgets.QPushButton(self.tr("Metadata..."))
        metadata_button.clicked.connect(self._edit_metadata)
        form.addRow(self.tr("Metadata (optional)"), metadata_button)

        layout.addLayout(form)
        note = QtWidgets.QLabel(
            self.tr(
                "The input is copied into managed Trends.Earth storage with its "
                "original values, bands and nodata preserved. Metadata entered "
                "in the shared editor is saved with the dataset and inherited "
                "by every priority and plan that references it; missing "
                "entries are recorded as 'Not specified' in reports."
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
        self.resize(620, 420)

    def _browse(self):
        from .ldn_planning_actions import choose_input_files

        path = choose_input_files(
            self,
            self.tr("Prioritization input"),
            self.tr("Spatial files (*.tif *.tiff *.vrt *.gpkg *.geojson *.shp)"),
        )
        if not path:
            return
        try:
            info = inspect_source(path)
            if info["raster"] is None and info["vector"] is None:
                raise ValueError(
                    self.tr("The file is not a readable raster or vector.")
                )
        except ValueError as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot read file"), str(exc))
            return
        self._info = info
        self.file_edit.setText(path)
        if not self.name_edit.text().strip():
            self.name_edit.setText(Path(path).stem)
        if info["raster"] is not None:
            bands = info["raster"]["bands"]
            self.structure_label.setText(
                self.tr("Raster with %d band(s): %s")
                % (
                    len(bands),
                    "; ".join(
                        f"{b['band_index']}: {b['description']} ({b['data_type']})"
                        for b in bands
                    ),
                )
            )
            self.layer_combo.setVisible(False)
            self.layer_label.setVisible(False)
        else:
            layers = info["vector"]["layers"]
            self.layer_combo.clear()
            for layer in layers:
                fields = ", ".join(
                    f["label"] for f in layer["numeric_fields"]
                ) or self.tr("no numeric fields")
                self.layer_combo.addItem(
                    f"{layer['name']} ({layer['feature_count']} features; {fields})",
                    layer["name"],
                )
            self.layer_combo.setVisible(True)
            self.layer_label.setVisible(True)
            self.structure_label.setText(
                self.tr("Vector source with %d layer(s).") % len(layers)
            )

    def _edit_metadata(self):
        from .metadata_dialog import DlgDatasetMetadata

        dialog = DlgDatasetMetadata(self)
        if self.metadata is not None:
            dialog.set_metadata(self.metadata)
        dialog.exec()
        self.metadata = dialog.get_metadata()

    def _accept(self):
        try:
            if self._info is None or not self.file_edit.text():
                raise ValueError(self.tr("Choose a raster or polygon file."))
            # Derive optional provenance from the shared metadata editor; the
            # registration records missing entries as empty and reports show
            # them as "Not specified".
            provenance = {}
            if self.metadata is not None:
                provenance["source"] = self.metadata.identifier() or ""
                licenses = self.metadata.licenses() or []
                provenance["license"] = "; ".join(line for line in licenses if line)
            kind = "raster" if self._info["raster"] is not None else "vector"
            layer_name = self.layer_combo.currentData() if kind == "vector" else None
            if kind == "vector":
                layers = self._info["vector"]["layers"]
                selected = next(
                    (lyr for lyr in layers if lyr["name"] == layer_name), None
                )
                if selected is None or not selected["numeric_fields"]:
                    raise ValueError(
                        self.tr(
                            "The selected layer has no numeric fields usable "
                            "as prioritization criteria."
                        )
                    )
            self.job = job_manager.register_planning_input_job(
                source_path=self.file_edit.text(),
                task_name=self.name_edit.text().strip(),
                task_notes="",
                provenance=provenance,
                input_kind=kind,
                vector_layer_name=layer_name,
                qgis_metadata=self.metadata,
            )
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Cannot import"), str(exc))
            return
        self.accept()


class DlgScoringProfile(QtWidgets.QDialog):
    """Configure how one band or field becomes a 0-1 priority score.

    Bands and numeric fields are looked up from the managed input; categories
    are discovered from the data and scored through a table, never JSON.
    """

    def __init__(self, job, parent=None, profile=None, source_band=None):
        super().__init__(parent)
        self.job = job
        self.profile = None
        self.source_band = source_band
        self.land_cover_nesting = None
        self.land_cover_classes = {}
        self.category_info = {}
        self.profile_id = (profile or {}).get("id")
        self.source_band_name = (profile or {}).get("source_band_name")
        self.setWindowTitle(
            self.tr("Edit priority") if profile else self.tr("New priority")
        )
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.name_edit = QtWidgets.QLineEdit()
        form.addRow(self.tr("Priority name"), self.name_edit)
        form.addRow(self.tr("Dataset"), QtWidgets.QLabel(job.task_name or str(job.id)))

        self.kind = input_kind(job)
        self.band_combo = QtWidgets.QComboBox()
        self.field_combo = QtWidgets.QComboBox()
        if self.kind == "raster":
            bands = job.params.get("band_info")
            if not bands:
                raster = inspect_source(input_path(job))["raster"]
                bands = raster["bands"] if raster else []
            if not bands:
                raise ValueError(
                    self.tr("The planning input has no readable raster bands.")
                )
            for band in bands:
                self.band_combo.addItem(
                    self.tr("Band %d — %s (%s)")
                    % (band["band_index"], band["description"], band["data_type"]),
                    band["band_index"],
                )
            form.addRow(self.tr("Raster band"), self.band_combo)
            if source_band is not None:
                band_index = self.band_combo.findData(source_band.band_index)
                if band_index < 0:
                    self.band_combo.addItem(
                        self.tr("Band %d — %s")
                        % (source_band.band_index, source_band.band_info.name),
                        source_band.band_index,
                    )
                    band_index = self.band_combo.count() - 1
                self.band_combo.setCurrentIndex(band_index)
                self.band_combo.setEnabled(False)
                metadata = source_band.band_info.metadata or {}
                self.land_cover_nesting = metadata.get("nesting")
                self.source_band_name = source_band.band_info.name
            elif profile and profile.get("legend_snapshot"):
                # Editing a land-cover priority: keep using its saved legend.
                self.land_cover_nesting = profile["legend_snapshot"]
                band_index = self.band_combo.findData(profile.get("band_index", 1))
                if band_index >= 0:
                    self.band_combo.setCurrentIndex(band_index)
                self.band_combo.setEnabled(False)
            if self.land_cover_nesting:
                from te_algorithms.gdal.land_deg.ldn_priority_inputs import (
                    land_cover_legend_classes,
                )

                self.land_cover_classes = {
                    item["code"]: item
                    for item in land_cover_legend_classes(self.land_cover_nesting)
                }
        else:
            fields = job.params.get("numeric_fields")
            if not fields:
                vector = inspect_source(input_path(job))["vector"]
                fields = (
                    vector["layers"][0]["numeric_fields"]
                    if vector and vector["layers"]
                    else []
                )
            if not fields:
                raise ValueError(
                    self.tr("The planning input has no readable numeric fields.")
                )
            for field in fields:
                label = field.get("label") or field["name"] + (
                    f" ({field['alias']})" if field.get("alias") else ""
                )
                self.field_combo.addItem(label, field["name"])
            form.addRow(self.tr("Numeric field"), self.field_combo)

        self.continuous_radio = QtWidgets.QRadioButton(self.tr("Continuous values"))
        self.categorical_radio = QtWidgets.QRadioButton(self.tr("Categories / classes"))
        if self.land_cover_nesting:
            self.continuous_radio.hide()
            self.categorical_radio.hide()
        self.continuous_radio.setChecked(not bool(self.land_cover_nesting))
        self.categorical_radio.setChecked(bool(self.land_cover_nesting))
        kind_row = QtWidgets.QHBoxLayout()
        kind_row.addWidget(self.continuous_radio)
        kind_row.addWidget(self.categorical_radio)
        form.addRow(self.tr("Value type"), kind_row)
        layout.addLayout(form)

        # --- Continuous controls ---
        self.continuous_box = QtWidgets.QGroupBox(self.tr("Continuous scoring"))
        continuous_form = QtWidgets.QFormLayout(self.continuous_box)
        self.direction_combo = QtWidgets.QComboBox()
        self.direction_combo.addItem(
            self.tr("Higher values receive higher priority"), "higher"
        )
        self.direction_combo.addItem(
            self.tr("Lower values receive higher priority"), "lower"
        )
        continuous_form.addRow(self.tr("Direction"), self.direction_combo)
        self.minimum = QtWidgets.QDoubleSpinBox()
        self.maximum = QtWidgets.QDoubleSpinBox()
        for widget in (self.minimum, self.maximum):
            widget.setRange(-1e12, 1e12)
            widget.setDecimals(6)
        self.maximum.setValue(1)
        continuous_form.addRow(self.tr("Normalization minimum"), self.minimum)
        continuous_form.addRow(self.tr("Normalization maximum"), self.maximum)
        observed = QtWidgets.QPushButton(self.tr("Use observed range..."))
        observed.clicked.connect(self._use_observed_range)
        continuous_form.addRow("", observed)
        self.stats_label = QtWidgets.QLabel(
            self.tr("Values outside the range are clamped; missing data stay unscored.")
        )
        self.stats_label.setWordWrap(True)
        continuous_form.addRow(self.stats_label)
        self.histogram_label = QtWidgets.QLabel("")
        font = self.histogram_label.font()
        font.setFamily("monospace")
        self.histogram_label.setFont(font)
        continuous_form.addRow(self.histogram_label)
        self.resampling_combo = QtWidgets.QComboBox()
        self.resampling_combo.addItem(
            self.tr("Bilinear (smooth continuous data)"), "bilinear"
        )
        self.resampling_combo.addItem(
            self.tr("Average (aggregating finer data)"), "average"
        )
        self.resampling_combo.addItem(self.tr("Nearest (exact values)"), "nearest")
        continuous_form.addRow(self.tr("Alignment resampling"), self.resampling_combo)
        layout.addWidget(self.continuous_box)

        # --- Categorical controls ---
        self.categorical_box = QtWidgets.QGroupBox(self.tr("Category scores"))
        categorical_layout = QtWidgets.QVBoxLayout(self.categorical_box)
        if not self.land_cover_nesting:
            discover = QtWidgets.QPushButton(self.tr("Discover categories from data"))
            discover.clicked.connect(self._discover_categories)
            categorical_layout.addWidget(discover)
        bulk_actions = QtWidgets.QHBoxLayout()
        set_all = QtWidgets.QPushButton(self.tr("Set all scores..."))
        set_all.clicked.connect(self._set_all_category_scores)
        bulk_actions.addWidget(set_all)
        bulk_actions.addStretch()
        categorical_layout.addLayout(bulk_actions)
        self.category_table = QtWidgets.QTableWidget(0, 4)
        self.category_table.setHorizontalHeaderLabels(
            [
                self.tr("Code"),
                self.tr("Land cover class")
                if self.land_cover_nesting
                else self.tr("Category"),
                self.tr("Score (0-1)"),
                self.tr("Exclude"),
            ]
        )
        header = self.category_table.horizontalHeader()
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        for column in (0, 2, 3):
            header.setSectionResizeMode(column, QtWidgets.QHeaderView.ResizeToContents)
        categorical_layout.addWidget(self.category_table)
        self.exclude_all_checkbox = QtWidgets.QCheckBox(
            self.tr("Apply exclusions to all responses (Avoid, Reduce, Reverse)")
        )
        self.exclude_all_checkbox.setToolTip(
            self.tr(
                "When unchecked, excluded categories only apply to the response "
                "this priority is used for."
            )
        )
        categorical_layout.addWidget(self.exclude_all_checkbox)
        self.category_note = QtWidgets.QLabel(
            self.tr(
                "Every valid category receives a score; categories default to 0, "
                "the lowest preference. Exclude categories that must never be "
                "selected. Missing data remain unscored. Categorical data always "
                "use nearest-neighbour alignment."
            )
        )
        self.category_note.setWordWrap(True)
        categorical_layout.addWidget(self.category_note)
        layout.addWidget(self.categorical_box)

        self.continuous_radio.toggled.connect(self._update_kind)
        self._update_kind()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(640, 560)
        if self.land_cover_classes:
            self._populate_categories(
                {code: None for code in self.land_cover_classes},
                class_info=self.land_cover_classes,
            )
        if profile:
            self._load(profile)

    def _update_kind(self):
        continuous = self.continuous_radio.isChecked()
        self.continuous_box.setVisible(continuous)
        self.categorical_box.setVisible(not continuous)

    def _selected_band(self) -> int:
        band = self.band_combo.currentData()
        if band is None:
            raise ValueError(self.tr("Choose an available raster band."))
        return int(band)

    def _selected_field(self) -> str:
        return str(self.field_combo.currentData() or "")

    def _use_observed_range(self):
        try:
            path = input_path(self.job)
            if self.kind == "raster":
                stats = observed_band_stats(path, self._selected_band())
                sample = sampled_raster_values(path, self._selected_band())
            else:
                stats = observed_field_stats(path, self._selected_field())
                sample = sampled_field_values(path, self._selected_field())
            if stats["maximum"] <= stats["minimum"]:
                raise ValueError(
                    self.tr(
                        "This input has a constant value; it cannot produce a "
                        "useful priority gradient."
                    )
                )
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot read values"), str(exc)
            )
            return
        self.minimum.setValue(stats["minimum"])
        self.maximum.setValue(stats["maximum"])
        sampled = (
            self.tr("sampled statistics")
            if stats.get("sampled")
            else self.tr("exact statistics")
        )
        self.stats_label.setText(
            self.tr(
                "Observed range %g to %g (mean %g; %s, managed file footprint). "
                "Values outside the saved range are clamped."
            )
            % (stats["minimum"], stats["maximum"], stats["mean"], sampled)
        )
        bars = histogram_text(sample["values"])
        prefix = (
            self.tr("Distribution (sampled): ")
            if sample.get("sampled")
            else self.tr("Distribution: ")
        )
        self.histogram_label.setText(prefix + bars if bars else "")

    def _discover_categories(self):
        try:
            discovered = discover_categories(
                input_path(self.job),
                self.kind,
                band_index=self._selected_band() if self.kind == "raster" else 1,
                field=self._selected_field(),
            )
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot discover categories"), str(exc)
            )
            return
        self._populate_categories(
            {code: None for code in discovered["counts"]},
            class_info=self._raster_category_info(discovered["counts"])
            if self.kind == "raster"
            else None,
        )
        notes = []
        if discovered["sampled"]:
            notes.append(self.tr("counts are sampled"))
        if discovered["truncated"]:
            notes.append(
                self.tr(
                    "only the %d most frequent codes are shown — this input may "
                    "be unsuitable for category scoring"
                )
                % MAX_DISCOVERED_CATEGORIES
            )
        if notes:
            self.category_note.setText(
                self.tr(
                    "Note: %s. Valid categories not listed here default to score "
                    "0; missing data remain unscored."
                )
                % "; ".join(notes)
            )

    def _raster_category_info(self, codes: dict) -> dict:
        from osgeo import gdal

        dataset = gdal.Open(input_path(self.job), gdal.GA_ReadOnly)
        if dataset is None:
            return {}
        band = dataset.GetRasterBand(self._selected_band())
        if band is None:
            return {}
        names = band.GetCategoryNames() or []
        color_table = band.GetRasterColorTable()
        info = {}
        for value in codes:
            numeric_value = float(value)
            code = int(numeric_value) if numeric_value.is_integer() else value
            category = {"code": code}
            if isinstance(code, int) and 0 <= code < len(names) and names[code]:
                category["name"] = names[code]
            if color_table is not None and isinstance(code, int) and code >= 0:
                color = color_table.GetColorEntry(code)
                if color:
                    category["color"] = QtGui.QColor(
                        color[0], color[1], color[2]
                    ).name()
            if len(category) > 1:
                info[code] = category
        dataset = None
        self.category_info = info
        return info

    def _populate_categories(
        self,
        scores: dict,
        class_info: dict | None = None,
        excluded: typing.Iterable = (),
    ):
        self.category_table.setRowCount(0)
        if self.land_cover_nesting:
            scores = {int(code): value for code, value in scores.items()}
            excluded = {int(code) for code in excluded}
        else:
            excluded = {
                int(float(code)) if float(code).is_integer() else float(code)
                for code in excluded
            }
            scores = {
                (int(float(code)) if float(code).is_integer() else float(code)): value
                for code, value in scores.items()
            }
        codes = set(scores) | excluded
        if class_info:
            codes.update(class_info)
        for code in sorted(codes, key=float):
            row = self.category_table.rowCount()
            self.category_table.insertRow(row)
            code_item = QtWidgets.QTableWidgetItem(str(code))
            code_item.setFlags(QtCore.Qt.ItemIsEnabled)
            code_item.setTextAlignment(QtCore.Qt.AlignCenter)
            self.category_table.setItem(row, 0, code_item)
            info = (class_info or {}).get(code, {})
            label_item = QtWidgets.QTableWidgetItem(
                info.get("name") or self.tr("Category %s") % code
            )
            label_item.setFlags(QtCore.Qt.ItemIsEnabled)
            color = QtGui.QColor(info.get("color") or "")
            if color.isValid():
                label_item.setBackground(color)
                label_item.setForeground(contrasting_text_color(color))
            self.category_table.setItem(row, 1, label_item)
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(0, 1)
            spin.setDecimals(2)
            spin.setSingleStep(0.1)
            spin.setAccessibleName(self.tr("Score for code %s") % code)
            score = scores.get(code)
            spin.setValue(float(score) if score is not None else 0.0)
            exclude = QtWidgets.QCheckBox()
            exclude.setAccessibleName(self.tr("Exclude code %s") % code)
            self.category_table.setCellWidget(row, 2, spin)
            self.category_table.setCellWidget(row, 3, centered_widget(exclude))
            exclude.toggled.connect(
                lambda checked, spin=spin: self._set_row_excluded(spin, checked)
            )
            exclude.setChecked(code in excluded)

    @staticmethod
    def _set_row_excluded(spin, excluded: bool):
        spin.setEnabled(not excluded)

    def _score_spin(self, row: int) -> QtWidgets.QDoubleSpinBox:
        return self.category_table.cellWidget(row, 2)

    def _exclude_checkbox(self, row: int) -> QtWidgets.QCheckBox:
        return self.category_table.cellWidget(row, 3).findChild(QtWidgets.QCheckBox)

    def _excluded_categories(self) -> list:
        return [
            self.category_table.item(row, 0).text()
            for row in range(self.category_table.rowCount())
            if self._exclude_checkbox(row).isChecked()
        ]

    def _category_scores(self) -> dict:
        scores = {}
        for row in range(self.category_table.rowCount()):
            if not self._exclude_checkbox(row).isChecked():
                code = self.category_table.item(row, 0).text()
                scores[code] = self._score_spin(row).value()
        return scores

    def _set_all_category_scores(self):
        score, accepted = QtWidgets.QInputDialog.getDouble(
            self,
            self.tr("Set all scores"),
            self.tr("Priority score (0-1)"),
            1.0,
            0.0,
            1.0,
            2,
        )
        if not accepted:
            return
        for row in range(self.category_table.rowCount()):
            if self._exclude_checkbox(row).isChecked():
                continue
            self._score_spin(row).setValue(score)

    def _load(self, profile: dict):
        self.name_edit.setText(profile.get("name", ""))
        if self.kind == "raster":
            index = self.band_combo.findData(profile.get("band_index", 1))
            if index >= 0:
                self.band_combo.setCurrentIndex(index)
            else:
                self.band_combo.setCurrentIndex(-1)
        else:
            index = self.field_combo.findData(profile.get("field", ""))
            if index >= 0:
                self.field_combo.setCurrentIndex(index)
            else:
                self.field_combo.setCurrentIndex(-1)
        if profile.get("categories") or profile.get("excluded_categories"):
            self.categorical_radio.setChecked(True)
            saved_category_info = {
                (int(float(code)) if float(code).is_integer() else float(code)): value
                for code, value in profile.get("category_info", {}).items()
            }
            self._populate_categories(
                profile.get("categories") or {},
                class_info=self.land_cover_classes or saved_category_info,
                excluded=profile.get("excluded_categories") or [],
            )
            self.exclude_all_checkbox.setChecked(profile.get("exclude_scope") == "all")
            self.category_info = saved_category_info
        else:
            self.continuous_radio.setChecked(True)
            self.minimum.setValue(profile.get("minimum", 0))
            self.maximum.setValue(profile.get("maximum", 1))
            index = self.direction_combo.findData(profile.get("direction", "higher"))
            if index >= 0:
                self.direction_combo.setCurrentIndex(index)
            index = self.resampling_combo.findData(
                profile.get("resampling", "bilinear")
            )
            if index >= 0:
                self.resampling_combo.setCurrentIndex(index)

    def _accept(self):
        try:
            name = self.name_edit.text().strip()
            if not name:
                raise ValueError(self.tr("Give the priority a name."))
            profile: dict = {"name": name}
            if self.profile_id:
                profile["id"] = self.profile_id
            if self.kind == "raster":
                profile["band_index"] = self._selected_band()
                profile["field"] = ""
            else:
                field = self._selected_field()
                if not field:
                    raise ValueError(self.tr("Choose a numeric field."))
                profile["field"] = field
                profile["band_index"] = 1
            if self.continuous_radio.isChecked():
                if self.maximum.value() <= self.minimum.value():
                    raise ValueError(
                        self.tr("Normalization maximum must exceed minimum.")
                    )
                profile.update(
                    direction=self.direction_combo.currentData(),
                    minimum=self.minimum.value(),
                    maximum=self.maximum.value(),
                    categories=None,
                    resampling=self.resampling_combo.currentData(),
                )
            else:
                categories = self._category_scores()
                excluded = self._excluded_categories()
                if not categories and not excluded:
                    raise ValueError(
                        self.tr("Discover at least one category or exclude a category.")
                    )
                if self.land_cover_nesting:
                    from te_algorithms.gdal.land_deg.ldn_priority_inputs import (
                        land_cover_category_scores,
                    )

                    categories = land_cover_category_scores(
                        self.land_cover_nesting,
                        categories,
                    )
                    excluded = list(
                        land_cover_category_scores(
                            self.land_cover_nesting,
                            dict.fromkeys(excluded, 0),
                        )
                    )
                profile.update(
                    direction="higher",
                    minimum=None,
                    maximum=None,
                    categories=categories,
                    excluded_categories=excluded,
                    exclude_scope="all"
                    if self.exclude_all_checkbox.isChecked()
                    else "class",
                    resampling="nearest",
                )
                if not self.land_cover_nesting:
                    profile["category_info"] = self.category_info
                if self.land_cover_nesting:
                    profile["legend_snapshot"] = self.land_cover_nesting
                    if self.source_band_name:
                        profile["source_band_name"] = self.source_band_name
            saved_profile = save_scoring_profile(self.job, profile)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Invalid priority"), str(exc))
            return
        self.profile = saved_profile
        self.accept()
