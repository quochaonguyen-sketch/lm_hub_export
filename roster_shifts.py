"""Compact roster rows: one hub/date/shift, with distinct people by labor type."""
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from roster_hourly import number

SHIFT_COLUMNS = (
    "event_date_iso", "shift", "shift_start", "shift_end",
    "planned_people", "planned_fte", "planned_bpo", "planned_os",
    "actual_people", "actual_fte", "actual_bpo", "actual_os",
)
SHIFT_TAB = "Roster Shifts D0"


def csv_path(summary_path):
    path = Path(summary_path)
    return path.with_name(path.stem + "_shifts" + path.suffix)


def summarize(cal_rows, att_rows, station_id, day_start, source, att_err=None, now=None):
    now = datetime.now(source.TZ).timestamp() if now is None else now
    parents = {}
    planned, actual = defaultdict(list), defaultdict(list)
    event_shifts = {}

    def find(token):
        parents.setdefault(token, token)
        if parents[token] != token:
            parents[token] = find(parents[token])
        return parents[token]

    def person(row, fallback):
        identities = source._row_identity_tokens(row)
        tokens = sorted(t for t in identities if t.startswith("id:"))
        tokens = tokens or sorted(identities) or [fallback]
        root = find(tokens[0])
        for token in tokens[1:]:
            parents[find(token)] = root
        return root

    def times(start, end, slot=False):
        start, end = number(start), number(end)
        if start is None or end is None or start == end:
            return None
        if slot:
            if not (0 <= start < 86400 and 0 <= end <= 86400):
                return None
            start, end = day_start + start, day_start + end
        if end < start:
            end += 86400
        return (start, end) if 0 < start < end else None

    def labor(row):
        return source._map_labor_type(*source._row_agency_contract(row))

    for index, row in enumerate(cal_rows or []):
        if not source._is_ops_fm_lm_row(row):
            continue
        if not source._calendar_row_match(row, station_id, day_start)[0]:
            continue
        who = person(row, f"calendar:{index}")
        for event in (row.get("list") or {}).get("event_list") or []:
            if str(event.get("event_station_id")) != str(station_id):
                continue
            if not source._attendance_row_matches_day(event, day_start):
                continue
            shift = times(event.get("slot_time_start"), event.get("slot_time_end"), True)
            if shift is None:
                continue
            planned[shift].append((who, labor(row)))
            if event.get("event_id") is not None:
                event_shifts[(who, str(event["event_id"]))] = shift

    for index, row in enumerate(att_rows or []):
        if not source._is_ops_fm_lm_row(row):
            continue
        if str(row.get("event_station_id")) != str(station_id):
            continue
        if not source._attendance_row_matches_day(row, day_start):
            continue
        who = person(row, f"attendance:{index}")
        clock_in = number(row.get("clock_in_time")) or 0
        if not (0 < clock_in <= now):
            continue
        shift = next((value for (p, event), value in event_shifts.items()
                      if find(p) == find(who) and event == str(row.get("event_id"))), None)
        shift = shift or times(row.get("start_time"), row.get("end_time"))
        if shift:
            kind = labor(row)
            if not any(source._row_agency_contract(row)):
                kind = next((kind for p, kind in planned[shift] if find(p) == find(who)), kind)
            actual[shift].append((who, kind))

    def counts(records, prefix):
        # Resolve aliases after all rows were read; duplicate identities count once.
        people = {find(who): kind for who, kind in records}
        return {prefix + "_people": len(people),
                **{prefix + "_" + kind.lower(): sum(v == kind for v in people.values())
                   for kind in ("FTE", "BPO", "OS")}}

    rows = []
    for start, end in sorted(planned.keys() | actual.keys()):
        begin, finish = (datetime.fromtimestamp(t, source.TZ) for t in (start, end))
        rows.append({
            "event_date_iso": datetime.fromtimestamp(day_start, source.TZ).strftime("%Y-%m-%d"),
            "shift": begin.strftime("%H:%M") + "-" + finish.strftime("%H:%M")
                     + ("+1" if finish.date() > begin.date() else ""),
            "shift_start": begin.isoformat(), "shift_end": finish.isoformat(),
            **counts(planned[(start, end)], "planned"),
            **({key: "" for key in SHIFT_COLUMNS if key.startswith("actual_")}
               if att_err else counts(actual[(start, end)], "actual")),
        })
    return rows
