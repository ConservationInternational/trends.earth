import hashlib
import json
import typing
from pathlib import Path

import qgis.core
import qgis.gui
from osgeo import gdal, ogr
from qgis.core import Qgis
from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import QCoreApplication
from qgis.utils import iface as qgisiface

from . import conf, download
from .logger import log

UNIT_OVERLAP_TOLERANCE_PCT = 1.0
MAX_LISTED_OVERLAPS = 10


class tr_areaofinterest:
    def tr(message):
        return QCoreApplication.translate("tr_areaofinterest", message)


def get_city_geojson() -> dict:
    from . import conf

    # Get country using ID-based system
    settings_manager = conf.settings_manager
    boundaries = download.get_admin_bounds()
    if not boundaries:
        raise ValueError("No boundary data available")

    country_id = settings_manager.get_value(conf.Setting.COUNTRY_ID)
    if not country_id:
        raise ValueError("No country selected in settings")

    # Find country by ID
    country_entry = None
    country_name = ""
    for name, country in boundaries.items():
        if country.code == country_id:
            country_entry = country
            country_name = name
            break

    if not country_entry:
        raise ValueError("Selected country not found in boundary data")

    country_code = country_entry.code

    city_id = conf.settings_manager.get_value(conf.Setting.CITY_ID)
    if not city_id:
        raise ValueError("No city selected in settings")

    country_cities = conf.CITIES.get(country_code)
    if not country_cities:
        raise ValueError(f"No city data available for country {country_name}")

    city = country_cities.get(str(city_id))
    if not city:
        raise ValueError(
            f"City with id '{city_id}' not found for country {country_name}"
        )

    return city.geojson


def geometry_from_geojson(geometry: dict) -> qgis.core.QgsGeometry:
    ogr_geometry = ogr.CreateGeometryFromJson(json.dumps(geometry))
    if ogr_geometry is None:
        raise ValueError("The GeoJSON geometry could not be read.")
    return qgis.core.QgsGeometry.fromWkt(ogr_geometry.ExportToIsoWkt())


def get_admin_poly_geojson() -> dict:
    settings_manager = conf.settings_manager
    country_code = settings_manager.get_value(conf.Setting.COUNTRY_ID)
    if not country_code:
        raise ValueError("No country selected in settings")

    region_id = settings_manager.get_value(conf.Setting.REGION_ID) or None
    admin_level = 1 if region_id else 0
    return download.require_boundary_geojson(country_code, admin_level, region_id)


def validate_country_region() -> tuple[dict | None, str]:
    if not conf.settings_manager.get_value(conf.Setting.COUNTRY_ID):
        return (
            None,
            'No region selected. Use the "Change region" button to choose an area of interest.',
        )
    return get_admin_poly_geojson(), ""


def validate_vector_path() -> tuple[Path, str]:
    error_msg = ""
    try:
        vector_path = Path(
            conf.settings_manager.get_value(conf.Setting.VECTOR_FILE_PATH)
        )
    except TypeError:
        vector_path = None
        error_msg = "Choose a file to define the area of interest."
    else:
        if not vector_path.is_file():
            error_msg = f"File {vector_path!r} cannot be accessed"
    return vector_path, error_msg


