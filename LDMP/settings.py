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

import csv
import functools
import hashlib
import json
import os
import uuid
from enum import Flag, auto
from pathlib import Path
from typing import ClassVar

import qgis.core
import qgis.gui
from qgis.gui import QgsOptionsPageWidget, QgsOptionsWidgetFactory
from qgis.PyQt import QtCore, QtGui, QtWidgets, uic
from qgis.PyQt.QtGui import QIcon
from qgis.utils import iface
from te_schemas.land_cover import LCClass

from . import api, areaofinterest, auth, conf, download, openFolder
from .conf import (
    OPTIONS_ICON,
    OPTIONS_TITLE,
    TR_ALL_REGIONS,
    Setting,
    get_dock_title,
    settings_manager,
)
from .constants import TIMEOUT, get_api_url
from .jobs.manager import job_manager
from .lc_setup import LccInfoUtils, LCClassInfo, get_default_esa_nesting
from .logger import log
from .utils import (
    FileUtils,
    compute_features_area_km2,
    features_geometry_wgs84,
    push_message,
)

ICON_PATH = os.path.join(os.path.dirname(__file__), "icons")

Ui_DlgLandCoverRestore, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgLandCoverRestore.ui")
)
Ui_DlgSettings, _ = uic.loadUiType(str(Path(__file__).parent / "gui/DlgSettings.ui"))
Ui_DlgSettingsEditForgotPassword, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgSettingsEditForgotPassword.ui")
)
Ui_DlgSettingsEditUpdate, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgSettingsEditUpdate.ui")
)
Ui_DlgSettingsLogin, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgSettingsLogin.ui")
)
Ui_DlgSettingsRegister, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgSettingsRegister.ui")
)
Ui_WidgetSelectArea, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/WidgetSelectArea.ui")
)
Ui_DlgAddSubnationalUnit, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/DlgAddSubnationalUnit.ui")
)
Ui_WidgetSettingsAdvanced, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/WidgetSettingsAdvanced.ui")
)
Ui_WidgetSettingsReport, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/WidgetSettingsReport.ui")
)
Ui_WidgetLandCoverCustomClassesManager, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/WidgetLCClassManage.ui")
)
Ui_WidgetLandCoverCustomClassEditor, _ = uic.loadUiType(
    str(Path(__file__).parent / "gui/WidgetLCClassEditor.ui")
)


settings = QtCore.QSettings()


class tr_settings(QtCore.QObject):
    def tr(txt):
        return QtCore.QCoreApplication.translate("tr_settings", txt)


# Function to indicate if child is a folder within parent
def is_subdir(child, parent):
    parent = os.path.normpath(os.path.realpath(parent))
    child = os.path.normpath(os.path.realpath(child))

    if not os.path.isdir(parent) or not os.path.isdir(child):
        return False
    elif child == parent:
        return True
    head, tail = os.path.split(child)

    if head == parent:
        return True
    elif tail == "":
        return False
    else:
        return is_subdir(head, parent)


def _get_user_email(auth_setup, warn=True):
    """get user email for a particular service from authConfig"""
    authConfig = auth.get_auth_config(auth_setup, warn=warn)
    if not authConfig:
        return None

    email = authConfig.config("username")
    if warn and email is None:
        QtWidgets.QMessageBox.critical(
            None,
            tr_settings.tr("Error"),
            tr_settings.tr(
                "Please setup access to {auth_setup.name} before using this function."
            ),
        )
        return None
    else:
        return email


class TrendsEarthSettings(Ui_DlgSettings, QgsOptionsPageWidget):
    message_bar: qgis.gui.QgsMessageBar

    def __init__(self, dock_widget, parent=None):
        QgsOptionsPageWidget.__init__(self, parent)

        self.setupUi(self)
        self.message_bar = qgis.gui.QgsMessageBar(self)
        self.layout().insertWidget(0, self.message_bar)
        self.dock_widget = dock_widget

        # Add subcomponent widgets
        self.widgetSettingsAdvanced = WidgetSettingsAdvanced(
            self.groupBox, self.dock_widget, message_bar=self.message_bar
        )
        self.verticalLayout_advanced.layout().insertWidget(
            0, self.widgetSettingsAdvanced
        )

        # LC configuration
        lcc_panel_stack = qgis.gui.QgsPanelWidgetStack()
        self.lcc_manager = LandCoverCustomClassesManager(
            self.groupbox_lc_config,
            self.scroll_area,
            self.groupBox,
            self.region_of_interest,
            lcc_panel_stack,
            msg_bar=self.message_bar,
        )
        lcc_panel_stack.setMainPanel(self.lcc_manager)
        self.lcc_layout.layout().insertWidget(0, lcc_panel_stack)

        # Report settings
        self.widget_settings_report = WidgetSettingsReport(
            self, message_bar=self.message_bar
        )
        self.reports_layout.layout().insertWidget(0, self.widget_settings_report)

        # Set Dialog UIs
        self.dlg_settings_register = DlgSettingsRegister()
        self.dlg_settings_login = DlgSettingsLogin()

        self.dlg_settings_register.authConfigInitialised.connect(
            self.selectDefaultAuthConfiguration
        )

        self.pushButton_register.clicked.connect(self.register)
        self.pushButton_login.clicked.connect(self.login)

        self.pushButton_update_profile.clicked.connect(self.update_profile)
        self.pushButton_delete_user.clicked.connect(self.delete)
        self.pushButton_forgot_pwd.clicked.connect(self.forgot_pwd)
        self.pushButton_logout.clicked.connect(self.logout)

        self.groupbox_lc_config.collapsedStateChanged.connect(
            self.collapsed_state_changed
        )

        self.settings = qgis.core.QgsSettings()

        self.area_widget = AreaWidget()
        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.area_widget)

        self.region_of_interest.setLayout(layout)

        # Load gui default value from settings
        auth_id = settings.value("trendsearth/auth")
        if auth_id is not None:
            self.authcfg_acs.setConfigId(auth_id)
        else:
            log("Authentication configuration id was not found")

        # load gui default value from settings
        self.reloadAuthConfigurations()

        self.api_client = api.APIClient(get_api_url(), TIMEOUT)

        # Update login UI state
        self.update_login_ui_state()

    def showEvent(self, event):
        """Update UI state when the settings dialog is shown"""
        super().showEvent(event)
        self.update_login_ui_state()
        # Reload area widget settings to ensure boundary selection is restored
        self.area_widget.load_settings()

    def apply(self):
        """This is called on OK click in the QGIS options panel."""

        old_base_dir = conf.settings_manager.get_value(conf.Setting.BASE_DIR)

        self.area_widget.save_settings()
        self.widgetSettingsAdvanced.update_settings()
        self.widget_settings_report.save_settings()
        if not self.lcc_manager.save_settings():
            log("Validation failed")
            return

        new_base_dir = conf.settings_manager.get_value(conf.Setting.BASE_DIR)
        if old_base_dir != new_base_dir:
            job_manager.clear_known_jobs()
            if hasattr(self, "dock_widget") and self.dock_widget:
                self.dock_widget.refresh_after_cache_update()

        if hasattr(self, "dock_widget") and self.dock_widget:
            offline_mode = settings_manager.get_value(Setting.OFFLINE_MODE)
            if offline_mode:
                self.dock_widget.pushButton_download.setEnabled(False)
                self.dock_widget.setWindowTitle(get_dock_title(offline_mode=True))
            else:
                self.dock_widget.pushButton_download.setEnabled(True)
                self.dock_widget.setWindowTitle(get_dock_title(offline_mode=False))

    def closeEvent(self, event):
        self.widgetSettingsAdvanced.closeEvent(event)
        self.area_widget.closeEvent(event)
        super().closeEvent(event)

    def reloadAuthConfigurations(self):
        authConfigId = settings.value(
            f"trends_earth/{auth.TE_API_AUTH_SETUP.key}", None
        )
        if not authConfigId:
            self.message_bar.pushMessage(
                "Trends.Earth",
                self.tr(
                    "Please register or login in order to use the cloud-based features of Trends.Earth"
                ),
                level=qgis.core.Qgis.Critical,
                duration=10,
            )
            return
        configs = qgis.core.QgsApplication.authManager().availableAuthMethodConfigs()
        if authConfigId not in configs:
            QtCore.QSettings().setValue(
                f"trends_earth/{auth.TE_API_AUTH_SETUP.key}", None
            )

        # Update UI state based on login status
        self.update_login_ui_state()

    def update_login_ui_state(self):
        """Update the UI elements based on current login state"""
        email = _get_user_email(auth.TE_API_AUTH_SETUP, warn=False)
        is_logged_in = email is not None

        # Enable logout button only if user is logged in
        self.pushButton_logout.setEnabled(is_logged_in)

        # Update button text based on login state
        if is_logged_in:
            self.pushButton_logout.setText(self.tr(f"Logout ({email})"))
        else:
            self.pushButton_logout.setText(self.tr("Logout"))

    def selectDefaultAuthConfiguration(self, authConfigId):
        self.reloadAuthConfigurations()
        # Update UI state after authentication changes
        self.update_login_ui_state()

    def collapsed_state_changed(self):
        state = self.groupbox_lc_config.isCollapsed()
        if state:
            # Group box is closed, set size to 25
            self.groupbox_lc_config.setFixedHeight(25)
        else:
            # Group box is open, set accourding to table size
            self.lcc_manager.set_table_height()

    def register(self):
        self.dlg_settings_register.exec()
        # Update UI state after registration dialog closes
        self.update_login_ui_state()
        #
        # if not authConfigId:
        #     self.message_bar.pushCritical(
        #         'Trends.Earth',
        #         self.tr('Please register in order to use Trends.Earth')
        #     )
        #
        #     return
        #

    def login(self):
        self.dlg_settings_login.exec()
        # Update UI state after login dialog closes
        self.update_login_ui_state()

    def forgot_pwd(self):
        dlg_settings_edit_forgot_password = DlgSettingsEditForgotPassword()
        dlg_settings_edit_forgot_password.exec()

    def logout(self):
        """Logout the current user from Trends.Earth"""
        email = _get_user_email(auth.TE_API_AUTH_SETUP, warn=False)

        if not email:
            QtWidgets.QMessageBox.information(
                None,
                self.tr("Information"),
                self.tr("No user is currently logged in."),
            )
            return

        reply = QtWidgets.QMessageBox.question(
            None,
            self.tr("Logout"),
            self.tr(
                f"Are you sure you want to logout user {email}? You will need to "
                "login again to access online features."
            ),
            QtWidgets.QMessageBox.Yes,
            QtWidgets.QMessageBox.No,
        )

        if reply == QtWidgets.QMessageBox.Yes:
            # Call the API client logout method to revoke tokens on server
            success = self.api_client.logout()

            if success:
                # Remove the authentication configuration
                auth.remove_current_auth_config(auth.TE_API_AUTH_SETUP)
                self.reloadAuthConfigurations()
                # Update UI state after logout
                self.update_login_ui_state()

                QtWidgets.QMessageBox.information(
                    None,
                    self.tr("Success"),
                    self.tr(f"Successfully logged out user {email}."),
                )
            else:
                QtWidgets.QMessageBox.warning(
                    None,
                    self.tr("Warning"),
                    self.tr(
                        "Logout may not have completed successfully on the server, "
                        "but local authentication has been cleared for user {}."
                    ).format(email),
                )

    def update_profile(self):
        user = self.api_client.get_user()

        if not user:
            return
        dlg_settings_edit_update = DlgSettingsEditUpdate(user)
        dlg_settings_edit_update.exec()

    def delete(self):
        email = _get_user_email(auth.TE_API_AUTH_SETUP)

        if not email:
            return

        reply = QtWidgets.QMessageBox.question(
            None,
            self.tr("Delete user?"),
            self.tr(
                f"Are you sure you want to delete the user {email}? All of your tasks will "
                "be lost and you will no longer be able to process data online "
                "using Trends.Earth."
            ),
            QtWidgets.QMessageBox.Yes,
            QtWidgets.QMessageBox.No,
        )

        if reply == QtWidgets.QMessageBox.Yes:
            resp = self.api_client.delete_user(email)

            if resp:
                QtWidgets.QMessageBox.information(
                    None,
                    self.tr("Success"),
                    self.tr(f"Trends.Earth user {email} deleted."),
                )
                # remove currently used config (as set in QSettings) and
                # trigger GUI
                auth.remove_current_auth_config(auth.TE_API_AUTH_SETUP)
                self.reloadAuthConfigurations()
                # Update UI state after account deletion
                self.update_login_ui_state()
            else:
                QtWidgets.QMessageBox.critical(
                    None,
                    self.tr("Error"),
                    self.tr(
                        "Failed to delete user account. Please check your internet "
                        "connection and try again. If the problem persists, please "
                        "contact the Trends.Earth support team."
                    ),
                )

    def on_accept(self):
        auth_id = self.authcfg_acs.configId()
        if auth_id != "":
            settings.setValue("trendsearth/auth", auth_id)
        else:
            log("Authentication configuration id not found")

        self.area_widget.save_settings()
        self.widgetSettingsAdvanced.update_settings()
        self.widget_settings_report.save_settings()
        if not self.lcc_manager.save_settings():
            log("Validation failed")
            return

        self.accept()


class AreaWidgetSection(Flag):
    """
    Defines main sections in the AreaWidget, primarily used to set which
    sections to hide/show.
    """

    COUNTRY = auto()
    REGION = auto()
    POINT = auto()
    FILE = auto()
    BUFFER = auto()
    NAME = auto()
    DISCLAIMER = auto()


# Field names that usually hold a human-readable name in boundary layers, in
# order of preference (compared case-insensitively)
_LABEL_FIELD_CANDIDATES = (
    "name",
    "shapename",
    "admin",
    "name_3",
    "name_2",
    "name_1",
    "name_0",
    "adm3_en",
    "adm2_en",
    "adm1_en",
    "adm0_en",
)


MIN_UNIT_INSIDE_REGION_PCT = 95.0


def guess_label_field(layer) -> str | None:
    """Return the layer field that most likely holds feature names, if any."""
    field_names = {field.name().casefold(): field.name() for field in layer.fields()}
    for candidate in _LABEL_FIELD_CANDIDATES:
        if candidate in field_names:
            return field_names[candidate]
    return None


def feature_label(feature, layer, label_field: str | None = None) -> str:
    """
    Label for a feature: the value of ``label_field`` when given, otherwise the
    layer's display expression, falling back to the feature id.
    """
    if label_field and layer.fields().indexOf(label_field) >= 0:
        value = feature[label_field]
        if value not in (None, "") and not qgis.core.QgsVariantUtils.isNull(value):
            return str(value)
    elif not label_field:
        display_expression = layer.displayExpression() or ""
        if display_expression:
            context = qgis.core.QgsExpressionContext()
            context.appendScopes(
                qgis.core.QgsExpressionContextUtils.globalProjectLayerScopes(layer)
            )
            context.setFeature(feature)
            value = qgis.core.QgsExpression(display_expression).evaluate(context)
            if value not in (None, "") and not qgis.core.QgsVariantUtils.isNull(value):
                return str(value)
    return str(feature.id())


