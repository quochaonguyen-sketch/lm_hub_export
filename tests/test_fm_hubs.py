import pytest
import export_fm_hubs as fm


def test_fetch_all_fm_apis_and_pending_fields(monkeypatch):
    calls = []
    progress = {field: 0 for field in fm.METRICS['progress'].values()}
    progress.update(station_id=168, in_hub_order_qty_td=391,
                    from_seller_pending_pickup_order_qty_td=2975,
                    pending_pickup_order_qty_td=3000,
                    from_svp_pending_pickup_order_qty_td=25)
    volume = {field: 10 for field in fm.METRICS['volume'].values()}
    backlog = {field: 0 for field in fm.METRICS['backlog'].values()}
    backlog.update(pending_pickup_from_seller_backlog_1_2_days_order_qty_td=388,
                   pending_pickup_from_seller_backlog_3_5_days_order_qty_td=14,
                   pending_pickup_from_seller_backlog_order_qty_td=402,
                   fm_stuck_at_driver_backlog_12_24_hrs_order_qty_td=5,
                   fm_stuck_at_driver_backlog_24_48_hrs_order_qty_td=3,
                   fm_stuck_at_driver_backlog_gt_48_hrs_order_qty_td=1,
                   fm_stuck_at_driver_backlog_order_qty_td=9,
                   fm_stuck_at_hub_backlog_4_12_hrs_order_qty_td=3,
                   fm_stuck_at_hub_backlog_12_24_hrs_order_qty_td=67,
                   fm_stuck_at_hub_backlog_order_qty_td=70,
                   sla_flag=0, update_at_timestamp=1791698109)
    class Session:
        closed = False
        def post(self, url, **kwargs):
            calls.append((url, kwargs['json']))
            class Response:
                def raise_for_status(self): pass
                def json(self):
                    data = next(data for api, data in [('progress', progress), ('volume', volume), ('backlog', backlog)]
                                if url.endswith(fm.ENDPOINTS[api]))
                    return {'retcode': 0, 'data': data}
            return Response()
        def close(self): self.closed = True
    session = Session()
    monkeypatch.setattr(fm, 'build_session', lambda _: (session, {}, 'cookies.json'))
    result, raw = fm.fetch_hub({'station_id':168, 'station_name':'Hub'}, 'cookies.json')
    assert result['pending_outbound'] == 391
    assert result['pending_pickup'] == 2975
    assert result['pending_pickup_total'] == 3000
    assert result['pending_pickup_svp'] == 25
    assert result['outbound'] == 10 and result['data_status'] == 'complete'
    assert len(calls) == 3
    assert [body for _, body in calls] == [{'station_id':168}, {'station_id':168}, {'station_id_list':[168]}]
    assert set(raw['responses']) == {'volume','progress','backlog'} and session.closed
    exported = fm.backlog_export_row(result)
    assert exported['pending_pickup_from_seller_backlog'] == 402
    assert exported['pending_pickup_from_seller_backlog_1_2_days'] == 388
    assert exported['pending_pickup_from_seller_backlog_3_5_days'] == 14
    assert exported['pending_pickup_from_seller_backlog_gt_5_days'] == 0
    assert list(exported) == list(fm.BACKLOG_EXPORT_FIELDS)
    assert len(fm.METRICS['backlog']) == 4
    assert result['backlog_update_at'] == 1791698109
    assert fm.export_row(result)['pending_pickup_total'] == 3000
    assert not set(fm.METRICS['backlog']).intersection(fm.export_row(result))


