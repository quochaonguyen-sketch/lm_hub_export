from pathlib import Path
import pytest
import cookie_launcher as launcher
import google_sheets_export as sheets


@pytest.fixture(autouse=True)
def isolate_operational_log(monkeypatch):
    monkeypatch.setattr(launcher, 'log', lambda *args: None)


def test_launcher_routes_fm_to_separate_script_and_keeps_lm_selection(monkeypatch):
    args = launcher.build_parser().parse_args(['--apis', 'order_volume,fm_order_volume'])
    monkeypatch.setattr(launcher, 'other_export_running', lambda: False)
    monkeypatch.setenv('LM_HUB_FM_SHEET_ID', 'fm-destination')
    calls = []
    monkeypatch.setattr(launcher, 'run_export_command', lambda args, cmd: calls.append(cmd) or 0)
    assert launcher.run_export(args) == 0
    assert len(calls) == 2
    assert Path(calls[0][2]).name == 'export_lm_hubs.py'
    assert calls[0][-2:] == ['--apis', 'order_volume']
    assert Path(calls[1][2]).name == 'export_fm_hubs.py'
    assert calls[1][-4:] == ['--google-sheet-id', 'fm-destination', '--google-sheet-tab', 'FM Order Volume D0']


def test_fm_only_runs_fm_and_failure_is_reported(monkeypatch):
    args = launcher.build_parser().parse_args(['--apis', 'fm_order_volume'])
    monkeypatch.setattr(launcher, 'other_export_running', lambda: False)
    calls = []
    monkeypatch.setattr(launcher, 'run_export_command', lambda args, cmd: calls.append(cmd) or 1)
    assert launcher.run_export(args) == 1
    assert len(calls) == 1 and Path(calls[0][2]).name == 'export_fm_hubs.py'


def test_separate_volume_tabs_and_csv_detection():
    assert sheets.tab_title_for_api('order_volume') == 'LM Order Volume D0'
    assert sheets.tab_title_for_api('fm_order_volume') == 'FM Order Volume D0'
    assert sheets._guess_tab_from_csv_path(Path('fm_order_volume_hubs_export.csv')) == 'FM Order Volume D0'
    assert sheets._guess_tab_from_csv_path(Path('lm_order_volume_hubs_export.csv')) == 'LM Order Volume D0'


def test_fm_auth_refresh_once_and_retry_only_fm(monkeypatch):
    args = launcher.build_parser().parse_args(['--apis', 'order_volume,fm_order_volume'])
    monkeypatch.setattr(launcher, 'other_export_running', lambda: False)
    calls = []
    codes = iter([0, 4, 4])
    monkeypatch.setattr(launcher, 'run_export_command', lambda args, cmd: calls.append(Path(cmd[2]).name) or next(codes))
    refreshes = []
    monkeypatch.setattr(launcher, 'refresh_cookie', lambda args: refreshes.append(True) or True)
    assert launcher.run_export(args) == 4
    assert calls == ['export_lm_hubs.py', 'export_fm_hubs.py', 'export_fm_hubs.py']
    assert len(refreshes) == 1
