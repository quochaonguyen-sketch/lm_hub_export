"""Backlog D0 uses hub delivery progress; no tracking-list requests."""
import csv
import uuid
import pytest
import export_lm_hubs as lm


def sample():
    return dict(zip(lm.BACKLOG_D0_METRICS[1:], [1350,4203,34,1500,42]))


def test_formula_sample():
    row=lm.cook_backlog_d0(sample())
    assert row['backlog_d0']==5587
    assert row['lm_hub_fleet_delivered_order_qty_eod']==1500
    assert row['lm_hub_total_driver_qty_eod']==42


@pytest.mark.parametrize('value',[None,'',True,-1,1.5,'NaN'])
def test_missing_or_invalid_counts_not_zero(value):
    row=sample()
    row[lm.BACKLOG_D0_PARTS[0]]=value
    with pytest.raises(ValueError): lm.cook_backlog_d0(row)


def test_run_api_new_endpoint_and_exact_columns(monkeypatch):
    calls=[]
    class Session:
        def post(self,url,**kwargs):
            calls.append((url,kwargs['json']))
            class Response:
                status_code=200
                def json(self): return {'retcode':0,'data':{**sample(),'sla_flag':0,'update_at_timestamp':123}}
            return Response()
    monkeypatch.setattr(lm,'_thread_session',lambda: (Session(),{}))
    out=lm.PACK_ROOT/'output'/('test_backlog_d0_'+uuid.uuid4().hex+'.csv')
    assert lm.run_api('backlog_d0',[{'station_id':168,'station_name':'Hub'}],1,out)==(1,0,1)
    assert len(calls)==1
    assert calls[0][0].endswith('operation__lm_delivery_progress__10m_v3')
    assert calls[0][1]=={'station_id':168}
    with out.open(encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        assert reader.fieldnames==['station_id','station_name',*lm.BACKLOG_D0_METRICS,'fetched_at']
        rows=list(reader)
    assert rows[0]['backlog_d0']=='5587'


def test_age_backlog_no_longer_calls_tracking_search(monkeypatch):
    calls=[]
    class Session:
        def post(self,url,**kwargs):
            calls.append(url)
            class Response:
                status_code=200
                def json(self): return {'retcode':0,'data':{'list':[{'lm_hub_backlog_gte_1d_order_qty_td':531}]}}
            return Response()
    monkeypatch.setattr(lm,'_thread_session',lambda: (Session(),{}))
    result=lm.fetch_one('backlog',168,'Hub')
    assert result['ok'] and len(calls)==1
    assert calls[0].endswith('operation__lm_backlog__10m_v3')
    assert 'backlog_d0' not in result['rows'][0]
    assert 'backlog_d0' not in lm.BACKLOG_KEY_METRICS