class DlgAddSubnationalUnit(QtWidgets.QDialog, Ui_DlgAddSubnationalUnit):
    """
    Dialog for defining subnational analysis units, from a layer loaded in
    QGIS or from an uploaded polygon file.

    The checked features are combined into one unit, or become one unit each
    when "Create one unit per checked feature" is on.

    ``existing_units`` are the units already in the list. Features that belong
    to them are marked in the feature list, and unit names are made unique
    against them.
    """

    LABEL_ROLE = QtCore.Qt.UserRole + 1

    def __init__(self, parent=None, existing_units=None):
        super().__init__(parent)

        self.setupUi(self)

        self._existing_units = list(existing_units or [])

        # Temporary layer loaded from an uploaded file, kept alive for the
        # dialog lifetime so features can be read from it.
        self._upload_layer: qgis.core.QgsVectorLayer | None = None

        self.button_add_to_list.setEnabled(False)
        self.features_list.itemChanged.connect(self.update_add_button_state)
        self.features_list.itemChanged.connect(self.update_overlap_warning)
        self.features_filter.textChanged.connect(self.apply_features_filter)
        self.button_uncheck_all.clicked.connect(self.uncheck_all_features)
        self.checkbox_one_unit_per_feature.toggled.connect(self._on_bulk_toggled)
        self.label_field_combo.currentIndexChanged.connect(self._on_label_field_changed)

        self.unit_name.textChanged.connect(self.update_add_button_state)

        self.button_cancel.clicked.connect(self.reject)
        self.button_add_to_list.clicked.connect(self.accept)
        self.button_browse_file.clicked.connect(self.open_vector_browse)

        self.populate_layer_combo()
        self.layer_combo.currentIndexChanged.connect(self._on_source_changed)

        self.radio_from_layer.toggled.connect(self._on_method_toggled)
        self.radio_upload_file.toggled.connect(self._on_method_toggled)

        self._on_source_changed()

    def populate_layer_combo(self):
        self.layer_combo.clear()

        polygon_layers = [
            layer
            for layer in qgis.core.QgsProject.instance().mapLayers().values()
            if isinstance(layer, qgis.core.QgsVectorLayer)
            and layer.geometryType() == qgis.core.QgsWkbTypes.PolygonGeometry
        ]

        if not polygon_layers:
            self.layer_combo.addItem(self.tr("No polygon layers loaded"), None)
            self.layer_combo.setEnabled(False)
            return

        self.layer_combo.setEnabled(True)
        for layer in polygon_layers:
            self.layer_combo.addItem(
                self.tr("{} ({} features)").format(layer.name(), layer.featureCount()),
                layer.id(),
            )

    def current_layer(self):
        layer_id = self.layer_combo.currentData()

        if not layer_id:
            return None

        return qgis.core.QgsProject.instance().mapLayer(layer_id)

    def _active_layer(self):
        """The layer the features come from: the chosen one or the uploaded file."""
        if self.radio_from_layer.isChecked():
            return self.current_layer()
        return self._upload_layer

    def _on_source_changed(self, *args):
        """The layer or the uploaded file changed: reload labels and features."""
        self.populate_label_field_combo()
        self.populate_features_list()

    def populate_label_field_combo(self):
        """List the layer's fields, preselecting the one that looks like a name."""
        self.label_field_combo.blockSignals(True)
        self.label_field_combo.clear()
        self.label_field_combo.addItem(self.tr("Layer display name"), None)

        layer = self._active_layer()
        if layer is not None:
            for field in layer.fields():
                self.label_field_combo.addItem(field.name(), field.name())

            guessed = guess_label_field(layer)
            if guessed:
                self.label_field_combo.setCurrentIndex(
                    self.label_field_combo.findData(guessed)
                )

        self.label_field_combo.setEnabled(layer is not None)
        self.label_field_combo.blockSignals(False)

    def _on_label_field_changed(self, *args):
        self.populate_features_list(keep_checked=True)

    def _label_field(self) -> str | None:
        return self.label_field_combo.currentData()

    def _uses_active_source(self, unit: dict) -> bool:
        """True if the unit was made from the layer or file now shown."""
        if self.radio_from_layer.isChecked():
            layer = self.current_layer()
            return layer is not None and unit.get("layer_id") == layer.id()
        upload_path = unit.get("upload_file_path")
        return bool(upload_path) and upload_path == self.upload_file_path.text().strip()

    def _features_in_other_units(self) -> dict[int, str]:
        """Map feature id -> name of the existing unit that already uses it."""
        used = {}
        for unit in self._existing_units:
            if not self._uses_active_source(unit):
                continue
            for feature_id in unit.get("feature_ids") or []:
                used.setdefault(feature_id, unit.get("name") or "")
        return used

    def populate_features_list(
        self, keep_checked: bool = False, check_all: bool = False
    ):
        checked_ids = set(self.selected_feature_ids()) if keep_checked else set()

        self.features_list.blockSignals(True)
        self.features_list.clear()

        layer = self._active_layer()

        self.features_list.setEnabled(layer is not None)
        self.features_filter.setEnabled(layer is not None)
        self.button_uncheck_all.setEnabled(layer is not None)

        if layer is not None:
            label_field = self._label_field()
            used = self._features_in_other_units()
            labelled = sorted(
                (feature_label(feature, layer, label_field), feature.id())
                for feature in layer.getFeatures()
            )

            for label, feature_id in labelled:
                other_unit = used.get(feature_id)
                text = (
                    self.tr("{} (in unit '{}')").format(label, other_unit)
                    if other_unit is not None
                    else label
                )
                item = QtWidgets.QListWidgetItem(text)
                item.setData(QtCore.Qt.UserRole, feature_id)
                item.setData(self.LABEL_ROLE, label)
                item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
                item.setCheckState(
                    QtCore.Qt.Checked
                    if check_all or feature_id in checked_ids
                    else QtCore.Qt.Unchecked
                )
                if other_unit is not None:
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#9ca3af")))
                    item.setToolTip(
                        self.tr("Already part of the unit '{}'").format(other_unit)
                    )
                self.features_list.addItem(item)

        self.features_list.blockSignals(False)
        self.apply_features_filter()
        self.update_overlap_warning()
        self.update_add_button_state()

    def update_overlap_warning(self, *args):
        """Warn when checked features already belong to other units."""
        used = self._features_in_other_units()
        units = sorted(
            {
                used[feature_id]
                for feature_id in self.selected_feature_ids()
                if feature_id in used
            }
        )
        if units:
            self.label_overlap_warning.setText(
                self.tr(
                    "Some checked features already belong to other units "
                    "({}). Units should not overlap."
                ).format(", ".join(f"'{name}'" for name in units))
            )
        self.label_overlap_warning.setVisible(bool(units))

    def apply_features_filter(self, *args):
        """Hide features whose label does not contain the search text."""
        text = self.features_filter.text().strip().casefold()
        for row in range(self.features_list.count()):
            item = self.features_list.item(row)
            item.setHidden(bool(text) and text not in item.text().casefold())

    def uncheck_all_features(self):
        """Uncheck every feature, including those hidden by the search."""
        self.features_list.blockSignals(True)
        for row in range(self.features_list.count()):
            self.features_list.item(row).setCheckState(QtCore.Qt.Unchecked)
        self.features_list.blockSignals(False)
        self.update_overlap_warning()
        self.update_add_button_state()

    def _on_method_toggled(self):
        from_layer = self.radio_from_layer.isChecked()
        self.frame_from_layer.setEnabled(from_layer)
        self.frame_upload_file.setEnabled(not from_layer)
        self._on_source_changed()

    def _bulk_mode(self) -> bool:
        """True when each checked feature becomes its own unit."""
        return (
            self.checkbox_one_unit_per_feature.isVisibleTo(self)
            and self.checkbox_one_unit_per_feature.isChecked()
        )

    def _on_bulk_toggled(self, *args):
        bulk = self._bulk_mode()
        self.unit_name.setEnabled(not bulk)
        self.unit_name.setPlaceholderText(
            self.tr("Each unit is named after its feature") if bulk else ""
        )
        self.update_add_button_state()

    def update_add_button_state(self, *args):
        has_name = len(self.unit_name.text().strip()) > 0
        n_checked = len(self.selected_feature_ids())

        self.button_add_to_list.setText(
            self.tr("Add {} units to list").format(n_checked)
            if self._bulk_mode() and n_checked > 1
            else self.tr("Add to list")
        )
        self.button_add_to_list.setEnabled(
            n_checked > 0 and (has_name or self._bulk_mode())
        )

    def selected_feature_ids(self):
        return [
            self.features_list.item(row).data(QtCore.Qt.UserRole)
            for row in range(self.features_list.count())
            if self.features_list.item(row).checkState() == QtCore.Qt.Checked
        ]

    def get_unit_data(self):
        from_layer = self.radio_from_layer.isChecked()

        return {
            "name": self.unit_name.text().strip(),
            "source": self.tr("QGIS layer") if from_layer else self.tr("Uploaded file"),
            "layer": self._active_layer(),
            "feature_ids": self.selected_feature_ids(),
            "label_field": self._label_field(),
            "upload_file_path": None
            if from_layer
            else self.upload_file_path.text().strip(),
        }

    def get_units_data(self) -> list[dict]:
        """
        Return the unit(s) to add: one unit, or one per checked feature (named
        after the feature) when "Create one unit per checked feature" is on.
        """
        base = self.get_unit_data()
        if not self._bulk_mode():
            return [base]

        taken = {(unit.get("name") or "").casefold() for unit in self._existing_units}
        units = []
        for row in range(self.features_list.count()):
            item = self.features_list.item(row)
            if item.checkState() != QtCore.Qt.Checked:
                continue

            label = item.data(self.LABEL_ROLE) or str(item.data(QtCore.Qt.UserRole))
            name, n = label, 1
            while name.casefold() in taken:
                n += 1
                name = f"{label} ({n})"
            taken.add(name.casefold())

            units.append(
                {**base, "name": name, "feature_ids": [item.data(QtCore.Qt.UserRole)]}
            )
        return units

    def set_initial_data(
        self, name, layer_id, feature_ids, upload_file_path=None, label_field=None
    ):
        # Editing a single unit: creating one unit per feature does not apply
        self.checkbox_one_unit_per_feature.setChecked(False)
        self.checkbox_one_unit_per_feature.setVisible(False)
        self._on_bulk_toggled()

        self.unit_name.setText(name)

        if upload_file_path:
            layer = qgis.core.QgsVectorLayer(upload_file_path, "upload_preview", "ogr")
            if layer.isValid():
                self._upload_layer = layer
            self.upload_file_path.setText(upload_file_path)
            self.radio_upload_file.setChecked(True)
        else:
            self.radio_from_layer.setChecked(True)
            index = self.layer_combo.findData(layer_id)
            if index != -1:
                self.layer_combo.setCurrentIndex(index)

        self._on_source_changed()

        if label_field and self.label_field_combo.findData(label_field) != -1:
            self.label_field_combo.setCurrentIndex(
                self.label_field_combo.findData(label_field)
            )

        feature_ids = set(feature_ids or [])
        for row in range(self.features_list.count()):
            item = self.features_list.item(row)
            if item.data(QtCore.Qt.UserRole) in feature_ids:
                item.setCheckState(QtCore.Qt.Checked)

        self.update_add_button_state()

    def open_vector_browse(self):
        vector_file, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Select a polygon file defining the unit(s)"),
            str(Path.home()),
            self.tr("Vector file (*.shp *.zip *.kml *.kmz *.gpkg *.geojson)"),
        )

        if not vector_file:
            return

        layer = qgis.core.QgsVectorLayer(vector_file, "upload_preview", "ogr")

        if not layer.isValid():
            QtWidgets.QMessageBox.critical(
                self,
                self.tr("Invalid file"),
                self.tr(
                    "Could not load {}. Make sure it is a valid polygon vector file."
                ).format(vector_file),
            )
            return

        if layer.geometryType() != qgis.core.QgsWkbTypes.PolygonGeometry:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Not a polygon layer"),
                self.tr("The selected file does not contain polygon features."),
            )
            return

        self._upload_layer = layer
        self.upload_file_path.setText(vector_file)
        self.populate_label_field_combo()
        # All features start checked, so a file with a single polygon still
        # becomes one unit with no extra clicks
        self.populate_features_list(check_all=True)


