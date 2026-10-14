import csv
import uuid
import export_lm_hubs as lm
import export_fm_hubs as fm


def test_fm_column_mapping_preserves_values_and_drops_requested_columns():
    result = dict.fromkeys(fm.COLUMNS, 999)
    result.update(inbound=10, outbound=20, picked=30, pickup_done=40, fetched_at='2026-10-07 10:00:00')
    row = fm.export_row(result)
    assert row['Total FM Inbound'] == 10 and row['Outbound'] == 20 and row['Picked'] == 30
    assert row['handover'] == 40 and row['fetched_at'] == result['fetched_at']
    assert list(row)[-1] == 'fetched_at'
    excluded = {'pending_pickup_svp','pending_pickup','hub_received','hub_packing_packed',
                'hub_lh_packing_packed','hub_soc_transporting','fm_side_orders','volume_update_at','error','pickup_done'}
    assert not excluded.intersection(row)


def test_lm_run_api_excludes_requested_columns(monkeypatch):
    excluded = {'data_from_time','lm_hub_avg_daily_delivered_order_qty_7d',
                'lm_hub_avg_daily_returned_to_seller_order_qty_7d','lm_hub_return_inbounded_order_qty_eod',
                'lm_hub_returned_to_seller_order_qty_eod','max_time'}
    row = dict.fromkeys(excluded, 999)
    row.update(lm_hub_inbounded_order_qty_eod=123,lm_hub_delivered_order_qty_eod=45,update_at_timestamp=1791350000)
    out = lm.PACK_ROOT / 'output' / ('test_lm_columns_'+uuid.uuid4().hex+'.csv')
    monkeypatch.setattr(lm,'fetch_one',lambda *args: {'ok':True,'station_id':2149,'station_name':'Hub',
                      'fetched_at':'2026-10-07 10:00:00','rows':[row], 'ms':1})
    lm.run_api('order_volume',[{'station_id':2149,'station_name':'Hub'}],1,out)
    with out.open(encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        assert not excluded.intersection(reader.fieldnames)
        rows=list(reader)
    assert rows[0]['lm_hub_inbounded_order_qty_eod']=='123'
    assert rows[0]['lm_hub_delivered_order_qty_eod']=='45'
    assert rows[0]['update_at_timestamp']=='1791350000'
