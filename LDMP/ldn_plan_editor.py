"""Editable interventions, targets, objectives and optimizer settings for LDN plans."""

import copy
import math
import uuid

from qgis.core import QgsApplication
from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt import QtCore, QtGui, QtWidgets

from .planning_regions import regions_from_layer
from .utils import FileUtils

_DEFAULT_INTERVENTIONS = [
    {
        "id": "avoid",
        "name": "Avoid",
        "arr_classes": [1],
        "land_types": None,
        "effectiveness": 1.0,
        "relative_cost_per_km2": 1.0,
    },
    {
        "id": "reduce",
        "name": "Reduce",
        "arr_classes": [2],
        "land_types": None,
        "effectiveness": 1.0,
        "relative_cost_per_km2": 1.0,
    },
    {
        "id": "reverse",
        "name": "Reverse",
        "arr_classes": [3],
        "land_types": None,
        "effectiveness": 1.0,
        "relative_cost_per_km2": 1.0,
    },
]

_OBJECTIVE_DIRECTIONS = ("maximize", "minimize")

_OUTCOME_RESPONSE_FIELDS = (
    (
        "soc_gain",
        "Soil organic carbon gain by target year (t C/ha)",
        "t C",
    ),
    (
        "productivity_gain",
        "Productivity-index gain by target year (index points/ha)",
        "index points",
    ),
)


def _fit_dialog(dialog, width, height):
    available = dialog.screen().availableGeometry()
    dialog.resize(
        min(width, available.width() - 40), min(height, available.height() - 60)
    )


class ChoiceTable(QtWidgets.QTableWidget):
    """A bounded, searchable checklist without a widget per option."""

    def __init__(self, parent=None):
        super().__init__(0, 1, parent)
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.setMinimumHeight(96)
        self.setMaximumHeight(220)
        self.setSizeAdjustPolicy(
            QtWidgets.QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored
        )
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )

    def set_options(self, options, selected=(), colors=None):
        colors = colors or {}
        selected = set(selected)
        options = list(options)
        available = {value for _label, value in options}
        options.extend(
            (self.tr("Unavailable: %s") % value, value)
            for value in selected
            if value not in available
        )
        self.blockSignals(True)
        self.setRowCount(0)
        for label, value in options:
            row = self.rowCount()
            self.insertRow(row)
            item = QtWidgets.QTableWidgetItem(str(label))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, value)
            item.setFlags(
                QtCore.Qt.ItemFlag.ItemIsEnabled
                | QtCore.Qt.ItemFlag.ItemIsUserCheckable
                | QtCore.Qt.ItemFlag.ItemIsSelectable
            )
            item.setCheckState(
                QtCore.Qt.CheckState.Checked
                if value in selected
                else QtCore.Qt.CheckState.Unchecked
            )
            item.setToolTip(str(label))
            color = QtGui.QColor(colors.get(value) or "")
            if color.isValid():
                swatch = QtGui.QPixmap(14, 14)
                swatch.fill(color)
                item.setIcon(QtGui.QIcon(swatch))
            self.setItem(row, 0, item)
        self.blockSignals(False)

    def checked_data(self):
        return [
            self.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)
            for row in range(self.rowCount())
            if self.item(row, 0).checkState() == QtCore.Qt.CheckState.Checked
        ]

    def filter(self, text):
        query = text.casefold().strip()
        for row in range(self.rowCount()):
            self.setRowHidden(row, query not in self.item(row, 0).text().casefold())


class ScopeDialog(QtWidgets.QDialog):
    def __init__(
        self,
        parent,
        regions,
        land_types,
        land_cover_classes,
        selected,
        draw_polygon,
        load_jurisdictions,
        land_cover_colors=None,
        title=None,
        note=None,
        show_land_types=True,
    ):
        super().__init__(parent)
        self.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.setWindowTitle(title or self.tr("Applies to"))
        self._regions = copy.deepcopy(regions)
        self._draw_polygon = draw_polygon
        self._load_jurisdictions = load_jurisdictions
        self._selected = copy.deepcopy(selected or {})
        layout = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            note
            or self.tr(
                "Choose any entries within each tab. Areas, land types and land-cover "
                "filters are combined. No selection in a tab means no restriction."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        tabs = QtWidgets.QTabWidget()
        layout.addWidget(tabs, 1)

        areas_group = QtWidgets.QWidget()
        areas_layout = QtWidgets.QVBoxLayout(areas_group)
        tabs.addTab(areas_group, self.tr("Areas"))
        self._region_search = QtWidgets.QLineEdit()
        self._region_search.setPlaceholderText(self.tr("Search areas"))
        self._region_search.textChanged.connect(self._filter_regions)
        areas_layout.addWidget(self._region_search)
        self._region_table = ChoiceTable()
        self._region_table.setAccessibleName(self.tr("Areas"))
        self._region_table.itemChanged.connect(self._region_selection_changed)
        areas_layout.addWidget(self._region_table, 1)
        self._region_status = QtWidgets.QLabel()
        self._region_status.setWordWrap(True)
        areas_layout.addWidget(self._region_status)
        add_areas = QtWidgets.QToolButton()
        add_areas.setText(self.tr("Add areas..."))
        add_areas.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        area_menu = QtWidgets.QMenu(add_areas)
        area_menu.addAction(self.tr("Import areas from file..."), self._import_regions)
        area_menu.addAction(self.tr("Draw polygon on map..."), self._start_drawing)
        area_menu.addAction(
            self.tr("Add polygons from project layer..."), self._import_layer
        )
        admin_action = area_menu.addAction(
            self.tr("Reload administrative units"), self._add_jurisdictions
        )
        admin_action.setEnabled(load_jurisdictions is not None)
        add_areas.setMenu(area_menu)
        areas_layout.addWidget(add_areas)
        self._populate_regions()

        land_group = QtWidgets.QWidget(self)
        if show_land_types:
            tabs.addTab(land_group, self.tr("Land types"))
        else:
            land_group.hide()
        land_group_layout = QtWidgets.QVBoxLayout(land_group)
        self._land_type_search = QtWidgets.QLineEdit()
        self._land_type_search.setPlaceholderText(self.tr("Search land types"))
        self._land_type_search.textChanged.connect(
            lambda text: self._land_type_table.filter(text)
        )
        land_group_layout.addWidget(self._land_type_search)
        if not land_types:
            empty_label = QtWidgets.QLabel(
                self.tr(
                    "No land types are available. Under Baseline and "
                    "reporting breakdowns, choose saved land types or a "
                    "land-cover dataset."
                )
            )
            empty_label.setWordWrap(True)
            land_group_layout.addWidget(empty_label)
        self._land_type_table = ChoiceTable()
        self._land_type_table.setAccessibleName(self.tr("Land types"))
        self._land_type_table.set_options(
            [(f"{label} ({code})", int(code)) for code, label in land_types.items()],
            self._selected.get("land_types") or [],
        )
        land_group_layout.addWidget(self._land_type_table)

        cover_group = QtWidgets.QWidget()
        tabs.addTab(cover_group, self.tr("Land cover"))
        cover_group_layout = QtWidgets.QVBoxLayout(cover_group)
        self._land_cover_search = QtWidgets.QLineEdit()
        self._land_cover_search.setPlaceholderText(self.tr("Search land-cover classes"))
        self._land_cover_search.textChanged.connect(
            lambda text: self._land_cover_table.filter(text)
        )
        cover_group_layout.addWidget(self._land_cover_search)
        if not land_cover_classes:
            cover_group_layout.addWidget(
                QtWidgets.QLabel(
                    self.tr("Select a land-cover layer to use these classes.")
                )
            )
        self._land_cover_table = ChoiceTable()
        self._land_cover_table.setAccessibleName(self.tr("Land-cover classes"))
        self._land_cover_table.set_options(
            [
                (f"{label} ({code})", int(code))
                for code, label in land_cover_classes.items()
            ],
            self._selected.get("land_cover_classes") or [],
            land_cover_colors,
        )
        cover_group_layout.addWidget(self._land_cover_table)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if self._load_jurisdictions:
            self._add_jurisdictions()
        _fit_dialog(self, 560, 480)

    def _populate_regions(self):
        sorted_regions = sorted(
            self._regions.items(),
            key=lambda entry: (
                str(entry[1].get("name", entry[0])).casefold(),
                entry[0],
            ),
        )
        self._region_table.set_options(
            [(region.get("name", key), key) for key, region in sorted_regions],
            self._selected.get("region_ids") or [],
        )
        self._region_status.setText(
            self.tr("%d areas available") % len(self._regions)
            if self._regions
            else self.tr("No areas yet. Use Add areas to import polygons.")
        )
        self._filter_regions(self._region_search.text())

    def _filter_regions(self, search):
        self._region_table.filter(search)

    def _region_selection_changed(self, *_args):
        self._selected["region_ids"] = self._region_table.checked_data()

    def _choose_import_fields(self, layer):
        """Ask which fields name the imported areas and identify them."""
        fields = layer.fields().names()
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(self.tr("Import areas"))
        layout = QtWidgets.QVBoxLayout(dialog)
        note = QtWidgets.QLabel(
            self.tr(
                "Polygons are copied into the plan setup. Choose an ID field to "
                "replace previously imported areas with matching IDs when you "
                "import an updated file."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QtWidgets.QFormLayout()
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        name_combo = QtWidgets.QComboBox()
        name_combo.addItem(self.tr("Detect automatically"), None)
        id_combo = QtWidgets.QComboBox()
        id_combo.addItem(self.tr("None (create new areas)"), None)
        for field in fields:
            name_combo.addItem(field, field)
            id_combo.addItem(field, field)
        form.addRow(self.tr("Name field"), name_combo)
        form.addRow(self.tr("ID field"), id_combo)
        layout.addLayout(form)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
        choice = (name_combo.currentData(), id_combo.currentData())
        dialog.deleteLater()
        return choice if accepted else None

    def _import_from_layer(self, layer, **kwargs):
        fields = self._choose_import_fields(layer)
        if fields is None:
            return
        name_field, key_field = fields
        try:
            self._merge_regions(
                regions_from_layer(
                    layer, name_field=name_field, key_field=key_field, **kwargs
                )
            )
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self.tr("Planning regions"), str(exc))
        self._populate_regions()

    def _import_regions(self):
        from qgis.core import QgsVectorLayer, QgsWkbTypes

        from .ldn_planning_actions import choose_input_files

        path = choose_input_files(
            self,
            self.tr("Select area file"),
            self.tr("Vector files (*.gpkg *.shp *.geojson *.json)"),
        )
        if not path:
            return
        layer = QgsVectorLayer(path, "LDN planning polygons", "ogr")
        if not layer.isValid() or layer.geometryType() != QgsWkbTypes.PolygonGeometry:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Planning regions"),
                self.tr("Choose a file containing polygons."),
            )
            return
        self._import_from_layer(layer, source="file")

    def _import_layer(self):
        from qgis.core import QgsProject, QgsWkbTypes

        layers = [
            layer
            for layer in QgsProject.instance().mapLayers().values()
            if layer.isValid() and layer.geometryType() == QgsWkbTypes.PolygonGeometry
        ]
        if not layers:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Planning regions"),
                self.tr("No polygon layers are available."),
            )
            return
        labels = [layer.name() for layer in layers]
        selected, accepted = QtWidgets.QInputDialog.getItem(
            self, self.tr("Select polygon layer"), self.tr("Layer"), labels, 0, False
        )
        if not accepted:
            return
        layer = layers[labels.index(selected)]
        self._import_from_layer(layer, selected_only=bool(layer.selectedFeatureCount()))

    def _add_jurisdictions(self):
        if not self._load_jurisdictions:
            return
        try:
            regions = self._load_jurisdictions()
        except (RuntimeError, ValueError, OSError) as exc:
            self._region_status.setText(
                self.tr(
                    "Could not load administrative units: %s. Use Add areas to retry."
                )
                % str(exc)
            )
            return
        self._regions = {**regions, **self._regions}
        self._populate_regions()

    def _start_drawing(self):
        if self._draw_polygon:
            parent = self.parentWidget()
            if isinstance(parent, QtWidgets.QDialog):
                parent.hide()
            self._draw_polygon(self, self._polygon_added)

    def _merge_regions(self, regions):
        self._regions.update(regions)

    def _polygon_added(self, region_id, region):
        self._merge_regions({region_id: region})
        if self._selected.get("region_ids") is None:
            self._selected["region_ids"] = []
        if region_id not in self._selected["region_ids"]:
            self._selected["region_ids"].append(region_id)
        self._populate_regions()

    def scope(self):
        return {
            "region_ids": self._region_table.checked_data() or None,
            "land_types": self._land_type_table.checked_data() or None,
            "land_cover_classes": self._land_cover_table.checked_data() or None,
            "land_cover_layer_id": None,
        }

    def regions(self):
        return copy.deepcopy(self._regions)