class AreaWidget(QtWidgets.QWidget, Ui_WidgetSelectArea):
    admin_bounds_key: dict[str, download.Country]
    cities: dict[str, dict[str, download.City]]

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setupUi(self)

        self.canvas = iface.mapCanvas()
        self.vector_file = None
        self.current_cities_key: dict[str, str] = {}
        self.hide_on_choose_point = True

        self.admin_bounds_key = download.get_admin_bounds()

        if not self.admin_bounds_key:
            raise ValueError("Admin boundaries not available")

        self.cities = download.get_cities()

        if not self.cities:
            raise ValueError("Cities list not available")

        self.country_name_to_code: dict[str, str] = {}
        self.country_code_to_country: dict[str, download.Country] = {}
        self.country_code_to_name: dict[str, str] = {}

        self.area_admin_0.clear()
        for name in sorted(self.admin_bounds_key.keys()):
            country = self.admin_bounds_key[name]
            self.area_admin_0.addItem(name, country.code)
            self.country_name_to_code[name] = country.code
            self.country_code_to_country[country.code] = country
            self.country_code_to_name[country.code] = name

        # Connect signal handlers BEFORE populating to avoid triggering during init
        self.area_admin_0.currentIndexChanged.connect(self.populate_admin_1)
        self.area_admin_0.currentIndexChanged.connect(self.populate_cities)
        self.area_admin_0.currentIndexChanged.connect(self.generate_name_setting)

        self.secondLevel_area_admin_1.currentIndexChanged.connect(
            self.generate_name_setting
        )
        self.secondLevel_city.currentIndexChanged.connect(self.generate_name_setting)
        self.area_frompoint_point_x.textChanged.connect(self.generate_name_setting)
        self.area_frompoint_point_y.textChanged.connect(self.generate_name_setting)
        self.area_fromfile_file.textChanged.connect(self.generate_name_setting)
        self.buffer_size_km.valueChanged.connect(self.generate_name_setting)
        self.checkbox_buffer.toggled.connect(self.generate_name_setting)
        self.checkbox_subnational.toggled.connect(self.generate_name_setting)

        self.subnational_units = []
        self._setup_subnational_table()
        self.button_add_subnational_unit.clicked.connect(
            self.open_add_subnational_unit_dialog
        )

        # Initial population first
        self.populate_admin_1()
        self.populate_cities()

        # Load settings after initial population
        self.load_settings()

        self.area_fromfile_browse.clicked.connect(self.open_vector_browse)
        self.area_fromadmin.clicked.connect(self._on_admin_selected)
        self.area_fromfile.clicked.connect(self.area_type_toggle)

        self.radioButton_secondLevel_region.clicked.connect(
            self.radioButton_secondLevel_toggle
        )
        self.radioButton_secondLevel_city.clicked.connect(
            self.radioButton_secondLevel_toggle
        )

        icon = QtGui.QIcon(os.path.join(ICON_PATH, "map-marker.svg"))
        self.area_frompoint_choose_point.setIcon(icon)
        self.area_frompoint_choose_point.clicked.connect(self.point_chooser)
        # TODO: Set range to only accept valid coordinates for current map coordinate system
        self.area_frompoint_point_x.setValidator(QtGui.QDoubleValidator())
        # TODO: Set range to only accept valid coordinates for current map coordinate system
        self.area_frompoint_point_y.setValidator(QtGui.QDoubleValidator())
        self.area_frompoint.clicked.connect(self.area_type_toggle)

        # Setup point chooser
        self.choose_point_tool = qgis.gui.QgsMapToolEmitPoint(self.canvas)
        self.choose_point_tool.canvasClicked.connect(self.set_point_coords)

        self.generate_name_setting()

    def load_settings(self):
        area_from_option = settings_manager.get_value(Setting.AREA_FROM_OPTION)

        if area_from_option in {"country_region", "country_city"}:
            self.area_fromadmin.setChecked(True)
            self.groupbox_other_area_options.setCollapsed(False)
        elif area_from_option == "point":
            self.area_frompoint.setChecked(True)
            self.groupbox_other_area_options.setCollapsed(False)
        else:
            # Default: area from file (encouraged primary option)
            self.area_fromfile.setChecked(True)

        self.area_frompoint_point_x.setText(
            str(settings_manager.get_value(Setting.POINT_X))
        )
        self.area_frompoint_point_y.setText(
            str(settings_manager.get_value(Setting.POINT_Y))
        )
        self.area_fromfile_file.setText(
            settings_manager.get_value(Setting.VECTOR_FILE_PATH)
        )
        self.area_type_toggle()

        if area_from_option == "country_region":
            self.radioButton_secondLevel_region.setChecked(True)
        elif area_from_option == "country_city":
            self.radioButton_secondLevel_city.setChecked(True)
        self.radioButton_secondLevel_toggle()

        country_id = settings_manager.get_value(Setting.COUNTRY_ID) or ""
        legacy_country_name = settings_manager.get_value(Setting.COUNTRY_NAME)
        if not country_id and legacy_country_name:
            country_id = self.country_name_to_code.get(legacy_country_name, "")

        with QtCore.QSignalBlocker(self.area_admin_0):
            target_index = -1
            if country_id:
                target_index = self.area_admin_0.findData(country_id)
            if target_index == -1 and legacy_country_name:
                target_index = self.area_admin_0.findText(legacy_country_name)
            if target_index == -1:
                target_index = 0
            self.area_admin_0.setCurrentIndex(target_index)

        current_country_id = self.area_admin_0.currentData()

        region_id = settings_manager.get_value(Setting.REGION_ID) or ""
        legacy_region_name = settings_manager.get_value(Setting.REGION_NAME)
        if not region_id and legacy_region_name:
            region_id = self._region_id_from_name(
                current_country_id, legacy_region_name
            )

        self._populate_admin_1_for_country(current_country_id, region_id or None)

        city_id = settings_manager.get_value(Setting.CITY_ID) or ""
        legacy_city_name = settings_manager.get_value(Setting.CITY_NAME)
        legacy_city_mapping = settings_manager.get_value(Setting.CITY_KEY)
        if not city_id and legacy_city_name and isinstance(legacy_city_mapping, dict):
            legacy_city_id = legacy_city_mapping.get(legacy_city_name)
            if legacy_city_id:
                city_id = str(legacy_city_id)
        if not city_id and legacy_city_name:
            city_id = self._city_id_from_name(current_country_id, legacy_city_name)

        if area_from_option == "country_city":
            self._populate_cities_for_country(current_country_id, city_id or None)
        else:
            self._populate_cities_for_country(current_country_id, None)

        buffer_size = settings_manager.get_value(Setting.BUFFER_SIZE)

        if buffer_size:
            self.buffer_size_km.setValue(float(buffer_size))
        buffer_checked = settings_manager.get_value(Setting.BUFFER_CHECKED)
        self.checkbox_buffer.setChecked(buffer_checked)
        self.area_settings_name.setText(settings_manager.get_value(Setting.AREA_NAME))
        self.generate_name_setting()

        self.checkbox_subnational.setChecked(
            settings_manager.get_value(Setting.SUBNATIONAL_ENABLED)
        )
        self.frame_subnational.setVisible(self.checkbox_subnational.isChecked())

        try:
            self.subnational_units = json.loads(
                settings_manager.get_value(Setting.SUBNATIONAL_UNITS) or "[]"
            )
        except (TypeError, ValueError):
            self.subnational_units = []
        self._refresh_subnational_table()

    def populate_cities(self):
        country_code = self.area_admin_0.currentData()
        self._populate_cities_for_country(country_code, None)

    def _populate_cities_for_country(
        self,
        country_code: str | None,
        selected_city_id: str | None,
    ) -> None:
        with QtCore.QSignalBlocker(self.secondLevel_city):
            self.secondLevel_city.clear()
            self.current_cities_key = {}

            if not country_code:
                return

            country_cities = self.cities.get(country_code)
            if not country_cities:
                return

            sorted_cities = sorted(
                country_cities.values(), key=lambda city: city.name_en
            )

            for city in sorted_cities:
                wof_id = str(city.wof_id)
                self.secondLevel_city.addItem(city.name_en, wof_id)
                self.current_cities_key[city.name_en] = wof_id

            if self.secondLevel_city.count() == 0:
                return

            target_index = 0
            if selected_city_id:
                target_index = self.secondLevel_city.findData(str(selected_city_id))
            if target_index == -1:
                target_index = 0
            self.secondLevel_city.setCurrentIndex(target_index)

    def populate_admin_1(self):
        country_code = self.area_admin_0.currentData()
        self._populate_admin_1_for_country(country_code, None)

    def _populate_admin_1_for_country(
        self,
        country_code: str | None,
        selected_region_id: str | None,
    ) -> None:
        with QtCore.QSignalBlocker(self.secondLevel_area_admin_1):
            self.secondLevel_area_admin_1.clear()
            self.secondLevel_area_admin_1.addItem(TR_ALL_REGIONS, "")

            if not country_code:
                self.secondLevel_area_admin_1.setCurrentIndex(0)
                return

            country = self.country_code_to_country.get(country_code)
            if country and country.level1_regions:
                for region_name in sorted(country.level1_regions.keys()):
                    region_code = country.level1_regions[region_name]
                    self.secondLevel_area_admin_1.addItem(region_name, region_code)

            target_index = 0
            if selected_region_id:
                target_index = self.secondLevel_area_admin_1.findData(
                    str(selected_region_id)
                )
            if target_index == -1:
                target_index = 0
            self.secondLevel_area_admin_1.setCurrentIndex(target_index)

    def _region_id_from_name(
        self, country_code: str | None, region_name: str | None
    ) -> str:
        if not country_code or not region_name:
            return ""

        if region_name in {"All regions", TR_ALL_REGIONS}:
            return ""

        country = self.country_code_to_country.get(country_code)
        if not country or not country.level1_regions:
            return ""

        for name, region_code in country.level1_regions.items():
            if name == region_name:
                return region_code

        return ""

    def _city_id_from_name(
        self, country_code: str | None, city_name: str | None
    ) -> str:
        if not country_code or not city_name:
            return ""

        country_cities = self.cities.get(country_code)
        if not country_cities:
            return ""

        for wof_id, city in country_cities.items():
            if city.name_en == city_name:
                return str(wof_id)

        return ""

    def area_type_toggle(self):
        self.area_frompoint_point_x.setEnabled(self.area_frompoint.isChecked())
        self.area_frompoint_point_y.setEnabled(self.area_frompoint.isChecked())
        self.area_frompoint_choose_point.setEnabled(self.area_frompoint.isChecked())

        self.area_admin_0.setEnabled(self.area_fromadmin.isChecked())
        self.first_level_label.setEnabled(self.area_fromadmin.isChecked())
        self.second_level.setEnabled(self.area_fromadmin.isChecked())

        self.area_fromfile_file.setEnabled(self.area_fromfile.isChecked())
        self.area_fromfile_browse.setEnabled(self.area_fromfile.isChecked())
        self.generate_name_setting()

    def _on_admin_selected(self):
        """Show the boundary disclaimer every time user selects Country/Region.
        If they decline, revert to 'Area from file'."""
        disclaimer = self.tr(
            "<p>The provided boundaries are from "
            "<a href='https://www.geoboundaries.org'>geoBoundaries</a> and are "
            "under a <a href='https://creativecommons.org/licenses/by/4.0/'>CC BY 4.0</a> "
            "license.</p>"
            "<p>The boundaries and names used, and the designations used, in "
            "Trends.Earth do not imply official endorsement or acceptance by "
            "Conservation International Foundation, or by its partner organizations "
            "and contributors.</p>"
            "<p>Do you wish to continue using these boundaries?</p>"
        )
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Boundary data disclaimer"),
            disclaimer,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            self.area_fromfile.setChecked(True)

        self.area_type_toggle()

    def radioButton_secondLevel_toggle(self):
        self.secondLevel_area_admin_1.setEnabled(
            self.radioButton_secondLevel_region.isChecked()
        )
        self.secondLevel_city.setEnabled(
            not self.radioButton_secondLevel_region.isChecked()
        )
        self.generate_name_setting()

    def point_chooser(self):
        log("Choosing point from canvas...")

        self.canvas.setMapTool(self.choose_point_tool)

        msg_bar = iface.messageBar()
        msg_duration = 5

        # Check layers
        if qgis.core.QgsProject.instance().count() == 0:
            push_message(
                msg_bar,
                self.tr("The map must have at least one layer."),
                "",
                qgis.core.Qgis.Warning,
                msg_duration,
            )
            return

        if self.hide_on_choose_point:
            self.window().hide()

        push_message(
            msg_bar,
            self.tr("Click the map to choose a point."),
            "",
            qgis.core.Qgis.Info,
            msg_duration,
        )

    def set_section_visibility(self, sections: AreaWidgetSection, show=False):
        """
        Specify one or more sections to hide with support for bitwise
        operators.
        """
        # Country (and region)
        if bool(sections & AreaWidgetSection.COUNTRY):
            self.area_fromadmin.setVisible(show)
            self.frame_country_region.setVisible(show)

        # Region
        if bool(sections & AreaWidgetSection.REGION):
            self.second_level_label.setVisible(show)
            self.second_level.setVisible(show)

        # Point
        if bool(sections & AreaWidgetSection.POINT):
            self.area_frompoint.setVisible(show)
            self.frame_area_frompoint.setVisible(show)

        # File
        if bool(sections & AreaWidgetSection.FILE):
            self.area_fromfile.setVisible(show)
            self.frame_area_fromfile.setVisible(show)

        # Buffer
        if bool(sections & AreaWidgetSection.BUFFER):
            self.checkbox_buffer.setVisible(show)
            self.frame.setVisible(show)

        # Name
        if bool(sections & AreaWidgetSection.NAME):
            self.label_2.setVisible(show)
            self.area_settings_name.setVisible(show)

        self.updateGeometry()

    def generate_name_setting(self):
        if self.area_fromadmin.isChecked():
            if self.radioButton_secondLevel_region.isChecked():
                name = "{}-{}".format(
                    self.area_admin_0.currentText().lower().replace(" ", "-"),
                    self.secondLevel_area_admin_1.currentText()
                    .lower()
                    .replace(" ", "-"),
                )
            else:
                name = "{}-{}".format(
                    self.area_admin_0.currentText().lower().replace(" ", "-"),
                    self.secondLevel_city.currentText().lower().replace(" ", "-"),
                )
        elif self.area_frompoint.isChecked():
            if (
                self.area_frompoint_point_x.text() != ""
                and self.area_frompoint_point_y.text() != ""
            ):
                name = f"pt-lon{float(self.area_frompoint_point_x.text()):.3f}lat{float(self.area_frompoint_point_y.text()):.3f}"
            else:
                return
        elif self.area_fromfile.isChecked():
            if self.area_fromfile_file.text() != "":
                layer = qgis.core.QgsVectorLayer(
                    self.area_fromfile_file.text(), "area", "ogr"
                )

                if layer.isValid():
                    centroid = layer.extent().center()
                    # Store point in EPSG:4326 crs
                    coord_transform = qgis.core.QgsCoordinateTransform(
                        layer.sourceCrs(),
                        qgis.core.QgsCoordinateReferenceSystem("EPSG:4326"),
                        qgis.core.QgsProject.instance(),
                    )
                    point = coord_transform.transform(centroid)
                    name = f"shape-lon{point.x():.3f}lat{point.y():.3f}"
                else:
                    return
            else:
                return

        if self.checkbox_buffer.isChecked():
            name = f"{name}-buffer-{self.buffer_size_km.value():.3f}"

        if self.checkbox_subnational.isChecked() and self.subnational_units:
            name = f"{name}-subnational-{len(self.subnational_units)}units"

        self.area_settings_name.setText(name)

    def set_point_coords(self, point, button):
        log("Set point coords")
        # TODO: Show a messagebar while tool is active, and then remove the bar when a point is chosen.
        self.point = point
        # Disable the choose point tool
        self.canvas.setMapTool(qgis.gui.QgsMapToolPan(self.canvas))
        # Don't reset_tab_on_show as it would lead to return to first tab after
        # using the point chooser
        self.window().reset_tab_on_showEvent = False
        self.window().show()
        self.window().reset_tab_on_showEvent = True
        self.point = self.canvas.getCoordinateTransform().toMapCoordinates(
            self.canvas.mouseLastXY()
        )

        # Store point in EPSG:4326 crs
        transform_instance = qgis.core.QgsCoordinateTransform(
            qgis.core.QgsProject.instance().crs(),
            qgis.core.QgsCoordinateReferenceSystem("EPSG:4326"),
            qgis.core.QgsProject.instance(),
        )
        transformed_point = transform_instance.transform(self.point)

        log(f"Chose point: {transformed_point.x()}, {transformed_point.y()}.")
        self.area_frompoint_point_x.setText(f"{transformed_point.x():.8f}")
        self.area_frompoint_point_y.setText(f"{transformed_point.y():.8f}")

    def open_vector_browse(self):
        initial_path = settings_manager.get_value(Setting.VECTOR_FILE_PATH)

        if not initial_path:
            initial_path = settings_manager.get_value(Setting.VECTOR_FILE_DIR)

        if not initial_path:
            initial_path = str(Path.home())

        vector_file, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Select a file defining the area of interest"),
            initial_path,
            self.tr("Vector file (*.shp *.kml *.kmz *.geojson)"),
        )

        if vector_file:
            if os.access(vector_file, os.R_OK):
                self.vector_file = vector_file
                self.area_fromfile_file.setText(vector_file)

                return True
            else:
                QtWidgets.QMessageBox.critical(
                    None,
                    self.tr("Error"),
                    self.tr(f"Cannot read {vector_file}. Choose a different file."),
                )

                return False
        else:
            return False

    def save_settings(self):
        country_id = ""
        region_id = ""
        city_id = ""
        point = (
            self.area_frompoint_point_x.text(),
            self.area_frompoint_point_y.text(),
        )
        vector_path = self.area_fromfile_file.text()

        if self.area_fromadmin.isChecked():
            current_country_data = self.area_admin_0.currentData()
            if current_country_data is not None:
                country_id = str(current_country_data)

            if self.radioButton_secondLevel_region.isChecked():
                area_name = "country_region"
                current_region_data = self.secondLevel_area_admin_1.currentData()
                if current_region_data:
                    region_id = str(current_region_data)
                city_id = ""
            else:
                area_name = "country_city"
                current_city_data = self.secondLevel_city.currentData()
                if current_city_data:
                    city_id = str(current_city_data)
                region_id = ""
        elif self.area_frompoint.isChecked():
            area_name = "point"
        elif self.area_fromfile.isChecked():
            area_name = "vector_layer"
        else:
            raise RuntimeError("Invalid area type")

        settings_manager.write_value(Setting.AREA_FROM_OPTION, area_name)

        settings_manager.write_value(Setting.COUNTRY_ID, country_id)
        settings_manager.write_value(Setting.REGION_ID, region_id)
        settings_manager.write_value(Setting.CITY_ID, city_id)

        settings_manager.write_value(Setting.POINT_X, point[0])
        settings_manager.write_value(Setting.POINT_Y, point[1])
        settings_manager.write_value(Setting.VECTOR_FILE_PATH, vector_path)
        vector_dir = str(Path(vector_path).parent) if vector_path else ""
        settings_manager.write_value(Setting.VECTOR_FILE_DIR, vector_dir)
        settings_manager.write_value(
            Setting.BUFFER_CHECKED, self.checkbox_buffer.isChecked()
        )
        settings_manager.write_value(Setting.BUFFER_SIZE, self.buffer_size_km.value())
        settings_manager.write_value(Setting.AREA_NAME, self.area_settings_name.text())
        settings_manager.write_value(
            Setting.SUBNATIONAL_ENABLED, self.checkbox_subnational.isChecked()
        )
        settings_manager.write_value(
            Setting.SUBNATIONAL_UNITS, json.dumps(self.subnational_units)
        )

        log("area settings have been saved")

        # The region may have changed, so recheck where each unit lies
        if self._ensure_inside_region_values():
            for row, unit in enumerate(self.subnational_units):
                self._set_inside_region_item(row, unit)

    def _setup_subnational_table(self):
        self.table_subnational_units.setColumnCount(7)
        self.table_subnational_units.setHorizontalHeaderLabels(
            [
                "",
                "Unit name",
                "Source",
                "Features",
                "Area (approx.)",
                self.tr("Inside region"),
                "",
            ]
        )
        header = self.table_subnational_units.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(6, QtWidgets.QHeaderView.Fixed)
        self.table_subnational_units.setColumnWidth(6, 190)
        self.table_subnational_units.verticalHeader().setVisible(False)
        self._refresh_subnational_table()

    def _refresh_subnational_table(self):
        self.table_subnational_units.setRowCount(0)

        if not self.subnational_units:
            # No units defined yet; show the empty-state placeholder row.
            self.table_subnational_units.setRowCount(1)
            placeholder = QtWidgets.QTableWidgetItem(
                self.tr('No subnational units defined yet, use "Add unit" below.')
            )
            placeholder.setTextAlignment(QtCore.Qt.AlignCenter)
            placeholder.setFlags(QtCore.Qt.ItemIsEnabled)
            self.table_subnational_units.setSpan(0, 0, 1, 7)
            self.table_subnational_units.setItem(0, 0, placeholder)
            self.label_subnational_count.setText(self.tr("0 units defined"))
            return

        self._ensure_inside_region_values()

        self.table_subnational_units.setRowCount(len(self.subnational_units))
        total_area_km2 = 0.0

        for row, unit in enumerate(self.subnational_units):
            self.table_subnational_units.setItem(
                row, 0, QtWidgets.QTableWidgetItem(str(row + 1))
            )
            self.table_subnational_units.setItem(
                row, 1, QtWidgets.QTableWidgetItem(unit["name"])
            )
            self.table_subnational_units.setItem(
                row, 2, QtWidgets.QTableWidgetItem(unit["source"])
            )

            feature_labels = unit.get("feature_labels") or []
            if not feature_labels:
                features_text = self.tr("—")
            elif len(feature_labels) <= 2:
                features_text = ", ".join(feature_labels)
            else:
                features_text = self.tr("{} features").format(len(feature_labels))
            features_item = QtWidgets.QTableWidgetItem(features_text)
            features_item.setToolTip(", ".join(feature_labels))
            self.table_subnational_units.setItem(row, 3, features_item)

            self.table_subnational_units.setItem(
                row,
                4,
                QtWidgets.QTableWidgetItem(
                    self.tr("{:,.0f} km2").format(unit["area_km2"])
                ),
            )
            self._set_inside_region_item(row, unit)
            self.table_subnational_units.setCellWidget(
                row, 6, self._build_subnational_row_actions(row)
            )
            total_area_km2 += unit["area_km2"]

        self.label_subnational_count.setText(
            self.tr("{} unit(s) defined, covering {:,.0f} km2").format(
                len(self.subnational_units), total_area_km2
            )
        )

        self.generate_name_setting()

    def _ensure_inside_region_values(self) -> bool:
        """
        Make sure each unit's "inside region" value was computed for the
        current region of interest, recomputing the ones that were not. Returns
        True if any value changed.
        """
        signature = areaofinterest.region_signature()
        stale = [
            unit
            for unit in self.subnational_units
            if unit.get("region_signature") != signature
        ]
        if not stale:
            return False

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for unit in stale:
                try:
                    geometry = areaofinterest.aoi_from_unit(unit).get_unary_geometry()
                    unit["inside_region_pct"] = areaofinterest.percent_inside_region(
                        geometry
                    )
                except (RuntimeError, ValueError) as e:
                    log(
                        f"Could not check unit '{unit.get('name')}' against region: {e}"
                    )
                    unit["inside_region_pct"] = None
                unit["region_signature"] = signature
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self._persist_subnational_units()
        return True

    def _set_inside_region_item(self, row: int, unit: dict):
        pct = unit.get("inside_region_pct")
        if pct is None:
            item = QtWidgets.QTableWidgetItem(self.tr("—"))
            item.setToolTip(
                self.tr(
                    "Not available: no region of interest is set, or the unit "
                    "could not be read."
                )
            )
        else:
            item = QtWidgets.QTableWidgetItem(f"{pct:.1f}%")
            if pct < MIN_UNIT_INSIDE_REGION_PCT:
                item.setForeground(QtGui.QBrush(QtGui.QColor("#b45309")))
                item.setToolTip(
                    self.tr(
                        "Only part of this unit lies inside the region of interest."
                    )
                )
        item.setTextAlignment(QtCore.Qt.AlignCenter)
        self.table_subnational_units.setItem(row, 5, item)

    def _build_subnational_row_actions(self, row):
        widget = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(widget)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(4)

        button_edit = QtWidgets.QPushButton(
            QIcon(os.path.join(ICON_PATH, "mActionToggleEditing.svg")),
            self.tr("Edit"),
        )
        button_edit.clicked.connect(functools.partial(self.edit_subnational_unit, row))
        layout.addWidget(button_edit)

        button_delete = QtWidgets.QPushButton(
            QIcon(os.path.join(ICON_PATH, "mActionDeleteSelected.svg")),
            self.tr("Delete"),
        )
        button_delete.setToolTip(self.tr("Remove this unit"))
        button_delete.clicked.connect(
            functools.partial(self.delete_subnational_unit, row)
        )
        layout.addWidget(button_delete)

        return widget

    def open_add_subnational_unit_dialog(self):
        dialog = DlgAddSubnationalUnit(self, existing_units=self.subnational_units)

        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            units = [
                self._unit_dict_from_data(unit_data)
                for unit_data in dialog.get_units_data()
            ]
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        units = self._confirm_units_inside_region(units)
        units = self.confirm_unit_overlaps(
            self.subnational_units + units,
            range(
                len(self.subnational_units), len(self.subnational_units) + len(units)
            ),
        )

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for unit in units:
                unit["id"] = str(uuid.uuid4())
                unit["stored_geometry_path"] = self._save_unit_geometry(unit)
                self.subnational_units.append(unit)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        if units:
            self._persist_subnational_units()
            self._refresh_subnational_table()

    def edit_subnational_unit(self, row):
        unit = self.subnational_units[row]

        dialog = DlgAddSubnationalUnit(
            self,
            existing_units=[
                u for i, u in enumerate(self.subnational_units) if i != row
            ],
        )
        dialog.set_initial_data(
            unit["name"],
            unit.get("layer_id"),
            unit.get("feature_ids"),
            upload_file_path=unit.get("upload_file_path"),
            label_field=unit.get("label_field"),
        )

        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            updated_unit = self._unit_dict_from_data(dialog.get_unit_data())
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        if not self._confirm_units_inside_region([updated_unit]):
            return

        candidate_units = list(self.subnational_units)
        candidate_units[row] = updated_unit
        if not self.confirm_unit_overlaps(candidate_units, [row]):
            return

        updated_unit["id"] = unit.get("id") or str(uuid.uuid4())
        updated_unit["stored_geometry_path"] = self._save_unit_geometry(updated_unit)
        self.subnational_units[row] = updated_unit
        self._persist_subnational_units()
        self._refresh_subnational_table()

    def _confirm_units_inside_region(self, units: list[dict]) -> list[dict]:
        """
        Warn about units that are mostly outside the region of interest and ask
        whether to add them anyway. Returns the units to add.
        """
        outside = [
            unit
            for unit in units
            if unit.get("inside_region_pct") is not None
            and unit["inside_region_pct"] < MIN_UNIT_INSIDE_REGION_PCT
        ]
        if not outside:
            return units

        listing = "\n".join(
            f"• {unit['name']}: {unit['inside_region_pct']:.1f}%" for unit in outside
        )
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setWindowTitle(self.tr("Unit outside the region of interest"))
        box.setText(
            self.tr(
                "Less than {:.0f}% of the following units lies inside the "
                "region of interest:\n\n{}\n\n"
                "Results are only calculated where the data covers the unit, "
                "so check that the region and the unit are the ones you intend."
            ).format(MIN_UNIT_INSIDE_REGION_PCT, listing)
        )
        add_button = box.addButton(
            self.tr("Add anyway"), QtWidgets.QMessageBox.AcceptRole
        )
        box.addButton(self.tr("Do not add"), QtWidgets.QMessageBox.RejectRole)
        box.exec()

        if box.clickedButton() is add_button:
            return units
        return [unit for unit in units if unit not in outside]

    def confirm_unit_overlaps(self, units: list[dict], changed) -> list[dict]:
        changed = list(changed)
        if not changed:
            return []
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            overlaps = [
                overlap
                for overlap in areaofinterest.find_unit_overlaps(units)
                if overlap.first in changed or overlap.second in changed
            ]
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if overlaps:
            box = QtWidgets.QMessageBox(self)
            box.setIcon(QtWidgets.QMessageBox.Warning)
            box.setWindowTitle(self.tr("Overlapping subnational units"))
            box.setText(areaofinterest.describe_unit_overlaps(units, overlaps))
            keep_button = box.addButton(
                self.tr("Allow overlap"), QtWidgets.QMessageBox.AcceptRole
            )
            discard_button = box.addButton(
                self.tr("Discard overlapping changes"),
                QtWidgets.QMessageBox.RejectRole,
            )
            box.setDefaultButton(discard_button)
            box.exec()
            if box.clickedButton() is not keep_button:
                overlapping = {i for o in overlaps for i in (o.first, o.second)}
                changed = [i for i in changed if i not in overlapping]
        return [units[i] for i in changed]

    def delete_subnational_unit(self, row):
        unit = self.subnational_units[row]

        answer = QtWidgets.QMessageBox.warning(
            self,
            self.tr("Remove subnational unit"),
            self.tr('Remove the unit "{}"? This cannot be undone.').format(
                unit["name"]
            ),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )

        if answer != QtWidgets.QMessageBox.Yes:
            return

        stored_path = unit.get("stored_geometry_path")
        if stored_path and os.path.isfile(stored_path):
            try:
                os.remove(stored_path)
            except OSError:
                pass

        del self.subnational_units[row]
        self._persist_subnational_units()
        self._refresh_subnational_table()

    def _persist_subnational_units(self):
        """
        Save the unit list right away. Adding, editing or removing a unit
        already rewrites or deletes its geometry file in BASE_DIR, so the
        stored list must follow, otherwise other dialogs (e.g. the SDG
        summary) keep seeing the previous version of the unit until the
        settings page is saved.
        """
        settings_manager.write_value(
            Setting.SUBNATIONAL_UNITS, json.dumps(self.subnational_units)
        )

    def _unit_dict_from_data(self, unit_data):
        layer = unit_data["layer"]
        label_field = unit_data.get("label_field")

        return {
            "name": unit_data["name"],
            "source": unit_data["source"],
            "area_km2": compute_features_area_km2(layer, unit_data["feature_ids"]),
            "layer_id": layer.id() if layer is not None else None,
            "feature_ids": unit_data["feature_ids"],
            "feature_labels": self._get_feature_labels(
                layer, unit_data["feature_ids"], label_field
            ),
            "label_field": label_field,
            "upload_file_path": unit_data.get("upload_file_path"),
            "inside_region_pct": areaofinterest.percent_inside_region(
                features_geometry_wgs84(layer, unit_data["feature_ids"])
            ),
            "region_signature": areaofinterest.region_signature(),
        }

    def _save_unit_geometry(self, unit: dict) -> str | None:
        """
        Union the unit's features and write them to a GeoPackage inside
        BASE_DIR/subnational_units/.
        """
        upload_path = unit.get("upload_file_path")
        layer_id = unit.get("layer_id")
        feature_ids = unit.get("feature_ids") or []

        if upload_path:
            src_layer = qgis.core.QgsVectorLayer(upload_path, "upload_preview", "ogr")
        elif layer_id:
            src_layer = qgis.core.QgsProject.instance().mapLayer(layer_id)
        else:
            return None

        if src_layer is None or not src_layer.isValid():
            return None

        # A file can define several units, so only use the unit's own features
        request = qgis.core.QgsFeatureRequest()
        if feature_ids:
            request.setFilterFids(feature_ids)
        geometries = [f.geometry() for f in src_layer.getFeatures(request)]

        if not geometries:
            return None

        combined = qgis.core.QgsGeometry.unaryUnion(geometries)

        unit_id = unit.get("id")
        if not unit_id:
            return None

        base_dir = Path(settings_manager.get_value(Setting.BASE_DIR))
        units_dir = base_dir / "subnational_units"
        units_dir.mkdir(parents=True, exist_ok=True)
        gpkg_path = str(units_dir / f"{unit_id}.gpkg")

        mem_layer = qgis.core.QgsVectorLayer(
            "MultiPolygon?crs=EPSG:4326", "unit", "memory"
        )
        provider = mem_layer.dataProvider()
        feat = qgis.core.QgsFeature()
        crs_src = src_layer.crs()
        crs_dst = qgis.core.QgsCoordinateReferenceSystem("EPSG:4326")
        transform = qgis.core.QgsCoordinateTransform(
            crs_src, crs_dst, qgis.core.QgsProject.instance()
        )
        combined.transform(transform)
        canonical = qgis.core.QgsGeometry(combined)
        canonical.normalize()
        unit["geometry_hash"] = hashlib.sha256(
            canonical.asWkt(6).encode("utf-8")
        ).hexdigest()
        feat.setGeometry(combined)
        provider.addFeature(feat)
        mem_layer.updateExtents()

        options = qgis.core.QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        options.fileEncoding = "UTF-8"
        error, msg, _, _ = qgis.core.QgsVectorFileWriter.writeAsVectorFormatV3(
            mem_layer,
            gpkg_path,
            qgis.core.QgsProject.instance().transformContext(),
            options,
        )

        if error != qgis.core.QgsVectorFileWriter.NoError:
            log(f"Failed to save subnational unit geometry to {gpkg_path}: {msg}")
            return None

        return gpkg_path

    def _get_feature_labels(self, layer, feature_ids, label_field=None):
        if layer is None or not feature_ids:
            return []

        request = qgis.core.QgsFeatureRequest().setFilterFids(feature_ids)

        return sorted(
            feature_label(feature, layer, label_field)
            for feature in layer.getFeatures(request)
        )


