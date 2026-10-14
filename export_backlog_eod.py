"""Snapshot per-hub EOD backlog from operation progress and backlog APIs."""
from __future__ import annotations

import argparse
import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests

import export_lm_hubs as source
from google_sheets_export import GoogleSheetsError, push_csv_to_tab
from spx_cookies import CookieError, build_session

INBOUND_FIELD = "lm_hub_inbounded_cot_order_qty_eod"
ENDPOINTS = {
    "operation": "operation__lm_forecast__10m_v3",
    "backlog": "operation__lm_backlog__10m_v3",
}
AGES = tuple(f"eq_{day}d" for day in range(1, 7)) + ("gte_7d",)
COLUMNS = (
    "snapshot_date", "station_id", "station_name", "fetched_at", "backlog_prefix",
    *(f"backlog_{age}" for age in AGES), "backlog_d_minus_1", INBOUND_FIELD,
    "backlog_eod_total", "operation_update_at", "backlog_update_at", "data_status", "error",
)
EXPORT_COLUMNS = ("station_id", "station_name", "fetched_at", "total_backlog_d0", "inbound")
SHEET_TAB = "Backlog EOD"


def compact_row(result):
    return {"station_id": result["station_id"], "station_name": result["station_name"],
            "fetched_at": result["fetched_at"],
            "total_backlog_d0": result["backlog_eod_total"], "inbound": result[INBOUND_FIELD]}


def count_value(row, key):
    value = row.get(key)
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        raise ValueError(f"Missing/null count: {key}")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid count: {key}") from exc
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError(f"Invalid nonnegative integer: {key}")
    return int(number)


def extract_hub(payload, station_id):
    if not isinstance(payload, dict) or payload.get("retcode") != 0:
        code = payload.get("retcode") if isinstance(payload, dict) else None
        raise ValueError(f"API retcode={code}")
    data = payload.get("data")
    rows = data.get("list", [data]) if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError("API returned no hub rows")
    matching = [r for r in rows if str(r.get("station_id")) == str(station_id)]
    if len(matching) == 1:
        return matching[0]
    # Single-row responses can omit station_id when the request already scopes the hub.
    if len(rows) == 1 and rows[0].get("station_id") is None:
        return rows[0]
    raise ValueError(f"Missing/ambiguous hub row for station_id={station_id}")


def fetch_payload(session, headers, endpoint, station_id, retries):
    for attempt in range(retries + 1):
        try:
            response = session.post(
                source.API_BASE + endpoint, headers=headers,
                json={"is_all": 0, "station_id": int(station_id)}, timeout=60,
            )
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < retries:
                    time.sleep(min(2 ** attempt, 8))
                    continue
            response.raise_for_status()
            return response.json()
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                raise
            time.sleep(min(2 ** attempt, 8))


def fetch_hub(hub, cookie_file, prefix, retries):
    fetched_at = datetime.now(source.TZ)
    result = dict.fromkeys(COLUMNS, "")
    result.update(hub, snapshot_date=fetched_at.date().isoformat(),
                  fetched_at=fetched_at.isoformat(), backlog_prefix=prefix)
    raw = {"station_id": hub["station_id"], "fetched_at": result["fetched_at"], "responses": {}}
    errors = []
    session, headers, _ = build_session(cookie_file)
    try:
        for api, endpoint in ENDPOINTS.items():
            try:
                payload = fetch_payload(session, headers, endpoint, hub["station_id"], retries)
                raw["responses"][api] = payload
                row = extract_hub(payload, hub["station_id"])
                result[f"{api}_update_at"] = row.get("update_at_timestamp", "")
                if api == "operation":
                    result[INBOUND_FIELD] = count_value(row, INBOUND_FIELD)
                else:
                    values = {age: count_value(row, f"{prefix}_to_deliver_backlog_{age}_order_qty_td")
                              for age in AGES}
                    result.update({f"backlog_{age}": value for age, value in values.items()})
                    result["backlog_d_minus_1"] = sum(values.values())
            except (requests.RequestException, ValueError) as exc:
                errors.append(f"{api}: {exc}")
    finally:
        session.close()
    if not errors:
        result["backlog_eod_total"] = result["backlog_d_minus_1"] + result[INBOUND_FIELD]
    result["data_status"] = "error" if errors else "complete"
    result["error"] = "; ".join(errors)
    raw["error"] = result["error"]
    return result, raw


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hubs", default=str(source.DEFAULT_HUBS))
    parser.add_argument("--cookie-file")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--backlog-prefix", choices=("lm_in_hub", "lm_hub"), default="lm_hub",
                        help="Exact API field family; no automatic fallback between families.")
    parser.add_argument("--out-dir", help="Default: output/backlog_eod/<VN timestamp>")
    parser.add_argument("--google-sheet-id", help="Existing shared Sheets configuration by default")
    parser.add_argument("--google-credentials", help="Service-account or OAuth token JSON")
    parser.add_argument("--google-sheet-tab", default=SHEET_TAB)
    parser.add_argument("--no-google-sheet", action="store_true", help="Export local CSV only")
    args = parser.parse_args(argv)
    if args.workers < 1 or args.retries < 0:
        parser.error("workers must be >= 1 and retries >= 0")
    hubs = list({h["station_id"]: h for h in source.load_hubs(args.hubs)}.values())
    try:
        session, _, cookie_path = build_session(args.cookie_file)
        session.close()
    except CookieError as exc:
        print(exc)
        return 2
    stamp = datetime.now(source.TZ).strftime("%Y%m%d_%H%M%S_%f")
    out = Path(args.out_dir) if args.out_dir else source.PACK_ROOT / "output" / "backlog_eod" / stamp
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    with (out / "backlog_eod.csv").open("w", encoding="utf-8-sig", newline="") as csv_file, \
         (out / "backlog_eod_details.csv").open("w", encoding="utf-8-sig", newline="") as details_file, \
         (out / "raw_responses.jsonl").open("w", encoding="utf-8") as raw_file, \
         ThreadPoolExecutor(max_workers=args.workers) as pool:
        writer = csv.DictWriter(csv_file, fieldnames=EXPORT_COLUMNS)
        writer.writeheader()
        details_writer = csv.DictWriter(details_file, fieldnames=COLUMNS)
        details_writer.writeheader()
        results = pool.map(lambda hub: fetch_hub(hub, str(cookie_path), args.backlog_prefix, args.retries), hubs)
        for result, raw in results:
            writer.writerow(compact_row(result))
            details_writer.writerow(result)
            raw_file.write(json.dumps(raw, ensure_ascii=False) + "\n")
            failed += result["data_status"] != "complete"
            print(f'{result["station_id"]}: {result["data_status"]} total={result["backlog_eod_total"]} {result["error"]}', flush=True)
    print(f"Saved: {out / 'backlog_eod.csv'} | complete={len(hubs)-failed}, failed={failed}")
    if not args.no_google_sheet:
        if failed:
            print("Google Sheets skipped: incomplete hub data. Fix errors and rerun.")
        else:
            try:
                push_csv_to_tab(out / "backlog_eod.csv", args.google_sheet_tab,
                                spreadsheet_id=args.google_sheet_id,
                                credentials_path=args.google_credentials, migrate_legacy=False)
            except GoogleSheetsError as exc:
                print(f"Google Sheets failed: {exc}")
                return 1
    return 1 if failed else 0


if __name__ == "__main__":
    source._configure_stdio()
    raise SystemExit(main())
