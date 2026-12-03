import csv
from unittest.mock import MagicMock, patch

from attendance_event_api_test import ACTUAL_STAFF_COLUMNS
from roster_actual_staff_supabase import push_actual_staff


def test_staff_upload_upserts_one_row_per_person_and_shift(tmp_path):
    path = tmp_path / "staff.csv"
    fields = ("station_id", "station_name", *ACTUAL_STAFF_COLUMNS, "fetched_at")
    row = dict(station_id=4232, event_station_id=4232, event_id="event-1", event_date="2026-12-03",
               biz_staff_id="00042", counted_in_actual=1, fetched_at="2026-12-03 10:00:00")
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerow(row)
        writer.writerow(dict(row, counted_in_actual=0))

    session = MagicMock()
    session.__enter__.return_value = session
    session.post.return_value.status_code = 201
    with patch("roster_actual_staff_supabase.requests.Session", return_value=session):
        assert push_actual_staff(path, "https://d0-example.supabase.co", "sb_secret_test") == 1

    call = session.post.call_args
    assert call.args == ("https://d0-example.supabase.co/rest/v1/roster_actual_staff",)
    assert call.kwargs["headers"]["Prefer"] == "resolution=merge-duplicates,return=minimal"
    assert call.kwargs["allow_redirects"] is False
    record, = call.kwargs["json"]
    assert record["staff_key"] == "00042"
    assert record["counted_in_actual"] is True
    assert record["fetched_at"] == "2026-12-03T10:00:00+07:00"
    assert "event_station_id" not in record
