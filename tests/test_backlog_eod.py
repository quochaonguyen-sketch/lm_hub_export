import pytest
import export_backlog_eod as eod


def payload(row):
    return {"retcode": 0, "data": {"list": [row]}}


def run_hub(monkeypatch, missing=None, wrong_station=False):
    operation = {"station_id": 2149, eod.INBOUND_FIELD: 2780}
    backlog = {"station_id": 999 if wrong_station else 2149}
    for age, count in zip(eod.AGES, (49, 40, 6, 7, 8, 7, 414)):
        backlog[f"lm_hub_to_deliver_backlog_{age}_order_qty_td"] = count
        backlog[f"lm_in_hub_to_deliver_backlog_{age}_order_qty_td"] = 99999
    backlog["lm_hub_backlog_gte_1d_order_qty_td"] = 99999
    if missing:
        backlog.pop(missing)
    calls = []

    class Session:
        closed = False

        def post(self, url, **kwargs):
            calls.append((url, kwargs["json"]))
            row = operation if url.endswith(eod.ENDPOINTS["operation"]) else backlog

            class Response:
                status_code = 200

                def raise_for_status(self):
                    pass

                def json(self):
                    return payload(row)
            return Response()

        def close(self):
            self.closed = True

    session = Session()
    monkeypatch.setattr(eod, "build_session", lambda _: (session, {}, "cookies.json"))
    result, raw = eod.fetch_hub({"station_id": 2149, "station_name": "Hub"}, "cookies.json", "lm_hub", 0)
    assert session.closed
    assert len(calls) == 2
    assert all(body == {"is_all": 0, "station_id": 2149} for _, body in calls)
    return result, raw


def test_sample_formula_and_only_requested_buckets(monkeypatch):
    result, raw = run_hub(monkeypatch)
    assert result["backlog_d_minus_1"] == 531
    assert result[eod.INBOUND_FIELD] == 2780
    assert result["backlog_eod_total"] == 3311
    assert result["data_status"] == "complete"
    assert set(raw["responses"]) == {"operation", "backlog"}


def test_missing_bucket_does_not_become_zero_or_use_other_prefix(monkeypatch):
    result, _ = run_hub(monkeypatch, missing="lm_hub_to_deliver_backlog_eq_1d_order_qty_td")
    assert result["backlog_eod_total"] == ""
    assert result["backlog_d_minus_1"] == ""
    assert result["data_status"] == "error"
    assert "eq_1d" in result["error"]


def test_wrong_hub_not_used(monkeypatch):
    result, _ = run_hub(monkeypatch, wrong_station=True)
    assert result["backlog_eod_total"] == ""
    assert "station_id=2149" in result["error"]


@pytest.mark.parametrize("value", [None, "", True, -1, 1.5, "NaN", "Infinity", "bad"])
def test_invalid_counts_rejected(value):
    with pytest.raises(ValueError):
        eod.count_value({"count": value}, "count")


def test_zero_is_valid():
    assert eod.count_value({"count": 0}, "count") == 0


def test_failed_api_and_ambiguous_rows_rejected():
    with pytest.raises(ValueError):
        eod.extract_hub({"retcode": -1, "data": {"list": [{"station_id": 2149}]}}, 2149)
    with pytest.raises(ValueError):
        eod.extract_hub({"retcode": 0, "data": {"list": [{"station_id": 2149}] * 2}}, 2149)


def test_main_exports_five_columns_and_pushes_only_target_tab(monkeypatch):
    import csv
    import uuid
    tmp_path = eod.source.PACK_ROOT / "output" / ("test_backlog_sheet_" + uuid.uuid4().hex)
    tmp_path.mkdir(parents=True)
    monkeypatch.setattr(eod.source, "load_hubs", lambda _: [{"station_id": 2149, "station_name": "Hub"}])
    class Session:
        def close(self):
            pass
    monkeypatch.setattr(eod, "build_session", lambda _: (Session(), {}, "cookies.json"))
    row = dict.fromkeys(eod.COLUMNS, "")
    row.update(station_id=2149, station_name="Hub", fetched_at="2026-10-06T09:00:00+07:00",
               backlog_eod_total=3311, data_status="complete")
    row[eod.INBOUND_FIELD] = 2780
    monkeypatch.setattr(eod, "fetch_hub", lambda *args: (row, {}))
    calls = []
    monkeypatch.setattr(eod, "push_csv_to_tab", lambda *args, **kwargs: calls.append((args, kwargs)))
    assert eod.main(["--out-dir", str(tmp_path), "--google-sheet-id", "chosen-id"]) == 0
    with (tmp_path / "backlog_eod.csv").open(encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(eod.EXPORT_COLUMNS)
        saved = list(reader)
    assert saved[0]["total_backlog_d0"] == "3311"
    assert saved[0]["inbound"] == "2780"
    assert calls[0][0][1] == "Backlog EOD"
    assert calls[0][1]["spreadsheet_id"] == "chosen-id"
    assert calls[0][1]["migrate_legacy"] is False
    row["data_status"] = "error"
    calls.clear()
    assert eod.main(["--out-dir", str(tmp_path)]) == 1
    assert not calls
