"""Managed planning inputs and value layers for LDN planning.

Planning inputs are imported once through the normal Trends.Earth dataset
workflow, keeping their raw values and provenance. A value layer describes how
one band or numeric field of a dataset gives a value per hectare (for example
t C/ha or a unitless score) that plan targets and objectives can measure.
Value layers are stored with the plan, so users never retype dataset properties
or handwrite field names and category JSON.
"""

import copy
import logging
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
from te_schemas.jobs import JobStatus
from te_schemas.results import RasterResults

from .jobs.manager import job_manager

PLANNING_INPUT_SCRIPT = "ldn-planning-input"
VALUE_KINDS = ("density_per_ha", "score", "categorical")
logger = logging.getLogger(__name__)


def _tr(text):
    return QtCore.QCoreApplication.translate("ldn_planning", text)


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
    layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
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


def is_planning_input(job) -> bool:
    script = getattr(job, "script", None)
    return (getattr(script, "id", None) or getattr(script, "name", None)) == (
        PLANNING_INPUT_SCRIPT
    )


def vector_footprint_coverage(aoi, result):
    """Return the share of ``aoi`` covered by a vector result's extent."""
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsCoordinateTransform,
        QgsCsException,
        QgsProject,
        QgsVectorLayer,
    )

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


def _find_job(job_id):
    return next(
        (job for job in job_manager.relevant_jobs if str(job.id) == str(job_id)),
        None,
    )


def resolve_value_layer(layer: dict, verify: bool = False) -> dict:
    """Return a copy of ``layer`` with its current source path.

    Referenced datasets are resolved through the job store, so portable setups
    do not need local paths. With ``verify``, the source must still match the
    checksums recorded when the value layer was defined, because category
    values and units were chosen for that data.
    """
    from te_algorithms.gdal.util import checksums_match, dataset_checksums

    resolved = copy.deepcopy(layer)
    name = layer.get("name") or layer.get("id")
    job = _find_job(layer.get("job_id")) if layer.get("job_id") else None
    if job is not None:
        path = input_path(job)
    else:
        if layer.get("job_id"):
            raise ValueError(
                _tr("The dataset used by value layer '%s' is unavailable.") % name
            )
        path = layer.get("path")
        if not path or not Path(path).is_file():
            raise ValueError(
                _tr("The file used by value layer '%s' is missing.") % name
            )
    resolved["path"] = str(path)
    if verify and layer.get("checksum"):
        current = (
            source_checksums(job)
            if job is not None and is_planning_input(job)
            else dataset_checksums(path)
        )
        if not checksums_match(layer["checksum"], current):
            raise ValueError(
                _tr(
                    "The data used by value layer '%s' changed after the layer "
                    "was defined. Edit the value layer to review it."
                )
                % name
            )
    return resolved


def add_input_to_map(job, parent=None) -> bool:
    """Add a planning input dataset to the QGIS map."""
    from qgis.core import QgsProject, QgsRasterLayer
    from te_schemas.results import VectorResults

    job_manager.ensure_results_loaded(job)
    raster_result = job.get_first_result_by_type(RasterResults)
    if raster_result is not None and raster_result.uri is not None:
        layer = QgsRasterLayer(str(raster_result.uri.uri), job.task_name, "gdal")
        if layer.isValid():
            layer.setCustomProperty("job_id", str(job.id))
            QgsProject.instance().addMapLayer(layer)
            return True
    vector_result = job.get_first_result_by_type(VectorResults)
    if vector_result is not None and vector_result.uri is not None:
        from . import layers

        layer = layers.add_vector_layer(str(vector_result.uri.uri), vector_result.name)
        if layer is not None:
            layer.setCustomProperty("job_id", str(job.id))
            return True
    QtWidgets.QMessageBox.critical(
        parent,
        _tr("Cannot add dataset to map"),
        _tr("The dataset has no readable raster or vector result."),
    )
    return False


def find_value_layer_job(layer: dict):
    """Return the job that holds a value layer's data, or None."""
    return _find_job(layer.get("job_id")) if layer.get("job_id") else None


def value_layer_band(job, layer: dict):
    """Return the ``data_io.Band`` of a Trends.Earth result used by ``layer``.

    Shared setups save no local path, so a saved path is only compared when
    present.
    """
    from .data_io import _get_usable_bands

    return next(
        (
            band
            for band in _get_usable_bands(band_name="any", selected_job_id=job.id)
            if band.band_index == int(layer.get("band_index", 1))
            and (not layer.get("path") or str(band.path) == str(layer["path"]))
        ),
        None,
    )


