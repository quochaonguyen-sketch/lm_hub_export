import csv
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

import export_hub_zones as exporter


class HubZoneExportTest(TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_exports_current_hub_metadata_and_zone_payload_without_mapping(self):
        geometry = {"type": "Polygon", "coordinates": [[[106.72, 10.78]]]}
        zone = {"id": 27813859, "station_id": 0, "station_name": "",
                "zone_id": "Z2.02.AK.01", "zone_name": "Zone 1",
                "zone_geo_info": geometry, "order_count_daily": 0}
        session = MagicMock()
        session.get.return_value.json.side_effect = [
            {"retcode": 0, "data": {"current_station_id": 4232}},
            {"retcode": 0, "data": {"pageno": 0, "total": 3, "list": [
                {"id": 213378, "station_id": 4232, "station_name": "52-HCM SDD-01 Hub",
                 "division_version": 1, "start_effective_time": 1795664384},
            ]}},
            {"retcode": 0, "data": {"total": 3, "list": [
                {"id": 213376, "station_id": 4232, "station_name": "52-HCM SDD-01 Hub",
                 "division_version": 2, "start_effective_time": 1795664128},
                {"id": 213380, "station_id": 93, "station_name": "Other hub", "division_version": 3},
            ]}},
            {"retcode": 0, "data": {"total": 0, "list": [
                dict(zone, top_driver_list=[{"id": 1}]),
                dict(zone, top_rider_list=[], top_driver_list=[{"id": 2}]),
            ]}},
        ]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.object(exporter, "build_session", return_value=(session, {"app": "FMS Portal"}, None)):
                result = exporter.main(["--hubs", str(root / "unused.csv"), "--out-dir", str(root)])
            self.assertEqual(result, 0)
            with (root / "hub_zones.csv").open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                self.assertEqual(tuple(reader.fieldnames), exporter.COLUMNS)
                rows = list(reader)

        station_call, first_page, second_page, zone_call = session.get.call_args_list
        self.assertEqual(station_call.args, (exporter.STATION_LIST_URL,))
        params = {"count": 24, "is_need_all_version": "true", "station_zone_status": 0}
        self.assertEqual(first_page.args, (exporter.STATION_ZONE_LIST_URL,))
        self.assertEqual(first_page.kwargs["params"], params)
        self.assertEqual(second_page.args, (exporter.STATION_ZONE_LIST_URL,))
        self.assertEqual(second_page.kwargs["params"], dict(params, pageno=1))
        self.assertEqual(zone_call.args, (exporter.ZONE_URL,))
        self.assertEqual(zone_call.kwargs["params"], {
            "station_zone_id": 213376, "zone_status": 0, "layer_id": 1,
        })
        self.assertEqual([(row["id"], row["Tên hub"]) for row in rows],
                         [("4232", "52-HCM SDD-01 Hub")] * 2)
        self.assertEqual(rows[0]["zone_id"], "Z2.02.AK.01")
        self.assertEqual(rows[0]["zone_name"], "Zone 1")
        self.assertEqual(json.loads(rows[0]["zone_geo_info"]), geometry)
        self.assertEqual(rows[0]["order_count_daily"], "0")
        self.assertEqual(json.loads(rows[0]["top_rider_list"]), [{"id": 1}])
        self.assertEqual(json.loads(rows[1]["top_rider_list"]), [])

    def test_rejected_api_does_not_create_csv(self):
        session = MagicMock()
        session.get.return_value.json.return_value = {"retcode": -1}
        with TemporaryDirectory() as folder, patch.object(
            exporter, "build_session", return_value=(session, {}, None),
        ):
            path = Path(folder) / "hub_zones.csv"
            result = exporter.main(["--hub-id", "302", "--station-zone-id", "213376",
                                    "--out-dir", folder])
            self.assertEqual(result, 1)
            self.assertFalse(path.exists())
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(session.get.call_args.args, (exporter.ZONE_URL,))

    def test_station_zone_of_another_hub_is_not_used(self):
        session = MagicMock()
        session.get.return_value.json.return_value = {"retcode": 0, "data": {
            "total": 1, "list": [{"id": 213376, "station_id": 4232}],
        }}
        with TemporaryDirectory() as folder, patch.object(
            exporter, "build_session", return_value=(session, {}, None),
        ):
            self.assertEqual(exporter.main(["--hub-id", "302", "--out-dir", folder]), 1)
            self.assertFalse((Path(folder) / "hub_zones.csv").exists())
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(session.get.call_args.args, (exporter.STATION_ZONE_LIST_URL,))
