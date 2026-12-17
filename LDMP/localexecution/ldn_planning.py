"""Local execution callables for the LDN Planning Tool.

Handlers, one per script:
  - compute_arr_local          (ldn-planning-arr)
  - compute_hotspots_local     (ldn-planning-hotspots)
  - compute_plan_local         (ldn-planning-plan) — optimize + scenario + BAU
  - compute_create_land_types_local (ldn-planning-land-types)

All follow the same signature and mirror localexecution/counterbalancing.py.
"""

import logging
import time
from pathlib import Path

from osgeo import gdal, ogr, osr
from te_algorithms.gdal.land_deg import zones as _zones
from te_algorithms.gdal.land_deg.ldn_planning import (
    compare_plans,
    compute_arr_classification,
    compute_bau_rate,
    compute_hotspots,
    project_scenario_against_bau,
    summarize_land_types,
    validate_plan_comparison_inputs,
)
from te_algorithms.gdal.land_deg.ldn_planning_inputs import area_checksum
from te_algorithms.gdal.land_deg.ldn_planning_report import (
    load_hotspot_zones,
    save_ldn_planning_excel,
    save_ldn_planning_json,
)
from te_algorithms.gdal.util import (
    ContextThreadPoolExecutor,
    checksums_match,
    dataset_checksums,
    geojson_bounds,
)
from te_schemas.aoi import AOI
from te_schemas.results import (
    URI,
    Band,
    DataType,
    Raster,
    RasterFileType,
    RasterResults,
)

from ..jobs.models import Job

logger = logging.getLogger(__name__)


def _planning_region_mask(
    region_id, region, fallback_path, geotransform, projection, cols, rows
):
    from te_algorithms.gdal.land_deg.ldn_planning import (
        _geometry_in_reference_crs,
        _rasterize_aoi_block,
    )

    if region.get("wkt_geometry"):
        geometry = _geometry_in_reference_crs(region, region_id, projection)
        if geometry is None:
            raise ValueError(f"Planning region {region_id!r} has invalid geometry.")
        return _rasterize_aoi_block(
            [geometry], geotransform, projection, 0, 0, cols, rows
        )

    path = region.get("path") or fallback_path
    key_field = region.get("key_field")
    key_value = region.get("key")
    if not path or not key_field or key_value is None:
        raise ValueError(
            f"Planning jurisdiction {region_id!r} has no stable source reference."
        )
    dataset = ogr.Open(str(path), 0)
    if dataset is None:
        raise ValueError(f"Cannot open the jurisdiction source for {region_id!r}.")
    layer = dataset.GetLayer(0)
    if layer is None or layer.GetLayerDefn().GetFieldIndex(key_field) < 0:
        raise ValueError(
            f"Jurisdiction source is missing the stable field {key_field!r}."
        )
    source_srs = layer.GetSpatialRef()
    if source_srs is None:
        raise ValueError(f"Jurisdiction source for {region_id!r} has no CRS.")
    source_srs = source_srs.Clone()
    target_srs = osr.SpatialReference()
    if not projection or target_srs.ImportFromWkt(projection) != 0:
        raise ValueError("ARR raster has no valid CRS.")
    source_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    target_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = (
        osr.CoordinateTransformation(source_srs, target_srs)
        if not source_srs.IsSame(target_srs)
        else None
    )
    geometries = []
    layer.ResetReading()
    for feature in layer:
        value = feature.GetField(key_field)
        if value is None or str(value) != str(key_value):
            continue
        geometry = feature.GetGeometryRef()
        if geometry is None or geometry.IsEmpty():
            continue
        geometry = geometry.Clone()
        if transform is not None and geometry.Transform(transform) != 0:
            raise ValueError(f"Could not transform jurisdiction {region_id!r}.")
        geometries.append(geometry)
    dataset = None
    if not geometries:
        raise ValueError(
            f"Jurisdiction {region_id!r} is absent from its selected source."
        )
    return _rasterize_aoi_block(geometries, geotransform, projection, 0, 0, cols, rows)


# ---------------------------------------------------------------------------
# Handler 1 — ARR classification
# ---------------------------------------------------------------------------


