"""Offline checks for API selection, pagination and finished-shift cache."""
import argparse
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import attendance_event_api_test as app


def test_actual_check_uses_all_staff_pages_only_on_headcount_mismatch(monkeypatch):
    calls = []
    pages = [
        [{"biz_staff_id": "checked-in", "clock_in_time": 1},
         {"biz_staff_id": "absent", "is_pre_assigned": True}],
        [{"biz_staff_id": "claim", "clock_out_time": 1}],
    ]

    def request(_, __, url, params, **kwargs):
        calls.append((url, params))
        return {"data": {"total": 3, "event_staff_list": pages[params["page_no"] - 1]}}

    monkeypatch.setattr(app, "request_json", request)
    args = app.parser().parse_args(["--page-size", "2"])
    shift = dict(event(), planned_headcount=3, actual_headcount=3)
    assert app.check_actual_headcount(None, {}, shift, args) == ({}, [])
    assert calls == []
    shift["planned_headcount"] = 0
    summary, staff_rows = app.check_actual_headcount(None, {}, shift, args)
    assert summary == {
        "actual_detail_headcount": 2, "actual_detail_gap": -1,
    }
    assert [(row["biz_staff_id"], row["counted_in_actual"]) for row in staff_rows] == [
        ("checked-in", 1), ("absent", 0), ("claim", 1),
    ]
    assert calls == [
        (app.ALL_STAFF_URL, {"page_no": page, "count": 2, "event_id": shift["event_id"]})
        for page in (1, 2)
    ]

@pytest.fixture
def tmp_path():
    # Python 3.14's private temp-directory ACL conflicts with this Windows sandbox.
    path = app.ROOT / "output" / "attendance_event_test" / "checks" / uuid.uuid4().hex
    path.mkdir(parents=True)
    return path


def event():
    return dict(event_id="VNO5661EVENT2610080005", event_date=app.day_start(date(2026, 10, 8)),
                station_id=5661, event_type=2, event_department_name="FM/LM", slot_start_time=14400, slot_end_time=46800,
                actual_headcount=2, scheduled_headcount=2)


def options(tmp_path):
    return argparse.Namespace(cache_dir=tmp_path, force_detail=False, refresh_cache=False,
                              page_size=2, max_pages=5, timeout=10, attempts=1, event_method="POST")


@pytest.mark.parametrize("agencies,actual,needed", [
    (None, 2, True), ([], 0, True), ([{"actual_headcount": 1}], 1, False),
    ([{"actual_headcount": 1}], 2, True),
    ([{"actual_headcount": 1}, {"actual_headcount": 2}], 3, False),
    ([{"actual_headcount": 2}], 1, True),
    ([{}], 0, True), ([{"actual_headcount": "bad"}], 2, True),
    ([{"actual_headcount": 0}], 0, False),
])
def test_agency_decision(agencies, actual, needed):
    row = dict(event(), actual_headcount=actual, event_list_agency_list=agencies)
    assert app.needs_detail(row) is needed
    assert app.needs_detail(row, force=True)


def test_today_window_and_nested_events(monkeypatch, tmp_path):
    row = event()
    wrong_day = dict(row, event_id="yesterday", event_date=row["event_date"] - 86400)
    wrong_station = dict(row, event_id="other", station_id=999)
    seen = []

    def request(sess, headers, url, params, *args):
        seen.append(params)
        return {"retcode": 0, "data": {"list": [{"event_list": [row, row, wrong_day, wrong_station]}]}}

    monkeypatch.setattr(app, "request_json", request)
    rows, _, _ = app.fetch_events(None, {}, 5661, date(2026, 10, 8), options(tmp_path))
    assert rows == [row]
    assert seen == [dict(event_date_from=1791392400, event_date_to=1791392400, event_type=2, station_id=5661),
                    dict(event_date_from=1791306000, event_date_to=1791306000, event_type=2, station_id=5661)]


def test_overnight_shift_and_unknown_end():
    row = dict(event(), slot_start_time=22 * 3600, slot_end_time=6 * 3600)
    assert app.shift_end(row) == row["event_date"] + 30 * 3600
    row.pop("slot_end_time")
    assert app.shift_end(row) is None


