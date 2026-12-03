"""Test the new Attendance event APIs independently of the existing exporter.

Run: py -3.14 attendance_event_api_test.py --station-id 5661
All hubs: py -3.14 attendance_event_api_test.py --all-hubs
Only reads SPX; writes CSV/JSON under output/attendance_event_test. Cache disabled.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import time
from datetime import date, datetime, time as midnight, timedelta, timezone
from pathlib import Path

import requests

from spx_cookies import CookieError, build_session

ROOT = Path(__file__).resolve().parent
TZ = timezone(timedelta(hours=7))
EVENT_URL = "https://spx.shopee.vn/api/wfm/admin/roster_planning/event/event_list_v2"
STAFF_URL = "https://spx.shopee.vn/api/wfm/admin/roster_planning/event/event_detail_staff_list"
ALL_STAFF_URL = "https://spx.shopee.vn/api/wfm/admin/roster_planning/event/event_detail_all_staff_list"
ACTUAL_CHECK_COLUMNS = ("actual_detail_headcount", "actual_detail_gap", "actual_detail_error")
DEBUG_COLUMNS = ("date", "station_id", "station_name", "event_id", "department", "shift_date_iso", "shift", "ended",
    "scheduled_headcount", "planned_headcount", "actual_headcount", "male_actual_headcount",
    "female_actual_headcount", "agency_actual", "classified_actual_headcount", "actual_headcount_gap",
    "detail_source", "staff_rows", "clocked_in", "claim_count", "missing_checkout_count",
    "avg_work_hours", "ot_people", "ot_hours", "classification_status", "fte_inferred_count", "os_inferred_count", "api2_primary_error", "labor_error", "error",
    *ACTUAL_CHECK_COLUMNS)
SHIFT_COLUMNS = ("station_id", "station_name", "event_date_iso", "shift_date_iso", "shift",
    "planned_people", "actual_people", "actual_fte", "actual_bpo", "actual_os", "male_count", "female_count", "unknown_gender_count",
    "avg_work_hours", "ot_people", "ot_hours", "classification_status", "fetched_at")
HUB_COLUMNS = ("station_id", "station_name", "event_date_iso", "scheduled_count", "present_count",
    "fte_count", "os_count", "bpo_count", "attendance_pct", "male_count", "female_count", "unknown_gender_count",
    "avg_work_hours", "ot_people", "ot_hours", "classification_status", "fetched_at")
STAFF_COLUMNS = ("event_date", "event_station_id", "event_id", "slot_code", "detail_source",
    "id", "staff_id", "biz_staff_id", "staff_name", "agency_name", "contract_type_name", "department_name", "gender", "gender_name",
    "clock_in_time", "clock_out_time", "clock_in_vn", "clock_out_vn", "clock_in_status_name", "clock_out_status_name",
    "attendance_status", "labor_type", "counted_in_labor", "exclusion_reason",
    "work_hours", "ot_hours", "work_hours_source", "work_hours_error")
ACTUAL_STAFF_COLUMNS = ("event_date", "event_station_id", "event_id", "slot_code",
    "biz_staff_id", "staff_id", "id", "staff_name", "agency_name", "contract_type_name",
    "clock_in_vn", "clock_out_vn", "attendance_status", "counted_in_actual")
REVIEW_COLUMNS = ("station_id", "station_name", "event_date_iso", "event_id", "shift_date_iso", "shift", "actual_people",
    "actual_fte", "actual_bpo", "actual_os", "classified_actual_headcount", "actual_headcount_gap",
    "classification_status", "fte_inferred_count", "os_inferred_count", "detail_source", "api2_primary_error",
    "biz_staff_id", "staff_id", "staff_name", "contract_type_name", "agency_name", "attendance_status",
    "labor_type", "counted_in_labor", "exclusion_reason", "clock_in_vn", "clock_out_vn", "gender_name",
    "work_hours", "ot_hours", "error", "review_note", "fetched_at")


class ApiError(RuntimeError):
    pass


def integer(value):
    try:
        value = float(value)
        return int(value) if math.isfinite(value) and value >= 0 and value.is_integer() else None
    except (TypeError, ValueError):
        return None


def day_start(day):
    return int(datetime.combine(day, midnight.min, TZ).timestamp())


def local_stamp(value):
    value = integer(value)
    return datetime.fromtimestamp(value, TZ).isoformat() if value else ""


def gender_label(value):
    return {1: "Nam", 2: "Nữ", 3: "Chưa rõ"}.get(integer(value), "Chưa rõ")


def attendance_status(row):
    clock_in = (integer(row.get("clock_in_time")) or 0) > 0
    clock_out = (integer(row.get("clock_out_time")) or 0) > 0
    if clock_out:
        return "Có mặt" if clock_in else "Claim"
    return "Có mặt" if clock_in else "Không có mặt"


def working_time(row, now):
    """Use actual elapsed time, preserving the strict OT threshold before rounding."""
    begin = integer(row.get("clock_in_time")) or 0
    checkout = integer(row.get("clock_out_time")) or 0
    if not begin:
        return dict(work_seconds=None, ot_seconds=None, work_hours=None, ot_hours=None,
                    work_hours_source="missing_checkin", work_hours_error="Thiếu check-in; không suy ra giờ làm")
    end = checkout or now
    if end < begin or begin > now or checkout > now:
        return dict(work_seconds=None, ot_seconds=None, work_hours=None, ot_hours=None,
                    work_hours_source="invalid", work_hours_error="Giờ chấm công không hợp lệ")
    seconds = end - begin
    excess = seconds - 9 * 3600
    ot_seconds = excess if excess > 3600 else 0
    return dict(work_seconds=seconds, ot_seconds=ot_seconds, work_hours=round(seconds / 3600, 2),
                ot_hours=int(ot_seconds // 3600), work_hours_source="checkout" if checkout else "in_progress",
                work_hours_error="")


def working_totals(annotated, actual, has_details):
    # One staff identity per shift, including OS detailed in API2; no estimated Claim check-in.
    known, seen = [], set()
    for row in annotated:
        key = row.get("biz_staff_id") or row.get("staff_id") or row.get("id")
        if key in (None, "") or str(key) in seen or row["work_seconds"] is None:
            continue
        seen.add(str(key))
        known.append(row)
    seconds = sum(row["work_seconds"] for row in known)
    ot_seconds = sum(row["ot_seconds"] for row in known)
    empty = has_details and actual == 0
    return dict(avg_work_hours=round(seconds / len(known) / 3600, 2) if known else (0 if empty else None),
                _work_hours_people_count=len(known), ot_people=sum(row["ot_seconds"] > 0 for row in known) if known or empty else None,
                ot_hours=int(ot_seconds // 3600) if known or empty else None,
                _work_seconds_total=seconds, _ot_seconds_total=ot_seconds)


def agency_coverage(event):
    """None means no usable agency coverage, including missing counts."""
    agencies = event.get("event_list_agency_list")
    if not isinstance(agencies, list) or not agencies:
        return None
    counts = [integer(a.get("actual_headcount")) if isinstance(a, dict) else None
              for a in agencies]
    return sum(counts) if all(n is not None for n in counts) else None


def needs_detail(event, force=False):
    actual, covered = integer(event.get("actual_headcount")), agency_coverage(event)
    return force or actual is None or covered is None or actual != covered


def shift_end(event):
    """Slot seconds are relative to the event's VN midnight; support overnight."""
    stamp = integer(event.get("event_date"))
    begin, end = integer(event.get("slot_start_time")), integer(event.get("slot_end_time"))
    if stamp is None or not (begin is not None and end is not None):
        return None
    if not (0 <= begin < 86400 and 0 <= end <= 172800) or begin == end:
        return None
    start = day_start(datetime.fromtimestamp(stamp, TZ).date())
    return start + end + (86400 if end < begin else 0)


