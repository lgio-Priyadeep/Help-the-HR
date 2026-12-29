from tests.attendance_live import *
from app import workflow

def extras():
    set_clock(MON+" 09:00:00")
    hr_key = fixture("E900",None,20,hr=True)
    hr = client(hr_key)
    manager = client(fixture("E901",None,20))
    user = client(fixture("E902","E901",20))
    set_clock(TUE+" 12:00:00")
    before = change(user,"submit",MON,"PM",0,"E902")
    call(user,before)
    row = view(user,"E902")["halves"][1]
    preview = change(hr,"approve",MON,"PM",row["revision"],"E902")
    call(client(hr_key),preview,409)
    call(hr,dict(action="attendance_queue"))
    provision("E900",action="disable",reason="departure",operation=uuid4())
    call(hr,preview,401)
    backup = client(provision("E903",action="bootstrap",operation=uuid4()))
    assert commit(backup,prepare(backup,"disable",employee="E902",reason="departure")) == 200
    assert commit(backup,prepare(backup,"settle",employee="E902")) == 200
    assert commit(backup,prepare(backup,"close",employee="E902")) == 200
    call(manager,dict(action="attendance_view",subject="E902",start=MON,end=WED),404)
    call(backup,change(backup,"approve",MON,"PM",row["revision"],"E902"))
    assert view(backup,"E902")["worked"] == 1
    print("PASS cross-tab preview rejection, emergency HR recovery and post-close approval")
    second = client(fixture("E904","E901",20))
    leave_id = str(uuid4())
    dates = dict(id=leave_id,manager="E901",starts=WED,ends="2030-01-10",first="AM",last="PM")
    call(second,review(second,dict(action="submit",operation=str(uuid4()),**dates)))
    call(manager,review(manager,dict(action="approve",operation=str(uuid4()),id=leave_id,revision=1)))
    call(second,review(second,dict(action="cancel",id=leave_id,manager="E901",revision=2,operation=str(uuid4()))))
    set_clock(WED+" 12:00:00")
    row = view(second,"E904")["halves"][-1]
    assert row["covered"] and not row["commands"]
    assert commit(backup,prepare(backup,"disable",employee="E904",reason="departure"))==200
    assert commit(backup,prepare(backup,"settle",employee="E904"))==200
    with db() as conn:
        from app.attendance import coverage
        from datetime import date
        assert set(coverage(conn,"E904",date.fromisoformat(WED))) == {WED+"AM", WED+"PM"}
    assert view(backup,"E904")["halves"][-1]["covered"]
    print("PASS expired pending cancellation, retained half and exit trimming")

if __name__=="__main__":
    assert os.getenv("DISPOSABLE")=="yes"
    extras()
