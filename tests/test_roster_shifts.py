import csv
import uuid

import export_lm_hubs as source
from roster_shifts import summarize, csv_path
from test_roster_hourly import DAY, calendar, attendance


def test_shift_people_labor_dedup_and_station_filter():
    cal = [calendar('A',5,14), calendar('B',5,14), calendar('C',5,14),
           calendar('A',5,14), calendar('X',5,14,999)]
    att = [attendance('A',5,14,5,14), attendance('B',5,14,6,14),
           attendance('A',5,14,5,14), attendance('X',5,14,5,14,999)]
    for row in cal + att:
        who = row.get('ops_id') or row.get('biz_staff_id')
        row['agency_name'] = 'in-house' if who == 'A' else 'GRG'
        row['contract_type_name'] = 'Agency Part-time' if who == 'C' else 'Agency Full-time'
    rows = summarize(cal,att,2149,DAY,source,now=DAY+15*3600)
    assert len(rows)==1
    row=rows[0]
    assert row['shift']=='05:00-14:00'
    assert (row['planned_people'],row['planned_fte'],row['planned_bpo'],row['planned_os'])==(3,1,1,1)
    assert (row['actual_people'],row['actual_fte'],row['actual_bpo'],row['actual_os'])==(2,1,1,0)


def test_split_midnight_unscheduled_and_failure():
    cal=[calendar('A',5,14),calendar('A',15,18),calendar('B',22,6)]
    att=[attendance('C',9,17,9,17)]
    rows=summarize(cal,att,2149,DAY,source,now=DAY+23*3600)
    assert len(rows)==4
    assert rows[-1]['shift']=='22:00-06:00+1'
    assert rows[-1]['shift_end'].startswith('2026-10-08')
    assert rows[1]['planned_people']==0 and rows[1]['actual_people']==1
    failed=summarize(cal,[],2149,DAY,source,att_err='timeout')
    assert all(r['actual_people']=='' and r['planned_people']==1 for r in failed)


def test_actual_uses_calendar_shift_and_labor_when_attendance_labels_missing():
    cal=calendar('A',5,14)
    cal.update(agency_name='GRG',contract_type_name='Agency Part-time')
    att=attendance('A',5,14,6,14)
    att.update(event_id='A',start_time=0,end_time=0)
    row=summarize([cal],[att],2149,DAY,source,now=DAY+15*3600)[0]
    assert row['actual_people']==1 and row['actual_os']==1 and row['actual_fte']==0


def test_run_api_writes_two_compact_tables(monkeypatch):
    monkeypatch.setattr(source,'_ROSTER_DATE_FROM',DAY)
    row=source._cook_roster_hub_summary([calendar('A',5,14)],[],2149,'Hub')[0]
    monkeypatch.setattr(source,'fetch_one',lambda *args: {
        'ok':True,'station_id':2149,'station_name':'Hub','fetched_at':'now','ms':1,'rows':[row]})
    out=source.PACK_ROOT/'output'/('test_roster_'+uuid.uuid4().hex+'.csv')
    try:
        source.run_api('roster',[{'station_id':2149,'station_name':'Hub'}],1,out)
        with out.open(encoding='utf-8-sig') as f:
            reader=csv.DictReader(f)
            assert 'shift_summary' not in reader.fieldnames
            assert not any(k.startswith(('planned_', 'actual_')) for k in reader.fieldnames)
            assert len(list(reader))==1
        with csv_path(out).open(encoding='utf-8-sig') as f:
            reader=csv.DictReader(f)
            assert reader.fieldnames[-1]=='fetched_at'
            shifts=list(reader)
            assert shifts[0]['shift']=='05:00-14:00' and shifts[0]['planned_people']=='1'
            assert shifts[0]['station_name']=='Hub'
    finally:
        out.unlink(missing_ok=True)
        csv_path(out).unlink(missing_ok=True)
