import argparse
import threading
import pytest
import cookie_launcher as cl


def test_interval_defaults_overrides_and_validation():
    args = cl.build_parser().parse_args(['--api-intervals', 'delivery_progress=15,order_volume=30,backlog=10'])
    assert cl.task_intervals(args)['backlog'] == 10
    assert cl.task_intervals(args)['delivery_progress'] == 15
    assert cl.task_intervals(args)['order_volume'] == 30
    for value in ('bad=5', 'order_volume=0', 'order_volume=nan', 'order_volume=5,order_volume=10'):
        with pytest.raises(argparse.ArgumentTypeError):
            cl.parse_api_intervals(value)


def test_independent_deadlines_and_no_overlapping_or_catchup(monkeypatch):
    args = cl.build_parser().parse_args(['--apis','order_volume,delivery_progress'])
    args.stop_event = threading.Event()
    clock = [0.0]
    monkeypatch.setattr(cl.time, 'monotonic', lambda: clock[0])
    def pause(seconds, args):
        if args.stop_event.is_set():
            raise cl.CycleCancelled()
        clock[0] += seconds
    monkeypatch.setattr(cl, 'pause', pause)
    monkeypatch.setattr(cl, 'log', lambda *a: None)
    calls = []
    def cycle(run_args, next_at):
        calls.append((run_args.apis, round(clock[0])))
        clock[0] += 60 # Each task takes one minute.
        if len(calls)==5:
            args.stop_event.set()
        return True
    monkeypatch.setattr(cl, 'one_cycle', cycle)
    with pytest.raises(cl.CycleCancelled):
        cl.run_task_schedule(args)
    assert calls == [('order_volume',0), ('delivery_progress',60),
                     ('delivery_progress',1020), ('order_volume',1860), ('delivery_progress',1980)]


def test_once_delayed_uses_each_task_interval(monkeypatch):
    args = cl.build_parser().parse_args(['--apis','order_volume,delivery_progress','--once','--start-delayed'])
    clock = [0.0]
    monkeypatch.setattr(cl.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(cl, 'pause', lambda seconds, args: clock.__setitem__(0, clock[0]+seconds))
    monkeypatch.setattr(cl, 'log', lambda *a: None)
    calls = []
    monkeypatch.setattr(cl, 'one_cycle', lambda args, next_at: calls.append((args.apis, round(clock[0]))) or True)
    assert cl.run_task_schedule(args)==0
    assert calls == [('delivery_progress',900), ('order_volume',1800)]


def test_failed_task_waits_own_interval_and_force_runs_all(monkeypatch):
    args = cl.build_parser().parse_args(['--apis','order_volume,delivery_progress','--once','--start-delayed'])
    args.run_now_event = threading.Event()
    args.status_callback = lambda phase, details: args.run_now_event.set() if phase=='waiting' else None
    calls = []
    monkeypatch.setattr(cl, 'log', lambda *a: None)
    monkeypatch.setattr(cl, 'one_cycle', lambda args, next_at: calls.append(args.apis) or False)
    assert cl.run_task_schedule(args)==1
    assert calls==['order_volume','delivery_progress']


def test_daily_time_validation_and_next_vn_date():
    import datetime as dt
    assert cl.build_parser().parse_args([]).daily_all_at == "23:30"
    assert cl.parse_daily_time("off") is None
    for bad in ("24:00", "23:60", "11h30", "9:30"):
        with pytest.raises(argparse.ArgumentTypeError):cl.parse_daily_time(bad)
    tz = dt.timezone(dt.timedelta(hours=7))
    before = dt.datetime(2026,10,9,23,29,59,tzinfo=tz)
    assert cl.next_daily_run(before,"23:30") == before.replace(hour=23,minute=30,second=0)
    after = dt.datetime(2026,10,9,23,30,1,tzinfo=tz)
    assert cl.next_daily_run(after,"23:30").date() == dt.date(2026,10,10)


@pytest.mark.parametrize("success", [True,False])
def test_2330_runs_all_once_and_resets_intervals_even_if_subset_selected(monkeypatch,success):
    import datetime as dt
    args=cl.build_parser().parse_args(["--apis","order_volume","--start-delayed"])
    args.stop_event=threading.Event()
    clock=[0.0];base=dt.datetime(2026,10,9,23,29,58,tzinfo=dt.timezone(dt.timedelta(hours=7)))
    monkeypatch.setattr(cl.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr(cl,"_vn_now",lambda:base+dt.timedelta(seconds=clock[0]))
    def pause(seconds,args):
        if args.stop_event.is_set():raise cl.CycleCancelled()
        clock[0]+=seconds
    monkeypatch.setattr(cl,"pause",pause);monkeypatch.setattr(cl,"log",lambda *a:None)
    calls=[];finished=[]
    def cycle(run_args,next_at):
        calls.append((run_args.apis,round(clock[0]),next_at.date()));clock[0]+=30;return success
    monkeypatch.setattr(cl,"one_cycle",cycle)
    def status(phase,data):
        if phase=="finished" and data.get("task")=="all":finished.append(data);args.stop_event.set()
    args.status_callback=status
    with pytest.raises(cl.CycleCancelled):cl.run_task_schedule(args)
    assert calls==[("all",2,dt.date(2026,10,10))]
    assert finished[0]["ok"] is success
    assert finished[0]["task_due"]["order_volume"]==clock[0]+1800


def test_busy_task_queues_daily_all_before_other_regular_tasks(monkeypatch):
    import datetime as dt
    args=cl.build_parser().parse_args(["--apis","order_volume,delivery_progress"])
    args.stop_event=threading.Event();clock=[0.0]
    base=dt.datetime(2026,10,9,23,29,50,tzinfo=dt.timezone(dt.timedelta(hours=7)))
    monkeypatch.setattr(cl.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr(cl,"_vn_now",lambda:base+dt.timedelta(seconds=clock[0]))
    monkeypatch.setattr(cl,"log",lambda *a:None)
    def pause(seconds,args):
        if args.stop_event.is_set():raise cl.CycleCancelled()
        clock[0]+=seconds
    monkeypatch.setattr(cl,"pause",pause)
    calls=[]
    def cycle(run_args,next_at):
        calls.append(run_args.apis);clock[0]+=20
        if run_args.apis=="all":args.stop_event.set()
        return True
    monkeypatch.setattr(cl,"one_cycle",cycle)
    with pytest.raises(cl.CycleCancelled):cl.run_task_schedule(args)
    assert calls==["order_volume","all"]


def test_once_mode_does_not_add_daily_all(monkeypatch):
    import datetime as dt
    args=cl.build_parser().parse_args(["--once","--apis","roster"])
    monkeypatch.setattr(cl,"_vn_now",lambda:dt.datetime(2026,10,9,23,30,tzinfo=dt.timezone(dt.timedelta(hours=7))))
    monkeypatch.setattr(cl,"log",lambda *a:None)
    calls=[];monkeypatch.setattr(cl,"one_cycle",lambda args,next_at:calls.append(args.apis) or True)
    assert cl.run_task_schedule(args)==0 and calls==["roster"]
