"""Session-bound ticket offers. Never pass graph text or board errors to the client."""
import hashlib
import os
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from uuid import uuid4

import httpx
import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row

from app import access
from app.guards import redact
from app.monday import configured

TEMPLATES = {
    "monitor": "HR review requested for second home-office monitor reimbursement",
    "mfa-recovery": "MFA reset steps did not resolve the issue",
    "vpn-access": "VPN connection steps did not resolve the issue",
    "annual-leave": "HR clarification requested on annual leave entitlement",
}
MOCK = "Local mock helpdesk"
ALPHABET = str.maketrans("0123456789abcdef", "abcdfghijklmnopq")


def opaque():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass
class Session:
    actor: str
    expiry: float
    lock: Lock = field(default_factory=Lock)
    offers: dict = field(default_factory=dict)
    tab: str = ""
    context: dict = field(default_factory=dict)
    turn: int = 0
    tour: object | None = None
    epoch: int | None = None

    def __getitem__(self, index):
        return (self.actor, self.expiry)[index]


@dataclass
class Offer:
    topic: str
    destination: str
    expires: float
    repeat: tuple | None = None


def issue(session, topic, response):
    if topic not in TEMPLATES or not os.getenv("TICKET_DB_PASSWORD"):
        return
    board = configured()
    now = monotonic()
    offers = session.offers
    for key, offer in list(offers.items()):
        if offer.expires <= now:
            offers.pop(key, None)
    if len(offers) >= 32:
        response.headers["X-Ticket-Offer-Limit"] = "1"
        return
    handle = opaque()
    offers[handle] = Offer(topic, board.destination if board else MOCK, min(session.expiry, now + 600))
    response.headers["X-Ticket-Offer"] = handle


def connect():
    return psycopg.connect(host="db", dbname="helpdesk", user="ticket_writer",
                           password=os.environ["TICKET_DB_PASSWORD"], connect_timeout=3,
                           options="-c lock_timeout=2000 -c statement_timeout=4000", row_factory=dict_row)


def destination_key(destination):
    # Mirrors db/003_ticket.sql. A host rename must not release a board claim.
    return destination if destination == MOCK else destination.split("/", 2)[2]


@contextmanager
def locked(key):
    with connect() as db:
        if os.getenv("WORKFLOW_DB_PASSWORD"): access.lock(db)
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("|".join(key),))
        yield db


def require(condition):
    if not condition:
        raise HTTPException(409, "Ticket action unavailable. Check status or request a new preview.")


def title(topic):
    ref = secrets.token_hex(16).translate(ALPHABET)
    text = f"{redact(TEMPLATES[topic])} [Ref R{ref}]"
    require(0 < len(text) <= 255 and redact(text) == text)
    return text


def mock_reference(reviewed_title):
    # The correlation reference is already public and unique across reviewed titles.
    return "MOCK-" + reviewed_title.rsplit("[Ref ", 1)[1].rstrip("]")


def result(row, board, preview=False):
    out = {"state": row["state"], "receipt": row["receipt"]}
    if preview and row["state"] == "pending":
        out.update(title=row["title"], destination=row["destination"])
    if row["state"] == "success":
        # Older receipts embedded the private operation UUID. Keep their rows intact.
        out["item"] = mock_reference(row["title"]) if row["destination"] == MOCK else row["item"]
        if row.get("progress"):
            out["progress"] = row["progress"]
        if (board and row["destination_key"] == destination_key(board.destination)
                and row["link"] == board.link(row["item"])):
            out["link"] = row["link"]
    return out


def status(actor, receipt):
    with connect() as db:
        row = db.execute("""SELECT t.*, m.progress, expires<=clock_timestamp() AS overdue
            FROM ticket_intent t LEFT JOIN mock_ticket m USING(operation)
            WHERE actor=%s AND receipt=%s""", (actor, receipt)).fetchone()
        require(row)
        if row["state"] == "pending" and row["overdue"]:
            row["state"] = "expired"
        return result(row, configured())


def preview(db, key, offer, handle, owner, repeat, remaining):
    require(not db.execute("""SELECT 1 FROM ticket_intent WHERE (actor,topic,destination_key)=(%s,%s,%s)
        AND state IN ('pending','unknown','sending')""", key).fetchone())
    latest = db.execute("""SELECT coalesce(max(generation),0) AS n FROM ticket_intent
        WHERE (actor,topic,destination_key)=(%s,%s,%s) AND state='success'""", key).fetchone()["n"]
    if latest and (not repeat or offer.repeat != (latest, repeat)):
        offer.repeat = (latest, opaque())
        return {"state": "prior", "repeat": offer.repeat[1]}
    for _ in range(3):
        reviewed = title(offer.topic)
        lifetime = min(300, remaining())
        require(lifetime > 0)
        row = db.execute("""INSERT INTO ticket_intent
            (actor,topic,destination,offer,operation,owner_session,title,receipt,generation,state,expires)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',clock_timestamp()+%s*interval '1 second')
            ON CONFLICT (title) DO NOTHING RETURNING *""",
            (key[0], key[1], offer.destination, handle, uuid4(), owner, reviewed, opaque(), latest+1, lifetime)).fetchone()
        if row:
            return row
    raise HTTPException(503, "Could not reserve a ticket reference. Retry preview.")