class ProfileFormMixin:
    """
    Mixin class providing shared functionality for user profile forms
    (registration and profile update dialogs).
    """

    def _N(s):
        return QtCore.QT_TRANSLATE_NOOP("tr_settings", s)

    GENDER_OPTIONS: ClassVar[list[tuple[str, str]]] = [
        ("", ""),
        (_N("Woman"), "woman"),
        (_N("Man"), "man"),
        (_N("Non-binary"), "non_binary"),
        (_N("Prefer to self-describe"), "self_describe"),
        (_N("Prefer not to say"), "prefer_not_to_say"),
    ]

    PURPOSE_OPTIONS: ClassVar[list[tuple[str, str]]] = [
        ("", ""),
        (_N("National/International Reporting (UNCCD, SDGs, etc.)"), "reporting"),
        (_N("Academic Research"), "academic_research"),
        (_N("Policy Development & Planning"), "policy_planning"),
        (_N("Land Restoration/Management Planning"), "land_restoration"),
        (_N("Project Monitoring & Evaluation"), "project_monitoring"),
        (_N("Environmental Impact Assessment"), "environmental_assessment"),
        (_N("Agriculture/Forestry Planning"), "agriculture_forestry"),
        (_N("Teaching & Education"), "teaching_education"),
        (_N("Conservation Planning"), "conservation_planning"),
        (_N("Commercial Services/Products"), "commercial"),
        (_N("Community/Grassroots Initiatives"), "community_initiatives"),
        (_N("Other"), "other"),
    ]

    SECTOR_OPTIONS: ClassVar[list[tuple[str, str]]] = [
        ("", ""),
        (_N("Government - Environment/Natural Resources"), "gov_environment"),
        (_N("Government - Agriculture"), "gov_agriculture"),
        (_N("Government - Land Management/Planning"), "gov_land_management"),
        (_N("Government - Other"), "gov_other"),
        (_N("International/Multilateral Organization"), "international_org"),
        (_N("NGO - Development/Aid"), "ngo_development"),
        (_N("NGO - Community-Based"), "ngo_community"),
        (_N("NGO - Conservation"), "ngo_conservation"),
        (_N("NGO - Other"), "ngo_other"),
        (_N("Academic/Research Institution"), "academic"),
        (_N("Consulting/Professional Services"), "consulting"),
        (_N("Private Sector - Agriculture/Forestry"), "private_agri_forestry"),
        (_N("Private Sector - Other"), "private_other"),
        (_N("Independent Researcher"), "independent_researcher"),
        (_N("Student"), "student"),
        (_N("Other"), "other"),
    ]

    def _populate_profile_combos(self):
        """Populate the gender, purpose, and sector combo boxes."""
        for label, value in self.GENDER_OPTIONS:
            self.gender_identity.addItem(tr_settings.tr(label) if label else "", value)

        for label, value in self.PURPOSE_OPTIONS:
            self.purpose_of_use.addItem(tr_settings.tr(label) if label else "", value)

        for label, value in self.SECTOR_OPTIONS:
            self.sector.addItem(tr_settings.tr(label) if label else "", value)

    def _setup_conditional_fields(self):
        """Setup initial visibility and connect signals for conditional fields."""
        # Initially hide conditional fields
        self.label_gender_description.setVisible(False)
        self.gender_identity_description.setVisible(False)
        self.label_sector_other.setVisible(False)
        self.sector_other.setVisible(False)
        self.label_purpose_other.setVisible(False)
        self.purpose_of_use_other.setVisible(False)

        # Connect signals for conditional field visibility
        self.gender_identity.currentIndexChanged.connect(self._on_gender_changed)
        self.sector.currentIndexChanged.connect(self._on_sector_changed)
        self.purpose_of_use.currentIndexChanged.connect(self._on_purpose_changed)

    def _on_gender_changed(self, index):
        show = self.gender_identity.currentData() == "self_describe"
        self.label_gender_description.setVisible(show)
        self.gender_identity_description.setVisible(show)

    def _on_sector_changed(self, index):
        show = self.sector.currentData() == "other"
        self.label_sector_other.setVisible(show)
        self.sector_other.setVisible(show)

    def _on_purpose_changed(self, index):
        purpose = self.purpose_of_use.currentData()
        self.label_purpose_other.setVisible(purpose == "other")
        self.purpose_of_use_other.setVisible(purpose == "other")

    def _validate_profile_fields(self):
        """
        Validate required profile fields. Returns True if valid, False otherwise.
        Shows error messages for invalid fields.
        """
        if not self.email.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your email address.")
            )
            return False

        if not self.name.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your name.")
            )
            return False

        if not self.organization.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your organization.")
            )
            return False

        if not self.sector.currentText():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Select your sector.")
            )
            return False

        if not self.purpose_of_use.currentText():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Select your purpose of use.")
            )
            return False

        if not self.country.currentText():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Select your country.")
            )
            return False

        # Validate GEE license acknowledgment
        if not self.gee_license_acknowledged.isChecked():
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "You must acknowledge responsibility for GEE "
                    "commercial licensing if needed."
                ),
            )
            return False

        # Validate sector "Other" has description
        if (
            self.sector.currentData() == "other"
            and not self.sector_other.text().strip()
        ):
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr("Please specify your sector."),
            )
            return False

        # Validate purpose of use "Other" has description
        if (
            self.purpose_of_use.currentData() == "other"
            and not self.purpose_of_use_other.text().strip()
        ):
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr("Please specify your purpose of use."),
            )
            return False

        # Validate gender self-describe has description
        if (
            self.gender_identity.currentData() == "self_describe"
            and not self.gender_identity_description.text().strip()
        ):
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr("Please provide your gender identity description."),
            )
            return False

        return True


