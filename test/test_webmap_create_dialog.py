"""Creation workflow tests."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from osgeo import gdal, ogr, osr
from qgis.core import (
    QgsApplication,
    QgsColorRampShader,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.PyQt import QtCore, QtGui, QtWidgets
from qgis.PyQt.QtTest import QTest
from te_schemas.results import (
    URI,
    Band,
    DataType,
    Raster,
    RasterFileType,
    RasterResults,
    VectorResults,
)

from LDMP.webmap_create_dialog import (
    CreateWebmapDialog,
    _LayerOptions,
    _PrepareTask,
    _PublishTask,
    _raster_style,
    _validate_style,
    _vector_style,
)
from LDMP.webmap_sharing import ShareError

PUBLISHED = {
    "id": "live",
    "title": "Live",
    "state": "ready",
    "ready_at": "2026-01-01T00:00:00Z",
    "expires_at": "2026-01-08T00:00:00Z",
    "update_state": "idle",
}


class TestWebmapPublication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def snapshots(self):
        return [
            {
                "path": "/snapshot.tif",
                "declaration": {"name": "raster", "size_bytes": 3},
            },
            {
                "path": "/snapshot.pmtiles",
                "declaration": {"name": "vector", "size_bytes": 2},
            },
        ]

    @patch("LDMP.webmap_create_dialog.QgsApplication.taskManager")
    @patch("LDMP.webmap_create_dialog._PublishTask")
    @patch("LDMP.webmap_create_dialog.api.APIClient")
    @patch("LDMP.webmap_create_dialog.get_api_url")
    def test_upload_uses_current_custom_api_url(
        self, get_api_url, api_client, publish_task, task_manager
    ):
        get_api_url.side_effect = [
            "https://api-old.test",
            "https://api-staging.trends.earth",
        ]
        api_client.return_value.login.return_value = "token"
        dialog = CreateWebmapDialog()
        self.addCleanup(dialog.directory.cleanup)
        dialog.snapshots = self.snapshots()

        dialog._publish()

        self.assertEqual(
            api_client.return_value.url, "https://api-staging.trends.earth"
        )
        self.assertEqual(
            publish_task.call_args.args[0], "https://api-staging.trends.earth"
        )
        api_client.return_value.login.assert_called_once_with()
        task_manager.return_value.addTask.assert_called_once_with(
            publish_task.return_value
        )

    def checked_dialog(self, **kwargs):
        dialog = CreateWebmapDialog(**kwargs)
        self.addCleanup(dialog.directory.cleanup)
        item = QtWidgets.QTreeWidgetItem(["Layer"])
        dialog.tree.addTopLevelItem(item)
        dialog.entries = [[item, {"name": "Layer"}]]
        dialog.title.setText("Map")
        return dialog

    def test_new_map_has_no_layer_selection_and_creates_empty_map(self):
        dialog = CreateWebmapDialog()
        self.addCleanup(dialog.directory.cleanup)
        self.assertFalse(dialog.tree.isVisibleTo(dialog))
        self.assertEqual(dialog.tree.topLevelItemCount(), 0)
        self.assertTrue(
            any(
                "Datasets tab" in label.text()
                for label in dialog.findChildren(QtWidgets.QLabel)
            )
        )
        self.assertTrue(dialog.share_button.isEnabled())
        with patch.object(QtWidgets.QMessageBox, "warning") as warning:
            dialog._share()
            warning.assert_called_once()
        dialog.title.setText("Map")
        with (
            patch(
                "LDMP.webmap_create_dialog.confirm_public_sharing", return_value=True
            ) as confirm,
            patch.object(dialog, "_publish") as publish,
        ):
            dialog._share()
        confirm.assert_called_once_with(dialog, [], None)
        publish.assert_called_once_with()
        self.assertEqual(dialog.snapshots, [])

    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_empty_map_is_created_and_published_without_uploads(self, client):
        owner = client.return_value
        owner.create.return_value = {
            "id": "share",
            "state": "ready",
            "ready_at": None,
            "layers": [],
        }
        owner.publish.return_value = {
            "link": "https://viewer/s/token",
            "share": {"expires_at": "utc"},
        }
        task = _PublishTask("https://api.test", "token", "Title", 7, [], None, Mock())
        self.assertTrue(task.run(), task.error)
        owner.create.assert_called_once_with("Title", 7, [])
        owner.upload.assert_not_called()
        owner.complete.assert_not_called()
        owner.publish.assert_called_once_with("share")

    @patch("LDMP.webmap_create_dialog.job_manager")
    def test_dataset_outputs_are_listed_when_adding(self, manager):
        with tempfile.NamedTemporaryFile(suffix=".gpkg") as dataset:
            result = Mock(spec=VectorResults)
            result.uri = Mock(uri=Path(dataset.name))
            result.name = "Vector output"
            job = Mock()
            job._get_results_list.return_value = [result]
            manager.ensure_results_loaded.return_value = True

            dialog = CreateWebmapDialog(job=job, shares=[])
            self.addCleanup(dialog.directory.cleanup)
            self.assertTrue(dialog.tree.isVisibleTo(dialog))
            self.assertEqual(dialog.tree.topLevelItemCount(), 1)
            self.assertEqual(dialog.tree.topLevelItem(0).text(0), "Vector output")

    @patch("LDMP.webmap_create_dialog.job_manager")
    def test_raster_bands_use_their_owning_file_and_local_index(self, manager):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for name in ("allocation", "scenario"):
                path = Path(directory) / f"{name}.tif"
                data = gdal.GetDriverByName("GTiff").Create(str(path), 2, 2, 2)
                crs = osr.SpatialReference()
                crs.ImportFromEPSG(4326)
                data.SetProjection(crs.ExportToWkt())
                data.SetGeoTransform((10, 0.1, 0, 20, 0, -0.1))
                data = None
                paths.append(path)
            rasters = {
                key: Raster(
                    uri=URI(uri=path),
                    bands=[
                        Band(name=f"{key} {index}", metadata={}) for index in (1, 2)
                    ],
                    datatype=DataType.INT16,
                    filetype=RasterFileType.GEOTIFF,
                )
                for key, path in zip(("Int32", "Int16"), paths)
            }
            result = RasterResults(name="plan", uri=URI(uri=paths[0]), rasters=rasters)
            job = Mock()
            job._get_results_list.return_value = [result]
            manager.ensure_results_loaded.return_value = True
            dialog = CreateWebmapDialog(job=job, shares=[])
            self.addCleanup(dialog.directory.cleanup)
            self.assertEqual(dialog.tree.topLevelItemCount(), 4)

            item = dialog.tree.topLevelItem(3)
            with (
                patch(
                    "LDMP.webmap_create_dialog._raster_style", return_value={}
                ) as style,
                patch("LDMP.webmap_create_dialog._validate_style"),
            ):
                configuration = dialog._configure(item)

            style.assert_called_once()
            self.assertEqual(style.call_args.args[:2], (str(paths[1]), 2))
            self.assertEqual(style.call_args.args[2]["name"], "Int16 2")
            self.assertEqual(configuration["path"], str(paths[1]))
            self.assertEqual(configuration["band"], 2)

    def test_select_and_rename_layer_in_single_column(self):
        dialog = CreateWebmapDialog(existing_share_id="live", shares=[PUBLISHED])
        self.addCleanup(dialog.directory.cleanup)
        dialog._add_output(dialog.tree.invisibleRootItem(), "Output", (Mock(), None))
        item = dialog.tree.topLevelItem(0)
        self.assertEqual(dialog.tree.columnCount(), 1)
        with patch.object(dialog, "_configure", return_value={"name": "Output"}):
            item.setCheckState(0, QtCore.Qt.Checked)
        with patch.object(dialog.tree, "editItem") as edit:
            dialog.tree.setCurrentItem(item)
            self.assertTrue(dialog.rename_button.isEnabled())
            dialog.rename_button.click()
            edit.assert_called_once_with(item, 0)
        item.setText(0, "Renamed")
        self.assertEqual(dialog._selected_configurations()[0]["name"], "Renamed")
        item.setCheckState(0, QtCore.Qt.Unchecked)
        self.assertEqual(dialog.entries, [])

    def test_layer_titles_must_be_unique_ignoring_case(self):
        dialog = self.checked_dialog(existing_share_id="live", shares=[PUBLISHED])
        item = QtWidgets.QTreeWidgetItem([" layer "])
        dialog.tree.addTopLevelItem(item)
        dialog.entries.append([item, {"name": "layer"}])
        with self.assertRaises(ShareError):
            dialog._selected_configurations()

    def test_share_commits_active_title_edit_before_confirmation(self):
        dialog = CreateWebmapDialog(existing_share_id="live", shares=[PUBLISHED])
        self.addCleanup(dialog.directory.cleanup)
        dialog._add_output(dialog.tree.invisibleRootItem(), "Output", (Mock(), None))
        item = dialog.tree.topLevelItem(0)
        with patch.object(dialog, "_configure", return_value={"name": "Output"}):
            item.setCheckState(0, QtCore.Qt.Checked)
        dialog.show()
        self.addCleanup(dialog.close)
        dialog.tree.setCurrentItem(item)
        dialog.rename_button.click()
        editor = dialog.tree.findChild(QtWidgets.QLineEdit)
        self.assertIsNotNone(editor)
        editor.selectAll()
        QTest.keyClicks(editor, "Custom title")
        with patch(
            "LDMP.webmap_create_dialog.confirm_public_sharing", return_value=False
        ) as confirm:
            dialog._share()
        confirm.assert_called_once_with(
            dialog, ["Custom title"], dialog.target.currentText()
        )

    @patch("LDMP.webmap_create_dialog.QgsApplication.taskManager")
    @patch("LDMP.webmap_create_dialog.confirm_public_sharing")
    def test_share_requires_public_confirmation(self, confirm, task_manager):
        dialog = self.checked_dialog(existing_share_id="live", shares=[PUBLISHED])
        confirm.return_value = False
        dialog._share()
        confirm.assert_called_once_with(dialog, ["Layer"], dialog.target.currentText())
        task_manager.return_value.addTask.assert_not_called()
        self.assertIsNone(dialog.task)

        confirm.return_value = True
        dialog._share()
        self.assertIsInstance(dialog.task, _PrepareTask)
        task_manager.return_value.addTask.assert_called_once_with(dialog.task)
        dialog.task = None

    @patch("LDMP.webmap_create_dialog.QgsApplication.taskManager")
    @patch("LDMP.webmap_create_dialog.confirm_public_sharing", return_value=True)
    def test_add_mode_lists_only_published_maps(self, confirm, task_manager):
        published = {
            "id": "live",
            "title": "Live",
            "state": "ready",
            "ready_at": "2026-01-01T00:00:00Z",
            "expires_at": "2026-01-08T00:00:00Z",
            "update_state": "idle",
        }
        draft = {"id": "draft", "title": "Draft", "state": "ready", "ready_at": None}
        dialog = self.checked_dialog(existing_share_id="live", shares=[draft])
        self.assertTrue(dialog.no_maps.isVisibleTo(dialog))
        self.assertFalse(dialog.share_button.isEnabled())

        dialog._targets_loaded("list", True, [draft, published], None)
        self.assertEqual(dialog.target.count(), 1)
        self.assertEqual(dialog.target.currentData(), "live")
        self.assertEqual(dialog.target.currentText(), "Live (expires 2026-01-08)")
        self.assertFalse(dialog.no_maps.isVisibleTo(dialog))
        self.assertTrue(dialog.share_button.isEnabled())
        dialog._share()
        confirm.assert_called_once_with(dialog, ["Layer"], "Live (expires 2026-01-08)")
        dialog.task = None

    def draft(self):
        return {
            "id": "share",
            "state": "draft",
            "layers": [
                {"id": "r", "name": "raster", "upload_completed": False},
                {"id": "v", "name": "vector", "upload_completed": False},
            ],
        }

    @patch("LDMP.webmap_create_dialog.time.sleep")
    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_create_upload_validate_publish_and_retry_discovery(self, client, _sleep):
        owner = client.return_value
        owner.create.return_value = self.draft()
        owner.upload.side_effect = [
            {"layer_id": "r", "parts": [{"part_number": 1, "etag": "r"}]},
            {"layer_id": "v", "parts": [{"part_number": 1, "etag": "v"}]},
        ]
        owner.complete.return_value = {"state": "validating"}
        owner.status.return_value = {"state": "ready", "ready_at": None}
        owner.publish.side_effect = [
            ShareError("Not ready", 503),
            {"link": "https://viewer/#secret", "share": {"expires_at": "utc"}},
        ]
        task = _PublishTask(
            "https://api.test", "token", "Title", 7, self.snapshots(), None, Mock()
        )
        self.assertTrue(task.run(), task.error)
        self.assertEqual(task.share_id, "share")
        self.assertEqual(task.result["share"]["expires_at"], "utc")
        self.assertEqual(owner.upload.call_count, 2)
        self.assertEqual(owner.publish.call_count, 2)
        owner.complete.assert_called_once_with(
            "share",
            [
                {"layer_id": "r", "parts": [{"part_number": 1, "etag": "r"}]},
                {"layer_id": "v", "parts": [{"part_number": 1, "etag": "v"}]},
            ],
        )
        owner.close.assert_called_once()
        self.assertIsNone(task.token)

    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_retry_skips_completed_uploads(self, client):
        owner = client.return_value
        draft = self.draft()
        draft["state"] = "uploading"
        draft["layers"][0]["upload_completed"] = True
        owner.status.return_value = draft
        owner.upload.return_value = {
            "layer_id": "v",
            "parts": [{"part_number": 1, "etag": "v"}],
        }
        owner.complete.return_value = {"state": "ready", "ready_at": None}
        owner.publish.return_value = {
            "link": "https://viewer/#secret",
            "share": {"expires_at": "utc"},
        }
        task = _PublishTask(
            "https://api.test", "token", "Title", 7, self.snapshots(), "share", Mock()
        )
        self.assertTrue(task.run(), task.error)
        self.assertEqual(owner.upload.call_count, 1)
        self.assertEqual(
            owner.complete.call_args.args[1][0], {"layer_id": "r", "parts": []}
        )

    @patch("LDMP.webmap_create_dialog.time.sleep")
    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_retry_reenqueues_interrupted_validation(self, client, _sleep):
        owner = client.return_value
        draft = self.draft()
        draft["state"] = "validating"
        owner.status.side_effect = [draft, {"state": "ready", "ready_at": None}]
        owner.complete.return_value = {"state": "validating"}
        owner.publish.return_value = {
            "link": "https://viewer/#secret",
            "share": {"expires_at": "utc"},
        }
        task = _PublishTask(
            "https://api.test", "token", "Title", 7, self.snapshots(), "share", Mock()
        )
        self.assertTrue(task.run(), task.error)
        owner.complete.assert_called_once_with(
            "share",
            [{"layer_id": "r", "parts": []}, {"layer_id": "v", "parts": []}],
        )

    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_failed_validation_never_publishes(self, client):
        owner = client.return_value
        draft = self.draft()
        draft["state"] = "failed"
        draft["validation_errors"] = [{"layer_id": "r", "error": "Invalid COG"}]
        owner.status.return_value = draft
        task = _PublishTask(
            "https://api.test", "token", "Title", 7, self.snapshots(), "share", Mock()
        )
        self.assertFalse(task.run())
        self.assertIn("Invalid COG", task.error)
        owner.publish.assert_not_called()
        owner.upload.assert_not_called()

    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_cancel_before_start_does_not_create_draft(self, client):
        task = _PublishTask(
            "https://api.test", "token", "Title", 7, self.snapshots(), None, Mock()
        )
        task.cancel()
        self.assertFalse(task.run())
        client.assert_not_called()

    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_invalid_publication_response_is_not_reported_as_success(self, client):
        owner = client.return_value
        draft = self.draft()
        draft["state"] = "ready"
        draft["ready_at"] = None
        owner.status.return_value = draft
        owner.publish.return_value = {"link": "https://viewer/#secret"}
        callback = Mock()
        task = _PublishTask(
            "https://api.test", "token", "Title", 7, self.snapshots(), "share", callback
        )
        self.assertFalse(task.run())
        task.finished(False)
        self.assertFalse(callback.call_args.args[0])

    @patch("LDMP.webmap_create_dialog.time.sleep")
    @patch("LDMP.webmap_create_dialog.ShareClient")
    def test_add_layers_to_published_share_preserves_link(self, client, _sleep):
        owner = client.return_value
        snapshot = self.snapshots()[0]
        snapshot["declaration"].update(
            kind="raster",
            band=1,
            sha256=hashlib.sha256(b"raster").hexdigest(),
            style={"kind": "categorical", "values": {"1": "#ff0000"}},
            attribution="",
        )
        current = {
            "id": "share",
            "state": "ready",
            "update_state": "idle",
            "ready_at": "published",
            "layers": [{"id": "old", "name": "old", "published": True}],
        }
        added = {
            **current,
            "update_state": "uploading",
            "layers": current["layers"]
            + [
                {
                    "id": "new",
                    "name": "raster",
                    "published": False,
                    "upload_completed": False,
                }
            ],
        }
        owner.status.side_effect = [
            current,
            {**added, "update_state": "validating"},
            {**added, "update_state": "idle"},
        ]
        owner.add_layers.return_value = added
        owner.upload.return_value = {"layer_id": "new", "parts": []}
        owner.complete.return_value = {**added, "update_state": "validating"}
        task = _PublishTask(
            "https://api.test",
            "token",
            "",
            7,
            [snapshot],
            "share",
            Mock(),
            update_existing=True,
        )

        self.assertTrue(task.run(), task.error)
        self.assertTrue(task.updated)
        owner.publish.assert_not_called()
        owner.add_layers.assert_called_once()
        owner.complete.assert_called_once_with(
            "share", [{"layer_id": "new", "parts": []}]
        )

    @patch("LDMP.webmap_create_dialog.time.sleep")
    def test_real_client_runs_multipart_contract(self, _sleep):
        share_id = "bd729388-17b4-4083-b761-f9de911b026a"
        layer_id = "17170ee0-1623-456f-8bf6-3e57f7a5042d"
        state = {}

        def response(status, data=None, headers=None):
            obj = Mock(status_code=status, headers=headers or {})
            obj.json.return_value = {"data": data}
            return obj

        class Session:
            def __init__(self):
                self.auth = None
                self.trust_env = True

            def request(self, method, url, **kwargs):
                self_test.assertEqual(
                    kwargs["headers"]["Authorization"], "Bearer token"
                )
                self_test.assertFalse(kwargs["allow_redirects"])
                if url.endswith("/shares"):
                    state["declaration"] = kwargs["json"]["layers"][0]
                    return response(
                        201,
                        {
                            "id": share_id,
                            "state": "draft",
                            "layers": [
                                {
                                    "id": layer_id,
                                    "name": "raster",
                                    "upload_completed": False,
                                }
                            ],
                        },
                    )
                if url.endswith("/uploads"):
                    return response(
                        201,
                        {
                            "layer_id": layer_id,
                            "parts": [
                                {
                                    "part_number": 1,
                                    "size_bytes": 4,
                                    "url": "https://s3.test/part",
                                }
                            ],
                        },
                    )
                if url.endswith("/complete"):
                    self_test.assertEqual(
                        hashlib.sha256(state["bytes"]).hexdigest(),
                        state["declaration"]["sha256"],
                    )
                    self_test.assertEqual(
                        kwargs["json"]["layers"][0]["parts"][0]["etag"], '"etag"'
                    )
                    return response(202, {"state": "validating"})
                if url.endswith("/publish"):
                    return response(
                        200,
                        {
                            "link": "https://viewer.test/share#secret",
                            "share": {"expires_at": "2026-01-08T00:00:00Z"},
                        },
                    )
                return response(200, {"state": "ready", "ready_at": None})

            def put(self, _url, **kwargs):
                self_test.assertFalse(self.trust_env)
                self_test.assertNotIn("Authorization", kwargs["headers"])
                body = kwargs["data"]
                chunks = []
                while chunk := body.read(2):
                    chunks.append(chunk)
                state["bytes"] = b"".join(chunks)
                return response(200, headers={"ETag": '"etag"'})

            def close(self):
                pass

        class UploadSession(Session):
            def __init__(self):
                super().__init__()
                self.trust_env = False

        self_test = self
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.tif"
            path.write_bytes(b"data")
            snapshots = [
                {
                    "path": path,
                    "declaration": {
                        "name": "raster",
                        "size_bytes": 4,
                        "sha256": hashlib.sha256(b"data").hexdigest(),
                    },
                }
            ]
            with (
                patch("LDMP.webmap_sharing.requests.Session", Session),
                patch("LDMP.webmap_sharing._UploadSession", UploadSession),
            ):
                task = _PublishTask(
                    "https://api.test", "token", "Title", 7, snapshots, None, Mock()
                )
                self.assertTrue(task.run(), task.error)
            self.assertEqual(task.result["share"]["expires_at"], "2026-01-08T00:00:00Z")


class TestWebmapCreationUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            QgsApplication.initQgis()

    @patch("LDMP.webmap_create_dialog.api.APIClient")
    def test_select_and_configure_local_raster(self, _client):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layer.tif"
            data = gdal.GetDriverByName("GTiff").Create(str(path), 4, 4, 1)
            crs = osr.SpatialReference()
            crs.ImportFromEPSG(4326)
            data.SetProjection(crs.ExportToWkt())
            data.SetGeoTransform((10, 0.1, 0, 20, 0, -0.1))
            data = None
            layer = QgsRasterLayer(str(path), "Local raster")
            self.assertTrue(layer.isValid())
            layer.setAttribution("Test attribution")
            band_info = {
                "name": "Test band",
                "no_data_value": -9999,
                "metadata": {},
            }
            style_config = {
                "ramp": {
                    "type": "categorical",
                    "no data": {"value": -9999},
                }
            }
            ramp_items = [
                QgsColorRampShader.ColorRampItem(
                    -9999, QtGui.QColor("#000000"), "No data"
                ),
                QgsColorRampShader.ColorRampItem(1, QtGui.QColor("#ff0000"), "One"),
            ]
            with (
                patch(
                    "LDMP.webmap_create_dialog.default_raster_styles",
                    {"Test band": style_config},
                ),
                patch(
                    "LDMP.webmap_create_dialog._create_color_ramp",
                    return_value=ramp_items,
                ),
                patch("LDMP.webmap_create_dialog._get_band_scale", return_value=1),
            ):
                options = _LayerOptions(layer, 1, band_info)
            self.assertEqual(options.attribution.text(), "Test attribution")
            self.assertEqual(
                options.default_style,
                {
                    "kind": "categorical",
                    "values": {"1": "#ff0000"},
                    "labels": {"1": "One"},
                },
            )
            options._accept()
            self.assertEqual(options.configuration["path"], str(path))
            self.assertEqual(options.configuration["band"], 1)
            task = _PrepareTask([options.configuration], directory, Mock())
            self.assertTrue(task.run(), task.error)
            self.assertEqual(task.snapshots[0]["declaration"]["band"], 1)
            self.assertTrue(task.snapshots[0]["path"].exists())
            task.snapshots[0]["path"].unlink()
            loop = QtCore.QEventLoop()
            completed = []
            asynchronous = _PrepareTask(
                [options.configuration],
                directory,
                lambda result, _snapshots, error: (
                    completed.append((result, error)),
                    loop.quit(),
                ),
            )
            timer = QtCore.QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            timer.start(10000)
            QgsApplication.taskManager().addTask(asynchronous)
            loop.exec()
            timer.stop()
            self.assertEqual(completed, [(True, None)])
            dialog = CreateWebmapDialog()
            dialog.title.setText("Test map")
            self.assertEqual(dialog.retention.currentData(), 7)
            dialog.reject()
            options.deleteLater()
            layer = None

    def test_select_vector_fields_explicitly(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "layer.gpkg"
            data = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
            crs = osr.SpatialReference()
            crs.ImportFromEPSG(4326)
            layer = data.CreateLayer("result", crs, ogr.wkbPoint)
            layer.CreateField(ogr.FieldDefn("public", ogr.OFTString))
            layer.CreateField(ogr.FieldDefn("secret", ogr.OFTString))
            data = None
            vector = QgsVectorLayer(f"{path}|layername=result", "Result", "ogr")
            self.assertTrue(vector.isValid())
            options = _LayerOptions(vector)
            for index in range(options.fields.count()):
                item = options.fields.item(index)
                self.assertEqual(item.checkState(), QtCore.Qt.Unchecked)
                if item.text() == "public":
                    item.setCheckState(QtCore.Qt.Checked)
            options._accept()
            self.assertEqual(options.configuration["source_layer_name"], "result")
            self.assertEqual(options.configuration["fields"], ["public"])

    def test_rejects_vector_style_category_without_public_field(self):
        style = {
            "kind": "vector",
            "stroke": "#000000",
            "fill": "#ffffff",
            "width": 1,
            "fill_opacity": 0.5,
            "radius": 4,
            "category": {"field": "secret", "values": {"x": "#ffffff"}},
        }
        with self.assertRaises(ShareError):
            _validate_style(style, "vector", [])

    def test_vector_legend_text_comes_from_plugin_renderer(self):
        from qgis.core import (
            QgsCategorizedSymbolRenderer,
            QgsRendererCategory,
            QgsSymbol,
            QgsWkbTypes,
        )

        layer = QgsVectorLayer("Point?field=status:string", "Points", "memory")
        symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.PointGeometry)
        symbol.setColor(QtGui.QColor("#ff0000"))
        layer.setRenderer(
            QgsCategorizedSymbolRenderer(
                "status", [QgsRendererCategory("a", symbol, "Degraded area")]
            )
        )
        style = _vector_style(layer)
        self.assertEqual(style["category"]["labels"], {"a": "Degraded area"})
        self.assertEqual(style["category"]["other_label"], "Other or missing values")
        _validate_style(style, "vector", ["status"])

    def test_vector_share_uses_map_loader_default_style(self):
        from qgis.core import (
            QgsCategorizedSymbolRenderer,
            QgsRendererCategory,
            QgsSymbol,
            QgsWkbTypes,
        )

        from LDMP.layers import open_vector_layer

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.gpkg"
            data = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
            crs = osr.SpatialReference()
            crs.ImportFromEPSG(4326)
            ogr_layer = data.CreateLayer("stored_name", crs, ogr.wkbPoint)
            ogr_layer.CreateField(ogr.FieldDefn("status", ogr.OFTString))
            data = None
            stored = QgsVectorLayer(f"{path}|layername=stored_name", "x", "ogr")
            symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.PointGeometry)
            stored.setRenderer(
                QgsCategorizedSymbolRenderer(
                    "status", [QgsRendererCategory("a", symbol, "Translated label")]
                )
            )
            save = getattr(stored, "saveStyleToDatabaseV2", None)
            if save is not None:
                save("default", "", True, "")
            else:
                stored.saveStyleToDatabase("default", "", True, "")
            stored = None

            layer = open_vector_layer(str(path), "Result title")
            self.assertEqual(layer.name(), "Result title")
            self.assertEqual(
                layer.renderer().categories()[0].label(), "Translated label"
            )
            self.assertEqual(
                _vector_style(layer)["category"]["labels"], {"a": "Translated label"}
            )
            layer = None

    def raster_style(self, ramp, ramp_items, band_scale=1):
        band_info = {"name": "Styled band", "no_data_value": -32768}
        items = [
            QgsColorRampShader.ColorRampItem(value, QtGui.QColor(color), label)
            for value, color, label in ramp_items
        ]
        with (
            patch(
                "LDMP.webmap_create_dialog.default_raster_styles",
                {"Styled band": {"ramp": ramp}},
            ),
            patch("LDMP.webmap_create_dialog._create_color_ramp", return_value=items),
            patch("LDMP.webmap_create_dialog._get_band_scale", return_value=band_scale),
        ):
            style = _raster_style("/layer.tif", 1, band_info)
        _validate_style(style, "raster", [])
        return style

    def test_discrete_categories_keep_trends_earth_labels(self):
        style = self.raster_style(
            {"type": "categorical", "shader": "discrete"},
            [
                (-32768, "#000000", "No data"),
                (-10, "#9b2779", "Potential degradation"),
                (9, "#ffffe0", "Stable"),
                (100, "#006500", "Potential improvement"),
            ],
        )
        self.assertEqual(
            style,
            {
                "kind": "categorical",
                "values": {"-10": "#9b2779", "9": "#ffffe0", "100": "#006500"},
                "labels": {
                    "-10": "Potential degradation",
                    "9": "Stable",
                    "100": "Potential improvement",
                },
                "classification": "discrete",
            },
        )

    def test_interpolated_categories_become_labelled_stops(self):
        style = self.raster_style(
            {"type": "categorical", "shader": "interpolated"},
            [
                (-2500, "#a50026", "Extreme drought"),
                (0, "#ffffbf", "Normal"),
                (2500, "#313695", "Extremely wet"),
            ],
            band_scale=0.001,
        )
        self.assertEqual(
            style,
            {
                "kind": "continuous",
                "min": -2500,
                "max": 2500,
                "stops": [
                    {"value": -2500, "color": "#a50026", "label": "Extreme drought"},
                    {"value": 0, "color": "#ffffbf", "label": "Normal"},
                    {"value": 2500, "color": "#313695", "label": "Extremely wet"},
                ],
            },
        )

    def test_rejects_labels_for_unknown_categories(self):
        style = {
            "kind": "categorical",
            "values": {"1": "#ffffff"},
            "labels": {"2": "x"},
        }
        with self.assertRaises(ShareError):
            _validate_style(style, "raster", [])


if __name__ == "__main__":
    unittest.main()