def test_active_never_reads_or_writes_final_cache(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(app, "fetch_staff", lambda *args: calls.append(1) or [{"id": len(calls)}])
    row, args = event(), options(tmp_path)
    end = app.shift_end(row)
    for _ in range(2):
        assert app.detail_rows(None, {}, row, args, end - 1)[1] == "api2_live"
    assert len(calls) == 2
    assert not list(tmp_path.glob("*.json"))


def test_ended_shift_fetches_every_time_even_with_legacy_cache_options(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(app, "fetch_staff", lambda *args: calls.append(1) or [{"id": 1}])
    row, args = event(), options(tmp_path)
    end = app.shift_end(row)
    assert app.detail_rows(None, {}, row, args, end)[1] == "api2_live"
    assert app.detail_rows(None, {}, row, args, end + 1) == ([{"id": 1}], "api2_live")
    assert len(calls) == 2
    row["actual_headcount"] = 3
    assert app.detail_rows(None, {}, row, args, end + 2)[1] == "api2_live"
    assert len(calls) == 3
    args.refresh_cache = True
    assert app.detail_rows(None, {}, row, args, end + 3)[1] == "api2_live"
    assert len(calls) == 4
    assert not list(tmp_path.glob("*.json"))


def test_agency_shortcut_makes_no_api2_call(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "fetch_staff", lambda *args: pytest.fail("must skip API2"))
    row = dict(event(), event_list_agency_list=[{"agency_id": 40, "actual_headcount": 2}])
    assert app.detail_rows(None, {}, row, options(tmp_path)) == ([], "agency_only")


def test_api2_all_pages(monkeypatch, tmp_path):
    pages = []
    def request(sess, headers, url, params, **kwargs):
        pages.append(params)
        rows = [{"id": 1}, {"id": 2}] if params["page_no"] == 1 else [{"id": 3}]
        return {"data": {"total": 3, "event_staff_list": rows}}
    monkeypatch.setattr(app, "request_json", request)
    assert app.fetch_staff(None, {}, event(), options(tmp_path)) == [{"id": 1}, {"id": 2}, {"id": 3}]
    assert [p["page_no"] for p in pages] == [1, 2]
    assert all(p["event_id"] == event()["event_id"] and p["count"] == 2 and p["station_id"] == event()["station_id"] for p in pages)


@pytest.mark.parametrize("second", [[], [{"id": 1}, {"id": 2}]])
def test_partial_or_repeated_pages_not_cached(monkeypatch, tmp_path, second):
    def request(sess, headers, url, params, **kwargs):
        return {"data": {"total": 3, "event_staff_list": [{"id": 1}, {"id": 2}] if params["page_no"] == 1 else second}}
    monkeypatch.setattr(app, "request_json", request)
    row = event()
    with pytest.raises(app.ApiError):
        app.detail_rows(None, {}, row, options(tmp_path), app.shift_end(row) + 1)
    assert not list(tmp_path.glob("*.json"))


def test_corrupt_cache_refetches(monkeypatch, tmp_path):
    row, args = event(), options(tmp_path)
    monkeypatch.setattr(app, "fetch_staff", lambda *args: [{"id": 1}])
    path = tmp_path / "old-cache.json"
    path.write_text("broken", encoding="utf-8")
    assert app.detail_rows(None, {}, row, args, app.shift_end(row) + 1)[1] == "api2_live"
    assert path.read_text(encoding="utf-8") == "broken"


def test_api1_get_and_post_and_auth_failure():
    class Response:
        status_code = 200
        def json(self):
            return {"retcode": 0, "data": {"event_list": []}}
    class Session:
        def request(self, method, url, **kwargs):
            self.method, self.kwargs = method, kwargs
            return Response()
    sess = Session()
    app.request_json(sess, {}, app.EVENT_URL, {"station_id": 5661})
    assert sess.method == "GET" and "params" in sess.kwargs
    app.request_json(sess, {}, app.EVENT_URL, {"station_id": 5661}, method="POST")
    assert sess.method == "POST" and "json" in sess.kwargs
    Response.json = lambda self: {"retcode": -1, "message": "not logged in"}
    with pytest.raises(app.ApiError, match="not logged in"):
        app.request_json(sess, {}, app.EVENT_URL, {})


def test_default_api1_method_is_post():
    assert app.parser().parse_args([]).event_method == "POST"


@pytest.mark.parametrize("data,valid", [
    ({"total": 0}, True),
    ({"total": 0, "event_staff_list": None}, True),
    ({"total": 1}, False),
    ({}, False),
])
def test_api2_omitted_list_only_valid_when_total_zero(monkeypatch, tmp_path, data, valid):
    monkeypatch.setattr(app, "request_json", lambda *args, **kwargs: {"data": data})
    if valid:
        assert app.fetch_staff(None, {}, event(), options(tmp_path)) == []
    else:
        with pytest.raises(app.ApiError, match="missing"):
            app.fetch_staff(None, {}, event(), options(tmp_path))


def test_gender_counts_from_api1_even_without_api2():
    row = dict(event(), male_actual_headcount=2, female_actual_headcount=0)
    summary = app.summarize_event(row, [], "agency_only", date(2026, 10, 8))
    assert summary["male_actual_headcount"] == 2
    assert summary["female_actual_headcount"] == 0
    assert summary["staff_rows"] == ""
    row.pop("female_actual_headcount")
    assert app.summarize_event(row, [], "cache", date(2026, 10, 8))["female_actual_headcount"] is None
    assert "gender" in app.STAFF_COLUMNS


def test_all_hubs_selection_deduplicates(tmp_path):
    csv_file = tmp_path / "hubs.csv"
    csv_file.write_text("station_id,station_name\n5661,Hub A\n302,Hub B\n5661,Hub A\n", encoding="utf-8-sig")
    args = app.parser().parse_args(["--all-hubs", "--hubs-file", str(csv_file)])
    assert app.selected_hubs(args) == [(5661, "Hub A"), (302, "Hub B")]
    assert app.selected_hubs(app.parser().parse_args(["--station-id", "302"])) == [(302, "")]
    with pytest.raises(SystemExit):
        app.parser().parse_args(["--all-hubs", "--station-id", "302"])


@pytest.mark.parametrize("contents", ["name\nA\n", "station_id\n", "station_id\nbad\n"])
def test_invalid_hubs_file(tmp_path, contents):
    csv_file = tmp_path / "hubs.csv"
    csv_file.write_text(contents, encoding="utf-8")
    args = app.parser().parse_args(["--all-hubs", "--hubs-file", str(csv_file)])
    with pytest.raises(ValueError):
        app.selected_hubs(args)


def test_all_hubs_continues_after_failed_hub_and_writes_status(monkeypatch, tmp_path):
    import csv
    hubs_file = tmp_path / "hubs.csv"
    hubs_file.write_text("station_id,station_name\n302,Hub A\n5661,Hub B\n", encoding="utf-8")
    class Session:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
    monkeypatch.setattr(app, "build_session", lambda *args: (Session(), {}, None))
    calls = []
    def process(session, headers, sid, args):
        calls.append(sid)
        if sid == 302:
            raise app.ApiError("test failure")
        summary = app.summarize_event(dict(event(), male_actual_headcount=2, female_actual_headcount=0), [], "agency_only", args.date)
        return [summary], [], [], 0
    monkeypatch.setattr(app, "process_hub", process)
    monkeypatch.setattr(app.time, "sleep", lambda *args: None)
    assert app.main(["--all-hubs", "--hubs-file", str(hubs_file), "--out-dir", str(tmp_path), "--date", "2026-10-08"]) == 1
    assert calls == [302, 5661]
    with (tmp_path / "all_hubs_2026-10-08_status.csv").open(encoding="utf-8-sig") as handle:
        statuses = list(csv.DictReader(handle))
    assert [r["status"] for r in statuses] == ["failed", "ok"]
    with (tmp_path / "all_hubs_2026-10-08_shifts.csv").open(encoding="utf-8-sig") as handle:
        shifts = list(csv.DictReader(handle))
    assert shifts[0]["male_count"] == "2"
    assert shifts[0]["female_count"] == "0"


def staff(identity, agency="in-house", contract="Inhouse-Full-time", clock=1, **extra):
    extra.setdefault("clock_out_time", 2 if clock else 0)
    return dict(staff_id=identity, agency_name=agency, contract_type_name=contract, clock_in_time=clock, **extra)


def test_fte_bpo_from_api2_and_os_from_api1():
    row = dict(event(), actual_headcount=3,
               event_list_agency_list=[{"agency_id": 40, "agency_name": "GRG", "actual_headcount": 1}])
    rows = [staff("a"), staff("b", "GRG", "Agency Full-time Skilled"),
            staff("c", "GRG", "Part-time", agency_id=40)]
    assert app.labor_counts(row, rows, "api2_live") == (1, 1, 1, "")


def test_labor_deduplicates_and_only_counts_clocked_in_staff():
    row = dict(event(), actual_headcount=1)
    rows = [staff("a"), staff("a"), staff("b", clock=0)]
    assert app.labor_counts(row, rows, "cache") == (1, 0, 0, "")


def test_labor_mismatch_preserves_known_counts_and_reports_difference():
    fte, bpo, os_count, error = app.labor_counts(event(), [staff("a")], "api2_live")
    assert fte == 2 and bpo == 0 and os_count == 0 and error


def test_agency_only_labor_is_all_os():
    row = dict(event(), event_list_agency_list=[{"agency_id": 40, "actual_headcount": 2}])
    assert app.labor_counts(row, [], "agency_only") == (0, 0, 2, "")


def test_planned_total_scheduled_only_and_hub_rollup():
    day = date(2026, 10, 8)
    row = dict(event(), male_actual_headcount=1, female_actual_headcount=1,
               planned_headcount=500, event_list_agency_list=[{"actual_headcount": 1, "planned_headcount": 100}])
    s1 = app.summarize_event(row, [staff("a")], "api2_live", day)
    row2 = dict(event(), event_id="second", scheduled_headcount=3, actual_headcount=1,
                male_actual_headcount=1, female_actual_headcount=0)
    s2 = app.summarize_event(row2, [staff("b", "GRG", "Agency Full-time")], "cache", day)
    assert s1["planned_people"] == 2
    assert s1["actual_fte"] == 1 and s1["actual_os"] == 1
    hub = app.hub_totals([s1, s2])[0]
    assert (hub["scheduled_count"], hub["present_count"], hub["fte_count"], hub["bpo_count"], hub["os_count"]) == (5, 3, 1, 1, 1)
    assert hub["male_count"] == 2 and hub["female_count"] == 1
    assert hub["attendance_pct"] == 60
    assert set(app.SHIFT_COLUMNS) & {"planned_fte", "planned_bpo", "planned_os", "planned_headcount"} == set()


def test_hub_totals_preserves_unknown_labor_and_has_no_late():
    summary = app.summarize_event(event(), [], "error", date(2026, 10, 8))
    hub = app.hub_totals([summary])[0]
    assert hub["fte_count"] is None and hub["bpo_count"] is None and "late_count" not in hub


def test_empty_hub_is_zero_but_failed_hub_is_unknown():
    statuses = [dict(station_id=1, station_name="Empty", status="ok"),
                dict(station_id=2, station_name="Failed", status="failed")]
    rows = app.hub_totals([], statuses, date(2026, 10, 8))
    assert rows[0]["present_count"] == 0
    assert rows[1]["present_count"] is None


@pytest.mark.parametrize("agency,contract,expected", [
    ("GRG", "Inhouse-Full-time", (1, 0, 0, "")),
    ("SKT", "Inhouse Full-time Skilled", (0, 1, 0, "")),
    ("in-house", "Agency Full-time Skilled", (0, 1, 0, "")),
    ("", "Agency Full-time", (0, 1, 0, "")),
    ("", "Inhouse-Full-time", (1, 0, 0, "")),
    ("GRG", "Agency Full-time   Skilled", (0, 1, 0, "")),
    ("GRG", "Inhouse Full-time   Skilled", (0, 1, 0, "")),
])
def test_contract_overrides_agency_name(agency, contract, expected):
    row = dict(event(), actual_headcount=1)
    assert app.labor_counts(row, [staff("a", agency, contract)], "api2_live") == expected


def test_unknown_contract_is_not_guessed_from_inhouse_agency():
    row = dict(event(), actual_headcount=1)
    fte, bpo, os_count, error = app.labor_counts(row, [staff("a", "in-house", "Unknown")], "api2_live")
    assert fte == 1 and bpo == 0 and os_count == 0 and "unclassified_contract=1" in error


def test_api2_does_not_filter_staff_station_name_or_origin_station():
    row = dict(event(), station_name="Event hub", actual_headcount=2)
    rows = [staff("a", station_name="Other hub", origin_station_id=999),
            staff("b", "GRG", "Agency Full-time Skilled", station_name="Different hub", origin_station_id=888)]
    assert app.labor_counts(row, rows, "api2_live") == (1, 1, 0, "")
    summary = app.summarize_event(row, rows, "api2_live", date(2026, 10, 8))
    assert summary["station_name"] == "Event hub"


def test_contract_57_is_bpo_only_after_clock_in_regardless_of_staff_hub():
    row = dict(event(), station_name="Event hub", actual_headcount=1)
    absent = staff("unclocked", "GRG", "Inhouse Full-time Skilled", clock=None,
                   contract_type_id=57, station_name="Other hub", origin_station_id=4232)
    present = staff("clocked", "GRG", "Inhouse Full-time Skilled", clock=1791407644,
                    contract_type_id=57, station_name="Another hub", origin_station_id=999)
    assert app.labor_counts(row, [absent, present], "api2_live") == (0, 1, 0, "")
    absent.pop("clock_in_time")
    assert app.labor_counts(row, [absent, present], "cache") == (0, 1, 0, "")


def test_mismatched_shift_does_not_erase_bpo_hub_total():
    day = date(2026, 10, 8)
    s1 = app.summarize_event(event(), [staff("a")], "api2_live", day)
    s2 = app.summarize_event(dict(event(), event_id="b", actual_headcount=1),
                            [staff("b", "GRG", "Inhouse Full-time Skilled")], "cache", day)
    hub = app.hub_totals([s1, s2])[0]
    assert hub["fte_count"] == 2 and hub["bpo_count"] == 1
    assert s1["labor_error"]


def test_known_counts_source_mismatch_is_warning_not_api_failure(monkeypatch, tmp_path, capsys):
    row = event()
    args = app.parser().parse_args(["--date", "2026-10-08", "--out-dir", str(tmp_path)])
    monkeypatch.setattr(app, "fetch_events", lambda *args: ([row], {"data": {}}, {}))
    monkeypatch.setattr(app, "detail_rows", lambda *args: ([staff("a")], "api2_live"))
    summaries, _, _, failed = app.process_hub(None, {}, 5661, args)
    assert failed == 0 and summaries[0]["actual_fte"] == 2
    assert "WARNING:" in capsys.readouterr().out


def test_no_cache_ignores_existing_cache_without_rewriting_it(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(app, "fetch_staff", lambda *args: calls.append(1) or [{"id": len(calls)}])
    row, args = event(), options(tmp_path)
    now = app.shift_end(row) + 1
    path = tmp_path / "old-cache.json"
    path.write_text('{"rows": [{"id": 999}]}', encoding="utf-8")
    before = path.read_bytes()
    assert app.detail_rows(None, {}, row, args, now) == ([{"id": 1}], "api2_live")
    args.no_cache = True
    assert app.detail_rows(None, {}, row, args, now) == ([{"id": 2}], "api2_live")
    assert path.read_bytes() == before


def test_no_cache_does_not_create_final_cache_for_ended_shift(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "fetch_staff", lambda *args: [{"id": 1}])
    row, args = event(), options(tmp_path)
    args.no_cache = True
    assert app.detail_rows(None, {}, row, args, app.shift_end(row) + 1)[1] == "api2_live"
    assert not list(tmp_path.glob("*.json"))


def test_actual_people_stays_api1_and_debug_records_classified_gap():
    row = dict(event(), actual_headcount=10,
               event_list_agency_list=[{"agency_id": 40, "agency_name": "GRG", "actual_headcount": 1}])
    summary = app.summarize_event(row, [staff(str(i)) for i in range(7)], "api2_live", date(2026, 10, 8))
    assert summary["actual_people"] == 10
    assert summary["actual_fte"] == 9 and summary["actual_bpo"] == 0 and summary["actual_os"] == 1
    assert summary["classified_actual_headcount"] == 10
    assert summary["actual_headcount_gap"] == 2
    assert "classified_actual_headcount" in app.DEBUG_COLUMNS
    assert "actual_headcount_gap" in app.DEBUG_COLUMNS
    failed = app.summarize_event(row, [], "error", date(2026, 10, 8))
    assert failed["actual_people"] == 10 and failed["actual_headcount_gap"] is None


@pytest.mark.parametrize("gender,label", [(1, "Nam"), (2, "Nữ"), (3, "Chưa rõ"), ("3", "Chưa rõ"), (None, "Chưa rõ")])
def test_gender_display_labels(gender, label):
    assert app.gender_label(gender) == label


def test_unknown_gender_count_preserves_api1_population():
    row = dict(event(), actual_headcount=8, male_actual_headcount=6, female_actual_headcount=0)
    summary = app.summarize_event(row, [], "error", date(2026, 10, 8))
    assert summary["unknown_gender_count"] == 2
    assert app.hub_totals([summary])[0]["unknown_gender_count"] == 2
    row.pop("female_actual_headcount")
    assert app.summarize_event(row, [], "error", date(2026, 10, 8))["unknown_gender_count"] is None


def test_claim_and_checkin_without_checkout_both_count():
    rows = [staff("complete"), staff("claim", contract="Inhouse Full-time Skilled", clock=0, clock_out_time=2),
            staff("in-only", contract="Agency Full-time Skilled", clock_out_time=0), staff("absent", clock=0)]
    annotations = app.annotate_staff(event(), rows)
    assert [r["attendance_status"] for r in annotations] == ["Có mặt", "Claim", "Có mặt", "Không có mặt"]
    assert app.labor_counts(dict(event(), actual_headcount=3), rows, "api2_live") == (1, 2, 0, "")
    summary = app.summarize_event(event(), rows, "api2_live", date(2026, 10, 8))
    assert summary["claim_count"] == 1 and summary["missing_checkout_count"] == 1


def test_claim_and_corrected_shift_both_always_refetch(monkeypatch, tmp_path):
    calls = []
    claim, complete = staff("claim", clock=0, clock_out_time=2), staff("claim", clock=1, clock_out_time=2)
    def fetch(*args):
        calls.append(1)
        return [claim] if len(calls) <= 2 else [complete]
    monkeypatch.setattr(app, "fetch_staff", fetch)
    row, args = event(), options(tmp_path)
    end = app.shift_end(row)
    assert app.detail_rows(None, {}, row, args, end)[1] == "api2_live"
    assert app.detail_rows(None, {}, row, args, end + 1)[1] == "api2_live"
    assert not list(tmp_path.glob("*.json"))
    assert app.detail_rows(None, {}, row, args, end + 2)[1] == "api2_live"
    assert app.detail_rows(None, {}, row, args, end + 3)[1] == "api2_live"
    assert len(calls) == 4 and not list(tmp_path.glob("*.json"))


def test_cache_containing_claim_is_ignored(monkeypatch, tmp_path):
    import json
    row, args = event(), options(tmp_path)
    path = tmp_path / "old-claim.json"
    claim = staff("claim", clock=0, clock_out_time=2)
    path.write_text(json.dumps(dict(version=1, complete=True,
                                   fetched_at=app.shift_end(row), rows=[claim])), encoding="utf-8")
    calls = []
    monkeypatch.setattr(app, "fetch_staff", lambda *args: calls.append(1) or [claim])
    assert app.detail_rows(None, {}, row, args, app.shift_end(row) + 1) == ([claim], "api2_live")
    assert calls == [1]


@pytest.mark.parametrize("seconds,ot_people,ot_seconds", [
    (9 * 3600, 0, 0), (9 * 3600 + 3599, 0, 0), (10 * 3600, 0, 0),
    (10 * 3600 + 1, 1, 3601), (11 * 3600, 1, 2 * 3600),
    (11 * 3600 + 3240, 1, 2 * 3600 + 3240),
])
def test_ot_threshold_is_strictly_more_than_one_hour(seconds, ot_people, ot_seconds):
    start = app.day_start(date(2026, 10, 8)) + 5 * 3600
    row = staff("a", clock=start, clock_out_time=start + seconds)
    summary = app.summarize_event(dict(event(), actual_headcount=1), [row], "api2_live",
                                  date(2026, 10, 8), now=start + 15 * 3600)
    assert summary["ot_people"] == ot_people
    assert summary["_ot_seconds_total"] == ot_seconds
    assert summary["ot_hours"] == ot_seconds // 3600
    assert app.working_time(row, start + 15 * 3600)["ot_hours"] == ot_seconds // 3600
    assert app.hub_totals([summary])[0]["ot_hours"] == ot_seconds // 3600


def test_work_hours_use_live_elapsed_time_and_do_not_guess_claim_checkin():
    start = app.day_start(date(2026, 10, 8)) + 5 * 3600
    now = start + 11 * 3600
    rows = [staff("open", clock=start, clock_out_time=0), staff("claim", clock=0, clock_out_time=now)]
    summary = app.summarize_event(dict(event(), actual_headcount=2), rows, "api2_live", date(2026, 10, 8), now=now)
    assert summary["actual_fte"] == 2
    assert summary["avg_work_hours"] == 11 and summary["_work_hours_people_count"] == 1
    assert summary["ot_people"] == 1 and summary["ot_hours"] == 2
    annotations = app.annotate_staff(event(), rows, now)
    assert annotations[0]["work_hours_source"] == "in_progress"
    assert annotations[1]["work_hours"] is None and annotations[1]["ot_hours"] is None


def test_hub_work_average_is_weighted_and_shift_staff_duplicates_do_not_add_hours():
    start = app.day_start(date(2026, 10, 8)) + 5 * 3600
    now = start + 15 * 3600
    row = staff("a", clock=start, clock_out_time=start + 8 * 3600)
    rows = [row, row, staff("b", clock=start, clock_out_time=start + 12 * 3600)]
    first = app.summarize_event(event(), rows, "api2_live", date(2026, 10, 8), now=now)
    second = app.summarize_event(dict(event(), event_id="other", actual_headcount=1),
                               [staff("c", clock=start, clock_out_time=start + 7 * 3600)],
                               "api2_live", date(2026, 10, 8), now=now)
    assert first["avg_work_hours"] == 10 and first["_work_hours_people_count"] == 2
    hub = app.hub_totals([first, second])[0]
    assert hub["avg_work_hours"] == 9 and hub["_work_hours_people_count"] == 3
    assert hub["ot_people"] == 1 and hub["ot_hours"] == 3


def test_unknown_or_invalid_hours_are_blank_not_zero():
    start = app.day_start(date(2026, 10, 8)) + 5 * 3600
    rows = [staff("reverse", clock=start, clock_out_time=start - 1)]
    summary = app.summarize_event(dict(event(), actual_headcount=1), rows, "api2_live", date(2026, 10, 8), now=start + 3600)
    assert summary["avg_work_hours"] is None and summary["ot_hours"] is None
    assert summary["actual_fte"] == 1
    agency = app.summarize_event(dict(event(), event_list_agency_list=[dict(actual_headcount=2)]),
                                 [], "agency_only", date(2026, 10, 8), now=start + 3600)
    assert agency["avg_work_hours"] is None and agency["_work_hours_people_count"] == 0


def test_staff_ot_is_per_person_not_shift_total():
    start = app.day_start(date(2026, 10, 8)) + 5 * 3600
    now = start + 15 * 3600
    event_row = dict(event(), actual_headcount=3)
    rows = [staff("a", clock=start, clock_out_time=start + 11 * 3600),
            staff("b", clock=start, clock_out_time=start + 12 * 3600)]
    summary = app.summarize_event(event_row, rows, "api2_live", date(2026, 10, 8), now=now)
    details = app.annotate_staff(event_row, rows, now)
    assert summary["ot_hours"] == 5
    assert [r["ot_hours"] for r in details] == [2, 3]


def test_active_shift_is_excluded_from_avg_and_hub_weighting():
    day = date(2026, 10, 8)
    start = app.day_start(day) + 5 * 3600
    now = app.day_start(day) + 14 * 3600
    finished = dict(event(), actual_headcount=1)
    active = dict(event(), event_id="active", actual_headcount=1, slot_end_time=23 * 3600)
    done = app.summarize_event(finished, [staff("a", clock=start, clock_out_time=start + 7 * 3600)], "api2_live", day, now=now)
    ongoing = app.summarize_event(active, [staff("b", clock=start, clock_out_time=0)], "api2_live", day, now=now)
    assert done["avg_work_hours"] == 7 and ongoing["avg_work_hours"] is None
    assert app.hub_totals([done, ongoing])[0]["avg_work_hours"] == 7
    assert app.hub_totals([ongoing])[0]["avg_work_hours"] is None
    assert ongoing["actual_fte"] == 1


def test_avg_starts_at_shift_end_and_handles_overnight():
    day = date(2026, 10, 8)
    row = dict(event(), actual_headcount=1, slot_start_time=22 * 3600, slot_end_time=6 * 3600)
    start, end = row["event_date"] + 22 * 3600, app.shift_end(row)
    rows = [staff("a", clock=start, clock_out_time=0)]
    assert app.summarize_event(row, rows, "api2_live", day, now=end - 1)["avg_work_hours"] is None
    assert app.summarize_event(row, rows, "api2_live", day, now=end)["avg_work_hours"] == 8
    row.pop("slot_end_time")
    assert app.summarize_event(row, rows, "api2_live", day, now=end)["avg_work_hours"] is None


def test_staff_endpoint_paginates_by_biz_id_and_excludes_unclocked_preassigned(monkeypatch):
    args = app.parser().parse_args([])
    assert args.page_size == 24
    rows = [dict(biz_staff_id="Ops" + str(i), staff_name="Staff " + str(i),
                 contract_type_name="Inhouse-Full-time" if i % 2 == 0 else "Inhouse Full-time Skilled",
                 clock_in_time=1 if i >= 2 else 0, clock_out_time=2 if i >= 2 else 0,
                 is_pre_assigned=True) for i in range(26)]
    calls = []
    def request(session, headers, url, params, **kwargs):
        assert url == "https://spx.shopee.vn/api/wfm/admin/roster_planning/event/event_detail_staff_list"
        assert set(params) == {"event_id", "page_no", "count", "station_id"} and params["count"] == 24
        calls.append(params["page_no"])
        offset = (params["page_no"] - 1) * 24
        return dict(data=dict(total=26, event_staff_list=rows[offset:offset + 24]))
    monkeypatch.setattr(app, "request_json", request)
    fetched = app.fetch_staff(None, {}, event(), args)
    assert fetched == rows and calls == [1, 2]
    assert app.labor_counts(dict(event(), actual_headcount=24), fetched, "api2_live") == (12, 12, 0, "")


def test_staff_endpoint_repeated_business_identity_does_not_duplicate_people(monkeypatch, tmp_path):
    def request(session, headers, url, params, **kwargs):
        rows = [dict(biz_staff_id="Ops1"), dict(biz_staff_id="Ops2")] if params["page_no"] == 1 else [dict(biz_staff_id="Ops1", staff_name="Updated")]
        return dict(data=dict(total=3, event_staff_list=rows))
    monkeypatch.setattr(app, "request_json", request)
    with pytest.raises(app.ApiError, match="repeated a page"):
        app.fetch_staff(None, {}, event(), options(tmp_path))


def test_old_endpoint_failure_does_not_call_another_endpoint(monkeypatch, tmp_path):
    calls = []
    def request(session, headers, url, params, **kwargs):
        calls.append((url, dict(params)))
        assert url.endswith("/event_detail_staff_list") and params["station_id"] == 5661
        if params["page_no"] == 1:
            return dict(data=dict(total=3, event_staff_list=[staff("a"), staff("b")]))
        raise app.ApiError("unavailable")
    monkeypatch.setattr(app, "request_json", request)
    args = options(tmp_path)
    with pytest.raises(app.ApiError, match="unavailable"):
        app.detail_rows(None, {}, event(), args)
    assert [params["page_no"] for _, params in calls] == [1, 2]
    assert args._detail_primary_error == ""


def test_positive_gap_is_assigned_to_fte_and_exported_for_manual_review(tmp_path):
    row = dict(event(), actual_headcount=3)
    rows = [staff("a"), staff("b", contract="Agency Full-time Skilled")]
    summary = app.summarize_event(row, rows, "api2_legacy", date(2026, 10, 8))
    assert summary["classification_status"] == "Bù FTE" and summary["unclassified_count"] == 0 and summary["fte_inferred_count"] == 1
    assert (summary["actual_people"], summary["actual_fte"], summary["actual_bpo"], summary["actual_os"]) == (3, 2, 1, 0)
    details = [dict(r, event_station_id=5661, event_id=row["event_id"]) for r in app.annotate_staff(row, rows)]
    review = app.review_rows([summary], details)
    assert [r["staff_id"] for r in review] == ["a", "b"]
    assert all(r["classification_status"] == "Bù FTE" for r in review)
    args = app.parser().parse_args(["--out-dir", str(tmp_path)])
    app.save_results(args, "review", [summary], details, [])
    assert (tmp_path / "review_unresolved.csv").exists()
    assert not (tmp_path / "review_mismatch.csv").exists()
    assert app.hub_totals([summary])[0]["unclassified_count"] == 0


def test_previous_overnight_events_included_once_and_keep_source_date(monkeypatch, tmp_path):
    day = date(2026, 10, 8)
    today = event()
    previous = dict(today, event_id="overnight", event_date=today["event_date"] - 86400,
                    slot_code="22:00-06:00", slot_start_time=22 * 3600, slot_end_time=6 * 3600)
    ended = dict(previous, event_id="ended", slot_start_time=9 * 3600, slot_end_time=18 * 3600)
    midnight = dict(previous, event_id="midnight", slot_end_time=86400)
    no_end = dict(previous, event_id="unknown-end", slot_end_time=None)
    older = dict(previous, event_id="older", event_date=previous["event_date"] - 86400)
    monkeypatch.setattr(app, "request_json", lambda *a, **k: dict(data=dict(event_list=[today, previous, previous, ended, midnight, no_end, older])))
    events, _, params = app.fetch_events(None, {}, 5661, day, options(tmp_path))
    assert [e["event_id"] for e in events] == [today["event_id"], "overnight"]
    assert params["previous_day"]["event_date_from"] == params["previous_day"]["event_date_to"] == app.day_start(day) - 86400
    before = app.summarize_event(previous, [], "api2_live", day, now=app.day_start(day) + 5 * 3600)
    after = app.summarize_event(previous, [], "api2_live", day, now=app.day_start(day) + 7 * 3600)
    assert before["event_date_iso"] == "2026-10-08" and before["shift_date_iso"] == "2026-10-07"
    assert before["shift_start"].startswith("2026-10-07T22:00")
    assert before["avg_work_hours"] is None and not before["ended"] and after["ended"]
    assert len(app.hub_totals([before, app.summarize_event(today, [], "api2_live", day)])) == 1


@pytest.mark.parametrize("begin,end", [(21 * 3600, 33 * 3600), (22 * 3600, 34 * 3600), (22 * 3600, 10 * 3600)])
def test_spx_overnight_end_can_be_seconds_after_previous_midnight(monkeypatch, tmp_path, begin, end):
    day = date(2026, 10, 9)
    row = dict(event(), slot_start_time=begin, slot_end_time=end, slot_code="22:00-10:00")
    assert app.shift_end(row) == app.day_start(date(2026, 10, 8)) + (end if end > 86400 else end + 86400)
    monkeypatch.setattr(app, "request_json", lambda *a, **k: dict(data=dict(event_list=[row, row])))
    events, _, _ = app.fetch_events(None, {}, 5661, day, options(tmp_path))
    assert events == [row]
    summary = app.summarize_event(row, [], "api2_live", day, now=app.day_start(day) + 8 * 3600)
    assert not summary["ended"] and summary["avg_work_hours"] is None
    assert summary["shift_date_iso"] == "2026-10-08"


@pytest.mark.parametrize("planned,actual,visible", [(0,0,False),("0","0",False),(1,0,True),(0,1,True),(None,0,True),(0,None,True)])
def test_shift_export_hides_only_both_zero(planned, actual, visible):
    assert app.visible_shift(dict(planned_people=planned,actual_people=actual)) == visible


@pytest.mark.parametrize("label,allowed", [("FLM",True),("FM/LM",True),("SOC",True),("Security",False),("Tea Lady",False),("Tealady",False),("All",False),("OLM",False)])
def test_only_flm_soc_departments_are_exported(label, allowed):
    row = dict(event(), event_department_name=label)
    result = app.extract_events(dict(data=dict(event_list=[row])),5661,date(2026,10,8))
    assert result == ([row] if allowed else [])


@pytest.mark.parametrize("begin,end,target", [(4*3600,13*3600,"FTE"),(4*3600,12*3600-1,"OS"),(4*3600,12*3600,"FTE"),(4*3600,13*3600-1,"FTE"),(4*3600,13*3600+1,"FTE"),(22*3600,6*3600,"FTE"),(22*3600,7*3600,"FTE"),(22*3600,34*3600,"FTE")])
def test_missing_actual_is_assigned_by_scheduled_duration(begin,end,target):
    row = dict(event(),slot_start_time=begin,slot_end_time=end)
    summary = app.summarize_event(row,[staff("known")],"api2_live",date(2026,10,8))
    assert summary["actual_people"] == 2
    assert summary["actual_fte"] == (2 if target == "FTE" else 1)
    assert summary["actual_os"] == (1 if target == "OS" else 0)
    assert summary["classification_status"] == "Bù " + target
    assert summary[target.lower()+"_inferred_count"] == 1
    assert app.hub_totals([summary])[0]["classification_status"] == summary["classification_status"]
    details = [dict(r,event_station_id=5661,event_id=row["event_id"]) for r in app.annotate_staff(row,[staff("known")])]
    assert len(app.review_rows([summary],details)) == 1