class DlgSettingsRegister(ProfileFormMixin, QtWidgets.QDialog, Ui_DlgSettingsRegister):
    authConfigInitialised = QtCore.pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setupUi(self)

        self.admin_bounds_key = download.get_admin_bounds()
        self.country.addItem("")  # Empty default to force selection
        self.country.addItems(sorted(self.admin_bounds_key.keys()))

        # Use mixin methods to populate combos and setup conditional fields
        self._populate_profile_combos()
        self._setup_conditional_fields()

        self.buttonBox.accepted.connect(self.register)
        self.buttonBox.rejected.connect(self.close)

        self.api_client = api.APIClient(get_api_url(), TIMEOUT)

    def register(self):
        # Basic email format validation (additional to shared validation)
        email = self.email.text().strip()
        if email and ("@" not in email or "." not in email.split("@")[-1]):
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr("Please enter a valid email address."),
            )
            return

        # Use shared validation
        if not self._validate_profile_fields():
            return

        sector = self.sector.currentData()
        purpose = self.purpose_of_use.currentData()
        gender = self.gender_identity.currentData()

        resp = self.api_client.register(
            email=email,
            name=self.name.text(),
            organization=self.organization.text(),
            country=self.country.currentText(),
            role_title=self.role_title.text() or None,
            sector=sector,
            sector_other=(self.sector_other.text().strip() or None),
            gender_identity=gender or None,
            gender_identity_description=(
                self.gender_identity_description.text().strip() or None
            ),
            gee_license_acknowledged=True,
            purpose_of_use=purpose or None,
            purpose_of_use_other=(self.purpose_of_use_other.text().strip() or None),
            email_notifications_enabled=self.email_notifications_enabled.isChecked(),
            email_subscription_news=self.email_subscription_news.isChecked(),
            email_subscription_engagement=self.email_subscription_engagement.isChecked(),
            email_subscription_system_updates=(
                self.email_subscription_system_updates.isChecked()
            ),
        )

        if resp:
            self.close()
            QtWidgets.QMessageBox.information(
                None,
                self.tr("Success"),
                self.tr(
                    "User registered. A password setup link "
                    f"has been emailed to {email}. "
                    "Please check your email and click the link to "
                    "set your password, then return to Trends.Earth "
                    "settings to login."
                ),
            )

            # add a new auth conf that have to be completed with pwd
            authConfigId = auth.init_auth_config(auth.TE_API_AUTH_SETUP, email=email)

            if authConfigId:
                self.authConfigInitialised.emit(authConfigId)
                return authConfigId
        else:
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr(
                    "Registration failed. Please check your information "
                    "and try again. If the problem persists, the email "
                    "address may be invalid or already be registered."
                ),
            )
            return None


class DlgSettingsLogin(QtWidgets.QDialog, Ui_DlgSettingsLogin):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setupUi(self)

        self.buttonBox.accepted.connect(self.login)
        self.buttonBox.rejected.connect(self.close)

        self.ok = False
        self.api_client = api.APIClient(get_api_url(), TIMEOUT)

    def showEvent(self, event):
        super().showEvent(event)

        email = _get_user_email(auth.TE_API_AUTH_SETUP, warn=False)

        if email:
            self.email.setText(email)

    def login(self):
        if not self.email.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your email address.")
            )

            return
        elif not self.password.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your password.")
            )

            return

        success, error_info = self.api_client.authenticate(
            self.email.text(), self.password.text()
        )

        if success:
            QtWidgets.QMessageBox.information(
                None,
                self.tr("Success"),
                self.tr(
                    "Logged in to the Trends.Earth server as "
                    f"{self.email.text()}.<html><p>Welcome to "
                    'Trends.Earth!<p/><p><a href= "'
                    'https://groups.google.com/forum/#!forum/trends_earth_users/join">Join '
                    "the Trends.Earth Users email group<a/></p><p> Make sure "
                    "to join the Trends.Earth users email group to keep up "
                    "with updates and Q&A about the tool, methods, and "
                    "datasets in support of Sustainable Development Goals "
                    "monitoring."
                ),
            )
            auth.init_auth_config(
                auth.TE_API_AUTH_SETUP, self.email.text(), self.password.text()
            )
            self.ok = True
            self.close()
        else:
            # Login failed - check for account lockout
            error_code = error_info.get("error_code") if error_info else None
            requires_reset = (
                error_info.get("requires_password_reset", False)
                if error_info
                else False
            )
            minutes_remaining = (
                error_info.get("minutes_remaining") if error_info else None
            )

            if error_code == "account_locked":
                if requires_reset:
                    # Account permanently locked - offer password reset
                    result = QtWidgets.QMessageBox.warning(
                        None,
                        self.tr("Account Locked"),
                        self.tr(
                            "Your account has been locked due to too many failed login attempts.\n\n"
                            "You must reset your password to regain access.\n\n"
                            "Would you like to reset your password now?"
                        ),
                        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                        QtWidgets.QMessageBox.Yes,
                    )
                    if result == QtWidgets.QMessageBox.Yes:
                        self._open_password_reset_dialog()
                elif minutes_remaining:
                    # Temporarily locked
                    QtWidgets.QMessageBox.warning(
                        None,
                        self.tr("Account Temporarily Locked"),
                        self.tr(
                            f"Your account is temporarily locked.\n\n"
                            f"Please try again in {minutes_remaining} minute(s).\n\n"
                            "If you've forgotten your password, you can reset it."
                        ),
                    )
                else:
                    # Generic locked message
                    QtWidgets.QMessageBox.warning(
                        None,
                        self.tr("Account Locked"),
                        error_info.get("message", self.tr("Your account is locked.")),
                    )
            else:
                # Standard login failure
                message = error_info.get("message") if error_info else None
                QtWidgets.QMessageBox.critical(
                    None,
                    self.tr("Login Failed"),
                    message
                    or self.tr(
                        "Invalid username or password. Please check your credentials and try again."
                    ),
                )

    def _open_password_reset_dialog(self):
        """Open the forgot password dialog to initiate password reset."""
        dlg = DlgSettingsEditForgotPassword()
        dlg.email.setText(self.email.text())
        dlg.exec()


class DlgSettingsLoginLandPKS(QtWidgets.QDialog, Ui_DlgSettingsLogin):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setupUi(self)

        self.buttonBox.accepted.connect(self.login)
        self.buttonBox.rejected.connect(self.close)

        self.ok = False

    def showEvent(self, event):
        super().showEvent(event)

        email = _get_user_email(auth.LANDPKS_AUTH_SETUP, warn=False)

        if email:
            self.email.setText(email)

    def login(self):
        if not self.email.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your email address.")
            )

            return
        elif not self.password.text():
            QtWidgets.QMessageBox.critical(
                None, self.tr("Error"), self.tr("Enter your password.")
            )

            return

        #######################################
        #######################################
        # TODO: Do something here to authorize
        # access to LandPKS...
        #######################################
        #######################################

        # IF the authorization works, run the below line - otherwise print an
        # error message telling the user how to fix it and return None
        auth.init_auth_config(
            auth.LANDPKS_AUTH_SETUP, self.email.text(), self.password.text()
        )

        QtWidgets.QMessageBox.information(
            None,
            self.tr("Success"),
            self.tr(
                "Successfully setup login to the LandPKS server as "
                f"{self.email.text()}."
            ),
        )

        self.ok = True
        self.close()


class DlgSettingsEditForgotPassword(
    QtWidgets.QDialog, Ui_DlgSettingsEditForgotPassword
):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setupUi(self)

        self.buttonBox.accepted.connect(self.reset_password)
        self.buttonBox.rejected.connect(self.close)

        self.ok = False

        self.api_client = api.APIClient(get_api_url(), TIMEOUT)

    def showEvent(self, event):
        super().showEvent(event)

        email = _get_user_email(auth.TE_API_AUTH_SETUP, warn=False)

        if email:
            self.email.setText(email)

    def reset_password(self):
        if not self.email.text():
            QtWidgets.QMessageBox.critical(
                None,
                self.tr("Error"),
                self.tr("Enter your email address to reset your password."),
            )

            return

        reply = QtWidgets.QMessageBox.question(
            None,
            self.tr("Reset password?"),
            self.tr(
                "Are you sure you want to reset the password for "
                f"{self.email.text()}? A password reset link will be "
                "emailed to you."
            ),
            QtWidgets.QMessageBox.Yes,
            QtWidgets.QMessageBox.No,
        )

        if reply == QtWidgets.QMessageBox.Yes:
            resp = self.api_client.recover_pwd(self.email.text())

            if resp:
                self.close()
                QtWidgets.QMessageBox.information(
                    None,
                    self.tr("Success"),
                    self.tr(
                        f"A password reset link has been sent to {self.email.text()}. "
                        "Please check your email and click the link to set a new "
                        "password, then return to Trends.Earth to login."
                    ),
                )
                self.ok = True


class DlgSettingsEditUpdate(
    ProfileFormMixin, QtWidgets.QDialog, Ui_DlgSettingsEditUpdate
):
    def __init__(self, user, parent=None):
        super().__init__(parent)

        self.setupUi(self)

        self.user = user

        self.admin_bounds_key = download.get_admin_bounds()

        # Basic fields
        self.email.setText(user["email"])
        self.name.setText(user["name"])
        self.organization.setText(user.get("institution", ""))
        self.role_title.setText(user.get("role_title", "") or "")

        # Use mixin to populate combos
        self._populate_profile_combos()

        # Set current values from user data
        user_sector = user.get("sector", "")
        sector_index = self.sector.findData(user_sector)
        if sector_index != -1:
            self.sector.setCurrentIndex(sector_index)
        self.sector_other.setText(user.get("sector_other", "") or "")

        user_purpose = user.get("purpose_of_use", "")
        purpose_index = self.purpose_of_use.findData(user_purpose)
        if purpose_index != -1:
            self.purpose_of_use.setCurrentIndex(purpose_index)
        self.purpose_of_use_other.setText(user.get("purpose_of_use_other", "") or "")

        # Add countries, and set index to currently chosen country
        self.country.addItems(sorted(self.admin_bounds_key.keys()))
        index = self.country.findText(user.get("country", ""))
        if index != -1:
            self.country.setCurrentIndex(index)

        # Set current gender
        user_gender = user.get("gender_identity", "")
        gender_index = self.gender_identity.findData(user_gender)
        if gender_index != -1:
            self.gender_identity.setCurrentIndex(gender_index)
        self.gender_identity_description.setText(
            user.get("gender_identity_description", "") or ""
        )

        # GEE license acknowledgment
        gee_acknowledged = user.get("gee_license_acknowledged", False) or False
        self.gee_license_acknowledged.setChecked(gee_acknowledged)

        # Set email notifications checkbox from user preferences
        # Default to True if not present in user data
        email_notifications = user.get("email_notifications_enabled", True)
        self.email_notifications_enabled.setChecked(email_notifications)

        # Set bulk-email subscription checkboxes from user preferences
        # (same categories/order as the registration dialog)
        self.email_subscription_system_updates.setChecked(
            user.get("email_subscription_system_updates", True)
        )
        self.email_subscription_news.setChecked(
            user.get("email_subscription_news", False)
        )
        self.email_subscription_engagement.setChecked(
            user.get("email_subscription_engagement", False)
        )

        # Use mixin to setup conditional fields and connect signals
        self._setup_conditional_fields()

        # Trigger initial visibility based on loaded values
        self._on_gender_changed(self.gender_identity.currentIndex())
        self._on_sector_changed(self.sector.currentIndex())
        self._on_purpose_changed(self.purpose_of_use.currentIndex())

        self.buttonBox.accepted.connect(self.update_profile)
        self.buttonBox.rejected.connect(self.close)

        self.ok = False
        self.api_client = api.APIClient(get_api_url(), TIMEOUT)

    def update_profile(self):
        # Use shared validation
        if not self._validate_profile_fields():
            return

        sector = self.sector.currentData()
        purpose = self.purpose_of_use.currentData()
        gender = self.gender_identity.currentData()

        resp = self.api_client.update_user(
            email=self.email.text(),
            name=self.name.text(),
            organization=self.organization.text(),
            country=self.country.currentText(),
            email_notifications_enabled=self.email_notifications_enabled.isChecked(),
            role_title=self.role_title.text() or None,
            sector=sector,
            sector_other=(self.sector_other.text().strip() or None),
            purpose_of_use=purpose or None,
            purpose_of_use_other=(self.purpose_of_use_other.text().strip() or None),
            gender_identity=gender or None,
            gender_identity_description=(
                self.gender_identity_description.text().strip() or None
            ),
            gee_license_acknowledged=True,
            email_subscription_news=self.email_subscription_news.isChecked(),
            email_subscription_engagement=self.email_subscription_engagement.isChecked(),
            email_subscription_system_updates=(
                self.email_subscription_system_updates.isChecked()
            ),
        )

        if resp:
            QtWidgets.QMessageBox.information(
                None,
                self.tr("Saved"),
                self.tr("Updated information for {}.").format(self.email.text()),
            )
            self.close()
            self.ok = True


