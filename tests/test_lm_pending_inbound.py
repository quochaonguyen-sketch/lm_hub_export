import csv
import uuid

import pytest
import export_lm_hubs as lm


def linehaul(loading=520, inbound=None, station_id=2444):
    return {"retcode": 0, "data": {"list": [{
        "station_id": station_id,
        lm.LM_PENDING_INBOUND_PARTS[0]: loading,
        lm.LM_PENDING_INBOUND_PARTS[1]: inbound,
    }]}}


class Session:
    def __init__(self, *bodies):
        self.bodies = iter(bodies)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs['json']))
        body = next(self.bodies)
        class Response:
            status_code = 200
            def json(self):
                return body
        return Response()


@pytest.mark.parametrize('loading,inbound,total', [(520,None,520),(520,80,600),(None,None,0)])
def test_formula_and_null(loading,inbound,total):
    session=Session(linehaul(loading,inbound))
    result=lm._fetch_lm_pending_inbound(session,{},2444)
    assert result['ok'] and result['pending_inbound']==total
    assert session.calls[0][1]=={'station_id':2444}


def test_matching_station_and_payload_fallback():
    body=linehaul()
    body['data']['list'].insert(0,linehaul(999,999,123)['data']['list'][0])
    session=Session({'retcode':-21001},body)
    assert lm._fetch_lm_pending_inbound(session,{},2444)['pending_inbound']==520
    assert session.calls[1][1]=={'station_id':2444,'is_all':0}


@pytest.mark.parametrize('body',[linehaul(station_id=123), {'retcode':993000161},
    {'retcode':0,'data':{'list':[]}},linehaul(-1,0),linehaul(1.5,0),
    linehaul(True,0),linehaul('NaN',0),
    {'retcode':0,'data':{'list':[{'station_id':2444}]}}])
def test_failure_never_invents_zero(body):
    result=lm._fetch_lm_pending_inbound(Session(body),{},2444)
    assert not result['ok'] and 'pending_inbound' not in result


def test_volume_runs_both_apis_and_exports_same_sheet_column(monkeypatch):
    session=Session({'retcode':0,'data':{'list':[{'station_id':2444,
        'lm_hub_inbounded_order_qty_eod':100,'lm_hub_delivered_order_qty_eod':50}]}},linehaul())
    monkeypatch.setattr(lm,'_thread_session',lambda:(session,{}))
    out=lm.PACK_ROOT/'output'/('test_pending_inbound_'+uuid.uuid4().hex+'.csv')
    try:
        assert lm.run_api('order_volume',[{'station_id':2444,'station_name':'Hub'}],1,out)==(1,0,1)
        assert len(session.calls)==2
        assert session.calls[1][0].endswith(lm.LM_PENDING_INBOUND_ENDPOINT)
        with out.open(encoding='utf-8-sig') as f:
            reader=csv.DictReader(f)
            assert reader.fieldnames[-1]=='fetched_at'
            row=next(reader)
            assert row['pending_inbound']=='520' and row['station_name']=='Hub'
            assert not set(lm.LM_PENDING_INBOUND_PARTS).intersection(reader.fieldnames)
    finally:
        out.unlink(missing_ok=True)


def test_linehaul_failure_skips_hub(monkeypatch):
    session=Session({'retcode':0,'data':{'list':[{'station_id':2444}]}},{'retcode':993000161})
    monkeypatch.setattr(lm,'_thread_session',lambda:(session,{}))
    result=lm.fetch_one('order_volume',2444,'Hub')
    assert not result['ok'] and not result['rows']
    assert result['retcode']==993000161 and 'pending inbound' in result['error']


def test_volume_wrong_station_is_not_joined(monkeypatch):
    session=Session({'retcode':0,'data':{'list':[{'station_id':123}]}},linehaul())
    monkeypatch.setattr(lm,'_thread_session',lambda:(session,{}))
    result=lm.fetch_one('order_volume',2444,'Hub')
    assert not result['ok'] and len(session.calls)==1
    assert 'station_id mismatch' in result['error']