class RasterBandInput(QtWidgets.QWidget):
    def __init__(self, path="", band_index=1, parent=None):
        super().__init__(parent)
        self.path = QtWidgets.QLineEdit(path or "")
        self.band = QtWidgets.QComboBox()
        band_label = QtWidgets.QLabel(self.tr("Band number:"))
        band_label.setBuddy(self.band)
        self.browse = QtWidgets.QPushButton(self.tr("Browse..."))
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.path, 1)
        row.addWidget(band_label)
        row.addWidget(self.band)
        row.addWidget(self.browse)
        self.browse.clicked.connect(self._browse)
        self.path.textChanged.connect(lambda _text: self._populate_bands(band_index))
        self._populate_bands(band_index)

    def _browse(self):
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Select raster"),
            self.path.text(),
            self.tr("Raster files (*);;All files (*)"),
        )
        if path:
            self.path.setText(path)

    def _populate_bands(self, preferred_band=1):
        from osgeo import gdal

        dataset = gdal.Open(self.path.text()) if self.path.text().strip() else None
        count = dataset.RasterCount if dataset is not None else 0
        previous = self.band.currentData()
        selected = previous if previous is not None else preferred_band
        self.band.clear()
        if dataset is not None:
            for index in range(1, count + 1):
                description = dataset.GetRasterBand(index).GetDescription()
                label = f"{index}: {description}" if description else str(index)
                self.band.addItem(label, index)
        elif not self.path.text().strip():
            self.band.addItem(str(selected), selected)
        dataset = None
        if self.band.findData(selected) < 0:
            self.band.addItem(self.tr("Unavailable: %s") % selected, selected)
        self.band.setCurrentIndex(self.band.findData(selected))

    def band_index(self):
        return int(self.band.currentData() or 1)


