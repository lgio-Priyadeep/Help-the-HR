"""Run on the isolated clock fixture only. Use real staff HTTP and PostgreSQL."""
import os
import sys
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from app import lifecycle
from db.accounts import provision
from tests.fixture_account import provision as fixture
from tests.lifecycle_races import client, commit, db, prepare

MON = "2030-01-07"
TUE = "2030-01-08"
WED = "2030-01-09"


def set_clock(moment):
    with db() as conn:
        conn.execute("UPDATE attendance_fixture SET instant=%s", (moment+"+00",))


def call(user, payload, status=200, preview=False):
    response = user.post("/staff/preview" if preview else "/staff", json=payload)
    assert response.status_code == status, (payload.get("command"), status, response.status_code, response.text[:150])
    assert response.headers.get("cache-control") == "no-store" or status != 200
    return response.json()


def review(user, payload):
    return {**payload, "review":call(user, payload, preview=True)["review"]}


def change(user, command, day, half, revision, subject="E903"):
    payload = dict(action="attendance", subject=subject, date=day, half=half, command=command,
                   revision=revision, operation=str(uuid4()))
    return review(user, payload)


def view(user, subject="E903"):
    return call(user, dict(action="attendance_view", subject=subject, start=MON, end=WED))


def journey():
    hr = client(fixture("E900", None, 20, hr=True))
    former = client(fixture("E901", None, 20))
    new_key = fixture("E902", None, 20)
    manager = client(new_key)
    set_clock(MON+" 09:00:00")
    with db() as conn:
        for kind in ("department","designation"):
            lifecycle.put(conn, kind, "OPS", label="Operations")
        conn.execute("INSERT INTO employee VALUES('E903')")
        from psycopg.types.json import Jsonb
        profile = dict(department="OPS", designation="OPS", manager="E901", probation=0,
                       days=20, equipment=False)
        conn.execute("INSERT INTO life_person(employee_id,status,start_day,profile) VALUES('E903','ready',%s,%s)",
                     (MON, Jsonb(profile)))
        lifecycle.put(conn,"hire",str(uuid4()),"E903","E900",template=1,approved="E900",approved_on=MON)
    employee = client(provision("E903",operation=uuid4(),revision=1))
    assert view(employee)["halves"] == []
    set_clock(TUE+" 09:00:00")
    assert [(row["date"],row["half"]) for row in view(employee)["halves"]] == [(MON,"PM")]
    submit = change(employee,"submit",MON,"PM",0)
    call(employee,submit)
    call(employee,submit)
    call(employee,{**submit,"command":"correct"},409)
    revision = view(employee)["halves"][0]["revision"]
    stale = change(former,"approve",MON,"PM",revision)
    assert commit(hr,prepare(hr,"transfer",employee="E903",manager="E902",department="OPS",designation="OPS")) == 200
    call(former,stale,401)
    call(manager,dict(action="attendance_queue"),401)
    manager = client(new_key)
    assert call(manager,dict(action="attendance_queue"))["items"][0]["subject"] == "E903"
    call(manager,change(manager,"approve",MON,"PM",revision))
    leave_id = str(uuid4())
    leave = dict(action="submit",id=leave_id,operation=str(uuid4()),manager="E902",starts=TUE,ends=TUE,
                 first="AM",last="AM",category="annual")
    call(employee,review(employee,leave))
    set_clock(TUE+" 12:00:00")
    call(employee,change(employee,"submit",TUE,"AM",0))
    revision = view(employee)["halves"][1]["revision"]
    stale = change(manager,"approve",TUE,"AM",revision)
    call(manager,review(manager,dict(action="approve",id=leave_id,revision=1,operation=str(uuid4()))))
    call(manager,stale,409)
    assert call(manager,dict(action="attendance_queue"))["items"][0]["covered"]
    call(manager,change(manager,"reject",TUE,"AM",revision))
    assert view(employee)["worked"] == 1
    revision = view(employee)["halves"][0]["revision"]
    call(employee,change(employee,"correct",MON,"PM",revision))
    set_clock(WED+" 10:00:00")
    assert commit(hr,prepare(hr,"disable",employee="E903",reason="departure")) == 200
    call(employee,dict(action="attendance_queue"),401)
    call(manager,dict(action="attendance_view",subject="E903",start=MON,end=WED),404)
    revision = view(hr)["halves"][0]["revision"]
    call(hr,change(hr,"approve",MON,"PM",revision))
    result = view(hr)
    assert result["worked"] == 0 and len(result["halves"]) == 3
    assert sum(row["covered"] for row in result["halves"]) == 1
    assert all(row["pending"] is None for row in result["halves"])
    assert len(result["history"]) == 6
    with db() as conn:
        assert conn.execute("SELECT used_days FROM leave_balance WHERE employee_id='E903'").fetchone()["used_days"] == 0.5
    print("PASS H six events, one leave half, zero worked, transfer and mid-day exit")
    return hr, manager, new_key


