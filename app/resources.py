"""Document requirements, equipment custody and independent probation review."""

from datetime import date, timedelta
from uuid import UUID, uuid5

from app import access, management
from app import lifecycle as life
from app.ledger import require
from app.lifecycle import item, put, require_active, update


def document(db, actor, cmd, f, today, oid, hr):
    if cmd == "requirement":
        e = f["employee"]
        require(hr and actor != e, "Independent HR required.", 403)
        require_active(db, e)
        require(
            f["mode"] != "submit" or f["audience"] == "staff",
            "Submissions must be visible to the subject.",
            422,
        )
        owner = e if f["mode"] == "submit" else actor
        put(
            db,
            "document",
            oid,
            e,
            owner,
            f["due"],
            label=f["label"],
            mode=f["mode"],
            audience=f["audience"],
            version=0,
        )
        management.notify(db, owner, "A document is required.")
        return e
    r = item(db, "document", f["id"])
    d = r["data"]
    e = r["subject"]
    self = actor == e and d["audience"] == "staff"
    admin = hr and actor != e
    require(admin or self, "Record unavailable.", 404)
    version = d["version"]
    if cmd == "purge":
        require(admin, "HR required.", 403)
        require(0 < f["version"] < version or (r["state"] == "retired" and f["version"] == version))
        require(
            db.execute(
                "DELETE FROM life_blob WHERE requirement=%s AND version=%s", (r["id"], f["version"])
            ).rowcount
            == 1
        )
        return e
    require_active(db, e)
    require(r["state"] != "retired")
    if cmd == "publish":
        require((d["mode"] == "issue" and admin) or (d["mode"] == "submit" and self), "Not assigned.", 403)
        require(not f["expiry"] or date.fromisoformat(f["expiry"]) >= today, "Expired document.", 422)
        require(
            db.execute(
                "SELECT count(*) n FROM life_blob WHERE requirement=%s AND version IS NOT NULL", (r["id"],)
            ).fetchone()["n"]
            < 10,
            "Purge a retired version first.",
        )
        require(
            db.execute(
                """UPDATE life_blob SET version=%s,expires=NULL WHERE handle=%s AND actor=%s
          AND epoch=(SELECT epoch FROM life_person WHERE employee_id=%s) AND requirement=%s
          AND staged_revision=%s AND version IS NULL AND expires>clock_timestamp() AND digest=%s""",
                (version + 1, f["handle"], actor, actor, r["id"], r["revision"], f["digest"]),
            ).rowcount
            == 1,
            "Stage expired. Upload again.",
        )
        issued = d["mode"] == "issue"
        r["owner_id"] = e if issued and self_visible(d) else (actor if issued else None)
        state = "done" if d["audience"] == "hr" else "open"
        update(
            db,
            r,
            state=state,
            version=version + 1,
            expiry=f["expiry"],
            digest=f["digest"],
            submitted_by=actor,
            decision=None,
            acknowledged=None,
        )
        if issued and self_visible(d):
            db.execute(
                """UPDATE life_item SET state='open', revision=revision+1 WHERE kind='task'
               AND data->>'link'=%s AND state='done' AND EXISTS(SELECT FROM life_item WHERE subject=%s AND kind='onboard' AND state='open')""",
                (r["id"], e),
            )
            if not db.execute(
                "SELECT 1 FROM life_item WHERE kind='task' AND data->>'link'=%s AND state='open'",
                (r["id"],),
            ).fetchone():
                life.task(
                    db,
                    str(uuid5(UUID(oid), "ack")),
                    e,
                    e,
                    "Acknowledge document",
                    r["due"],
                    "document",
                    link=r["id"],
                )
        if not issued:
            for h in db.execute(
                "SELECT employee_id FROM staff_account WHERE is_hr AND employee_id<>%s", (e,)
            ):
                management.notify(db, h["employee_id"], "Review a submitted document.")
    else:
        require(
            version and r["state"] == "open" and (not d["expiry"] or d["expiry"] >= str(today)),
            "A current document is required.",
        )
        if cmd == "verify":
            require(admin and d["mode"] == "submit" and r["owner_id"] is None, "HR review required.", 403)
            r["owner_id"] = e
            update(db, r, state="done" if f["choice"] == "accept" else "open", decision=f["choice"])
        else:
            require(self and d["mode"] == "issue", "Employee acknowledgement required.", 403)
            update(db, r, state="done", acknowledged=version)
            db.execute(
                "UPDATE life_item SET state='done', revision=revision+1 WHERE kind='task' AND data->>'link'=%s AND state='open'",
                (r["id"],),
            )
    if self_visible(d):
        management.notify(db, e, "Your document status changed.")
    return e, {"version": version + int(cmd == "publish")}


def self_visible(data):
    return data["audience"] == "staff"