class AOI:
    def __init__(self, crs_dst):
        self.crs_dst = crs_dst

    def get_crs_dst_wkt(self):
        return self.crs_dst.toWkt()

    def update_from_file(self, f, wrap=False):
        log(f'Setting up AOI from file at {f}"')
        lyr = qgis.core.QgsVectorLayer(f, "calculation boundary", "ogr")
        if not lyr.isValid():
            raise RuntimeError(
                f"Unable to load area of interest from {f}. There may be a problem "
                f"with the file or coordinate system. Try manually loading this file "
                f"into QGIS to verify that it displays properly. If you continue to "
                f"have problems with this file, send us a message at "
                f"trends.earth@conservation.org."
            )
        if (
            lyr.wkbType() == qgis.core.QgsWkbTypes.Polygon
            or lyr.wkbType() == qgis.core.QgsWkbTypes.PolygonZ
            or lyr.wkbType() == qgis.core.QgsWkbTypes.MultiPolygon
            or lyr.wkbType() == qgis.core.QgsWkbTypes.MultiPolygonZ
        ):
            self.datatype = "polygon"
        elif (
            lyr.wkbType() == qgis.core.QgsWkbTypes.Point
            or lyr.wkbType() == qgis.core.QgsWkbTypes.PointZ
            or lyr.wkbType() == qgis.core.QgsWkbTypes.MultiPoint
            or lyr.wkbType() == qgis.core.QgsWkbTypes.MultiPointZ
        ):
            self.datatype = "point"
        else:
            raise RuntimeError(
                f"Failed to process area of interest - unknown geometry "
                f"type: {lyr.wkbType()}"
            )
        self.l = _transform_layer(lyr, self.crs_dst, datatype=self.datatype, wrap=wrap)
        invalidate_aoi_cache()

    def update_from_geojson(
        self, geojson, crs_src="epsg:4326", datatype="polygon", wrap=False
    ):
        log(f"Setting up AOI with geojson. Wrap is {wrap}.")
        self.datatype = datatype
        # Note geojson is assumed to be in 4326
        lyr = qgis.core.QgsVectorLayer(
            f"{self.datatype}?crs={crs_src}",
            "calculation boundary",
            "memory",
        )
        ds = ogr.Open(json.dumps(geojson))
        layer_in = ds.GetLayer()
        feats_out = []
        for i in range(layer_in.GetFeatureCount()):
            feat_in = layer_in.GetFeature(i)
            feat = qgis.core.QgsFeature(lyr.fields())
            geom = qgis.core.QgsGeometry()
            geom.fromWkb(feat_in.geometry().ExportToWkb())
            feat.setGeometry(geom)
            feats_out.append(feat)
        lyr.dataProvider().addFeatures(feats_out)
        lyr.commitChanges()
        if not lyr.isValid():
            raise RuntimeError("Failed to add geojson to temporary layer.")
        self.l = _transform_layer(lyr, self.crs_dst, datatype=self.datatype, wrap=wrap)
        invalidate_aoi_cache()

    def get_unary_geometry(self):
        "Calculate a single feature that is the union of all the features in layer"

        geometries = []
        n = 1
        for f in self.get_layer_wgs84().getFeatures():
            # Get an OGR geometry from the QGIS geometry
            geom = f.geometry()
            if not geom.isGeosValid():
                raise RuntimeError(
                    f"Invalid geometry in row {n}. Check that all input geometries are "
                    f"valid before processing. Try using the check validity tool on "
                    f"the 'Vector' menu on the toolbar for more information on which "
                    f"features are invalid (Under 'Vector' - 'Geometry Tools' - "
                    f"'Check Validity')."
                )
            geometries.append(geom)
            n += 1
        return qgis.core.QgsGeometry.unaryUnion(geometries)

    def meridian_split(self, out_type="extent", out_format="geojson", warn=True):
        """
        Return list of bounding boxes in WGS84 as geojson for GEE

        Returns multiple geometries as needed to avoid having an extent
        crossing the 180th meridian
        """

        # log("In meridian_split")
        # log(traceback.extract_tb().format()().format())

        if out_type not in ["extent", "layer"]:
            raise ValueError(f'Unrecognized out_type "{out_type}"')
        if out_format not in ["geojson", "wkt"]:
            raise ValueError(f'Unrecognized out_format "{out_format}"')

        union = self.get_unary_geometry()

        log(
            "Calculating east and west intersections to test if AOI crosses 180th meridian."
        )
        hemi_e = qgis.core.QgsGeometry.fromWkt(
            "POLYGON ((0 -90, 0 90, 180 90, 180 -90, 0 -90))"
        )
        hemi_w = qgis.core.QgsGeometry.fromWkt(
            "POLYGON ((-180 -90, -180 90, 0 90, 0 -90, -180 -90))"
        )
        intersections = [hemi.intersection(union) for hemi in [hemi_e, hemi_w]]

        if out_type == "extent":
            pieces = [
                qgis.core.QgsGeometry.fromRect(i.boundingBox())
                for i in intersections
                if not i.isEmpty()
            ]
        elif out_type == "layer":
            pieces = [i for i in intersections if not i.isEmpty()]
        pieces_union = qgis.core.QgsGeometry.unaryUnion(pieces)
        pieces_bounding = qgis.core.QgsGeometry.fromRect(pieces_union.boundingBox())

        if out_format == "geojson":
            pieces_txt = [json.loads(piece.asJson()) for piece in pieces]
            pieces_union_txt = json.loads(pieces_union.asJson())
        elif out_format == "wkt":
            pieces_txt = [piece.asWkt() for piece in pieces]
            pieces_union_txt = pieces_union.asWkt()

        total_pieces_area = sum([piece.area() for piece in pieces])
        if (not pieces_bounding.area() > total_pieces_area) and (
            (len(pieces) == 1) or (total_pieces_area > (pieces_union.area() / 2))
        ):
            # If there is no area in one of the hemispheres, return the
            # original layer, or extent of the original layer. Also return the
            # original layer (or extent) if the area of the combined pieces
            # from both hemispheres is not significantly smaller than that of
            # the original polygon.
            log("AOI being processed in one piece (does not cross 180th meridian)")
            return (False, [pieces_union_txt])
        else:
            log("AOI crosses 180th meridian - splitting AOI into two geojsons.")
            return (True, pieces_txt)

    def get_aligned_output_bounds(self, f):
        wkts = self.meridian_split(out_format="wkt", warn=False)[1]
        if not wkts:
            return None
        out = []
        for wkt in wkts:
            # Compute the pixel-aligned bounding box (slightly larger than
            # aoi).
            # Use this to set bounds in vrt files in order to keep the
            # pixels aligned with the chosen layer
            geom = ogr.CreateGeometryFromWkt(wkt)
            (minx, maxx, miny, maxy) = geom.GetEnvelope()
            gt = gdal.Open(f).GetGeoTransform()
            left = minx - (minx - gt[0]) % gt[1]
            right = maxx + (gt[1] - ((maxx - gt[0]) % gt[1]))
            bottom = miny + (gt[5] - ((miny - gt[3]) % gt[5]))
            top = maxy - (maxy - gt[3]) % gt[5]
            out.append([left, bottom, right, top])
        return out

    def get_aligned_output_bounds_deprecated(self, f):
        # Compute the pixel-aligned bounding box (slightly larger than aoi).
        # Use this to set bounds in vrt files in order to keep the
        # pixels aligned with the chosen layer
        bb = self.bounding_box_geom().boundingBox()
        minx = bb.xMinimum()
        miny = bb.yMinimum()
        maxx = bb.xMaximum()
        maxy = bb.yMaximum()
        gt = gdal.Open(f).GetGeoTransform()
        left = minx - (minx - gt[0]) % gt[1]
        right = maxx + (gt[1] - ((maxx - gt[0]) % gt[1]))
        bottom = miny + (gt[5] - ((miny - gt[3]) % gt[5]))
        top = maxy - (maxy - gt[3]) % gt[5]
        return [left, bottom, right, top]

    def get_area(self):
        wgs84_crs = qgis.core.QgsCoordinateReferenceSystem("EPSG:4326")

        # Returns area of aoi components in sq m
        wkts = self.meridian_split(out_format="wkt", warn=False)[1]
        if not wkts:
            return None
        area = 0.0
        for wkt in wkts:
            geom = qgis.core.QgsGeometry.fromWkt(wkt)
            # Lambert azimuthal equal area centered on polygon centroid
            centroid = geom.centroid().asPoint()
            laea_crs = qgis.core.QgsCoordinateReferenceSystem.fromProj(
                f"+proj=laea +lat_0={centroid.y()} +lon_0={centroid.x()}"
            )
            to_laea = qgis.core.QgsCoordinateTransform(
                wgs84_crs, laea_crs, qgis.core.QgsProject.instance()
            )
            geom.transform(to_laea)
            this_area = geom.area()
            area += this_area
        return area

    def get_layer(self):
        """
        Return layer
        """
        return self.l

    def get_crs_wkt(self):
        return self.l.sourceCrs().toWkt()

    def get_layer_wgs84(self):
        """
        Return layer in WGS84 (WPGS:4326)
        """
        # Setup settings for AOI provided to GEE:
        wgs84_crs = qgis.core.QgsCoordinateReferenceSystem()
        wgs84_crs.createFromProj("+proj=longlat +datum=WGS84 +no_defs")
        return _transform_layer(self.l, wgs84_crs, datatype=self.datatype, wrap=False)

    def bounding_box_geom(self):
        "Returns bounding box in chosen destination coordinate system"
        return qgis.core.QgsGeometry.fromRect(self.l.extent())

    def bounding_box_gee_geojson(self):
        """
        Returns two values - first is an indicator of whether this geojson
        includes two geometries due to crossing of the 180th meridian, and the
        second is the list of bounding box geojsons.
        """
        if self.datatype == "polygon":
            return self.meridian_split()
        elif self.datatype == "point":
            # If there is only on point, don't calculate an extent (extent of
            # one point is a box with sides equal to zero)
            n = 0
            for f in self.l.getFeatures():
                n += 1
                if n == 1:
                    # Save the first geometry in case it is needed later
                    # for a layer that only has one point in it
                    geom = f.geometry()
            if n == 1:
                log("Layer only has one point")
                return (False, [json.loads(geom.asJson())])
            else:
                log(f"Layer has many points ({n})")
                return self.meridian_split()
        else:
            raise RuntimeError(
                f"Failed to process area of interest - unknown geometry "
                f"type: {self.datatype}"
            )

    def buffer(self, d):
        log(f"Buffering layer by {d} km.")

        trans_dir = qgis.core.Qgis.TransformDirection.Reverse

        feats = []
        for f in self.l.getFeatures():
            geom = f.geometry()
            # Setup an azimuthal equidistant projection centered on the polygon
            # centroid
            centroid = geom.centroid().asPoint()
            geom.centroid()
            wgs84_crs = qgis.core.QgsCoordinateReferenceSystem("EPSG:4326")
            aeqd_crs = qgis.core.QgsCoordinateReferenceSystem.fromProj(
                f"+proj=aeqd +lat_0={centroid.y()} +lon_0={centroid.x()}"
            )
            to_aeqd = qgis.core.QgsCoordinateTransform(
                wgs84_crs, aeqd_crs, qgis.core.QgsProject.instance()
            )
            geom.transform(to_aeqd)
            # Need to convert from km to meters
            geom_buffered = geom.buffer(d * 1000, 100)
            log(
                f"Feature area in sq km after buffering (and in aeqd) is: {geom_buffered.area() / (1000 * 1000)}"
            )
            geom_buffered.transform(to_aeqd, trans_dir)
            f.setGeometry(geom_buffered)
            feats.append(f)
            log(
                f"Feature area after buffering (and in WGS84) is: {geom_buffered.area()}"
            )

        l_buffered = qgis.core.QgsVectorLayer(
            f"polygon?crs=proj4:{self.l.crs().toProj()}",
            "calculation boundary (transformed)",
            "memory",
        )
        l_buffered.dataProvider().addFeatures(feats)
        l_buffered.commitChanges()

        if not l_buffered.isValid():
            log("Error buffering layer")
            raise RuntimeError("Error buffering layer")
        else:
            self.l = l_buffered
            self.datatype = "polygon"
        return True

    def isValid(self):
        return self.l.isValid()

    def calc_frac_overlap(self, geom):
        """
        Returns fraction of AOI that is overlapped by geom (where geom is a QgsGeometry)

        Used to calculate "within" with a tolerance
        """
        _, aoi_wkts = self.meridian_split(out_type="extent", out_format="wkt")

        # Handle case of a point with zero area
        in_geom = ogr.CreateGeometryFromWkt(geom.asWkt())
        in_geom_area = in_geom.GetArea()
        if in_geom_area == 0:
            aoi_geom = ogr.CreateGeometryFromWkt(aoi_wkts)
            if aoi_geom.Within(in_geom):
                return 1

        total_aoi_area = 0
        area_covered = 0
        for aoi_wkt in aoi_wkts:
            # Need to allow for AOIs that may be split up into multiple parts due to 180thself.
            # So add up the fractions of the geom that each piece of the AOI covers
            aoi_geom = ogr.CreateGeometryFromWkt(aoi_wkt)
            total_aoi_area += aoi_geom.GetArea()

            # Calculate the area of this piece of the AOI that the input geom covers
            area_covered += aoi_geom.Intersection(in_geom).GetArea()
        try:
            return area_covered / total_aoi_area
        except ZeroDivisionError:
            log(
                f"Got ZeroDivisionError processing aoi wkts {aoi_wkts}. "
                "Returning 0 for area of overlap"
            )
            return 0

    def calc_disjoint(self, geom):
        """
        Returns whether a geom is disjoint with the AOI
        """
        _, aoi_wkts = self.meridian_split(out_type="extent", out_format="wkt")

        # Handle case of a point with zero area
        in_geom = ogr.CreateGeometryFromWkt(geom.asWkt())
        in_geom_area = in_geom.GetArea()
        if in_geom_area == 0:
            aoi_geom = ogr.CreateGeometryFromWkt(aoi_wkts)
            if aoi_geom.Within(in_geom):
                return False

        for aoi_wkt in aoi_wkts:
            # Need to allow for AOIs that may be split up into multiple parts due to 180th.
            aoi_geom = ogr.CreateGeometryFromWkt(aoi_wkt)
            if aoi_geom.Disjoint(in_geom):
                return True
        return False

    def get_geojson(self, split=False):
        geojson = {"type": "FeatureCollection", "features": []}

        if split:
            geojson["features"].append(
                self.meridian_split(out_type="layer", out_format="geojson")
            )
        else:
            n = 1
            for f in self.get_layer_wgs84().getFeatures():
                geom = f.geometry()
                if not geom.isGeosValid():
                    log(f"Invalid feature in row {n}.")
                    QtWidgets.QMessageBox.critical(
                        None,
                        tr_areaofinterest.tr("Error"),
                        tr_areaofinterest.tr(
                            f"Invalid geometry in row {n}. "
                            "Check that all input geom_jsons "
                            "are valid before processing. "
                            "Try using the check validity "
                            'tool on the "Vector" menu on '
                            "the toolbar for more information "
                            "on which features are invalid "
                            '(Under "Vector" - "Geometry '
                            'Tools" - "Check Validity").'
                        ),
                    )
                    return None
                geojson["features"].append(
                    {"type": "Feature", "geometry": json.loads(geom.asJson())}
                )
                n += 1
        return geojson