# Band metadata that identifies the same band in a republished dataset, where
# job IDs and band numbers can change.
DESCRIPTOR_METADATA_KEYS = ("year", "type", "units", "source")


def band_descriptor(band_info) -> dict:
    """Return the band name and identifying metadata saved with a reference.

    ``band_info`` is a Trends.Earth result band or a planning-input band
    record (a dict with a ``description``).
    """
    if isinstance(band_info, dict):
        name = band_info.get("name") or band_info.get("description") or ""
        metadata = band_info.get("metadata") or {}
    else:
        name = getattr(band_info, "name", "") or ""
        metadata = getattr(band_info, "metadata", None) or {}
    return {
        "band_name": str(name),
        "band_metadata": {
            key: metadata[key]
            for key in DESCRIPTOR_METADATA_KEYS
            if metadata.get(key) is not None
        },
    }


def descriptor_differences(reference: dict, candidate: dict) -> list | None:
    """Return the metadata keys where ``candidate`` differs from ``reference``.

    None means the band names differ, so the candidate is not the same band.
    """
    if not reference.get("band_name") or (
        candidate.get("band_name") != reference.get("band_name")
    ):
        return None
    metadata = candidate.get("band_metadata") or {}
    return [
        key
        for key, value in (reference.get("band_metadata") or {}).items()
        if metadata.get(key) != value
    ]


def land_cover_key(job_id, band_index) -> str:
    return f"{job_id}:{int(band_index)}"


def missing_dataset_references(setup: dict, land_cover_keys) -> list:
    """List the setup's raster-band references whose dataset is unavailable.

    ``land_cover_keys`` are the ``job:band`` keys of the land-cover bands
    available for the current area. Each reference records what it is used
    by, its old job and band, and its band descriptor for matching.
    """
    references = []
    cover = setup.get("scope_land_cover") or {}
    if cover.get("job_id") and (
        land_cover_key(cover["job_id"], cover.get("band_index", 1))
        not in set(land_cover_keys)
    ):
        references.append(
            {
                "kind": "land_cover",
                "id": None,
                "label": _tr("Land cover for targeting"),
                "job_id": str(cover["job_id"]),
                "band_index": int(cover.get("band_index", 1)),
                "band_name": cover.get("band_name"),
                "band_metadata": cover.get("band_metadata") or {},
            }
        )
    for layer in setup.get("value_layers") or []:
        if (
            not layer.get("job_id")
            or layer.get("field")
            or find_value_layer_job(layer) is not None
        ):
            continue
        references.append(
            {
                "kind": "value_layer",
                "id": layer["id"],
                "label": _tr("Value layer: %s") % layer.get("name", layer["id"]),
                "job_id": str(layer["job_id"]),
                "band_index": int(layer.get("band_index", 1)),
                "band_name": layer.get("band_name"),
                "band_metadata": layer.get("band_metadata") or {},
            }
        )
    return references


def move_land_cover_scopes(records, old_key, new_key, legend_codes) -> list:
    """Point scopes using ``old_key`` at ``new_key``, in place.

    Classes missing from the new legend are removed. Returns ``(name, codes)``
    for each record that lost classes.
    """
    legend_codes = {int(code) for code in legend_codes}
    dropped = []
    for record in records:
        if not record or record.get("land_cover_layer_id") != old_key:
            continue
        classes = [int(code) for code in record.get("land_cover_classes") or []]
        kept = [code for code in classes if code in legend_codes]
        if len(kept) != len(classes):
            dropped.append(
                (
                    record.get("name") or _tr("Exclusions"),
                    sorted(set(classes) - set(kept)),
                )
            )
        record["land_cover_classes"] = kept
        record["land_cover_layer_id"] = new_key if kept else None
    return dropped


