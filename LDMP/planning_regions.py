"""Reusable polygon import, capture, and map-preview helpers for LDN planning."""

import hashlib
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path

from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsRasterLayer,
    QgsTask,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapToolCapture, QgsRubberBand
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

logger = logging.getLogger(__name__)


def geometry_to_region(geometry, crs, name, source="drawn"):
    geometry = QgsGeometry(geometry)
    if geometry.isEmpty():
        raise ValueError("The selected polygon is empty.")
    if not geometry.isGeosValid():
        geometry = geometry.makeValid()
    if (
        geometry.isEmpty()
        or QgsWkbTypes.geometryType(geometry.wkbType()) != QgsWkbTypes.PolygonGeometry
    ):
        raise ValueError("The selected geometry is not a valid polygon.")
    region_id = "polygon-" + uuid.uuid4().hex[:12]
    return region_id, {
        "id": region_id,
        "name": name,
        "kind": "polygon",
        "source": source,
        "wkt_geometry": geometry.asWkt(),
        "geometry_crs": crs.authid() or crs.toWkt(),
    }


def geometry_from_geojson(geometry):
    from osgeo import ogr

    ogr_geometry = ogr.CreateGeometryFromJson(json.dumps(geometry))
    if ogr_geometry is None:
        raise ValueError("The GeoJSON geometry could not be read.")
    return QgsGeometry.fromWkt(ogr_geometry.ExportToIsoWkt())


def regions_from_layer(
    layer, selected_only=False, name_field=None, key_field=None, source="layer"
):
    """Copy polygon features into self-contained planning regions.

    When ``key_field`` is given, region IDs derive from its values so that
    re-importing an updated file replaces the matching regions."""
    if (
        layer is None
        or not layer.isValid()
        or layer.geometryType() != QgsWkbTypes.PolygonGeometry
    ):
        raise ValueError("Choose a valid polygon layer.")
    if not layer.crs().isValid():
        raise ValueError("The polygon layer has no valid coordinate reference system.")
    fields = layer.fields().names()
    if key_field and key_field not in fields:
        raise ValueError(f"The ID field {key_field!r} is unavailable.")
    if name_field and name_field not in fields:
        raise ValueError(f"The name field {name_field!r} is unavailable.")
    features = layer.selectedFeatures() if selected_only else layer.getFeatures()
    regions = {}
    for feature in features:
        geometry = feature.geometry()
        if geometry is None or geometry.isEmpty():
            continue
        key = None
        if key_field:
            if feature[key_field] in (None, ""):
                raise ValueError(
                    f"Every feature needs a value in the ID field {key_field!r}."
                )
            key = str(feature[key_field])
        if name_field and feature[name_field] not in (None, ""):
            name = str(feature[name_field])
        elif key is not None:
            name = key
        else:
            name = next(
                (
                    str(feature[field])
                    for field in ("name", "NAME_1", "name_1", "NAME")
                    if field in feature.fields().names()
                    and feature[field] not in (None, "")
                ),
                str(feature.id()),
            )
        region_id, region = geometry_to_region(
            geometry, layer.crs(), name, source=source
        )
        if key is not None:
            region_id = (
                "polygon-"
                + hashlib.sha256(f"{key_field}:{key}".encode()).hexdigest()[:12]
            )
            if region_id in regions:
                raise ValueError(
                    f"The ID field {key_field!r} must contain unique values."
                )
            region.update({"id": region_id, "key_field": key_field, "key": key})
        regions[region_id] = region
    if not regions:
        raise ValueError("The layer contains no polygons to import.")
    return regions


def regions_from_file(path, name_field=None, key_field=None):
    layer = QgsVectorLayer(str(path), "LDN planning polygons", "ogr")
    if not layer.isValid():
        raise ValueError(f"Could not open polygon file: {path}")
    return regions_from_layer(
        layer, name_field=name_field, key_field=key_field, source="file"
    )


def jurisdiction_regions_from_layer(layer, path, key_field, name_field=None):
    if (
        layer is None
        or not layer.isValid()
        or layer.geometryType() != QgsWkbTypes.PolygonGeometry
    ):
        raise ValueError("Choose a valid polygon jurisdiction layer.")
    fields = layer.fields().names()
    if key_field not in fields:
        raise ValueError(f"The jurisdiction key field {key_field!r} is unavailable.")
    if name_field and name_field not in fields:
        raise ValueError(f"The jurisdiction name field {name_field!r} is unavailable.")
    regions = {}
    seen_keys = set()
    source_path = str(Path(path).resolve())
    for feature in layer.getFeatures():
        key_value = feature[key_field]
        if key_value in (None, ""):
            continue
        key = str(key_value)
        if key in seen_keys:
            raise ValueError(
                f"The jurisdiction key field {key_field!r} must contain unique values."
            )
        seen_keys.add(key)
        name = str(feature[name_field]) if name_field and feature[name_field] else key
        region_id = (
            "file-"
            + hashlib.sha256(f"{source_path}:{key_field}:{key}".encode()).hexdigest()[
                :12
            ]
        )
        regions[region_id] = {
            "id": region_id,
            "name": name,
            "kind": "jurisdiction",
            "source": "file",
            "path": source_path,
            "key_field": key_field,
            "key": key,
        }
    if not regions:
        raise ValueError("The jurisdiction layer contains no keyed features.")
    return regions