def shift_duration_seconds(event):
    end, begin, stamp = shift_end(event), integer(event.get("slot_start_time")), integer(event.get("event_date"))
    if end is None or begin is None or stamp is None:
        return None
    return end - day_start(datetime.fromtimestamp(stamp, TZ).date()) - begin


def inferred_labor_type(event):
    duration = shift_duration_seconds(event)
    return "OS" if duration is not None and duration < 8 * 3600 else "FTE"


def allowed_department(event):
    label = re.sub(r"[^a-z0-9]", "", str(event.get("event_department_name") or "").lower())
    return label in {"flm", "fmlm", "soc"} or (not label and integer(event.get("event_department_id")) == 44)


def extract_events(payload, station_id, day):
    """Handle data.event_list and event_list nested inside API grouping lists."""
    found, seen = [], set()

    def visit(node):
        if isinstance(node, list):
            for child in node:
                visit(child)
        elif isinstance(node, dict):
            if node.get("event_id") and "event_date" in node:
                sid, stamp = integer(node.get("station_id")), integer(node.get("event_date"))
                if sid == station_id and stamp is not None and datetime.fromtimestamp(stamp, TZ).date() == day:
                    if integer(node.get("event_type")) not in (None, 2) or not allowed_department(node):
                        return
                    key = (str(node["event_id"]), stamp)
                    if key not in seen:
                        found.append(node)
                        seen.add(key)
                return
            for child in node.values():
                if isinstance(child, (dict, list)):
                    visit(child)

    visit(payload.get("data"))
    return found


