"""
/***************************************************************************
 LDMP - A QGIS plugin
 This plugin supports monitoring and reporting of land degradation to the UNCCD
 and in support of the SDG Land Degradation Neutrality (LDN) target.
                              -------------------
        begin                : 2017-05-23
        git sha              : $Format:%H$
        copyright            : (C) 2017 by Conservation International
        email                : trends.earth@conservation.org
 ***************************************************************************/
"""

import json
from pathlib import Path

import qgis.gui
from qgis.PyQt import QtCore, QtWidgets, uic
from qgis.PyQt.QtWidgets import QSpinBox
from te_schemas.algorithms import ExecutionScript
from te_schemas.productivity import ProductivityMode

from . import calculate, conf, subnational
from .logger import log

DlgCalculateProdUi, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgCalculateProd.ui")
)

FAO_WOCAT = "FAO_WOCAT"
MODIS_MED_FILTER_OPTION = "MODIS (MED filter option)"
AVHRR_ANNUAL = "AVHRR (GIMMS3g.v1, annual)"

# Minimum years required for different productivity methods
MIN_YEARS_FOR_MANN_KENDALL: int = 4  # Mann-Kendall test minimum requirement


class DlgCalculateProd(calculate.DlgCalculateBase, DlgCalculateProdUi):
    mb: qgis.gui.QgsMessageBar

    def __init__(
        self,
        iface: qgis.gui.QgisInterface,
        script: ExecutionScript,
        parent: QtWidgets.QWidget = None,
    ):
        super().__init__(iface, script, parent)
        self.setupUi(self)
        self.mb = iface.messageBar()
        self.traj_indic.addItems(list(self.trajectory_functions.keys()))
        self.traj_indic.currentIndexChanged.connect(self.traj_indic_changed)
        self.dataset_climate_update()
        ndvi_datasets = []

        for ds_name, ds_details in conf.REMOTE_DATASETS["NDVI"].items():
            if ds_details["Temporal resolution"] == "annual":
                ndvi_datasets.append(ds_name)
        self.dataset_ndvi.addItems(ndvi_datasets)
        self.dataset_ndvi.setCurrentIndex(1)
        self.start_year_climate = 0
        self.end_year_climate = 9999
        self.start_year_ndvi = 0
        self.medium_value = 0
        self.end_year_ndvi = 9999
        self.dataset_ndvi_changed()
        self.traj_climate_changed()
        self.dataset_ndvi.currentIndexChanged.connect(self.dataset_ndvi_changed)
        self.traj_climate.currentIndexChanged.connect(self.traj_climate_changed)

        self.mode_te_prod.toggled.connect(self.indicator_toggled)
        self.mode_fao_wocat.toggled.connect(self.indicator_toggled)
        self.mode_lpd_jrc.toggled.connect(self.indicator_toggled)
        self.indicator_toggled()

        self.resize(self.width(), 711)
        self._finish_initialization()

        self.combo_lpd.addItems(
            [*conf.REMOTE_DATASETS["Land Productivity Dynamics"].keys()]
        )

        self.advance_configurations.setCollapsed(True)

        self.advance_configurations.collapsedStateChanged.connect(
            self._adv_conf_collapsed_changed
        )

        self.low_value_spinbox.valueChanged.connect(self.biomass_value_update)
        self.high_value_spinbox.valueChanged.connect(self.biomass_value_update)

        self.unit_bar = subnational.SubnationalUnitBar(
            [
                self.dataset_ndvi,
                self.traj_climate,
                self.traj_indic,
                self.modis_combo_box,
                self.groupBox_traj,
                self.groupBox_perf,
                self.groupBox_state,
                self.traj_year_start,
                self.traj_year_end,
                self.perf_year_start,
                self.perf_year_end,
                self.state_year_bl_start,
                self.state_year_bl_end,
                self.state_year_tg_start,
                self.state_year_tg_end,
                self.fao_wocat_year_start,
                self.fao_wocat_year_end,
                self.low_value_spinbox,
                self.high_value_spinbox,
                self.period_interval.findChild(QSpinBox, "spinBox"),
            ],
            parent=self,
        )
        self.advance_configurations.layout().insertWidget(0, self.unit_bar)
        self.changed_region.connect(self._refresh_units)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_units()

    def _refresh_units(self):
        self.unit_bar.set_units(subnational.get_subnational_units())

    def _setup_alg_help(self):
        self.alg_help.setHtml(
            self.tr(
                "<p><b>Productivity</b></p>"
                "<p>Land productivity is the biological productive capacity of the"
                " land, the source of all the food, fiber and fuel that sustains"
                " humans (United Nations Statistical Commission 2016). Net primary"
                " productivity (NPP) is the net amount of carbon assimilated after"
                " photosynthesis and autotrophic respiration over a given period of"
                " time (Clark et al. 2001) and is typically represented in units such"
                " as kg/ha/yr. NPP is a variable time consuming and costly to estimate,"
                " for that reason, we rely on remotely sensed information to derive"
                " indicators of NPP.</p>"
                "<p>One of the most commonly used surrogates of NPP is the Normalized"
                " Difference Vegetation Index (NDVI), computed using information from"
                " the red and near infrared portions of the electromagnetic spectrum."
                " In Trends.Earth we make use of bi-weekly products from MODIS and"
                " AVHRR to compute annual integrals of NDVI (computed as the mean"
                " annual NDVI for simplicity of interpretation of results). These"
                " annual integrals of NDVI are then used to compute each of the"
                " productivity indicators explained below.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/features/landdegradation.html#productivity'>"
                "More information on the Productivity SDG 15.3.1 sub-indicator</a></p>"
                "<p>Land productivity is assessed in Trends.Earth using three measures"
                " of change derived from NDVI time series data:</p>"
                "<ul>"
                "<li>trend</li>"
                "<li>Performance</li>"
                "<li>State</li>"
                "</ul>"
                "<h4>Productivity trend</h4>"
                "<p>trend measures the rate of change in primary productivity over"
                " time. Trends.Earth computes a linear regression at the pixel level"
                " to identify areas experiencing changes in primary productivity for"
                " the period under analysis. A Mann-Kendall non-paremetric significance"
                " test is then applied, considering only significant changes those that"
                " show a p-value \u2264 0.05. Positive significant trends in NDVI would"
                " indicate potential improvement in land condition, and negative"
                " significant trends potential degradation.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/features/landdegradation.html#productivity-trajectory'>"
                "More information on Productivity Trajectory</a></p>"
                "<h4>Productivity State</h4>"
                "<p>The Productivity State indicator allows for the detection of recent"
                " changes in primary productivity as compared to a baseline period. The"
                " indicator is computed as follows:</p>"
                "<ol>"
                "<li>Define the baseline period (historical period to which to compare"
                " recent primary productivity).</li>"
                "<li>Define the comparison period (recent years used to compute"
                " comparison). It is recommended to use a 3-year to avoid annual"
                " fluctuations related to climate.</li>"
                "<li>For each pixel, use the annual integrals of NDVI for the baseline"
                " period to compute a frequency distribution. In case the baseline"
                " period missed some extreme values in NDVI, add 5% on both extremes of"
                " the distribution. That expanded frequency distribution curve is then"
                " used to define the cut-off values of the 10 percentile classes.</li>"
                "<li>Compute the mean NDVI for the baseline period, and determine the"
                " percentile class it belongs to. Assign to the mean NDVI for the"
                " baseline period the number corresponding to that percentile class."
                " Possible values range from 1 (lowest class) to 10 (highest class).</li>"
                "<li>Compute the mean NDVI for the comparison period, and determine the"
                " percentile class it belongs to. Assign to the mean NDVI for the"
                " comparison period the number corresponding to that percentile class."
                " Possible values range from 1 (lowest class) to 10 (highest class).</li>"
                "<li>Determine the difference in class number between the comparison and"
                " the baseline period (comparison minus baseline).</li>"
                "<li>If the difference in class between the baseline and the comparison"
                " period is \u2264 2, then that pixel could potentially be degraded. If"
                " the difference is \u2265 2, that pixel would indicate a recent"
                " improvement in terms of primary productivity. Pixels with small"
                " changes are considered stable.</li>"
                "</ol>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/features/landdegradation.html#productivity-state'>"
                "More information on Productivity State</a></p>"
                "<h4>Productivity Performance</h4>"
                "<p>The Productivity Performance indicator measures local productivity"
                " relative to other similar vegetation types in similar land cover types"
                " or bioclimatic regions throughout the study area. Trends.Earth uses"
                " the unique combination of soil units (soil taxonomy units using USDA"
                " system provided by SoilGrids at 250m resolution) and land cover (full"
                " 37 land cover classes provided by ESA CCI at 300m resolution) to"
                " define this areas of analysis. The indicator is computed as"
                " follows:</p>"
                "<ol>"
                "<li>Define the analysis period, and use the time series of NDVI to"
                " compute mean the NDVI for each pixel.</li>"
                "<li>Define similar ecologically similar units as the unique intersection"
                " of land cover and soil type.</li>"
                "<li>For each unit, extract all the mean NDVI values computed in step 1,"
                " and create a frequency distribution. From this distribution determine"
                " the value which represents the 90th percentile (we don't recommend"
                " using the absolute maximum NDVI value to avoid possible errors due to"
                " the presence of outliers). The value representing the 90th percentile"
                " will be considered the maximum productivity for that unit.</li>"
                "<li>Compute the ratio of mean NDVI and maximum productivity (in each"
                " case compare the mean observed value to the maximum for its"
                " corresponding unit).</li>"
                "<li>If observed mean NDVI is lower than 50% than the maximum"
                " productivity, that pixel is considered potentially degraded for this"
                " indicator.</li>"
                "</ol>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/features/landdegradation.html#productivity-performance'>"
                "More information on Productivity Performance</a></p>"
            )
        )

    def biomass_value_update(self):
        """Biomass value change slot, handles low and high value inputs,
        calculates the medium value and updates its corresponding input.
        """
        self.medium_value = (
            self.low_value_spinbox.value() + self.high_value_spinbox.value()
        ) / 2

    def _adv_conf_collapsed_changed(self, _collapsed: bool):
        if not _collapsed:
            self.indicator_toggled()

    @property
    def trajectory_functions(self) -> dict:
        return self.script.additional_configuration["trajectory functions"]

    def traj_indic_changed(self):
        self.dataset_climate_update()

    def indicator_toggled(self, checked: bool = True):
        if not checked:
            return
        if self.mode_te_prod.isChecked():
            self.reset_fao_wocat_settings()
            self.combo_lpd.setEnabled(False)
            self.advance_configurations.setEnabled(True)
            self.groupBox_ndvi_dataset.setEnabled(True)
            self.groupBox_traj.setEnabled(True)
            self.groupBox_perf.setEnabled(True)
            self.groupBox_state.setEnabled(True)
            self.groupBox_fao_wocat_period.setVisible(False)
        elif self.mode_lpd_jrc.isChecked():
            self.reset_fao_wocat_settings()
            self.combo_lpd.setEnabled(True)
            self.advance_configurations.setEnabled(False)
            self.groupBox_ndvi_dataset.setEnabled(False)
            self.groupBox_traj.setEnabled(False)
            self.groupBox_perf.setEnabled(False)
            self.groupBox_state.setEnabled(False)
            self.groupBox_fao_wocat_period.setVisible(False)
        elif self.mode_fao_wocat.isChecked():
            self.set_fao_wocat_settings()
            self.groupBox_fao_wocat_period.setVisible(True)
            self.combo_lpd.setEnabled(False)
            self.groupBox_state.setEnabled(True)
            self.advance_configurations.setEnabled(True)

            self.groupBox_ndvi_dataset.setEnabled(True)

            for gb in (self.groupBox_traj, self.groupBox_perf):
                gb.setVisible(False)
                gb.setEnabled(False)

    def set_fao_wocat_settings(self):
        if self.advance_configurations.isCollapsed():
            self.advance_configurations.setCollapsed(False)

        dataset_ndvi_options = [
            self.dataset_ndvi.itemText(i) for i in range(self.dataset_ndvi.count())
        ]
        for index in range(self.dataset_ndvi.count()):
            if self.dataset_ndvi.itemText(index) == AVHRR_ANNUAL:
                self.dataset_ndvi.removeItem(index)
                if (
                    MODIS_MED_FILTER_OPTION not in dataset_ndvi_options
                    and MODIS_MED_FILTER_OPTION in conf.REMOTE_DATASETS["NDVI"]
                ):
                    self.dataset_ndvi.insertItem(index, MODIS_MED_FILTER_OPTION)
                    self.dataset_ndvi.setCurrentText(MODIS_MED_FILTER_OPTION)

        self.modis_group_box.setVisible(True)

        if self.modis_combo_box.count() < 2:
            modis_items = ["MannKendal", "MannKendal + MTID"]
            self.modis_combo_box.addItems(modis_items)

        self.modis_group_box.setEnabled(True)

        self.groupBox_traj_climate.setVisible(False)
        self.initial_biomass_group.setVisible(True)
        self.initial_biomass_group.setEnabled(True)

        self.groupBox_state_baseline.setVisible(False)
        self.groupBox_state_comparison.setVisible(False)

        self.period_interval.setVisible(True)

    def reset_fao_wocat_settings(self):
        dataset_ndvi_options = [
            self.dataset_ndvi.itemText(i) for i in range(self.dataset_ndvi.count())
        ]
        for index in range(self.dataset_ndvi.count()):
            if self.dataset_ndvi.itemText(index) == MODIS_MED_FILTER_OPTION:
                self.dataset_ndvi.removeItem(index)
                if AVHRR_ANNUAL not in dataset_ndvi_options:
                    self.dataset_ndvi.insertItem(index, AVHRR_ANNUAL)
                    self.dataset_ndvi.setCurrentText(AVHRR_ANNUAL)

        self.groupBox_traj.setVisible(True)
        self.modis_group_box.setVisible(False)
        self.modis_group_box.setEnabled(False)

        self.groupBox_traj_climate.setVisible(True)
        self.initial_biomass_group.setVisible(False)
        self.initial_biomass_group.setEnabled(False)
        self.groupBox_perf.setVisible(True)

        self.groupBox_state_baseline.setVisible(True)
        self.groupBox_state_comparison.setVisible(True)

        self.period_interval.setVisible(False)

    def dataset_climate_update(self):
        self.traj_climate.clear()
        self.climate_datasets = {}
        climate_types = self.trajectory_functions[self.traj_indic.currentText()][
            "climate types"
        ]

        for climate_type in climate_types:
            self.climate_datasets.update(conf.REMOTE_DATASETS[climate_type])
            self.traj_climate.addItems(list(conf.REMOTE_DATASETS[climate_type].keys()))

    def traj_climate_changed(self):
        if self.traj_climate.currentText() == "":
            self.start_year_climate = 0
            self.end_year_climate = 9999
        else:
            self.start_year_climate = self.climate_datasets[
                self.traj_climate.currentText()
            ]["Start year"]
            self.end_year_climate = self.climate_datasets[
                self.traj_climate.currentText()
            ]["End year"]
        self.update_time_bounds()

    def dataset_ndvi_changed(self):
        if self.dataset_ndvi.currentText() in conf.REMOTE_DATASETS["NDVI"]:
            this_ndvi_dataset = conf.REMOTE_DATASETS["NDVI"][
                self.dataset_ndvi.currentText()
            ]
            self.start_year_ndvi = this_ndvi_dataset["Start year"]
            self.end_year_ndvi = this_ndvi_dataset["End year"]

            self.update_time_bounds()

    def update_time_bounds(self):
        # State and performance depend only on NDVI data
        # TODO: need to also account for GAEZ and/or CCI data dates for
        # stratification
        start_year = QtCore.QDate(self.start_year_ndvi, 1, 1)
        end_year = QtCore.QDate(self.end_year_ndvi, 12, 31)

        # State
        self.perf_year_start.setMinimumDate(start_year)
        self.perf_year_start.setMaximumDate(end_year)
        self.perf_year_end.setMinimumDate(start_year)
        self.perf_year_end.setMaximumDate(end_year)

        # Performance
        self.state_year_bl_start.setMinimumDate(start_year)
        self.state_year_bl_start.setMaximumDate(end_year)
        self.state_year_bl_end.setMinimumDate(start_year)
        self.state_year_bl_end.setMaximumDate(end_year)
        self.state_year_tg_start.setMinimumDate(start_year)
        self.state_year_tg_start.setMaximumDate(end_year)
        self.state_year_tg_end.setMinimumDate(start_year)
        self.state_year_tg_end.setMaximumDate(end_year)

        # Trajectory - needs to also account for climate data
        start_year_traj = QtCore.QDate(
            max(self.start_year_ndvi, self.start_year_climate), 1, 1
        )
        end_year_traj = QtCore.QDate(
            min(self.end_year_ndvi, self.end_year_climate), 12, 31
        )

        self.traj_year_start.setMinimumDate(start_year_traj)
        self.traj_year_start.setMaximumDate(end_year_traj)
        self.traj_year_end.setMinimumDate(start_year_traj)
        self.traj_year_end.setMaximumDate(end_year_traj)

        # Fao wocat period
        self.fao_wocat_year_start.setMinimumDate(start_year)
        self.fao_wocat_year_start.setMaximumDate(end_year)
        self.fao_wocat_year_end.setMinimumDate(start_year)
        self.fao_wocat_year_end.setMaximumDate(end_year)

    def btn_cancel(self):
        self.close()

    def _get_prod_mode(self, radio_lpd_te, radio_fao_wocat, cb_lpd):
        if radio_lpd_te.isChecked():
            return ProductivityMode.TRENDS_EARTH_5_CLASS_LPD.value
        elif radio_fao_wocat.isChecked():
            return ProductivityMode.FAO_WOCAT_5_CLASS_LPD.value
        else:
            return ProductivityMode.JRC_5_CLASS_LPD.value

    def btn_calculate(self):
        # Note that the super class has several tests in it - if they fail it
        # returns False, which would mean this function should stop execution
        # as well.
        ret = super().btn_calculate()

        if not ret:
            return

        self.unit_bar.set_units(subnational.get_subnational_units())
        units = self.unit_bar.units

        if units:
            self.submit_subnational_remote(
                units,
                lambda unit, unit_aoi: self._build_payload(),
                self.tr("Productivity"),
            )
            return

        payload = self._build_payload()
        if payload is None:
            return

        self.close()
        self.submit_remote_job_with_message(payload, self.tr("Productivity"))

    def _build_payload(self) -> dict | None:
        """Build the job payload from the dialog; None if it is not valid."""
        if self.mode_te_prod.isChecked() and not (
            self.groupBox_traj.isChecked()
            or self.groupBox_perf.isChecked()
            or self.groupBox_state.isChecked()
        ):
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr("Choose one or more productivity sub-indicator to calculate."),
            )

            return None

        ndvi_dataset = conf.REMOTE_DATASETS["NDVI"][self.dataset_ndvi.currentText()][
            "GEE Dataset"
        ]

        if self.traj_climate.currentText() != "":
            climate_gee_dataset = self.climate_datasets[
                self.traj_climate.currentText()
            ]["GEE Dataset"]
            log(f"climate_gee_dataset {climate_gee_dataset}")
        else:
            climate_gee_dataset = None

        _crosses_180th, geojsons = self.gee_bounding_box
        payload = {
            "geojsons": json.dumps(geojsons),
            "task_name": self.execution_name_le.text(),
            "task_notes": self.task_notes.toPlainText(),
        }

        prod_mode = self._get_prod_mode(
            self.mode_te_prod, self.mode_fao_wocat, self.combo_lpd
        )

        if prod_mode == ProductivityMode.TRENDS_EARTH_5_CLASS_LPD.value:
            # Validate climate dataset is provided when trajectory method requires it
            current_trajectory_function = self.trajectory_functions[
                self.traj_indic.currentText()
            ]
            traj_method = current_trajectory_function["params"]["trajectory_method"]
            if traj_method != "ndvi_trend" and climate_gee_dataset is None:
                QtWidgets.QMessageBox.critical(
                    None,
                    self.tr("Error"),
                    self.tr(
                        "The selected trajectory method requires a climate dataset. "
                        "Please select a climate dataset before submitting."
                    ),
                )
                return None

            # Validate trajectory period if trajectory is selected
            # (trajectory uses Mann-Kendall test which requires at least 4 years)
            if self.groupBox_traj.isChecked():
                traj_years = (
                    self.traj_year_end.date().year()
                    - self.traj_year_start.date().year()
                )
                if traj_years < MIN_YEARS_FOR_MANN_KENDALL:
                    QtWidgets.QMessageBox.critical(
                        None,
                        self.tr("Error"),
                        self.tr(
                            f"Productivity trajectory requires at least {MIN_YEARS_FOR_MANN_KENDALL} years of data "
                            f"for the Mann-Kendall trend test. The selected period "
                            f"({self.traj_year_start.date().year()} - {self.traj_year_end.date().year()}) "
                            f"only spans {traj_years} years. Please select a longer time period."
                        ),
                    )
                    return None

            payload["crs"] = self.aoi.get_crs_dst_wkt()

            payload["productivity"] = {
                "mode": prod_mode,
                "calc_traj": self.groupBox_traj.isChecked(),
                "calc_perf": self.groupBox_perf.isChecked(),
                "calc_state": self.groupBox_state.isChecked(),
                "traj_year_initial": self.traj_year_start.date().year(),
                "traj_year_final": self.traj_year_end.date().year(),
                "perf_year_initial": self.perf_year_start.date().year(),
                "perf_year_final": self.perf_year_end.date().year(),
                "state_year_bl_start": self.state_year_bl_start.date().year(),
                "state_year_bl_end": self.state_year_bl_end.date().year(),
                "state_year_tg_start": self.state_year_tg_start.date().year(),
                "state_year_tg_end": self.state_year_tg_end.date().year(),
                "ndvi_gee_dataset": ndvi_dataset,
                "climate_gee_dataset": climate_gee_dataset,
                "trajectory_method": traj_method,
            }
        elif prod_mode == ProductivityMode.FAO_WOCAT_5_CLASS_LPD.value:
            # Validate FAO WOCAT period (also uses Mann-Kendall test)
            fao_years = (
                self.fao_wocat_year_end.date().year()
                - self.fao_wocat_year_start.date().year()
            )
            if fao_years < MIN_YEARS_FOR_MANN_KENDALL:
                QtWidgets.QMessageBox.critical(
                    None,
                    self.tr("Error"),
                    self.tr(
                        f"FAO WOCAT land productivity analysis requires at least {MIN_YEARS_FOR_MANN_KENDALL} years of data "
                        f"for the Mann-Kendall trend test. The selected period "
                        f"({self.fao_wocat_year_start.date().year()} - {self.fao_wocat_year_end.date().year()}) "
                        f"only spans {fao_years} years. Please select a longer time period."
                    ),
                )
                return None

            modis_mode = self.modis_combo_box.currentText()
            spin = self.period_interval.findChild(QSpinBox, "spinBox")
            years_interval = spin.value() if spin is not None else 3

            payload["crs"] = self.aoi.get_crs_dst_wkt()
            payload["productivity"] = {
                "mode": prod_mode,
                "low_biomass": self.low_value_spinbox.value(),
                "high_biomass": self.high_value_spinbox.value(),
                "years_interval": years_interval,
                "year_initial": self.fao_wocat_year_start.date().year(),
                "year_final": self.fao_wocat_year_end.date().year(),
                "ndvi_gee_dataset": ndvi_dataset,
                "modis_mode": modis_mode,
            }
        elif prod_mode == ProductivityMode.JRC_5_CLASS_LPD.value:
            prod_dataset = conf.REMOTE_DATASETS["Land Productivity Dynamics"][
                self.combo_lpd.currentText()
            ]
            prod_data_source = prod_dataset["Data source"]
            prod_asset = prod_dataset["GEE Dataset"]
            prod_start_year = prod_dataset["Start year"]
            prod_end_year = prod_dataset["End year"]
            payload["crs"] = self.aoi.get_crs_dst_wkt()
            payload["productivity"] = {
                "mode": prod_mode,
                "asset": prod_asset,
                "year_initial": prod_start_year,
                "year_final": prod_end_year,
                "data_source": prod_data_source,
            }
        else:
            raise ValueError("Unknown prod_mode {prod_mode}")

        return payload
