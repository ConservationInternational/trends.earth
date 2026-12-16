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

import unittest
from multiprocessing import Process
from unittest.mock import Mock, patch

from mock.mock_http_server import MockApiServer, run_mock_api_server
from qgis.core import QgsApplication, QgsAuthMethodConfig
from qgis.PyQt import QtCore, QtWidgets

from LDMP import areaofinterest, calculate_ldn
from LDMP.api import APIClient
from LDMP.auth import AuthSetup
from LDMP.calculate import DlgCalculateBase
from LDMP.calculate_ldn import DlgCalculateOneStep
from LDMP.conf import KNOWN_SCRIPTS
from LDMP.jobs.manager import job_manager
from LDMP.jobs.models import Job


class AOIUpdateTest(unittest.TestCase):
    def test_update_from_geojson_accepts_empty_feature_collection(self):
        aoi = areaofinterest.AOI(Mock())
        layer = Mock()
        layer.fields.return_value = Mock()
        layer.isValid.return_value = True
        layer_in = Mock()
        layer_in.GetFeatureCount.return_value = 0
        ds = Mock()
        ds.GetLayer.return_value = layer_in

        with (
            patch.object(
                areaofinterest.qgis.core, "QgsVectorLayer", return_value=layer
            ),
            patch.object(areaofinterest.ogr, "Open", return_value=ds),
            patch.object(areaofinterest, "_transform_layer", return_value=Mock()),
            patch.object(areaofinterest, "invalidate_aoi_cache") as invalidate_cache,
        ):
            aoi.update_from_geojson(
                {"type": "FeatureCollection", "features": []},
            )

        self.assertIsNotNone(aoi.l)
        invalidate_cache.assert_called_once_with()


class CalculateLDNSocPeriodValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QgsApplication.instance() is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def setUp(self):
        with patch.object(DlgCalculateOneStep, "__init__", QtWidgets.QDialog.__init__):
            self.dialog = DlgCalculateOneStep()
        self.addCleanup(self.dialog.deleteLater)
        self.enterContext(
            patch.object(DlgCalculateBase, "btn_calculate", return_value=True)
        )
        self.enterContext(
            patch.object(calculate_ldn.lc_setup, "trans_matrix_to_settings")
        )
        for schema_class in (
            calculate_ldn.LCLegendNesting,
            calculate_ldn.LCTransitionDefinitionDeg,
            calculate_ldn.ExecutionScript,
        ):
            schema = self.enterContext(patch.object(schema_class, "Schema"))
            schema.return_value.dump.return_value = {}
        self.enterContext(
            patch.object(calculate_ldn.lc_setup, "esa_lc_nesting_from_settings")
        )
        self.enterContext(
            patch.object(calculate_ldn.lc_setup, "ipcc_lc_nesting_from_settings")
        )
        self.enterContext(patch.object(calculate_ldn, "push_message"))
        self.error = self.enterContext(patch.object(QtWidgets.QMessageBox, "critical"))
        self.submit = self.enterContext(patch.object(job_manager, "submit_remote_job"))
        self.close = self.enterContext(patch.object(self.dialog, "close"))
        self.dialog.lc_define_deg_widget = Mock()
        self.dialog.gee_bounding_box = (False, [])
        self.dialog.radio_lpd_fwv2 = None
        self.dialog.checkBox_progress_period = Mock()
        self.dialog.checkBox_progress_period.isChecked.return_value = True
        self.dialog.widgets_baseline = self.period_widgets()
        self.dialog.widgets_progress = self.period_widgets()
        self.dialog.extra_progress_boxes = [(Mock(), self.period_widgets())]
        self.dialog.aoi = Mock()
        self.dialog.aoi.get_crs_dst_wkt.return_value = "EPSG:4326"
        self.dialog.execution_name_le = QtWidgets.QLineEdit("SOC validation")
        self.dialog.task_notes = QtWidgets.QPlainTextEdit()
        self.dialog.script = Mock()
        self.dialog.mb = Mock()
        self.enterContext(
            patch.object(
                self.dialog,
                "_calculate_trends_earth_productivity_params",
                return_value={},
            )
        )

    def period_widgets(self):
        widgets = Mock()
        widgets.radio_lpd_te.isChecked.return_value = True
        for name, year in (
            ("year_initial_prod", 2001),
            ("year_final_prod", 2022),
            ("year_initial_lc", 2000),
            ("year_final_lc", 2022),
            ("year_initial_soc", 2000),
            ("year_final_soc", 2022),
        ):
            getattr(widgets, name).date.return_value = QtCore.QDate(year, 1, 1)
        return widgets

    def test_invalid_soc_period_blocks_entire_batch(self):
        periods = (
            ("baseline", self.dialog.widgets_baseline),
            ("reporting_1", self.dialog.widgets_progress),
            ("reporting_2", self.dialog.extra_progress_boxes[0][1]),
        )
        for period, widgets in periods:
            for initial, final in ((2022, 2022), (2022, 2021)):
                with self.subTest(period=period, initial=initial, final=final):
                    widgets.year_initial_soc.date.return_value = QtCore.QDate(
                        initial, 1, 1
                    )
                    widgets.year_final_soc.date.return_value = QtCore.QDate(final, 1, 1)
                    self.error.reset_mock()
                    self.dialog.btn_calculate()
                    self.error.assert_called_once()
                    message = self.error.call_args.args[2]
                    self.assertIn(period, message)
                    self.assertIn(str(initial), message)
                    self.assertIn(str(final), message)
                    self.assertIn("must be less than", message)
                    self.submit.assert_not_called()
                    self.close.assert_not_called()
            widgets.year_initial_soc.date.return_value = QtCore.QDate(2000, 1, 1)
            widgets.year_final_soc.date.return_value = QtCore.QDate(2022, 1, 1)

    def test_valid_soc_periods_submit_unchanged(self):
        self.dialog.widgets_progress.year_initial_soc.date.return_value = QtCore.QDate(
            2021, 1, 1
        )
        self.dialog.btn_calculate()
        self.error.assert_not_called()
        self.close.assert_called_once()
        self.assertEqual(self.submit.call_count, 3)
        for call, initial in zip(self.submit.call_args_list, (2000, 2021, 2000)):
            soc = call.args[0]["soil_organic_carbon"]
            self.assertEqual((soc["year_initial"], soc["year_final"]), (initial, 2022))