def request_json(session, headers, url, params, method="GET", timeout=30, attempts=3):
    for attempt in range(attempts):
        try:
            kwargs = {"params": params} if method == "GET" else {"json": params}
            response = session.request(method, url, headers=headers, timeout=timeout,
                                       allow_redirects=False, **kwargs)
            if response.status_code in (429, 502, 503, 504) and attempt + 1 < attempts:
                time.sleep(attempt + 1)
                continue
            if response.status_code != 200:
                raise ApiError(f"HTTP {response.status_code} ({url.rsplit('/', 1)[-1]})")
            try:
                body = response.json()
            except ValueError as exc:
                raise ApiError("API returned non-JSON; check the SPX login cookie") from exc
            if not isinstance(body, dict):
                raise ApiError("API response is not an object")
            ret = body.get("retcode")
            if str(ret) == "-100409" and attempt + 1 < attempts:
                time.sleep(attempt + 1)
                continue
            if ret not in (0, "0"):
                raise ApiError(f"retcode={ret}: {str(body.get('message') or '')[:160]}")
            if not isinstance(body.get("data"), (dict, list)):
                raise ApiError("API response is missing data")
            return body
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt + 1 == attempts:
                raise ApiError(f"Network error ({type(exc).__name__})") from exc
            time.sleep(attempt + 1)
    raise ApiError("API retry limit reached")


def fetch_events(session, headers, station_id, day, args):
    previous_day = day - timedelta(days=1)
    params = dict(event_date_from=day_start(day), event_date_to=day_start(day),
                  event_type=2, station_id=station_id)
    payload = request_json(session, headers, EVENT_URL, params, args.event_method,
                           args.timeout, args.attempts)
    previous_params = dict(params, event_date_from=day_start(previous_day), event_date_to=day_start(previous_day))
    previous_payload = request_json(session, headers, EVENT_URL, previous_params, args.event_method,
                                    args.timeout, args.attempts)
    events = extract_events(payload, station_id, day)
    events += [event for event in extract_events(previous_payload, station_id, previous_day)
               if shift_end(event) is not None and shift_end(event) > day_start(day)]
    payload = dict(retcode=0, data=dict(current_day=payload.get("data"), previous_day=previous_payload.get("data")))
    params = dict(current_day=params, previous_day=previous_params)
    seen, unique = set(), []
    for event in events:
        key = str(event["event_id"])
        if key not in seen:
            unique.append(event)
            seen.add(key)
    return unique, payload, params


def fetch_staff(session, headers, event, args):
    return fetch_staff_pages(session, headers, event, args, STAFF_URL)


def fetch_staff_pages(session, headers, event, args, url):
    rows, seen, expected = [], set(), None
    for page in range(1, args.max_pages + 1):
        params = dict(page_no=page, count=args.page_size, event_id=event["event_id"])
        if url == STAFF_URL:
            params["station_id"] = event["station_id"]
        body = request_json(session, headers, url, params,
                            timeout=args.timeout, attempts=args.attempts)
        data = body.get("data")
        if not isinstance(data, dict):
            raise ApiError("API2 is missing data.event_staff_list")
        total = integer(data.get("total"))
        if expected is not None and total is not None and expected != total:
            raise ApiError("API2 total changed during pagination; retry this shift")
        if total is not None:
            expected = total
        batch = data.get("event_staff_list")
        # SPX omits this field entirely for an empty event (confirmed live).
        if batch is None and total == 0:
            batch = []
        if not isinstance(batch, list):
            raise ApiError("API2 is missing data.event_staff_list")
        if any(not isinstance(row, dict) for row in batch):
            raise ApiError("API2 contains invalid staff rows")
        added = 0
        for row in batch:
            identity = row.get("id") or row.get("biz_staff_id") or row.get("staff_id")
            key = str(identity) if identity not in (None, "", 0, "0") else json.dumps(row, sort_keys=True, ensure_ascii=False)
            if key not in seen:
                seen.add(key)
                rows.append(row)
                added += 1
        if expected is not None and len(rows) == expected:
            return rows
        if expected is not None and len(rows) > expected:
            raise ApiError("API2 row count exceeds total")
        if not batch or (expected is None and len(batch) < args.page_size):
            if expected is not None and len(rows) < expected:
                raise ApiError(f"API2 incomplete: {len(rows)}/{expected}; not cached")
            return rows
        if not added:
            raise ApiError("API2 repeated a page; not cached")
    raise ApiError(f"API2 exceeded {args.max_pages} pages; not cached")


