"""Parametrization dialogs for the LDN Planning Tool.

Dialogs, all inheriting DlgCalculateBase:
  - DlgCalculateLDNPlanningARR         (ldn-planning-arr)
  - DlgCalculateLDNPlanningHotspots    (ldn-planning-hotspots)
  - DlgCalculateLDNPlanningLandTypes      (ldn-planning-land-types) — Define Land Types

All UIs are built programmatically (no .ui file), following the pattern in
LDMP/calculate_counterbalancing.py.
"""

import json
import logging
import tempfile
from pathlib import Path

import qgis.gui
import te_algorithms.gdal.land_deg.config as ld_config
from qgis.PyQt import QtCore, QtWidgets
from te_schemas.algorithms import ExecutionScript

from . import conf, data_io, download
from .calculate import DlgCalculateBase
from .jobs.manager import job_manager

logger = logging.getLogger(__name__)

LAND_COVER_LABELS = {
    1: "Tree-covered",
    2: "Grassland",
    3: "Cropland",
    4: "Wetland",
    5: "Artificial",
    6: "Other land",
    7: "Water body",
}


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _status_type(band: data_io.Band) -> str:
    """Resolve the encoding from the selected Trends.Earth band metadata."""
    if band.band_info.name == ld_config.SDG_BAND_NAME:
        return "3class"
    if band.band_info.name == ld_config.SDG_STATUS_BAND_NAME:
        return "7class"
    raise ValueError(
        QtCore.QCoreApplication.translate(
            "ldn_planning",
            "The selected dataset does not identify an SDG status encoding.",
        )
    )


_SDG_STATUS_LAYERS = f"{ld_config.SDG_BAND_NAME};{ld_config.SDG_STATUS_BAND_NAME}"


def _make_group(title: str, parent_layout: QtWidgets.QLayout) -> QtWidgets.QVBoxLayout:
    """Add a QGroupBox with a QVBoxLayout to parent_layout; return inner layout."""
    grp = QtWidgets.QGroupBox(title)
    inner = QtWidgets.QVBoxLayout()
    grp.setLayout(inner)
    parent_layout.addWidget(grp)
    return inner


def _add_task_name(layout: QtWidgets.QVBoxLayout, default_name: str):
    name_row = QtWidgets.QHBoxLayout()
    name_row.addWidget(
        QtWidgets.QLabel(
            QtCore.QCoreApplication.translate("ldn_planning", "Task name:")
        )
    )
    name_le = QtWidgets.QLineEdit()
    name_le.setText(default_name)
    name_row.addWidget(name_le)
    layout.addLayout(name_row)

    return name_le


def _add_region_buttons(layout: QtWidgets.QVBoxLayout):
    """Append region label + wrench button row; return (label, button)."""
    row = QtWidgets.QHBoxLayout()
    region_la = QtWidgets.QLabel()
    region_la.setWordWrap(True)
    region_btn = QtWidgets.QToolButton()
    row.addWidget(region_la, 1)
    row.addWidget(region_btn)
    layout.addLayout(row)
    return region_la, region_btn


def _planning_help(html: str) -> QtWidgets.QTextBrowser:
    help_browser = QtWidgets.QTextBrowser()
    help_browser.setOpenExternalLinks(True)
    help_browser.setMinimumWidth(200)
    help_browser.setHtml(html)
    return help_browser


def _build_splitter_with_ok_cancel(
    dialog: QtWidgets.QDialog, left_content: QtWidgets.QWidget, help_html: str
) -> tuple:
    """
    Wrap *left_content* in a QSplitter + add a button box, as required by
    DlgCalculateBase._finish_initialization.

    Returns (splitter, button_box).
    """
    scroll = QtWidgets.QScrollArea()
    scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(left_content)
    scroll.setMinimumWidth(
        left_content.minimumSizeHint().width()
        + scroll.verticalScrollBar().sizeHint().width()
    )

    splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
    splitter.addWidget(scroll)
    splitter.addWidget(_planning_help(help_html))

    button_box = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.StandardButton.Ok
        | QtWidgets.QDialogButtonBox.StandardButton.Cancel
    )

    main_layout = QtWidgets.QVBoxLayout(dialog)
    main_layout.addWidget(splitter)
    main_layout.addWidget(button_box)
    return splitter, button_box