def qgs_error_message(error_title="Error", error_desciption="", timeout=0):
    """Displays an error message on the QGIS message bar. A button is included which will open
    the settings for the plugin.

    :param error_title: Error message title
    :type error_title: str

    :param error_desciption: Error message description
    :type error_desciption: str

    :param timeout: Message bar timeout in seconds. 0 is infinite.
    :type timeout: int
    """

    message_bar = qgisiface.messageBar()

    msg_widget = message_bar.createMessage(error_title, error_desciption)

    settings_btn = QtWidgets.QPushButton(msg_widget)
    settings_btn.setText("Settings")
    settings_btn.pressed.connect(open_settings)
    msg_widget.layout().addWidget(settings_btn)

    message_bar.pushWidget(msg_widget, level=Qgis.MessageLevel.Info, duration=timeout)


def open_settings():
    """Opens the QGIS settings panel. The Trends.Earth tab will be selected."""
    qgisiface.showOptionsDialog(qgisiface.mainWindow(), currentPage=conf.OPTIONS_TITLE)


def prepare_area_of_interest(show_errors: bool = True) -> AOI:
    if conf.settings_manager.get_value(conf.Setting.CUSTOM_CRS_ENABLED):
        crs_dst = qgis.core.QgsCoordinateReferenceSystem(
            conf.settings_manager.get_value(conf.Setting.CUSTOM_CRS)
        )
    else:
        crs_dst = qgis.core.QgsCoordinateReferenceSystem("epsg:4326")

    area_of_interest = AOI(crs_dst)
    area_method = conf.settings_manager.get_value(conf.Setting.AREA_FROM_OPTION)
    has_buffer = conf.settings_manager.get_value(conf.Setting.BUFFER_CHECKED)
    is_city = area_method == conf.AreaSetting.COUNTRY_CITY.value
    is_region = area_method == conf.AreaSetting.COUNTRY_REGION.value
    if is_city and not has_buffer:
        if show_errors:
            QtWidgets.QMessageBox.critical(
                None,
                tr_areaofinterest.tr("Buffer required"),
                tr_areaofinterest.tr(
                    "Calculations for cities require a buffer. "
                    "This can be set in the Trends.Earth settings."
                ),
            )
        return None
    elif is_city:
        geojson = get_city_geojson()
        area_of_interest.update_from_geojson(
            geojson=geojson, wrap=False, datatype="point"
        )
    elif is_region:
        geojson, error_msg = validate_country_region()
        if geojson is None:
            if show_errors:
                QtWidgets.QMessageBox.critical(
                    None,
                    tr_areaofinterest.tr("Invalid or missing region"),
                    tr_areaofinterest.tr(
                        error_msg
                        or tr_areaofinterest.tr(
                            "Please select a region in Trends.Earth settings."
                        )
                    ),
                )
            return None
        area_of_interest.update_from_geojson(
            geojson=geojson,
            wrap=False,  # FIXME: add the corresponding setting
        )
    elif area_method == conf.AreaSetting.VECTOR_LAYER.value:
        vector_path, error_msg = validate_vector_path()
        if vector_path is None:
            raise RuntimeError(error_msg)
        area_of_interest.update_from_file(
            f=conf.settings_manager.get_value(conf.Setting.VECTOR_FILE_PATH),
            wrap=False,  # FIXME: add the corresponding setting
        )
    elif area_method == conf.AreaSetting.POINT.value:
        # Area from point
        point_x = conf.settings_manager.get_value(conf.Setting.POINT_X)
        point_y = conf.settings_manager.get_value(conf.Setting.POINT_Y)
        if point_x is None or point_y is None:
            raise RuntimeError(f"Invalid point coordinates: {point_x!r}, {point_y!r}")
        point = qgis.core.QgsPointXY(float(point_x), float(point_y))
        crs_src = qgis.core.QgsCoordinateReferenceSystem("epsg:4326")
        point = qgis.core.QgsCoordinateTransform(
            crs_src, crs_dst, qgis.core.QgsProject.instance()
        ).transform(point)
        geojson = json.loads(qgis.core.QgsGeometry.fromPointXY(point).asJson())
        area_of_interest.update_from_geojson(
            geojson=geojson,
            wrap=False,  # FIXME: add the corresponding setting
            datatype="point",
        )
    else:
        raise RuntimeError("Choose an area of interest")

    is_valid = area_of_interest.isValid()
    if area_of_interest and (area_of_interest.datatype == "unknown" or not is_valid):
        raise RuntimeError("Unable to read area of interest.")

    if has_buffer:
        buffer_size = conf.settings_manager.get_value(conf.Setting.BUFFER_SIZE)
        ret = area_of_interest.buffer(float(buffer_size))
        if not ret:
            raise RuntimeError("Error buffering polygon")

    # Limit processing area to be no greater than 10^7 sq km if using a
    # custom shapefile
    max_area: int = 5e7  # maximum size task the tool supports
    if not is_city and not is_region:
        aoi_area = area_of_interest.get_area() / (1000 * 1000)
        if aoi_area > max_area:
            raise RuntimeError(
                f"The bounding box for the requested area (approximately {aoi_area:.6n}) sq km "
                "is too large. Choose a smaller area to process."
            )
    return area_of_interest