def check_actual_headcount(session, headers, event, args):
    planned = integer(event.get("planned_headcount"))
    if planned is None:
        planned = integer(event.get("scheduled_headcount"))
    actual = integer(event.get("actual_headcount"))
    if planned is None or actual is None or planned == actual:
        return {}, []
    try:
        staff = fetch_staff_pages(session, headers, event, args, ALL_STAFF_URL)
        present = set()
        details = []
        for row in staff:
            status = attendance_status(row)
            staff_id = row.get("biz_staff_id") or row.get("staff_id") or row.get("id")
            if status != "Không có mặt" and (not staff_id or str(staff_id) == "0"):
                raise ApiError("Missing staff ID in actual attendance detail")
            counted = status != "Không có mặt" and str(staff_id) not in present
            if counted:
                present.add(str(staff_id))
            details.append(dict({key: row.get(key, "") for key in ACTUAL_STAFF_COLUMNS},
                event_date=local_stamp(event.get("event_date"))[:10], event_station_id=event["station_id"],
                event_id=event["event_id"], slot_code=event.get("slot_code", ""),
                clock_in_vn=local_stamp(row.get("clock_in_time")), clock_out_vn=local_stamp(row.get("clock_out_time")),
                attendance_status=status, counted_in_actual=int(counted)))
        return dict(actual_detail_headcount=len(present), actual_detail_gap=len(present) - actual), details
    except (ApiError, OSError, requests.RequestException) as exc:
        return dict(actual_detail_error=str(exc)), []


def detail_rows(session, headers, event, args, now=None):
    """Always fetch API2; cache options remain accepted for command compatibility."""
    args._detail_primary_error = ""
    if not needs_detail(event, args.force_detail):
        return [], "agency_only"
    return fetch_staff(session, headers, event, args), "api2_live"


def write_csv(path, rows, columns):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def positive_int(text):
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return value


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    selection = p.add_mutually_exclusive_group()
    selection.add_argument("--station-id", type=positive_int, default=5661)
    selection.add_argument("--all-hubs", action="store_true", help="fetch every distinct station_id in the hubs CSV")
    p.add_argument("--hubs-file", type=Path, default=ROOT / "data" / "hubs.csv")
    p.add_argument("--from-results", type=Path, help="reformat a saved results JSON without calling SPX")
    p.add_argument("--date", type=date.fromisoformat, default=datetime.now(TZ).date(), help="YYYY-MM-DD; default today in VN")
    p.add_argument("--cookie-file", type=Path)
    p.add_argument("--event-method", choices=("GET", "POST"), default="POST", help="API1 uses POST with a JSON body (GET returns HTTP 405)")
    p.add_argument("--page-size", type=positive_int, default=24)
    p.add_argument("--max-pages", type=positive_int, default=100)
    p.add_argument("--timeout", type=positive_int, default=30)
    p.add_argument("--attempts", type=positive_int, default=3)
    p.add_argument("--force-detail", action="store_true", help="test API2 even when agencies cover actual")
    p.add_argument("--refresh-cache", action="store_true", help="legacy option; API2 always fetches live without cache")
    p.add_argument("--no-cache", action="store_true", help="API2 always fetches live; retained for compatibility")
    p.add_argument("--out-dir", type=Path, default=ROOT / "output" / "attendance_event_test")
    p.add_argument("--cache-dir", type=Path, default=ROOT / "output" / "attendance_event_test" / "cache", help="legacy path; no cache is read or written")
    return p


def selected_hubs(args):
    if not args.all_hubs:
        return [(args.station_id, "")]
    hubs, seen = [], set()
    with args.hubs_file.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "station_id" not in reader.fieldnames:
            raise ValueError("Hubs CSV must contain a station_id column")
        for line, row in enumerate(reader, 2):
            sid = integer(row.get("station_id"))
            if sid is None or sid <= 0:
                raise ValueError(f"Invalid station_id in hubs CSV at line {line}")
            if sid not in seen:
                hubs.append((sid, row.get("station_name") or ""))
                seen.add(sid)
    if not hubs:
        raise ValueError("Hubs CSV is empty")
    return hubs


