import importlib
import json
import os
import subprocess
import sys
import tempfile
import typing
from pathlib import Path

import qgis.core
from osgeo import gdal
from qgis.core import Qgis
from qgis.PyQt import QtGui, QtWidgets
from qgis.PyQt.QtCore import QCoreApplication

from .jobs import manager
from .jobs.models import Job
from .logger import log
from .reports.models import slugify


def push_message(msg_bar, title: str, text: str, level=0, duration: int = 5):
    """
    Cross-version wrapper for QgsMessageBar.pushMessage().
    """
    try:
        qgis_level = Qgis.MessageLevel(level)
    except (TypeError, ValueError):
        qgis_level = level
    msg_bar.pushMessage(title, text, qgis_level, duration)


def utc_to_local(utc_dt):
    return utc_dt.astimezone(tz=None)


def compute_features_area_km2(
    layer: typing.Optional[qgis.core.QgsVectorLayer],
    feature_ids: typing.Optional[typing.Sequence[int]],
) -> float:
    """
    Compute the ellipsoidal area, in square kilometers, of the union of the
    given features on the given layer.
    """
    if layer is None or not feature_ids:
        return 0.0

    request = qgis.core.QgsFeatureRequest().setFilterFids(list(feature_ids))
    geometries = [
        feature.geometry()
        for feature in layer.getFeatures(request)
        if not feature.geometry().isEmpty()
    ]

    if not geometries:
        return 0.0

    combined_geometry = qgis.core.QgsGeometry.unaryUnion(geometries)

    distance_area = qgis.core.QgsDistanceArea()
    distance_area.setEllipsoid(qgis.core.QgsProject.instance().ellipsoid())
    distance_area.setSourceCrs(
        layer.crs(), qgis.core.QgsProject.instance().transformContext()
    )
    area_m2 = distance_area.measureArea(combined_geometry)

    return distance_area.convertAreaMeasurement(
        area_m2, qgis.core.QgsUnitTypes.AreaSquareKilometers
    )


def geojsons_envelope(geojsons) -> tuple[float, float, float, float] | None:
    """
    Return (min_x, min_y, max_x, max_y) over all coordinates of a GeoJSON
    geometry list (or its JSON string), or None if there are none.
    """
    if isinstance(geojsons, str):
        try:
            geojsons = json.loads(geojsons)
        except ValueError:
            return None

    xs, ys = [], []

    def _walk(coords):
        if coords and isinstance(coords[0], (int, float)):
            xs.append(coords[0])
            ys.append(coords[1])
        else:
            for c in coords or []:
                _walk(c)

    for geometry in geojsons or []:
        if isinstance(geometry, dict):
            _walk(geometry.get("coordinates"))

    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def features_geometry_wgs84(
    layer: qgis.core.QgsVectorLayer | None,
    feature_ids: typing.Sequence[int] | None,
) -> qgis.core.QgsGeometry | None:
    """
    Union of the given features of a layer, in WGS84, or None if there are none.
    """
    if layer is None or not feature_ids:
        return None

    request = qgis.core.QgsFeatureRequest().setFilterFids(list(feature_ids))
    geometries = [
        feature.geometry()
        for feature in layer.getFeatures(request)
        if not feature.geometry().isEmpty()
    ]
    if not geometries:
        return None

    combined = qgis.core.QgsGeometry.unaryUnion(geometries)
    wgs84 = qgis.core.QgsCoordinateReferenceSystem("EPSG:4326")
    if layer.crs() != wgs84:
        combined.transform(
            qgis.core.QgsCoordinateTransform(
                layer.crs(), wgs84, qgis.core.QgsProject.instance()
            )
        )
    return combined


def load_object(python_path: str) -> typing.Any:
    module_path, object_name = python_path.rpartition(".")[::2]
    loaded_module = importlib.import_module(module_path)
    return getattr(loaded_module, object_name)


def save_vrt(source_path: Path, source_band_index: int) -> str:
    with tempfile.NamedTemporaryFile(suffix=".vrt", delete=False) as temporary_file:
        temporary_path = temporary_file.name
    ds = gdal.BuildVRT(temporary_path, str(source_path), bandList=[source_band_index])
    if ds is None:
        raise RuntimeError(
            f"Failed to create VRT for band {source_band_index} from {source_path}"
        )
    ds.FlushCache()
    ds = None
    return temporary_file.name