def compute_arr_local(
    job: Job,
    aoi: AOI,
    job_output_path: Path,
    dataset_output_path: Path,
    progress_callback=None,
    killed_callback=None,
) -> RasterResults:
    """Local handler: Avoid / Reduce / Reverse classification.

    Expected ``job.params`` keys:
        status_layer_path (str): Path to SDG 15.3.1 status raster.
        status_band_index (int): 1-based band index (default 1).
        trajectory_path (str | None): Optional productivity trajectory raster.
        trajectory_band_index (int): Band index for trajectory (default 1).
        risk_layer_path (str | None): Optional risk layer used for classification.
        risk_band_index (int): Band index for risk layer (default 1).
        task_name (str): User-provided task label.
    """
    params = job.params
    if aoi is not None:
        params["aoi_checksum"] = area_checksum(aoi.get_geojson())
    status_checksums = dataset_checksums(params["status_layer_path"])
    if params.get("status_input_checksums") and not checksums_match(
        params["status_input_checksums"], status_checksums
    ):
        raise ValueError("The ARR status input changed since this job was saved.")
    risk_path = params.get("risk_layer_path")
    risk_checksums = dataset_checksums(risk_path) if risk_path else None
    arr_path = str(job_output_path.with_suffix("")) + "_arr.tif"

    summary, arr_raster_path = compute_arr_classification(
        status_path=params["status_layer_path"],
        status_band_index=params.get("status_band_index", 1),
        output_path=arr_path,
        trajectory_path=params.get("trajectory_path"),
        trajectory_band_index=params.get("trajectory_band_index", 1),
        risk_layer_path=params.get("risk_layer_path"),
        risk_band_index=params.get("risk_band_index", 1),
        risk_threshold=params.get("risk_threshold", 0),
        status_type=params.get("status_type", "auto"),
        aoi=aoi,
        progress_callback=lambda p: (
            progress_callback(p * 0.85) if progress_callback else None
        ),
        killed_callback=killed_callback,
    )
    if dataset_checksums(params["status_layer_path"]) != status_checksums:
        raise ValueError("The ARR status input changed during classification.")
    params["status_input_checksums"] = status_checksums
    if risk_path:
        if dataset_checksums(risk_path) != risk_checksums:
            raise ValueError("The ARR risk input changed during classification.")
        params["risk_input_checksums"] = risk_checksums

    # Reports
    excel_path = job_output_path.parent / f"{job_output_path.stem}_arr.xlsx"
    json_path = job_output_path.parent / f"{job_output_path.stem}_arr.json"
    save_ldn_planning_excel(excel_path, arr_summary=summary)
    report_data = save_ldn_planning_json(
        json_path, task_name=params.get("task_name", "LDN ARR"), arr_summary=summary
    )

    if progress_callback:
        progress_callback(100.0)

    year_initial = params.get("year_initial")
    year_final = params.get("year_final")

    job.results = RasterResults(
        name="ldn-planning-arr",
        uri=URI(uri=Path(arr_raster_path)),
        rasters={
            DataType.INT16.value: Raster(
                uri=URI(uri=Path(arr_raster_path)),
                bands=[
                    Band(
                        name="LDN Planning - Avoid/Reduce/Reverse",
                        metadata={
                            "arr": True,
                            "year_initial": year_initial,
                            "year_final": year_final,
                        },
                    ),
                    Band(
                        name="LDN Planning - ARR Assignment Reason",
                        no_data_value=255,
                        metadata={
                            "arr_reason": True,
                            "reason_codes": summary["reason_codes"],
                        },
                    ),
                ],
                datatype=DataType.INT16,
                filetype=RasterFileType.GEOTIFF,
            ),
        },
        data={"report": report_data},
    )
    return job.results


# ---------------------------------------------------------------------------
# Handler 2 — Hotspot prioritization
# ---------------------------------------------------------------------------


