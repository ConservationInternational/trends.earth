"""Satellite imagery under the sites in the maps of the report, the yearly
EOxCloudless Sentinel-2 mosaics of EOX (https://cloudless.eox.at).

Their license requires the attribution of imagery_note() wherever the imagery
is shown: https://cloudless.eox.at/documentation/license"""

from qgis.core import QgsRasterLayer

# Years of the mosaics, a year without a mosaic has no imagery
IMAGERY_YEARS = range(2018, 2026)
IMAGERY_URL = (
    "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-{year}_3857/default/"
    "GoogleMapsCompatible/{{z}}/{{y}}/{{x}}.jpg"
)
# Sentinel-2 is 10 m a pixel, about zoom 14; QGIS enlarges the tiles beyond
IMAGERY_MAX_ZOOM = 14


def imagery_note(years: list[int]) -> str:
    """Attribution of the imagery of the years, and the years without imagery."""
    available = sorted({year for year in years if year in IMAGERY_YEARS})
    missing = sorted({year for year in years if year not in IMAGERY_YEARS})
    notes = []
    if available:
        notes.append(
            "Imagery: EOxCloudless https://cloudless.eox.at by EOX IT Services "
            "GmbH (Contains modified Copernicus Sentinel data "
            f"{', '.join(str(year) for year in available)})."
        )
    if missing:
        notes.append(
            f"No imagery for {', '.join(str(year) for year in missing)}."
        )
    return " ".join(notes)


def imagery_layer(year: int | None) -> QgsRasterLayer | None:
    """XYZ layer of the mosaic of the year, None without a mosaic of the year."""
    if year not in IMAGERY_YEARS:
        return None
    url = IMAGERY_URL.format(year=year)
    layer = QgsRasterLayer(
        f"type=xyz&url={url}&zmin=0&zmax={IMAGERY_MAX_ZOOM}",
        f"Sentinel-2 cloudless {year}",
        "wms",
    )
    return layer if layer.isValid() else None
