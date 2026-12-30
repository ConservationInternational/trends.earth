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
from qgis.PyQt import QtGui, QtWidgets, uic
from te_schemas.algorithms import AlgorithmRunMode, ExecutionScript
from te_schemas.land_cover import LCLegendNesting

from . import areaofinterest, calculate, data_io, lc_setup, subnational
from .jobs.manager import job_manager
from .logger import log

# SOC baseline year - the SOC reference dataset is from 2000, so analysis cannot start earlier
SOC_MIN_YEAR = 2000

DlgCalculateSocUi, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgCalculateSOC.ui")
)


class DlgCalculateSOC(calculate.DlgCalculateBase, DlgCalculateSocUi):
    TabBox: QtWidgets.QTabWidget
    fl_radio_default: QtWidgets.QRadioButton
    fl_radio_chooseRegime: QtWidgets.QRadioButton
    fl_radio_custom: QtWidgets.QRadioButton
    fl_chooseRegime_comboBox: QtWidgets.QComboBox
    fl_custom_lineEdit: QtWidgets.QLineEdit
    download_annual_lc: QtWidgets.QCheckBox
    groupBox_custom_SOC: QtWidgets.QGroupBox
    comboBox_custom_soc: data_io.WidgetDataIOSelectTELayerImport

    LOCAL_SCRIPT_NAME = "local-soil-organic-carbon"

    def __init__(
        self,
        iface: qgis.gui.QgisInterface,
        script: ExecutionScript,
        parent: QtWidgets.QWidget = None,
    ):
        super().__init__(iface, script, parent)
        self.setupUi(self)

        self.regimes = [
            ("Temperate dry (Fl = 0.80)", 0.80),
            ("Temperate moist (Fl = 0.69)", 0.69),
            ("Tropical dry (Fl = 0.58)", 0.58),
            ("Tropical moist (Fl = 0.48)", 0.48),
            ("Tropical montane (Fl = 0.64)", 0.64),
        ]

        if self.script.run_mode == AlgorithmRunMode.LOCAL:
            self.lc_setup_widget = lc_setup.LandCoverSetupLocalExecutionWidget(self)
            self.changed_region.connect(self.populate_layer_lists)
        elif self.script.run_mode == AlgorithmRunMode.REMOTE:
            self.lc_setup_widget = lc_setup.LandCoverSetupRemoteExecutionWidget(
                parent=self,
                min_year_override=SOC_MIN_YEAR,
                selected_min_year=SOC_MIN_YEAR,
            )

        self.splitter_collapsed = False

        self.fl_chooseRegime_comboBox.addItems([r[0] for r in self.regimes])
        self.fl_chooseRegime_comboBox.setEnabled(False)
        self.fl_custom_lineEdit.setEnabled(False)
        # Setup validator for lineedit entries
        validator = QtGui.QDoubleValidator()
        validator.setBottom(0)
        validator.setDecimals(3)
        self.fl_custom_lineEdit.setValidator(validator)
        self.fl_radio_default.toggled.connect(self.fl_radios_toggled)
        self.fl_radio_chooseRegime.toggled.connect(self.fl_radios_toggled)
        self.fl_radio_custom.toggled.connect(self.fl_radios_toggled)

        self.unit_bar = subnational.SubnationalUnitBar(
            [
                self.groupBox_custom_SOC,
                self.comboBox_custom_soc.comboBox_layers,
                self.fl_radio_default,
                self.fl_radio_chooseRegime,
                self.fl_radio_custom,
                self.fl_chooseRegime_comboBox,
                self.fl_custom_lineEdit,
                self.download_annual_lc,
            ],
            parent=self,
            on_unit_shown=self.populate_layer_lists_for_unit,
        )
        self.advance_configurations.layout().insertWidget(0, self.unit_bar)
        self._finish_initialization()

    def _setup_alg_help(self):
        self.alg_help.setHtml(
            self.tr(
                "<h3>Soil organic carbon</h3>"
                "<p>The third sub-indicator for monitoring land degradation as part"
                " of the SDG process quantifies changes in soil organic carbon (SOC)"
                " over the reporting period. Changes in SOC are particularly difficult"
                " to assess for several reasons, some of them being the high spatial"
                " variability of soil properties, the time and cost intensiveness of"
                " conducting representative soil surveys and the lack of time series"
                " data on SOC for most regions of the world. To address some of the"
                " limitations, a combined land cover/SOC method is used in Trends.Earth"
                " to estimate changes in SOC and identify potentially degraded areas."
                " The indicator is computed as follows:</p>"
                "<ol>"
                "<li>Determine the SOC reference values. Trends.Earth uses SoilGrids"
                " 250m carbon stocks for the first 30 cm of the soil profile as the"
                " reference values for calculation (NOTE: SoilGrids uses information"
                " from a variety of data sources and ranging from many years to produce"
                " this product, therefore assigning a date for calculations purposes"
                " could cause inaccuracies in the stock change calculations).</li>"
                "<li>Reclassify the land cover maps to the 7 land cover classes needed"
                " for reporting to the UNCCD (forest, grassland, cropland, wetland,"
                " artificial area, bare land and water). Ideally annual land cover maps"
                " are preferred, but at least land cover maps for the starting and end"
                " years are needed.</li>"
                "<li>To estimate the changes in C stocks for the reporting period C"
                " conversion coefficients for changes in land use, management and inputs"
                " are recommended by the IPCC and the UNCCD. However, spatially explicit"
                " information on management and C inputs is not available for most"
                " regions. As such, only land use conversion coefficient can be applied"
                " for estimating changes in C stocks (using land cover as a proxy for"
                " land use). The coefficients used were the result of a literature review"
                " performed by the UNCCD and are presented at the Trends.Earth website."
                " Those coefficients represent the proportional in C stocks after 20"
                " years of land cover change. Changes in SOC are better studied for land"
                " cover transitions involving agriculture, and for that reason there is a"
                " different set of coefficients for each of the main global climatic"
                " regions: Temperate Dry (f = 0.80), Temperate Moist (f = 0.69),"
                " Tropical Dry (f = 0.58), Tropical Moist (f = 0.48), and Tropical"
                " Montane (f = 0.64).</li>"
                "<li>Compute relative different in SOC between the baseline and the"
                " target period, areas which experienced a loss in SOC of 10% of more"
                " during the reporting period will be considered potentially degraded,"
                " and areas experiencing a gain of 10% or more as potentially"
                " improved.</li>"
                "</ol>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/features/landdegradation.html#soil-organic-carbon'>"
                "More information on the Soil Organic Carbon SDG 15.3.1 sub-indicator</a></p>"
            )
        )

    def showEvent(self, event):
        super().showEvent(event)

        if self.setup_frame.layout() is None:
            setup_layout = QtWidgets.QVBoxLayout(self.setup_frame)
            setup_layout.setContentsMargins(0, 0, 0, 0)
            setup_layout.addWidget(self.lc_setup_widget)
            self.setup_frame.setLayout(setup_layout)

        # self.lc_setup_widget.groupBox_esa_period.show()
        # self.lc_setup_widget.groupBox_custom_bl.show()
        # self.lc_setup_widget.groupBox_custom_tg.show()

        units = subnational.get_subnational_units()
        if not units:
            self.comboBox_custom_soc.populate()
        self.unit_bar.set_units(units)
        self.populate_lc_layer_lists()

        # self.lc_setup_widget.use_custom_initial.populate()
        # self.lc_setup_widget.use_custom_final.populate()

        # self.lc_setup_widget.default_frame.setVisible(
        #     self.script.run_mode == AlgorithmRunMode.REMOTE
        # )
        # self.lc_setup_widget.custom_frame.setVisible(
        #     self.script.run_mode == AlgorithmRunMode.LOCAL
        # )

    def populate_layer_lists(self):
        """Populate the layer lists when the region changes."""
        self.populate_lc_layer_lists()
        unit_id = self.unit_bar.current_unit_id
        unit = next((u for u in self.unit_bar.units if u.get("id") == unit_id), None)
        if unit is not None:
            self.populate_layer_lists_for_unit(unit)

    def populate_lc_layer_lists(self):
        """
        List the initial and target land cover layers that cover every unit.
        """
        if self.script.run_mode == AlgorithmRunMode.LOCAL:
            self.lc_setup_widget.populate_combos_for_units(
                subnational.get_subnational_units()
            )

    def populate_layer_lists_for_unit(self, unit: dict):
        """List the custom SOC layers that cover ``unit``."""
        try:
            unit_aoi = areaofinterest.aoi_from_unit(unit)
        except RuntimeError as e:
            log(f"Unable to use the boundary of unit {unit.get('id')}: {e}")
            self.comboBox_custom_soc.populate()
            return
        self.comboBox_custom_soc.populate_with_aoi(unit_aoi)

    def fl_radios_toggled(self):
        if self.fl_radio_custom.isChecked():
            self.fl_chooseRegime_comboBox.setEnabled(False)
            self.fl_custom_lineEdit.setEnabled(True)
        elif self.fl_radio_chooseRegime.isChecked():
            self.fl_chooseRegime_comboBox.setEnabled(True)
            self.fl_custom_lineEdit.setEnabled(False)
        else:
            self.fl_chooseRegime_comboBox.setEnabled(False)
            self.fl_custom_lineEdit.setEnabled(False)

    def get_fl(self):
        if self.fl_radio_custom.isChecked():
            return float(self.fl_custom_lineEdit.text())
        elif self.fl_radio_chooseRegime.isChecked():
            return next(
                r[1]
                for r in self.regimes
                if r[0] == self.fl_chooseRegime_comboBox.currentText()
            )
        else:
            return "per pixel"

    def btn_calculate(self):
        # Note that the super class has several tests in it - if they fail it
        # returns False, which would mean this function should stop execution
        # as well.
        ret = super().btn_calculate()
        if not ret:
            return

        self.unit_bar.set_units(subnational.get_subnational_units())
        units = self.unit_bar.units
        if self._runs_locally():
            if units:
                self.calculate_locally_subnational(units)
            else:
                self.calculate_locally()
        elif units:
            self.calculate_on_GEE_subnational(units)
        else:
            self.calculate_on_GEE()

    def _runs_locally(self) -> bool:
        return (
            self.script.run_mode == AlgorithmRunMode.LOCAL
            or self.groupBox_custom_SOC.isChecked()
        )

    def calculate_locally_subnational(self, units):
        """Run one local job per unit, each using that unit's tab settings."""
        self.submit_subnational_local(
            units, lambda unit, unit_aoi: self._local_job_params(unit_aoi)
        )

    def calculate_on_GEE_subnational(self, units):
        """Submit one GEE job per unit, each using that unit's tab settings."""
        self.submit_subnational_remote(
            units,
            lambda unit, unit_aoi: self._gee_payload(),
            self.tr("Soil organic carbon"),
        )

    def calculate_locally(self):
        params = self._local_job_params(self.aoi)
        if params is None:
            return
        self.close()
        job_manager.submit_local_job_as_qgstask(
            params, self.LOCAL_SCRIPT_NAME, self.aoi
        )

    def _local_job_params(self, aoi) -> dict | None:
        if not self.groupBox_custom_SOC.isChecked():
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "Due to the options you have chosen, this calculation must occur "
                    "offline. You MUST select a custom soil organic carbon dataset."
                ),
            )
            return
        if self.script.run_mode != AlgorithmRunMode.LOCAL:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "Due to the options you have chosen, this calculation must occur "
                    "offline. You MUST select a custom land cover dataset."
                ),
            )
            return

        if self.comboBox_custom_soc.show_validation_error(
            self, "soil organic carbon", "the calculation"
        ):
            return

        year_initial = self.lc_setup_widget.get_initial_year()
        year_final = self.lc_setup_widget.get_final_year()

        # Validate SOC minimum year constraint
        if year_initial is not None and int(year_initial) < SOC_MIN_YEAR:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    f"SOC analysis cannot start before the baseline year "
                    f"{SOC_MIN_YEAR}. The selected initial year is {year_initial}. "
                    f"Please select an initial year >= {SOC_MIN_YEAR}."
                ),
            )
            return

        if int(year_initial) >= int(year_final):
            QtWidgets.QMessageBox.information(
                None,
                self.tr("Warning"),
                self.tr(
                    f"The initial year ({year_initial}) is greater than or "
                    f"equal to the final year ({year_final}) - this analysis "
                    "might generate strange results."
                ),
            )

        initial_layer = self.lc_setup_widget.initial_year_layer_cb.get_layer()
        # initial_layer = self.lc_setup_widget.use_custom_initial.get_layer()
        initial_extent_geom = qgis.core.QgsGeometry.fromRect(initial_layer.extent())
        if aoi.calc_frac_overlap(initial_extent_geom) < 0.99:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "Area of interest is not entirely within the initial land cover "
                    "layer."
                ),
            )
            return

        final_layer = self.lc_setup_widget.target_year_layer_cb.get_layer()
        # final_layer = self.lc_setup_widget.use_custom_final.get_layer()
        final_extent_geom = qgis.core.QgsGeometry.fromRect(final_layer.extent())
        if aoi.calc_frac_overlap(final_extent_geom) < 0.99:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "Area of interest is not entirely within the final land cover "
                    "layer."
                ),
            )
            return

        initial_usable = self.lc_setup_widget.initial_year_layer_cb.get_current_band()
        final_usable = self.lc_setup_widget.target_year_layer_cb.get_current_band()
        # TODO: Fix for case where nesting varies between initial and final
        # bands
        initial_nesting = initial_usable.band_info.metadata.get("nesting")
        final_nesting = final_usable.band_info.metadata.get("nesting")
        if (initial_nesting and final_nesting) and (initial_nesting != final_nesting):
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "Nesting of land cover legends for "
                    "initial and final land cover layer must be identical."
                ),
            )
            return
        # initial_usable = self.lc_setup_widget.use_custom_initial.get_current_band()
        # final_usable = self.lc_setup_widget.use_custom_final.get_current_band()
        soc_usable = self.comboBox_custom_soc.get_current_band()

        job_params = {
            "task_name": self.execution_name_le.text(),
            "task_notes": self.task_notes.toPlainText(),
            "lc_initial_path": str(initial_usable.path),
            "lc_initial_band_index": initial_usable.band_index,
            "lc_final_path": str(final_usable.path),
            "lc_final_band_index": final_usable.band_index,
            "custom_soc_path": str(soc_usable.path),
            "custom_soc_band_index": soc_usable.band_index,
            "lc_years": [
                initial_usable.band_info.metadata["year"],
                final_usable.band_info.metadata["year"],
            ],
            "legend_nesting_custom_to_ipcc": LCLegendNesting.Schema().dump(
                lc_setup.ipcc_lc_nesting_from_settings()
            ),
            "fl": self.get_fl(),
        }
        return job_params

    def calculate_on_GEE(self):
        log("inside calculate_on_GEE...")
        payload = self._gee_payload()
        if payload is None:
            return

        self.close()
        self.submit_remote_job_with_message(payload, self.tr("Soil organic carbon"))
        log("leaving calculate_on_GEE...")

    def _gee_payload(self) -> dict | None:
        """Build the GEE job payload from the dialog; None if it is not valid."""
        year_initial = self.lc_setup_widget.initial_year_de.date().year()
        year_final = self.lc_setup_widget.target_year_de.date().year()

        # Validate SOC minimum year constraint
        if year_initial < SOC_MIN_YEAR:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    f"SOC analysis cannot start before the baseline year "
                    f"{SOC_MIN_YEAR}. The selected initial year is {year_initial}. "
                    f"Please select an initial year >= {SOC_MIN_YEAR}."
                ),
            )
            return None

        if year_initial >= year_final:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    f"The initial year ({year_initial}) must be less than the final "
                    f"year ({year_final}). Please select a valid time period."
                ),
            )
            return None

        crosses_180th, geojsons = self.gee_bounding_box
        return {
            "year_initial": year_initial,
            "year_final": year_final,
            "fl": self.get_fl(),
            "download_annual_lc": self.download_annual_lc.isChecked(),
            "geojsons": json.dumps(geojsons),
            "crs": self.aoi.get_crs_dst_wkt(),
            "crosses_180th": crosses_180th,
            "legend_nesting_esa_to_custom": LCLegendNesting.Schema().dump(
                lc_setup.esa_lc_nesting_from_settings()
            ),
            "legend_nesting_custom_to_ipcc": LCLegendNesting.Schema().dump(
                lc_setup.ipcc_lc_nesting_from_settings()
            ),
            "task_name": self.execution_name_le.text(),
            "task_notes": self.options_tab.task_notes.toPlainText(),
        }