def compute_hotspots_local(
    job: Job,
    aoi: AOI,
    job_output_path: Path,
    dataset_output_path: Path,
    progress_callback=None,
    killed_callback=None,
) -> RasterResults:
    """Local handler: degradation hotspot prioritization.

    Expected ``job.params`` keys:
        status_layer_path (str): SDG 15.3.1 status raster.
        status_band_index (int): Band index (default 1).
        status_type (str): Declared 3-class or 7-class encoding.
        zones_path (str | None): Zones vector layer; if None a fishnet is used.
        grid_size_km (float): Fishnet cell size in km (default 50).
        task_name (str): User label.
    """
    params = job.params
    vec_path = str(job_output_path.with_suffix("")) + "_hotspots.gpkg"
    ras_path = str(job_output_path.with_suffix("")) + "_hotspots_rank.tif"

    summary, vector_path, _ = compute_hotspots(
        status_path=params["status_layer_path"],
        status_band_index=params.get("status_band_index", 1),
        status_type=params.get("status_type", "auto"),
        zones_path=params.get("zones_path"),
        grid_size_km=float(params.get("grid_size_km", 25.0)),
        output_vector_path=vec_path,
        output_raster_path=ras_path,
        progress_callback=lambda p: (
            progress_callback(p * 0.9) if progress_callback else None
        ),
        killed_callback=killed_callback,
    )

    excel_path = job_output_path.parent / f"{job_output_path.stem}_hotspots.xlsx"
    json_path = job_output_path.parent / f"{job_output_path.stem}_hotspots.json"

    save_ldn_planning_excel(excel_path, hotspot_zones=load_hotspot_zones(vector_path))
    report_data = save_ldn_planning_json(
        json_path,
        task_name=params.get("task_name", "LDN Hotspots"),
        hotspot_summary=summary,
    )

    if progress_callback:
        progress_callback(100.0)

    year_initial = params.get("year_initial")
    year_final = params.get("year_final")

    job.results = RasterResults(
        name="ldn-planning-hotspots",
        uri=URI(uri=Path(ras_path)),
        rasters={
            DataType.INT16.value: Raster(
                uri=URI(uri=Path(ras_path)),
                bands=[
                    Band(
                        name="LDN Planning - Degradation Hotspots",
                        metadata={
                            "hotspot_pct": True,
                            "year_initial": year_initial,
                            "year_final": year_final,
                        },
                    )
                ],
                datatype=DataType.INT16,
                filetype=RasterFileType.GEOTIFF,
            ),
        },
        data={"report": report_data, "vector_path": vector_path},
    )
    return job.results


# ---------------------------------------------------------------------------
# Handler 3 — Optimized plan
# ---------------------------------------------------------------------------


