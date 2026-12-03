"""Upsert Roster Actual Staff into the D0 Supabase project."""

import csv
from datetime import datetime
from urllib.parse import urlsplit

import requests

from attendance_event_api_test import ACTUAL_STAFF_COLUMNS, TZ


def push_actual_staff(path, url, key):
    origin = urlsplit(url)
    if (origin.scheme != "https" or not origin.hostname
            or not origin.hostname.endswith(".supabase.co") or origin.netloc != origin.hostname
            or origin.path not in ("", "/") or origin.query or origin.fragment):
        raise ValueError("D0_SUPABASE_URL must be an HTTPS Supabase project origin.")
    if not key:
        raise ValueError("D0_SUPABASE_SECRET_KEY is required.")

    fields = ("station_id", "station_name", *ACTUAL_STAFF_COLUMNS, "fetched_at")
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not set(fields).issubset(reader.fieldnames or []):
            raise ValueError("Actual Staff CSV is missing required columns.")
        for row in reader:
            staff_key = next((row[field] for field in ("biz_staff_id", "staff_id", "id")
                              if row[field] not in ("", "0")), None)
            if not staff_key or not row["event_id"]:
                raise ValueError(f"Missing event or staff ID on CSV line {reader.line_num}.")
            record = {field: row[field] or None for field in fields if field != "event_station_id"}
            record.update(staff_key=staff_key, station_id=int(row["station_id"]),
                          counted_in_actual=bool(int(row["counted_in_actual"])),
                          fetched_at=datetime.fromisoformat(row["fetched_at"]).replace(tzinfo=TZ).isoformat())
            identity = (record["station_id"], record["event_id"], staff_key)
            if identity not in rows or record["counted_in_actual"]:
                rows[identity] = record

    if not rows:
        return 0
    endpoint = url.rstrip("/") + "/rest/v1/roster_actual_staff"
    headers = {"apikey": key, "Prefer": "resolution=merge-duplicates,return=minimal"}
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"
    with requests.Session() as session:
        response = session.post(endpoint, headers=headers, json=list(rows.values()),
                                timeout=60, allow_redirects=False)
        if not 200 <= response.status_code < 300:
            raise ValueError(f"Supabase roster_actual_staff returned HTTP {response.status_code}.")
    return len(rows)
