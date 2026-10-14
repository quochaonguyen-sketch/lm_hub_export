import pytest
import export_dtc_history as history


class Sheet:
    def __init__(self, values=None):
        self.values = values or []

    def get_all_values(self):
        return self.values

    def append_rows(self, values, **kwargs):
        assert kwargs['value_input_option'] == 'RAW'
        self.values += [[str(v) for v in row] for row in values]


class Spreadsheet:
    def __init__(self, sheet):
        self.sheet = sheet

    def worksheet(self, title):
        assert title == 'DTC History'
        return self.sheet


def test_replay_skip_and_new_snapshot_append():
    rows = history.snapshot_rows([{'station_id': '1', 'dtc_days': 2, 'fetched_at': '2026-10-06T10:00:00+07:00'},
                                  {'station_id': '2', 'dtc_days': '', 'fetched_at': '2026-10-06T10:00:00+07:00'}])
    sheet = Sheet()
    book = Spreadsheet(sheet)
    assert history.append_snapshot(book, 'DTC History', rows) == 2
    assert history.append_snapshot(book, 'DTC History', rows) == 0
    new = history.snapshot_rows([{'station_id': '1', 'dtc_days': 3, 'fetched_at': '2026-10-07T10:00:00+07:00'}])
    assert history.append_snapshot(book, 'DTC History', new) == 1
    assert len(sheet.values) == 4


def test_resume_partial_snapshot_and_mismatched_header():
    rows = history.snapshot_rows([{'station_id': '1'}, {'station_id': '2'}])
    sheet = Sheet([list(history.COLUMNS), [str(rows[0].get(key, '')) for key in history.COLUMNS]])
    assert history.append_snapshot(Spreadsheet(sheet), 'DTC History', rows) == 1
    bad = Sheet([['wrong header']])
    with pytest.raises(ValueError):
        history.append_snapshot(Spreadsheet(bad), 'DTC History', rows)
    assert bad.values == [['wrong header']]


def test_sheet_dates_and_blank_delivered():
    rows = history.delivered_records([['Date', 'Hub Name', '#Delivered'], ['05/10/2026', 'Hub', ''],
                                     ['2026-10-04', 'Hub', '0']])
    assert rows[0]['Date'] == '2026-10-05' and rows[0]['#Delivered'] == ''
    assert rows[1]['#Delivered'] == '0'