def _resolve_admin_zones(parent: QtWidgets.QWidget) -> str | None:
    """Download all ADM1 units of the current country and write to a temp file.

    Returns the path to a temporary GeoJSON or None on failure.
    """
    country_id = conf.settings_manager.get_value(conf.Setting.COUNTRY_ID)
    if not country_id:
        QtWidgets.QMessageBox.critical(
            parent,
            QtCore.QCoreApplication.translate("ldn_planning", "Error"),
            QtCore.QCoreApplication.translate(
                "ldn_planning",
                "No country selected. Use the region button to choose a "
                "country before using administrative-unit zoning.",
            ),
        )
        return None

    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
    try:
        geojson = download.download_boundary_geojson(
            country_id, admin_level=1, shape_id=None
        )
    except Exception as exc:
        logger.exception("Admin boundary download failed")
        geojson = None
        error_detail = str(exc)
    else:
        error_detail = ""
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()

    if not geojson or not geojson.get("features"):
        QtWidgets.QMessageBox.critical(
            parent,
            QtCore.QCoreApplication.translate("ldn_planning", "Error"),
            QtCore.QCoreApplication.translate(
                "ldn_planning",
                "Could not download administrative boundaries for the selected country. "
                "Check your internet connection and try again, or choose a different "
                "zoning source.",
            )
            + (f"\n\n{error_detail}" if error_detail else ""),
        )
        return None

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix="_admin_zones.geojson", delete=False
    ) as fh:
        json.dump(geojson, fh)
    return fh.name


# ---------------------------------------------------------------------------
# Import targets file dialog
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Dialog 1 — ARR Classification
# ---------------------------------------------------------------------------