class PlanRowDialog(QtWidgets.QDialog):
    def __init__(self, editor, kind, record, is_new=False):
        super().__init__(editor)
        self.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self._editor = editor
        self._kind = kind
        self._record = copy.deepcopy(record)
        self._regions = copy.deepcopy(editor._regions)
        self._scope = editor._record_scope(record)
        titles = {
            "intervention": (self.tr("Edit intervention"), self.tr("Add intervention")),
            "target": (self.tr("Edit target"), self.tr("Add target")),
            "objective": (self.tr("Edit objective"), self.tr("Add objective")),
        }
        edit_title, add_title = titles[kind]
        self.setWindowTitle(add_title if is_new else edit_title)
        layout = QtWidgets.QVBoxLayout(self)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        body = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(body)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(
            QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.name_edit = QtWidgets.QLineEdit(record["name"])
        form.addRow(self.tr("Name"), self.name_edit)
        if kind == "intervention":
            self.arr_classes = ChoiceTable()
            self.arr_classes.setMaximumHeight(110)
            self.arr_classes.set_options(editor._arr_options(), record["arr_classes"])
            form.addRow(self.tr("Eligible ARR classes"), self.arr_classes)
            self.effectiveness = self._spin(100 * record.get("effectiveness", 1.0))
            self.effectiveness.setMaximum(100)
            self.effectiveness.setSuffix(" %")
            form.addRow(self.tr("Effectiveness"), self.effectiveness)
            self.effectiveness_raster = RasterBandInput(
                record.get("effectiveness_raster_path"),
                record.get("effectiveness_raster_band", 1),
                self,
            )
            self.effectiveness_raster.setToolTip(
                self.tr(
                    "Optional raster band of per-pixel effectiveness multipliers "
                    "between zero and one. No-data pixels cannot receive this "
                    "intervention."
                )
            )
            form.addRow(self.tr("Effectiveness raster"), self.effectiveness_raster)
            self.effectiveness_classes = QtWidgets.QSpinBox()
            self.effectiveness_classes.setRange(2, 1024)
            self.effectiveness_classes.setValue(
                int(record.get("effectiveness_classes") or 32)
            )
            self.effectiveness_classes_label = QtWidgets.QLabel(
                self.tr("Effectiveness classes")
            )
            form.addRow(self.effectiveness_classes_label, self.effectiveness_classes)
            self.cost = self._spin(record.get("relative_cost_per_km2", 1.0))
            form.addRow(self.tr("Relative cost/km²"), self.cost)
            self.cost_raster = RasterBandInput(
                record.get("cost_raster_path"),
                record.get("cost_raster_band", 1),
                self,
            )
            self.cost_raster.setToolTip(
                self.tr(
                    "Optional raster band of per-pixel multipliers of the relative "
                    "cost. No-data pixels cannot receive this intervention."
                )
            )
            form.addRow(self.tr("Cost raster"), self.cost_raster)
            self.cost_classes = QtWidgets.QSpinBox()
            self.cost_classes.setRange(2, 1024)
            self.cost_classes.setValue(int(record.get("cost_classes") or 32))
            self.cost_classes.setToolTip(
                self.tr(
                    "Number of quantile classes the optimizer uses to tell cheaper "
                    "from more expensive areas for this intervention. Costs are "
                    "averaged within planning strata, so more classes enlarge the "
                    "model but never add strata."
                )
            )
            self.cost_classes_label = QtWidgets.QLabel(self.tr("Cost classes"))
            form.addRow(self.cost_classes_label, self.cost_classes)
            self.cost_raster.path.textChanged.connect(self._update_raster_classes)
            self.effectiveness_raster.path.textChanged.connect(
                self._update_raster_classes
            )
            self._update_raster_classes()
            self.land_cover_transition = QtWidgets.QComboBox()
            self.land_cover_transition.addItem(self.tr("No assumed transition"), None)
            available_classes = editor._land_cover_classes.get(
                editor._scope_cover_key, {}
            )
            for class_code, class_name in sorted(available_classes.items()):
                self.land_cover_transition.addItem(str(class_name), int(class_code))
            transition_to = record.get("land_cover_transition_to")
            if transition_to is not None:
                index = self.land_cover_transition.findData(int(transition_to))
                if index < 0:
                    self.land_cover_transition.addItem(
                        self.tr("Unavailable: %s") % transition_to,
                        int(transition_to),
                    )
                    index = self.land_cover_transition.count() - 1
                self.land_cover_transition.setCurrentIndex(index)
            self.land_cover_transition.setToolTip(
                self.tr(
                    "The scenario raster assigns this class to allocated pixels. "
                    "The transition is an assumption and does not change the "
                    "source land-cover dataset."
                )
            )
            form.addRow(
                self.tr("Assumed destination land cover"),
                self.land_cover_transition,
            )
            self.outcome_responses = {}
            saved_responses = record.get("outcome_responses") or {}
            for outcome_id, label, _unit in _OUTCOME_RESPONSE_FIELDS:
                response = saved_responses.get(outcome_id) or {}
                response_input = self._spin(response.get("value_per_ha") or 0)
                response_input.setToolTip(
                    self.tr(
                        "Expected cumulative change per treated hectare by the "
                        "plan target year. Enter zero when no response estimate "
                        "is available."
                    )
                )
                self.outcome_responses[outcome_id] = response_input
                form.addRow(self.tr(label), response_input)
        else:
            self.intervention_choices = ChoiceTable()
            self.intervention_choices.setMaximumHeight(140)
            self.intervention_choices.set_options(
                [(row["name"], row["id"]) for row in editor._intervention_rows],
                record.get("intervention_ids") or [],
            )
            form.addRow(self.tr("Interventions that count"), self.intervention_choices)
            selected_measure = (
                "outcome:" + record["outcome_id"]
                if record.get("outcome_id")
                else "value:" + record["value_layer_id"]
                if record.get("value_layer_id")
                else "area"
            )
            self.measure = self._combo(editor._measure_options(), selected_measure)
            self.measure.setToolTip(
                self.tr(
                    "Area counts hectares treated. A value layer counts the value "
                    "per hectare of treated pixels. An outcome uses the expected "
                    "per-hectare response entered on its interventions."
                )
            )
            form.addRow(self.tr("Measure"), self.measure)
            directions = [
                (label, value)
                for label, value in editor._direction_options()
                if (value in _OBJECTIVE_DIRECTIONS) == (kind == "objective")
            ]
            self.direction = self._combo(directions, record["direction"])
            form.addRow(self.tr("Direction"), self.direction)
            self.amount = self._spin(record.get("amount") or 0)
            self.amount_label = QtWidgets.QLabel(self.tr("Amount"))
            form.addRow(self.amount_label, self.amount)
            self._unit_selected = record.get("unit", "km2")
            self.unit = QtWidgets.QComboBox()
            self.unit_label = QtWidgets.QLabel(self.tr("Unit"))
            form.addRow(self.unit_label, self.unit)
            self.weight = self._spin(record.get("weight", 1.0))
            self.weight.setMinimum(0.01)
            self.weight.setToolTip(
                self.tr(
                    "Relative importance when several objectives are combined as a "
                    "weighted sum. Each objective is first scaled by the best value "
                    "it could reach on its own."
                )
            )
            self.weight_label = QtWidgets.QLabel(self.tr("Weight"))
            form.addRow(self.weight_label, self.weight)
            self.counting = self._combo(
                editor._counting_options(), record.get("counting", "treated_area")
            )
            for index in range(self.counting.count()):
                self.counting.setItemData(
                    index,
                    editor._counting_tooltips().get(self.counting.itemData(index), ""),
                    QtCore.Qt.ItemDataRole.ToolTipRole,
                )
            self._counting_selected = self.counting.currentData()
            self._update_counting_tooltip()
            form.addRow(self.tr("Accounting method"), self.counting)
            self.conversion = self._spin(record.get("hectares_per_unit") or 0)
            self.conversion_label = QtWidgets.QLabel(
                self.tr("Hectares per custom unit")
            )
            form.addRow(self.conversion_label, self.conversion)
            self.measure.currentIndexChanged.connect(self._update_measure)
            self.unit.currentIndexChanged.connect(self._update_measure)
            self.counting.currentIndexChanged.connect(self._counting_changed)
            self._update_measure()
        scope_group = QtWidgets.QGroupBox(self.tr("Applies to"))
        scope_layout = QtWidgets.QVBoxLayout(scope_group)
        self.scope_summary = QtWidgets.QLabel()
        self.scope_summary.setWordWrap(True)
        self.scope_summary.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        scope_layout.addWidget(self.scope_summary)
        scope_button = QtWidgets.QPushButton(self.tr("Choose areas and filters..."))
        scope_button.clicked.connect(self._edit_scope)
        scope_layout.addWidget(scope_button)
        form.addRow(scope_group)
        self._update_scope_summary()
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        _fit_dialog(self, 600, 620)

    def _spin(self, value):
        spin = QtWidgets.QDoubleSpinBox()
        spin.setRange(0, 1e15)
        spin.setDecimals(4)
        spin.setValue(float(value))
        return spin

    def _combo(self, options, selected):
        combo = QtWidgets.QComboBox()
        for label, value in options:
            combo.addItem(label, value)
        if combo.findData(selected) < 0:
            combo.addItem(self.tr("Unavailable: %s") % selected, selected)
        combo.setCurrentIndex(combo.findData(selected))
        return combo

    def _update_scope_summary(self):
        self.scope_summary.setText(
            self._editor._scope_summary(self._scope, self._regions)
        )

    def _update_raster_classes(self, *_args):
        has_cost_raster = bool(self.cost_raster.path.text().strip())
        has_effectiveness_raster = bool(self.effectiveness_raster.path.text().strip())
        self.cost_classes.setEnabled(has_cost_raster)
        self.cost_classes_label.setEnabled(has_cost_raster)
        self.effectiveness_classes.setEnabled(has_effectiveness_raster)
        self.effectiveness_classes_label.setEnabled(has_effectiveness_raster)

    def _update_measure(self, *_args):
        if self.unit.count():
            self._unit_selected = self.unit.currentData()
        measure_id = self.measure.currentData() or "area"
        outcome_id = (
            measure_id.removeprefix("outcome:")
            if measure_id.startswith("outcome:")
            else None
        )
        value_layer_id = (
            measure_id.removeprefix("value:")
            if measure_id.startswith("value:")
            else None
        )
        options = self._editor._unit_options(value_layer_id, outcome_id)
        self.unit.blockSignals(True)
        self.unit.clear()
        for label, value in options:
            self.unit.addItem(label, value)
        self.unit.setCurrentIndex(max(0, self.unit.findData(self._unit_selected)))
        self.unit.blockSignals(False)
        is_outcome = bool(outcome_id)
        self.counting.blockSignals(True)
        self.counting.setEnabled(not is_outcome)
        if is_outcome:
            self.counting.setCurrentIndex(
                max(0, self.counting.findData("treated_area"))
            )
        else:
            selected = self.counting.findData(self._counting_selected)
            if selected >= 0:
                self.counting.setCurrentIndex(selected)
        self.counting.blockSignals(False)
        self._update_counting_tooltip()
        is_objective = self._kind == "objective"
        for widget in (self.amount, self.amount_label, self.unit, self.unit_label):
            widget.setVisible(not is_objective)
        show_weight = (
            is_objective and self._editor.combination.currentData() == "weighted"
        )
        self.weight.setVisible(show_weight)
        self.weight_label.setVisible(show_weight)
        is_custom = not is_objective and self.unit.currentData() == "custom"
        self.conversion.setVisible(is_custom)
        self.conversion_label.setVisible(is_custom)

    def _counting_changed(self, *_args):
        if self.counting.isEnabled():
            self._counting_selected = self.counting.currentData()
        self._update_counting_tooltip()

    def _update_counting_tooltip(self):
        tooltip = self._editor._counting_tooltips().get(self.counting.currentData(), "")
        if not self.counting.isEnabled():
            tooltip = self.tr(
                "Outcome responses are given per treated hectare, so they always "
                "use treated area."
            )
        self.counting.setToolTip(tooltip)

    def _edit_scope(self):
        dialog = ScopeDialog(
            self,
            self._regions,
            self._editor._land_types,
            self._editor._land_cover_classes.get(self._editor._scope_cover_key, {}),
            self._scope,
            self._editor._capture_polygon,
            self._editor._jurisdiction_loader,
            land_cover_colors=self._editor._land_cover_colors.get(
                self._editor._scope_cover_key, {}
            ),
        )

        def apply_scope():
            self._scope = dialog.scope()
            self._scope["land_cover_layer_id"] = (
                self._editor._scope_cover_key
                if self._scope["land_cover_classes"]
                else None
            )
            self._regions = dialog.regions()
            self._update_scope_summary()

        dialog.accepted.connect(apply_scope)
        dialog.finished.connect(lambda _result: self.show())
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def record(self):
        record = {**self._record, **self._scope, "name": self.name_edit.text().strip()}
        if self._kind == "intervention":
            record.update(
                arr_classes=self.arr_classes.checked_data(),
                effectiveness=self.effectiveness.value() / 100.0,
                effectiveness_raster_path=(
                    self.effectiveness_raster.path.text().strip() or None
                ),
                effectiveness_raster_band=self.effectiveness_raster.band_index(),
                effectiveness_classes=self.effectiveness_classes.value(),
                relative_cost_per_km2=self.cost.value(),
                cost_raster_path=self.cost_raster.path.text().strip() or None,
                cost_raster_band=self.cost_raster.band_index(),
                cost_classes=self.cost_classes.value(),
            )
            responses = copy.deepcopy(record.get("outcome_responses") or {})
            for outcome_id, _label, unit in _OUTCOME_RESPONSE_FIELDS:
                value_per_ha = self.outcome_responses[outcome_id].value()
                if value_per_ha:
                    responses[outcome_id] = {
                        "value_per_ha": value_per_ha,
                        "unit": unit,
                        "period": "by target year",
                    }
                else:
                    responses.pop(outcome_id, None)
            record["outcome_responses"] = responses
            record["land_cover_transition_to"] = (
                self.land_cover_transition.currentData()
            )
        else:
            measure_id = self.measure.currentData()
            value_layer_id = (
                measure_id.removeprefix("value:")
                if measure_id.startswith("value:")
                else None
            )
            outcome_id = (
                measure_id.removeprefix("outcome:")
                if measure_id.startswith("outcome:")
                else None
            )
            is_objective = self._kind == "objective"
            record.update(
                intervention_ids=self.intervention_choices.checked_data(),
                value_layer_id=value_layer_id,
                outcome_id=outcome_id,
                direction=self.direction.currentData(),
                amount=None if is_objective else self.amount.value(),
                unit=(
                    ("value" if value_layer_id else "outcome" if outcome_id else "km2")
                    if is_objective
                    else self.unit.currentData()
                ),
                weight=self.weight.value() if is_objective else 1.0,
                counting=self.counting.currentData(),
            )
            if record["unit"] == "custom":
                record["hectares_per_unit"] = self.conversion.value()
            else:
                record.pop("hectares_per_unit", None)
        return record

    def accept(self):
        try:
            self._editor._validate_record(self._kind, self.record(), self._regions)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        super().accept()


class LDNPlanEditor(QtWidgets.QWidget):
    changed = QtCore.pyqtSignal()
    preview_requested = QtCore.pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        self._land_types = {}
        self._land_cover_bands = {}
        self._land_cover_classes = {}
        self._land_cover_colors = {}
        self._scope_cover_key = None
        self._scope_cover_legend = {}
        self._preview_buttons = []
        self._intervention_rows = []
        self._goal_rows = []
        self._value_layers = []
        self._exclusions = {}
        self._regions = {}
        self._settings = {}
        self._jurisdiction_loader = None
        land_cover_layout = QtWidgets.QFormLayout()
        land_cover_layout.setRowWrapPolicy(
            QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows
        )
        self.scope_land_cover_combo = QtWidgets.QComboBox()
        self.scope_land_cover_combo.addItem(self.tr("Not selected"), None)
        self.scope_land_cover_combo.currentIndexChanged.connect(
            self._scope_land_cover_changed
        )
        self.scope_land_cover_combo.activated.connect(self._scope_land_cover_chosen)
        self._scope_cover_record = None
        land_cover_layout.addRow(
            self.tr("Land cover for targeting (optional)"),
            self.scope_land_cover_combo,
        )
        layout.addLayout(land_cover_layout)
        note = QtWidgets.QLabel(
            self.tr(
                "The optimizer chooses where to place interventions. "
                "Scope filters combine: selected areas AND selected "
                "land types AND selected land-cover classes."
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        intervention_group = QtWidgets.QGroupBox(self.tr("Interventions"))
        intervention_layout = QtWidgets.QVBoxLayout(intervention_group)
        self.interventions = self._summary_table("intervention")
        intervention_layout.addWidget(self.interventions)
        layout.addWidget(intervention_group)

        value_group = QtWidgets.QGroupBox(self.tr("Value layers"))
        value_layout = QtWidgets.QVBoxLayout(value_group)
        value_note = QtWidgets.QLabel(
            self.tr(
                "A value layer gives a value per hectare for each pixel, such as "
                "soil organic carbon or biodiversity, so targets and objectives can "
                "measure value instead of area. Pixels where a value layer used by a "
                "target or objective has no data cannot receive the interventions "
                "it counts."
            )
        )
        value_note.setWordWrap(True)
        value_layout.addWidget(value_note)
        self.value_layer_table = QtWidgets.QTableWidget(0, 3)
        self.value_layer_table.setHorizontalHeaderLabels(
            [self.tr("Name"), self.tr("Values"), self.tr("Actions")]
        )
        self.value_layer_table.verticalHeader().hide()
        self.value_layer_table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.value_layer_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        header = self.value_layer_table.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.value_layer_table.cellDoubleClicked.connect(
            lambda row, _column: (
                row < len(self._value_layers)
                and self._edit_value_layer(self._value_layers[row]["id"])
            )
        )
        value_layout.addWidget(self.value_layer_table)
        layout.addWidget(value_group)

        self.targets, _ = self._add_plan_section(
            layout,
            "target",
            self.tr("Targets"),
            self.tr("Set a minimum or maximum amount."),
            self.tr("Add target..."),
        )
        self.objectives, objective_layout = self._add_plan_section(
            layout,
            "objective",
            self.tr("Objectives"),
            self.tr("Choose what to maximize or minimize."),
            self.tr("Add objective..."),
        )
        objective_form = QtWidgets.QFormLayout()
        objective_form.setRowWrapPolicy(
            QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows
        )
        objective_layout.addLayout(objective_form)

        exclusion_group = QtWidgets.QGroupBox(self.tr("Exclusions"))
        exclusion_layout = QtWidgets.QHBoxLayout(exclusion_group)
        self.exclusion_summary = QtWidgets.QLabel()
        self.exclusion_summary.setWordWrap(True)
        self.exclusion_summary.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        exclusion_layout.addWidget(self.exclusion_summary, 1)
        self.exclusion_button = QtWidgets.QPushButton(self.tr("Edit exclusions..."))
        self.exclusion_button.clicked.connect(self._edit_exclusions)
        exclusion_layout.addWidget(self.exclusion_button)
        layout.addWidget(exclusion_group)

        advanced = QtWidgets.QGroupBox(self.tr("Run settings"))
        form = QtWidgets.QFormLayout(advanced)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        self.objective = QtWidgets.QComboBox()
        self.objective.setMinimumContentsLength(10)
        self.objective.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.objective.addItem(self.tr("Meet all targets at lowest cost"), "min_cost")
        self.objective.addItem(self.tr("Most benefit"), "max_benefit")
        self.objective.addItem(
            self.tr("Best progress toward targets within a budget"), "best_progress"
        )
        self.objective.setToolTip(
            self.tr(
                "Lowest cost: meet every target as cheaply as possible, then do as "
                "well as possible on objectives at that cost.\n"
                "Most benefit: meet every target, then do as well as possible on "
                "objectives, spending up to the budget if one is given.\n"
                "Best progress: get as close to the targets as the budget allows, "
                "then use objectives to choose among equally close plans."
            )
        )
        self.budget = QtWidgets.QDoubleSpinBox()
        self.budget.setRange(0, 1e15)
        self.budget.setDecimals(2)
        self.budget.setToolTip(
            self.tr(
                "Total relative cost the plan may spend. Required for Best progress; "
                "optional for Most benefit (0 = no budget)."
            )
        )
        self.objective.currentIndexChanged.connect(self._update_objective_widgets)
        form.addRow(self.tr("Run mode"), self.objective)
        self.budget_label = QtWidgets.QLabel(self.tr("Budget"))
        form.addRow(self.budget_label, self.budget)
        self.budget.valueChanged.connect(self._update_objective_widgets)
        self.objective_hint = QtWidgets.QLabel()
        self.objective_hint.setWordWrap(True)
        form.addRow(self.objective_hint)
        self.combination = QtWidgets.QComboBox()
        self.combination.addItem(self.tr("Weighted sum"), "weighted")
        self.combination.addItem(self.tr("In listed order"), "ordered")
        self.combination.setToolTip(
            self.tr(
                "Weighted sum: trade objectives off against each other using their "
                "weights, each scaled by the best value it could reach alone.\n"
                "In listed order: get as much as possible of the first objective, "
                "then the second without giving up the first, and so on."
            )
        )
        self.combination.currentIndexChanged.connect(self._render_tables)
        self.combination_label = QtWidgets.QLabel(self.tr("Combine objectives"))
        objective_form.addRow(self.combination_label, self.combination)
        self.tolerance = QtWidgets.QDoubleSpinBox()
        self.tolerance.setRange(0, 50)
        self.tolerance.setDecimals(2)
        self.tolerance.setSuffix(" %")
        self.tolerance.setToolTip(
            self.tr(
                "How much of an earlier objective may be given up to improve later "
                "ones. Small values avoid numerical trouble."
            )
        )
        self.tolerance_label = QtWidgets.QLabel(self.tr("Objective tolerance"))
        objective_form.addRow(self.tolerance_label, self.tolerance)
        self.backend = QtWidgets.QComboBox()
        self.backend.addItem("HiGHS via SciPy", "scipy")
        try:
            import highspy  # noqa: F401
        except ImportError:
            pass
        else:
            self.backend.addItem("HiGHS via highspy (parallel)", "highspy")
        form.addRow(self.tr("Solver"), self.backend)
        self.threads = QtWidgets.QSpinBox()
        self.threads.setRange(0, 64)
        self.threads.setSpecialValueText(self.tr("Automatic"))
        self.threads.setSuffix(self.tr(" threads"))
        self.threads.setToolTip(
            self.tr(
                "Maximum HiGHS solver threads. Automatic lets HiGHS choose. "
                "This setting applies only when HiGHS via highspy is selected."
            )
        )
        form.addRow(self.tr("Solver threads"), self.threads)
        self.backend.currentIndexChanged.connect(self._update_solver_widgets)
        self.worker_threads = QtWidgets.QSpinBox()
        self.worker_threads.setRange(1, 16)
        self.worker_threads.setSuffix(self.tr(" workers"))
        self.worker_threads.setToolTip(
            self.tr(
                "Run independent scenario and baseline evaluations concurrently "
                "when set above 1. This can increase peak memory use."
            )
        )
        form.addRow(self.tr("Parallel analysis tasks"), self.worker_threads)
        self.time_limit = QtWidgets.QSpinBox()
        self.time_limit.setRange(1, 3600)
        self.time_limit.setValue(600)
        self.time_limit.setToolTip(
            self.tr(
                "Budget for allocation optimization. Synchronous model setup "
                "cannot be interrupted and may exceed the budget; raster "
                "preparation and output/report writing add time beyond it."
            )
        )
        form.addRow(self.tr("Optimization time budget (seconds)"), self.time_limit)
        self.risk_bins = QtWidgets.QSpinBox()
        self.risk_bins.setRange(2, 1024)
        self.risk_bins.setToolTip(
            self.tr(
                "Number of quantile classes used for the optional loss-probability "
                "raster configured in ARR classification. "
                "Value-layer and cost class counts are set in each value layer's "
                "and intervention's editor and are not affected by this setting."
            )
        )
        form.addRow(self.tr("Loss-risk classes"), self.risk_bins)
        self.planning_unit_size = QtWidgets.QDoubleSpinBox()
        self.planning_unit_size.setDecimals(3)
        self.planning_unit_size.setRange(0, 40_000)
        self.planning_unit_size.setSpecialValueText(self.tr("Automatic"))
        self.planning_unit_size.setSuffix(self.tr(" km"))
        self.planning_unit_size.setToolTip(
            self.tr(
                "Approximate side length of a planning grid cell, rounded to "
                "whole raster pixels. Automatic targets about 500,000 cells. "
                "Larger cells can reduce run time but give less spatial detail "
                "to the optimizer. Output rasters keep their original resolution."
            )
        )
        form.addRow(self.tr("Planning unit size"), self.planning_unit_size)
        self.max_strata = QtWidgets.QSpinBox()
        self.max_strata.setRange(1, 2_147_483_647)
        self.max_strata.setGroupSeparatorShown(True)
        self.max_strata.setToolTip(
            self.tr(
                "Stop before model construction if the actual number of planning "
                "strata exceeds this limit. No layer is automatically coarsened. "
                "Raise the limit only if sufficient memory is available; it is "
                "not a guarantee that the model will fit in memory."
            )
        )
        form.addRow(self.tr("Maximum planning strata"), self.max_strata)
        layout.addWidget(advanced)

        self.compactness = QtWidgets.QCheckBox(
            self.tr("Prefer compact intervention areas")
        )
        self.compactness.setToolTip(
            self.tr(
                "Group interventions into fewer, larger patches where this costs "
                "little. Targets and budgets remain in force."
            )
        )
        form.addRow(self.compactness)

        compact_group = QgsCollapsibleGroupBox(self.tr("Advanced compactness settings"))
        compact_form = QtWidgets.QFormLayout(compact_group)
        compact_form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        self.compactness_mode = QtWidgets.QComboBox()
        self.compactness_mode.addItem(self.tr("Fast"), "fast")
        self.compactness_mode.addItem(self.tr("Balanced (recommended)"), "balanced")
        self.compactness_mode.addItem(self.tr("Thorough"), "thorough")
        self.compactness_mode.addItem(self.tr("Full"), "full")
        self.compactness_mode.setToolTip(
            self.tr(
                "Fast uses a greedy spatial allocation. Balanced refines a "
                "neighborhood around that allocation. Thorough searches a wider "
                "neighborhood. Full requests all eligible candidates and may be "
                "declined when the model exceeds its safety limit."
            )
        )
        compact_form.addRow(self.tr("Search effort"), self.compactness_mode)
        self.compactness_balance = QtWidgets.QComboBox()
        self.compactness_balance.addItem(self.tr("Automatic"), "auto")
        self.compactness_balance.addItem(self.tr("More efficient"), "efficient")
        self.compactness_balance.addItem(self.tr("More compact"), "compact")
        self.compactness_balance.setToolTip(
            self.tr(
                "Automatic finds a balance between compactness and cost or benefit. "
                "More efficient gives up less cost or benefit; More compact gives "
                "fewer, larger areas."
            )
        )
        compact_form.addRow(self.tr("Balance"), self.compactness_balance)
        self.compactness_max_loss = QtWidgets.QSpinBox()
        self.compactness_max_loss.setRange(0, 50)
        self.compactness_max_loss.setSingleStep(1)
        self.compactness_max_loss.setSuffix(" %")
        self.compactness_max_loss.setToolTip(
            self.tr(
                "Upper limit on how much worse cost or benefit may be than the best "
                "non-compact plan. The actual change is usually lower."
            )
        )
        compact_form.addRow(
            self.tr("Maximum cost or benefit given up"), self.compactness_max_loss
        )
        self.compactness_action_weights = QtWidgets.QTableWidget(0, 0)
        self.compactness_action_weights.setObjectName("compactnessActionWeights")
        self.compactness_action_weights.setToolTip(
            self.tr(
                "Symmetric pair weights from -1 to 1. A value of 1 cancels the shared "
                "edge penalty, 0 leaves it unchanged, and -1 adds the maximum penalty. "
                "Same-intervention compactness is always on."
            )
        )
        self.compactness_action_weights.setMaximumHeight(220)
        compact_form.addRow(
            self.tr("Intervention-pair affinity"),
            self.compactness_action_weights,
        )
        self.compactness_time_limit = QtWidgets.QSpinBox()
        self.compactness_time_limit.setRange(0, 3600)
        self.compactness_time_limit.setSpecialValueText(self.tr("Automatic"))
        self.compactness_time_limit.setSuffix(self.tr(" s"))
        self.compactness_time_limit.setToolTip(
            self.tr(
                "How long to spend making the plan compact. Automatic uses a share "
                "of the overall run time limit."
            )
        )
        compact_form.addRow(self.tr("Time limit"), self.compactness_time_limit)
        self.compactness_restore_defaults = QtWidgets.QPushButton(
            self.tr("Restore defaults")
        )
        self.compactness_restore_defaults.clicked.connect(
            self._restore_compactness_defaults
        )
        compact_form.addRow(self.compactness_restore_defaults)
        compact_group.setCollapsed(True)
        layout.addWidget(compact_group)
        self.compactness_group = compact_group
        self.compactness.toggled.connect(self._update_compactness_widgets)

        self.validation = QtWidgets.QLabel()
        self.validation.setWordWrap(True)
        layout.addWidget(self.validation)
        for widget in (
            self.objective,
            self.budget,
            self.combination,
            self.tolerance,
            self.backend,
            self.threads,
            self.worker_threads,
            self.time_limit,
            self.risk_bins,
            self.planning_unit_size,
            self.max_strata,
            self.compactness,
            self.compactness_mode,
            self.compactness_balance,
            self.compactness_max_loss,
            self.compactness_time_limit,
        ):
            if isinstance(widget, (QtWidgets.QDoubleSpinBox, QtWidgets.QSpinBox)):
                widget.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Fixed,
                    widget.sizePolicy().verticalPolicy(),
                )
                signal = widget.valueChanged
            elif isinstance(widget, QtWidgets.QComboBox):
                signal = widget.currentIndexChanged
            elif isinstance(widget, QtWidgets.QCheckBox):
                signal = widget.toggled
            else:
                signal = widget.textChanged
            signal.connect(self.changed.emit)
        self.restore(
            {
                "interventions": _DEFAULT_INTERVENTIONS,
                "goals": [],
                "value_layers": [],
                "exclusions": {},
                "regions": {},
                "optimization_settings": {},
            }
        )

    @staticmethod
    def default_interventions():
        return copy.deepcopy(_DEFAULT_INTERVENTIONS)

    def set_scope_choices(
        self,
        land_types=None,
        land_cover_bands=None,
        selected=None,
        selected_legend=None,
    ):
        self._land_types = {
            int(code): str(label) for code, label in (land_types or {}).items()
        }
        self._land_cover_bands = dict(land_cover_bands or {})
        self._land_cover_classes = {}
        self._land_cover_colors = {}
        self._scope_cover_legend = {
            int(code): str(label) for code, label in (selected_legend or {}).items()
        }
        self.scope_land_cover_combo.blockSignals(True)
        self.scope_land_cover_combo.clear()
        self.scope_land_cover_combo.addItem(self.tr("Not selected"), None)
        for band_id, band in self._land_cover_bands.items():
            self.scope_land_cover_combo.addItem(band.get_name_info(), band_id)
            metadata = getattr(getattr(band, "band_info", None), "metadata", {}) or {}
            nesting = metadata.get("nesting")
            if nesting:
                from te_schemas.land_cover import LCLegendNesting

                legend = LCLegendNesting.Schema().loads(nesting)
                items = [
                    item
                    for item in legend.child.get_ramp_items()
                    if item["value"] != legend.child.nodata.code
                ]
                self._land_cover_classes[band_id] = {
                    int(item["value"]): item["label"] for item in items
                }
                self._land_cover_colors[band_id] = {
                    int(item["value"]): item["color"]
                    for item in items
                    if item.get("color")
                }
        self.scope_land_cover_combo.setCurrentIndex(
            max(0, self.scope_land_cover_combo.findData(selected))
        )
        if selected and self.scope_land_cover_combo.findData(selected) < 0:
            self.scope_land_cover_combo.addItem(
                self.tr("Unavailable: %s") % selected, selected
            )
            self.scope_land_cover_combo.setCurrentIndex(
                self.scope_land_cover_combo.count() - 1
            )
            if self._scope_cover_legend:
                self._land_cover_classes[selected] = dict(self._scope_cover_legend)
        self.scope_land_cover_combo.blockSignals(False)
        self.scope_land_cover_combo.setEnabled(bool(self._land_cover_bands))
        self._scope_land_cover_changed()

    def set_jurisdiction_loader(self, loader):
        self._jurisdiction_loader = loader

    def set_land_types(self, land_types):
        self._land_types = {
            int(code): str(label) for code, label in (land_types or {}).items()
        }
        self._render_tables()

    def _scope_land_cover_changed(self, *_args):
        self._scope_cover_key = self.scope_land_cover_combo.currentData()
        if self._scope_cover_key in self._land_cover_classes:
            self._scope_cover_legend = self._land_cover_classes[self._scope_cover_key]
        elif self._scope_cover_key is None:
            self._scope_cover_legend = {}
        self._render_tables()

    def _scope_land_cover_chosen(self, *_args):
        """Move land-cover filters to the layer the user just chose."""
        from .ldn_planning_assets import move_land_cover_scopes

        new_key = self._scope_cover_key
        legend = self._land_cover_classes.get(new_key)
        self._scope_cover_record = None
        if not new_key or legend is None:
            self.changed.emit()
            return
        records = [*self._intervention_rows, *self._goal_rows, self._exclusions]
        stale = {
            record.get("land_cover_layer_id")
            for record in records
            if record
            and record.get("land_cover_classes")
            and record.get("land_cover_layer_id") not in (None, new_key)
        }
        if not stale:
            self.changed.emit()
            return
        count = sum(
            1 for record in records if record.get("land_cover_layer_id") in stale
        )
        if (
            QtWidgets.QMessageBox.question(
                self,
                self.tr("Land cover for targeting"),
                self.tr(
                    "%d interventions, targets or exclusions filter land-cover "
                    "classes of another layer. Move their filters to the selected "
                    "layer? Classes missing from its legend are removed."
                )
                % count,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            self.changed.emit()
            return
        dropped = []
        for old_key in stale:
            dropped += move_land_cover_scopes(records, old_key, new_key, legend)
        self._render_tables()
        self.changed.emit()
        if dropped:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Land cover for targeting"),
                self.tr("Classes missing from the selected layer were removed:\n%s")
                % "\n".join(
                    f"{name}: {', '.join(map(str, codes))}" for name, codes in dropped
                ),
            )

    @staticmethod
    def _record_scope(record):
        return {
            key: copy.deepcopy(record.get(key))
            for key in (
                "region_ids",
                "land_types",
                "land_cover_classes",
                "land_cover_layer_id",
            )
        }

    def _scope_summary(self, scope, regions=None, compact=True):
        regions = self._regions if regions is None else regions
        selected_regions = scope.get("region_ids") or []
        region_names = [
            regions.get(region_id, {}).get("name", region_id)
            for region_id in selected_regions
        ]
        land_types = [
            self._land_types.get(int(code), str(code))
            for code in (scope.get("land_types") or [])
        ]
        land_cover = self._land_cover_classes.get(self._scope_cover_key, {})
        land_cover_names = [
            land_cover.get(int(code), str(code))
            for code in (scope.get("land_cover_classes") or [])
        ]
        parts = []
        for labels in (region_names, land_types, land_cover_names):
            if labels:
                if compact and len(labels) > 2:
                    parts.append(
                        self.tr("%s (+%d more)")
                        % (", ".join(labels[:2]), len(labels) - 2)
                    )
                else:
                    parts.append(", ".join(labels))
        return " · ".join(parts) if parts else self.tr("Whole area")

    def _arr_options(self):
        return [(self.tr("Avoid"), 1), (self.tr("Reduce"), 2), (self.tr("Reverse"), 3)]

    def _direction_options(self):
        return [
            (self.tr("At least"), "at_least"),
            (self.tr("At most"), "at_most"),
            (self.tr("Maximize"), "maximize"),
            (self.tr("Minimize"), "minimize"),
        ]

    def _value_layer(self, layer_id):
        return next(
            (layer for layer in self._value_layers if layer["id"] == layer_id), None
        )

    def _measure_options(self):
        options = [(self.tr("Treated area"), "area")] + [
            (self.tr("Value: %s") % layer["name"], "value:" + layer["id"])
            for layer in self._value_layers
        ]

        response_options = {}
        for intervention in self._intervention_rows:
            for outcome_id, response in (
                intervention.get("outcome_responses") or {}
            ).items():
                if (
                    isinstance(response, dict)
                    and response.get("unit")
                    and response.get("period")
                ):
                    response_options.setdefault(
                        outcome_id,
                        (str(response["unit"]), str(response["period"])),
                    )
        options.extend(
            (
                self.tr("Outcome: %s (%s, %s)")
                % (outcome_id.replace("_", " ").title(), unit, period),
                "outcome:" + outcome_id,
            )
            for outcome_id, (unit, period) in sorted(response_options.items())
        )
        return options

    def _unit_options(self, value_layer_id=None, outcome_id=None):
        if outcome_id:
            response = next(
                (
                    (row.get("outcome_responses") or {}).get(outcome_id)
                    for row in self._intervention_rows
                    if outcome_id in (row.get("outcome_responses") or {})
                ),
                {},
            )
            unit = response.get("unit") or self.tr("outcome units")
            return [
                (str(unit), "outcome"),
                (self.tr("% of eligible outcome potential"), "percent_outcome"),
            ]
        if value_layer_id:
            layer = self._value_layer(value_layer_id) or {}
            return [
                (layer.get("unit") or self.tr("value units"), "value"),
                (self.tr("% of eligible value"), "percent_value"),
            ]
        return [
            ("ha", "ha"),
            ("km²", "km2"),
            (self.tr("% of eligible area"), "percent_eligible"),
            (self.tr("% of selected area"), "percent_region"),
            (self.tr("Custom"), "custom"),
        ]

    def _goal_detail(self, record, show_weight):
        directions = {value: label for label, value in self._direction_options()}
        counting = {value: label for label, value in self._counting_options()}
        layer_id = record.get("value_layer_id")
        layer = self._value_layer(layer_id) if layer_id else None
        outcome_id = record.get("outcome_id")
        measure = (
            (layer or {}).get("name", self.tr("Unavailable: %s") % layer_id)
            if layer_id
            else outcome_id.replace("_", " ").title()
            if outcome_id
            else self.tr("area")
        )
        direction = record["direction"]
        if direction in _OBJECTIVE_DIRECTIONS:
            detail = f"{directions[direction]} {measure}"
            if show_weight:
                detail = self.tr("Weight %g · %s") % (
                    float(record.get("weight", 1)),
                    detail,
                )
        else:
            units = {
                value: label
                for label, value in self._unit_options(layer_id, outcome_id)
            }
            detail = "{} {:g} {}".format(
                directions.get(direction, direction),
                float(record.get("amount") or 0),
                units.get(record["unit"], record["unit"]),
            )
            if layer_id or outcome_id:
                detail += " " + self.tr("of %s") % measure
        return detail + " · " + counting.get(record["counting"], record["counting"])

    def _objective_goal_count(self):
        return len(self._rows("objective"))

    def _update_objective_widgets(self, *_args):
        objective = self.objective.currentData()
        uses_budget = objective in ("max_benefit", "best_progress")
        self.budget.setVisible(uses_budget)
        self.budget_label.setVisible(uses_budget)
        several = self._objective_goal_count() > 1
        self.combination.setVisible(several)
        self.combination_label.setVisible(several)
        ordered = several and self.combination.currentData() == "ordered"
        self.tolerance.setVisible(ordered)
        self.tolerance_label.setVisible(ordered)
        hint = ""
        if objective == "max_benefit" and not self._objective_goal_count():
            hint = self.tr(
                "Add an objective that maximizes or minimizes something, such as "
                "'Maximize soil organic carbon'."
            )
        elif (
            objective == "max_benefit"
            and self.budget.value() <= 0
            and not any(
                record.get("direction") == "at_most" for record in self._goal_rows
            )
        ):
            hint = self.tr(
                "With no budget and no 'at most' target, the plan treats every "
                "eligible pixel that adds to a maximized value. Set a budget or an "
                "'at most' target, such as at most 30 % of eligible area, to limit it."
            )
        self.objective_hint.setText(hint)
        self.objective_hint.setVisible(bool(hint))

    def _counting_options(self):
        return [
            (self.tr("Treated area"), "treated_area"),
            (self.tr("Effective area"), "effective_area"),
            (self.tr("Net improvement vs BAU"), "net_bau"),
        ]

    def _counting_tooltips(self):
        return {
            "treated_area": self.tr(
                "Counts every allocated hectare in full, whether or not the "
                "intervention fully succeeds."
            ),
            "effective_area": self.tr(
                "Counts each allocated hectare multiplied by the intervention's "
                "effectiveness. For example, 100 ha at 60% effectiveness counts "
                "as 60 ha."
            ),
            "net_bau": self.tr(
                "Counts only the improvement over business as usual. Reverse on "
                "degraded land counts like effective area. Avoid and Reduce count "
                "effective area times the BAU loss-risk probability, because land "
                "that would not have degraded gains nothing. Needs a loss-risk "
                "probability raster selected in ARR classification."
            ),
        }

    def _add_plan_section(self, layout, kind, title, description, add_text):
        group = QtWidgets.QGroupBox(title)
        section = QtWidgets.QVBoxLayout(group)
        note = QtWidgets.QLabel(description)
        note.setWordWrap(True)
        section.addWidget(note)
        table = self._summary_table(kind)
        section.addWidget(table)
        add = QtWidgets.QPushButton(add_text)
        add.setIcon(FileUtils.get_icon("symbologyAdd.svg"))
        add.setObjectName(f"add{kind.title()}Button")
        add.clicked.connect(lambda: self._edit_row(kind))
        section.addWidget(add)
        layout.addWidget(group)
        return table, section

    def _summary_table(self, kind):
        table = QtWidgets.QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(
            [self.tr("Summary"), self.tr("Applies to"), self.tr("Actions")]
        )
        table.verticalHeader().hide()
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        table.setWordWrap(False)
        table.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        header = table.horizontalHeader()
        header.setMinimumSectionSize(40)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Fixed)
        table.setMinimumWidth(0)
        table.cellDoubleClicked.connect(
            lambda row, _column: self._activate_row(kind, row)
        )
        return table

    def _rows(self, kind):
        if kind == "intervention":
            return self._intervention_rows
        return [
            record
            for record in self._goal_rows
            if (record.get("direction") in _OBJECTIVE_DIRECTIONS)
            == (kind == "objective")
        ]

    def _activate_row(self, kind, row):
        table = {
            "intervention": self.interventions,
            "target": self.targets,
            "objective": self.objectives,
        }[kind]
        identifier = table.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)
        self._edit_row(kind, identifier)

    def _tool_button(self, icon, text, slot, object_name):
        button = QtWidgets.QToolButton()
        button.setIcon(FileUtils.get_icon(icon))
        button.setToolTip(text)
        button.setAccessibleName(text)
        button.setObjectName(object_name)
        button.clicked.connect(slot)
        return button

    def _render_tables(self):
        self.clear_preview_state()
        self._preview_buttons = []
        for kind, table in (
            ("intervention", self.interventions),
            ("target", self.targets),
            ("objective", self.objectives),
        ):
            records = self._rows(kind)
            is_intervention = kind == "intervention"
            multiple_objectives = kind == "objective" and len(records) > 1
            ordered = (
                multiple_objectives and self.combination.currentData() == "ordered"
            )
            show_weight = multiple_objectives and not ordered
            table.clearSpans()
            table.setRowCount(0)
            table.setRowCount(len(records) + int(is_intervention))
            for row, record in enumerate(records):
                identifier = record["id"]
                if is_intervention:
                    names = {value: label for label, value in self._arr_options()}
                    detail = ", ".join(
                        names.get(value, str(value)) for value in record["arr_classes"]
                    )
                else:
                    detail = self._goal_detail(record, show_weight)
                name = (
                    "{}. {}".format(row + 1, record["name"])
                    if ordered
                    else record["name"]
                )
                summary = QtWidgets.QTableWidgetItem(name + "\n" + detail)
                summary.setData(QtCore.Qt.ItemDataRole.UserRole, identifier)
                tooltip = summary.text()
                if not is_intervention:
                    intervention_names = {
                        item["id"]: item["name"] for item in self._intervention_rows
                    }
                    tooltip += "\n" + self.tr("Interventions: %s") % ", ".join(
                        intervention_names.get(value, value)
                        for value in record["intervention_ids"]
                    )
                summary.setToolTip(tooltip)
                table.setItem(row, 0, summary)
                scope = QtWidgets.QTableWidgetItem(self._scope_summary(record))
                scope.setToolTip(self._scope_summary(record, compact=False))
                table.setItem(row, 1, scope)
                actions = QtWidgets.QWidget()
                action_layout = QtWidgets.QHBoxLayout(actions)
                action_layout.setContentsMargins(2, 0, 2, 0)
                action_layout.setSpacing(2)
                preview = self._tool_button(
                    "map-marker.svg",
                    self.tr("Show on map: %s") % record["name"],
                    lambda checked, k=kind, i=identifier: self._preview_row(
                        k, i, checked
                    ),
                    "scopePreviewButton",
                )
                preview.setCheckable(True)
                preview.setProperty("record_id", identifier)
                preview.setProperty("row_kind", kind)
                self._preview_buttons.append(preview)
                action_layout.addWidget(preview)
                if ordered:
                    for icon, step, text in (
                        ("mActionArrowUp.svg", -1, self.tr("Move up: %s")),
                        ("mActionArrowDown.svg", 1, self.tr("Move down: %s")),
                    ):
                        move = QtWidgets.QToolButton()
                        move.setAutoRaise(True)
                        move.setIcon(QgsApplication.getThemeIcon(icon))
                        move.setToolTip(text % record["name"])
                        move.setAccessibleName(text % record["name"])
                        move.setObjectName(
                            "moveUpButton" if step < 0 else "moveDownButton"
                        )
                        move.setEnabled(0 <= row + step < len(records))
                        move.clicked.connect(
                            lambda _checked=False, i=identifier, d=step: (
                                self._move_objective(i, d)
                            )
                        )
                        action_layout.addWidget(move)
                action_layout.addWidget(
                    self._tool_button(
                        "mActionToggleEditing.svg",
                        self.tr("Edit: %s") % record["name"],
                        lambda _checked=False, k=kind, i=identifier: self._edit_row(
                            k, i
                        ),
                        "editRowButton",
                    )
                )
                action_layout.addWidget(
                    self._tool_button(
                        "mActionDeleteSelected.svg",
                        self.tr("Delete: %s") % record["name"],
                        lambda _checked=False, k=kind, i=identifier: self._delete_row(
                            k, i
                        ),
                        "deleteRowButton",
                    )
                )
                table.setCellWidget(row, 2, actions)
                table.setColumnWidth(2, actions.sizeHint().width())
                table.setRowHeight(
                    row,
                    max(
                        actions.sizeHint().height() + 4,
                        table.fontMetrics().lineSpacing() * 2 + 10,
                    ),
                )
            if not is_intervention:
                table.setVisible(bool(records))
                if records:
                    table.setFixedHeight(
                        table.horizontalHeader().sizeHint().height()
                        + sum(
                            table.rowHeight(row) for row in range(min(len(records), 4))
                        )
                        + 2 * table.frameWidth()
                    )
                continue
            row = len(records)
            placeholder = QtWidgets.QTableWidgetItem()
            table.setItem(row, 0, placeholder)
            table.setSpan(row, 0, 1, 3)
            add = QtWidgets.QPushButton(self.tr("Add intervention..."))
            add.setIcon(FileUtils.get_icon("symbologyAdd.svg"))
            add.setObjectName("addRowButton")
            add.clicked.connect(self._add_intervention)
            table.setCellWidget(row, 0, add)
            table.setRowHeight(row, add.sizeHint().height() + 4)
        self._render_value_layers()
        self._render_exclusions()
        self._render_action_pair_weights()
        self._update_objective_widgets()

    def _action_pair_weights(self):
        action_ids = [
            item.data(QtCore.Qt.ItemDataRole.UserRole)
            for item in (
                self.compactness_action_weights.verticalHeaderItem(row)
                for row in range(self.compactness_action_weights.rowCount())
            )
        ]
        weights = {}
        for row, action_a in enumerate(action_ids):
            weights[action_a] = {}
            for column, action_b in enumerate(action_ids):
                editor = self.compactness_action_weights.cellWidget(row, column)
                weights[action_a][action_b] = (
                    editor.value()
                    if isinstance(editor, QtWidgets.QDoubleSpinBox)
                    else 1.0
                )
        return weights

    def _render_action_pair_weights(self):
        table = self.compactness_action_weights
        current = {}
        for row in range(table.rowCount()):
            action_a = table.verticalHeaderItem(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            current[action_a] = {}
            for column in range(table.columnCount()):
                action_b = table.horizontalHeaderItem(column).data(
                    QtCore.Qt.ItemDataRole.UserRole
                )
                editor = table.cellWidget(row, column)
                current[action_a][action_b] = (
                    editor.value()
                    if isinstance(editor, QtWidgets.QDoubleSpinBox)
                    else 1.0
                )

        configured = self._settings.get("compactness_action_weights") or {}
        action_ids = [item["id"] for item in self._intervention_rows]
        table.clear()
        table.setRowCount(len(action_ids))
        table.setColumnCount(len(action_ids))
        for index, action_id in enumerate(action_ids):
            name = next(
                item["name"]
                for item in self._intervention_rows
                if item["id"] == action_id
            )
            vertical = QtWidgets.QTableWidgetItem(name)
            vertical.setData(QtCore.Qt.ItemDataRole.UserRole, action_id)
            horizontal = QtWidgets.QTableWidgetItem(name)
            horizontal.setData(QtCore.Qt.ItemDataRole.UserRole, action_id)
            table.setVerticalHeaderItem(index, vertical)
            table.setHorizontalHeaderItem(index, horizontal)

        for row, action_a in enumerate(action_ids):
            for column in range(row, len(action_ids)):
                action_b = action_ids[column]
                default = 1.0 if action_a == action_b else 0.0
                value = current.get(action_a, {}).get(
                    action_b,
                    configured.get(action_a, {}).get(action_b, default),
                )
                if row == column:
                    item = QtWidgets.QTableWidgetItem("1.00")
                    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                    table.setItem(row, column, item)
                    continue
                editor = QtWidgets.QDoubleSpinBox()
                editor.setRange(-1.0, 1.0)
                editor.setSingleStep(0.1)
                editor.setDecimals(2)
                editor.setValue(float(value))
                table.setCellWidget(row, column, editor)
                reverse = QtWidgets.QDoubleSpinBox()
                reverse.setRange(-1.0, 1.0)
                reverse.setSingleStep(0.1)
                reverse.setDecimals(2)
                reverse.setValue(float(value))
                table.setCellWidget(column, row, reverse)

                def sync_pair(value, reverse_editor=reverse):
                    reverse_editor.blockSignals(True)
                    reverse_editor.setValue(value)
                    reverse_editor.blockSignals(False)
                    self.changed.emit()

                editor.valueChanged.connect(sync_pair)
                reverse.valueChanged.connect(
                    lambda value, reverse_editor=editor: sync_pair(
                        value, reverse_editor
                    )
                )

        table.resizeColumnsToContents()

    def _render_value_layers(self):
        kinds = {
            "density_per_ha": self.tr("Amount per hectare"),
            "score": self.tr("Score per hectare"),
            "categorical": self.tr("Values by category"),
        }
        table = self.value_layer_table
        table.clearSpans()
        table.setRowCount(0)
        table.setRowCount(len(self._value_layers) + 1)
        for row, layer in enumerate(self._value_layers):
            name = QtWidgets.QTableWidgetItem(layer["name"])
            name.setData(QtCore.Qt.ItemDataRole.UserRole, layer["id"])
            name.setToolTip(layer.get("path") or "")
            table.setItem(row, 0, name)
            detail = kinds.get(layer.get("kind"), layer.get("kind", ""))
            if layer.get("unit"):
                detail += " · " + self.tr("totals in %s") % layer["unit"]
            detail += " · " + self.tr("up to %d classes") % layer.get("bins", 32)
            table.setItem(row, 1, QtWidgets.QTableWidgetItem(detail))
            actions = QtWidgets.QWidget()
            action_layout = QtWidgets.QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 0, 2, 0)
            action_layout.setSpacing(2)
            for icon, text, slot, object_name in (
                (
                    "mActionAddRasterLayer.svg",
                    self.tr("Add to map: %s"),
                    self._show_value_layer,
                    "showValueLayerButton",
                ),
                (
                    "mActionToggleEditing.svg",
                    self.tr("Edit: %s"),
                    self._edit_value_layer,
                    "editValueLayerButton",
                ),
                (
                    "mActionDeleteSelected.svg",
                    self.tr("Delete: %s"),
                    self._delete_value_layer,
                    "deleteValueLayerButton",
                ),
            ):
                action_layout.addWidget(
                    self._tool_button(
                        icon,
                        text % layer["name"],
                        lambda _checked=False, f=slot, i=layer["id"]: f(i),
                        object_name,
                    )
                )
            table.setCellWidget(row, 2, actions)
            table.setColumnWidth(2, actions.sizeHint().width())
        row = len(self._value_layers)
        table.setItem(row, 0, QtWidgets.QTableWidgetItem())
        table.setSpan(row, 0, 1, 3)
        add = QtWidgets.QPushButton(self.tr("Add value layer..."))
        add.setIcon(FileUtils.get_icon("symbologyAdd.svg"))
        add.setObjectName("addValueLayerButton")
        add.clicked.connect(lambda _checked=False: self._edit_value_layer())
        table.setCellWidget(row, 0, add)
        table.setRowHeight(row, add.sizeHint().height() + 4)

    def _render_exclusions(self):
        exclusions = self._exclusions or {}
        if exclusions.get("region_ids") or exclusions.get("land_cover_classes"):
            self.exclusion_summary.setText(
                self.tr("Excluded: %s") % self._scope_summary(exclusions)
            )
            self.exclusion_summary.setToolTip(
                self._scope_summary(exclusions, compact=False)
            )
        else:
            self.exclusion_summary.setText(
                self.tr("No exclusions. Interventions may be placed anywhere eligible.")
            )
            self.exclusion_summary.setToolTip("")

    def _move_objective(self, identifier, step):
        rows = self._goal_rows
        # Swap only objective slots so targets keep their positions in the saved plan.
        positions = [
            i
            for i, item in enumerate(rows)
            if item["direction"] in _OBJECTIVE_DIRECTIONS
        ]
        index = next(
            i
            for i, position in enumerate(positions)
            if rows[position]["id"] == identifier
        )
        target = index + step
        if not 0 <= target < len(positions):
            return
        index, target = positions[index], positions[target]
        rows[index], rows[target] = rows[target], rows[index]
        self._render_tables()
        self.changed.emit()

    def _edit_value_layer(self, identifier=None):
        from . import ldn_planning_assets as assets

        existing = self._value_layer(identifier) if identifier else None
        band = None
        if existing is not None:
            job = assets.find_value_layer_job(existing)
            if job is None:
                if (
                    QtWidgets.QMessageBox.question(
                        self,
                        self.tr("Value layer"),
                        self.tr(
                            "The dataset used by '%s' is not available. Choose a "
                            "replacement dataset? Targets and objectives that use "
                            "this value layer stay linked to it."
                        )
                        % existing["name"],
                    )
                    != QtWidgets.QMessageBox.StandardButton.Yes
                ):
                    return
                source = assets.choose_value_source(self)
                if source is None:
                    return
                job, band = source
                existing = copy.deepcopy(existing)
                existing["path"] = None
                if band is not None:
                    existing["band_index"] = band.band_index
        else:
            source = assets.choose_value_source(self)
            if source is None:
                return
            job, band = source
        dialog = assets.DlgValueLayer(job, self, layer=existing, source_band=band)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted or not dialog.layer:
            return
        if existing is None:
            self._value_layers.append(dialog.layer)
        else:
            index = next(
                i
                for i, layer in enumerate(self._value_layers)
                if layer["id"] == existing["id"]
            )
            self._value_layers[index] = dialog.layer
        self._render_tables()
        self.changed.emit()

    def _show_value_layer(self, identifier):
        from . import ldn_planning_assets as assets

        layer = self._value_layer(identifier)
        if layer is not None:
            assets.add_value_layer_to_map(layer, self)

    def _delete_value_layer(self, identifier):
        layer = self._value_layer(identifier)
        if layer is None:
            return
        used_by = [
            goal["name"]
            for goal in self._goal_rows
            if goal.get("value_layer_id") == identifier
        ]
        if used_by:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Value layer in use"),
                self.tr(
                    "Update these targets and objectives before deleting this value "
                    "layer: %s"
                )
                % ", ".join(used_by),
            )
            return
        if (
            QtWidgets.QMessageBox.question(
                self,
                self.tr("Delete value layer"),
                self.tr('Delete "%s"?') % layer["name"],
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        self._value_layers.remove(layer)
        self._render_tables()
        self.changed.emit()

    def _edit_exclusions(self):
        dialog = ScopeDialog(
            self,
            self._regions,
            {},
            self._land_cover_classes.get(self._scope_cover_key, {}),
            self._exclusions,
            self._capture_polygon,
            self._jurisdiction_loader,
            land_cover_colors=self._land_cover_colors.get(self._scope_cover_key, {}),
            title=self.tr("Exclusions"),
            note=self.tr(
                "No intervention is placed in the selected areas or on the selected "
                "land-cover classes, whatever the targets and objectives say. Targets in '% of "
                "eligible area' leave excluded land out; targets in '% of selected "
                "area' still count it."
            ),
            show_land_types=False,
        )

        def apply_exclusions():
            scope = dialog.scope()
            self._exclusions = {
                "region_ids": scope["region_ids"],
                "land_cover_classes": scope["land_cover_classes"],
                "land_cover_layer_id": (
                    self._scope_cover_key if scope["land_cover_classes"] else None
                ),
            }
            self._regions = dialog.regions()
            self._render_tables()
            self.changed.emit()

        dialog.accepted.connect(apply_exclusions)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def _preview_row(self, kind, identifier, checked):
        for other in self._preview_buttons:
            if (
                other.property("record_id") != identifier
                or other.property("row_kind") != kind
            ):
                other.setChecked(False)
        records = self._rows(kind)
        row = next(
            index for index, record in enumerate(records) if record["id"] == identifier
        )
        record = records[row]
        self.preview_requested.emit(
            {
                "scope": self._record_scope(record),
                "row_kind": kind,
                "row": row,
                "arr_classes": record["arr_classes"]
                if kind == "intervention"
                else None,
                "checked": checked,
            }
        )

    def clear_preview_state(self):
        for button in self._preview_buttons:
            button.setChecked(False)

    def _edit_row(self, kind, identifier=None):
        records = self._intervention_rows if kind == "intervention" else self._goal_rows
        if identifier is None:
            record = {
                "id": ("custom-" if kind == "intervention" else "goal-")
                + uuid.uuid4().hex[:12],
                "name": {
                    "intervention": self.tr("New intervention"),
                    "target": self.tr("New target"),
                    "objective": self.tr("New objective"),
                }[kind],
                **self._record_scope({}),
            }
            if kind == "intervention":
                record.update(
                    arr_classes=[3], effectiveness=1.0, relative_cost_per_km2=1.0
                )
            else:
                default = next(
                    (
                        item["id"]
                        for item in self._intervention_rows
                        if item["id"] == "reverse"
                    ),
                    None,
                )
                record.update(
                    intervention_ids=[default] if default else [],
                    value_layer_id=None,
                    direction="maximize" if kind == "objective" else "at_least",
                    amount=0,
                    unit="km2",
                    weight=1.0,
                    counting="treated_area",
                )
        else:
            record = next(item for item in records if item["id"] == identifier)
        dialog = PlanRowDialog(self, kind, record, is_new=identifier is None)

        def apply_row():
            updated = dialog.record()
            if identifier is None:
                records.append(updated)
            else:
                index = next(
                    i for i, item in enumerate(records) if item["id"] == identifier
                )
                records[index] = updated
            self._regions = copy.deepcopy(dialog._regions)
            self._render_tables()
            self.changed.emit()

        dialog.accepted.connect(apply_row)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def _add_intervention(self):
        self._edit_row("intervention")

    def _delete_row(self, kind, identifier):
        records = self._intervention_rows if kind == "intervention" else self._goal_rows
        record = next(item for item in records if item["id"] == identifier)
        if kind == "intervention":
            used_by = [
                goal["name"]
                for goal in self._goal_rows
                if identifier in goal["intervention_ids"]
            ]
            if used_by:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Intervention in use"),
                    self.tr(
                        "Update these targets and objectives before deleting this "
                        "intervention: %s"
                    )
                    % ", ".join(used_by),
                )
                return
        if (
            QtWidgets.QMessageBox.question(
                self,
                self.tr("Delete row"),
                self.tr('Delete "%s"?') % record["name"],
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        records.remove(record)
        self._render_tables()
        self.changed.emit()

    def _browse_raster(self, line_edit, parent=None):
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            parent or self,
            self.tr("Select raster"),
            "",
            self.tr("Raster files (*.tif *.tiff)"),
        )
        if path:
            line_edit.setText(path)

    def _add_regions(self, regions):
        self._regions.update(regions)
        self._render_tables()
        self.changed.emit()

    def _capture_polygon(self, dialog, finished):
        from .planning_regions import capture_polygon, geometry_to_region

        def add_region(geometry, crs):
            title = self.tr("Name drawn area")
            while True:
                name, accepted = QtWidgets.QInputDialog.getText(
                    dialog, title, self.tr("Area name")
                )
                if not accepted:
                    return
                name = name.strip()
                if name:
                    break
                QtWidgets.QMessageBox.warning(
                    dialog, title, self.tr("Enter a name for the drawn area.")
                )
            try:
                region_id, region = geometry_to_region(geometry, crs, name)
            except ValueError as exc:
                QtWidgets.QMessageBox.warning(
                    dialog, self.tr("Planning region"), str(exc)
                )
                return
            finished(region_id, region)

        capture_polygon(dialog, add_region)

    def restore(self, setup):
        self._regions = copy.deepcopy(setup.get("regions") or {})
        settings = setup.get("optimization_settings") or {}
        # Plans saved before cost rasters moved to interventions applied one
        # shared raster to every intervention; keep that meaning.
        legacy_cost_path = settings.get("cost_raster_path")
        self._intervention_rows = [
            {
                **self._record_scope(row),
                "arr_classes": [],
                "effectiveness": 1.0,
                "relative_cost_per_km2": 1.0,
                **copy.deepcopy(row),
            }
            for row in setup.get("interventions", _DEFAULT_INTERVENTIONS)
        ]
        if legacy_cost_path:
            legacy_classes = int(settings.get("cost_risk_bins") or 32)
            for row in self._intervention_rows:
                if not row.get("cost_raster_path"):
                    row["cost_raster_path"] = legacy_cost_path
                    row["cost_classes"] = legacy_classes
        self._goal_rows = [
            {
                **self._record_scope(row),
                "id": "goal-"
                + uuid.uuid5(uuid.NAMESPACE_URL, f"{index}:{row['name']}").hex[:10],
                "direction": "at_least",
                "amount": 0,
                "unit": "km2",
                "value_layer_id": None,
                "outcome_id": None,
                "weight": 1.0,
                "counting": "treated_area",
                "intervention_ids": [],
                **copy.deepcopy(row),
            }
            for index, row in enumerate(setup.get("goals") or [])
        ]
        self._value_layers = copy.deepcopy(setup.get("value_layers") or [])
        self._exclusions = copy.deepcopy(setup.get("exclusions") or {})
        scope_cover = setup.get("scope_land_cover")
        self._scope_cover_record = copy.deepcopy(scope_cover)
        selected_cover = (
            f"{scope_cover['job_id']}:{scope_cover.get('band_index', 1)}"
            if scope_cover
            else None
        )
        self.scope_land_cover_combo.setCurrentIndex(
            max(0, self.scope_land_cover_combo.findData(selected_cover))
        )
        self.objective.setCurrentIndex(
            max(0, self.objective.findData(settings.get("objective", "min_cost")))
        )
        self.budget.setValue(float(settings.get("budget") or 0))
        self.combination.setCurrentIndex(
            max(
                0,
                self.combination.findData(
                    settings.get("objective_combination", "weighted")
                ),
            )
        )
        self.tolerance.setValue(
            100.0 * float(settings.get("objective_tolerance", 0.001))
        )
        self.risk_bins.setValue(
            int(settings.get("risk_bins", settings.get("cost_risk_bins", 32)))
        )
        self.planning_unit_size.setValue(
            float(settings.get("planning_unit_size_km") or 0)
        )
        self.max_strata.setValue(int(settings.get("max_strata", 2_000_000)))
        self.backend.setCurrentIndex(
            max(0, self.backend.findData(settings.get("solver_backend", "scipy")))
        )
        self.threads.setValue(int(settings.get("threads", 0)))
        self.worker_threads.setValue(int(settings.get("worker_threads", 1)))
        self._update_solver_widgets()
        self.time_limit.setValue(int(settings.get("max_run_seconds", 600)))
        # Keep settings that have no widget (e.g. candidate limit) when saving.
        self._settings = copy.deepcopy(settings)
        for key in (
            "value_bins",
            "cost_risk_bins",
            "cost_raster_path",
            "compactness_weight",
            "compactness_slack_percent",
            "compactness_mip_gap",
            "compactness_adjacency",
        ):
            self._settings.pop(key, None)
        self.compactness_action_weights.clear()
        self.compactness_action_weights.setRowCount(0)
        self.compactness_action_weights.setColumnCount(0)
        self.compactness.setChecked(settings.get("compactness", True) is True)
        self.compactness_mode.setCurrentIndex(
            max(
                0,
                self.compactness_mode.findData(
                    settings.get("compactness_mode", "balanced")
                ),
            )
        )
        self.compactness_balance.setCurrentIndex(
            max(
                0,
                self.compactness_balance.findData(
                    settings.get("compactness_balance", "auto")
                ),
            )
        )
        self.compactness_max_loss.setValue(
            int(settings.get("compactness_max_loss_percent", 10))
        )
        self.compactness_time_limit.setValue(
            int(settings.get("compactness_time_limit_seconds") or 0)
        )
        self._update_compactness_widgets()
        self._render_tables()

    def _validate_record(self, kind, record, regions=None):
        self._validate_scope_cover(record)
        self._validate_scope_values(record, regions)
        if not record["name"].strip():
            raise ValueError(self.tr("Enter a name."))
        if kind == "intervention":
            if not record["id"] or any(
                item["id"] != record["id"]
                and item["name"].strip().casefold() == record["name"].strip().casefold()
                for item in self._intervention_rows
            ):
                raise ValueError(
                    self.tr("Intervention names must be unique and non-empty.")
                )
            if (
                not record["arr_classes"]
                or not set(record["arr_classes"]) <= {1, 2, 3}
                or not 0 <= record["effectiveness"] <= 1
                or record["relative_cost_per_km2"] < 0
            ):
                raise ValueError(
                    self.tr("Intervention classes, effectiveness, or cost are invalid.")
                )
            cost_classes = record.get("cost_classes", 32)
            if (
                isinstance(cost_classes, bool)
                or not isinstance(cost_classes, int)
                or not 2 <= cost_classes <= 1024
            ):
                raise ValueError(
                    self.tr("Intervention cost classes must be between 2 and 1024.")
                )
            effectiveness_classes = record.get("effectiveness_classes", 32)
            if (
                isinstance(effectiveness_classes, bool)
                or not isinstance(effectiveness_classes, int)
                or not 2 <= effectiveness_classes <= 1024
            ):
                raise ValueError(
                    self.tr(
                        "Intervention effectiveness classes must be between 2 and 1024."
                    )
                )
            from osgeo import gdal

            for path_key, band_key, label in (
                ("cost_raster_path", "cost_raster_band", "Cost"),
                (
                    "effectiveness_raster_path",
                    "effectiveness_raster_band",
                    "Effectiveness",
                ),
            ):
                raster_path = record.get(path_key)
                if not raster_path:
                    continue
                dataset = gdal.Open(raster_path)
                if dataset is None:
                    raise ValueError(
                        self.tr("%s raster cannot be opened: %s") % (label, raster_path)
                    )
                band_index = int(record.get(band_key, 1))
                if not 1 <= band_index <= dataset.RasterCount:
                    dataset = None
                    raise ValueError(
                        self.tr("%s raster does not have band %d.")
                        % (label, band_index)
                    )
                dataset = None
            transition_to = record.get("land_cover_transition_to")
            if transition_to is not None:
                available_classes = self._land_cover_classes.get(
                    self._scope_cover_key, {}
                )
                if transition_to not in available_classes:
                    raise ValueError(
                        self.tr(
                            "Choose an available destination class from the selected "
                            "land-cover layer."
                        )
                    )
                if transition_to in set(
                    map(int, record.get("land_cover_classes") or ())
                ):
                    raise ValueError(
                        self.tr(
                            "The destination class must differ from the selected "
                            "source land-cover classes."
                        )
                    )
            for outcome_id, response in (record.get("outcome_responses") or {}).items():
                if outcome_id not in {row[0] for row in _OUTCOME_RESPONSE_FIELDS}:
                    raise ValueError(
                        self.tr("Intervention outcome '%s' is unsupported.")
                        % outcome_id
                    )
                try:
                    value_per_ha = float(response.get("value_per_ha", -1))
                except (AttributeError, TypeError, ValueError):
                    value_per_ha = -1
                if (
                    not isinstance(response, dict)
                    or not math.isfinite(value_per_ha)
                    or value_per_ha < 0
                    or not response.get("unit")
                    or not response.get("period")
                ):
                    raise ValueError(
                        self.tr(
                            "Intervention outcome responses need a non-negative "
                            "value, unit, and reporting period."
                        )
                    )
        else:
            name = record["name"]
            ids = {item["id"] for item in self._intervention_rows}
            if (
                not record["intervention_ids"]
                or not set(record["intervention_ids"]) <= ids
            ):
                raise ValueError(
                    self.tr(
                        "Each target and objective needs a name and valid "
                        "intervention IDs."
                    )
                )
            direction = record["direction"]
            if direction not in ("at_least", "at_most", "maximize", "minimize"):
                raise ValueError(self.tr("Direction for '%s' is invalid.") % name)
            if direction in ("at_least", "at_most") and (
                record.get("amount") is None or record["amount"] < 0
            ):
                raise ValueError(self.tr("Enter the amount for target '%s'.") % name)
            if direction in ("maximize", "minimize") and (
                float(record.get("weight", 1.0)) <= 0
            ):
                raise ValueError(self.tr("Objective weights must be positive."))
            layer_id = record.get("value_layer_id")
            outcome_id = record.get("outcome_id")
            if layer_id and outcome_id:
                raise ValueError(
                    self.tr("Choose either a value layer or an outcome measure.")
                )
            if layer_id and self._value_layer(layer_id) is None:
                raise ValueError(
                    self.tr("'%s' uses a value layer that no longer exists.") % name
                )
            if outcome_id:
                selected_interventions = [
                    item
                    for item in self._intervention_rows
                    if item["id"] in record["intervention_ids"]
                ]
                responses = [
                    (item.get("outcome_responses") or {}).get(outcome_id)
                    for item in selected_interventions
                ]
                defined_responses = [response for response in responses if response]
                if len(defined_responses) != len(selected_interventions):
                    raise ValueError(
                        self.tr("Every selected intervention needs an '%s' response.")
                        % outcome_id
                    )
                if (
                    len(
                        {
                            (response.get("unit"), response.get("period"))
                            for response in defined_responses
                        }
                    )
                    != 1
                ):
                    raise ValueError(
                        self.tr(
                            "Selected intervention responses need matching units "
                            "and reporting periods."
                        )
                    )
                if record["counting"] != "treated_area":
                    raise ValueError(
                        self.tr(
                            "Outcome responses are specified per treated hectare "
                            "and require the treated-area accounting method."
                        )
                    )
                valid_units = ("outcome", "percent_outcome")
            elif layer_id:
                valid_units = ("value", "percent_value")
            else:
                valid_units = (
                    "ha",
                    "km2",
                    "percent_eligible",
                    "percent_region",
                    "custom",
                )
            if record["unit"] not in valid_units:
                raise ValueError(self.tr("Unit for '%s' is invalid.") % name)
            if record["counting"] not in (
                "treated_area",
                "effective_area",
                "net_bau",
            ):
                raise ValueError(
                    self.tr("Accounting method for '%s' is invalid.") % name
                )
            if (
                record["unit"] == "custom"
                and (record.get("hectares_per_unit") or 0) <= 0
            ):
                raise ValueError(
                    self.tr(
                        "Custom units need a positive hectares-per-unit conversion."
                    )
                )

    def draft_values(self):
        for layer in self._value_layers:
            bins = layer.get("bins", 32)
            if (
                isinstance(bins, bool)
                or not isinstance(bins, int)
                or not 2 <= bins <= 1024
            ):
                raise ValueError(
                    self.tr(
                        "Value classes for '%s' must be an integer between 2 and 1024."
                    )
                    % layer["name"]
                )
        ids = [row["id"] for row in self._intervention_rows]
        if len(set(ids)) != len(ids):
            raise ValueError(self.tr("Intervention IDs must be unique."))
        for record in self._intervention_rows:
            self._validate_record("intervention", record)
        for record in self._goal_rows:
            self._validate_record("goal", record)
        self._validate_scope_cover(self._exclusions)
        self._validate_scope_values(self._exclusions)
        objective = self.objective.currentData()
        if objective == "best_progress" and self.budget.value() <= 0:
            raise ValueError(
                self.tr("Enter a positive budget for best-progress optimization.")
            )
        if objective == "max_benefit" and not self._objective_goal_count():
            raise ValueError(
                self.tr(
                    "Most benefit needs at least one objective that maximizes or "
                    "minimizes something."
                )
            )
        uses_budget = objective == "best_progress" or (
            objective == "max_benefit" and self.budget.value() > 0
        )
        return {
            "interventions": copy.deepcopy(self._intervention_rows),
            "goals": copy.deepcopy(self._goal_rows),
            "value_layers": copy.deepcopy(self._value_layers),
            "exclusions": copy.deepcopy(self._exclusions),
            "regions": copy.deepcopy(self._regions),
            "scope_land_cover": self._scope_land_cover_value(),
            "optimization_settings": {
                **self._settings,
                "objective": objective,
                "budget": self.budget.value() if uses_budget else None,
                "objective_combination": self.combination.currentData(),
                "objective_tolerance": self.tolerance.value() / 100.0,
                "risk_bins": self.risk_bins.value(),
                "max_strata": self.max_strata.value(),
                "planning_unit_target_cells": 500_000,
                "planning_unit_size_km": self.planning_unit_size.value() or None,
                "solver_backend": self.backend.currentData(),
                "max_run_seconds": self.time_limit.value(),
                "threads": self.threads.value(),
                "worker_threads": self.worker_threads.value(),
                "compactness": self.compactness.isChecked(),
                "compactness_mode": self.compactness_mode.currentData(),
                "compactness_balance": self.compactness_balance.currentData(),
                "compactness_max_loss_percent": self.compactness_max_loss.value(),
                "compactness_strength": None,
                "compactness_action_weights": self._action_pair_weights(),
                "compactness_time_limit_seconds": (
                    self.compactness_time_limit.value() or None
                ),
            },
        }

    def _validate_scope_cover(self, scope):
        if not scope.get("land_cover_classes"):
            return
        if not self._scope_cover_key:
            raise ValueError(
                self.tr(
                    "Select the land-cover layer used by the scopes and exclusions."
                )
            )
        if scope.get("land_cover_layer_id") != self._scope_cover_key:
            raise ValueError(
                self.tr(
                    "A scope uses a different land-cover layer. Review its class selection."
                )
            )
        if self._scope_cover_key not in self._land_cover_classes:
            raise ValueError(
                self.tr("The selected land-cover layer has no available class legend.")
            )

    def _validate_scope_values(self, scope, regions=None):
        regions = self._regions if regions is None else regions
        if set(scope.get("region_ids") or ()) - set(regions):
            raise ValueError(self.tr("Review scopes that refer to removed areas."))
        if set(map(int, scope.get("land_types") or ())) - set(self._land_types):
            raise ValueError(
                self.tr("Review land-type selections after changing the breakdown.")
            )
        available_classes = self._land_cover_classes.get(self._scope_cover_key, {})
        if set(map(int, scope.get("land_cover_classes") or ())) - set(
            available_classes
        ):
            raise ValueError(
                self.tr("Review land-cover selections after changing the layer.")
            )

    def _scope_land_cover_value(self):
        from .ldn_planning_assets import band_descriptor, land_cover_key

        if not self._scope_cover_key:
            return None
        legend = {str(code): label for code, label in self._scope_cover_legend.items()}
        band = self._land_cover_bands.get(self._scope_cover_key)
        if band is not None:
            return {
                "job_id": str(band.job.id),
                "band_index": int(band.band_index),
                **band_descriptor(band.band_info),
                "class_legend": legend,
            }
        # Keep the saved band descriptor of an unavailable layer so it can be
        # matched to a replacement dataset later.
        record = self._scope_cover_record or {}
        if record.get("job_id") and self._scope_cover_key == land_cover_key(
            record["job_id"], record.get("band_index", 1)
        ):
            return {**copy.deepcopy(record), "class_legend": legend}
        try:
            job_id, band_index = self._scope_cover_key.rsplit(":", 1)
            return {
                "job_id": job_id,
                "band_index": int(band_index),
                "band_name": None,
                "band_metadata": {},
                "class_legend": legend,
            }
        except (ValueError, AttributeError):
            return None

    def _restore_compactness_defaults(self):
        self.compactness.setChecked(True)
        self.compactness_mode.setCurrentIndex(
            self.compactness_mode.findData("balanced")
        )
        self.compactness_balance.setCurrentIndex(
            self.compactness_balance.findData("auto")
        )
        self.compactness_max_loss.setValue(10)
        self.compactness_time_limit.setValue(0)
        for row in range(self.compactness_action_weights.rowCount()):
            for column in range(row + 1, self.compactness_action_weights.columnCount()):
                self.compactness_action_weights.cellWidget(row, column).setValue(0.0)
        self._settings.pop("compactness_action_weights", None)
        self._render_action_pair_weights()

    def _update_compactness_widgets(self, *_args):
        enabled = self.compactness.isChecked()
        for widget in (
            self.compactness_mode,
            self.compactness_balance,
            self.compactness_max_loss,
            self.compactness_time_limit,
        ):
            widget.setEnabled(enabled)
        self.compactness_action_weights.setEnabled(enabled)

    def _update_solver_widgets(self, *_args):
        self.threads.setEnabled(self.backend.currentData() == "highspy")