def aoi_from_unit(unit: dict) -> "AOI":
    """
    Build an AOI from a persisted subnational unit dict.

    Resolution order:
      1. stored_geometry_path : a GeoPackage saved to BASE_DIR when the
         unit was first defined
      2. upload_file_path + feature_ids : the original uploaded vector file
      3. layer_id + feature_ids : live QGIS layer
    """
    if conf.settings_manager.get_value(conf.Setting.CUSTOM_CRS_ENABLED):
        crs_dst = qgis.core.QgsCoordinateReferenceSystem(
            conf.settings_manager.get_value(conf.Setting.CUSTOM_CRS)
        )
    else:
        crs_dst = qgis.core.QgsCoordinateReferenceSystem("epsg:4326")

    stored_path = unit.get("stored_geometry_path")
    if stored_path and Path(stored_path).is_file():
        aoi = AOI(crs_dst)
        aoi.update_from_file(f=stored_path, wrap=False)
        return aoi

    feature_ids = unit.get("feature_ids") or []
    upload_path = unit.get("upload_file_path")
    layer = None

    if upload_path and Path(upload_path).is_file():
        layer = qgis.core.QgsVectorLayer(upload_path, "upload_preview", "ogr")
        if not layer.isValid():
            layer = None

    if layer is None:
        layer_id = unit.get("layer_id")

        if not layer_id:
            raise RuntimeError(
                f"Subnational unit '{unit.get('name')}' has no stored geometry, "
                f"no uploaded file, and no layer reference. Please re-open "
                f"the settings and re-add this unit."
            )

        layer = qgis.core.QgsProject.instance().mapLayer(layer_id)
        if layer is None:
            raise RuntimeError(
                f"Layer for subnational unit '{unit.get('name')}' is no longer "
                f"loaded in the QGIS project (id: {layer_id}). Please re-open "
                f"the settings and re-save this unit to store its geometry."
            )

    request = qgis.core.QgsFeatureRequest()
    if feature_ids:
        request.setFilterFids(feature_ids)
    geometries = [
        f.geometry() for f in layer.getFeatures(request) if not f.geometry().isEmpty()
    ]
    if not geometries:
        raise RuntimeError(
            f"No valid features found for subnational unit '{unit.get('name')}'."
        )

    combined = qgis.core.QgsGeometry.unaryUnion(geometries)
    wgs84 = qgis.core.QgsCoordinateReferenceSystem("epsg:4326")
    if layer.crs() != wgs84:
        combined.transform(
            qgis.core.QgsCoordinateTransform(
                layer.crs(), wgs84, qgis.core.QgsProject.instance()
            )
        )
    geojson = json.loads(combined.asJson())

    aoi = AOI(crs_dst)
    aoi.update_from_geojson(geojson=geojson, crs_src="epsg:4326", wrap=False)
    return aoi


