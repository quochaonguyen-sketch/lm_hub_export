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

    def test_exports_per_hub_metadata_and_zone_payload(self):
        geometry = {"type": "Polygon", "coordinates": [[[106.72, 10.78]]]}
        zone = {"id": 27813859, "station_id": 0, "station_name": "",
                "zone_id": "Z2.02.AK.01", "zone_name": "Zone 1",
                "zone_geo_info": geometry, "order_count_daily": 0}
        session = MagicMock()
        session.get.return_value.json.side_effect = [
            {"retcode": 0, "data": {"total": 0, "list": [
                dict(zone, top_driver_list=[{"id": 1}]),
            ]}},
            {"retcode": 0, "data": {"list": [
                dict(zone, top_rider_list=[], top_driver_list=[{"id": 2}]),
            ]}},
        ]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            hubs = root / "hubs.csv"
            hubs.write_text("station_id,station_name\n10,Hub Một\n20,Hub Hai\n", encoding="utf-8")
            zone_map = root / "mapping.csv"
            zone_map.write_text("station_id,station_zone_id\n10,213376\n20,213377\n", encoding="utf-8")
            with patch.object(exporter, "build_session", return_value=(session, {"app": "FMS Portal"}, None)):
                result = exporter.main(["--hubs", str(hubs), "--zone-map", str(zone_map),
                                        "--out-dir", str(root)])
            self.assertEqual(result, 0)
            with (root / "hub_zones.csv").open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                self.assertEqual(tuple(reader.fieldnames), exporter.COLUMNS)
                rows = list(reader)

        self.assertEqual([call.kwargs["params"] for call in session.get.call_args_list], [
            {"station_zone_id": 213376, "zone_status": 0, "layer_id": 1},
            {"station_zone_id": 213377, "zone_status": 0, "layer_id": 1},
        ])
        self.assertEqual([(row["id"], row["Tên hub"]) for row in rows],
                         [("10", "Hub Một"), ("20", "Hub Hai")])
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