class CalculateLDNOneStep(unittest.TestCase):
    def setUp(self):
        self.app_server = MockApiServer()

        self.server = Process(target=run_mock_api_server, args=(self.app_server.port,))
        self.server.start()

        # Wait for server to be ready before continuing
        if not self.app_server.wait_until_ready(timeout=10):
            raise RuntimeError("Mock API server failed to start within timeout")

        self.api_client = APIClient(self.app_server.url, 30)
        self.response = None
        self.error = None

    def set_auth_db(self):
        AUTHDB_MASTERPWD = "password"
        print(f"Init script: {__file__}")

        auth_manager = QgsApplication.authManager()
        if not auth_manager.masterPasswordHashInDatabase():
            auth_manager.setMasterPassword(AUTHDB_MASTERPWD, True)
            # Create config
            auth_manager.authenticationDatabasePath()
            auth_manager.masterPasswordIsSet()

        auth_setup = AuthSetup(name="Trends.Earth")

        cfg = QgsAuthMethodConfig()
        cfg.setName(auth_setup.name)
        cfg.setMethod("Basic")
        cfg.setConfig("username", "test")
        cfg.setConfig("password", "test")
        auth_manager.storeAuthenticationConfig(cfg)

        QtCore.QSettings().setValue(f"trends_earth/{auth_setup.key}", cfg.id())

        return cfg.id()

    def test_job_submission(self):
        ldn_one_step_script_name = "sdg-15-3-1-sub-indicators"

        script = next(
            s for s in KNOWN_SCRIPTS.values() if s.name == ldn_one_step_script_name
        )

        self.auth_id = self.set_auth_db()

        job_manager.api_client = self.api_client
        job_dict = {"task_notes": "Test"}

        aoi = Mock()
        aoi.get_geojson.return_value = {"type": "FeatureCollection", "features": []}
        response = job_manager.submit_remote_job(job_dict, script.id, aoi)

        self.assertIsNotNone(response)
        if isinstance(response, Job):
            self.assertIsNotNone(response.get_display_name())
        else:
            self.assertIsNotNone(response["data"])

    def tearDown(self):
        self.server.terminate()
        self.server.join()


if __name__ == "__main__":
    unittest.main()
