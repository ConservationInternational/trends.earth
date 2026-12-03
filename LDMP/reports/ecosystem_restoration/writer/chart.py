"""Progress chart of the ecosystem restoration progress report, exported with
the plugin's BarChart (plotly, with the QtChartRenderer fallback)."""

from pathlib import Path

from qgis.PyQt.QtGui import QColor

from ...chart_type.bar_chart import BarChart, BarSeries
from ...charts import InfoValueType, StackedBarChart, UniqueValuesInfo
from ...chart_type.line_chart import LineChart, LineSeries
from ..model import RestorationDataModel
from ..styles import (
    AXIS_COLOR,
    FONT_FAMILY,
    GAIN_COLOR,
    GRID_COLOR,
    LOSS_COLOR,
    REPORTED_COLOR,
    SDG_COLORS,
    SPATIAL_COLOR,
    TARGET_COLOR,
    TEXT_COLOR,
    tr_ecosystem_restoration,
)


def write_progress_to_bar_chart(
    title: str, data: list[RestorationDataModel], output_dir: Path, chart_name: str
) -> tuple[bool, list]:
    """Export the progress chart as chart-<chart_name>.png in output_dir.
    Returns the status and the messages of BarChart.export().
    """
    tr = tr_ecosystem_restoration.tr
    targets = [float(d.target or 0) for d in data]
    reported = [float(d.reported_progress or 0) for d in data]
    spatial = [float(d.spatially_supported or 0) for d in data]

    # Spatially supported area with its share of the target, e.g. 2,000 (80%)
    spatial_texts = [
        f"{value:,.0f} ({value / target:.0%})" if target > 0 else f"{value:,.0f}"
        for value, target in zip(spatial, targets)
    ]

    chart = BarChart(
        root_output_dir=str(output_dir),
        size=(1000, 510),
        categories=[tr(d.label) for d in data],
        series=[
            BarSeries(tr("Country target"), targets, TARGET_COLOR),
            BarSeries(tr("Country-reported progress"), reported, REPORTED_COLOR),
            BarSeries(
                tr("Spatially supported area"), spatial, SPATIAL_COLOR, spatial_texts
            ),
        ],
        font_family=FONT_FAMILY,
        text_color=TEXT_COLOR,
        axis_color=AXIS_COLOR,
        grid_color=GRID_COLOR,
    )
    chart.base_chart_name = chart_name
    chart.plot_title = tr(title)
    chart.value_axis_label = tr("Area (ha)")

    return chart.export()


def write_sdg_share_chart(
    shares: dict[str, float], output_dir: Path, chart_name: str
) -> tuple[bool, list]:
    """Save the share of the assessed land area of each integrated SDG
    15.3.1 class, in percent, as a bar chart."""
    tr = tr_ecosystem_restoration.tr
    values = list(shares.values())

    chart = BarChart(
        root_output_dir=str(output_dir),
        size=(1000, 510),
        show_legend=False,
        categories=[tr(name) for name in shares],
        series=[
            BarSeries(
                tr("Share of assessed land area"),
                values,
                [SDG_COLORS.get(name, SPATIAL_COLOR) for name in shares],
                [f"<b>{value:.1f}%</b>" for value in values],
            ),
        ],
        font_family=FONT_FAMILY,
        text_color=TEXT_COLOR,
        axis_color=AXIS_COLOR,
        grid_color=GRID_COLOR,
    )
    chart.base_chart_name = chart_name
    chart.plot_title = tr("Integrated SDG 15.3.1 result")
    chart.value_axis_label = tr("Percent of assessed land area")

    return chart.export()


def write_sdg_population_chart(
    people: dict[str, float], output_dir: Path, chart_name: str
) -> tuple[bool, list]:
    """Save the people of each class of the soil organic carbon layer, in
    millions, as a bar chart."""
    tr = tr_ecosystem_restoration.tr
    values = [value / 1_000_000 for value in people.values()]

    chart = BarChart(
        root_output_dir=str(output_dir),
        size=(1000, 510),
        show_legend=False,
        categories=[tr(name) for name in people],
        series=[
            BarSeries(
                tr("Population"),
                values,
                [SDG_COLORS.get(name, SPATIAL_COLOR) for name in people],
                [f"<b>{value:,.2f}</b>" for value in values],
            ),
        ],
        font_family=FONT_FAMILY,
        text_color=TEXT_COLOR,
        axis_color=AXIS_COLOR,
        grid_color=GRID_COLOR,
    )
    chart.base_chart_name = chart_name
    chart.plot_title = tr("Population by land-condition class")
    chart.value_axis_label = tr("Population (millions)")

    return chart.export()