@pytest.mark.parametrize('payload,status', [
    ({'retcode': 0, 'data': {}}, 'no_data'),
    ({'retcode': -1, 'message': 'Failed'}, 'error'),
    ({'retcode': 0, 'data': {'pending_pickup_from_seller_backlog_order_qty_td': None}}, 'error'),
])
def test_backlog_failure_prevents_complete_export(monkeypatch, payload, status):
    class Session:
        def post(self, url, **kwargs):
            class Response:
                def raise_for_status(self): pass
                def json(self):
                    if url.endswith(fm.ENDPOINTS['backlog']):
                        return payload
                    api = 'progress' if url.endswith(fm.ENDPOINTS['progress']) else 'volume'
                    return {'retcode': 0, 'data': {field: 0 for field in fm.METRICS[api].values()}}
            return Response()
        def close(self): pass
    monkeypatch.setattr(fm, 'build_session', lambda _: (Session(), {}, 'cookies.json'))
    result, raw = fm.fetch_hub({'station_id':370, 'station_name':'Hub'}, 'cookies.json')
    assert result['data_status'] == status
    assert result['volume_data_status'] == 'complete'
    assert result['backlog_data_status'] == status
    assert result['pending_pickup_from_seller_backlog'] == ''
    assert 'backlog' in result['error']
    assert raw['responses']['backlog'] == payload


def test_backlog_missing_parameter_keeps_station_list_payload():
    calls = []
    class Session:
        def post(self, url, **kwargs):
            calls.append(kwargs['json'])
            class Response:
                def raise_for_status(self): pass
                def json(self): return {'retcode': -21001}
            return Response()
    assert fm.fetch_api(Session(), {}, 'backlog', '370')['retcode'] == -21001
    assert calls == [{'station_id_list': [370]}]


def test_request_retries_is_all_only_for_missing_parameter():
    class Session:
        def __init__(self): self.calls = []
        def post(self, url, **kwargs):
            self.calls.append(kwargs['json'])
            payload = {'retcode': -21001} if len(self.calls)==1 else {'retcode':0,'data':{}}
            class Response:
                def raise_for_status(self): pass
                def json(self): return payload
            return Response()
    session = Session()
    assert fm.fetch_api(session, {}, 'volume', 168)['retcode'] == 0
    assert session.calls == [{'station_id':168}, {'is_all':0,'station_id':168}]


def test_wrong_hub_or_empty_data_rejected():
    for payload in ({'retcode':0,'data':{'station_id':999}}, {'retcode':0,'data':None}, {'retcode':-1}):
        with pytest.raises(ValueError):
            fm.hub_row(payload, 168)


def test_auth_failure_stops_requests_and_retains_raw(monkeypatch):
    import threading
    event = threading.Event()
    calls = []
    class Session:
        def post(self, url, **kwargs):
            calls.append(url)
            class Response:
                def raise_for_status(self): pass
                def json(self):
                    return {'retcode': 993000161, 'data': None, 'message': 'Authentication failed'}
            return Response()
        def close(self): pass
    monkeypatch.setattr(fm, 'build_session', lambda _: (Session(), {}, 'cookies.json'))
    hub = {'station_id':168, 'station_name':'Hub'}
    result, raw = fm.fetch_hub(hub, 'cookies.json', event)
    assert event.is_set() and len(calls) == 1
    assert raw['responses']['volume']['retcode'] == 993000161
    assert result['data_status'] == 'error' and result['inbound'] == ''
    fm.fetch_hub(hub, 'cookies.json', event)
    assert len(calls) == 1


def test_empty_hub_does_not_trigger_auth_refresh(monkeypatch):
    import threading
    event = threading.Event()
    class Session:
        def post(self, *args, **kwargs):
            class Response:
                def raise_for_status(self): pass
                def json(self): return {'retcode':0, 'data':{}}
            return Response()
        def close(self): pass
    monkeypatch.setattr(fm, 'build_session', lambda _: (Session(), {}, 'cookies.json'))
    result, _ = fm.fetch_hub({'station_id':6479,'station_name':'Hub'}, 'cookies.json', event)
    assert result['data_status'] == 'no_data'
    assert result['inbound'] == '' and result['pending_pickup'] == ''
    assert not event.is_set()


