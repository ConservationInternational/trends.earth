"""Use the Auspatious SIDS land cover as a GEE source."""

from __future__ import annotations

from te_schemas.land_cover import LCClass, LCLegend, LCLegendNesting

from . import conf

SOURCE_DATASET_CATEGORY = "Land cover"
SOURCE_DATASET_NAME = "Auspatious SIDS LULC v0.3.0 (preliminary, PNG)"
NODATA_CODE = -32768

SOURCE_CLASSES = [
    (1, "Tree cover", "#006400"),
    (2, "Grassland", "#FFFF4C"),
    (3, "Cropland", "#F096FF"),
    (4, "Wetland", "#0096A0"),
    (5, "Built-up", "#FA0000"),
    (6, "Water", "#0064C8"),
    (7, "Other", "#B4B4B4"),
]

# Auspatious class code -> UNCCD class code
SOURCE_TO_UNCCD = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 7, 7: 6}


def get_source_dataset() -> dict:
    """Return the catalog entry for the Auspatious land cover asset."""
    return conf.REMOTE_DATASETS[SOURCE_DATASET_CATEGORY][SOURCE_DATASET_NAME]


def available_years(dataset: dict | None = None) -> list[int]:
    dataset = dataset or get_source_dataset()
    return sorted(int(y) for y in dataset["Available years"])


def missing_years(years, dataset: dict | None = None) -> list[int]:
    """Return the requested years that are not in the asset."""
    available = set(available_years(dataset))
    return sorted({int(y) for y in years} - available)


def source_legend() -> LCLegend:
    return LCLegend(
        name="Auspatious land cover",
        key=[
            LCClass(code=code, name_short=name, name_long=name, color=color)
            for code, name, color in SOURCE_CLASSES
        ],
        nodata=LCClass(
            code=NODATA_CODE, name_short="No data", name_long="No data", color="#000000"
        ),
    )


def build_nesting_to_custom(
    custom_legend: LCLegend, custom_to_ipcc: LCLegendNesting
) -> LCLegendNesting:
    """Nest the Auspatious classes into the custom legend."""
    custom_for_unccd = {}
    for unccd_code, custom_codes in custom_to_ipcc.nesting.items():
        unccd_code = int(unccd_code)
        if unccd_code == NODATA_CODE:
            continue
        custom_for_unccd[unccd_code] = [int(c) for c in custom_codes]

    nesting = {int(c.code): [] for c in custom_legend.key}
    for source_code, unccd_code in SOURCE_TO_UNCCD.items():
        targets = custom_for_unccd.get(unccd_code, [])
        if len(targets) != 1:
            raise ValueError(
                f"UNCCD class {unccd_code} maps to {len(targets)} classes in "
                "the custom land cover legend."
            )
        nesting[targets[0]].append(source_code)
    nesting[NODATA_CODE] = [NODATA_CODE]

    return LCLegendNesting(parent=custom_legend, child=source_legend(), nesting=nesting)


def build_lc_source_payload(
    custom_legend: LCLegend, custom_to_ipcc: LCLegendNesting
) -> dict:
    """Build the ``lc_source`` dict sent in the remote job's land cover params."""
    dataset = get_source_dataset()
    nesting = build_nesting_to_custom(custom_legend, custom_to_ipcc)

    return {
        "asset": dataset["GEE Dataset"],
        "band_template": dataset["Band template"],
        "available_years": available_years(dataset),
        "nodata": int(dataset.get("Nodata", 255)),
        "legend_nesting": LCLegendNesting.Schema().dump(nesting),
    }