# Cache of the most recently prepared area of interest, keyed on the settings
# that define it. Returning a single shared AOI instance for a given set of region settings
# lets the per-instance overlap cache be reused across calls. The cache automatically
# refresheswhen any region setting changes because the key changes.
_aoi_cache_key: tuple | None = None
_aoi_cache_value: typing.Optional["AOI"] = None


def _current_aoi_settings_key() -> tuple:
    """Return a hashable key capturing the settings that define the AOI."""
    sm = conf.settings_manager
    return (
        sm.get_value(conf.Setting.AREA_FROM_OPTION),
        sm.get_value(conf.Setting.BUFFER_CHECKED),
        sm.get_value(conf.Setting.BUFFER_SIZE),
        sm.get_value(conf.Setting.COUNTRY_ID),
        sm.get_value(conf.Setting.REGION_ID),
        sm.get_value(conf.Setting.CITY_ID),
        sm.get_value(conf.Setting.VECTOR_FILE_PATH),
        sm.get_value(conf.Setting.POINT_X),
        sm.get_value(conf.Setting.POINT_Y),
        sm.get_value(conf.Setting.CUSTOM_CRS_ENABLED),
        sm.get_value(conf.Setting.CUSTOM_CRS),
    )


def invalidate_aoi_cache() -> None:
    """Clear the cached area of interest, forcing a rebuild on next request."""
    global _aoi_cache_key, _aoi_cache_value
    _aoi_cache_key = None
    _aoi_cache_value = None


