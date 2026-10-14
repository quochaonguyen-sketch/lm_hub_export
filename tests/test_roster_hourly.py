from datetime import datetime
import json
import export_lm_hubs as source
from roster_hourly import summarize

DAY = int(datetime(2026, 10, 7, tzinfo=source.TZ).timestamp())


def calendar(person, start, end, sid=2149):
    return {'ops_id':person, 'department_name':'FM/LM', 'list':{'event_list':[
        {'event_station_id':sid, 'event_date':DAY, 'event_id':person,
         'slot_time_start':start*3600, 'slot_time_end':end*3600}]}}


def attendance(person, start, end, cin, cout, sid=2149):
    return {'biz_staff_id':person,'staff_id':'staff-'+person,'department_name':'FM/LM',
            'event_station_id':sid,'date':'2026-10-07',
            'start_time':DAY+start*3600,'end_time':DAY+end*3600,
            'clock_in_time':DAY+cin*3600 if cin is not None else 0,
            'clock_out_time':DAY+cout*3600 if cout is not None else 0}


def test_hour_points_late_start_end_boundary_and_dedup():
    cal=[calendar('A',9,13),calendar('A',9,13),calendar('B',10,14),calendar('X',9,15,999)]
    att=[attendance('A',9,13,9.5,12.5), attendance('A',9,13,9.5,12.5),
         attendance('B',10,14,10.5,14),attendance('X',9,15,9,15,999)]
    r=summarize(cal,att,2149,DAY,source,now=DAY+15*3600)
    assert (r['planned_10h'],r['actual_10h'])==(2,1)
    assert (r['planned_11h'],r['actual_11h'])==(2,2)
    assert (r['planned_13h'],r['actual_13h'])==(1,1)
    assert (r['planned_14h'],r['actual_14h'])==(0,0)
    assert json.loads(r['shift_summary'])[0]['planned_people']==1
    assert json.loads(r['shift_summary'])[0]['clocked_in_people']==1


def test_open_clock_out_future_blank_and_attendance_failure():
    cal=[calendar('A',9,17)]
    att=[attendance('A',9,17,9,None)]
    r=summarize(cal,att,2149,DAY,source,now=DAY+13*3600)
    assert r['actual_13h']==1 and r['actual_14h']==''
    assert r['planned_14h']==1 and r['open_clock_out_people']==1
    bad=summarize(cal,[],2149,DAY,source,att_err='timeout',now=DAY+13*3600)
    assert bad['planned_10h']==1 and bad['actual_10h']=='' and bad['hourly_data_status']=='partial'


def test_split_shift_and_missing_time():
    cal=[calendar('A',9,11),calendar('A',13,17),calendar('B',22,6)]
    r=summarize(cal,[],2149,DAY,source,now=DAY+23*3600)
    assert r['planned_12h']==0 and r['planned_13h']==1
    assert r['planned_23h']==1 and r['planned_05h']==0
    invalid=calendar('C',9,17)
    invalid['list']['event_list'][0].pop('slot_time_end')
    r=summarize([invalid],[],2149,DAY,source,now=DAY+23*3600)
    assert r['missing_shift_time_people']==1 and r['hourly_data_status']=='partial'


def test_roster_summary_has_shift_rows_instead_of_hourly_columns(monkeypatch):
    monkeypatch.setattr(source,'_ROSTER_DATE_FROM',DAY)
    row=source._cook_roster_hub_summary([calendar('A',9,17)],
        [attendance('A',9,17,9,17)],2149,'Hub')[0]
    assert row['_shift_rows'][0]['planned_people']==1
    assert not any(key.startswith(('planned_', 'actual_')) for key in source.ROSTER_KEY_METRICS)
    assert 'shift_summary' not in source.ROSTER_KEY_METRICS