@pytest.mark.parametrize('status,expected_exit,should_push', [('no_data',0,True),('error',0,True),('auth',4,False)])
def test_main_partial_upload_and_auth_block(monkeypatch, status, expected_exit, should_push):
    import uuid
    import csv
    out = fm.source.PACK_ROOT / 'output' / ('test_fm_' + uuid.uuid4().hex)
    hubs = [{'station_id':168,'station_name':'Good'}, {'station_id':6479,'station_name':'Empty'}]
    monkeypatch.setattr(fm.source, 'load_hubs', lambda _: hubs)
    class Session:
        def close(self): pass
    monkeypatch.setattr(fm, 'build_session', lambda _: (Session(), {}, 'cookies.json'))
    def fetch(hub, cookie_file, auth_failed):
        row = dict.fromkeys(fm.COLUMNS, '')
        row_status = 'complete' if hub['station_id']==168 else 'error' if status=='auth' else status
        row.update(hub, data_status=row_status, volume_data_status=row_status, backlog_data_status=row_status)
        if hub['station_id']==168:
            row['inbound'] = 123
        elif status=='auth':
            auth_failed.set()
        return row, {}
    monkeypatch.setattr(fm, 'fetch_hub', fetch)
    pushes=[]
    monkeypatch.setattr(fm, 'push_csv_to_tab', lambda *args, **kwargs: pushes.append(args))
    assert fm.main(['--out-dir',str(out),'--google-sheet-id','test-sheet']) == expected_exit
    assert bool(pushes) == should_push
    if should_push:
        assert [(args[0].name, args[1]) for args in pushes] == [
            ('fm_hubs.csv', 'FM Order Volume D0'),
            ('fm_pending_pickup_backlog.csv', 'FM Pending Pickup Backlog D0'),
        ]
        assert all(args[2] == 'test-sheet' for args in pushes)
    with (out/'fm_hubs.csv').open(encoding='utf-8-sig') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==1 and rows[0]['Total FM Inbound']=='123' and rows[0]['station_id']=='168'
    assert list(rows[0]) == list(fm.EXPORT_FIELDS)
    assert list(rows[0])[-1] == 'fetched_at'
    with (out/'fm_pending_pickup_backlog.csv').open(encoding='utf-8-sig') as f:
        backlog_rows = list(csv.DictReader(f))
    assert len(backlog_rows) == 1 and backlog_rows[0]['station_id'] == '168'
    assert list(backlog_rows[0]) == list(fm.BACKLOG_EXPORT_FIELDS)


@pytest.mark.parametrize('volume_status,backlog_status,expected_tab', [
    ('complete', 'error', 'FM Order Volume D0'),
    ('no_data', 'complete', 'FM Pending Pickup Backlog D0'),
])
def test_separate_tabs_upload_independently(monkeypatch, volume_status, backlog_status, expected_tab):
    import uuid
    import csv
    out = fm.source.PACK_ROOT / 'output' / ('test_fm_separate_' + uuid.uuid4().hex)
    monkeypatch.setattr(fm.source, 'load_hubs', lambda _: [{'station_id':370, 'station_name':'Hub'}])
    class Session:
        def close(self): pass
    monkeypatch.setattr(fm, 'build_session', lambda _: (Session(), {}, 'cookies.json'))
    row = dict.fromkeys(fm.COLUMNS, '')
    row.update(station_id=370, station_name='Hub', data_status='error',
               volume_data_status=volume_status, backlog_data_status=backlog_status)
    monkeypatch.setattr(fm, 'fetch_hub', lambda *args: (row, {}))
    pushes = []
    monkeypatch.setattr(fm, 'push_csv_to_tab', lambda *args, **kwargs: pushes.append(args))
    assert fm.main(['--out-dir', str(out), '--google-sheet-id', 'test-sheet']) == 0
    assert len(pushes) == 1 and pushes[0][1] == expected_tab
    for name, status in [('fm_hubs.csv', volume_status), ('fm_pending_pickup_backlog.csv', backlog_status)]:
        with (out/name).open(encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == (1 if status == 'complete' else 0)


def test_cannot_overwrite_volume_with_backlog():
    with pytest.raises(SystemExit) as exc:
        fm.main(['--google-backlog-tab', 'FM Order Volume D0'])
    assert exc.value.code == 2