def races(hr, manager, key):
    for index in range(22):
        order = ("approve","reject") if index % 2 == 0 else ("reject","approve")
        employee = f"E{740+index}"
        staff = client(fixture(employee,"E902",20))
        call(staff,change(staff,"submit",MON,"AM",0,employee))
        revision = view(staff,employee)["halves"][0]["revision"]
        users = (manager,client(key))
        bodies = [change(user,command,MON,"AM",revision,employee) for user,command in zip(users,order)]
        barrier = Barrier(2)

        def run(pair):
            user, body = pair
            barrier.wait(10)
            return commit(user,body)

        if index < 20:
            with ThreadPoolExecutor(2) as pool:
                responses = list(pool.map(run,zip(users,bodies)))
        else:
            responses = [commit(user,body) for user,body in zip(users,bodies)]
            assert responses == [200,409]
        assert sorted(responses) == [200,409], responses
        assert len(view(hr,employee)["history"]) == 2
        winner = responses.index(200)
        call(users[winner],bodies[winner])
        # A committed retry by the same actor is idempotent across tabs.
        call(users[1-winner],bodies[winner])
        call(users[1-winner],{**bodies[winner],"command":order[1-winner]},409)
        assert len(view(hr,employee)["history"]) == 2
        call(staff,{**bodies[winner],"operation":str(uuid4())},403)
    print("PASS F 20 contended and two ordered decisions, duplicate confirmation")


def controls(hr, manager, key):
    subject = "E914"
    staff = client(fixture(subject,"E902",20))
    other = client(fixture("E915",None,20))
    payload = dict(action="attendance_view",subject=subject,start=MON,end=WED)
    call(other,payload,404)
    call(staff,payload,422,preview=True)
    call(staff,{**payload,"cursor":-1},422)
    call(staff,{**payload,"start":"2030-02-29"},422)
    call(staff,dict(action="attendance_queue"),403)
    original = change(staff,"submit",MON,"AM",0,subject)
    call(client(key),original,403)
    call(staff,original,422,preview=True)
    call(staff,{**original,"review":None},422)
    call(staff,{**original,"revision":False},422)
    call(staff,{**original,"subject":"E102"},404)
    call(staff,{**original,"extra":True},422)
    call(staff,{**original,"review":original["review"][:-1]+"x"},422)
    set_clock(WED+" 10:05:00")
    call(staff,original,409)
    fresh = change(staff,"submit",MON,"AM",0,subject)
    call(staff,fresh)
    call(staff,{**fresh,"half":"PM"},409)
    revision = view(staff,subject)["halves"][0]["revision"]
    call(staff,change(staff,"withdraw",MON,"AM",revision,subject))
    retry = change(hr,"record",MON,"AM",view(staff,subject)["halves"][0]["revision"],subject)
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(4101,0)")
        call(hr,retry,503)
    call(hr,retry)
    call(hr,{**retry,"subject":"E915"},409)
    call(hr,retry)
    history = view(hr,subject)["history"]
    assert len(history) == 3
    revision = history[0]["id"]
    current = change(staff,"correct",MON,"AM",revision,subject)
    call(staff,current)
    current = change(manager,"reject",MON,"AM",view(staff,subject)["halves"][0]["revision"],subject)
    call(manager,current)
    assert view(staff,subject)["worked"] == 1
    set_clock(WED+" 23:59:59")
    midnight = change(hr,"clear",MON,"AM",view(staff,subject)["halves"][0]["revision"],subject)
    set_clock("2030-01-10 00:00:00")
    call(hr,midnight,409)
    with db() as conn:
        conn.execute("UPDATE staff_account SET manager=NULL,revision=revision+1 WHERE employee_id=%s",(subject,))
    call(manager,payload,404)
    call(staff,payload)
    print("PASS E/F authorization, malformed requests, timeout, expiry, replay, withdrawal and midnight")