class DlgCalculateLDNPlanningARR(DlgCalculateBase):
    """Classify land into the LDN Avoid / Reduce / Reverse response hierarchy.

    Inputs:
      - SDG 15.3.1 status layer (required).
      - Land Productivity Dynamics (LPD) layer (optional). Pixels that are not
        degraded overall but whose LPD is class 3 ("stable but stressed") are
        flagged as *Reduce* (at risk) instead of *Avoid*. LPD classes 1/2 are
        already degraded (hence Reverse) and cannot supply the at-risk signal.
      - Custom risk layer (optional; values above the threshold → *Reduce*).
    """

    LOCAL_SCRIPT_NAME: str = "ldn-planning-arr"

    def __init__(
        self,
        iface: qgis.gui.QgisInterface,
        script: ExecutionScript,
        parent: QtWidgets.QWidget = None,
    ):
        super().__init__(iface, script, parent)
        self._build_ui()
        self._finish_initialization()
        self.changed_region.connect(self._populate_combos)

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout()

        # -- Status layer --
        inner = _make_group(self.tr("SDG 15.3.1 Status Layer (required)"), layout)
        inner.addWidget(
            QtWidgets.QLabel(self.tr("Select an existing SDG 15.3.1 status layer:"))
        )
        self.combo_status = data_io.WidgetDataIOSelectTELayerExisting()
        self.combo_status.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed
        )
        inner.addWidget(self.combo_status)
        # -- Land Productivity Dynamics layer (optional) --
        inner_traj = _make_group(
            self.tr("Land Productivity Dynamics Layer (optional)"), layout
        )
        lpd_description = QtWidgets.QLabel(
            self.tr(
                "Optional: the 5-class Land Productivity Dynamics (LPD) layer "
                "identifies early warning signs of degradation. For overall "
                "non-degraded pixels, LPD class 3 (stable but stressed) is "
                "classified as Reduce (at risk)."
            )
        )
        lpd_description.setWordWrap(True)
        inner_traj.addWidget(lpd_description)
        self.chk_use_trajectory = QtWidgets.QCheckBox(
            self.tr("Use Land Productivity Dynamics layer")
        )
        inner_traj.addWidget(self.chk_use_trajectory)
        self.combo_lpd = data_io.WidgetDataIOSelectTELayerExisting()
        self.combo_lpd.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed
        )
        self.combo_lpd.setEnabled(False)
        inner_traj.addWidget(self.combo_lpd)

        self.chk_use_trajectory.toggled.connect(self.combo_lpd.setEnabled)

        # -- Risk layer (optional) --
        inner_risk = _make_group(self.tr("Custom Risk Layer (optional)"), layout)
        risk_description = QtWidgets.QLabel(
            self.tr(
                "Optional: pixels above the selected risk threshold are "
                "classified as Reduce (at risk). Missing risk data leaves "
                "non-degraded pixels unclassified."
            )
        )
        risk_description.setWordWrap(True)
        inner_risk.addWidget(risk_description)
        self.chk_use_risk = QtWidgets.QCheckBox(self.tr("Use custom risk layer"))
        inner_risk.addWidget(self.chk_use_risk)
        self.btn_select_risk = QtWidgets.QPushButton(self.tr("Select risk raster..."))
        self.btn_select_risk.setEnabled(False)
        inner_risk.addWidget(
            self.btn_select_risk, alignment=QtCore.Qt.AlignmentFlag.AlignLeft
        )
        self.lbl_risk_path = QtWidgets.QLabel(self.tr("No file selected"))
        self.lbl_risk_path.setWordWrap(True)
        inner_risk.addWidget(self.lbl_risk_path)
        self._risk_path: str | None = None
        risk_form = QtWidgets.QFormLayout()
        risk_form.setContentsMargins(0, 0, 0, 0)
        risk_form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        risk_form.setFieldGrowthPolicy(
            QtWidgets.QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint
        )
        inner_risk.addLayout(risk_form)
        self.spin_risk_band = QtWidgets.QSpinBox()
        self.spin_risk_band.setRange(1, 10000)
        risk_form.addRow(self.tr("Risk raster band"), self.spin_risk_band)
        self.spin_risk_threshold = QtWidgets.QDoubleSpinBox()
        self.spin_risk_threshold.setRange(-1e12, 1e12)
        self.spin_risk_threshold.setDecimals(6)
        risk_form.addRow(
            self.tr("At risk when value exceeds"), self.spin_risk_threshold
        )
        self.chk_risk_probability = QtWidgets.QCheckBox(
            self.tr("Use this same raster as a loss probability for planning")
        )
        self.chk_risk_probability.setToolTip(
            self.tr(
                "Enable only when raster values are probabilities from 0 to 1. "
                "The selected band will also estimate avoided losses in plan "
                "accounting; otherwise, the raster is used only to classify "
                "Avoid and Reduce."
            )
        )
        self.chk_risk_probability.setEnabled(False)
        inner_risk.addWidget(self.chk_risk_probability)

        self.chk_use_risk.toggled.connect(self.btn_select_risk.setEnabled)
        self.chk_use_risk.toggled.connect(self.chk_risk_probability.setEnabled)
        self.btn_select_risk.clicked.connect(self._select_risk)

        self.execution_name_le = _add_task_name(layout, "LDN Planning — ARR")
        self.region_la, self.region_button = _add_region_buttons(layout)

        layout.addStretch()
        left = QtWidgets.QWidget()
        left.setLayout(layout)
        self.splitter, self.button_box = _build_splitter_with_ok_cancel(
            self,
            left,
            self.tr(
                "<h3>Avoid / Reduce / Reverse</h3>"
                "<p>Overall degraded pixels become <b>Reverse</b>. "
                "Overall non-degraded pixels become <b>Avoid</b> unless "
                "productivity or risk data identify them as <b>Reduce</b>.</p>"
                "<p>With no optional input, non-degraded pixels default to Avoid. "
                "With LPD data, class 3 is at risk; with a risk raster, values "
                "above the threshold are at risk.</p>"
                "<p>A risk raster can also estimate avoided losses in a plan when "
                "its values are probabilities from 0 to 1. Select that option only "
                "for a probability raster; other risk scores are used for "
                "classification only.</p>"
                "<p>If supplied data are missing, non-degraded pixels remain "
                "unclassified. Check the assignment-reason band.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/training/ldnplanning.html'>"
                "LDN planning tutorial</a></p>"
            ),
        )
        self.setWindowTitle(self.tr("Classify land for Avoid, Reduce, and Reverse"))
        self.resize(840, 620)

    def _populate_combos(self):
        self.combo_status.setProperty("layer_type", _SDG_STATUS_LAYERS)
        self.combo_status.populate()
        lpd_types = (
            f"{ld_config.TE_LPD_BAND_NAME};"
            f"{ld_config.JRC_LPD_BAND_NAME};"
            f"{ld_config.FAO_WOCAT_LPD_BAND_NAME};"
            f"{ld_config.FWV2_LPD_BAND_NAME};"
            f"{ld_config.CUSTOM_LPD_BAND_NAME}"
        )
        self.combo_lpd.setProperty("layer_type", lpd_types)
        self.combo_lpd.populate()

    def showEvent(self, event):
        super().showEvent(event)
        self._populate_combos()

    def _select_risk(self):
        from .ldn_planning_actions import choose_input_files

        path = choose_input_files(
            self,
            self.tr("Select risk raster"),
            self.tr("Raster files (*.tif *.tiff *.vrt);;All files (*)"),
        )
        if path:
            self._risk_path = path
            self.lbl_risk_path.setText(path)

    def btn_calculate(self):
        if not super().btn_calculate():
            return

        status_info = self.combo_status.get_current_band()
        if status_info is None:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Error"), self.tr("Please select a valid status layer.")
            )
            return

        try:
            status_type = _status_type(status_info)
        except ValueError as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Error"), str(exc))
            return

        traj_path = None
        traj_band_index = 1
        if self.chk_use_trajectory.isChecked():
            lpd_info = self.combo_lpd.get_current_band()
            if lpd_info is None:
                QtWidgets.QMessageBox.critical(
                    self,
                    self.tr("Error"),
                    self.tr(
                        "Please select a Land Productivity Dynamics layer "
                        "or uncheck the option."
                    ),
                )
                return
            traj_path = str(lpd_info.path)
            traj_band_index = lpd_info.band_index

        risk_path = None
        if self.chk_use_risk.isChecked():
            risk_path = self._risk_path
            if not risk_path:
                QtWidgets.QMessageBox.critical(
                    self,
                    self.tr("Error"),
                    self.tr("Please select a risk raster or uncheck the option."),
                )
                return

        meta = status_info.band_info.metadata or {}
        params = {
            "task_name": self.execution_name_le.text(),
            "task_notes": "",
            "status_layer_path": str(status_info.path),
            "status_band_index": status_info.band_index,
            "status_job_id": str(status_info.job.id),
            "status_type": status_type,
            "trajectory_path": traj_path,
            "trajectory_band_index": traj_band_index,
            "trajectory_job_id": str(lpd_info.job.id) if traj_path else None,
            "risk_layer_path": risk_path,
            "risk_band_index": self.spin_risk_band.value(),
            "risk_threshold": self.spin_risk_threshold.value(),
            "risk_probability_for_loss": (
                bool(self.chk_risk_probability.isChecked()) and risk_path is not None
            ),
            "year_initial": meta.get(
                "year_initial", meta.get("reporting_year_initial")
            ),
            "year_final": meta.get("year_final", meta.get("reporting_year_final")),
        }
        self.close()
        job_manager.submit_local_job_as_qgstask(
            params, script_name=self.LOCAL_SCRIPT_NAME, area_of_interest=self.aoi
        )