class WidgetSettingsAdvanced(QtWidgets.QWidget, Ui_WidgetSettingsAdvanced):
    _settings_base_path: str = "trends_earth/advanced"
    _qgis_settings = qgis.core.QgsSettings()

    debug_checkbox: QtWidgets.QCheckBox
    filter_jobs_by_basedir_checkbox: QtWidgets.QCheckBox
    polling_frequency_gb: QtWidgets.QGroupBox
    polling_frequency_sb: QtWidgets.QSpinBox
    download_remote_datasets_chb: QtWidgets.QCheckBox
    qgsFileWidget_base_directory: qgis.gui.QgsFileWidget
    lineEdit_api_url: QtWidgets.QLineEdit

    # GEE widgets (defined in WidgetSettingsAdvanced.ui)
    gee_gb: QtWidgets.QGroupBox
    gee_status_label: QtWidgets.QLabel
    gee_project_edit: QtWidgets.QLineEdit
    gee_project_label: QtWidgets.QLabel
    gee_save_project_btn: QtWidgets.QPushButton
    gee_connect_btn: QtWidgets.QPushButton
    gee_test_btn: QtWidgets.QPushButton
    gee_disconnect_btn: QtWidgets.QPushButton

    message_bar: qgis.gui.QgsMessageBar

    def __init__(
        self, group_box, dock_widget, message_bar: qgis.gui.QgsMessageBar, parent=None
    ):
        super().__init__(parent)
        self.setupUi(self)

        self.group_box = group_box
        self.dock_widget = dock_widget
        self.message_bar = message_bar

        self.dlg_settings_login_landpks = DlgSettingsLoginLandPKS()

        self.pushButton_login_landpks.clicked.connect(self.login_landpks)
        self.qgsFileWidget_base_directory.fileChanged.connect(
            self.base_directory_changed
        )
        self.pushButton_open_base_directory.clicked.connect(self.open_base_directory)
        self.cb_offline_mode.stateChanged.connect(self.set_offline_mode_states)

        # TODO: re-enable this one LandPKS login is working
        self.landpks_gb.hide()

        # GEE connections
        self.gee_connect_btn.clicked.connect(self._gee_connect)
        self.gee_disconnect_btn.clicked.connect(self._gee_disconnect)
        self.gee_test_btn.clicked.connect(self._gee_test)
        self.gee_save_project_btn.clicked.connect(self._gee_save_project)

        # Timer used to poll for credentials after the user completes browser OAuth
        self._gee_poll_timer = QtCore.QTimer(self)
        self._gee_poll_timer.timeout.connect(self._gee_poll)
        self._gee_poll_attempts = 0

    def closeEvent(self, event):
        super().closeEvent(event)

    def update_settings(self):
        """Store the current value of each setting in QgsSettings"""
        settings_manager.write_value(
            Setting.POLL_REMOTE, self.polling_frequency_gb.isChecked()
        )
        settings_manager.write_value(
            Setting.REMOTE_POLLING_FREQUENCY, int(self.polling_frequency_sb.value())
        )
        settings_manager.write_value(
            Setting.DOWNLOAD_RESULTS, self.download_remote_datasets_chb.isChecked()
        )
        # TODO: save the current region of interest
        settings_manager.write_value(Setting.DEBUG, self.debug_checkbox.isChecked())
        settings_manager.write_value(
            Setting.FILTER_JOBS_BY_BASE_DIR,
            self.filter_jobs_by_basedir_checkbox.isChecked(),
        )
        settings_manager.write_value(
            Setting.OFFLINE_MODE, self.cb_offline_mode.isChecked()
        )

        # Save custom API URL and refresh the API client if it changed
        old_api_url = settings_manager.get_value(Setting.CUSTOM_API_URL)
        new_api_url = self.lineEdit_api_url.text().strip()
        settings_manager.write_value(Setting.CUSTOM_API_URL, new_api_url)
        if old_api_url != new_api_url:
            job_manager.refresh_api_client()

        old_base_dir = settings_manager.get_value(Setting.BASE_DIR)
        new_base_dir = self.qgsFileWidget_base_directory.filePath()
        settings_manager.write_value(Setting.BASE_DIR, new_base_dir)

        if old_base_dir != new_base_dir:
            job_manager.clear_known_jobs()

    def login_landpks(self):
        self.dlg_settings_login_landpks.exec()

    def _gee_load_status(self):
        """Refresh GEE connection status from the API and update the UI."""
        user_id = settings_manager.get_value(Setting.USER_ID)
        if not user_id:
            self.gee_status_label.setText(
                self.tr(
                    "Log in to Trends.Earth to manage your Google Earth Engine account."
                )
            )
            self.gee_connect_btn.setVisible(False)
            self.gee_test_btn.setVisible(False)
            self.gee_disconnect_btn.setVisible(False)
            self.gee_project_label.setVisible(False)
            self.gee_project_edit.setVisible(False)
            self.gee_save_project_btn.setVisible(False)
            return

        api_client = api.APIClient(get_api_url(), TIMEOUT)
        creds = api_client.get_gee_credentials()

        if creds is None:
            self.gee_status_label.setText(self.tr("Unable to retrieve GEE status."))
            return

        if creds.get("has_credentials"):
            cred_type = creds.get("credentials_type", "unknown")
            type_str = (
                self.tr("OAuth") if cred_type == "oauth" else self.tr("Service Account")
            )
            self.gee_status_label.setText(
                self.tr("Connected ({type_str})").format(type_str=type_str)
            )
            self.gee_connect_btn.setVisible(False)
            self.gee_test_btn.setVisible(True)
            self.gee_disconnect_btn.setVisible(True)
            is_oauth = cred_type == "oauth"
            self.gee_project_label.setVisible(is_oauth)
            self.gee_project_edit.setVisible(is_oauth)
            self.gee_save_project_btn.setVisible(is_oauth)
            if is_oauth:
                self.gee_project_edit.setText(creds.get("cloud_project") or "")
        else:
            self.gee_status_label.setText(
                self.tr("Using default Trends.Earth Google Earth Engine account")
            )
            self.gee_connect_btn.setVisible(True)
            self.gee_connect_btn.setEnabled(True)
            self.gee_connect_btn.setText(self.tr("Connect GEE Account"))
            self.gee_test_btn.setVisible(False)
            self.gee_disconnect_btn.setVisible(False)
            self.gee_project_label.setVisible(False)
            self.gee_project_edit.setVisible(False)
            self.gee_save_project_btn.setVisible(False)

    def _gee_connect(self):
        """Initiate GEE OAuth: get auth URL then open the browser."""
        api_client = api.APIClient(get_api_url(), TIMEOUT)
        data = api_client.initiate_gee_oauth()
        if not data:
            self.message_bar.pushCritical(
                "Trends.Earth", self.tr("Failed to initiate GEE OAuth.")
            )
            return

        auth_url = data.get("auth_url")
        if not auth_url:
            self.message_bar.pushCritical(
                "Trends.Earth", self.tr("No authorization URL received.")
            )
            return

        QtGui.QDesktopServices.openUrl(QtCore.QUrl(auth_url))
        self.message_bar.pushInfo(
            "Trends.Earth",
            self.tr(
                "Browser opened — complete the Google authorization and return here."
            ),
        )

        # Disable the button and start polling every 3 s (max 120 s)
        self.gee_connect_btn.setEnabled(False)
        self.gee_connect_btn.setText(self.tr("Connecting…"))
        self._gee_poll_attempts = 0
        self._gee_poll_timer.start(3000)

    def _gee_poll(self):
        """Poll the API until GEE credentials appear (called by _gee_poll_timer)."""
        self._gee_poll_attempts += 1
        if self._gee_poll_attempts > 40:  # 40 × 3 s = 120 s
            self._gee_poll_timer.stop()
            self.gee_connect_btn.setEnabled(True)
            self.gee_connect_btn.setText(self.tr("Connect GEE Account"))
            self.message_bar.pushWarning(
                "Trends.Earth",
                self.tr("Connection timed out. Please try again."),
            )
            return

        api_client = api.APIClient(get_api_url(), TIMEOUT)
        creds = api_client.get_gee_credentials()
        if creds and creds.get("has_credentials"):
            self._gee_poll_timer.stop()
            self._gee_load_status()
            if creds.get("credentials_type") == "oauth" and not creds.get(
                "cloud_project"
            ):
                self.message_bar.pushInfo(
                    "Trends.Earth",
                    self.tr(
                        "GEE connected! Enter your GCP project ID below and click Save."
                    ),
                )
                self.gee_project_edit.setFocus()

    def _gee_disconnect(self):
        """Disconnect GEE account after confirmation."""
        reply = QtWidgets.QMessageBox.question(
            self,
            self.tr("Disconnect GEE Account"),
            self.tr(
                "Are you sure you want to disconnect your Google Earth Engine account?"
            ),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if reply != QtWidgets.QMessageBox.Yes:
            return

        self._gee_poll_timer.stop()

        api_client = api.APIClient(get_api_url(), TIMEOUT)
        if api_client.delete_gee_credentials():
            self._gee_load_status()
            self.message_bar.pushSuccess(
                "Trends.Earth", self.tr("GEE account disconnected.")
            )
        else:
            self.message_bar.pushCritical(
                "Trends.Earth", self.tr("Failed to disconnect GEE account.")
            )

    def _gee_save_project(self):
        """Validate and save the GCP project ID."""
        import re

        project_id = self.gee_project_edit.text().strip()
        if not project_id:
            self.message_bar.pushWarning(
                "Trends.Earth", self.tr("Please enter a project ID.")
            )
            return

        if not re.match(r"^[a-z][a-z0-9\-]{4,28}[a-z0-9]$", project_id):
            self.message_bar.pushWarning(
                "Trends.Earth",
                self.tr(
                    "Invalid project ID. Must be 6–30 characters, lowercase letters,"
                    " digits and hyphens, starting with a letter and not ending with"
                    " a hyphen."
                ),
            )
            return

        api_client = api.APIClient(get_api_url(), TIMEOUT)
        if api_client.update_gee_project(project_id):
            self.message_bar.pushSuccess(
                "Trends.Earth", self.tr("GEE project ID saved.")
            )
        else:
            self.message_bar.pushCritical(
                "Trends.Earth", self.tr("Failed to save project ID.")
            )

    def _gee_test(self):
        """Test GEE credentials and show the result in a message box."""
        self.gee_test_btn.setEnabled(False)
        try:
            api_client = api.APIClient(get_api_url(), TIMEOUT)
            result = api_client.test_gee_credentials()
            if result is not None:
                QtWidgets.QMessageBox.information(
                    self,
                    self.tr("GEE Connection Test"),
                    self.tr("GEE credentials are valid and working."),
                )
            else:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("GEE Connection Test"),
                    self.tr(
                        "GEE credentials test failed."
                        " Check your connection and project ID."
                    ),
                )
        finally:
            self.gee_test_btn.setEnabled(True)

    def show_settings(self):
        self.debug_checkbox.setChecked(settings_manager.get_value(Setting.DEBUG))
        self.cb_offline_mode.setChecked(
            settings_manager.get_value(Setting.OFFLINE_MODE)
        )
        self.filter_jobs_by_basedir_checkbox.setChecked(
            settings_manager.get_value(Setting.FILTER_JOBS_BY_BASE_DIR)
        )
        self.qgsFileWidget_base_directory.setFilePath(
            settings_manager.get_value(Setting.BASE_DIR) or ""
        )
        self.polling_frequency_gb.setChecked(
            settings_manager.get_value(Setting.POLL_REMOTE)
        )
        self.polling_frequency_sb.setValue(
            settings_manager.get_value(Setting.REMOTE_POLLING_FREQUENCY)
        )
        self.download_remote_datasets_chb.setChecked(
            settings_manager.get_value(Setting.DOWNLOAD_RESULTS)
        )
        self.lineEdit_api_url.setText(
            settings_manager.get_value(Setting.CUSTOM_API_URL) or ""
        )
        self._gee_load_status()

    def set_offline_mode_states(self):
        """This function is called when offline mode is enabled or disabled.
        If offline mode is enabled, then all settings related to online
        requests (e.g. download remote datasets or polling the server) will
        be disabled as well. The login section will also be disabled.
        If offline mode is disabled, all of the above features will be
        reenabled.
        """

        if self.cb_offline_mode.isChecked():
            # Offline mode is enabled
            self.download_remote_datasets_chb.setEnabled(False)

            # Polling frequency settings
            self.polling_frequency_gb.setEnabled(False)

            # Login settings
            self.group_box.setEnabled(False)

            self.message_bar.pushWarning(
                "Trends.Earth", self.tr("Offline mode is enabled.")
            )
        else:
            # Offline mode is disabled
            self.download_remote_datasets_chb.setEnabled(True)

            # Polling frequency settings
            self.polling_frequency_gb.setEnabled(True)

            # Login settings
            self.group_box.setEnabled(True)

    def showEvent(self, event):
        super().showEvent(event)
        self.show_settings()
        self.set_offline_mode_states()

    def base_directory_changed(self, new_base_directory):
        if not new_base_directory:
            self.message_bar.pushWarning(
                "Trends.Earth", self.tr("No base data directory set")
            )

            return

        try:
            if not os.path.exists(new_base_directory):
                os.makedirs(new_base_directory)
        except PermissionError:
            self.message_bar.pushCritical(
                "Trends.Earth",
                self.tr(
                    f"Unable to write to {new_base_directory}. Try a different folder."
                ),
            )

            return

        settings_manager.write_value(Setting.BASE_DIR, str(new_base_directory))

    def open_base_directory(self):
        openFolder(self.qgsFileWidget_base_directory.filePath())


