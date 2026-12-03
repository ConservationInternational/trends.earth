"""SDG 15.3.1 land degradation of the restoration sites functionality."""

import math
import uuid
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.core import QgsGeometry

from ...summary import calc_cell_area
from .spatial import _distance_area, in_scope

# SDG 15.3.1 sub-indicator layers, their labels
LAND_DEGRADATION_LAYERS = {
    "land_cover": "Land cover",
    "soil_organic_carbon": "Soil organic carbon",
    "productivity": "Productivity",
}
# Population layers, people per hectare, counted by the classes of the soil
# organic carbon layer, on its grid
POPULATION_LAYERS = {
    "population_male": "Population (Male)",
    "population_female": "Population (Female)",
}
POPULATION_CLASS_LAYER = "soil_organic_carbon"
# Land cover layers of the initial and final years, with their year
LAND_COVER_LAYERS = {
    "land_cover_initial": "Land cover (initial year)",
    "land_cover_final": "Land cover (final year)",
}
# Classes of the symbology of a SDG 15.3.1 degradation band
DEGRADATION_CLASSES = ("Degradation", "Stable", "Improvement")
# Hectares of the sites without a class: no data, or out of the layer
NO_DATA_CLASS = "No data"
# Classes of the integrated SDG 15.3.1 result of the layers, one out all out
INTEGRATED_CLASSES = ("Improved", "Stable", "Degraded", NO_DATA_CLASS)
# Folder of the GeoTIFF of the cropped degradation bands, one band per
# layer, in the output folder
SDG_OUTPUTS_DIR_NAME = "SDG_Outputs"
SDG_OUTPUTS_FILE_NAME = "SDG_Outputs.tif"
# No data of the cropped bands out of the sites, transparent on the map,
# not the no data of the layers, -32768, kept in the sites, black on the map
CROP_NO_DATA = -32767


def sites_mask(
    sites: dict[tuple[str, int], list[dict]],
    reporting_year: int,
    gef_cp_id: str | None = None,
    country: str | None = None,
    aoi: QgsGeometry | None = None,
) -> QgsGeometry:
    """Union of the sites of the reporting year in the scope and
    cropped by the AOI when one is given."""
    geometries = [
        site["geometry"]
        for (_, year), group in sites.items()
        if year == reporting_year
        for site in group
        if in_scope(site, gef_cp_id, country)
    ]
    if not geometries:
        return QgsGeometry()
    mask = QgsGeometry.unaryUnion([geometry.makeValid() for geometry in geometries])
    if aoi is not None:
        mask = mask.intersection(aoi.makeValid())
    return mask


def _grid(path: str, mask: QgsGeometry) -> tuple[float, float, list[float]]:
    """Pixel size and bounds of the crop."""
    dataset = gdal.Open(path)
    origin_x, x_res, _, origin_y, _, y_res = dataset.GetGeoTransform()
    dataset = None
    x_res, y_res = abs(x_res), abs(y_res)
    bbox = mask.boundingBox()
    return (
        x_res,
        y_res,
        [
            origin_x + math.floor((bbox.xMinimum() - origin_x) / x_res) * x_res,
            origin_y - math.ceil((origin_y - bbox.yMinimum()) / y_res) * y_res,
            origin_x + math.ceil((bbox.xMaximum() - origin_x) / x_res) * x_res,
            origin_y - math.floor((origin_y - bbox.yMaximum()) / y_res) * y_res,
        ],
    )


def _band_description(name: str, layer: dict) -> str:
    """Description of the cropped band of a layer."""
    if name in POPULATION_LAYERS:
        return f"{POPULATION_LAYERS[name]} (people per hectare)"
    if name in LAND_COVER_LAYERS:
        return f"Land cover ({layer['year']})"
    return f"{LAND_DEGRADATION_LAYERS[name]} degradation"