def summarize_event(event, rows, mode, day, error="", now=None):
    end = shift_end(event)
    now = time.time() if now is None else now
    has_details = mode in ("api2_live", "api2_legacy", "api2_cached", "cache")
    fte, bpo, os_count, labor_error = labor_counts(event, rows, mode)
    actual = integer(event.get("actual_headcount"))
    classified = fte + bpo + os_count if all(v is not None for v in (fte, bpo, os_count)) else None
    gap = actual - classified if actual is not None and classified is not None else None
    agency_os = agency_coverage(event) if event.get("event_list_agency_list") else 0
    identified_fte = sum(r["counted_in_labor"] for r in annotate_staff(event, rows, now) if r["labor_type"] == "FTE")
    fte_inferred = max(0, fte - identified_fte) if fte is not None else None
    os_inferred = max(0, os_count - agency_os) if os_count is not None and agency_os is not None else None
    # Preserve the source gap before the duration-based adjustment.
    source_gap = actual - identified_fte - bpo - agency_os if all(v is not None for v in (actual, fte, bpo, agency_os)) else None
    classification_status = "Không xác định" if gap is None else ("Bù FTE" if fte_inferred else ("Bù OS" if os_inferred else ("Khớp" if gap == 0 else "Chênh lệch")))
    male, female = integer(event.get("male_actual_headcount")), integer(event.get("female_actual_headcount"))
    unknown_gender = actual - male - female if all(v is not None for v in (actual, male, female)) and actual >= male + female else None
    work = working_totals(annotate_staff(event, rows, now), actual, has_details or mode == "agency_only")
    ended = end is not None and now >= end
    if not ended:
        work["avg_work_hours"] = None
    return dict(date=str(day), event_date_iso=str(day), station_id=event["station_id"],
        station_name=event.get("station_name", ""), event_id=event["event_id"],
        shift_date_iso=str(datetime.fromtimestamp(event["event_date"], TZ).date()),
        department=event.get("event_department_name", ""), shift=event.get("slot_code", ""),
        shift_start=local_stamp(day_start(datetime.fromtimestamp(event["event_date"], TZ).date()) + integer(event["slot_start_time"])) if integer(event.get("slot_start_time")) is not None else "",
        shift_end=local_stamp(end), ended=ended,
        planned_people=integer(event.get("scheduled_headcount")), actual_people=actual,
        actual_fte=fte, actual_bpo=bpo, actual_os=os_count,
        male_count=male, female_count=female, unknown_gender_count=unknown_gender,
        fetched_at=datetime.fromtimestamp(now, TZ).strftime("%Y-%m-%d %H:%M:%S"),
        scheduled_headcount=event.get("scheduled_headcount", ""),
        planned_headcount=event.get("planned_headcount", ""), actual_headcount=event.get("actual_headcount", ""),
        male_actual_headcount=integer(event.get("male_actual_headcount")),
        female_actual_headcount=integer(event.get("female_actual_headcount")),
        agency_actual=agency_coverage(event), classified_actual_headcount=classified,
        actual_headcount_gap=source_gap, classification_status=classification_status, fte_inferred_count=fte_inferred, os_inferred_count=os_inferred,
        unclassified_count=max(0, gap) if gap is not None else None,
        detail_source=mode, staff_rows=len(rows) if has_details else "",
        claim_count=sum(attendance_status(r) == "Claim" for r in rows) if has_details else "",
        missing_checkout_count=sum((integer(r.get("clock_in_time")) or 0) > 0 and
                                   not (integer(r.get("clock_out_time")) or 0) for r in rows) if has_details else "",
        clocked_in=sum((integer(r.get("clock_in_time")) or 0) > 0 for r in rows) if has_details else "",
        labor_error=labor_error, error=error, **work)


def normalize_label(value):
    return re.sub(r"[\u2010-\u2015\u2212]", "-", str(value or "").strip().lower())


def contract_labor_type(value):
    """Classify by contract; both Inhouse/Agency Full-time Skilled are BPO.

    Ignore extra spaces and dash variants, independent of the agency name.
    """
    label = re.sub(r"[^a-z0-9]", "", normalize_label(value))
    if label == "inhousefulltime":
        return "FTE"
    if label in ("agencyfulltime", "agencyfulltimeskilled", "inhousefulltimeskilled"):
        return "BPO"
    return None


def annotate_staff(event, rows, now=None):
    """Use one attendance/classification rule for counts and person-level reports."""
    now = time.time() if now is None else now
    agencies = event.get("event_list_agency_list") or []
    agency_ids = {str(a.get("agency_id")) for a in agencies if isinstance(a, dict) and a.get("agency_id") is not None}
    agency_names = {normalize_label(a.get("agency_name")) for a in agencies if isinstance(a, dict) and a.get("agency_name")}
    result, seen = [], set()
    for row in rows:
        agency, contract = normalize_label(row.get("agency_name")), normalize_label(row.get("contract_type_name"))
        agency_match = str(row.get("agency_id")) in agency_ids or agency in agency_names
        part_time = "part-time" in contract or "part time" in contract or "parttime" in contract
        kind = contract_labor_type(row.get("contract_type_name"))
        if not kind and agency_match and (part_time or not contract):
            kind = "OS"
        status = attendance_status(row)
        item = dict(row, attendance_status=status, labor_type=kind or "Chưa rõ", counted_in_labor=0,
                    exclusion_reason="", gender_name=gender_label(row.get("gender")))
        item.update(working_time(row, now))
        key = row.get("biz_staff_id") or row.get("staff_id") or row.get("id")
        if status == "Không có mặt":
            item["exclusion_reason"] = "Thiếu check-in và check-out"
        elif key in (None, ""):
            item["exclusion_reason"] = "Thiếu mã nhân viên"
        elif str(key) in seen:
            item["exclusion_reason"] = "Trùng nhân viên trong ca"
        else:
            seen.add(str(key))
            if kind == "OS":
                item["exclusion_reason"] = "OS lấy tổng agency_actual API1, không cộng lại API2"
            elif kind:
                item["counted_in_labor"] = 1
            else:
                item["exclusion_reason"] = "Chưa phân loại được hợp đồng"
        result.append(item)
    return result