def write_land_cover_change_chart(
    changes: dict[str, float],
    initial_year: int,
    final_year: int,
    output_dir: Path,
    chart_name: str,
) -> tuple[bool, list]:
    """Save the net change of the hectares of each land cover class."""
    tr = tr_ecosystem_restoration.tr
    values = list(changes.values())

    chart = BarChart(
        root_output_dir=str(output_dir),
        size=(1000, 510),
        show_legend=False,
        categories=list(changes),
        series=[
            BarSeries(
                tr("Net change"),
                values,
                [GAIN_COLOR if value >= 0 else LOSS_COLOR for value in values],
                [f"<b>{value:+,.0f}</b>" for value in values],
            ),
        ],
        font_family=FONT_FAMILY,
        text_color=TEXT_COLOR,
        axis_color=AXIS_COLOR,
        grid_color=GRID_COLOR,
    )
    chart.base_chart_name = chart_name
    chart.plot_title = tr("Net Land-cover change, {}-{}").format(
        initial_year, final_year
    )
    chart.value_axis_label = tr("Change in area (ha)")

    return chart.export()


class _SdgStackedBarChart(StackedBarChart):
    """Stacked bar chart of the size of the SDG charts of the template."""

    @property
    def preferred_size(self) -> tuple[int, int]:
        return 1000, 510


def write_sdg_component_chart(
    shares: dict[str, dict[str, float]], output_dir: Path, chart_name: str
) -> tuple[bool, list]:
    """Save the share of the assessment area of each SDG 15.3.1 class by
    component, e.g. Land cover, in percent, as a stacked bar chart."""
    tr = tr_ecosystem_restoration.tr

    chart = _SdgStackedBarChart(root_output_dir=str(output_dir))
    chart.data_items = {
        tr(component): [
            UniqueValuesInfo(
                area=None,
                category_label=tr(name),
                category_value=None,
                color=QColor(SDG_COLORS[name]),
                count=None,
                coverage_percent=share,
            )
            for name, share in component_shares.items()
        ]
        for component, component_shares in shares.items()
    }
    chart.use_value_type = InfoValueType.PERCENT
    chart.base_chart_name = chart_name
    chart.plot_title = _component_title(shares)
    chart.value_axis_label = tr("Percent of component assessment area")

    return chart.export()


def _component_title(shares: dict[str, dict[str, float]]) -> str:
    """Title of the component chart, the component of the most degraded
    share, when one is degraded."""
    tr = tr_ecosystem_restoration.tr
    component, component_shares = max(
        shares.items(), key=lambda item: item[1].get("Degraded", 0)
    )
    if not component_shares.get("Degraded"):
        return tr("Component status")
    return tr("Component status shows {} drives most degradation").format(
        tr(component).lower()
    )


def write_current_progress_indicator_chart(
    data: RestorationDataModel, output_dir: Path, chart_name: str
) -> tuple[bool, list]:
    """Save the current progress chart of one indicator."""
    tr = tr_ecosystem_restoration.tr
    values = [
        float(data.target or 0),
        float(data.reported_progress or 0),
        float(data.spatially_supported or 0),
    ]

    chart = BarChart(
        root_output_dir=str(output_dir),
        size=(760, 460),
        show_legend=False,
        categories=[tr("Target"), tr("Reported"), tr("Spatially supported")],
        series=[
            BarSeries(
                tr("Area"),
                values,
                [TARGET_COLOR, REPORTED_COLOR, SPATIAL_COLOR],
                [f"<b>{value:,.0f}</b>" for value in values],
            ),
        ],
        font_family=FONT_FAMILY,
        text_color=TEXT_COLOR,
        axis_color=AXIS_COLOR,
        grid_color=GRID_COLOR,
        font_size_labels=13,
    )
    chart.base_chart_name = chart_name
    chart.plot_title = tr("Current progress")
    chart.value_axis_label = tr("Area (ha)")

    return chart.export()


def write_progress_over_time_chart(
    data: RestorationDataModel, output_dir: Path, chart_name: str
) -> tuple[bool, list]:
    """Save the progress over time chart of the data as line chart."""
    tr = tr_ecosystem_restoration.tr
    points = sorted(data.spatially_supported_overtime or [], key=lambda p: p.year)
    if not points:
        return False, ["No spatially supported area over time."]

    years = [point.year for point in points]
    target = float(data.target or 0)

    chart = LineChart(
        root_output_dir=str(output_dir),
        size=(760, 460),
        series=[
            LineSeries(
                tr("Spatially supported area"),
                years,
                [float(point.value or 0) for point in points],
                REPORTED_COLOR,
                fill=True,
            ),
            LineSeries(
                tr("Target"),
                years,
                [target] * len(years),
                TARGET_COLOR,
                dash="dash",
                width=2.5,
                markers=False,
            ),
        ],
        font_family=FONT_FAMILY,
        text_color=TEXT_COLOR,
        axis_color=AXIS_COLOR,
        grid_color=GRID_COLOR,
    )
    chart.base_chart_name = chart_name
    chart.plot_title = tr("Progress over time")
    chart.value_axis_label = tr("Area (ha)")
    return chart.export()
