import datetime as dt
import json
import os
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from osgeo import gdal, osr
from qgis.core import (
    QgsApplication,
    QgsFillSymbol,
    QgsLayoutItemMap,
    QgsMapRendererSequentialJob,
    QgsMapSettings,
    QgsPrintLayout,
    QgsProcessingException,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSignalBlocker, QSize
from qgis.PyQt.QtGui import QColor

app = QgsApplication.instance()
if app is None:
    app = QgsApplication([], False)
    app.initQgis()

from te_schemas.jobs import JobStatus

from LDMP.jobs.manager import job_manager
from LDMP.jobs.models import Job
from LDMP.processing_provider.report import ReportTaskContextAlgorithm
from LDMP.reports.generator import (
    ReportGeneratorManager,
    ReportProcessHandlerTask,
    ReportTaskProcessor,
)
from LDMP.reports.mvc import DatasetReportHandler


def polygon(x1, y1, x2, y2):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]]],
                },
            }
        ],
    }


class ReportAOITests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.jobs = [
            SimpleNamespace(
                id=uuid.uuid4(), params={"report_aoi": polygon(1, 1, 4, 4)}
            ),
            SimpleNamespace(
                id=uuid.uuid4(), params={"report_aoi": polygon(6, 6, 9, 9)}
            ),
        ]
        config = SimpleNamespace(template_info=Mock(), output_options=Mock())
        self.ctx = SimpleNamespace(
            jobs=self.jobs, report_configuration=config, root_report_dir=self.directory
        )
        self.project = QgsProject()
        self.processor = ReportTaskProcessor(self.ctx, self.project)
        self.enterContext(
            patch(
                "LDMP.reports.generator.build_report_paths",
                return_value=(self.directory, {}),
            )
        )

    def tearDown(self):
        self.processor._layout = None
        self.processor._job_masks.clear()
        self.processor._basemap_layers.clear()
        self.project.clear()

    def render(self, layer):
        settings = QgsMapSettings()
        settings.setLayers([layer])
        settings.setDestinationCrs(layer.crs())
        settings.setExtent(QgsRectangle(0, 0, 10, 10))
        settings.setOutputSize(QSize(100, 100))
        settings.setBackgroundColor(QColor("white"))
        job = QgsMapRendererSequentialJob(settings)
        job.start()
        job.waitForFinished()
        return job.renderedImage()

    def test_per_job_masks_render_and_survive_project_reload(self):
        self.assertTrue(self.processor._create_job_masks())
        first = self.processor._job_masks[self.jobs[0].id]
        second = self.processor._job_masks[self.jobs[1].id]
        first_image, second_image = self.render(first), self.render(second)
        # (2, 2) is in only the first AOI; (8, 8) only in the second.
        self.assertEqual(first_image.pixelColor(20, 80), QColor("white"))
        self.assertNotEqual(second_image.pixelColor(20, 80), QColor("white"))
        self.assertNotEqual(first_image.pixelColor(80, 20), QColor("white"))
        self.assertEqual(second_image.pixelColor(80, 20), QColor("white"))

        layout = QgsPrintLayout(self.project)
        layout.setName("report")
        map_item = QgsLayoutItemMap(layout)
        map_item.setId("map")
        map_item.setFollowVisibilityPreset(True)
        layout.addLayoutItem(map_item)
        self.processor._layout = layout
        self.processor._refresh_map_legends = Mock()
        # Use the other real layer as a stand-in to test the layer set.
        self.processor._update_map_items(["map"], second, self.jobs[0])
        self.assertEqual(map_item.layers(), [first, second])
        self.assertFalse(map_item.followVisibilityPreset())
        self.assertTrue(map_item.keepLayerSet())
        self.assertTrue(self.project.layoutManager().addLayout(layout))

        project_path = str(Path(self.directory) / "report.qgs")
        self.assertTrue(self.project.write(project_path))
        restored = QgsProject()
        self.assertTrue(restored.read(project_path))
        restored_mask = next(
            layer
            for layer in restored.mapLayers().values()
            if layer.name() == first.name()
        )
        self.assertTrue(restored_mask.isValid())
        restored_map = restored.layoutManager().layoutByName("report").itemById("map")
        self.assertEqual(restored_map.layers()[0].id(), restored_mask.id())
        self.assertTrue(restored_map.keepLayerSet())
        self.assertEqual(self.render(restored_mask).pixelColor(20, 80), QColor("white"))
        self.assertNotEqual(
            self.render(restored_mask).pixelColor(80, 20), QColor("white")
        )

    def test_missing_or_invalid_aoi_fails(self):
        for value in (None, {}, polygon(1, 1, 1, 1)):
            with self.subTest(value=value):
                self.jobs[0].params["report_aoi"] = value
                self.assertFalse(self.processor._create_job_masks())
                self.assertTrue(self.processor.messages)

    def test_mask_preserves_multiple_features_and_holes(self):
        area = polygon(1, 1, 5, 5)
        area["features"][0]["geometry"]["coordinates"].append(
            [[2, 2], [2, 3], [3, 3], [3, 2], [2, 2]]
        )
        area["features"].extend(polygon(7, 7, 9, 9)["features"])
        self.jobs[0].params["report_aoi"] = area
        self.assertTrue(self.processor._create_job_masks())
        image = self.render(self.processor._job_masks[self.jobs[0].id])
        self.assertEqual(image.pixelColor(15, 85), QColor("white"))
        self.assertNotEqual(image.pixelColor(25, 75), QColor("white"))
        self.assertEqual(image.pixelColor(80, 20), QColor("white"))
        self.assertNotEqual(image.pixelColor(60, 40), QColor("white"))

    def test_basemap_renders_above_mask_and_mask_above_raster(self):
        self.assertTrue(self.processor._create_job_masks())
        raster_path = str(Path(self.directory) / "dataset.tif")
        dataset = gdal.GetDriverByName("GTiff").Create(raster_path, 10, 10, 1)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(4326)
        dataset.SetProjection(crs.ExportToWkt())
        dataset.SetGeoTransform((0, 1, 0, 10, 0, -1))
        dataset.GetRasterBand(1).Fill(50)
        dataset = None
        raster = QgsRasterLayer(raster_path, "dataset")
        self.assertTrue(raster.isValid())

        base_path = Path(self.directory) / "basemap.geojson"
        base_path.write_text(json.dumps(polygon(7, 7, 9, 9)))
        basemap = QgsVectorLayer(str(base_path), "basemap", "ogr")
        basemap.renderer().setSymbol(
            QgsFillSymbol.createSimple({"color": "255,0,0,255", "outline_style": "no"})
        )
        self.project.addMapLayers([raster, basemap])
        self.processor._basemap_layers = [basemap]
        layout = QgsPrintLayout(self.project)
        map_item = QgsLayoutItemMap(layout)
        map_item.setId("map")
        layout.addLayoutItem(map_item)
        self.processor._layout = layout
        self.processor._refresh_map_legends = Mock()
        self.processor._update_map_items(["map"], raster, self.jobs[0])

        settings = QgsMapSettings()
        settings.setLayers(map_item.layers())
        settings.setDestinationCrs(raster.crs())
        settings.setExtent(QgsRectangle(0, 0, 10, 10))
        settings.setOutputSize(QSize(100, 100))
        job = QgsMapRendererSequentialJob(settings)
        job.start()
        job.waitForFinished()
        image = job.renderedImage()
        self.assertEqual(image.pixelColor(80, 20), QColor("red"))
        self.assertEqual(image.pixelColor(60, 40), QColor(233, 233, 233))
        self.assertNotEqual(image.pixelColor(20, 80), QColor(233, 233, 233))

    def test_local_submission_persists_aoi_in_job_metadata(self):
        aoi = Mock()
        aoi.get_geojson.return_value = polygon(1, 1, 4, 4)
        with (
            patch("LDMP.jobs.manager.models.get_job_local_script", return_value=None),
            patch.object(job_manager, "write_job_metadata_file") as write,
            patch.object(job_manager, "_update_known_jobs_with_newly_submitted_job"),
            patch.object(job_manager, "process_local_job"),
        ):
            job_manager.submit_local_job(
                {"task_name": "test", "task_notes": ""}, "test", aoi
            )
        saved_job = write.call_args.args[0]
        restored = Job.Schema().loads(Job.Schema().dumps(saved_job))
        self.assertEqual(restored.params["report_aoi"], aoi.get_geojson.return_value)

    def test_remote_submission_sends_and_persists_actual_aoi(self):
        aoi = Mock()
        aoi.get_geojson.return_value = polygon(1, 1, 4, 4)
        job = Job(
            id=uuid.uuid4(),
            params={},
            progress=0,
            start_date=dt.datetime.now(dt.UTC),
            status=JobStatus.PENDING,
        )
        schema = Mock()
        schema.load.return_value = job
        with (
            patch.object(
                job_manager.api_client, "call_api", return_value={"data": {}}
            ) as api,
            patch("LDMP.jobs.manager._get_job_schema", return_value=schema),
            patch("LDMP.jobs.manager.set_results_extents"),
            patch.object(job_manager, "write_job_metadata_file"),
            patch.object(job_manager, "_update_known_jobs_with_newly_submitted_job"),
            QSignalBlocker(job_manager),
        ):
            result = job_manager.submit_remote_job(
                {"task_name": "test", "task_notes": ""}, uuid.uuid4(), aoi
            )
        self.assertEqual(result.params["report_aoi"], aoi.get_geojson.return_value)
        self.assertEqual(
            api.call_args.args[2]["report_aoi"], aoi.get_geojson.return_value
        )
        json.dumps(api.call_args.args[2])

    def test_missing_aoi_rejects_submission_with_warning(self):
        self.jobs[0].params = {}
        manager = Mock()
        manager.tr.side_effect = lambda text: text
        with patch.object(job_manager, "ensure_params_loaded"):
            result = ReportGeneratorManager.process_report_task(manager, self.ctx)
        self.assertFalse(result)
        self.assertIn(
            "Area of interest", manager._push_warning_message.call_args.args[0]
        )

    def test_automatic_reports_skip_missing_aoi_without_warning(self):
        self.jobs[0].params = {}
        with (
            patch("LDMP.reports.mvc.report_generator_manager") as manager,
            patch("LDMP.reports.mvc.log") as log,
            patch.object(job_manager, "ensure_params_loaded"),
        ):
            manager.is_task_running.return_value = False
            manager.is_task_overrun.return_value = False
            handler = SimpleNamespace(
                _job=self.jobs[0],
                _rpt_task_ctx=self.ctx,
                _regenerate_report=True,
                check_job_report_status=Mock(),
            )
            self.assertFalse(DatasetReportHandler.generate_report(handler))
            manager.process_report_task.assert_not_called()
            log.assert_called_once()

            self.jobs[0].params["report_aoi"] = polygon(1, 1, 4, 4)
            manager.process_report_task.return_value = True
            self.assertTrue(DatasetReportHandler.generate_report(handler))
            manager.process_report_task.assert_called_once_with(self.ctx)

    def test_remote_refresh_preserves_lazily_loaded_aoi(self):
        area = polygon(1, 1, 4, 4)
        local = SimpleNamespace(
            params={}, task_name="", task_notes="", local_context=None
        )
        remote = SimpleNamespace(
            params={}, task_name="", task_notes="", local_context=None
        )

        def load_params(job):
            job.params = {"report_aoi": area}
            return True

        pending = []
        with patch.object(job_manager, "ensure_params_loaded", side_effect=load_params):
            job_manager.update_job_from_remote(remote, local, deferred_writes=pending)
        self.assertEqual(remote.params["report_aoi"], area)
        self.assertEqual(pending, [remote])

    def test_processing_failure_raises_instead_of_reporting_success(self):
        path = Path(self.directory) / "context.json"
        path.write_text("{}")
        algorithm = ReportTaskContextAlgorithm()
        feedback = Mock()
        feedback.isCanceled.return_value = False
        context = Mock()
        context.project.return_value = self.project
        task_context = Mock()
        with (
            patch.object(algorithm, "parameterAsFile", return_value=str(path)),
            patch("LDMP.processing_provider.report.ReportTaskContext.Schema") as schema,
            patch("LDMP.processing_provider.report.ReportTaskProcessor") as processor,
            patch.object(algorithm, "save_log_file") as save_log,
        ):
            schema.return_value.load.return_value = task_context
            processor.return_value.run.return_value = False
            with self.assertRaises(QgsProcessingException):
                algorithm.processAlgorithm({}, context, feedback)
        save_log.assert_called_once()

    def test_subprocess_uses_active_plugin_path_and_logs_startup_errors(self):
        context_path = str(Path(self.directory) / "report.json")
        executable = str(Path(self.directory) / "qgis_process")
        Path(executable).touch()
        task = ReportProcessHandlerTask(context_path, executable, "test")
        process = Mock(returncode=1)
        process.poll.return_value = 1

        def start_process(args, **kwargs):
            kwargs["stdout"].write("Algorithm trendsearth:reporttask not found!\n")
            return process

        with (
            patch.dict(os.environ, {"QGIS_PLUGINPATH": "existing-plugins"}),
            patch(
                "LDMP.reports.generator.FileUtils.plugin_dir",
                return_value="/active/LDMP",
            ),
            patch(
                "LDMP.reports.generator.subprocess.Popen", side_effect=start_process
            ) as start,
            patch("LDMP.reports.generator.log") as log,
        ):
            self.assertFalse(task.run())

        self.assertEqual(
            start.call_args.kwargs["env"]["QGIS_PLUGINPATH"],
            os.pathsep.join(["/active", "existing-plugins"]),
        )
        self.assertEqual(start.call_args.kwargs["stderr"], subprocess.STDOUT)
        process_log = Path(self.directory) / "report.process.log"
        self.assertIn(
            "Algorithm trendsearth:reporttask not found", process_log.read_text()
        )
        self.assertIn(str(process_log), log.call_args.args[0])
