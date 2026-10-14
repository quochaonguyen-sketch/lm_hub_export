"""Export FM volume/progress and seller pending pickup backlog to separate tabs."""
from __future__ import annotations

import argparse
import csv
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests
import export_lm_hubs as source
from spx_cookies import CookieError, build_session
from export_backlog_eod import count_value
from google_sheets_export import GoogleSheetsError, push_csv_to_tab

ENDPOINTS = {
    "volume": "operation__fm_order_volume_hub__10m",
    "progress": "operation__fm_order_progress_hub__10m",
    "backlog": "operation__fm__order_pending_from_item_backlog_hub__10m_v2",
}
METRICS = {
    "volume": {
        "inbound": "total_inbounded_order_qty_eoh",
        "outbound": "total_outbounded_order_qty_eoh",
        "picked": "total_picked_order_qty_eoh",
    },
    "progress": {
        "pending_outbound": "in_hub_order_qty_td",
        "pending_pickup": "from_seller_pending_pickup_order_qty_td",
        "pending_pickup_svp": "from_svp_pending_pickup_order_qty_td",
        "pending_pickup_total": "pending_pickup_order_qty_td",
        "pickup_done": "pickup_done_order_qty_td",
        "hub_received": "hub_received_order_qty_td",
        "hub_packing_packed": "hub_packing_packed_order_qty_td",
        "hub_lh_packing_packed": "hub_lh_packing_packed_order_qty_td",
        "hub_soc_transporting": "hub_soc_transporting_order_qty_td",
        "fm_side_orders": "fm_side_order_qty_td",
    },
    "backlog": {
        f"pending_pickup_from_seller_backlog{age}":
        f"pending_pickup_from_seller_backlog{age}_order_qty_td"
        for age in ("_1_2_days", "_3_5_days", "_gt_5_days", "")
    },
}
COLUMNS = ("snapshot_date", "station_id", "station_name", "fetched_at",
           *METRICS["volume"], *METRICS["progress"], *METRICS["backlog"],
           "volume_update_at", "progress_update_at", "backlog_update_at",
           "volume_data_status", "backlog_data_status", "data_status", "error")
EXPORT_FIELDS = {
    "snapshot_date": "snapshot_date",
    "station_id": "station_id",
    "station_name": "station_name",
    "Total FM Inbound": "inbound",
    "Outbound": "outbound",
    "Picked": "picked",
    "pending_outbound": "pending_outbound",
    "pending_pickup_total": "pending_pickup_total",
    "handover": "pickup_done",
    "progress_update_at": "progress_update_at",
    "data_status": "volume_data_status",
    "fetched_at": "fetched_at",
}
BACKLOG_EXPORT_FIELDS = (
    "snapshot_date", "station_id", "station_name", *METRICS["backlog"], "fetched_at",
)
BACKLOG_SHEET_TAB = "FM Pending Pickup Backlog D0"


def export_row(result):
    return {header: result.get(key, "") for header, key in EXPORT_FIELDS.items()}


def backlog_export_row(result):
    return {header: result.get(header, "") for header in BACKLOG_EXPORT_FIELDS}


AUTH_RETCODE = "993000161"
AUTH_EXIT_CODE = 4


class AuthenticationError(ValueError):
    def __init__(self, message, payload=None):
        super().__init__(message)
        self.payload = payload


class NoDataError(ValueError):
    pass


def fetch_api(session, headers, api, station_id, auth_failed=None):
    body = ({"station_id_list": [int(station_id)]} if api == "backlog"
            else {"station_id": int(station_id)})
    for attempt in range(2):
        if auth_failed is not None and auth_failed.is_set():
            raise AuthenticationError("Stopped: SPX authentication failed; refresh cookie")
        response = session.post(source.API_BASE + ENDPOINTS[api], headers=headers, json=body, timeout=60)
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and str(payload.get("retcode")) == AUTH_RETCODE:
            if auth_failed is not None:
                auth_failed.set()
            raise AuthenticationError(f"API retcode={AUTH_RETCODE}: {payload.get('message') or 'Authentication failed'}", payload)
        if (api != "backlog" and isinstance(payload, dict)
                and str(payload.get("retcode")) == "-21001" and attempt == 0):
            body = {"is_all": 0, "station_id": int(station_id)}
            continue
        return payload


def hub_row(payload, station_id):
    if not isinstance(payload, dict) or payload.get("retcode") != 0:
        raise ValueError(f"API retcode={payload.get('retcode') if isinstance(payload, dict) else None}: "
                         f"{payload.get('message', '') if isinstance(payload, dict) else ''}")
    data = payload.get("data")
    if data is None or data == {} or data == [] or data == {"list": []}:
        raise NoDataError("API returned no data for this hub")
    if isinstance(data, dict) and "list" not in data:
        rows = [data]
    else:
        rows = data.get("list") if isinstance(data, dict) else data
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("Expected one hub object in API data")
    row = rows[0]
    if row.get("station_id") is not None and str(row["station_id"]) != str(station_id):
        raise ValueError(f"Wrong hub: expected {station_id}, got {row['station_id']}")
    return row