def compute_plan_local(
    job: Job,
    aoi: AOI,
    job_output_path: Path,
    dataset_output_path: Path,
    progress_callback=None,
    killed_callback=None,
) -> RasterResults:
    """Optimize interventions, apply the allocation, and compare it with BAU."""
    import numpy as np
    from te_algorithms.gdal.land_deg import ldn_optimization
    from te_algorithms.gdal.land_deg.ldn_planning import (
        _aligned_band,
        _compute_pixel_areas_km2,
        apply_allocation_scenario,
    )

    params = job.params
    input_keys = (
        "arr_layer_path",
        "status_baseline_path",
        "status_reporting_path",
        "land_type_path",
        "scope_land_cover_path",
        "jurisdictions_path",
        "admin_jurisdictions_path",
        "risk_raster_path",
    )
    input_paths = {key: params[key] for key in input_keys if params.get(key)}
    intervention_cost_paths = {
        row["id"]: row["cost_raster_path"]
        for row in params.get("interventions", [])
        if row.get("cost_raster_path")
    }
    intervention_effectiveness_paths = {
        row["id"]: row["effectiveness_raster_path"]
        for row in params.get("interventions", [])
        if row.get("effectiveness_raster_path")
    }
    input_paths.update(
        {
            f"intervention_cost_{intervention_id}": path
            for intervention_id, path in intervention_cost_paths.items()
        }
    )
    input_paths.update(
        {
            f"intervention_effectiveness_{intervention_id}": path
            for intervention_id, path in intervention_effectiveness_paths.items()
        }
    )
    input_paths.update(
        {
            f"region_source_{index}": path
            for index, path in enumerate(params.get("region_source_paths") or [])
        }
    )
    value_layer_specs = params.get("value_layers") or []
    input_paths.update(
        {
            f"value_layer_{layer['id']}": layer["path"]
            for layer in value_layer_specs
            if layer.get("path")
        }
    )
    input_checksums = {
        key: dataset_checksums(path) for key, path in input_paths.items()
    }
    if params.get("input_checksums") and not checksums_match(
        params["input_checksums"], input_checksums
    ):
        raise ValueError("Plan inputs changed before optimization started.")
    params["input_checksums"] = input_checksums
    validate_plan_comparison_inputs(params)
    arr_path = params["arr_layer_path"]
    arr_band_index = params.get("arr_band_index", 1)
    arr_ds = gdal.Open(arr_path)
    if arr_ds is None:
        raise RuntimeError(f"Cannot open ARR raster: {arr_path}")
    arr_band = arr_ds.GetRasterBand(arr_band_index)
    if arr_band is None:
        raise RuntimeError(f"ARR band {arr_band_index} is missing.")
    arr = arr_band.ReadAsArray().astype(np.int16)
    rows, cols = arr.shape
    geotransform = arr_ds.GetGeoTransform()
    projection = arr_ds.GetProjection()
    pixel_areas = _compute_pixel_areas_km2(geotransform, 0, rows, cols, projection)
    land_type_labels = {
        int(key): value for key, value in (params.get("land_type_labels") or {}).items()
    }

    if params.get("land_type_path"):
        from te_algorithms.gdal.land_deg import zones

        land_types = zones.align_raster_to_ref(
            params["land_type_path"],
            params.get("land_type_band_index", 1),
            geotransform,
            projection,
            cols,
            rows,
        )
        _land_ds, land_band = _aligned_band(
            params["land_type_path"], params.get("land_type_band_index", 1), arr_ds
        )
        land_type_nodata = land_band.GetNoDataValue()
    else:
        land_types = np.ones(arr.shape, dtype=np.int16)
        land_type_nodata = None

    scope_land_cover = None
    if params.get("scope_land_cover_path"):
        scope_cover_index = int(params.get("scope_land_cover_band_index", 1))
        _scope_cover_ds, scope_cover_band = _aligned_band(
            params["scope_land_cover_path"], scope_cover_index, arr_ds
        )
        scope_land_cover = scope_cover_band.ReadAsArray()

    referenced_value_layers = [
        str(goal["value_layer_id"])
        for goal in params.get("goals", [])
        if goal.get("value_layer_id")
    ]
    value_layers = None
    if referenced_value_layers:
        from te_algorithms.gdal.land_deg.ldn_value_layers import read_value_layers

        value_layers = read_value_layers(
            value_layer_specs, arr_ds, referenced_value_layers
        )

    region_masks = {}
    regions = params.get("regions") or {}
    exclusions = params.get("exclusions") or {}
    requested_region_ids = {
        str(region_id)
        for row in [
            *params.get("interventions", []),
            *params.get("goals", []),
            exclusions,
        ]
        for region_id in row.get("region_ids") or []
    }
    for region_id in requested_region_ids:
        region = regions.get(region_id)
        if region is None:
            raise ValueError(f"Planning region {region_id!r} is unavailable.")
        if not isinstance(region, dict):
            raise TypeError(f"Planning region {region_id!r} is malformed.")
        boundary_path = (
            params.get("admin_jurisdictions_path")
            if region.get("source") == "admin"
            else params.get("jurisdictions_path")
        )
        region_masks[region_id] = _planning_region_mask(
            region_id,
            region,
            boundary_path,
            geotransform,
            projection,
            cols,
            rows,
        )
    exclusion_mask = ldn_optimization.compile_exclusion_mask(
        exclusions, arr.shape, region_masks, scope_land_cover
    )

    risk_path = params.get("risk_raster_path")
    risk_values = None
    if risk_path:
        _risk_ds, risk_band = _aligned_band(
            risk_path, params.get("risk_raster_band_index", 1), arr_ds
        )
        risk_values = risk_band.ReadAsArray().astype(np.float64)
        risk_nodata = risk_band.GetNoDataValue()
        if risk_nodata is not None:
            risk_values[risk_values == risk_nodata] = np.nan
    settings = params.get("optimization_settings") or {}
    intervention_costs = {}
    intervention_effectiveness = {}
    intervention_by_id = {row["id"]: row for row in params.get("interventions", [])}
    for intervention_id, cost_path in intervention_cost_paths.items():
        band_index = int(intervention_by_id[intervention_id].get("cost_raster_band", 1))
        _cost_ds, cost_band = _aligned_band(cost_path, band_index, arr_ds)
        costs = cost_band.ReadAsArray().astype(np.float64)
        cost_nodata = cost_band.GetNoDataValue()
        if cost_nodata is not None:
            costs[costs == cost_nodata] = np.nan
        intervention_costs[intervention_id] = costs
    for intervention_id, effectiveness_path in intervention_effectiveness_paths.items():
        band_index = int(
            intervention_by_id[intervention_id].get("effectiveness_raster_band", 1)
        )
        _effectiveness_ds, effectiveness_band = _aligned_band(
            effectiveness_path, band_index, arr_ds
        )
        effectiveness = effectiveness_band.ReadAsArray().astype(np.float64)
        effectiveness_nodata = effectiveness_band.GetNoDataValue()
        if effectiveness_nodata is not None:
            effectiveness[effectiveness == effectiveness_nodata] = np.nan
        intervention_effectiveness[intervention_id] = effectiveness

    if aoi is not None:
        computed_aoi_checksum = area_checksum(aoi.get_geojson())
        if (
            params.get("aoi_checksum")
            and params["aoi_checksum"] != computed_aoi_checksum
        ):
            raise ValueError("Plan area changed before optimization started.")
        params["aoi_checksum"] = computed_aoi_checksum
    allocation_path = str(job_output_path.with_suffix("")) + "_allocation.tif"
    optimization_report, written_allocation = ldn_optimization.optimize_allocation(
        arr=arr,
        pixel_areas_km2=pixel_areas,
        land_types=land_types,
        land_cover_scope=scope_land_cover,
        value_layers=value_layers,
        value_layer_bins={
            layer["id"]: layer.get("bins", 32)
            for layer in value_layer_specs
            if layer["id"] in (value_layers or {})
        },
        exclusion_mask=exclusion_mask,
        region_masks=region_masks,
        risk_values=risk_values,
        intervention_costs=intervention_costs,
        intervention_effectiveness=intervention_effectiveness,
        interventions=params.get("interventions", []),
        goals=params.get("goals", []),
        settings=settings,
        geotransform=geotransform,
        projection=projection,
        output_path=allocation_path,
        arr_nodata=int(arr_band.GetNoDataValue() or -32768),
        land_type_nodata=land_type_nodata,
        killed_callback=killed_callback,
        progress_callback=lambda pct: (
            progress_callback(pct * 0.6) if progress_callback else None
        ),
    )
    if written_allocation is None:
        raise RuntimeError(
            "The optimization did not find an optimal allocation: "
            f"{optimization_report['status']}: {optimization_report['message']}"
        )
    regions = params.get("regions") or {}
    land_cover_labels = {
        int(code): str(label)
        for code, label in (params.get("scope_land_cover_labels") or {}).items()
    }

    def describe_scope(row):
        region_names = [
            regions.get(region_id, {}).get("name", region_id)
            for region_id in row.get("region_ids") or []
        ]
        land_names = [
            land_type_labels.get(int(code), str(code))
            for code in row.get("land_types") or []
        ]
        cover_names = [
            land_cover_labels.get(int(code), str(code))
            for code in row.get("land_cover_classes") or []
        ]
        summary_parts = region_names or ["Whole area"]
        summary_parts.extend(land_names)
        summary_parts.extend(cover_names)
        return {
            "regions": region_names,
            "land_types": land_names,
            "land_cover_classes": cover_names,
            "summary": " · ".join(summary_parts),
        }

    optimization_report["scope_labels"] = {
        "interventions": {
            row["id"]: {
                "name": row["name"],
                "applies_to": describe_scope(row),
            }
            for row in params.get("interventions", [])
        },
        "goals": {
            row["id"]: {
                "name": row["name"],
                "applies_to": describe_scope(row),
            }
            for row in params.get("goals", [])
        },
    }
    allocation_ds = gdal.Open(written_allocation)
    if allocation_ds is None:
        raise RuntimeError(f"Cannot reopen allocation raster: {written_allocation}")
    allocation_codes = allocation_ds.GetRasterBand(2).ReadAsArray()
    allocation_ds = None
    intervention_codes = optimization_report["allocation"]["intervention_codes"]
    raster_summaries = {}
    for row in params.get("interventions", []):
        intervention_id = row["id"]
        allocated = allocation_codes == int(intervention_codes[intervention_id])
        raster_summaries[intervention_id] = {}
        for key, path_key, band_key, values in (
            (
                "cost",
                "cost_raster_path",
                "cost_raster_band",
                intervention_costs.get(intervention_id),
            ),
            (
                "effectiveness",
                "effectiveness_raster_path",
                "effectiveness_raster_band",
                intervention_effectiveness.get(intervention_id),
            ),
        ):
            path = row.get(path_key)
            if not path:
                continue
            valid = allocated & np.isfinite(values)
            valid_area = float(np.sum(pixel_areas[valid]))
            average = (
                float(np.sum(values[valid] * pixel_areas[valid]) / valid_area)
                if valid_area > 0
                else None
            )
            raster_summaries[intervention_id][key] = {
                "file": Path(path).name,
                "band_index": int(row.get(band_key, 1)),
                "area_weighted_mean_on_allocated_pixels": average,
            }
    optimization_report["intervention_rasters"] = raster_summaries
    for warning in optimization_report.get("warnings") or []:
        logger.warning("LDN planning: %s", warning)
    if optimization_report["status"] == "whole_pixel_gap":
        gaps = [
            row
            for row in optimization_report["allocation"]["goals"]
            if not row["satisfied"]
        ]
        logger.warning(
            "Whole-pixel allocation does not meet all targets: %s",
            ", ".join(row["id"] for row in gaps),
        )

    if progress_callback:
        progress_callback(62.0)
    land_type_labels_json = land_type_labels or None
    bau_kwargs = {
        "status_baseline_path": params["status_baseline_path"],
        "status_baseline_band_index": params.get("status_baseline_band_index", 1),
        "status_reporting_path": params.get("status_reporting_path"),
        "status_reporting_band_index": params.get("status_reporting_band_index", 1),
        "year_initial": params["year_initial"],
        "year_final": params["year_final"],
        "target_year": params["target_year"],
        "zones_path": params.get("jurisdictions_path"),
        "land_type_path": params.get("land_type_path"),
        "land_type_band_index": params.get("land_type_band_index", 1),
        "land_type_labels": land_type_labels_json,
        "status_baseline_type": params.get("status_baseline_type", "auto"),
        "status_reporting_type": params.get("status_reporting_type", "auto"),
        "aoi": aoi,
        "killed_callback": killed_callback,
    }
    scenario_path = str(job_output_path.with_suffix("")) + "_scenario.tif"
    scenario_kwargs = {
        "arr_path": arr_path,
        "arr_band_index": arr_band_index,
        "allocation_path": written_allocation,
        "interventions": params.get("interventions", []),
        "land_type_path": params.get("land_type_path"),
        "land_type_band_index": params.get("land_type_band_index", 1),
        "land_type_labels": land_type_labels,
        "land_cover_path": params.get("scope_land_cover_path"),
        "land_cover_band_index": params.get("scope_land_cover_band_index", 1),
        "zones_path": params.get("jurisdictions_path"),
        "risk_path": risk_path,
        "risk_band_index": params.get("risk_raster_band_index", 1),
        "aoi": aoi,
        "optimization_report": optimization_report,
        "killed_callback": killed_callback,
    }
    optimization_settings = params.get("optimization_settings") or {}
    worker_threads = int(optimization_settings.get("worker_threads", 1))
    if not 1 <= worker_threads <= 16:
        raise ValueError("Parallel analysis tasks must be between 1 and 16.")
    evaluation_timings = {}

    def run_bau(progress=None):
        started = time.monotonic()
        result = compute_bau_rate(**bau_kwargs, progress_callback=progress)
        evaluation_timings["bau_evaluation"] = time.monotonic() - started
        return result

    def run_scenario(progress=None):
        started = time.monotonic()
        result = apply_allocation_scenario(
            **scenario_kwargs, output_path=scenario_path, progress_callback=progress
        )
        evaluation_timings["scenario_evaluation"] = time.monotonic() - started
        return result

    if worker_threads > 1:
        with ContextThreadPoolExecutor(max_workers=2) as executor:
            bau_future = executor.submit(run_bau)
            scenario_future = executor.submit(run_scenario)
            bau_summary = bau_future.result()
            scenario_summary, scenario_raster = scenario_future.result()
        if progress_callback:
            progress_callback(92.0)
    else:
        bau_summary = run_bau(
            progress=lambda pct: (
                progress_callback(62.0 + pct * 0.15) if progress_callback else None
            ),
        )
        if progress_callback:
            progress_callback(77.0)
        scenario_summary, scenario_raster = run_scenario(
            progress=lambda pct: (
                progress_callback(77.0 + pct * 0.15) if progress_callback else None
            ),
        )
    optimization_report.setdefault("runtime_seconds", {}).update(evaluation_timings)
    optimization_report["parallel_analysis_tasks"] = worker_threads > 1
    projection_summary = project_scenario_against_bau(
        bau_summary, scenario_summary, params["target_year"]
    )
    optimization_report["scenario_projection"] = projection_summary
    comparison = compare_plans(params, projection_summary)
    if comparison:
        optimization_report["saved_plan_comparison"] = comparison
    excel_path = job_output_path.parent / f"{job_output_path.stem}_plan.xlsx"
    json_path = job_output_path.parent / f"{job_output_path.stem}_plan.json"
    save_ldn_planning_excel(
        excel_path,
        bau_summary=bau_summary,
        scenario_summary=scenario_summary,
        projection_summary=projection_summary,
        saved_plan_comparison=comparison,
        optimization_summary=optimization_report,
    )
    if any(
        dataset_checksums(path) != input_checksums[key]
        for key, path in input_paths.items()
    ):
        raise ValueError("Plan inputs changed during optimization.")
    extra_data = {"input_checksums": input_checksums}
    if comparison:
        extra_data["saved_plan_comparison"] = comparison
    report_data = save_ldn_planning_json(
        json_path,
        task_name=params.get("task_name", "LDN Plan"),
        bau_summary=bau_summary,
        scenario_summary=scenario_summary,
        projection_summary=projection_summary,
        optimization_summary=optimization_report,
        extra_data=extra_data,
    )
    intervention_codes = optimization_report["allocation"]["intervention_codes"]
    intervention_names = {
        row["id"]: row.get("name") or row["id"]
        for row in params.get("interventions", [])
    }

    job.results = RasterResults(
        name="ldn-planning-plan",
        uri=URI(uri=Path(written_allocation)),
        rasters={
            DataType.INT32.value: Raster(
                uri=URI(uri=Path(written_allocation)),
                bands=[
                    Band(
                        name="LDN Plan - Allocated ARR class",
                        no_data_value=-32768,
                        metadata={"allocation_arr_class": True},
                    ),
                    Band(
                        name="LDN Plan - Intervention ID",
                        no_data_value=-32768,
                        metadata={
                            "interventions": intervention_codes,
                            "intervention_labels": {
                                str(code): intervention_names.get(
                                    intervention_id, intervention_id
                                )
                                for intervention_id, code in intervention_codes.items()
                            },
                        },
                    ),
                    Band(
                        name="LDN Plan - Planning unit treated share (%)",
                        no_data_value=-32768,
                        metadata={"planning_unit_share": True},
                    ),
                ],
                datatype=DataType.INT32,
                filetype=RasterFileType.GEOTIFF,
            ),
            DataType.INT16.value: Raster(
                uri=URI(uri=Path(scenario_raster)),
                bands=[
                    Band(
                        name="LDN Plan - Scenario P(restoration)",
                        metadata={"scenario_p_reverse": True},
                    ),
                    Band(
                        name="LDN Plan - Scenario P(reduction)",
                        metadata={"scenario_p_reduce": True},
                    ),
                    Band(
                        name="LDN Plan - Scenario P(avoidance)",
                        metadata={"scenario_p_avoid": True},
                    ),
                ]
                + (
                    [
                        Band(
                            name="LDN Plan - Assumed scenario land cover",
                            metadata={
                                "scenario_land_cover_transition": True,
                                "class_legend": (
                                    (params.get("scope_land_cover") or {}).get(
                                        "class_legend"
                                    )
                                    or {}
                                ),
                            },
                        )
                    ]
                    if any(
                        row.get("land_cover_transition_to") is not None
                        for row in params.get("interventions", [])
                    )
                    else []
                ),
                datatype=DataType.INT16,
                filetype=RasterFileType.GEOTIFF,
            ),
        },
        data={
            "report": report_data,
            "optimization": optimization_report,
            "bau_summary": bau_summary,
            "projection": projection_summary,
        },
    )
    if progress_callback:
        progress_callback(100.0)
    return job.results