def inverse(hr, manager, key):
    subject = "E916"
    staff = client(fixture(subject,"E902",20))
    set_clock(TUE+" 10:00:00")
    leave_id = str(uuid4())
    call(staff,review(staff,dict(action="submit",id=leave_id,operation=str(uuid4()),manager="E902",
                                 starts=TUE,ends=TUE,first="AM",last="AM",category="annual")))
    set_clock(TUE+" 12:00:00")
    call(staff,change(staff,"submit",TUE,"AM",0,subject))
    revision = view(staff,subject)["halves"][-1]["revision"]
    call(manager,change(manager,"approve",TUE,"AM",revision,subject))
    assert view(staff,subject)["worked"] == 1
    call(manager,review(manager,dict(action="approve",id=leave_id,revision=1,operation=str(uuid4()))))
    row = view(staff,subject)["halves"][-1]
    assert row["conflict"] and row["covered"] and row["worked"] == 0
    call(hr,change(hr,"clear",TUE,"AM",row["revision"],subject))
    row = view(staff,subject)["halves"][-1]
    assert row["covered"] and not row["conflict"] and row["worked"] == 0
    print("PASS C inverse approval and conflict clearing")


def pagination(hr, manager, key):
    subject = "E917"
    staff_key = fixture(subject,"E902",20)
    staff = client(staff_key)
    set_clock("2030-03-01 00:00:00")
    with db() as conn:
        conn.execute("""INSERT INTO leave_rule(kind,subject,effective,settings)
            VALUES('calendar','*','2030-01-10','{"weekdays":[0,1,2,3,4,5,6]}'),
                  ('calendar','*','2030-01-10','{"weekdays":[0,1,2,3,4,5,6],"overrides":{"2030-01-12":false}}'),
                  ('calendar','*','2030-03-02','{"weekdays":[]}')""")
    query = dict(action="attendance_view",subject=subject,start="2030-01-10",end="2030-02-09")
    rows = call(staff,query)["halves"]
    assert len(rows) == 60 and not any(row["date"]=="2030-01-12" for row in rows)
    for row in rows[:51]:
        call(staff,change(staff,"submit",row["date"],row["half"],0,subject))
    page = call(staff,query)
    assert len(page["history"]) == 50 and page["cursor"]
    second = call(staff,{**query,"cursor":page["cursor"]})
    assert len(second["history"]) == 1 and not second["cursor"]
    assert second["history"][0]["id"] < page["cursor"]
    queue = call(manager,dict(action="attendance_queue"))
    assert len(queue["items"]) == 50 and queue["cursor"]
    tail = call(manager,dict(action="attendance_queue",cursor=queue["cursor"]))
    assert len(tail["items"]) == 1 and not tail["cursor"]
    row = tail["items"][0]
    call(manager,change(manager,"reject",row["date"],row["half"],row["revision"],subject))
    assert not call(manager,dict(action="attendance_queue",cursor=queue["cursor"]))["items"]
    with db() as conn:
        conn.execute("""UPDATE life_person SET status='scheduled',cutoff='2030-03-02 00:00:00+00',
            settle='2030-03-02' WHERE employee_id=%s""",(subject,))
    set_clock("2030-03-02 00:00:00")
    call(staff,query,401)
    call(manager,query,404)
    assert len(call(hr,query)["halves"]) == 60
    assert not call(manager,dict(action="attendance_queue"))["items"]
    assert len(call(hr,dict(action="attendance_queue"))["items"]) == 50
    print("PASS B/G historical calendar, history and queue pages, cutoff without worker")


