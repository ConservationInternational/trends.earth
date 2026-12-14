#!/usr/bin/env python3
"""Create compact, downloadable ANR effectiveness rasters from Zenodo PNV tiles.

Outputs are written next to this script by default (git-ignored) and are
hosted for the documentation at
https://s3.dualstack.us-east-1.amazonaws.com/data.trends.earth/examples/
"""

import argparse
import tempfile
from pathlib import Path

from osgeo import gdal

gdal.UseExceptions()

ZENODO_FILE = "https://zenodo.org/api/records/7428804/files/{filename}/content"
COUNTRIES = {
    "colombia": {
        "tiles": (
            "pnv_pct_30m_tile_-80_-70_5_15.tif",
            "pnv_pct_30m_tile_-70_-60_5_15.tif",
            "pnv_pct_30m_tile_-80_-70_-5_5.tif",
            "pnv_pct_30m_tile_-70_-60_-5_5.tif",
        ),
        "bounds": (-79.0, -4.3, -66.8, 13.4),
    },
    "kenya": {
        "tiles": (
            "pnv_pct_30m_tile_30_40_-5_5.tif",
            "pnv_pct_30m_tile_40_49_-5_5.tif",
            "pnv_pct_30m_tile_30_40_5_15.tif",
            "pnv_pct_30m_tile_40_50_5_15.tif",
        ),
        "bounds": (33.5, -5.0, 42.0, 5.5),
    },
}


def build(country: str, output_dir: Path, resolution: float) -> Path:
    spec = COUNTRIES[country]
    sources = [
        "/vsicurl/" + ZENODO_FILE.format(filename=filename)
        for filename in spec["tiles"]
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{country}-anr-effectiveness.tif"
    with tempfile.TemporaryDirectory(prefix="te-anr-") as temp_dir:
        percentages = Path(temp_dir) / "percentages.tif"
        warped = gdal.Warp(
            str(percentages),
            sources,
            format="GTiff",
            outputBounds=spec["bounds"],
            xRes=resolution,
            yRes=resolution,
            dstSRS="EPSG:4326",
            resampleAlg="average",
            outputType=gdal.GDT_Byte,
            srcNodata=255,
            dstNodata=255,
            multithread=True,
            creationOptions=[
                "COMPRESS=DEFLATE",
                "PREDICTOR=2",
                "TILED=YES",
                "BIGTIFF=IF_SAFER",
            ],
        )
        if warped is None:
            raise RuntimeError(f"Could not warp PNV data for {country}.")
        warped = None

        result = gdal.Translate(
            str(output),
            str(percentages),
            format="COG",
            outputType=gdal.GDT_Float32,
            noData=-9999,
            scaleParams=[[0, 100, 0, 1]],
            creationOptions=[
                "COMPRESS=DEFLATE",
                "PREDICTOR=3",
                "BLOCKSIZE=512",
                "OVERVIEWS=AUTO",
                "RESAMPLING=AVERAGE",
            ],
        )
        if result is None:
            raise RuntimeError(f"Could not create effectiveness raster for {country}.")
        result.SetMetadata(
            {
                "SOURCE": "Williams et al. (2023), Zenodo record 7428804",
                "LICENSE": "CC BY 4.0",
                "VALUE": "Probability of natural regeneration, range 0 to 1",
                "RESOLUTION_DEGREES": str(resolution),
                "CROP_BOUNDS": ",".join(map(str, spec["bounds"])),
            }
        )
        result.FlushCache()
        result = None
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).parent,
    )
    parser.add_argument(
        "--resolution",
        type=float,
        default=0.0025,
        help="Output cell size in degrees (default: about 280 m at the equator).",
    )
    parser.add_argument(
        "countries",
        nargs="*",
        choices=tuple(COUNTRIES),
        default=tuple(COUNTRIES),
    )
    args = parser.parse_args()
    if args.resolution <= 0:
        parser.error("--resolution must be positive.")
    for country in args.countries:
        print(build(country, args.output_dir, args.resolution))


if __name__ == "__main__":
    main()