def labor_counts(event, rows, mode):
    """OS belongs to API1 agencies; never add API2 OS to the same total."""
    agencies = event.get("event_list_agency_list") or []
    os_count = agency_coverage(event) if agencies else 0
    actual = integer(event.get("actual_headcount"))
    if actual is None or os_count is None:
        return None, None, os_count, "Missing actual/agency headcount"
    remaining = actual - os_count
    if remaining < 0:
        return None, None, os_count, "Agency actual exceeds shift actual"
    if mode == "error":
        return None, None, os_count, "API2 failed"
    if mode == "agency_only":
        return (0, 0, os_count, "") if remaining == 0 else (None, None, os_count, "Missing API2 detail")
    annotated = annotate_staff(event, rows)
    counts = {kind: sum(r["counted_in_labor"] for r in annotated if r["labor_type"] == kind) for kind in ("FTE", "BPO")}
    unknown = sum(r["exclusion_reason"] in ("Thiếu mã nhân viên", "Chưa phân loại được hợp đồng") for r in annotated)
    classified = counts["FTE"] + counts["BPO"] + os_count
    inferred = max(0, actual - classified)
    target = inferred_labor_type(event)
    message = f"Source FTE+BPO+agency_OS={classified}; actual={actual}; {target} inferred={inferred}" if classified != actual or unknown else ""
    if unknown:
        message += f"; unclassified_contract={unknown}"
    return counts["FTE"] + (inferred if target == "FTE" else 0), counts["BPO"], os_count + (inferred if target == "OS" else 0), message