def try_prepare_area_of_interest(use_cache: bool = True) -> typing.Optional["AOI"]:
    """
    Safe wrapper for prepare_area_of_interest() that returns None instead of
    raising exceptions when no valid area of interest is configured.

    Use this when you want to gracefully handle the case where no region
    is selected, rather than showing an error to the user.

    The result is cached and keyed on the region-defining settings so that
    repeated calls (e.g. while populating many combo boxes) reuse a single AOI
    instance. Pass ``use_cache=False`` to bypass the cache.

    Returns:
        AOI object if valid, None if not configured or invalid.
    """
    global _aoi_cache_key, _aoi_cache_value

    if use_cache:
        try:
            key = _current_aoi_settings_key()
        except Exception:  # noqa: BLE001
            key = None
        if key is not None and key == _aoi_cache_key and _aoi_cache_value is not None:
            return _aoi_cache_value

    try:
        aoi = prepare_area_of_interest(show_errors=False)
    except download.BoundaryLoadError as exc:
        log(str(exc), level=Qgis.MessageLevel.Warning)
        aoi = None
    except (RuntimeError, ValueError):
        aoi = None

    if use_cache and aoi is not None:
        try:
            _aoi_cache_key = _current_aoi_settings_key()
            _aoi_cache_value = aoi
        except Exception:  # noqa: BLE001
            _aoi_cache_key = None
            _aoi_cache_value = None

    return aoi