def equipment(db, actor, cmd, f, today, oid, hr):
    if cmd in ("register", "issue", "repair"):
        require(hr, "HR required.", 403)
        tag = f["code"]
        if cmd == "register":
            require(
                not db.execute("SELECT 1 FROM life_item WHERE kind='asset' AND id=%s", (tag,)).fetchone(),
                "Tag already registered.",
            )
            put(db, "asset", tag, label=f["label"], condition=f["condition"])
            update(db, item(db, "asset", tag), state="available" if f["condition"] == "good" else "repair")
            return None
        asset = item(db, "asset", tag)
        if cmd == "repair":
            require(asset["state"] == "repair")
            update(db, asset, state="available", condition="good")
            return None
        e = f["employee"]
        require(actor != e, "Another HR administrator must issue this.", 403)
        require_active(db, e)
        require(
            asset["state"] == "available" and f["due"] >= str(today), "Check availability and return date."
        )
        update(db, asset, state="issued")
        put(db, "custody", oid, e, e, f["due"], tag=tag, label=asset["data"]["label"], issued=str(today))
        management.notify(db, e, "Please acknowledge equipment.")
        return e
    r = item(db, "custody", f["id"])
    e = r["subject"]
    d = r["data"]
    require(actor == e or hr, "Record unavailable.", 404)
    require(r["state"] == "open")
    if cmd in ("receive", "dispute", "return"):
        require(actor == e, "Holder only.", 403)
        require(not d.get("requested") and not d.get("loss"))
        if cmd == "receive":
            require(not d.get("received"))
            update(db, r, received=True, disputed=False)
            db.execute(
                """UPDATE life_item SET state='done',revision=revision+1 WHERE kind='task' AND subject=%s
                AND data->>'step'='equipment' AND state='open'""",
                (e,),
            )
        elif cmd == "return":
            update(db, r, requested=True)
        else:
            update(db, r, disputed=True)
        for h in db.execute("SELECT employee_id FROM staff_account WHERE is_hr AND employee_id<>%s", (e,)):
            management.notify(db, h["employee_id"], "Equipment status changed.")
    else:
        require(hr and actor != e, "Independent HR required.", 403)
        a = item(db, "asset", d["tag"])
        require(a["state"] == "issued")
        if cmd == "writeoff":
            require(not d.get("loss") or not access.eligible(db, d["loss"]))
            require_active(db, actor)
            update(db, r, loss=actor)
        else:
            if cmd == "authorize_loss":
                require(d.get("loss") and actor != d["loss"], "A different HR administrator must approve.")
                for h in (d["loss"], actor):
                    require_active(db, h)
                    require(life.person(db, h)["is_hr"])
                update(db, a, state="retired")
                update(db, r, state="lost", closed=str(today))
            else:
                update(
                    db,
                    a,
                    state="repair" if f["condition"] == "damaged" else "available",
                    condition=f["condition"],
                )
                update(db, r, state="returned", closed=str(today), condition=f["condition"])
            management.notify(db, e, "Equipment clearance recorded.")
    return e, {"tag": d["tag"]}


def probation(db, actor, cmd, f, today, oid, hr):
    if cmd == "enroll":
        e = f["employee"]
        require(hr and actor != e, "Independent HR required.", 403)
        require_active(db, e)
        p = life.person(db, e)
        require(
            "probation" not in p["profile"]
            and not life.open_case(db, e, "probation")
            and f["probation"] >= 1
        )
        start = date.fromisoformat(f["start"])
        require(start <= today)
        db.execute(
            """UPDATE life_person SET start_day=%s,profile=profile||jsonb_build_object('probation',%s::int),revision=revision+1
        WHERE employee_id=%s""",
            (start, f["probation"], e),
        )
        put(db, "probation", oid, e, p["manager"], start + timedelta(days=f["probation"] - 1), cycle=1)
        return e
    r = item(db, "probation", f["id"])
    e = r["subject"]
    d = r["data"]
    require(actor != e and (hr or actor == r["owner_id"]), "Record unavailable.", 404)
    require_active(db, e)
    require_active(db, actor)
    require(r["state"] == "open")
    if cmd == "reviewer":
        require(hr and f["owner"] != e, "Independent HR required.", 403)
        require_active(db, f["owner"])
        require(life.person(db, f["owner"])["is_hr"] or life.person(db, e)["manager"] == f["owner"])
        r["owner_id"] = f["owner"]
        update(db, r, advice=None, recommender=None)
        management.notify(db, r["owner_id"], "A review is ready.")
    elif cmd == "recommend":
        require(actor == r["owner_id"], "Assigned reviewer only.", 403)
        require(not d.get("advice"))
        update(db, r, advice=f["advice"], recommender=actor)
        for h in db.execute(
            "SELECT employee_id FROM staff_account WHERE is_hr AND employee_id<>ALL(%s)", ([actor, e],)
        ):
            management.notify(db, h["employee_id"], "A recommendation is ready.")
    else:
        require(hr and actor != r["owner_id"], "Independent HR required.", 403)
        require(d.get("advice") and d["recommender"] == r["owner_id"])
        require_active(db, r["owner_id"])
        outcome = f["outcome"]
        require(
            (1 <= f["extension"] <= 90 if outcome == "extend" else f["extension"] == 0),
            "Check extension length.",
            422,
        )
        if outcome == "revise":
            update(db, r, advice=None, recommender=None)
            management.notify(db, r["owner_id"], "Please revise your recommendation.")
        else:
            update(db, r, state="done", outcome=outcome)
            if outcome == "extend":
                put(
                    db,
                    "probation",
                    oid,
                    e,
                    r["owner_id"],
                    max(today, r["due"]) + timedelta(days=f["extension"]),
                    cycle=d["cycle"] + 1,
                )
            management.notify(db, e, "Your probation review is complete.")
    return e, {"cycle": d["cycle"], "due": str(r["due"])}


def change(db, actor, cmd, f, today, oid, hr):
    fn = (
        document
        if cmd in ("requirement", "publish", "acknowledge", "verify", "purge")
        else probation
        if cmd in ("enroll", "reviewer", "recommend", "decide")
        else equipment
    )
    return fn(db, actor, cmd, f, today, oid, hr)