def action(session, token, body, check_session):
    board = configured()
    with session.lock:
        check_session()
        if body.action == "status":
            return status(session.actor, body.receipt)
        offer = session.offers.get(body.offer)
        require(offer and offer.destination == (board.destination if board else MOCK))
        key = (session.actor, offer.topic, destination_key(offer.destination))
        handle, owner = digest(body.offer), digest(token)
        with locked(key) as db:
            if session.epoch is not None: access.verify(db,session.actor,session.epoch)
            # Lock before evaluating the wall clock, including on a preview replay.
            db.execute("""SELECT offer FROM ticket_intent WHERE (actor,topic,destination_key)=(%s,%s,%s)
                AND state='pending' FOR UPDATE""", key)
            db.execute("""UPDATE ticket_intent SET state='expired',changed=clock_timestamp()
                WHERE (actor,topic,destination_key)=(%s,%s,%s) AND state='pending'
                AND expires<=clock_timestamp()""", key)
            row = db.execute("""SELECT t.*,m.progress FROM ticket_intent t
                LEFT JOIN mock_ticket m USING(operation) WHERE offer=%s FOR UPDATE OF t""",
                             (handle,)).fetchone()
            check_session()
            require(offer.expires > monotonic())
            if row:
                require(row["owner_session"] == owner and key == row_key(row)
                        and row["destination"] == offer.destination)
            if body.action == "preview":
                if not row:
                    row = preview(db, key, offer, handle, owner, body.repeat,
                                  lambda: min(session.expiry, offer.expires) - monotonic())
                    if row["state"] == "prior":
                        return row
                return result(row, board, True)
            require(row and row["receipt"] == body.receipt)
            if row["state"] != "pending":
                return result(row, board)
            state = "cancelled" if body.action == "cancel" else ("sending" if board else "success")
            item = mock_reference(row["title"]) if state == "success" else None
            check_session()
            if session.epoch is not None: access.verify(db,session.actor,session.epoch)
            row = db.execute("""UPDATE ticket_intent SET state=%s,item=%s,changed=clock_timestamp()
                WHERE offer=%s AND state='pending' AND expires>clock_timestamp() RETURNING *""",
                (state, item, handle)).fetchone()
            require(row)
            if item:
                row["progress"] = db.execute("""INSERT INTO mock_ticket(operation,reference,title)
                    VALUES (%s,%s,%s) RETURNING progress""", (row["operation"], item, row["title"])).fetchone()["progress"]
            if state != "sending":
                return result(row, board)
    # Exit both the transaction and session lock before any external I/O.
    return dispatch(row, board,session.epoch) if session.epoch is not None else dispatch(row, board)


def row_key(row):
    return row["actor"], row["topic"], row["destination_key"]


def transition(row, state, *, reserve=False, item=None, link=None,epoch=None):
    with locked(row_key(row)) as db:
        if epoch is not None: access.verify(db,row["actor"],epoch)
        updated = db.execute("""UPDATE ticket_intent SET state=%s, changed=clock_timestamp(),
            dispatch_started=dispatch_started OR %s, item=coalesce(item,%s), link=coalesce(link,%s)
            WHERE operation=%s AND state=%s AND dispatch_started=%s AND item IS NOT DISTINCT FROM %s
            RETURNING *""", (state, reserve, item, link, row["operation"], row["state"],
                             row["dispatch_started"], row["item"])).fetchone()
        require(updated)
        return updated


def dispatch(row, board,epoch=None):
    try:
        board.check()
    except Exception:
        return result(transition(row, "rejected"), board)
    row = transition(row, "sending", reserve=True,epoch=epoch) if epoch is not None else transition(row, "sending", reserve=True)
    try:
        item = board.create(row)
        row = transition(row, "sending", item=item)
        link = board.verify(item, row["title"])
    except Exception:
        return result(transition(row, "unknown"), board)
    return result(transition(row, "success", link=link), board)


def reconcile(board):
    """Operator-only. Never mutate the board or retry a dispatch."""
    with connect() as db:
        rows = db.execute("""SELECT * FROM ticket_intent WHERE destination_key=%s AND
            (state='unknown' OR (state='sending' AND changed < clock_timestamp()-interval '2 minutes'))""",
            (destination_key(board.destination),)).fetchall()
    for row in rows:
        if not row["dispatch_started"]:
            transition(row, "rejected")
            yield "unsent"
            continue
        if row["state"] == "sending":
            row = transition(row, "unknown")
        board.check()
        try:
            matches = board.scan(row["title"])
            if not row["item"] or matches != [{"id": row["item"], "name": row["title"]}]:
                yield "operator review required"
                continue
            link = board.verify(row["item"], row["title"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            # A malformed item must not prevent independent receipts from recovering.
            yield "operator review required"
            continue
        transition(row, "success", link=link)
        yield "verified"


if __name__ == "__main__":
    try:
        for outcome in reconcile(configured()):
            print(outcome)
    except Exception:
        raise SystemExit("Reconciliation incomplete. Check configuration and intent status.") from None
