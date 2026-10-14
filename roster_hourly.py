"""Distinct people scheduled/present at each hour; timestamps are Asia/Saigon."""
from collections import defaultdict
from datetime import datetime
import json
import math

HOURLY_COLUMNS = ("shift_summary", "hourly_data_status", "missing_shift_time_people",
                  "open_clock_out_people",
                  *(key for hour in range(24) for key in (f"planned_{hour:02d}h", f"actual_{hour:02d}h")))


def number(value):
    try:
        result = float(value) if value not in (None, "") else None
        return result if result is not None and math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def summarize(cal_rows, att_rows, station_id, day_start, source, att_err=None, now=None):
    now = datetime.now(source.TZ).timestamp() if now is None else now
    planned = []
    actual = []
    shifts = defaultdict(set)
    attended = defaultdict(set)
    missing = set()
    open_out = set()
    parents = {}
    def find(token):
        parents.setdefault(token, token)
        if parents[token] != token:
            parents[token] = find(parents[token])
        return parents[token]
    def person(row, fallback):
        tokens = sorted(t for t in source._row_identity_tokens(row) if t.startswith("id:"))
        if not tokens:
            tokens = sorted(source._row_identity_tokens(row)) or [fallback]
        first = find(tokens[0])
        for token in tokens[1:]:
            parents[find(token)] = first
        return first
    def interval(start, end, slot=False):
        start, end = number(start), number(end)
        if start is None or end is None:
            return None
        if slot:
            if not (0 <= start < 86400 and 0 <= end <= 86400) or start == end:
                return None
            start, end = day_start + start, day_start + end
            if end < start:
                end += 86400
        if end <= start or start <= 0:
            return None
        return start, end
    for index, row in enumerate(cal_rows or []):
        if not source._is_ops_fm_lm_row(row):
            continue
        if not source._calendar_row_match(row, station_id, day_start)[0]:
            continue
        who = person(row, f"calendar:{index}")
        lf = row.get("list") or {}
        for event in lf.get("event_list") or []:
            if str(event.get("event_station_id")) != str(station_id):
                continue
            if not source._attendance_row_matches_day(event, day_start):
                continue
            times = interval(event.get("slot_time_start"), event.get("slot_time_end"), slot=True)
            if times is None:
                missing.add(who)
                continue
            planned.append((who, *times))
            shifts[times].add(who)
    for index, row in enumerate(att_rows or []):
        if not source._is_ops_fm_lm_row(row):
            continue
        if str(row.get("event_station_id")) != str(station_id):
            continue
        if not source._attendance_row_matches_day(row, day_start):
            continue
        who = person(row, f"attendance:{index}")
        add_actual(row, who, actual, open_out, now)
        times = interval(row.get("start_time"), row.get("end_time"))
        if times and (number(row.get("clock_in_time")) or 0) > 0:
            attended[times].add(who)
    result = {
        "hourly_data_status": "partial" if att_err or missing else "complete",
        "missing_shift_time_people": len({find(who) for who in missing}),
        "open_clock_out_people": len({find(who) for who in open_out}),
    }
    def clock_label(timestamp):
        d = datetime.fromtimestamp(timestamp, source.TZ)
        return d.strftime("%H:%M") + ("+1" if timestamp >= day_start+86400 else "")
    result["shift_summary"] = json.dumps([
        {"shift": f"{clock_label(start)}-{clock_label(end)}",
         "planned_people": len({find(p) for p in people}),
         "clocked_in_people": len({find(p) for p in attended[(start, end)]}) if not att_err else None}
        for (start, end), people in sorted(shifts.items())], ensure_ascii=False)
    for hour in range(24):
        point = day_start + hour * 3600
        result[f"planned_{hour:02d}h"] = len({find(who) for who, start, end in planned if start <= point < end})
        result[f"actual_{hour:02d}h"] = ("" if point > now or att_err else
            len({find(who) for who, start, end in actual if start <= point < end}))
    return result


def add_actual(row, who, actual, open_out, now):
    start = number(row.get("clock_in_time"))
    end = number(row.get("clock_out_time"))
    if start is None or start <= 0 or start > now:
        return
    if end is None or end <= 0:
        end = now + 0.001
        open_out.add(who)
    if end > start:
        actual.append((who, start, min(end, now + 0.001)))