def maybe_add_image_to_sheet(image_filename: str, sheet, place="H1"):
    from openpyxl.drawing.image import Image

    try:
        image_path = Path(__file__).parent / "data" / image_filename
        logo = Image(image_path)
        sheet.add_image(logo, place)
    except ImportError:
        # add_image will fail on computers without PIL installed (this will be
        # an issue on some Macs, likely others). it is only used here to add
        # our logo, so no big deal.
        pass


def delete_dataset(job: Job) -> int:
    message_box = QtWidgets.QMessageBox()

    separator = "_"
    name_fragments = []
    if job.task_name:
        name_fragments.append(job.task_name)
    if job.script and job.script.name:
        name_fragments.append(job.script.name)
    if job.local_context.area_of_interest_name:
        name_fragments.append(job.local_context.area_of_interest_name)
    if job.start_date:
        try:
            if hasattr(job.start_date, "strftime"):
                name_fragments.append(job.start_date.strftime("%Y%m%d%H%M"))
        except (AttributeError, ValueError, TypeError):
            pass  # Skip date if it can't be formatted
    name_fragments.append(str(job.id))
    message_box.setText(
        f"You are about to delete job {separator.join(name_fragments)!r}"
    )
    message_box.setInformativeText("Confirm?")
    message_box.setStandardButtons(
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel
    )
    message_box.setDefaultButton(QtWidgets.QMessageBox.Cancel)
    message_box.setIcon(QtWidgets.QMessageBox.Information)
    result = QtWidgets.QMessageBox.Res = message_box.exec()
    if result == QtWidgets.QMessageBox.Yes:
        # Remove layers for all results (handles both single and list results)
        if job.results is not None:
            results_list = (
                job._get_results_list()
                if hasattr(job, "_get_results_list")
                else [job.results]
            )
            for res in results_list:
                if hasattr(res, "uri") and res.uri:
                    remove_layer_from_qgis(res.uri)

        manager.job_manager.delete_job(job)
    return result


def remove_layer_from_qgis(path: Path):
    project = qgis.core.QgsProject.instance()
    for layer_id in project.mapLayers():
        layer = project.mapLayer(layer_id)
        layer_source = Path(layer.source()).absolute()
        if layer_source == path:
            project.removeMapLayer(layer_id)
            break


def qgis_bin_dir() -> str:
    """
    Returns the directory containing qgis' scripts and executables depending
    on the platform. Returns an empty string if the path cannot be
    determined.
    """
    app = qgis.core.QgsApplication.instance()
    platform_name = sys.platform
    lib_path = app.libexecPath()
    rt_path = ""
    warning, _ = qgis.core.Qgis.Warning, qgis.core.Qgis.Info
    msg = "QGIS 'bin' directory could not be determined."

    if platform_name == "win32":
        rt_path, sep, _sub_path = lib_path.partition("apps")
        if not sep:
            log(msg, warning)
            return ""

    elif platform_name == "darwin":
        macos_path = lib_path.rstrip("/")
        if os.path.isdir(macos_path):
            return macos_path
        log(msg, warning)
        return ""

    elif platform_name in ("linux", "freebsd"):
        qgis_executable_path = QCoreApplication.applicationFilePath()
        rt_path = os.path.dirname(qgis_executable_path)
        log(f"QGIS executable path: {rt_path}", warning)
        return rt_path
        # rt_path =  "/usr/"

    if rt_path:
        return f"{rt_path}bin"

    return rt_path


def qgis_exec_path() -> str:
    """
    Returns the absolute path to the main QGIS executable otherwise an
    empty string if the installation path could not be determined.
    """
    rt_bin_dir = qgis_bin_dir()
    if not rt_bin_dir:
        log("QGIS installation not found.", qgis.core.Qgis.Warning)
        return ""

    platform_name = sys.platform
    if platform_name == "win32":
        exec_name = "qgis-bin.exe"
    else:
        exec_name = "qgis"

    return f"{rt_bin_dir}/{exec_name}"