def crop_layers(layers: dict[str, dict], mask: QgsGeometry, output_path: Path) -> Path:
    """Crop layers of each layer."""
    cutline = f"/vsimem/{uuid.uuid4().hex}.geojson"
    gdal.FileFromMemBuffer(
        cutline,
        '{"type": "FeatureCollection", "features": [{"type": "Feature", '
        f'"properties": {{}}, "geometry": {mask.asJson()}}}]}}',
    )
    first = next(iter(layers.values()))
    x_res, y_res, bounds = _grid(first["source"], mask)
    cropped = []
    try:
        for name, layer in layers.items():
            band = f"/vsimem/{uuid.uuid4().hex}_{name}.vrt"
            gdal.Translate(
                band, layer["source"], format="VRT", bandList=[layer["band"]]
            )
            crop = f"/vsimem/{uuid.uuid4().hex}_{name}.tif"
            gdal.Warp(
                crop,
                band,
                format="GTiff",
                cutlineDSName=cutline,
                dstSRS="EPSG:4326",
                outputBounds=bounds,
                xRes=x_res,
                yRes=y_res,
                # The no data of the layer is a value of the sites
                srcNodata="None",
                dstNodata=CROP_NO_DATA,
                outputType=gdal.GDT_Float32,
                resampleAlg=gdal.GRA_NearestNeighbour,
            )
            gdal.Unlink(band)
            cropped.append(crop)

        stack = f"/vsimem/{uuid.uuid4().hex}.vrt"
        gdal.BuildVRT(stack, cropped, separate=True)
        dataset = gdal.Translate(
            str(output_path),
            stack,
            format="GTiff",
            creationOptions=["COMPRESS=LZW"],
        )
        for number, (name, layer) in enumerate(layers.items(), start=1):
            band = dataset.GetRasterBand(number)
            band.SetDescription(_band_description(name, layer))
            band.SetNoDataValue(CROP_NO_DATA)
            band.SetMetadata(
                {"layer": name, "source": layer["source"], "band": str(layer["band"])}
            )
        dataset = None
        gdal.Unlink(stack)
    finally:
        gdal.Unlink(cutline)
        for crop in cropped:
            gdal.Unlink(crop)
    return output_path


def _people_per_hectare(values: np.ndarray, layer: dict) -> np.ndarray:
    """People per hectare of a cropped population band, NaN out of the sites
    and for the no data of the layer."""
    values = values.astype(float)
    values[values == CROP_NO_DATA] = np.nan
    if layer.get("no_data_value") is not None:
        values[values == layer["no_data_value"]] = np.nan
    return values


def _population_by_class(
    population: np.ndarray, soc_values: np.ndarray, row_areas: np.ndarray, layer: dict
) -> dict[str, float]:
    """People of each class of the soil organic carbon layer, No data for
    the people of the sites out of a class."""
    people = np.where(np.isfinite(population), population, 0.0) * row_areas
    classified = np.zeros(soc_values.shape, bool)
    counts = {}
    for name, class_name in zip(
        INTEGRATED_CLASSES[:-1], ("Improvement", "Stable", "Degradation")
    ):
        mask = class_mask(soc_values, layer, class_name)
        classified |= mask
        counts[name] = float(people[mask].sum())
    counts[NO_DATA_CLASS] = float(people[~classified].sum())
    return counts


def _read_bands(path: Path) -> tuple[list[np.ndarray], np.ndarray]:
    """Values of each band of the cropped GeoTIFF, and the hectares of the
    pixels of each row on the WGS84 ellipsoid, as a column."""
    dataset = gdal.Open(str(path))
    _, x_res, _, origin_y, _, y_res = dataset.GetGeoTransform()
    bands = [
        dataset.GetRasterBand(number).ReadAsArray()
        for number in range(1, dataset.RasterCount + 1)
    ]
    dataset = None
    row_areas = np.array(
        [
            calc_cell_area(
                origin_y + row * y_res, origin_y + (row + 1) * y_res, abs(x_res)
            )
            / 10000
            for row in range(bands[0].shape[0])
        ]
    )
    return bands, row_areas[:, None]