def try_get_aoi_geometry() -> qgis.core.QgsGeometry | None:
    """
    Safe wrapper that returns the AOI geometry or None if not available.

    Use this when you need the geometry and want to handle the no-region
    case gracefully.

    Returns:
        QgsGeometry if valid AOI exists, None otherwise.
    """
    aoi = try_prepare_area_of_interest()
    if aoi is None:
        return None

    geom = aoi.get_unary_geometry()
    if geom is None or not geom.isGeosValid():
        return None

    return geom


_INSIDE_REGION_SIMPLIFY_TOLERANCE = 0.001

_region_shape_cache_key: str | None = None
_region_shape_cache_value: qgis.core.QgsGeometry | None = None


def region_signature() -> str:
    """
    Short fingerprint of the settings that define the region of interest.

    Values derived from the region (e.g. how much of a unit is inside it) are
    stored together with this and recomputed when it changes.
    """
    return hashlib.md5(
        repr(_current_aoi_settings_key()).encode("utf-8"), usedforsecurity=False
    ).hexdigest()


def _simplified_valid(geometry: qgis.core.QgsGeometry) -> qgis.core.QgsGeometry:
    simplified = geometry.simplify(_INSIDE_REGION_SIMPLIFY_TOLERANCE)
    if simplified.isNull() or simplified.isEmpty():
        simplified = geometry
    if not simplified.isGeosValid():
        simplified = simplified.makeValid()
    return simplified


def _region_shape() -> qgis.core.QgsGeometry | None:
    """The region's real outline (not its bounding box), simplified and cached."""
    global _region_shape_cache_key, _region_shape_cache_value

    key = region_signature()
    if key == _region_shape_cache_key:
        return _region_shape_cache_value

    shape = try_get_aoi_geometry()
    if shape is not None:
        shape = _simplified_valid(shape)

    _region_shape_cache_key = key
    _region_shape_cache_value = shape
    return shape


def percent_inside_region(unit_geometry: qgis.core.QgsGeometry) -> float | None:
    """
    Share, from 0 to 100, of a unit's area (``unit_geometry`` in WGS84) that lies
    inside the region of interest.

    Returns None if no region of interest is set or the unit has no area.
    """
    if unit_geometry is None or unit_geometry.isNull() or unit_geometry.isEmpty():
        return None

    region = _region_shape()
    if region is None:
        return None

    unit = _simplified_valid(unit_geometry)
    inside = unit.intersection(region)

    wgs84 = qgis.core.QgsCoordinateReferenceSystem("EPSG:4326")
    distance_area = qgis.core.QgsDistanceArea()
    distance_area.setSourceCrs(
        wgs84, qgis.core.QgsProject.instance().transformContext()
    )
    distance_area.setEllipsoid("WGS84")

    unit_area = distance_area.measureArea(unit)
    if unit_area <= 0:
        return None

    inside_area = (
        0.0
        if inside.isNull() or inside.isEmpty()
        else distance_area.measureArea(inside)
    )
    return max(0.0, min(100.0, inside_area / unit_area * 100.0))


class UnitOverlap(typing.NamedTuple):
    """Two overlapping units, as positions in the unit list (first < second)."""

    first: int
    second: int
    area_km2: float
    pct_of_smaller: float


def find_unit_overlaps(units: list[dict]) -> list[UnitOverlap]:
    """
    Return the pairs of subnational units whose polygons overlap by more than
    UNIT_OVERLAP_TOLERANCE_PCT of the smaller unit.
    """
    distance_area = qgis.core.QgsDistanceArea()
    distance_area.setSourceCrs(
        qgis.core.QgsCoordinateReferenceSystem("EPSG:4326"),
        qgis.core.QgsProject.instance().transformContext(),
    )
    distance_area.setEllipsoid("WGS84")

    shapes = []
    for index, unit in enumerate(units):
        try:
            layer = aoi_from_unit(unit).get_layer_wgs84()
            parts = [f.geometry().makeValid() for f in layer.getFeatures()]
        except RuntimeError as e:
            log(f"Could not check unit '{unit.get('name')}' for overlaps: {e}")
            continue
        geometry = qgis.core.QgsGeometry.unaryUnion(parts)
        area = 0.0 if geometry.isEmpty() else distance_area.measureArea(geometry)
        if area > 0:
            shapes.append((index, geometry, area))

    overlaps = []
    for n, (first, geometry_a, area_a) in enumerate(shapes):
        for second, geometry_b, area_b in shapes[n + 1 :]:
            if not geometry_a.boundingBox().intersects(geometry_b.boundingBox()):
                continue
            shared = geometry_a.intersection(geometry_b)
            if shared.isEmpty():
                continue
            shared_area = distance_area.measureArea(shared)
            pct = shared_area / min(area_a, area_b) * 100.0
            if pct > UNIT_OVERLAP_TOLERANCE_PCT:
                overlaps.append(UnitOverlap(first, second, shared_area / 1e6, pct))
    return overlaps


