"""Private staged scans, with no public storage path."""

import hashlib
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, Response

from app import access, workflow
from app import lifecycle as life
from app.ledger import require
from app.scan import LIMIT as LIMIT


def allowed(db, session, ident, upload=False):
    access.verify(db, session.actor, session.epoch)
    r = life.item(db, "document", str(ident))
    self = r["subject"] == session.actor
    admin = not self and life.person(db, session.actor)["is_hr"]
    require(admin or (self and r["data"]["audience"] == "staff"), "Record unavailable.", 404)
    if upload:
        require(
            r["state"] != "retired"
            and ((admin and r["data"]["mode"] == "issue") or (self and r["data"]["mode"] == "submit")),
            "Not assigned.",
            403,
        )
        life.require_active(db, r["subject"])
    return r


def check_stage(session, ident):
    with workflow.connect() as db:
        access.lock(db)
        return allowed(db, session, ident, True)["revision"]


def stage(session, ident, revision, raw, check):
    try:
        clean = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("scan.py"))],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=7,
            check=True,
            env={},
        ).stdout
    except (subprocess.SubprocessError, OSError):
        raise HTTPException(422, "Choose a single valid PNG within the size limits.") from None
    handle = uuid4()
    digest = hashlib.sha256(clean).hexdigest()
    with workflow.connect() as db:
        access.lock(db, True)
        require(allowed(db, session, ident, True)["revision"] == revision)
        db.execute(
            "DELETE FROM life_blob WHERE expires<=clock_timestamp() OR (actor=%s AND requirement=%s AND version IS NULL)",
            (session.actor, str(ident)),
        )
        require(
            db.execute("SELECT coalesce(sum(octet_length(content)),0) n FROM life_blob").fetchone()["n"]
            + len(clean)
            <= 512 * 1024 * 1024,
            "Storage limit reached.",
            413,
        )
        db.execute(
            """INSERT INTO life_blob(handle,actor,epoch,requirement,staged_revision,expires,digest,content)
            VALUES(%s,%s,%s,%s,%s,clock_timestamp()+interval '15 minutes',%s,%s)""",
            (handle, session.actor, session.epoch, str(ident), revision, digest, clean),
        )
        check()
        access.verify(db, session.actor, session.epoch)
    return dict(handle=str(handle), digest=digest)


def download(session, ident, version, check):
    with workflow.connect() as db:
        access.lock(db)
        row = allowed(db, session, ident)
        require(row["data"]["version"] == version and row["state"] != "retired", "Record unavailable.", 404)
        blob = db.execute(
            "SELECT content FROM life_blob WHERE requirement=%s AND version=%s", (str(ident), version)
        ).fetchone()
        require(blob, "Record unavailable.", 404)
        db.execute(
            "INSERT INTO life_event(actor,subject,action,details) VALUES(%s,%s,'download',jsonb_build_object('version',%s::int,'document',%s::text))",
            (session.actor, row["subject"], version, str(ident)),
        )
        check()
        access.verify(db, session.actor, session.epoch)
        return Response(
            blob["content"],
            media_type="image/png",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'attachment; filename="staff-document.png"',
                "X-Content-Type-Options": "nosniff",
            },
        )