def jurisdiction_regions_from_geojson(geojson, country):
    regions = {}
    for feature in geojson.get("features") or []:
        properties = feature.get("properties") or {}
        key = properties.get("shapeID") or properties.get("shape_id")
        if key in (None, ""):
            continue
        region_id = (
            "admin-" + hashlib.sha256(f"{country}:{key}".encode()).hexdigest()[:12]
        )
        regions[region_id] = {
            "id": region_id,
            "name": properties.get("shapeName")
            or properties.get("shape_name")
            or str(key),
            "kind": "jurisdiction",
            "source": "admin",
            "key_field": "shapeID"
            if properties.get("shapeID") is not None
            else "shape_id",
            "key": str(key),
            "country": country,
        }
    return regions


def capture_polygon(parent, finished):
    from qgis.utils import iface

    canvas = iface.mapCanvas()
    previous_tool = canvas.mapTool()

    def restore():
        canvas.setMapTool(previous_tool)
        parent.show()

    def captured(geometry, crs):
        restore()
        finished(geometry, crs)

    def cancelled():
        restore()

    parent.hide()
    tool = PolygonCaptureTool(canvas, iface.cadDockWidget(), captured, cancelled)
    parent._planning_polygon_capture_tool = tool
    canvas.setMapTool(tool)


class PolygonCaptureTool(QgsMapToolCapture):
    """Capture a polygon directly from the map canvas without an edit layer."""

    def __init__(self, canvas, cad_dock_widget, finished, cancelled):
        super().__init__(
            canvas,
            cad_dock_widget,
            QgsMapToolCapture.CaptureMode.CapturePolygon,
        )
        self._finished = finished
        self._cancelled = cancelled

    def geometryCaptured(self, geometry):
        self._finished(
            QgsGeometry(geometry), self.canvas().mapSettings().destinationCrs()
        )

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._cancelled()
            return
        super().keyReleaseEvent(event)