def reassign_dataset_references(setup: dict, assignments) -> tuple[dict, list]:
    """Return a copy of ``setup`` using replacement datasets, and dropped classes.

    Each assignment is ``(reference, candidate)``, where ``reference`` comes
    from :func:`missing_dataset_references` and ``candidate`` describes the
    replacement band: ``job_id``, ``band_index``, ``band_name``,
    ``band_metadata``, ``path`` and, for land cover, its ``class_legend``.
    Value layers keep their ID, so the targets and objectives that use them
    stay linked.
    """
    updated = copy.deepcopy(setup)
    dropped = []
    for reference, candidate in assignments:
        descriptor = {
            "band_name": candidate.get("band_name"),
            "band_metadata": copy.deepcopy(candidate.get("band_metadata") or {}),
        }
        if reference["kind"] == "land_cover":
            legend = {
                str(code): label
                for code, label in (candidate.get("class_legend") or {}).items()
            }
            updated["scope_land_cover"] = {
                "job_id": str(candidate["job_id"]),
                "band_index": int(candidate["band_index"]),
                **descriptor,
                "class_legend": legend,
            }
            dropped += move_land_cover_scopes(
                [
                    *updated.get("interventions", []),
                    *updated.get("goals", []),
                    updated.get("exclusions") or {},
                ],
                land_cover_key(reference["job_id"], reference["band_index"]),
                land_cover_key(candidate["job_id"], candidate["band_index"]),
                legend,
            )
        else:
            layer = next(
                layer
                for layer in updated.get("value_layers", [])
                if layer["id"] == reference["id"]
            )
            layer.update(
                job_id=str(candidate["job_id"]),
                band_index=int(candidate["band_index"]),
                path=candidate.get("path"),
                **descriptor,
            )
            # The checksum described the old data; editing the layer records
            # one for the replacement.
            layer.pop("checksum", None)
    return updated, dropped


def candidate_datasets(aoi, land_cover_keys=()) -> list:
    """Return raster datasets covering ``aoi`` that can replace missing ones.

    Each entry is ``(job, bands)``; each band is a dict with ``job_id``,
    ``band_index``, ``band_name``, ``band_metadata``, ``path``, a display
    ``label`` and ``land_cover`` (whether it can be a targeting layer).
    """
    from .data_io import _dataset_footprint_coverage, _get_usable_bands

    land_cover_keys = set(land_cover_keys)
    datasets = {}
    for band in _get_usable_bands(band_name="any", aoi=aoi):
        if is_planning_input(band.job):
            continue
        key = land_cover_key(band.job.id, band.band_index)
        year = (band.band_info.metadata or {}).get("year")
        datasets.setdefault(str(band.job.id), (band.job, []))[1].append(
            {
                "job_id": str(band.job.id),
                "band_index": int(band.band_index),
                **band_descriptor(band.band_info),
                "path": str(band.path),
                "label": _tr("Band %d — %s") % (band.band_index, band.band_info.name)
                + (f" ({year})" if year else ""),
                "land_cover": key in land_cover_keys,
            }
        )
    for job in job_manager.get_planning_input_jobs():
        if not job_manager.ensure_results_loaded(job):
            continue
        result = job.get_first_result_by_type(RasterResults)
        if result is None:
            continue
        coverage = _dataset_footprint_coverage(aoi, result, job)
        if coverage is None or coverage < 0.99:
            continue
        try:
            bands = job.params.get("band_info") or (
                inspect_source(input_path(job))["raster"] or {}
            ).get("bands", [])
        except (OSError, ValueError):
            continue
        datasets[str(job.id)] = (
            job,
            [
                {
                    "job_id": str(job.id),
                    "band_index": int(band["band_index"]),
                    **band_descriptor(band),
                    "path": None,
                    "label": _tr("Band %d — %s")
                    % (band["band_index"], band.get("description") or ""),
                    "land_cover": False,
                }
                for band in bands
            ],
        )
    return list(datasets.values())


def best_band_match(reference: dict, bands) -> tuple[dict | None, list | None]:
    """Return the band best matching ``reference`` and its differing keys."""
    best = (None, None)
    for band in bands:
        if reference["kind"] == "land_cover" and not band["land_cover"]:
            continue
        differences = descriptor_differences(reference, band)
        if differences is not None and (
            best[1] is None or len(differences) < len(best[1])
        ):
            best = (band, differences)
    return best


