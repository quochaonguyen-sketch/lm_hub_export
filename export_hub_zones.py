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
STATION_ZONE_LIST_URL = "https://spx.shopee.vn/api/spx/smartsorting/zone/hub/station_zone/list"
STATION_LIST_URL = "https://spx.shopee.vn/api/admin/basicserver/current_user/station_list/"
COLUMNS = ("id", "Tên hub", "zone_id", "zone_name", "zone_geo_info",
           "order_count_daily", "top_rider_list")


def get_api_data(session, headers, url, params, timeout=60):
    response = session.get(url, headers=headers, params=params, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    code = payload.get("retcode") if isinstance(payload, dict) else None
    if code != 0:
        raise ValueError(f"Phản hồi SPX không thành công (retcode={code}).")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("Phản hồi SPX thiếu data hợp lệ.")
    return data


def current_hub_id(session, headers):
    data = get_api_data(session, headers, STATION_LIST_URL, {"count": 1, "status_list": 0}, timeout=20)
    station_id = data.get("current_station_id")
    if not str(station_id).isdecimal() or int(station_id) < 1:
        raise ValueError("Không đọc được hub đang chọn trên SPX. Có thể chỉ định --hub-id.")
    return int(station_id)


def all_station_ids(session, headers):
    params = {"count": 100, "status_list": 0}
    ids = []
    page_number = 0
    while True:
        page_params = dict(params, pageno=page_number)
        data = get_api_data(session, headers, STATION_LIST_URL, page_params)
        rows = data.get("list") or data.get("station_list") or []
        if not isinstance(rows, list):
            raise ValueError("Danh sách hub trong station_list không hợp lệ.")
        for row in rows:
            value = row.get("station_id", row.get("id")) if isinstance(row, dict) else None
            if str(value).isdecimal() and int(value) > 0:
                ids.append(int(value))
        total = data.get("total")
        if not rows or (str(total).isdecimal() and len(set(ids)) >= int(total)):
            break
        page_number += 1
    if not ids:
        raise ValueError("Không lấy được danh sách hub từ station_list.")
    return sorted(set(ids))


def find_station_zone(session, headers, hub_id):
    params = {"count": 24, "is_need_all_version": "true", "station_zone_status": 0}
    station_zones = {}
    while True:
        data = get_api_data(session, headers, STATION_ZONE_LIST_URL, params.copy())
        page = data.get("list")
        total = data.get("total")
        if not isinstance(page, list) or not str(total).isdecimal():
            raise ValueError("Danh sách station zone thiếu list hoặc total hợp lệ.")
        previous_count = len(station_zones)
        for row in page:
            zone_id = row.get("id") if isinstance(row, dict) else None
            if not str(zone_id).isdecimal() or int(zone_id) < 1:
                raise ValueError("Danh sách station zone chứa id không hợp lệ.")
            station_zones[int(zone_id)] = row
        if len(station_zones) >= int(total):
            break
        page_number = params.get("pageno")
        # An omitted page can echo 0 even when explicit page 1 returns the same rows.
        if len(station_zones) == previous_count and not (page_number == 1 and page):
            raise ValueError("Danh sách station zone bị thiếu hoặc lặp trang.")
        params["pageno"] = (page_number if page_number is not None else int(data.get("pageno") or 0)) + 1

    candidates = [row for row in station_zones.values() if str(row.get("station_id")) == str(hub_id)]
    if not candidates:
        raise ValueError(f"Không tìm thấy station zone cho hub {hub_id}.")
    return max(candidates, key=lambda row: (
        int(row.get("division_version") or 0), int(row.get("start_effective_time") or 0), int(row["id"]),
    ))


def json_cell(value):
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fetch_zones(session, headers, hub_id, hub_name, station_zone_id):
    data = get_api_data(session, headers, ZONE_URL,
                        {"station_zone_id": station_zone_id, "zone_status": 0, "layer_id": 1})
    zones = data.get("list")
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
    parser.add_argument("--hubs", type=Path, default=DEFAULT_HUBS, help="Danh sách dự phòng để tra tên hub.")
    parser.add_argument("--hub-id", type=int, help="Mặc định dùng hub đang chọn trên SPX.")
    parser.add_argument("--all-hubs", action="store_true", help="Xuất zone cho tất cả hub trong danh sách SPX.")
    parser.add_argument("--station-zone-id", type=int, help="Chỉ định mã zone thay cho tự tra trên SPX.")
    parser.add_argument("--cookie-file")
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args(argv)
    if any(value is not None and value < 1 for value in (args.hub_id, args.station_zone_id)):
        parser.error("--hub-id và --station-zone-id phải lớn hơn 0.")
    if args.all_hubs and (args.hub_id is not None or args.station_zone_id is not None):
        parser.error("--all-hubs không dùng chung với --hub-id hoặc --station-zone-id.")

    try:
        session, headers, _ = build_session(args.cookie_file)
        with session:
            hubs = {hub["station_id"]: hub["station_name"] for hub in load_hubs(args.hubs)}
            hub_ids = all_station_ids(session, headers) if args.all_hubs else [args.hub_id or current_hub_id(session, headers)]
            rows = []
            errors = []
            for hub_id in hub_ids:
                try:
                    station_zone_id = args.station_zone_id
                    hub_name = hubs.get(hub_id, "")
                    if station_zone_id is None:
                        station_zone = find_station_zone(session, headers, hub_id)
                        station_zone_id = int(station_zone["id"])
                        hub_name = str(station_zone.get("station_name") or hub_name).strip()
                    if not hub_name:
                        raise ValueError(f"Không tìm thấy tên hub {hub_id} trong {args.hubs}.")
                    hub_rows = fetch_zones(session, headers, hub_id, hub_name, station_zone_id)
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"Hub {hub_id}: {exc}")
                    print(f"Hub {hub_id}: lỗi: {exc}", flush=True)
                    continue
                rows.extend(hub_rows)
                print(f"{hub_id} {hub_name}: {len(hub_rows)} zone", flush=True)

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
    if 'errors' in locals() and errors:
        print(f"Có lỗi ở {len(errors)} hub.")
        return 1
    return 0


if __name__ == "__main__":
    _configure_stdio()
    raise SystemExit(main())
