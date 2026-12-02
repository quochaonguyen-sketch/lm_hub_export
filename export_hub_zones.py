"""Export SPX customized zones to a standalone CSV."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

import requests

from export_lm_hubs import DEFAULT_HUBS, PACK_ROOT, TZ, _configure_stdio, load_hubs
from spx_cookies import CookieError, build_session

ZONE_URL = "https://spx.shopee.vn/api/spx/smartsorting/zone/customized_zone/geo/list"
COLUMNS = ("id", "Tên hub", "zone_id", "zone_name", "zone_geo_info",
           "order_count_daily", "top_rider_list")
DEFAULT_ZONE_MAP = PACK_ROOT / "data" / "hub_zones.csv"


def load_zone_map(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"station_id", "station_zone_id"}.issubset(reader.fieldnames or []):
            raise ValueError(f"{path}: cần hai cột station_id và station_zone_id.")
        pairs = {}
        for row in reader:
            try:
                hub_id, zone_id = int(row["station_id"]), int(row["station_zone_id"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{reader.line_num}: mã hub và mã zone phải là số nguyên.") from exc
            if hub_id < 1 or zone_id < 1:
                raise ValueError(f"{path}:{reader.line_num}: mã hub và mã zone phải lớn hơn 0.")
            if hub_id in pairs and pairs[hub_id] != zone_id:
                raise ValueError(f"{path}:{reader.line_num}: hub {hub_id} có nhiều station_zone_id.")
            pairs[hub_id] = zone_id
    if not pairs:
        raise ValueError(f"{path}: chưa có dòng ghép mã hub với mã zone.")
    return pairs


def json_cell(value):
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fetch_zones(session, headers, hub_id, hub_name, station_zone_id):
    response = session.get(
        ZONE_URL, headers=headers,
        params={"station_zone_id": station_zone_id, "zone_status": 0, "layer_id": 1},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("retcode") != 0:
        code = payload.get("retcode") if isinstance(payload, dict) else None
        raise ValueError(f"Phản hồi SPX không thành công (retcode={code}).")
    data = payload.get("data")
    zones = data.get("list") if isinstance(data, dict) else None
    if not isinstance(zones, list) or not all(isinstance(zone, dict) for zone in zones):
        raise ValueError("Phản hồi SPX thiếu danh sách data.list hợp lệ.")
    return [
        (hub_id, hub_name, zone.get("zone_id"), zone.get("zone_name"),
         json_cell(zone.get("zone_geo_info")), zone.get("order_count_daily"),
         json_cell(zone.get("top_rider_list", zone.get("top_driver_list"))))
        for zone in zones
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hubs", type=Path, default=DEFAULT_HUBS, help="Danh sách hub và tên hub.")
    parser.add_argument("--zone-map", type=Path, default=DEFAULT_ZONE_MAP,
                        help="CSV ghép station_id với station_zone_id.")
    parser.add_argument("--hub-id", type=int)
    parser.add_argument("--station-zone-id", type=int)
    parser.add_argument("--cookie-file")
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args(argv)
    if (args.hub_id is None) != (args.station_zone_id is None):
        parser.error("Chạy một hub cần cả --hub-id và --station-zone-id.")
    if args.hub_id is not None and min(args.hub_id, args.station_zone_id) < 1:
        parser.error("--hub-id và --station-zone-id phải lớn hơn 0.")

    try:
        hubs = {hub["station_id"]: hub["station_name"] for hub in load_hubs(args.hubs)}
        if args.hub_id is not None:
            zone_map = {args.hub_id: args.station_zone_id}
        else:
            if not args.zone_map.is_file():
                raise ValueError(f"Thiếu {args.zone_map}. Tạo CSV station_id,station_zone_id "
                                 "hoặc truyền --hub-id và --station-zone-id.")
            zone_map = load_zone_map(args.zone_map)
        for hub_id in zone_map:
            if not hubs.get(hub_id):
                raise ValueError(f"Không tìm thấy tên hub {hub_id} trong {args.hubs}.")

        session, headers, _ = build_session(args.cookie_file)
        rows = []
        with session:
            for hub_id, station_zone_id in zone_map.items():
                try:
                    hub_rows = fetch_zones(session, headers, hub_id, hubs[hub_id], station_zone_id)
                except (requests.RequestException, ValueError) as exc:
                    raise ValueError(f"Hub {hub_id} (station_zone_id={station_zone_id}): {exc}") from exc
                rows.extend(hub_rows)
                print(f"{hub_id} {hubs[hub_id]}: {len(hub_rows)} zone", flush=True)

        out_dir = args.out_dir
        if out_dir is None:
            stamp = datetime.now(TZ).strftime("%Y%m%d_%H%M%S_%f")
            out_dir = PACK_ROOT / "output" / "hub_zones" / stamp
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "hub_zones.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(COLUMNS)
            writer.writerows(rows)
    except CookieError as exc:
        print(exc)
        return 2
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    print(f"Đã lưu {len(rows)} zone vào {path}")
    return 0


if __name__ == "__main__":
    _configure_stdio()
    raise SystemExit(main())
