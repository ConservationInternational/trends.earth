import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from LDMP import calculate_ldn
from LDMP.calculate_ldn import DlgCalculateOneStep

UNITS = [{"id": "unit-north", "name": "North"}, {"id": "unit-south", "name": "South"}]
PERIODS = ["baseline", "reporting_1"]


def _unit_aoi(name):
    aoi = Mock()
    aoi.bounding_box_gee_geojson.return_value = (False, [f"bbox-{name}"])
    return aoi


class SubnationalSubmissionTests(unittest.TestCase):
    def test_each_job_is_submitted_with_its_own_unit_aoi(self):
        unit_aois = {unit["id"]: _unit_aoi(unit["name"]) for unit in UNITS}
        dialog = SimpleNamespace(
            aoi=Mock(),
            mb=Mock(),
            script=SimpleNamespace(id="script-id"),
            subnational_matrix_widgets={unit["id"]: Mock() for unit in UNITS},
            tr=lambda text: text,
        )
        payloads = [{"period": {"name": p}, "land_cover": {}} for p in PERIODS]

        # autospec enforces the real submit_remote_job signature
        with (
            patch.object(
                type(calculate_ldn.job_manager), "submit_remote_job", autospec=True
            ) as submit,
            patch.object(
                calculate_ldn.areaofinterest,
                "aoi_from_unit",
                side_effect=lambda unit: unit_aois[unit["id"]],
            ),
            patch.object(calculate_ldn, "LCTransitionDefinitionDeg"),
            patch.object(calculate_ldn, "push_message"),
        ):
            DlgCalculateOneStep._submit_subnational(dialog, payloads, UNITS)

        self.assertEqual(submit.call_count, len(UNITS) * len(PERIODS))
        for call in submit.call_args_list:
            _, payload, script_id, aoi = call.args
            unit = payload["subnational_unit"]
            self.assertEqual(script_id, "script-id")
            self.assertIs(aoi, unit_aois[unit["id"]])
            self.assertEqual(payload["geojsons"], [f"bbox-{unit['name']}"])


if __name__ == "__main__":
    unittest.main()