def open_qgis_project(project_path: str) -> bool:
    """
    Opens a qgs or qgz project in the current QGIS instance. Returns True
    if succeeded, else False if the project path does not exist.
    """
    warning = qgis.core.Qgis.Warning

    exec_path = qgis_exec_path()
    if not exec_path or not os.path.isabs(exec_path) or not os.path.isfile(exec_path):
        log("Cannot open project. QGIS executable not found.", warning)
        return False

    project_path = os.path.abspath(project_path)
    if not os.path.exists(project_path):
        log(f"QGIS project '{project_path}' does not exist.", warning)
        return False

    params = [exec_path, "--project", project_path]
    # The executable comes from the active QGIS installation; argv is fixed.
    subprocess.Popen(params)  # nosec B603

    return True


def qgis_process_path() -> str:
    """
    Use heuristic approach in determining the location of the
    'qgis_process' program (or script in Windows). Returns an
    empty string if platform is not supported or if the program
    (or script) could not be found.
    """
    platform_name = sys.platform
    warning, _ = qgis.core.Qgis.Warning, qgis.core.Qgis.Info
    proc_script_path = ""

    rt_bin_dir = qgis_bin_dir()
    if not rt_bin_dir:
        log("QGIS installation not found.", warning)
        return ""

    if platform_name == "win32":
        proc_scripts = [
            "qgis_process-qgis.bat",
            "qgis_process-qgis-dev.bat",
            "qgis_process-qgis-ltr.bat",
        ]
        for pc in proc_scripts:
            proc_script_path = f"{rt_bin_dir}/{pc}"
            if os.path.exists(proc_script_path):
                break

    elif platform_name == "darwin" or platform_name in ("linux", "freebsd"):
        proc_script_path = f"{rt_bin_dir}/qgis_process"

    if not proc_script_path:
        log("Unable to determine the system platform.", warning)
        return ""

    if not os.path.exists(proc_script_path):
        log("QGIS processing program/script not found.", warning)
        return ""

    # Check execution permissions
    if not os.access(proc_script_path, os.X_OK):
        log(f"User does not have execute permission for '{proc_script_path}'.")
        return ""

    return proc_script_path


class FileUtils:
    """
    Provides functionality for commonly used file-related operations.
    """

    @staticmethod
    def plugin_dir() -> str:
        return os.path.join(os.path.dirname(os.path.realpath(__file__)))

    @staticmethod
    def report_templates_dir() -> str:
        return os.path.normpath(f"{FileUtils.plugin_dir()}/data/reports")

    @staticmethod
    def project_path_from_report_task(report_task, root_output_dir: str) -> str:
        task_name = slugify(report_task.display_name())
        # Get QGIS project path from the corresponding report path
        return f"{root_output_dir}/{task_name}.qgz"

    @staticmethod
    def open_project(report_task, root_output_dir: str) -> bool:
        """
        Opens a project from a report task process. True if the operation
        succeeded, else False.
        """
        proj_path = FileUtils.project_path_from_report_task(
            report_task, root_output_dir
        )
        return open_qgis_project(proj_path)

    @staticmethod
    def get_icon(icon_name: str) -> QtGui.QIcon:
        # Assumes icon_name includes the file extension.
        icon_path = os.path.normpath(f"{FileUtils.plugin_dir()}/icons/{icon_name}")

        if not os.path.exists(icon_path):
            return QtGui.QIcon()

        return QtGui.QIcon(icon_path)

    @staticmethod
    def get_icon_pixmap(icon_name: str) -> QtGui.QPixmap:
        """
        Returns icon as a QPixmap object.
        """
        icon_path = os.path.normpath(f"{FileUtils.plugin_dir()}/icons/{icon_name}")

        if not os.path.exists(icon_path):
            return QtGui.QPixmap()

        im = QtGui.QImage(icon_path)
        return QtGui.QPixmap.fromImage(im)

    @staticmethod
    def te_logo_path() -> str:
        """
        Returns the paths to the trends earth logo in the plugin directory.
        """
        logo_file_name = "trends_earth_logo_bl_small.png"
        return f"{FileUtils.plugin_dir()}/icons/{logo_file_name}"