def hub_totals(summaries, statuses=None, day=None):
    groups = {}
    for row in summaries:
        groups.setdefault((row["station_id"], row["event_date_iso"]), []).append(row)
    result = []
    for (sid, day), rows in groups.items():
        def total(key):
            values = [integer(r.get(key)) for r in rows]
            return sum(values) if all(v is not None for v in values) else None
        scheduled, present = total("planned_people"), total("actual_people")
        ended_rows = [r for r in rows if r.get("ended")]
        work_n = sum(r.get("_work_hours_people_count", 0) for r in ended_rows)
        work_seconds = sum(r.get("_work_seconds_total", 0) for r in ended_rows)
        ot_work_n = sum(r.get("_work_hours_people_count", 0) for r in rows)
        ot_seconds = sum(r.get("_ot_seconds_total", 0) for r in rows)
        unknowns = [r.get("unclassified_count") for r in rows]
        unknown_count = sum(unknowns) if all(v is not None for v in unknowns) else None
        classification_status = "Không xác định" if unknown_count is None or unknown_count > 0 else (
            "Chênh lệch" if any(r.get("classification_status") == "Chênh lệch" for r in rows) else ("Bù FTE/OS" if {"Bù FTE", "Bù OS"} <= {r.get("classification_status") for r in rows} else ("Bù FTE" if any(r.get("classification_status") == "Bù FTE" for r in rows) else ("Bù OS" if any(r.get("classification_status") == "Bù OS" for r in rows) else "Khớp"))))
        result.append(dict(station_id=sid, station_name=rows[0].get("station_name", ""), event_date_iso=day,
            scheduled_count=scheduled, present_count=present,
            fte_count=total("actual_fte"), os_count=total("actual_os"), bpo_count=total("actual_bpo"),
            attendance_pct=round(present / scheduled * 100, 2) if present is not None and scheduled else None,
            male_count=total("male_count"), female_count=total("female_count"), unknown_gender_count=total("unknown_gender_count"),
            _work_hours_people_count=work_n,
            avg_work_hours=round(work_seconds / work_n / 3600, 2) if work_n else (0 if ended_rows and all(r.get("actual_people") == 0 for r in ended_rows) else None),
            ot_people=sum(r.get("ot_people") or 0 for r in rows) if ot_work_n or present == 0 else None,
            ot_hours=int(ot_seconds // 3600) if ot_work_n or present == 0 else None,
            classification_status=classification_status, unclassified_count=unknown_count,
            fetched_at=max(r.get("fetched_at", "") for r in rows)))
    for status in statuses or []:
        if any(row["station_id"] == status["station_id"] for row in result):
            continue
        value = 0 if status["status"] == "ok" else None
        result.append(dict(station_id=status["station_id"], station_name=status.get("station_name", ""),
            event_date_iso=str(day), scheduled_count=value, present_count=value,
            fte_count=value, os_count=value, bpo_count=value, attendance_pct=None,
            male_count=value, female_count=value, unknown_gender_count=value,
            _work_hours_people_count=value, avg_work_hours=value, ot_people=value, ot_hours=value,
            classification_status="Khớp" if status["status"] == "ok" else "Không xác định", unclassified_count=value, fetched_at=""))
    return result


def review_rows(summaries, details):
    grouped = {}
    for row in details:
        grouped.setdefault((row.get("event_station_id"), row.get("event_id")), []).append(row)
    output = []
    for summary in summaries:
        if summary.get("classification_status") != "Không xác định" and not summary.get("fte_inferred_count") and not summary.get("os_inferred_count"):
            continue
        context = {k: summary.get(k, "") for k in REVIEW_COLUMNS if k in summary and k not in ("work_hours", "ot_hours")}
        context["error"] = summary.get("error") or summary.get("labor_error") or ""
        rows = grouped.get((summary["station_id"], summary["event_id"]), [])
        if not rows:
            output.append(dict(context, exclusion_reason="API2 không có chi tiết; phần thiếu đã cộng vào FTE" if summary.get("fte_inferred_count") else ("API2 không có chi tiết; phần thiếu đã cộng vào OS" if summary.get("os_inferred_count") else "API2 không có chi tiết; chưa xác định được người thiếu")))
        for row in rows:
            output.append(dict({k: row.get(k, "") for k in REVIEW_COLUMNS if k not in context}, **context))
    return output


def visible_shift(row):
    return not (integer(row.get("planned_people")) == 0 and integer(row.get("actual_people")) == 0)


def save_results(args, prefix, summaries, details, raw, statuses=None):
    write_csv(args.out_dir / f"{prefix}_shifts.csv", [r for r in summaries if visible_shift(r)], SHIFT_COLUMNS)
    write_csv(args.out_dir / f"{prefix}_roster.csv", hub_totals(summaries, statuses, args.date), HUB_COLUMNS)
    write_csv(args.out_dir / f"{prefix}_debug.csv", summaries, DEBUG_COLUMNS)
    write_csv(args.out_dir / f"{prefix}_unresolved.csv", review_rows(summaries, details), REVIEW_COLUMNS)
    staff_columns = list(dict.fromkeys(list(STAFF_COLUMNS) + [key for row in details for key in row]))
    write_csv(args.out_dir / f"{prefix}_staff.csv", details, staff_columns)
    write_csv(args.out_dir / f"{prefix}_actual_staff.csv",
              (row for item in raw for row in item.get("actual_staff", [])), ACTUAL_STAFF_COLUMNS)
    (args.out_dir / f"{prefix}_results.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")


def collect_hub_attendance(session, headers, station_id, args):
    """Shared fetch/transform for the launcher exporter and standalone test CLI."""
    summaries, details, raw, failed = [], [], [], 0
    events, payload, params = fetch_events(session, headers, station_id, args.date, args)
    print(f"API1: {len(events)} shifts for station={station_id}", flush=True)
    for event in events:
        error, rows, mode = "", [], "error"
        try:
            rows, mode = detail_rows(session, headers, event, args)
        except (ApiError, OSError, requests.RequestException) as exc:
            error = str(exc)
            failed += 1
        report_now = int(time.time())
        summary = summarize_event(event, rows, mode, args.date, error, now=report_now)
        actual_check, actual_staff = check_actual_headcount(session, headers, event, args)
        summary.update(actual_check)
        summary["api2_primary_error"] = getattr(args, "_detail_primary_error", "")
        if summary["labor_error"] and not error and (summary["actual_fte"] is None or summary["actual_bpo"] is None):
            failed += 1
        summaries.append(summary)
        raw.append(dict(event=event, report_date=str(args.date), detail_source=mode, staff=rows, error=error,
                        api2_primary_error=summary["api2_primary_error"], actual_staff=actual_staff, **actual_check))
        for row in annotate_staff(event, rows, report_now):
            details.append(dict(row, event_id=event["event_id"], event_date=summary["shift_date_iso"],
                event_station_id=station_id, slot_code=event.get("slot_code", ""), detail_source=mode,
                gender_name=gender_label(row.get("gender")),
                clock_in_vn=local_stamp(row.get("clock_in_time")), clock_out_vn=local_stamp(row.get("clock_out_time"))))
        print(f"  {event.get('slot_code', '')} | actual={event.get('actual_headcount')}"
              f" male={summary['male_actual_headcount']} female={summary['female_actual_headcount']}"
              f" agency_actual={agency_coverage(event)} | {mode} | staff={len(rows)}"
              f" | FTE={summary['actual_fte']} BPO={summary['actual_bpo']} OS={summary['actual_os']}"
              + (f" | ERROR: {error}" if error else
                 f" | {'ERROR' if summary['actual_fte'] is None or summary['actual_bpo'] is None else 'WARNING'}: {summary['labor_error']}"
                 if summary["labor_error"] else ""), flush=True)
    return dict(summaries=summaries, details=details, raw=raw, failed=failed, payload=payload, params=params)


def process_hub(session, headers, station_id, args):
    result = collect_hub_attendance(session, headers, station_id, args)
    prefix = f"{station_id}_{args.date.isoformat()}"
    (args.out_dir / f"{prefix}_api1.json").write_text(json.dumps(result["payload"], ensure_ascii=False, indent=2), encoding="utf-8")
    save_results(args, prefix, result["summaries"], result["details"], result["raw"])
    return result["summaries"], result["details"], result["raw"], result["failed"]


def main(argv=None):
    args = parser().parse_args(argv)
    if args.from_results:
        return reformat_saved(args)
    try:
        hubs = selected_hubs(args)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        session, headers, _ = build_session(args.cookie_file)
    except (OSError, ValueError, CookieError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    summaries, details, raw, statuses = [], [], [], []
    print(f"Attendance test | hubs={len(hubs)} | date={args.date} (VN)", flush=True)
    print(f"API1 {args.event_method} | from={day_start(args.date - timedelta(days=1))} to={day_start(args.date)} | previous overnight shifts included", flush=True)
    with session:
        for index, (station_id, name) in enumerate(hubs, 1):
            print(f"[{index}/{len(hubs)}] station={station_id} {name}", flush=True)
            try:
                hs, hd, hr, errors = process_hub(session, headers, station_id, args)
                summaries.extend(hs)
                details.extend(hd)
                raw.extend(hr)
                statuses.append(dict(station_id=station_id, station_name=name, shifts=len(hs),
                                     failed_shifts=errors, status="partial" if errors else "ok", error=""))
            except (ApiError, OSError, requests.RequestException) as exc:
                print(f"  FAILED station={station_id}: {exc}", flush=True)
                statuses.append(dict(station_id=station_id, station_name=name, shifts=0,
                                     failed_shifts=0, status="failed", error=str(exc)))
            if args.all_hubs:
                prefix = f"all_hubs_{args.date.isoformat()}"
                # Save after each hub so a stopped run retains the completed results.
                save_results(args, prefix, summaries, details, raw, statuses)
                write_csv(args.out_dir / f"{prefix}_status.csv", statuses,
                          ("station_id", "station_name", "shifts", "failed_shifts", "status", "error"))
                if index < len(hubs):
                    time.sleep(0.25)
    failed_hubs = sum(row["status"] != "ok" for row in statuses)
    print(f"Output: {args.out_dir.resolve()} | hubs={len(hubs)} | shifts={len(summaries)} | failed_hubs={failed_hubs}", flush=True)
    return 1 if failed_hubs else 0


def reformat_saved(args):
    """Retain source time: a format change is not a new data fetch."""
    try:
        raw = json.loads(args.from_results.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, list):
            raise ValueError("Saved results must be a list")
        stamp = args.from_results.stat().st_mtime
        summaries, details = [], []
        for item in raw:
            event, rows = item["event"], item["staff"]
            report_day = date.fromisoformat(item["report_date"]) if item.get("report_date") else datetime.fromtimestamp(event["event_date"], TZ).date()
            summaries.append(summarize_event(event, rows, item["detail_source"], report_day, item.get("error", ""), stamp))
            summaries[-1]["api2_primary_error"] = item.get("api2_primary_error", "")
            summaries[-1].update({key: item[key] for key in ACTUAL_CHECK_COLUMNS if key in item})
            for row in annotate_staff(event, rows, stamp):
                details.append(dict(row, event_id=event["event_id"], event_date=str(datetime.fromtimestamp(event["event_date"], TZ).date()),
                    event_station_id=event["station_id"], slot_code=event.get("slot_code", ""),
                    gender_name=gender_label(row.get("gender")),
                    detail_source=item["detail_source"], clock_in_vn=local_stamp(row.get("clock_in_time")),
                    clock_out_vn=local_stamp(row.get("clock_out_time"))))
        args.out_dir.mkdir(parents=True, exist_ok=True)
        prefix = args.from_results.stem.removesuffix("_results")
        status_path = args.from_results.with_name(prefix + "_status.csv")
        statuses = None
        if status_path.exists():
            with status_path.open(encoding="utf-8-sig", newline="") as handle:
                statuses = list(csv.DictReader(handle))
                for row in statuses:
                    row["station_id"] = int(row["station_id"])
        save_results(args, prefix, summaries, details, raw, statuses)
        issues = sum(bool(row["labor_error"] or row["error"]) for row in summaries)
        print(f"Reformatted saved data: {len(summaries)} shifts | {len(hub_totals(summaries, statuses, args.date))} hubs | {issues} detail gaps", flush=True)
        print(f"Output: {args.out_dir.resolve()} (source time retained; no API calls)", flush=True)
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