def rollback(hr, manager, key):
    subject = "E918"
    staff = client(fixture(subject,"E902",20))
    body = change(staff,"submit",MON,"AM",0,subject)
    with db() as conn:
        conn.execute("""CREATE FUNCTION fail_attendance() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Injected fixture failure'; END $$""")
        conn.execute("""CREATE TRIGGER fail_attendance AFTER INSERT ON attendance_event
            FOR EACH ROW EXECUTE FUNCTION fail_attendance()""")
    call(staff,body,503)
    assert not view(staff,subject)["history"]
    with db() as conn:
        conn.execute("DROP TRIGGER fail_attendance ON attendance_event")
    call(staff,body)
    assert len(view(staff,subject)["history"]) == 1
    call(staff,body)
    assert len(view(staff,subject)["history"]) == 1
    new_key = provision(subject,action="rotate",revision=1,operation=uuid4())
    call(staff,body,401)
    renewed = client(new_key)
    call(renewed,body)
    revision = view(renewed,subject)["halves"][0]["revision"]
    call(renewed,change(renewed,"withdraw",MON,"AM",revision,subject))
    print("PASS F rollback, response retry and rotated access")


def leave_changes(hr, manager, key):
    subject = "E919"
    staff = client(fixture(subject,"E902",20))
    set_clock(MON+" 09:00:00")
    leave_id = str(uuid4())
    dates = dict(id=leave_id,manager="E902",starts=TUE,ends=TUE,first="AM",last="AM")

    def action(user, name, **fields):
        call(user,review(user,dict(action=name,operation=str(uuid4()),**fields)))

    def decide(revision, name="approve"):
        action(manager,name,id=leave_id,revision=revision)

    def slots():
        with db() as conn:
            from app.attendance import coverage
            from datetime import date
            return set(coverage(conn,subject,date.fromisoformat(MON)))

    action(staff,"submit",**dates)
    decide(1)
    action(staff,"reschedule",**{**dates,"first":"PM","last":"PM","revision":2})
    assert slots() == {TUE+"AM"}
    decide(3)
    assert slots() == {TUE+"PM"}
    action(staff,"cancel",id=leave_id,manager="E902",revision=4)
    assert slots() == {TUE+"PM"}
    action(staff,"withdraw",id=leave_id,revision=5)
    assert slots() == {TUE+"PM"}
    action(staff,"cancel",id=leave_id,manager="E902",revision=6)
    decide(7)
    assert not slots()
    set_clock(WED+" 00:00:00")
    assert all(not row["covered"] for row in view(staff,subject)["halves"])
    print("PASS C future amendment, cancellation and withdrawal with original coverage")


def real_clock():
    """A fresh install has no completed work slots before installation."""
    subject = "E998"
    staff = client(fixture(subject,None,20))
    with db() as conn:
        instant = conn.execute("SELECT clock_timestamp() AS now, installed FROM attendance_install").fetchone()
        assert instant["installed"] <= instant["now"]
        assert not conn.execute("SELECT to_regclass('attendance_fixture') AS fixture").fetchone()["fixture"]
    today = instant["now"].date()
    start = today - timedelta(days=1)
    data = call(staff,dict(action="attendance_view",subject=subject,start=str(start),end=str(today)))
    assert not data["history"]
    assert all(row["date"] == str(today) and row["half"] == "AM" and
               instant["installed"].date() == today and instant["installed"].hour == 0 and
               instant["installed"].minute == 0 and instant["installed"].second == 0 and
               instant["installed"].microsecond == 0 for row in data["halves"])
    for day in (start,today):
        call(staff,dict(action="attendance",subject=subject,date=str(day),half="PM",
                        command="submit",operation=str(uuid4()),revision=0),409,preview=True)
    print("PASS real database clock, pre-install and incomplete half denial")


def main():
    if os.getenv("DISPOSABLE") != "yes":
        raise SystemExit("Disposable only")
    if sys.argv[1:] == ["--real-clock"]:
        real_clock()
        return
    with db() as conn:
        assert conn.execute("SELECT instant FROM attendance_fixture").fetchone()["instant"].year == 2030
        assert not conn.execute("SELECT 1 FROM attendance_event").fetchone()
    actors = journey()
    races(*actors)
    controls(*actors)
    inverse(*actors)
    rollback(*actors)
    leave_changes(*actors)
    pagination(*actors)


if __name__ == "__main__":
    main()