def fetch_hub(hub, cookie_file, auth_failed=None):
    now = datetime.now(source.TZ)
    result = dict.fromkeys(COLUMNS, "")
    result.update(hub, snapshot_date=now.date().isoformat(), fetched_at=now.isoformat())
    raw = {"station_id": hub["station_id"], "fetched_at": result["fetched_at"], "responses": {}}
    if auth_failed is not None and auth_failed.is_set():
        result.update(data_status="error", volume_data_status="error", backlog_data_status="error",
                      error="Stopped: SPX authentication failed; refresh cookie")
        raw["error"] = result["error"]
        return result, raw
    errors = []
    empty_apis = []
    api_status = {}
    session, headers, _ = build_session(cookie_file)
    try:
        for api in ENDPOINTS:
            try:
                payload = fetch_api(session, headers, api, hub["station_id"], auth_failed)
                raw["responses"][api] = payload
                row = hub_row(payload, hub["station_id"])
                values = {name: count_value(row, field) for name, field in METRICS[api].items()}
                result.update(values)
                result[f"{api}_update_at"] = row.get("update_at_timestamp", "")
                api_status[api] = "complete"
            except NoDataError:
                empty_apis.append(api)
                api_status[api] = "no_data"
            except (requests.RequestException, ValueError) as exc:
                api_status[api] = "error"
                if isinstance(exc, AuthenticationError) and exc.payload is not None:
                    raw["responses"][api] = exc.payload
                errors.append(f"{api}: {exc}")
    finally:
        session.close()
    result["data_status"] = "error" if errors else "no_data" if empty_apis else "complete"
    volume_statuses = [api_status[api] for api in ("volume", "progress")]
    result["volume_data_status"] = ("error" if "error" in volume_statuses else
                                    "no_data" if "no_data" in volume_statuses else "complete")
    result["backlog_data_status"] = api_status["backlog"]
    if empty_apis:
        errors.append("No data: " + ", ".join(empty_apis))
    result["error"] = "; ".join(errors)
    raw["error"] = result["error"]
    return result, raw


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hubs", default=str(source.DEFAULT_HUBS))
    parser.add_argument("--cookie-file")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out-dir")
    parser.add_argument("--google-sheet-id", help="If provided, also export to this spreadsheet")
    parser.add_argument("--google-sheet-tab", default="FM Order Volume D0")
    parser.add_argument("--google-backlog-tab", default=BACKLOG_SHEET_TAB)
    parser.add_argument("--google-credentials")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("workers must be >=1")
    if args.google_sheet_tab.strip() == args.google_backlog_tab.strip():
        parser.error("Volume and backlog must use separate Google Sheets tabs")
    hubs = list({h["station_id"]: h for h in source.load_hubs(args.hubs)}.values())
    try:
        session, _, cookie_path = build_session(args.cookie_file)
        session.close()
    except CookieError as exc:
        print(exc)
        return 2
    stamp = datetime.now(source.TZ).strftime("%Y%m%d_%H%M%S_%f")
    out = Path(args.out_dir) if args.out_dir else source.PACK_ROOT / "output" / "fm_hubs" / stamp
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    complete = 0
    volume_complete = 0
    backlog_complete = 0
    no_data = 0
    auth_failed = threading.Event()
    csv_path = out / "fm_hubs.csv"
    backlog_csv_path = out / "fm_pending_pickup_backlog.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as csv_file, \
         backlog_csv_path.open("w", encoding="utf-8-sig", newline="") as backlog_csv_file, \
         (out / "raw_responses.jsonl").open("w", encoding="utf-8") as raw_file, \
         ThreadPoolExecutor(max_workers=args.workers) as pool:
        writer = csv.DictWriter(csv_file, fieldnames=list(EXPORT_FIELDS))
        writer.writeheader()
        backlog_writer = csv.DictWriter(backlog_csv_file, fieldnames=BACKLOG_EXPORT_FIELDS)
        backlog_writer.writeheader()
        for result, raw in pool.map(lambda hub: fetch_hub(hub, str(cookie_path), auth_failed), hubs):
            if result["volume_data_status"] == "complete":
                writer.writerow(export_row(result))
                volume_complete += 1
            if result["backlog_data_status"] == "complete":
                backlog_writer.writerow(backlog_export_row(result))
                backlog_complete += 1
            raw_file.write(json.dumps(raw, ensure_ascii=False) + "\n")
            failed += result["data_status"] == "error"
            complete += result["data_status"] == "complete"
            no_data += result["data_status"] == "no_data"
            print(f'{result["station_id"]}: {result["data_status"]} {result["error"]}', flush=True)
    print(f"Saved: {csv_path}; complete={complete}; no_data={no_data}; failed={failed}")
    print(f"Saved: {backlog_csv_path}; volume_complete={volume_complete}; backlog_complete={backlog_complete}")
    if auth_failed.is_set():
        print("SPX authentication failed (993000161): refresh cookie and rerun. Google Sheets unchanged.")
        return AUTH_EXIT_CODE
    if args.google_sheet_id:
        sheet_failed = False
        for path, tab, count in (
            (csv_path, args.google_sheet_tab, volume_complete),
            (backlog_csv_path, args.google_backlog_tab, backlog_complete),
        ):
            if not count:
                print(f"Google Sheets skipped ({tab}): no complete hub data")
                continue
            try:
                push_csv_to_tab(path, tab, args.google_sheet_id,
                                args.google_credentials, migrate_legacy=False)
            except GoogleSheetsError as exc:
                print(exc)
                sheet_failed = True
        if sheet_failed:
            return 1
    return 0 if volume_complete or backlog_complete else 1


if __name__ == "__main__":
    source._configure_stdio()
    raise SystemExit(main())
