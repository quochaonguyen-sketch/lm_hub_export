"""Check the actual launcher -> exporter -> event Attendance path without remote writes."""
import csv
import uuid
from datetime import date
from pathlib import Path

import pytest

import attendance_event_api_test as engine
import cookie_launcher as launcher
import export_lm_hubs as exporter


@pytest.fixture
def folder():
    path = engine.ROOT / "output" / "attendance_event_test" / "integration_checks" / uuid.uuid4().hex
    path.mkdir(parents=True)
    return path


class Session:
    def __init__(self, mismatch=False):
        self.calls = []
        self.mismatch = mismatch

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        class Response:
            status_code = 200
            def __init__(self, body):
                self.body = body
            def json(self):
                return self.body
        if url == engine.EVENT_URL:
            assert method == "POST"
            if kwargs["json"]["event_date_from"] == 1791306000:
                assert kwargs["json"]["event_date_to"] == 1791306000
                return Response(dict(retcode=0, data=dict(event_list=[])))
            assert kwargs["json"] == dict(event_date_from=1791392400, event_date_to=1791392400,
                                           event_type=2, station_id=4232)
            common = dict(station_id=4232, station_name="Event hub", event_type=2, event_department_name="FM/LM", event_date=1791392400,
                          slot_start_time=39600, slot_end_time=72000, slot_code="11:00-20:00")
            events = [dict(common, event_id="event-a", scheduled_headcount=3, actual_headcount=4,
                           male_actual_headcount=2, female_actual_headcount=1,
                           event_list_agency_list=[dict(agency_id=40, agency_name="GRG", actual_headcount=1)]),
                      dict(common, event_id="event-os", scheduled_headcount=0, actual_headcount=1,
                           male_actual_headcount=1, female_actual_headcount=0,
                           event_list_agency_list=[dict(agency_id=40, agency_name="GRG", actual_headcount=1)])]
            return Response(dict(retcode=0, data=dict(event_list=events)))
        if url == engine.ALL_STAFF_URL:
            event_id = kwargs["params"]["event_id"]
            assert method == "GET" and event_id in ("event-a", "event-os")
            assert kwargs["params"] == {"event_id": event_id, "page_no": 1, "count": 24}
            rows = [dict(biz_staff_id="present", staff_name="Actual staff", clock_in_time=1791432000)]
            return Response(dict(retcode=0, data=dict(total=1, event_staff_list=rows)))
        assert url.endswith("/event_detail_staff_list") and url == engine.STAFF_URL and method == "GET"
        assert kwargs["params"]["event_id"] == "event-a"  # agency-only event must skip API2
        assert kwargs["params"] == {"event_id": "event-a", "page_no": 1, "count": 24, "station_id": 4232}
        rows = [dict(id=1, staff_id="a", clock_in_time=1791432000, clock_out_time=1791462000, gender=1,
                     contract_type_name="Inhouse-Full-time", agency_name="GRG", station_name="Other hub"),
                dict(id=2, staff_id="b", clock_in_time=1791432000, clock_out_time=1791462000, gender=3,
                     contract_type_name="Agency Full-time   Skilled", station_name="Another hub"),
                dict(id=3, staff_id="c", clock_in_time=1791432000, clock_out_time=1791462000, gender=2,
                     contract_type_name="Inhouse Full-time   Skilled", station_name="Third hub"),
                dict(id=4, staff_id="d", gender=3, contract_type_name="Inhouse Full-time Skilled")]
        if self.mismatch:
            rows[1]["clock_in_time"] = 0  # BPO Claim still counted
            rows[2]["clock_in_time"] = rows[2]["clock_out_time"] = 0  # unclocked BPO excluded
        for row in rows:
            row["biz_staff_id"] = row.pop("staff_id")
            row.pop("id")
        return Response(dict(retcode=0, data=dict(total=4, event_staff_list=rows)))