def class_mask(values: np.ndarray, layer: dict, class_name: str) -> np.ndarray:
    """Pixels of a class of the symbology of a layer, of its value ranges as
    QGIS draws them: an exact value, or the values above a minimum, or from
    it when min_inclusive, up to a maximum, None for no limit. Never the no
    data of the layer, nor the pixels out of the sites."""
    mask = np.zeros(values.shape, bool)
    for value_range in layer["classes"].get(class_name, []):
        if not isinstance(value_range, dict):
            # An exact value
            value_range = {"min": value_range, "max": value_range}
        in_range = np.ones(values.shape, bool)
        low, high = value_range.get("min"), value_range.get("max")
        if low is not None:
            if value_range.get("min_inclusive", low == high):
                in_range &= values >= low
            else:
                in_range &= values > low
        if high is not None:
            in_range &= values <= high
        mask |= in_range
    mask &= values != CROP_NO_DATA
    if layer.get("no_data_value") is not None:
        mask &= values != layer["no_data_value"]
    return mask


def _class_areas(
    values: np.ndarray, row_areas: np.ndarray, layer: dict
) -> dict[str, float]:
    """Return hectares per class of a band."""
    return {
        class_name: float((class_mask(values, layer, class_name) * row_areas).sum())
        for class_name in DEGRADATION_CLASSES
    }


def _integrated_areas(
    bands: list[np.ndarray], row_areas: np.ndarray, layers: dict[str, dict]
) -> dict[str, float]:
    """Hectares of the classes of the integrated SDG 15.3.1."""
    in_sites = bands[0] != CROP_NO_DATA
    no_data = np.zeros(in_sites.shape, bool)
    degraded = np.zeros(in_sites.shape, bool)
    improved = np.zeros(in_sites.shape, bool)
    for values, layer in zip(bands, layers.values()):
        masks = {name: class_mask(values, layer, name) for name in DEGRADATION_CLASSES}
        no_data |= ~(masks["Degradation"] | masks["Stable"] | masks["Improvement"])
        degraded |= masks["Degradation"]
        improved |= masks["Improvement"]
    classified = in_sites & ~no_data
    masks = {
        "Improved": classified & ~degraded & improved,
        "Stable": classified & ~degraded & ~improved,
        "Degraded": classified & degraded,
    }
    return {name: float((mask * row_areas).sum()) for name, mask in masks.items()}


def _land_degradation_results(
    layers: dict[str, dict],
    population_layers: dict[str, dict],
    bands: dict[str, np.ndarray] | None,
    row_areas: np.ndarray | None,
    total_area: float,
    reporting_year: int,
) -> dict:
    """Hectares of the classes of each degradation layer."""
    areas = {name: dict.fromkeys(DEGRADATION_CLASSES, 0.0) for name in layers}
    integrated = dict.fromkeys(INTEGRATED_CLASSES[:-1], 0.0)
    population = {
        name: dict.fromkeys(INTEGRATED_CLASSES, 0.0) for name in population_layers
    }
    if bands is not None:
        for name, layer in layers.items():
            areas[name] = _class_areas(bands[name], row_areas, layer)
        integrated = _integrated_areas(
            [bands[name] for name in layers], row_areas, layers
        )
        if POPULATION_CLASS_LAYER in layers:
            for name, layer in population_layers.items():
                population[name] = _population_by_class(
                    _people_per_hectare(bands[name], layer),
                    bands[POPULATION_CLASS_LAYER],
                    row_areas,
                    layers[POPULATION_CLASS_LAYER],
                )

    results = {
        "reporting_year": reporting_year,
        "total_area": total_area,
        # One out all out of the layers, the No data hectares of the sites
        # not in a class, zero at least
        "integrated": {
            **integrated,
            NO_DATA_CLASS: max(total_area - sum(integrated.values()), 0.0),
        },
        "layers": {},
        # People by class of the soil organic carbon layer
        "population": {
            name: {
                "label": POPULATION_LAYERS[name],
                "name": layer.get("name"),
                "source": layer["source"],
                "band": layer["band"],
                "people": population[name],
            }
            for name, layer in population_layers.items()
        },
    }
    for name, layer in layers.items():
        classified = sum(areas[name].values())
        results["layers"][name] = {
            "label": LAND_DEGRADATION_LAYERS[name],
            "name": layer.get("name"),
            "source": layer["source"],
            "band": layer["band"],
            "areas": {
                **areas[name],
                NO_DATA_CLASS: max(total_area - classified, 0.0),
            },
        }
    return results