# ---------------------------------------------------------------------------
# Handler 4 — Create Analysis Zones
# ---------------------------------------------------------------------------


def compute_create_land_types_local(
    job: Job,
    aoi: AOI,
    job_output_path: Path,
    dataset_output_path: Path,
    progress_callback=None,
    killed_callback=None,
) -> RasterResults:
    """Local handler: combine categorical rasters into a reusable land types layer.

    Expected ``job.params`` keys:
        raster_paths (list[str]): Categorical rasters to combine.
        band_indices (list[int] | None): Band index per raster (default 1s).
        task_name (str): User label.
    """
    params = job.params
    raster_paths = params["raster_paths"]
    band_indices = params.get("band_indices")
    out_path = str(job_output_path.with_suffix("")) + "_land_types.tif"

    aoi_bounds = None
    if aoi is not None:
        params["aoi_checksum"] = area_checksum(aoi.get_geojson())
        aoi_bounds = geojson_bounds(aoi.get_geojson())
        logger.info(
            "Define Land Types: AOI clip bounds (%.4f, %.4f, %.4f, %.4f)",
            *aoi_bounds,
        )

    land_types_raster, labels, layer_names = _zones.create_zones(
        raster_paths=raster_paths,
        output_path=out_path,
        band_indices=band_indices,
        aoi_bounds=aoi_bounds,
        progress_callback=progress_callback,
        killed_callback=killed_callback,
    )

    zones_key = _zones.read_zones_key(land_types_raster)
    if zones_key is None:
        raise RuntimeError(
            f"The land types key for {land_types_raster} could not be read."
        )
    land_types_key = {
        "description": (
            "Maps each land type id to the combination of source-raster class "
            "values and, where a class key file was found, class names."
        ),
        "layer_names": layer_names,
        "class_keys": zones_key.get("class_keys", []),
        "units": zones_key["units"],
    }

    summary = summarize_land_types(
        land_types_raster,
        labels,
        layer_names,
        class_values={
            int(zid): unit["values"] for zid, unit in zones_key["units"].items()
        },
    )
    report_base = job_output_path.parent / f"{job_output_path.stem}_land_types"
    save_ldn_planning_excel(
        report_base.parent / f"{report_base.name}.xlsx", land_types_summary=summary
    )
    report = save_ldn_planning_json(
        report_base.parent / f"{report_base.name}.json",
        task_name=params.get("task_name", "LDN land types"),
        land_types_summary=summary,
    )

    if progress_callback:
        progress_callback(100.0)

    job.results = RasterResults(
        name="ldn-planning-land-types",
        uri=URI(uri=Path(land_types_raster)),
        rasters={
            DataType.INT32.value: Raster(
                uri=URI(uri=Path(land_types_raster)),
                bands=[
                    Band(
                        name="LDN Planning - Land Types",
                        no_data_value=0,
                        metadata={
                            "land_types": True,
                            "n_land_types": len(labels),
                            "layer_names": layer_names,
                            "land_type_labels": {
                                str(zid): label for zid, label in sorted(labels.items())
                            },
                        },
                    ),
                ],
                datatype=DataType.INT32,
                filetype=RasterFileType.GEOTIFF,
            ),
        },
        data={"land_types_key": land_types_key, "report": report},
    )
    return job.results