@pytest.mark.parametrize("push_sheets", [False, True])
def test_launcher_uses_event_engine_and_correct_report_headers(monkeypatch, folder, push_sheets):
    hubs = folder / "hubs.csv"
    hubs.write_text("station_id,station_name\n4232,Event hub\n", encoding="utf-8")
    session = Session()
    day = engine.day_start(date(2026, 10, 8))
    monkeypatch.setattr(exporter, "default_roster_date_range", lambda: (day, day + 86399))
    monkeypatch.setattr(engine.time, "time", lambda: day + 21 * 3600)
    monkeypatch.setattr(exporter, "_thread_session", lambda: (session, {}))
    for name in ("_fetch_ops_calendar", "_fetch_attendance_stats", "_remember_original_station", "_restore_original_station"):
        monkeypatch.setattr(exporter, name, lambda *args: pytest.fail("legacy Attendance/station switching must not run"))
    monkeypatch.setattr(launcher, "log", lambda *args: None)
    monkeypatch.setattr(launcher, "other_export_running", lambda: False)
    pushes = []
    monkeypatch.setattr(exporter, "resolve_credentials_path", lambda *args: folder / "fake-credentials.json")
    monkeypatch.setattr(exporter, "push_api_csv", lambda path, **kwargs: pushes.append(kwargs["api_key"]))
    monkeypatch.setattr(exporter, "push_csv_to_tab", lambda path, title, **kwargs: pushes.append(title))
    def run(args, cmd):
        assert Path(cmd[2]).name == "export_lm_hubs.py"
        extra = ["--hubs", str(hubs), "--out-dir", str(folder), "--workers", "1", "--roster-no-cache"]
        extra += ["--google-sheet-id", "test-sheet"] if push_sheets else ["--no-google-sheet"]
        return exporter.main(cmd[3:] + extra)
    monkeypatch.setattr(launcher, "run_export_command", run)
    assert launcher.run_export(launcher.build_parser().parse_args(["--apis", "roster"])) == 0
    assert len(session.calls) == 5
    assert pushes == (["roster", "Roster Shifts D0"] if push_sheets else [])
    def read(name):
        with (folder / name).open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            return reader.fieldnames, list(reader)
    columns, summary = read("roster_today_export.csv")
    assert len(columns) == len(set(columns))
    assert (summary[0]["fte_count"], summary[0]["bpo_count"], summary[0]["os_count"]) == ("1", "2", "2")
    assert summary[0]["unknown_gender_count"] == "1"
    assert summary[0]["avg_work_hours"] == "8.33"
    assert summary[0]["ot_hours"] == "0" and "work_hours_people_count" not in columns
    assert "late_count" not in columns
    columns, shifts = read("roster_today_export_shifts.csv")
    assert "planned_people" in columns and not any(k in columns for k in ("planned_fte", "planned_bpo", "planned_os"))
    assert not {"shift_start", "shift_end", "work_hours_people_count"}.intersection(columns)
    assert shifts[0]["actual_people"] == "4" and shifts[0]["actual_bpo"] == "2"
    assert shifts[0]["unknown_gender_count"] == "1"
    _, staff = read("roster_today_export_staff.csv")
    assert next(r for r in staff if r["biz_staff_id"] == "b")["gender_name"] == "Chưa rõ"
    assert next(r for r in staff if r["biz_staff_id"] == "a")["station_name"] == "Other hub"
    columns, debug = read("roster_today_export_debug.csv")
    assert "actual_headcount_gap" in columns and debug[0]["actual_headcount_gap"] == "0"
    assert [(row["actual_detail_headcount"], row["actual_detail_gap"]) for row in debug] == [
        ("1", "-3"), ("1", "0"),
    ]
    _, actual_staff = read("roster_today_export_actual_staff.csv")
    assert [(row["event_id"], row["staff_name"], row["counted_in_actual"]) for row in actual_staff] == [
        ("event-a", "Actual staff", "1"), ("event-os", "Actual staff", "1"),
    ]
    assert "late_in" not in columns
    assert not (folder / "roster_today_export_mismatch.csv").exists()


def test_launcher_reports_api1_failure_without_calling_old_apis(monkeypatch):
    monkeypatch.setattr(exporter, "_ROSTER_DATE_FROM", engine.day_start(date(2026, 10, 8)))
    monkeypatch.setattr(exporter, "_thread_session", lambda: (None, {}))
    monkeypatch.setattr(engine, "collect_hub_attendance", lambda *args: (_ for _ in ()).throw(engine.ApiError("retcode=993000161")))
    result = exporter.fetch_one("roster", 4232, "Hub")
    assert result["ok"] is False and "993000161" in result["error"]
    assert result["rows"] == []


def test_exporter_keeps_gap_in_debug_without_uploading_mismatch_sheet(monkeypatch, folder):
    hubs = folder / "hubs.csv"
    hubs.write_text("station_id,station_name\n4232,Event hub\n", encoding="utf-8")
    day = engine.day_start(date(2026, 10, 8))
    monkeypatch.setattr(exporter, "default_roster_date_range", lambda: (day, day + 86399))
    monkeypatch.setattr(exporter, "_thread_session", lambda: (Session(mismatch=True), {}))
    monkeypatch.setattr(exporter, "resolve_credentials_path", lambda *args: folder / "fake.json")
    uploads = {}
    monkeypatch.setattr(exporter, "push_api_csv", lambda *args, **kwargs: None)
    def upload(path, title, **kwargs):
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            uploads[title] = list(csv.DictReader(handle))
    monkeypatch.setattr(exporter, "push_csv_to_tab", upload)
    assert exporter.main(["--apis", "roster", "--hubs", str(hubs), "--out-dir", str(folder),
                          "--workers", "1", "--roster-no-cache", "--google-sheet-id", "test"]) == 0
    assert set(uploads) == {"Roster Shifts D0"}
    with (folder / "roster_today_export_debug.csv").open(encoding="utf-8-sig", newline="") as handle:
        debug = list(csv.DictReader(handle))
    assert debug[0]["actual_headcount_gap"] == "1"
    assert not (folder / "roster_today_export_mismatch.csv").exists()


def test_inaccessible_staff_event_does_not_overwrite_roster_sheets(monkeypatch, folder):
    day = engine.day_start(date(2026, 10, 8))
    monkeypatch.setattr(exporter, "default_roster_date_range", lambda: (day, day + 86399))
    hubs = folder / "hubs.csv"
    hubs.write_text("station_id,station_name\n4232,Event hub\n", encoding="utf-8")
    monkeypatch.setattr(exporter, "_thread_session", lambda: (Session(), {}))
    monkeypatch.setattr(engine, "fetch_staff", lambda *args: (_ for _ in ()).throw(engine.ApiError("retcode=181403001: Event not exist")))
    monkeypatch.setattr(exporter, "resolve_credentials_path", lambda *args: folder / "fake.json")
    monkeypatch.setattr(exporter, "push_api_csv", lambda *args, **kwargs: pytest.fail("Incomplete Roster must not overwrite Sheets"))
    monkeypatch.setattr(exporter, "push_csv_to_tab", lambda *args, **kwargs: pytest.fail("Incomplete shift data must not overwrite Sheets"))
    assert exporter.main(["--apis", "roster", "--hubs", str(hubs), "--out-dir", str(folder),
                          "--workers", "1", "--google-sheet-id", "test"]) == 1
    with (folder / "roster_today_export_debug.csv").open(encoding="utf-8-sig", newline="") as handle:
        assert "181403001" in next(csv.DictReader(handle))["error"]
