"""Fetch backlog, calculate DTC from delivered in Sheets, append snapshots."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

import calculate_hub_dtc as dtc
import export_backlog_eod as eod
import google_sheets_export as gs

COLUMNS = ("snapshot_id", *dtc.OUTPUT_COLUMNS)


def delivered_records(values):
    if not values:
        raise ValueError("Delivered tab is empty")
    headers = [str(v).strip() for v in values[0]]
    required = ("Date", "Hub Name", "#Delivered")
    if not all(headers.count(key) == 1 for key in required):
        raise ValueError("Delivered header requires unique Date, Hub Name, #Delivered columns")
    records = []
    for row in values[1:]:
        if not any(str(v).strip() for v in row):
            continue
        record = dict(zip(headers, [*row, *([""] * max(0, len(headers)-len(row)))]))
        raw_date = str(record["Date"]).strip()
        try:
            day = datetime.strptime(raw_date, "%Y-%m-%d").date()
        except ValueError:
            day = datetime.strptime(raw_date, "%d/%m/%Y").date()
        record["Date"] = day.isoformat()
        records.append(record)
    return records


def snapshot_rows(results):
    rows = [{key: row.get(key, "") for key in dtc.OUTPUT_COLUMNS} for row in results]
    canonical = sorted(rows, key=lambda r: str(r["station_id"]))
    snapshot_id = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
    return [{"snapshot_id": snapshot_id, **row} for row in rows]


def append_snapshot(spreadsheet, title, rows):
    if not rows:
        raise ValueError("No snapshot rows")
    import gspread
    try:
        sheet = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        sheet = spreadsheet.add_worksheet(title=title, rows=max(1000, len(rows)+1), cols=len(COLUMNS))
    existing = sheet.get_all_values()
    if existing and existing[0] != list(COLUMNS):
        raise ValueError("History tab header differs; choose a new empty tab. Existing data preserved.")
    seen = {(row[0], row[2]) for row in existing[1:] if len(row) > 2}
    pending = [r for r in rows if (r["snapshot_id"], str(r["station_id"])) not in seen]
    values = [[r.get(key, "") for key in COLUMNS] for r in pending]
    if not existing:
        values.insert(0, list(COLUMNS))
    if values:
        sheet.append_rows(values, value_input_option="RAW", insert_data_option="INSERT_ROWS",
                          table_range="A1:N")
    return len(pending)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--google-sheet-id", default=os.environ.get("DTC_GOOGLE_SHEET_ID"))
    parser.add_argument("--delivered-tab", default=os.environ.get("DTC_DELIVERED_TAB"))
    parser.add_argument("--history-tab", default="DTC History")
    parser.add_argument("--google-credentials")
    parser.add_argument("--delivered-csv", help="Optional local delivered source for offline replay")
    parser.add_argument("--backlog", help="Replay existing detailed backlog CSV instead of fetching fresh APIs")
    parser.add_argument("--hubs", default=str(eod.source.DEFAULT_HUBS))
    parser.add_argument("--cookie-file")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out-dir")
    parser.add_argument("--no-google-sheet", action="store_true")
    args = parser.parse_args(argv)
    needs_sheet = not args.no_google_sheet or not args.delivered_csv
    if needs_sheet and not args.google_sheet_id:
        parser.error("Provide --google-sheet-id ID (or DTC_GOOGLE_SHEET_ID)")
    if not args.delivered_csv and not args.delivered_tab:
        parser.error("Provide --delivered-tab with the exact delivered tab title")
    if args.delivered_tab == args.history_tab:
        parser.error("Delivered and history tabs must have different names")
    spreadsheet = None
    if needs_sheet:
        credentials = gs.resolve_credentials_path(args.google_credentials)
        if credentials is None:
            parser.error("Google credentials not found")
        client, _, _ = gs._authorize_gspread(credentials)
        spreadsheet = client.open_by_key(args.google_sheet_id)
    delivered = (dtc.read_csv(args.delivered_csv) if args.delivered_csv else
                 delivered_records(spreadsheet.worksheet(args.delivered_tab).get_all_values()))
    stamp = datetime.now(eod.source.TZ).strftime("%Y%m%d_%H%M%S_%f")
    out = Path(args.out_dir) if args.out_dir else dtc.ROOT / "output" / "dtc_history" / stamp
    out.mkdir(parents=True, exist_ok=True)
    if args.backlog:
        backlog_path = Path(args.backlog)
        details = backlog_path.with_name("backlog_eod_details.csv")
        if backlog_path.name == "backlog_eod.csv" and details.is_file():
            backlog_path = details
    else:
        flags = ["--hubs", args.hubs, "--workers", str(args.workers),
                 "--out-dir", str(out / "backlog"), "--no-google-sheet"]
        if args.cookie_file:
            flags += ["--cookie-file", args.cookie_file]
        if eod.main(flags) != 0:
            print("Backlog incomplete; no history uploaded.")
            return 1
        backlog_path = out / "backlog" / "backlog_eod_details.csv"
    results, unmatched = dtc.calculate(delivered, dtc.read_csv(backlog_path))
    for result in results:
        result["inbound"] = result.get(eod.INBOUND_FIELD, result.get("inbound", ""))
    rows = snapshot_rows(results)
    if not rows:
        raise ValueError("Backlog snapshot empty")
    path = out / "dtc_snapshot.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    report = {"backlog_source": str(backlog_path.resolve()), "unmatched_delivered": unmatched,
              "unavailable": [{"station_id": r["station_id"], "reason": r["dtc_status"]}
                              for r in results if r["dtc_status"] != "complete"]}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(rows)} hubs: {path}; unavailable DTC: {len(report['unavailable'])}")
    if not args.no_google_sheet:
        added = append_snapshot(spreadsheet, args.history_tab, rows)
        print(f"Appended {added} rows to {args.history_tab}; skipped {len(rows)-added} existing rows.")
    return 0


if __name__ == "__main__":
    eod.source._configure_stdio()
    raise SystemExit(main())