# ---------------------------------------------------------------------------
# Dialog 2 — Hotspot Prioritization
# ---------------------------------------------------------------------------


class DlgCalculateLDNPlanningHotspots(DlgCalculateBase):
    """Rank administrative units or grid cells by degraded fraction.

    Inputs:
      - SDG 15.3.1 status layer (required).
      - Zoning source (one of): administrative units (geoBoundaries ADM1 of the
        current country), an uploaded polygon layer, or an auto-generated
        fishnet grid.
    """

    LOCAL_SCRIPT_NAME: str = "ldn-planning-hotspots"

    def __init__(
        self,
        iface: qgis.gui.QgisInterface,
        script: ExecutionScript,
        parent: QtWidgets.QWidget = None,
    ):
        super().__init__(iface, script, parent)
        self._build_ui()
        self._finish_initialization()
        self.changed_region.connect(self._populate_combos)

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout()

        # -- Status layer --
        inner = _make_group(self.tr("SDG 15.3.1 Status Layer (required)"), layout)
        inner.addWidget(QtWidgets.QLabel(self.tr("Select status layer:")))
        self.combo_status = data_io.WidgetDataIOSelectTELayerExisting()
        inner.addWidget(self.combo_status)

        # -- Zones --
        inner_z = _make_group(self.tr("Zoning source"), layout)

        # (a) Administrative units (geoBoundaries ADM1)
        self.rb_zones_admin = QtWidgets.QRadioButton(
            self.tr("Administrative units (level 1) of the selected country")
        )
        self.rb_zones_admin.setChecked(True)
        inner_z.addWidget(self.rb_zones_admin)
        inner_z.addWidget(
            QtWidgets.QLabel(
                self.tr(
                    "    Ranks each first-level administrative unit (state/province)\n"
                    "    of the current region's country as a hotspot zone."
                )
            )
        )

        # (b) Upload polygon layer
        self.rb_zones_upload = QtWidgets.QRadioButton(self.tr("Upload a polygon layer"))
        inner_z.addWidget(self.rb_zones_upload)
        zone_row = QtWidgets.QHBoxLayout()
        self.le_zones_path = QtWidgets.QLineEdit()
        self.le_zones_path.setPlaceholderText(self.tr("No file selected"))
        self.le_zones_path.setReadOnly(True)
        self.btn_zones = QtWidgets.QPushButton(self.tr("Browse..."))
        self.btn_zones.clicked.connect(self._select_zones)
        zone_row.addWidget(self.le_zones_path)
        zone_row.addWidget(self.btn_zones)
        inner_z.addLayout(zone_row)

        # (c) Fishnet grid
        self.rb_zones_grid = QtWidgets.QRadioButton(self.tr("Regular fishnet grid"))
        inner_z.addWidget(self.rb_zones_grid)
        grid_row = QtWidgets.QHBoxLayout()
        grid_row.addWidget(QtWidgets.QLabel(self.tr("Fishnet cell size (km):")))
        self.spin_grid_km = QtWidgets.QDoubleSpinBox()
        self.spin_grid_km.setRange(1.0, 500.0)
        self.spin_grid_km.setValue(50.0)
        self.spin_grid_km.setSuffix(" km")
        grid_row.addWidget(self.spin_grid_km)
        inner_z.addLayout(grid_row)

        self._zones_path: str | None = None

        # Enable/disable sub-widgets based on the selected zoning source
        self.rb_zones_upload.toggled.connect(self.le_zones_path.setEnabled)
        self.rb_zones_upload.toggled.connect(self.btn_zones.setEnabled)
        self.rb_zones_grid.toggled.connect(self.spin_grid_km.setEnabled)
        self.le_zones_path.setEnabled(False)
        self.btn_zones.setEnabled(False)
        self.spin_grid_km.setEnabled(False)

        self.execution_name_le = _add_task_name(layout, "LDN Planning — Hotspots")
        self.region_la, self.region_button = _add_region_buttons(layout)

        left = QtWidgets.QWidget()
        left.setLayout(layout)
        self.splitter, self.button_box = _build_splitter_with_ok_cancel(
            self,
            left,
            self.tr(
                "<h3>Degradation hotspots</h3>"
                "<p>Select an SDG 15.3.1 status layer and administrative units, "
                "your own polygons, or a regular grid. Zones are ranked by their "
                "fraction of degraded land.</p>"
                "<p>Inspect the zone map and report alongside local knowledge.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/training/ldnplanning.html'>"
                "LDN planning tutorial</a></p>"
            ),
        )
        self.setWindowTitle(
            self.tr("LDN Planning — Degradation Hotspot Prioritization")
        )
        self.resize(600, 560)

    def _populate_combos(self):
        self.combo_status.setProperty("layer_type", _SDG_STATUS_LAYERS)
        self.combo_status.populate()

    def showEvent(self, event):
        super().showEvent(event)
        self._populate_combos()

    def _select_zones(self):
        from .ldn_planning_actions import choose_input_files

        path = choose_input_files(
            self,
            self.tr("Select zones vector layer"),
            self.tr("Vector files (*.gpkg *.shp *.geojson);;All files (*)"),
        )
        if path:
            self._zones_path = path
            self.le_zones_path.setText(path)

    def _resolve_admin_zones(self) -> str | None:
        return _resolve_admin_zones(self)

    def btn_calculate(self):
        if not super().btn_calculate():
            return

        status_info = self.combo_status.get_current_band()
        if status_info is None:
            QtWidgets.QMessageBox.critical(
                self, self.tr("Error"), self.tr("Please select a valid status layer.")
            )
            return

        try:
            status_type = _status_type(status_info)
        except ValueError as exc:
            QtWidgets.QMessageBox.critical(self, self.tr("Error"), str(exc))
            return

        # Resolve the zoning source
        zones_path = None
        if self.rb_zones_admin.isChecked():
            zones_path = self._resolve_admin_zones()
            if zones_path is None:
                return
        elif self.rb_zones_upload.isChecked():
            zones_path = self._zones_path
            if not zones_path:
                QtWidgets.QMessageBox.critical(
                    self,
                    self.tr("Error"),
                    self.tr(
                        "Please select a polygon layer or choose another zoning source."
                    ),
                )
                return
        # else: fishnet grid — zones_path stays None and grid_size_km is used

        meta = status_info.band_info.metadata or {}
        params = {
            "task_name": self.execution_name_le.text(),
            "task_notes": "",
            "status_layer_path": str(status_info.path),
            "status_band_index": status_info.band_index,
            "status_type": status_type,
            "zones_path": zones_path,
            "grid_size_km": self.spin_grid_km.value(),
            "year_initial": meta.get(
                "year_initial", meta.get("reporting_year_initial")
            ),
            "year_final": meta.get("year_final", meta.get("reporting_year_final")),
        }
        self.close()
        job_manager.submit_local_job_as_qgstask(
            params, script_name=self.LOCAL_SCRIPT_NAME, area_of_interest=self.aoi
        )