def describe_unit_overlaps(units: list[dict], overlaps: list[UnitOverlap]) -> str:
    """List the overlaps and explain how the overlapping area is handled."""
    listing = "\n".join(
        tr_areaofinterest.tr(
            "• '{}' and '{}': {:,.1f} km2 ({:.1f}% of the smaller unit)"
        ).format(
            units[overlap.first].get("name"),
            units[overlap.second].get("name"),
            overlap.area_km2,
            overlap.pct_of_smaller,
        )
        for overlap in overlaps[:MAX_LISTED_OVERLAPS]
    )
    if len(overlaps) > MAX_LISTED_OVERLAPS:
        listing += "\n" + tr_areaofinterest.tr("• and {} more").format(
            len(overlaps) - MAX_LISTED_OVERLAPS
        )
    return tr_areaofinterest.tr(
        "The following subnational units overlap:\n\n{}\n\n"
        "Sub-indicators are calculated separately for each unit, so the "
        "overlapping area is included in the results of both units.\n\n"
        "The combined SDG 15.3.1 summary counts the overlap once, using the "
        "unit lower in the unit list, or the other where it has no data."
    ).format(listing)


def get_aligned_output_bounds(f, wkt_bounding_boxes):
    out = []
    for wkt in wkt_bounding_boxes:
        # Compute the pixel-aligned bounding box (slightly larger than
        # aoi).
        # Use this to set bounds in vrt files in order to keep the
        # pixels aligned with the chosen layer
        geom = ogr.CreateGeometryFromWkt(wkt)
        (minx, maxx, miny, maxy) = geom.GetEnvelope()
        gt = gdal.Open(f).GetGeoTransform()
        left = minx - (minx - gt[0]) % gt[1]
        right = maxx + (gt[1] - ((maxx - gt[0]) % gt[1]))
        bottom = miny + (gt[5] - ((miny - gt[3]) % gt[5]))
        top = maxy - (maxy - gt[3]) % gt[5]
        out.append([left, bottom, right, top])
    return out


def _transform_layer(lyr, crs_dst, datatype="polygon", wrap=False):
    # Transform CRS of a layer while optionally wrapping geometries
    # across the 180th meridian
    log(
        f'Transforming layer from "{lyr.crs().toProj()}" to "{crs_dst.toProj()}". Wrap is {wrap}. Datatype is {datatype}.'
    )

    crs_src_string = lyr.crs().toProj()
    if wrap:
        if not lyr.crs().isGeographic():
            QtWidgets.QMessageBox.critical(
                None,
                tr_areaofinterest.tr("Error"),
                tr_areaofinterest.tr(
                    "Error - layer is not in a geographic coordinate system. "
                    "Cannot wrap layer across 180th meridian."
                ),
            )
            log(
                f'Can\'t wrap layer in non-geographic coordinate system: "{crs_src_string}"'
            )
            return None
        crs_src_string = crs_src_string + " +lon_wrap=180"
    crs_src = qgis.core.QgsCoordinateReferenceSystem()
    crs_src.createFromProj(crs_src_string)
    t = qgis.core.QgsCoordinateTransform(
        crs_src, crs_dst, qgis.core.QgsProject.instance()
    )

    l_w = qgis.core.QgsVectorLayer(
        f"{datatype}?crs=proj4:{crs_dst.toProj()}",
        "calculation boundary (transformed)",
        "memory",
    )
    feats = []
    for f in lyr.getFeatures():
        geom = f.geometry()
        if wrap:
            n = 0
            p = geom.vertexAt(n)
            # Note vertexAt returns QgsPointXY(0, 0) on error
            while p != qgis.core.QgsPointXY(0, 0):
                if p.x() < 0:
                    geom.moveVertex(p.x() + 360, p.y(), n)
                n += 1
                p = geom.vertexAt(n)
        geom.transform(t)
        f.setGeometry(geom)
        feats.append(f)
    l_w.dataProvider().addFeatures(feats)
    l_w.commitChanges()
    if not l_w.isValid():
        log(
            f'Error transforming layer from "{crs_src_string}" to "{crs_dst.toProj()}" (wrap is {wrap})'
        )
        return None
    else:
        return l_w