class WidgetSettingsReport(QtWidgets.QWidget, Ui_WidgetSettingsReport):
    """
    Report settings widget.
    """

    disclaimer_te: QtWidgets.QPlainTextEdit
    footer_te: QtWidgets.QPlainTextEdit
    log_warnings_cb: QtWidgets.QCheckBox
    message_bar: qgis.gui.QgsMessageBar
    org_logo_le: QtWidgets.QLineEdit
    org_logo_tb: QtWidgets.QToolButton
    org_name_le: QtWidgets.QLineEdit
    template_search_path_le: QtWidgets.QLineEdit
    template_search_path_tb: QtWidgets.QToolButton

    def __init__(self, parent=None, message_bar=None):
        super().__init__(parent)
        self.setupUi(self)

        self.message_bar = message_bar

        # Set icons
        self.org_logo_tb.setIcon(FileUtils.get_icon("mActionFileOpen.svg"))
        self.template_search_path_tb.setIcon(FileUtils.get_icon("mActionFileOpen.svg"))

        # Connect signals
        self.template_search_path_tb.clicked.connect(self.on_select_template_path)
        self.org_logo_tb.clicked.connect(self.on_select_org_logo)

    def _load_settings(self):
        """
        Load settings in the configuration.
        """
        search_path = settings_manager.get_value(Setting.REPORT_TEMPLATE_SEARCH_PATH)
        self.template_search_path_le.setText(search_path)
        self.template_search_path_le.setToolTip(search_path)

        logo_path = settings_manager.get_value(Setting.REPORT_ORG_LOGO_PATH)
        self.org_logo_le.setText(logo_path)
        self.org_logo_le.setToolTip(logo_path)

        self.org_name_le.setText(settings_manager.get_value(Setting.REPORT_ORG_NAME))
        self.footer_te.setPlainText(settings_manager.get_value(Setting.REPORT_FOOTER))
        self.disclaimer_te.setPlainText(
            settings_manager.get_value(Setting.REPORT_DISCLAIMER)
        )
        log_warnings = settings_manager.get_value(Setting.REPORT_LOG_WARNING)
        self.log_warnings_cb.setChecked(log_warnings)

    def showEvent(self, event):
        super().showEvent(event)
        self._load_settings()

    def on_select_template_path(self):
        # Slot for choosing template search path
        template_dir = self.template_search_path_le.text()
        if not template_dir:
            template_dir = settings_manager.get_value(Setting.BASE_DIR)

        template_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            self.tr("Select Report Template Search Path"),
            template_dir,
            options=QtWidgets.QFileDialog.DontResolveSymlinks
            | QtWidgets.QFileDialog.ShowDirsOnly,
        )
        if template_dir:
            self.template_search_path_le.setText(template_dir)
            self.template_search_path_le.setToolTip(template_dir)
            msg = self.tr("QGIS needs to be restarted for the changes to take effect.")
            if self.message_bar is not None:
                push_message(
                    self.message_bar,
                    self.tr("Template Search Path"),
                    msg,
                    qgis.core.Qgis.Warning,
                    5,
                )

    def _image_files_filter(self):
        # QFileDialog filter for image files.
        formats = [
            f"*.{bytes(fmt).decode()}"
            for fmt in QtGui.QImageReader.supportedImageFormats()
        ]
        tr_prefix = self.tr("All Images")
        formats_txt = " ".join(formats)

        return f"{tr_prefix} ({formats_txt})"

    def on_select_org_logo(self):
        # Slot for selecting organization logo
        org_logo_path = self.org_logo_le.text()
        if not org_logo_path:
            logo_dir = settings_manager.get_value(Setting.BASE_DIR)
        else:
            fi = QtCore.QFileInfo(org_logo_path)
            file_dir = fi.dir()
            logo_dir = file_dir.path()

        org_logo_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Select Organization Logo"),
            logo_dir,
            self._image_files_filter(),
            options=QtWidgets.QFileDialog.DontResolveSymlinks,
        )
        if org_logo_path:
            self.org_logo_le.setText(org_logo_path)
            self.org_logo_le.setToolTip(org_logo_path)

    def save_settings(self):
        # Persist settings.
        settings_manager.write_value(
            Setting.REPORT_TEMPLATE_SEARCH_PATH, self.template_search_path_le.text()
        )
        settings_manager.write_value(
            Setting.REPORT_ORG_LOGO_PATH, self.org_logo_le.text()
        )
        settings_manager.write_value(Setting.REPORT_ORG_NAME, self.org_name_le.text())
        settings_manager.write_value(
            Setting.REPORT_FOOTER, self.footer_te.toPlainText()
        )
        settings_manager.write_value(
            Setting.REPORT_DISCLAIMER, self.disclaimer_te.toPlainText()
        )
        settings_manager.write_value(
            Setting.REPORT_LOG_WARNING, self.log_warnings_cb.isChecked()
        )

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(450, 350)


class DlgLandCoverRestore(QtWidgets.QDialog, Ui_DlgLandCoverRestore):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setupUi(self)
        self.buttonBox.rejected.connect(self.close)


class LandCoverCustomClassesManager(
    qgis.gui.QgsPanelWidget, Ui_WidgetLandCoverCustomClassesManager
):
    def __init__(
        self,
        groupbox_lc_config,
        scroll_area,
        group_box,
        region_of_interest,
        parent=None,
        msg_bar=None,
    ):
        super().__init__(parent)
        self.setupUi(self)
        self.setDockMode(True)

        self.groupbox_lc_config = groupbox_lc_config

        self.scroll_area = scroll_area
        self.group_box = group_box
        self.region_of_interest = region_of_interest
        self.msg_bar = msg_bar
        self.editor = None
        self._last_clr = None
        self._init_load = False
        self.max_classes = settings_manager.get_value(Setting.LC_MAX_CLASSES)
        self.dlg_land_cover_restore = DlgLandCoverRestore()
        self.dlg_land_cover_restore.pb_restore_unccd.clicked.connect(
            self.on_restore_unccd
        )
        self.dlg_land_cover_restore.pb_restore_esa.clicked.connect(self.on_restore_esa)
        self.current_scroll_pos = None
        self.current_scroll_max = None

        # UI initialization
        self.model = QtGui.QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(
            [self.tr("Name"), self.tr("Code"), self.tr("Parent")]
        )
        self.tb_classes.setModel(self.model)
        self.selection_model = self.tb_classes.selectionModel()
        self.selection_model.selectionChanged.connect(self.on_selection_changed)
        self.tb_classes.clicked.connect(self.on_class_info_clicked)

        add_icon = qgis.core.QgsApplication.instance().getThemeIcon("symbologyAdd.svg")
        self.btn_add_class.setIcon(add_icon)
        self.btn_add_class.clicked.connect(self.on_add_class)

        load_table_icon = qgis.core.QgsApplication.instance().getThemeIcon(
            "mActionFileOpen.svg"
        )
        self.btn_load.setIcon(load_table_icon)
        self.btn_load.clicked.connect(self.on_load_file)

        save_table_icon = qgis.core.QgsApplication.instance().getThemeIcon(
            "mActionFileSave.svg"
        )
        self.btn_save.setIcon(save_table_icon)
        self.btn_save.clicked.connect(self.on_save_file)

        restore_icon = qgis.core.QgsApplication.instance().getThemeIcon(
            "mActionReload.svg"
        )
        self.btn_restore.setIcon(restore_icon)
        self.btn_restore.clicked.connect(self.dlg_land_cover_restore.exec)

        import_icon = qgis.core.QgsApplication.instance().getThemeIcon(
            "mActionSharingImport.svg"
        )
        self.btn_import.setIcon(import_icon)
        self.btn_import.clicked.connect(self.import_lclr_classes)
        self.btn_import.setText(self.tr("Import CSV"))
        self.btn_import.setToolTip(self.tr("Import land cover classes from a CSV file"))

    def import_lclr_classes(self):
        data_dir = settings_manager.get_value(Setting.CSV_FILE_DIR)

        if not data_dir:
            data_dir = os.path.expanduser("~")

        file_path = self._show_path_selector(data_dir)
        if not file_path:
            return

        settings_manager.write_value(Setting.CSV_FILE_DIR, str(Path(file_path).parent))

        class_names = []
        with open(file_path, newline="", encoding="utf-8") as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                class_names.append(row["Class Name"])

        dialog = LandCoverClassSelectionDialog(class_names, parent=self)
        dialog.setWindowTitle(self.tr("Import Land Cover Classes"))

        if dialog.exec() == QtWidgets.QDialog.Accepted:
            dialog.set_selected_classes()

    def _show_path_selector(self, file_dir: str) -> str:
        """Show file selector dialog for selecting a csv file."""
        filter_tr = self.tr("CSV files")

        layer_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Select CSV file with land cover classes"),
            file_dir,
            f"{filter_tr} (*.csv)",
            options=QtWidgets.QFileDialog.DontResolveSymlinks,
        )
        if not layer_path:
            return ""

        return layer_path

    def on_restore_esa(self):
        # Slot raised to restore ESA land cover classes.
        self.dlg_land_cover_restore.close()
        self.clear_class_infos()
        LccInfoUtils.set_default_esa_classes(True)
        self.load_settings()

    def on_restore_unccd(self):
        # Slot raised to restore UNCCD land cover classes.
        self.dlg_land_cover_restore.close()
        self.clear_class_infos()
        LccInfoUtils.set_default_unccd_classes(True)
        self.load_settings()

    def append_msg(self, msg: str, warning=True):
        # Add warning or info message if a message bar has been defined.
        if self.msg_bar is None:
            return

        if warning:
            level = qgis.core.Qgis.MessageLevel.Warning
        else:
            level = qgis.core.Qgis.MessageLevel.Info

        push_message(self.msg_bar, self.tr("Land Cover"), msg, level, 5)

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(350, 420)

    def resizeEvent(self, event: QtGui.QResizeEvent):
        # Adjust column width
        width = self.tb_classes.width()
        self.tb_classes.setColumnWidth(0, int(width * 0.4))
        self.tb_classes.setColumnWidth(1, int(width * 0.16))
        self.tb_classes.setColumnWidth(2, int(width * 0.4))

    def on_add_class(self):
        # Slot raised to add a land cover class.
        # Check if max number of classes have been reached
        rows = self.model.rowCount()
        if rows >= self.max_classes:
            msg = self.tr("Maximum number of classes reached.")
            self.append_msg(msg)

            return

        self._open_editor()

    def clear_class_infos(self):
        # Clears the table of land cover classes.
        if self.has_class_infos():
            row_count = self.model.rowCount()
            self.model.removeRows(0, row_count)

    def has_class_infos(self) -> bool:
        # Returns True if there are classes in the table, else False.
        row_count = self.model.rowCount()
        return row_count != 0

    def save_settings(self) -> bool:
        """
        Save classes to settings.
        """
        lcc_infos = self.class_infos()
        status = LccInfoUtils.save_settings(lcc_infos)
        if not status:
            log("Custom land cover classes could not be saved to settings.")

        return True

    def showEvent(self, event):
        super().showEvent(event)
        if not self._init_load:
            self.load_settings()
            self._init_load = True

    def load_settings(self):
        # Load classes from settings.
        status, lc_classes = LccInfoUtils.load_settings()
        if not status:
            log("Failed to read land cover classes from settings.")
            return

        if len(lc_classes) == 0:
            log("No land cover classes in settings.")
            return

        self._load_classes(lc_classes)

    def on_save_file(self):
        # Slot raised to save current classes to file.
        if not self.has_class_infos():
            self.append_msg(self.tr("Nothing to save"))
            return

        last_dir = settings_manager.get_value(Setting.LC_LAST_DIR)
        if not last_dir:
            last_dir = settings_manager.get_value(Setting.BASE_DIR)

        lcc_save_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            self.tr("Save Land Cover Classes"),
            last_dir,
            "JSON (*.json)",
            options=QtWidgets.QFileDialog.DontResolveSymlinks,
        )
        if lcc_save_path:
            lcc_infos = self.class_infos()
            status = LccInfoUtils.save_file(lcc_save_path, lcc_infos)
            if not status:
                log(f"Unable to save land cover classes to '{lcc_save_path}'")
                return

            fi = QtCore.QFileInfo(lcc_save_path)
            cls_dir = fi.dir().path()
            settings_manager.write_value(Setting.LC_LAST_DIR, cls_dir)

    def on_load_file(self):
        # Slot raised to load JSOn file with custom LC classes.
        last_dir = settings_manager.get_value(Setting.LC_LAST_DIR)
        if not last_dir:
            last_dir = settings_manager.get_value(Setting.BASE_DIR)

        lcc_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Select Land Cover Classes File"),
            last_dir,
            "JSON (*.json)",
            options=QtWidgets.QFileDialog.DontResolveSymlinks,
        )
        if lcc_path:
            status, lcc_infos = LccInfoUtils.load_file(lcc_path)
            if not status:
                log("Failed to load the custom land cover file.")
                return

            fi = QtCore.QFileInfo(lcc_path)
            cls_dir = fi.dir().path()
            settings_manager.write_value(Setting.LC_LAST_DIR, cls_dir)

            if len(lcc_infos) == 0:
                self.append_msg(self.tr("No land cover classes found."))
                return

            self._load_classes(lcc_infos)

    def _load_classes(self, classes: list[LCClassInfo]):
        # Load classes to the table.
        if not isinstance(classes, list):
            return

        self.clear_class_infos()

        for lc_cls in classes:
            if not isinstance(lc_cls, LCClassInfo):
                log("Not class info")
                continue
            self.add_class_info_to_table(lc_cls)

    def set_table_height(self):
        table_row_count = self.model.rowCount()
        row_0_height = self.tb_classes.rowHeight(
            0
        )  # There will always be atleast one class
        btns_height = self.horizontalLayout.totalSizeHint().height()

        # Step to avoid a too small group box. This is to accomodate the class editor
        if table_row_count > 4:
            # Adds 2 rows to the count, mostly to include the fields names row
            rows_height = row_0_height * (table_row_count + 2)
        else:
            # Uses 6 rows as the minimum
            rows_height = row_0_height * 6

        # 10 is added as an additional precaution to avoid a scroll bar
        final_height = rows_height + btns_height + 10
        self.groupbox_lc_config.setFixedHeight(final_height)

    def _parent_scroll_area(self) -> qgis.gui.QgsScrollArea:
        # Returns the innermost parent scroll area that this widget might
        # belong to, else None.
        parent = self.parentWidget()
        if parent is None:
            return None

        parent_scroll = None
        while parent is not None:
            if isinstance(parent, qgis.gui.QgsScrollArea):
                parent_scroll = parent
                break

            parent = parent.parentWidget()

        return parent_scroll

    def _open_editor(self, lc_cls_info=None):
        # Opens class editor
        p = qgis.gui.QgsPanelWidget.findParentPanel(self)
        if p and p.dockMode():
            self.editor = LandCoverCustomClassEditor(
                self,
                lc_class_info=lc_cls_info,
                default_color=self._last_clr,
                msg_bar=self.msg_bar,
                codes=self.class_codes(),
            )
            self.editor.setPanelTitle(self.tr("Land Cover Class Editor"))
            self.editor.panelAccepted.connect(self.on_editor_accepted)
            self.editor.notify_delete.connect(self.delete_class_info)

            # Manually set the value of the scroll when loading the sub-panel
            # due to unusual behavior of the vertical scroll bar scrolling
            # to the top.
            scroll_area = self._parent_scroll_area()
            init_pos = -1
            vs_bar = None
            if scroll_area is not None:
                vs_bar = scroll_area.verticalScrollBar()
                init_pos = vs_bar.value()

            self.openPanel(self.editor)

            group_box_height = self.group_box.height()
            roi_height = self.region_of_interest.height()
            total_height = group_box_height + roi_height

            vertical_scroll_bar = self.scroll_area.verticalScrollBar()

            self.current_scroll_pos = vertical_scroll_bar.value()
            self.current_scroll_max = vertical_scroll_bar.maximum()

            # Changes the size of the box to that of the
            # LC editor
            self.groupbox_lc_config.setFixedHeight(215)

            vertical_scroll_bar.setValue(total_height)

            # Restore the viewport area
            if vs_bar is not None and vs_bar.value() == 0 and init_pos != -1:
                vs_bar.setValue(init_pos)

    def on_editor_accepted(self, panel):
        vertical_scroll_bar = self.scroll_area.verticalScrollBar()

        # Sets the size to the number of rows
        self.set_table_height()

        # Slot raised when editor panel has been accepted.
        lc_cls_info = panel.lc_class_info
        if lc_cls_info is None and not panel.updated:
            return

        if panel.edit_mode:
            self.update_class_info(lc_cls_info)
        else:
            self.add_class_info_to_table(lc_cls_info)

        self._last_clr = QtGui.QColor(lc_cls_info.lcc.color)

        diff = self.current_scroll_max - vertical_scroll_bar.maximum()
        if diff == 0:
            vertical_scroll_bar.setValue(self.current_scroll_pos)
        else:
            vertical_scroll_bar.setMaximum(self.current_scroll_max)
            vertical_scroll_bar.setValue(self.current_scroll_pos)

    def update_class_info(self, lc_info: LCClassInfo):
        # Update existing LCClassInfo row.
        row = lc_info.idx
        if row == -1:
            self.append_msg(self.tr("Invalid row for land cover class"))
            return

        items = self._update_lcc_row_items(lc_info, True, row)
        if len(items) == 0:
            self.append_msg(self.tr("Unable to update class."))
            return

        self._update_row_data(row, lc_info)

    def add_class_info_to_table(self, lc_info: LCClassInfo):
        # Add land cover class info to the table view.
        if lc_info is None:
            return

        rows = self.model.rowCount()
        if rows >= self.max_classes:
            msg = self.tr("Maximum number of classes reached.")
            self.append_msg(msg)

            return

        items = self._update_lcc_row_items(lc_info)
        if len(items) == 0:
            self.append_msg(self.tr("Unable to add new class."))
            return

        self.model.insertRow(rows, items)
        self._update_row_data(rows, lc_info)

        self.set_table_height()

    def parent_child_codes(self) -> dict[str, list]:
        """
        Returns a dictionary containing parent class name and corresponding
        codes for child classes assigned to it.
        """
        lcc_infos = self.class_infos()

        return {lcci.lcc.name_long: lcci.child_codes for lcci in lcc_infos}

    def validate_child_codes(self, lcc_infos: list["LCClassInfo"]) -> tuple[bool, list]:
        """
        Validate children have been specified.
        """
        status = True
        messages = []
        child_codes = []
        for lcci in lcc_infos:
            if len(lcci.child_codes) == 0:
                msg_tr = self.tr("class does not have children assigned to it")
                warning = f"{lcci.lcc.name_long} {msg_tr}"
                messages.append(warning)
                if status:
                    status = False
            child_codes.extend(lcci.child_codes)

        # Ensure all child classes have been assigned parents
        nesting = LccInfoUtils.lc_nesting()
        child_legend = nesting.child
        ref_child_codes = [lcc.code for lcc in child_legend.key]

        if len(child_codes) != len(ref_child_codes):
            ref_child_codes_set = set(ref_child_codes)
            user_child_codes_set = set(child_codes)
            unassigned_codes = ref_child_codes_set - user_child_codes_set

            for c in unassigned_codes:
                lcc = child_legend.class_by_code(c)
                if lcc is not None:
                    msg_tr = self.tr("class has not been assigned a parent")
                    msg = f"{lcc.name_long} {msg_tr}"
                    messages.append(msg)

            if status:
                status = False

        return status, messages

    def _update_lcc_row_items(
        self, lc_info: LCClassInfo, update=False, row=None
    ) -> list[QtGui.QStandardItem]:
        # Create new or update existing row items
        if update and row is None:
            return []

        lcc = lc_info.lcc
        parent = lc_info.parent

        if not update:
            name_item = QtGui.QStandardItem(lcc.name_long)
            name_item.setToolTip(lcc.name_long)

            code_item = QtGui.QStandardItem(str(lcc.code))
            parent_item = QtGui.QStandardItem(str(parent.name_long))
        else:
            name_idx = self.model.index(row, 0)
            name_item = self.model.itemFromIndex(name_idx)
            name_item.setText(lcc.name_long)
            name_item.setToolTip(lcc.name_long)

            code_idx = self.model.index(row, 1)
            code_item = self.model.itemFromIndex(code_idx)
            code_item.setText(str(lcc.code))

            parent_idx = self.model.index(row, 2)
            parent_item = self.model.itemFromIndex(parent_idx)
            parent_item.setText(str(parent.name_long))

        clr = QtGui.QColor(lcc.color)
        if clr.isValid():
            name_item.setData(clr, QtCore.Qt.DecorationRole)

        code_item.setData(lcc.code)

        parent_item.setData(parent)
        parent_clr = QtGui.QColor(parent.color)
        if parent_clr.isValid():
            parent_item.setData(parent_clr, QtCore.Qt.DecorationRole)

        return [name_item, code_item, parent_item]

    def _update_row_data(self, row, lc_info):
        # Set the lc_info object at the given row
        idx = self.model.index(row, 0)
        if idx.isValid():
            self.model.setData(idx, lc_info, QtCore.Qt.UserRole)

    def row_data(self, row: int) -> LCClassInfo:
        # Returns the lc class info object at the given row.
        if row < 0 or row > self.model.rowCount() - 1:
            return None

        idx = self.model.index(row, 0)
        if not idx.isValid():
            return None

        return self.model.data(idx, QtCore.Qt.UserRole)

    def class_infos(self) -> list[LCClassInfo]:
        """
        Returns a list of LCClassInfo objects currently in the table.
        """
        row_count = self.model.rowCount()

        return [self.row_data(i) for i in range(row_count)]

    def class_codes(self) -> list[int]:
        """
        Return a list of codes for the classes in the table.
        """
        return [lcc_info.lcc.code for lcc_info in self.class_infos()]

    def on_selection_changed(self, deselected, selected):
        # Slot raised when row selection has changed. This loads the class
        # editor.
        sel_rows = self.selection_model.selectedRows()
        if len(sel_rows) == 0:
            return

        sel_idx = sel_rows[0]
        self.open_editor_at_idx(sel_idx)

    def on_class_info_clicked(self, idx: QtCore.QModelIndex):
        # Slot raised when an LCClassInfo item has been clicked for a row
        # that had already been selected.
        sel_rows = self.selection_model.selectedRows()
        if len(sel_rows) == 0:
            return

        sel_idx = sel_rows[0]
        if sel_idx.row() == idx.row():
            self.open_editor_at_idx(idx)

    def open_editor_at_idx(self, idx: QtCore.QModelIndex):
        # Open the class editor at the given index.
        if not idx.isValid():
            return

        row = idx.row()
        lcc_info = self.row_data(row)
        if lcc_info is None:
            return

        lcc_info.idx = row
        self._open_editor(lcc_info)

    def delete_class_info(self, row: int):
        # Notification to remove the given row.
        if row < 0:
            log("Invalid reference of land cover class to remove.")
            return

        # Reject if there is only one record remaining
        rec_count = self.model.rowCount()
        if rec_count == 1:
            msg = self.tr(
                "There must be at least one class defined. You can create a "
                "new one then delete this one or you can restore the "
                "default UNCCD classes by clicking on the Restore button."
            )
            QtWidgets.QMessageBox.warning(self, self.tr("Delete Failed"), msg)
            return

        self.selection_model.blockSignals(True)
        self.selection_model.clearSelection()
        status = self.model.removeRows(row, 1)
        self.selection_model.blockSignals(False)
        if not status:
            log(f"Unable to remove land cover class in row {row!s}")

        self.set_table_height()