# ---------------------------------------------------------------------------
# Scenario target configuration
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Dialog 5 — Create Analysis Zones
# ---------------------------------------------------------------------------


class DlgCalculateLDNPlanningLandTypes(DlgCalculateBase):
    """Combine categorical rasters into a reusable, styled land types layer.

    Each unique combination of the selected rasters' class values becomes one
    land type (the same spatial unit logic used by LDN Counterbalancing). The
    output is a saved Int32 land types raster that can be reused across
    analyses (Scenario & BAU Projection, Counterbalancing) without
    recomputation.
    """

    LOCAL_SCRIPT_NAME: str = "ldn-planning-land-types"

    def __init__(
        self,
        iface: qgis.gui.QgisInterface,
        script: ExecutionScript,
        parent: QtWidgets.QWidget = None,
    ):
        super().__init__(iface, script, parent)
        self._build_ui()
        self._finish_initialization()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout()

        inner = _make_group(self.tr("Land type-defining rasters (one or more)"), layout)
        description = QtWidgets.QLabel(
            self.tr(
                "Add one or more categorical rasters (e.g. land cover, land "
                "potential, administrative codes). Each unique combination of "
                "their class values becomes one land type. Class names are "
                "read from a .csv or .txt key with the same file name (see "
                "the help panel for the key format)."
            )
        )
        description.setWordWrap(True)
        inner.addWidget(description)
        self.raster_list = QtWidgets.QListWidget()
        line_height = self.raster_list.fontMetrics().lineSpacing()
        self.raster_list.setMinimumHeight(4 * line_height)
        self.raster_list.setMaximumHeight(8 * line_height)
        self.raster_list.setWordWrap(True)
        inner.addWidget(self.raster_list)

        btn_row = QtWidgets.QHBoxLayout()
        btn_add = QtWidgets.QPushButton(self.tr("Add raster(s)..."))
        btn_add.clicked.connect(self._add_rasters)
        btn_remove = QtWidgets.QPushButton(self.tr("Remove selected"))
        btn_remove.clicked.connect(self._remove_selected_raster)
        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_remove)
        btn_row.addStretch()
        inner.addLayout(btn_row)

        self.lbl_rasters_info = QtWidgets.QLabel(self.tr("0 raster(s) selected"))
        inner.addWidget(self.lbl_rasters_info)

        self.execution_name_le = _add_task_name(layout, "LDN Planning — Land Types")
        self.region_la, self.region_button = _add_region_buttons(layout)

        layout.addStretch()
        left = QtWidgets.QWidget()
        left.setLayout(layout)
        self.splitter, self.button_box = _build_splitter_with_ok_cancel(
            self,
            left,
            self.tr(
                "<h3>Define land types</h3>"
                "<p>Add categorical rasters representing land potential, such as "
                "land cover and soil classes. Each combination becomes a land type.</p>"
                "<p><b>Class names</b>: save a key next to each raster with the "
                "same file name and a .csv or .txt extension (e.g. ecoregions.csv "
                "for ecoregions.tif).</p>"
                "<ul><li>One class per row: the integer class value in the first "
                "column and the class name in the second. Other columns are "
                "ignored.</li>"
                "<li>An optional header row may use any column names.</li>"
                "<li>Separate columns with commas, tabs, semicolons, | or "
                "spaces.</li>"
                "<li>Put names containing the separator in double quotes, e.g. "
                '27,"São Tomé, Príncipe, and Annobón forests". Spreadsheet '
                "programs do this when saving as CSV.</li></ul>"
                "<p>Example:<br><code>value,name<br>1,Montane forest<br>"
                "2,Savanna</code></p>"
                "<p>Use the saved layer for like-for-like scenario breakdowns or "
                "the LDN counterbalancing assessment.</p>"
                "<p><a href='https://docs.trends.earth/en/latest/for_users/training/ldnplanning.html'>"
                "LDN planning tutorial</a></p>"
            ),
        )
        self.setWindowTitle(self.tr("LDN Planning — Define Land Types"))
        self.resize(760, 480)

    def _add_rasters(self):
        from .ldn_planning_actions import choose_input_files

        paths = choose_input_files(
            self,
            self.tr("Select land type-defining raster(s)"),
            self.tr("Raster files (*.tif *.tiff *.vrt);;All files (*)"),
            multiple=True,
        )
        self._add_raster_paths(paths)

    def _add_raster_paths(self, paths):
        from te_algorithms.gdal.land_deg import zones

        for path in paths:
            key_path = zones.find_class_key_path(path)
            if key_path is None:
                status = self.tr("no class key found; class codes will be used")
                error = None
            else:
                try:
                    names = zones.parse_class_key(key_path)
                except (OSError, ValueError) as exc:
                    status = self.tr("class key error: %s") % exc
                    error = str(exc)
                else:
                    status = self.tr("class names from %s (%d classes)") % (
                        Path(key_path).name,
                        len(names),
                    )
                    error = None
            item = QtWidgets.QListWidgetItem(f"{path}\n    {status}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, path)
            item.setData(QtCore.Qt.ItemDataRole.UserRole + 1, error)
            item.setToolTip(key_path or "")
            self.raster_list.addItem(item)
        self._update_info()

    def _remove_selected_raster(self):
        for item in self.raster_list.selectedItems():
            self.raster_list.takeItem(self.raster_list.row(item))
        self._update_info()

    def _update_info(self):
        n = self.raster_list.count()
        self.lbl_rasters_info.setText(self.tr("%d raster(s) selected") % n)

    def _raster_paths(self) -> list[str]:
        return [
            self.raster_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole)
            for i in range(self.raster_list.count())
        ]

    def btn_calculate(self):
        if not super().btn_calculate():
            return

        raster_paths = self._raster_paths()
        if not raster_paths:
            QtWidgets.QMessageBox.critical(
                self,
                self.tr("Error"),
                self.tr("Please add at least one land type-defining raster."),
            )
            return
        errors = [
            self.raster_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole + 1)
            for i in range(self.raster_list.count())
        ]
        errors = [error for error in errors if error]
        if errors:
            QtWidgets.QMessageBox.critical(
                self,
                self.tr("Class key error"),
                self.tr("Fix or remove these class key files first:\n\n%s")
                % "\n".join(errors),
            )
            return

        params = {
            "task_name": self.execution_name_le.text(),
            "task_notes": "",
            "raster_paths": raster_paths,
        }
        self.close()
        job_manager.submit_local_job_as_qgstask(
            params, script_name=self.LOCAL_SCRIPT_NAME, area_of_interest=self.aoi
        )
