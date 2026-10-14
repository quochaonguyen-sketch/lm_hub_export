"""Join delivered CSV with backlog snapshot; DTC = backlog / mean delivered."""
from __future__ import annotations

import argparse
import csv
import json
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

from export_backlog_eod import INBOUND_FIELD, count_value

ROOT = Path(__file__).resolve().parent
OUTPUT_COLUMNS = (
    "snapshot_date", "station_id", "station_name", "fetched_at",
    "backlog_d_minus_1", "inbound", "backlog_eod_total",
    "delivered_period_start", "delivered_period_end", "delivered_days",
    "delivered_total_14d", "delivered_avg_14d", "dtc_days",
)


def name_key(value):
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def calculate(delivered, backlog):
    history = defaultdict(dict)
    names = {}
    for row in delivered:
        key = name_key(row["Hub Name"])
        day = date.fromisoformat(row["Date"])
        if day in history[key]:
            raise ValueError(f"Duplicate hub/date: {row['Hub Name']} / {day}")
        history[key][day] = (count_value(row, "#Delivered")
                             if str(row.get("#Delivered") or "").strip() else None)
        names[key] = row["Hub Name"]
    results = []
    seen = set()
    for row in backlog:
        key = name_key(row["station_name"])
        if key in seen:
            raise ValueError(f"Duplicate backlog hub name: {row['station_name']}")
        seen.add(key)
        snapshot_day = date.fromisoformat(row["snapshot_date"])
        # Only completed days before the backlog snapshot; no future leakage.
        days = sorted(day for day, value in history.get(key, {}).items()
                      if day < snapshot_day and value is not None)[-14:]
        total = sum(history[key][day] for day in days) if days else ""
        result = dict(row)
        result["inbound"] = row.get(INBOUND_FIELD, row.get("lm_hub_total_forward_inbound_lt_hub_cot_order_qty_eod", ""))
        result.update(delivered_period_start=days[0].isoformat() if days else "",
                      delivered_period_end=days[-1].isoformat() if days else "",
                      delivered_days=len(days), delivered_total_14d=total,
                      delivered_avg_14d="", dtc_days="", dtc_status="complete",
                      missing_calendar_dates="")
        if days:
            result["missing_calendar_dates"] = ";".join(
                date.fromordinal(d).isoformat() for d in range(days[0].toordinal(), days[-1].toordinal()+1)
                if date.fromordinal(d) not in days)
        if len(days) < 14:
            result["dtc_status"] = "missing_delivered" if not days else "insufficient_delivered_days"
        else:
            average = total / 14
            result["delivered_avg_14d"] = round(average, 6)
            if row.get("data_status") != "complete":
                result["dtc_status"] = "backlog_error"
            else:
                try:
                    backlog_count = count_value(row, "backlog_eod_total")
                except ValueError:
                    result["dtc_status"] = "invalid_backlog"
                else:
                    if total == 0:
                        result["dtc_status"] = "zero_delivered"
                    else:
                        result["dtc_days"] = round(backlog_count * 14 / total, 6)
        results.append(result)
    unmatched = [{"hub_name": names[key], "available_days": len(history[key])}
                 for key in history if key not in seen]
    return results, unmatched


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delivered", default=str(ROOT / "1. Database back-end - Delivered 14d.csv"))
    parser.add_argument("--backlog", help="Defaults to newest backlog_eod snapshot directory")
    parser.add_argument("--out", help="Defaults to dtc_hubs.csv beside backlog CSV")
    args = parser.parse_args(argv)
    candidates = sorted((ROOT / "output" / "backlog_eod").glob("*/backlog_eod.csv"))
    if not args.backlog and not candidates:
        parser.error("No backlog snapshot found. Run export_backlog_eod.py first.")
    backlog_path = Path(args.backlog) if args.backlog else candidates[-1]
    details_path = backlog_path.with_name("backlog_eod_details.csv")
    if backlog_path.name == "backlog_eod.csv" and details_path.is_file():
        backlog_path = details_path
    results, unmatched = calculate(read_csv(args.delivered), read_csv(backlog_path))
    if not results:
        parser.error("Backlog CSV is empty")
    out = Path(args.out) if args.out else backlog_path.with_name("dtc_hubs.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    report = {
        "formula": "backlog_eod_total / (delivered_total_14d / 14)",
        "window": "latest 14 available dates per hub strictly before snapshot_date",
        "delivered_source": str(Path(args.delivered).resolve()),
        "backlog_source": str(backlog_path.resolve()),
        "rows": len(results),
        "complete": sum(r["dtc_status"] == "complete" for r in results),
        "unmatched_delivered_hubs": unmatched,
        "unavailable": [{"hub": r["station_name"], "reason": r["dtc_status"]}
                        for r in results if r["dtc_status"] != "complete"],
    }
    out.with_suffix(".report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Saved: {out}")
    return 0


if __name__ == "__main__":
    import export_lm_hubs as source
    source._configure_stdio()
    raise SystemExit(main())