class LandCoverClassSelectionDialog(QtWidgets.QDialog):
    def __init__(self, class_names, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.setWindowTitle("Import Classes options")
        self.layout = QtWidgets.QVBoxLayout()

        top_label = QtWidgets.QLabel(
            self.tr("<b>Select a parent for each of the below class names</b>")
        )
        self.layout.addWidget(top_label)

        self.combo_boxes = {}
        label_tooltip = self.parent.tr(
            "The class name value that will imported,"
            " should not exceed 120 characters. "
        )

        combo_box_tooltip = self.parent.tr(
            "Select the parent for the corresponding class name."
        )

        for class_name in class_names:
            row_layout = QtWidgets.QHBoxLayout()

            trimmed_class_name = (
                class_name[:119] + "…" if len(class_name) >= 120 else class_name
            )

            if len(class_name) >= 120:
                label_tooltip = self.parent.tr(class_name)

            label = QtWidgets.QLabel(trimmed_class_name)
            label.setToolTip(label_tooltip)

            combo_box = QtWidgets.QComboBox()
            combo_box.setToolTip(combo_box_tooltip)

            _status, ref_classes = LccInfoUtils.load_settings()

            for l_class in ref_classes:
                combo_box.insertItem(l_class.idx, l_class.lcc.name_long, l_class.lcc)
                clr = QtGui.QColor(l_class.lcc.color)

                combo_box.setItemData(l_class.idx, clr, QtCore.Qt.DecorationRole)

            self.combo_boxes[class_name] = combo_box

            row_layout.addWidget(label)
            row_layout.addWidget(combo_box)
            self.layout.addLayout(row_layout)

        self.accept_button = QtWidgets.QPushButton(self.tr("Accept"))
        self.accept_button.clicked.connect(self.accept)
        self.cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        self.cancel_button.clicked.connect(self.reject)

        button_layout = QtWidgets.QHBoxLayout()
        button_layout.addWidget(self.accept_button)
        button_layout.addWidget(self.cancel_button)
        self.layout.addLayout(button_layout)

        self.setLayout(self.layout)

    def set_selected_classes(self):
        """Sets the selected class names"""
        codes_max = 255
        code_range = set(range(1, codes_max + 1))

        codes = self.parent.class_codes()

        used_codes = set(codes)
        code_set = code_range - used_codes

        if len(code_set) == 0:
            msg = self.parent.tr("Maximum number of codes reached.")
            self.parent.append_msg(msg)

            return
        code = min(code_set)

        auto_id = int(code)

        for class_name, combo_box in self.combo_boxes.items():
            parent = combo_box.itemData(combo_box.currentIndex())

            trimmed_short_name = class_name[:19] if len(class_name) > 20 else class_name
            trimmed_long_name = (
                class_name[:119] if len(class_name) > 120 else class_name
            )

            if not parent:
                continue

            lcc = LCClass(auto_id, trimmed_short_name, trimmed_long_name)

            lc_class_info = LCClassInfo()

            lc_class_info.lcc = lcc
            lc_class_info.parent = parent

            self.parent.add_class_info_to_table(lc_class_info)

            auto_id += 1


class LandCoverCustomClassEditor(
    qgis.gui.QgsPanelWidget, Ui_WidgetLandCoverCustomClassEditor
):
    """
    Widget for defining new or edit existing custom land cover class.
    """

    notify_delete = QtCore.pyqtSignal(int)

    def __init__(
        self,
        parent=None,
        lc_class_info=None,
        default_color=None,
        msg_bar=None,
        codes=None,
    ):
        super().__init__(parent)
        self.setupUi(self)

        self.default_color = default_color
        if self.default_color is None:
            self.default_color = QtGui.QColor("#8FE142")

        self._default_lc_nesting = get_default_esa_nesting()

        self.codes = codes
        self._code_max = 255
        if self.codes is None:
            self.codes = []

        self.lc_class_info = lc_class_info
        self.msg_bar = msg_bar

        self.updated = False
        self.edit_mode = False

        # UI initialization
        delete_icon = qgis.core.QgsApplication.instance().getThemeIcon(
            "mActionDeleteSelected.svg"
        )
        self.btn_remove.setIcon(delete_icon)
        self.btn_remove.setEnabled(False)
        self.btn_remove.clicked.connect(self.on_delete_class)

        self.clr_btn.setColor(self.default_color)
        self.clr_btn.setContext("class_clr")
        self.clr_btn.setColorDialogTitle(self.tr("Class Color"))

        success_icon = qgis.core.QgsApplication.instance().getThemeIcon(
            "mIconSuccess.svg"
        )
        self.btn_done.setIcon(success_icon)
        self.btn_done.clicked.connect(self.on_accept_info)

        self.cbo_cls_parent.currentIndexChanged.connect(self._on_parent_changed)

        self._load_default_lc_classes()

        self._suggest_code()

        if lc_class_info is not None:
            self.set_class_info(self.lc_class_info)
            self.edit_mode = True
            if lc_class_info.idx != -1:
                self.btn_remove.setEnabled(True)
                self.sb_cls_code.setEnabled(False)

    def _load_default_lc_classes(self):
        # Load default LC classes.
        self.cbo_cls_parent.addItem("")
        parent_legend = self._default_lc_nesting.parent
        ref_classes = parent_legend.key
        no_data = parent_legend.nodata
        if no_data is not None:
            ref_classes += [no_data]

        for idx, lcc in enumerate(ref_classes, start=1):
            self.cbo_cls_parent.insertItem(idx, lcc.name_long, lcc)
            clr = QtGui.QColor(lcc.color)
            self.cbo_cls_parent.setItemData(idx, clr, QtCore.Qt.DecorationRole)

    def _suggest_code(self):
        # Suggest a code value for a new land cover class.
        if self.edit_mode:
            return

        code_range = set(range(1, self._code_max + 1))
        used_codes = set(self.codes)
        code = min(code_range - used_codes)

        self.sb_cls_code.setValue(code)

    def append_warning_msg(self, msg: str):
        # Add warning message if a message bar has been defined.
        if self.msg_bar is None:
            return

        push_message(
            self.msg_bar,
            self.tr("Land Cover"),
            msg,
            qgis.core.Qgis.MessageLevel.Warning,
            5,
        )

    def clear_messages(self):
        # Removes all messages in the message bar.
        if self.msg_bar is None:
            return

        self.msg_bar.clearWidgets()

    def set_class_info(self, lc_class_info: LCClassInfo):
        # Set widget values to corresponding class info values.
        lcc = lc_class_info.lcc
        lcc_parent = lc_class_info.parent

        self.txt_cls_name.setText(lcc.name_long)
        self.clr_btn.setColor(QtGui.QColor(lcc.color))
        self.sb_cls_code.setValue(lcc.code)

        idx = self.cbo_cls_parent.findText(lcc_parent.name_long)
        if idx != -1:
            self.cbo_cls_parent.setCurrentIndex(idx)

    def validate(self) -> bool:
        """
        Validates class information specified by user.
        """
        status = True
        self.clear_messages()

        if not self.txt_cls_name.text():
            self.append_warning_msg(self.tr("Class name cannot be empty."))
            status = False

        if not self.clr_btn.color().isValid():
            self.append_warning_msg(self.tr("Invalid color selected."))
            status = False

        if not self.cbo_cls_parent.currentText():
            self.append_warning_msg(self.tr("Parent class cannot be empty."))
            status = False

        code = self.sb_cls_code.value()
        if not code:
            self.append_warning_msg(self.tr("Invalid class code value."))
            status = False

        if code in self.codes and not self.edit_mode:
            self.append_warning_msg(
                self.tr(f"Code value '{code!s}' is already in use.")
            )
            status = False

        return status

    def on_delete_class(self):
        # Slot raised to delete land cover class.
        if self.lc_class_info is None:
            log("No land cover class reference.")
            return

        idx = self.lc_class_info.idx
        if idx < 0:
            log("Invalid land cover class reference.")
            return

        row_num = self.lc_class_info.idx
        self.lc_class_info = None
        self.notify_delete.emit(row_num)
        self.acceptPanel()

    def update_class_info(self) -> bool:
        """
        Updates class info object with widget values.
        """
        status = self.validate()
        if not status:
            return False

        name = self.txt_cls_name.text()
        code = self.sb_cls_code.value()
        color = self.clr_btn.color().name()
        curr_idx = self.cbo_cls_parent.currentIndex()
        parent = self.cbo_cls_parent.itemData(curr_idx)

        lcc = LCClass(code, name, name, color=color)

        if self.lc_class_info is None:
            self.lc_class_info = LCClassInfo()

        self.lc_class_info.lcc = lcc
        self.lc_class_info.parent = parent

        return True

    def set_parent_icon(self, clr: str, idx: int):
        """
        Sets the parent class combobox to show the given color as an icon
        for the item in the given index.
        """
        if isinstance(clr, str):
            clr = QtGui.QColor(clr)

        if not clr.isValid():
            return

        size = self.cbo_cls_parent.iconSize()
        px = QtGui.QPixmap(size)
        p = QtGui.QPainter()
        px.fill(QtCore.Qt.transparent)
        p.begin(px)
        brush = QtGui.QBrush(clr, QtCore.Qt.SolidPattern)
        p.setBrush(brush)
        pen = QtGui.QPen(QtCore.Qt.NoPen)
        p.setPen(pen)
        rect = QtCore.QRect(QtCore.QPoint(0, 0), size)
        p.drawRect(rect)
        p.end()

        icon = QtGui.QIcon(px)
        self.cbo_cls_parent.setItemIcon(idx, icon)

    def _on_parent_changed(self, idx: int):
        # Slot raised when parent index has changed.
        if idx == -1:
            return

        if not self.cbo_cls_parent.currentText():
            return

        parent_lcc = self.cbo_cls_parent.itemData(self.cbo_cls_parent.currentIndex())
        if parent_lcc is None:
            return

        self.set_parent_icon(parent_lcc.color, idx)

    def on_accept_info(self):
        # Slot raised to validate and submit class details to the caller.
        status = self.update_class_info()
        if status:
            self.updated = True
            self.acceptPanel()


class TrendsEarthOptionsFactory(QgsOptionsWidgetFactory):
    def __init__(self):  # pylint: disable=useless-super-delegation
        super().__init__()

        self.dock_widget = None
        self.setTitle(OPTIONS_TITLE)

    def icon(self):  # pylint: disable=missing-function-docstring
        trends_earth_icon = os.path.join(ICON_PATH, OPTIONS_ICON)

        return QIcon(trends_earth_icon)

    def set_dock_widget(self, dock_widget):
        # Widget required to update the title for the dock based
        # on the offline mode state
        self.dock_widget = dock_widget

    def createWidget(self, parent):  # pylint: disable=missing-function-docstring
        return TrendsEarthSettings(self.dock_widget, parent)