class ScopePreview:
    """Owns the single temporary polygon highlight used by planning scopes."""

    def __init__(self, canvas):
        self.canvas = canvas
        self._bands = []
        self._mask_task = None
        self._mask_path = None
        self._mask_layer_id = None
        self._generation = 0

    def clear(self):
        self._generation += 1
        task, self._mask_task = self._mask_task, None
        if task is not None:
            task.cancel()
        self._remove_mask_layer()
        if task is None:
            self._remove_file(self._mask_path)
            self._mask_path = None
        self._clear_bands()

    def start_mask(self, config, finished):
        self._cancel_mask()
        fd, output_path = tempfile.mkstemp(
            prefix="trends-earth-ldn-scope-", suffix=".tif"
        )
        os.close(fd)
        Path(output_path).unlink()
        self._generation += 1
        generation = self._generation
        task = ScopeMaskTask(
            config,
            output_path,
            lambda completed, ok: self._mask_finished(
                completed, ok, generation, finished
            ),
        )
        self._mask_task = task
        if not QgsApplication.taskManager().addTask(task):
            self._mask_task = None
            self._remove_file(output_path)
            raise RuntimeError("Could not start the scope preview task.")

    def _cancel_mask(self):
        task, self._mask_task = self._mask_task, None
        if task is not None:
            task.cancel()
        self._remove_mask_layer()
        if task is None:
            self._remove_file(self._mask_path)
        self._mask_path = None

    def _mask_finished(self, task, succeeded, generation, callback):
        if task is not self._mask_task or generation != self._generation:
            self._remove_file(task.output_path)
            return
        self._mask_task = None
        if not succeeded or task.isCanceled():
            self._remove_file(task.output_path)
            callback(task.error or "Scope preview was canceled.", None)
            return
        layer = QgsRasterLayer(task.output_path, "LDN planning eligible area")
        if not layer.isValid():
            self._remove_file(task.output_path)
            callback("Could not load the eligible-area preview raster.", None)
            return
        from qgis.core import QgsPalettedRasterRenderer

        # Ineligible pixels are written as 0, the raster's nodata value, so
        # they render transparently and stay out of the legend.
        layer.setRenderer(
            QgsPalettedRasterRenderer(
                layer.dataProvider(),
                1,
                [
                    QgsPalettedRasterRenderer.Class(
                        1, QColor(255, 145, 0), "Eligible area"
                    )
                ],
            )
        )
        layer.setOpacity(0.72)
        QgsProject.instance().addMapLayer(layer)
        self._mask_layer_id = layer.id()
        self._mask_path = task.output_path
        self._connect_mask_signals()
        if task.area_km2 > 0:
            self._clear_bands()
            self.canvas.refresh()
        callback(None, task.area_km2)

    def _clear_bands(self):
        for band in self._bands:
            self.canvas.scene().removeItem(band)
        self._bands.clear()

    def _connect_mask_signals(self):
        self.canvas.layersChanged.connect(self._sync_bands_with_mask)
        QgsProject.instance().layerWillBeRemoved.connect(self._mask_layer_removed)

    def _disconnect_mask_signals(self):
        for signal, slot in (
            (self.canvas.layersChanged, self._sync_bands_with_mask),
            (QgsProject.instance().layerWillBeRemoved, self._mask_layer_removed),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    def _sync_bands_with_mask(self):
        # The outline belongs to the eligible-area layer, so hide it whenever
        # that layer is switched off in the Layers panel.
        layer = self.mask_layer
        if layer is None:
            return
        visible = layer in self.canvas.layers()
        for band in self._bands:
            band.setVisible(visible)

    def _mask_layer_removed(self, layer_id):
        if layer_id != self._mask_layer_id:
            return
        self._mask_layer_id = None
        self._disconnect_mask_signals()
        self._clear_bands()
        self.canvas.refresh()

    @property
    def mask_layer(self):
        if self._mask_layer_id is None:
            return None
        return QgsProject.instance().mapLayer(self._mask_layer_id)

    def _remove_mask_layer(self):
        # The user may already have removed (and so deleted) the preview layer.
        layer_id, self._mask_layer_id = self._mask_layer_id, None
        self._disconnect_mask_signals()
        if layer_id and QgsProject.instance().mapLayer(layer_id) is not None:
            QgsProject.instance().removeMapLayer(layer_id)

    @staticmethod
    def _remove_file(path):
        if not path:
            return
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove temporary scope preview %s", path)

    def show(self, regions, aoi_region=None):
        self.clear()
        geometries = []
        project_crs = self.canvas.mapSettings().destinationCrs()
        if aoi_region is not None:
            regions = [aoi_region, *regions]
        for region in regions:
            if region.get("source") == "admin" and region.get("country"):
                from .download import download_boundary_geojson

                geojson = download_boundary_geojson(
                    region["country"], admin_level=1, shape_id=region.get("key")
                )
                for feature in (geojson or {}).get("features") or []:
                    props = feature.get("properties") or {}
                    key = props.get(region.get("key_field", "shapeID"))
                    if str(key) != str(region.get("key")):
                        continue
                    geometry = geometry_from_geojson(feature["geometry"])
                    geometry.transform(
                        QgsCoordinateTransform(
                            QgsCoordinateReferenceSystem("EPSG:4326"),
                            project_crs,
                            QgsProject.instance(),
                        )
                    )
                    geometries.append(geometry)
            if not region.get("wkt_geometry") and region.get("path"):
                layer = QgsVectorLayer(
                    str(region["path"]), "LDN jurisdiction preview", "ogr"
                )
                if layer.isValid() and region.get("key_field"):
                    for feature in layer.getFeatures():
                        if str(feature[region["key_field"]]) == str(region.get("key")):
                            geometry = feature.geometry()
                            if not geometry.isEmpty():
                                if layer.crs() != project_crs:
                                    geometry.transform(
                                        QgsCoordinateTransform(
                                            layer.crs(),
                                            project_crs,
                                            QgsProject.instance(),
                                        )
                                    )
                                geometries.append(geometry)
            wkt = region.get("wkt_geometry")
            if not wkt:
                continue
            geometry = QgsGeometry.fromWkt(wkt)
            source = QgsProject.instance().crs()
            if region.get("geometry_crs"):
                source = QgsCoordinateReferenceSystem(region["geometry_crs"])
            if source.isValid() and source != project_crs:
                geometry.transform(
                    QgsCoordinateTransform(source, project_crs, QgsProject.instance())
                )
            geometries.append(geometry)
        if not geometries:
            return False
        bounds = None
        for geometry in geometries:
            band = QgsRubberBand(self.canvas, QgsWkbTypes.PolygonGeometry)
            band.setColor(QColor(255, 190, 0, 70))
            band.setFillColor(QColor(255, 190, 0, 65))
            band.setWidth(2)
            band.setToGeometry(geometry, None)
            self._bands.append(band)
            if bounds is None:
                bounds = geometry.boundingBox()
            else:
                bounds.combineExtentWith(geometry.boundingBox())
        self.canvas.setExtent(bounds)
        self.canvas.refresh()
        return True


class ScopeMaskTask(QgsTask):
    """Create an exact eligible-pixel mask on the selected ARR planning grid."""

    def __init__(self, config, output_path, finished):
        super().__init__("Build LDN planning scope preview", QgsTask.CanCancel)
        self.config = config
        self.output_path = output_path
        self._finished_callback = finished
        self.area_km2 = 0.0
        self.error = None

    def run(self):
        import numpy as np
        from osgeo import gdal
        from te_algorithms.gdal.land_deg import ldn_optimization
        from te_algorithms.gdal.land_deg.ldn_planning import (
            _aligned_band,
            _compute_pixel_areas_km2,
        )

        try:
            arr_ds = gdal.Open(self.config["arr_path"])
            if arr_ds is None:
                raise RuntimeError("Cannot open the selected ARR raster.")
            arr_band = arr_ds.GetRasterBand(self.config.get("arr_band_index", 1))
            if arr_band is None:
                raise RuntimeError("The selected ARR raster band is missing.")
            arr = arr_band.ReadAsArray()
            rows, cols = arr.shape
            eligible = np.ones(arr.shape, dtype=bool)
            arr_nodata = arr_band.GetNoDataValue()
            if arr_nodata is not None:
                eligible &= arr != arr_nodata
            arr_classes = self.config.get("arr_classes")
            if arr_classes:
                eligible &= np.isin(arr, arr_classes)
            if self.isCanceled():
                return False

            land_types = None
            if self.config.get("land_type_path"):
                _, land_band = _aligned_band(
                    self.config["land_type_path"],
                    self.config.get("land_type_band_index", 1),
                    arr_ds,
                )
                land_types = land_band.ReadAsArray()
                land_nodata = land_band.GetNoDataValue()
                if land_nodata is not None:
                    eligible &= land_types != land_nodata
                selected_land_types = self.config.get("land_types") or []
                if selected_land_types:
                    eligible &= np.isin(land_types, selected_land_types)
            elif self.config.get("land_types"):
                raise ValueError(
                    "The selected land-type breakdown is unavailable for preview."
                )
            if self.isCanceled():
                return False

            land_cover = None
            if self.config.get("scope_land_cover_path"):
                _, cover_band = _aligned_band(
                    self.config["scope_land_cover_path"],
                    self.config.get("scope_land_cover_band_index", 1),
                    arr_ds,
                )
                land_cover = cover_band.ReadAsArray()

            region_masks = {}
            for region_id in self.config.get("region_ids") or []:
                region = (self.config.get("regions") or {}).get(region_id)
                if region is None:
                    raise ValueError(f"Planning region {region_id!r} is unavailable.")
                if not isinstance(region, dict):
                    raise TypeError(f"Planning region {region_id!r} is malformed.")
                from .localexecution.ldn_planning import _planning_region_mask

                fallback_path = (
                    self.config.get("admin_jurisdictions_path")
                    if region.get("source") == "admin"
                    else self.config.get("jurisdictions_path")
                )
                region_masks[region_id] = _planning_region_mask(
                    region_id,
                    region,
                    fallback_path,
                    arr_ds.GetGeoTransform(),
                    arr_ds.GetProjection(),
                    cols,
                    rows,
                )

            compiled_interventions, _, scope_masks = (
                ldn_optimization.compile_scope_masks(
                    [
                        {
                            "region_ids": self.config.get("region_ids"),
                            "land_cover_classes": self.config.get("land_cover_classes"),
                        }
                    ],
                    [],
                    region_masks=region_masks,
                    land_cover=land_cover,
                )
            )
            scope_id = compiled_interventions[0]["_scope_id"]
            if scope_id is not None:
                eligible &= scope_masks[scope_id]
            pixel_areas = _compute_pixel_areas_km2(
                arr_ds.GetGeoTransform(),
                0,
                rows,
                cols,
                arr_ds.GetProjection(),
            )
            self.area_km2 = float(pixel_areas[eligible].sum())
            if self.isCanceled():
                return False

            Path(self.output_path).unlink(missing_ok=True)
            driver = gdal.GetDriverByName("GTiff")
            output = driver.Create(
                self.output_path,
                cols,
                rows,
                1,
                gdal.GDT_Byte,
                options=["COMPRESS=LZW", "TILED=YES"],
            )
            if output is None:
                raise OSError("Could not create the scope preview raster.")
            output.SetGeoTransform(arr_ds.GetGeoTransform())
            output.SetProjection(arr_ds.GetProjection())
            output_band = output.GetRasterBand(1)
            output_band.SetNoDataValue(0)
            output_band.WriteArray(eligible.astype(np.uint8))
            output_band.FlushCache()
            output.FlushCache()
            output = None
            arr_ds = None
            return True
        except (OSError, RuntimeError, ValueError) as exc:
            self.error = str(exc)
            return False

    def finished(self, result):
        self._finished_callback(self, result)
