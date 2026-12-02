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
STATION_LIST_URL = "https://spx.shopee.vn/api/admin/basicserver/current_user/station_list/"
COLUMNS = ("id", "Tên hub", "zone_id", "zone_name", "zone_geo_info",
           "order_count_daily", "top_rider_list")


def current_hub_id(session, headers):
    response = session.get(STATION_LIST_URL, headers=headers,
                           params={"count": 1, "status_list": 0}, timeout=20)
    response.raise_for_status()
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) and payload.get("retcode") == 0 else None
    station_id = data.get("current_station_id") if isinstance(data, dict) else None
    if not str(station_id).isdecimal() or int(station_id) < 1:
        raise ValueError("Không đọc được hub đang chọn trên SPX. Có thể chỉ định --hub-id.")
    return int(station_id)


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
    parser.add_argument("--hub-id", type=int, help="Mặc định dùng hub đang chọn trên SPX.")
    parser.add_argument("--station-zone-id", type=int, required=True, help="Mã trong URL API zone của hub.")
    parser.add_argument("--cookie-file")
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args(argv)
    if args.station_zone_id < 1 or (args.hub_id is not None and args.hub_id < 1):
        parser.error("--hub-id và --station-zone-id phải lớn hơn 0.")

    try:
        hubs = {hub["station_id"]: hub["station_name"] for hub in load_hubs(args.hubs)}
        session, headers, _ = build_session(args.cookie_file)
        with session:
            hub_id = args.hub_id or current_hub_id(session, headers)
            hub_name = hubs.get(hub_id)
            if not hub_name:
                raise ValueError(f"Không tìm thấy tên hub {hub_id} trong {args.hubs}.")
            try:
                rows = fetch_zones(session, headers, hub_id, hub_name, args.station_zone_id)
            except (requests.RequestException, ValueError) as exc:
                raise ValueError(f"Hub {hub_id} (station_zone_id={args.station_zone_id}): {exc}") from exc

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
    print(f"Hub {hub_id} {hub_name}: đã lưu {len(rows)} zone vào {path}")
    return 0


if __name__ == "__main__":
    _configure_stdio()
    raise SystemExit(main())