class DlgResolveDatasets(QtWidgets.QDialog):
    """Choose replacements for datasets a setup uses that are unavailable.

    References are grouped by their missing dataset, so one choice moves every
    reference to a republished package. Bands are preselected by name and
    metadata, because band numbers can change between package versions.
    """

    def __init__(self, references, candidates, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Reassign missing datasets"))
        self.candidates = list(candidates)
        layout = QtWidgets.QVBoxLayout(self)
        intro = QtWidgets.QLabel(
            self.tr(
                "This setup uses datasets that are not available. Choose the "
                "dataset that replaces each one, then check the band used by "
                "each reference. Bands are suggested by matching their name, "
                "year, type and units, because job IDs and band numbers change "
                "when a dataset is republished."
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.groups = []
        groups = {}
        for reference in references:
            groups.setdefault(reference["job_id"], []).append(reference)
        for job_id, group_references in groups.items():
            box = QtWidgets.QGroupBox(self.tr("Missing dataset %s") % job_id)
            form = QtWidgets.QFormLayout(box)
            dataset_combo = QtWidgets.QComboBox()
            dataset_combo.addItem(self.tr("Do not reassign"), None)
            ranked = sorted(
                range(len(self.candidates)),
                key=lambda index: self._rank(group_references, index),
                reverse=True,
            )
            for index in ranked:
                job = self.candidates[index][0]
                dataset_combo.addItem(job.task_name or str(job.id), index)
            if ranked and self._rank(group_references, ranked[0])[0] > 0:
                dataset_combo.setCurrentIndex(1)
            form.addRow(self.tr("Replacement dataset"), dataset_combo)
            rows = []
            for reference in group_references:
                band_combo = QtWidgets.QComboBox()
                status = QtWidgets.QLabel()
                status.setWordWrap(True)
                row = QtWidgets.QVBoxLayout()
                row.addWidget(band_combo)
                row.addWidget(status)
                form.addRow(reference["label"], row)
                band_combo.currentIndexChanged.connect(
                    lambda _index, r=reference, c=band_combo, s=status: (
                        self._update_status(r, c, s)
                    )
                )
                rows.append((reference, band_combo, status))
            dataset_combo.currentIndexChanged.connect(
                lambda _index, c=dataset_combo, r=rows: self._populate_bands(c, r)
            )
            self._populate_bands(dataset_combo, rows)
            layout.addWidget(box)
            self.groups.append((dataset_combo, rows))
        layout.addStretch()
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(
            self.tr("Reassign")
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(720, 200 + 120 * len(references))

    def _rank(self, references, index):
        """Rank by exact matches, then name matches, then recency."""
        job, bands = self.candidates[index]
        matches = [best_band_match(reference, bands)[1] for reference in references]
        start = getattr(job, "start_date", None)
        return (
            sum(differences is not None for differences in matches),
            sum(differences == [] for differences in matches),
            start.timestamp() if hasattr(start, "timestamp") else 0,
        )

    def _populate_bands(self, dataset_combo, rows):
        index = dataset_combo.currentData()
        bands = self.candidates[index][1] if index is not None else []
        for reference, band_combo, status in rows:
            band_combo.blockSignals(True)
            band_combo.clear()
            band_combo.addItem(self.tr("Do not reassign"), None)
            for band_number, band in enumerate(bands):
                if reference["kind"] == "land_cover" and not band["land_cover"]:
                    continue
                band_combo.addItem(band["label"], band_number)
            best, _differences = best_band_match(reference, bands)
            if best is not None:
                band_combo.setCurrentIndex(band_combo.findData(bands.index(best)))
            band_combo.setEnabled(index is not None)
            band_combo.blockSignals(False)
            self._update_status(reference, band_combo, status)

    def _selected_band(self, band_combo):
        for dataset_combo, rows in self.groups:
            if any(combo is band_combo for _reference, combo, _status in rows):
                index = dataset_combo.currentData()
                number = band_combo.currentData()
                if index is None or number is None:
                    return None
                return self.candidates[index][1][number]
        return None

    def _update_status(self, reference, band_combo, status):
        expected = reference.get("band_name") or self.tr("unknown band")
        year = (reference.get("band_metadata") or {}).get("year")
        expected += f" ({year})" if year else ""
        band = self._selected_band(band_combo)
        if band is None:
            status.setText(self.tr("Expected: %s. Not reassigned.") % expected)
            return
        differences = descriptor_differences(reference, band)
        if differences == []:
            status.setText(self.tr("Matches %s.") % expected)
        elif differences is None:
            status.setText(
                self.tr("Check: expected %s; the selected band has another name.")
                % expected
            )
        else:
            status.setText(
                self.tr("Check: %s differs from the expected %s.")
                % (", ".join(differences), expected)
            )

    def assignments(self) -> list:
        """Return ``(reference, band)`` for every reassigned reference."""
        result = []
        for _dataset_combo, rows in self.groups:
            for reference, band_combo, _status in rows:
                band = self._selected_band(band_combo)
                if band is not None:
                    result.append((reference, band))
        return result


def add_value_layer_to_map(layer: dict, parent=None) -> bool:
    """Add the band or dataset behind a value layer to the QGIS map."""
    from te_schemas.results import Band as JobBand

    from . import layers

    job = find_value_layer_job(layer)
    if job is not None and is_planning_input(job):
        return add_input_to_map(job, parent)
    band = value_layer_band(job, layer) if job is not None else None
    if band is not None and layers.add_layer(
        str(band.path), band.band_index, JobBand.Schema().dump(band.band_info)
    ):
        return True
    QtWidgets.QMessageBox.critical(
        parent,
        _tr("Cannot add dataset to map"),
        _tr("The data used by value layer '%s' is unavailable.")
        % (layer.get("name") or layer.get("id")),
    )
    return False


def choose_value_source(parent=None):
    """Let the user pick a dataset for a value layer.

    Returns ``(job, band)``, where ``band`` is a ``data_io.Band`` for bands of
    Trends.Earth results and None for imported planning inputs, or None when
    cancelled.
    """
    from te_schemas.results import VectorResults

    from .areaofinterest import try_prepare_area_of_interest
    from .data_io import _dataset_footprint_coverage, _get_usable_bands

    aoi = try_prepare_area_of_interest(use_cache=False)
    if aoi is None:
        QtWidgets.QMessageBox.information(
            parent,
            _tr("No area selected"),
            _tr("Select an area of interest before choosing a dataset."),
        )
        return None
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(_tr("Choose value layer data"))
    layout = QtWidgets.QVBoxLayout(dialog)
    tree = QtWidgets.QTreeWidget()
    tree.setHeaderLabels([_tr("Dataset"), _tr("Band / year")])
    tree.setMinimumWidth(680)
    layout.addWidget(tree)
    sources = []

    def add_group(title):
        group = QtWidgets.QTreeWidgetItem([title])
        tree.addTopLevelItem(group)
        group.setExpanded(True)
        return group

    imported_group = add_group(_tr("Imported LDN planning datasets"))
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
            coverage = vector_footprint_coverage(aoi, vector_result)
        if coverage is None or coverage < 0.99:
            continue
        item = QtWidgets.QTreeWidgetItem(
            [input_display_name(job), _tr("Raster or vector")]
        )
        imported_group.addChild(item)
        sources.append((job, None))
        item.setData(0, QtCore.Qt.ItemDataRole.UserRole, len(sources) - 1)

    land_cover_group = add_group(_tr("Land cover (values per class)"))
    other_group = add_group(_tr("Other Trends.Earth datasets"))
    for band in _get_usable_bands(band_name="any", aoi=aoi):
        if is_planning_input(band.job):
            continue
        band_name = band.band_info.name.casefold()
        metadata = band.band_info.metadata or {}
        is_land_cover = (
            band_name.startswith("land cover")
            and not any(
                excluded in band_name for excluded in ("transition", "degradation")
            )
            and metadata.get("nesting")
        )
        year = metadata.get("year")
        item = QtWidgets.QTreeWidgetItem(
            [
                band.job.task_name or str(band.job.id),
                f"{band.band_info.name} ({year})" if year else band.band_info.name,
            ]
        )
        (land_cover_group if is_land_cover else other_group).addChild(item)
        sources.append((band.job, band))
        item.setData(0, QtCore.Qt.ItemDataRole.UserRole, len(sources) - 1)

    chosen = {}

    def import_new():
        import_dialog = DlgImportPlanningInput(dialog)
        if (
            import_dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
            and import_dialog.job
        ):
            chosen["source"] = (import_dialog.job, None)
            if (
                QtWidgets.QMessageBox.question(
                    dialog,
                    _tr("Add imported dataset to map"),
                    _tr("Would you like to add this dataset to the map now?"),
                )
                == QtWidgets.QMessageBox.StandardButton.Yes
            ):
                add_input_to_map(import_dialog.job, dialog)
            dialog.accept()

    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.StandardButton.Ok
        | QtWidgets.QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(
        _tr("Choose dataset")
    )
    import_button = buttons.addButton(
        _tr("Import new dataset..."), QtWidgets.QDialogButtonBox.ButtonRole.ActionRole
    )
    import_button.clicked.connect(import_new)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    for group in (imported_group, land_cover_group, other_group):
        if group.childCount():
            tree.setCurrentItem(group.child(0))
            break
    tree.itemDoubleClicked.connect(lambda *_: dialog.accept())
    dialog.resize(780, 460)
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    if "source" in chosen:
        return chosen["source"]
    item = tree.currentItem()
    index = item.data(0, QtCore.Qt.ItemDataRole.UserRole) if item else None
    if index is None:
        return None
    return sources[int(index)]


class DlgImportPlanningInput(QtWidgets.QDialog):
    """Import a planning input once, with discovered structure and provenance."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Import custom LDN planning dataset"))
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
                "by every value layer and plan that references it; missing "
                "entries are recorded as 'Not specified' in reports."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(620, 420)

    def _browse(self):
        from .ldn_planning_actions import choose_input_files

        path = choose_input_files(
            self,
            self.tr("LDN planning input"),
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
                            "as value layers."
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


class DlgValueLayer(QtWidgets.QDialog):
    """Define how one band or numeric field gives a value per hectare.

    Bands and numeric fields are looked up from the dataset; categories are
    discovered from the data (or the land-cover legend) and given values in a
    table, never JSON.
    """

    def __init__(self, job, parent=None, layer=None, source_band=None):
        super().__init__(parent)
        self.job = job
        self.layer = None
        self.source_band = source_band
        self.existing = copy.deepcopy(layer) if layer else None
        self.land_cover_nesting = None
        self.land_cover_classes = {}
        self.category_info = {}
        self.setWindowTitle(
            self.tr("Edit value layer") if layer else self.tr("New value layer")
        )
        if source_band is None and layer and not is_planning_input(job):
            source_band = value_layer_band(job, layer)
            self.source_band = source_band
        if source_band is None and not is_planning_input(job):
            raise ValueError(
                self.tr("The band used by this value layer is no longer available.")
            )
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setPlaceholderText(self.tr("e.g. Soil organic carbon"))
        form.addRow(self.tr("Name"), self.name_edit)
        form.addRow(self.tr("Dataset"), QtWidgets.QLabel(job.task_name or str(job.id)))

        self.kind = "raster" if source_band is not None else input_kind(job)
        self.band_combo = QtWidgets.QComboBox()
        self.field_combo = QtWidgets.QComboBox()
        if source_band is not None:
            self.band_combo.addItem(
                self.tr("Band %d — %s")
                % (source_band.band_index, source_band.band_info.name),
                source_band.band_index,
            )
            self.band_combo.setEnabled(False)
            form.addRow(self.tr("Raster band"), self.band_combo)
            self.land_cover_nesting = (source_band.band_info.metadata or {}).get(
                "nesting"
            )
            if not self.name_edit.text():
                self.name_edit.setText(source_band.band_info.name)
        elif self.kind == "raster":
            bands = job.params.get("band_info")
            if not bands:
                raster = inspect_source(input_path(job))["raster"]
                bands = raster["bands"] if raster else []
            if not bands:
                raise ValueError(
                    self.tr("The planning input has no readable raster bands.")
                )
            self._input_bands = bands
            for band in bands:
                self.band_combo.addItem(
                    self.tr("Band %d — %s (%s)")
                    % (band["band_index"], band["description"], band["data_type"]),
                    band["band_index"],
                )
            form.addRow(self.tr("Raster band"), self.band_combo)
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
        if self.land_cover_nesting:
            from te_algorithms.gdal.land_deg.ldn_value_layers import (
                land_cover_legend_classes,
            )

            self.land_cover_classes = {
                item["code"]: item
                for item in land_cover_legend_classes(self.land_cover_nesting)
            }

        self.kind_combo = QtWidgets.QComboBox()
        for label, value in (
            (self.tr("Amount per hectare (e.g. t C/ha)"), "density_per_ha"),
            (self.tr("Score per hectare (unitless index)"), "score"),
            (self.tr("Categories with a value per hectare"), "categorical"),
        ):
            self.kind_combo.addItem(label, value)
        if self.land_cover_nesting:
            self.kind_combo.setCurrentIndex(self.kind_combo.findData("categorical"))
            self.kind_combo.setEnabled(False)
        form.addRow(self.tr("Values are"), self.kind_combo)
        self.unit_edit = QtWidgets.QLineEdit()
        self.unit_edit.setPlaceholderText(self.tr("e.g. t C"))
        self.unit_edit.setToolTip(
            self.tr(
                "Unit of a total. Pixel values are per hectare, so t C/ha "
                "gives totals in t C."
            )
        )
        form.addRow(self.tr("Unit of totals"), self.unit_edit)
        self.bins = QtWidgets.QSpinBox()
        self.bins.setRange(2, 1024)
        self.bins.setValue(32)
        self.bins.setToolTip(
            self.tr(
                "Maximum number of quantile classes used for this layer in the "
                "optimization model. Adding other layers does not reduce this "
                "count. More classes give finer choices but make the model larger. "
                "Layers with fewer distinct values need fewer classes."
            )
        )
        form.addRow(self.tr("Value classes"), self.bins)
        layout.addLayout(form)

        self.continuous_box = QtWidgets.QGroupBox(self.tr("Values"))
        continuous_form = QtWidgets.QFormLayout(self.continuous_box)
        observed = QtWidgets.QPushButton(self.tr("Show value range..."))
        observed.clicked.connect(self._use_observed_range)
        continuous_form.addRow(observed)
        self.stats_label = QtWidgets.QLabel(
            self.tr(
                "Raw values are used as they are. Pixels with no data are "
                "ineligible wherever a target or objective uses this layer. Finer "
                "data are "
                "averaged onto the planning grid."
            )
        )
        self.stats_label.setWordWrap(True)
        continuous_form.addRow(self.stats_label)
        self.histogram_label = QtWidgets.QLabel("")
        font = self.histogram_label.font()
        font.setFamily("monospace")
        self.histogram_label.setFont(font)
        continuous_form.addRow(self.histogram_label)
        layout.addWidget(self.continuous_box)

        self.categorical_box = QtWidgets.QGroupBox(self.tr("Value of each category"))
        categorical_layout = QtWidgets.QVBoxLayout(self.categorical_box)
        if not self.land_cover_nesting:
            discover = QtWidgets.QPushButton(self.tr("Discover categories from data"))
            discover.clicked.connect(self._discover_categories)
            categorical_layout.addWidget(discover)
        bulk_actions = QtWidgets.QHBoxLayout()
        set_all = QtWidgets.QPushButton(self.tr("Set all values..."))
        set_all.clicked.connect(self._set_all_category_values)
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
                self.tr("Value per ha"),
                self.tr("No data"),
            ]
        )
        header = self.category_table.horizontalHeader()
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for column in (0, 2, 3):
            header.setSectionResizeMode(
                column, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
            )
        categorical_layout.addWidget(self.category_table)
        self.category_note = QtWidgets.QLabel(
            self.tr(
                "Categories marked 'No data', and codes not listed, have no "
                "value: those pixels are ineligible wherever a target or "
                "objective uses this layer. To keep interventions out of a category everywhere, "
                "use the plan's exclusions instead."
            )
        )
        self.category_note.setWordWrap(True)
        categorical_layout.addWidget(self.category_note)
        layout.addWidget(self.categorical_box)

        self.kind_combo.currentIndexChanged.connect(self._update_kind)
        self._update_kind()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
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
        if layer:
            self._load(layer)

    def _update_kind(self):
        categorical = self.kind_combo.currentData() == "categorical"
        self.continuous_box.setVisible(not categorical)
        self.categorical_box.setVisible(categorical)

    def _path(self) -> str:
        if self.source_band is not None:
            return str(self.source_band.path)
        return input_path(self.job)

    def _selected_band(self) -> int:
        band = self.band_combo.currentData()
        if band is None:
            raise ValueError(self.tr("Choose an available raster band."))
        return int(band)

    def _selected_field(self) -> str:
        return str(self.field_combo.currentData() or "")

    def _use_observed_range(self):
        try:
            path = self._path()
            if self.kind == "raster":
                stats = observed_band_stats(path, self._selected_band())
                sample = sampled_raster_values(path, self._selected_band())
            else:
                stats = observed_field_stats(path, self._selected_field())
                sample = sampled_field_values(path, self._selected_field())
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Cannot read values"), str(exc)
            )
            return
        sampled = (
            self.tr("sampled statistics")
            if stats.get("sampled")
            else self.tr("exact statistics")
        )
        self.stats_label.setText(
            self.tr("Observed range %g to %g (mean %g; %s, whole dataset).")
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
                self._path(),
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
                    "be unsuitable as a categorical layer"
                )
                % MAX_DISCOVERED_CATEGORIES
            )
        if notes:
            self.category_note.setText(
                self.tr(
                    "Note: %s. Codes not listed here have no value; those "
                    "pixels are ineligible wherever a target or objective uses "
                    "this layer."
                )
                % "; ".join(notes)
            )

    def _raster_category_info(self, codes: dict) -> dict:
        from osgeo import gdal

        dataset = gdal.Open(self._path(), gdal.GA_ReadOnly)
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

    @staticmethod
    def _code(value):
        number = float(value)
        return int(number) if number.is_integer() else number

    def _populate_categories(
        self,
        values: dict,
        class_info: dict | None = None,
        nodata: typing.Iterable = (),
    ):
        self.category_table.setRowCount(0)
        values = {self._code(code): value for code, value in values.items()}
        nodata = {self._code(code) for code in nodata}
        codes = set(values) | nodata
        if class_info:
            codes.update(class_info)
        for code in sorted(codes, key=float):
            row = self.category_table.rowCount()
            self.category_table.insertRow(row)
            code_item = QtWidgets.QTableWidgetItem(str(code))
            code_item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            code_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.category_table.setItem(row, 0, code_item)
            info = (class_info or {}).get(code, {})
            label_item = QtWidgets.QTableWidgetItem(
                info.get("name") or self.tr("Category %s") % code
            )
            label_item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            color = QtGui.QColor(info.get("color") or "")
            if color.isValid():
                label_item.setBackground(color)
                label_item.setForeground(contrasting_text_color(color))
            self.category_table.setItem(row, 1, label_item)
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(4)
            spin.setAccessibleName(self.tr("Value for code %s") % code)
            value = values.get(code)
            spin.setValue(float(value) if value is not None else 0.0)
            missing = QtWidgets.QCheckBox()
            missing.setAccessibleName(self.tr("No data for code %s") % code)
            self.category_table.setCellWidget(row, 2, spin)
            self.category_table.setCellWidget(row, 3, centered_widget(missing))
            missing.toggled.connect(
                lambda checked, spin=spin: spin.setEnabled(not checked)
            )
            missing.setChecked(code in nodata)

    def _value_spin(self, row: int) -> QtWidgets.QDoubleSpinBox:
        return self.category_table.cellWidget(row, 2)

    def _nodata_checkbox(self, row: int) -> QtWidgets.QCheckBox:
        return self.category_table.cellWidget(row, 3).findChild(QtWidgets.QCheckBox)

    def _category_values(self) -> dict:
        return {
            self.category_table.item(row, 0).text(): self._value_spin(row).value()
            for row in range(self.category_table.rowCount())
            if not self._nodata_checkbox(row).isChecked()
        }

    def _category_labels(self) -> dict:
        return {
            self.category_table.item(row, 0).text(): self.category_table.item(
                row, 1
            ).text()
            for row in range(self.category_table.rowCount())
        }

    def _set_all_category_values(self):
        value, accepted = QtWidgets.QInputDialog.getDouble(
            self,
            self.tr("Set all values"),
            self.tr("Value per hectare"),
            1.0,
            -1e9,
            1e9,
            4,
        )
        if not accepted:
            return
        for row in range(self.category_table.rowCount()):
            if not self._nodata_checkbox(row).isChecked():
                self._value_spin(row).setValue(value)

    def _load(self, layer: dict):
        self.name_edit.setText(layer.get("name", ""))
        self.unit_edit.setText(layer.get("unit", ""))
        self.bins.setValue(layer.get("bins", 32))
        if self.kind == "raster":
            index = self.band_combo.findData(int(layer.get("band_index", 1)))
            if index >= 0:
                self.band_combo.setCurrentIndex(index)
        else:
            self.field_combo.setCurrentIndex(
                self.field_combo.findData(layer.get("field") or "")
            )
        index = self.kind_combo.findData(layer.get("kind", "density_per_ha"))
        if index >= 0:
            self.kind_combo.setCurrentIndex(index)
        if layer.get("kind") == "categorical":
            labels = layer.get("category_labels") or {}
            class_info = self.land_cover_classes or {
                self._code(code): {"name": name} for code, name in labels.items()
            }
            values = layer.get("categories") or {}
            nodata = [code for code in labels if code not in values]
            self._populate_categories(values, class_info=class_info, nodata=nodata)

    def _accept(self):
        from te_algorithms.gdal.util import dataset_checksums

        try:
            name = self.name_edit.text().strip()
            if not name:
                raise ValueError(self.tr("Give the value layer a name."))
            kind = self.kind_combo.currentData()
            layer = {
                "id": (self.existing or {}).get("id") or uuid.uuid4().hex[:8],
                "name": name,
                "kind": kind,
                "unit": self.unit_edit.text().strip(),
                "job_id": str(self.job.id),
                "path": self._path(),
                "band_index": self._selected_band() if self.kind == "raster" else 1,
                "field": self._selected_field() if self.kind == "vector" else None,
                "bins": self.bins.value(),
                "categories": None,
                "category_labels": None,
            }
            if self.kind == "vector" and not layer["field"]:
                raise ValueError(self.tr("Choose a numeric field."))
            if self.source_band is not None:
                layer.update(band_descriptor(self.source_band.band_info))
            elif self.kind == "raster":
                layer.update(
                    band_descriptor(
                        next(
                            band
                            for band in self._input_bands
                            if int(band["band_index"]) == layer["band_index"]
                        )
                    )
                )
            if kind == "categorical":
                values = self._category_values()
                if not values:
                    raise ValueError(
                        self.tr("Give at least one category a value per hectare.")
                    )
                if self.land_cover_nesting:
                    from te_algorithms.gdal.land_deg.ldn_value_layers import (
                        land_cover_category_values,
                    )

                    values = land_cover_category_values(self.land_cover_nesting, values)
                layer["categories"] = values
                layer["category_labels"] = self._category_labels()
            layer["checksum"] = (
                source_checksums(self.job)
                if is_planning_input(self.job)
                else dataset_checksums(layer["path"])
            )
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Invalid value layer"), str(exc)
            )
            return
        self.layer = layer
        self.accept()