def _land_cover_results(
    layers: dict[str, dict],
    bands: dict[str, np.ndarray] | None,
    row_areas: np.ndarray | None,
    total_area: float,
    reporting_year: int,
) -> dict:
    """Hectares of each class of the symbology of each land cover layer."""
    results = {"reporting_year": reporting_year, "total_area": total_area, "layers": {}}
    for name, layer in layers.items():
        areas = dict.fromkeys(layer["classes"], 0.0)
        if bands is not None:
            areas = {
                class_name: float(
                    (class_mask(bands[name], layer, class_name) * row_areas).sum()
                )
                for class_name in layer["classes"]
            }
        results["layers"][name] = {
            "label": LAND_COVER_LAYERS[name],
            "year": layer["year"],
            "name": layer.get("name"),
            "source": layer["source"],
            "band": layer["band"],
            "areas": {
                **areas,
                NO_DATA_CLASS: max(total_area - sum(areas.values()), 0.0),
            },
        }
    return results


def sdg_output_layers(
    layers: dict[str, dict],
    population_layers: dict[str, dict] | None = None,
    land_cover_layers: dict[str, dict] | None = None,
) -> dict[str, dict]:
    """Layers of the bands of the SDG outputs GeoTIFF."""
    return {
        **layers,
        **((population_layers or {}) if layers else {}),
        **(land_cover_layers or {}),
    }


def calculate_land_degradation(
    layers: dict[str, dict],
    sites: dict[tuple[str, int], list[dict]],
    reporting_year: int,
    output_dir: Path,
    gef_cp_id: str | None = None,
    country: str | None = None,
    aoi: QgsGeometry | None = None,
    population_layers: dict[str, dict] | None = None,
    land_cover_layers: dict[str, dict] | None = None,
) -> tuple[dict | None, dict | None, Path | None]:
    """Calculate land degradation."""
    population_layers = population_layers if layers else {}
    land_cover_layers = land_cover_layers or {}
    output_layers = sdg_output_layers(layers, population_layers, land_cover_layers)
    mask = sites_mask(sites, reporting_year, gef_cp_id, country, aoi)
    total_area = 0.0
    if not mask.isEmpty():
        total_area = _distance_area().measureArea(mask) / 10000

    tif_path = None
    bands = row_areas = None
    if total_area > 0 and output_layers:
        outputs_dir = output_dir / SDG_OUTPUTS_DIR_NAME
        outputs_dir.mkdir(parents=True, exist_ok=True)
        tif_path = crop_layers(output_layers, mask, outputs_dir / SDG_OUTPUTS_FILE_NAME)
        values, row_areas = _read_bands(tif_path)
        bands = dict(zip(output_layers, values))

    land_degradation = None
    if layers:
        land_degradation = _land_degradation_results(
            layers,
            population_layers or {},
            bands,
            row_areas,
            total_area,
            reporting_year,
        )
    land_cover = None
    if land_cover_layers:
        land_cover = _land_cover_results(
            land_cover_layers, bands, row_areas, total_area, reporting_year
        )
    return land_degradation, land_cover, tif_path


def band_info(layer: dict) -> dict:
    """Name, metadata and no data of the band of a cropped layer."""
    info = layer.get("band_info") or {}
    if layer["type"] in POPULATION_LAYERS:
        default_name = POPULATION_LAYERS[layer["type"]]
    elif layer["type"] in LAND_COVER_LAYERS:
        default_name = f"Land cover ({layer['year']})"
    else:
        default_name = f"{LAND_DEGRADATION_LAYERS[layer['type']]} (degradation)"
    return {
        "name": info.get("name") or default_name,
        "metadata": info.get("metadata") or {},
        "no_data_value": CROP_NO_DATA,
    }
