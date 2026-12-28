"""In-memory, single-session practice workspace. No staff or ticket database access."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from typing import Literal
from dataclasses import dataclass, field

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

Role = Literal["employee", "manager", "hr"]
PEOPLE = {
    "employee": ("Mira Shah", "Product designer", 12),
    "manager": ("Jon Bell", "Design lead", 16),
    "hr": ("Ava Roy", "People operations", 18),
}


class Select(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["view", "switch", "submit", "approve", "decline", "withdraw", "open", "start", "resolve"]
    role: Role
    revision: int = 0
    id: str = ""
    starts: str = ""
    ends: str = ""


def today():
    return datetime.now(timezone.utc).date()


def next_workday(day):
    return day + timedelta(days=7-day.weekday()) if day.weekday() > 4 else day


def seed():
    last = today() - timedelta(days=9)
    return [dict(id="example", name="Leo Kim", starts=str(last), ends=str(last + timedelta(days=2)),
                 state="approved", days=sum((last + timedelta(days=i)).weekday() < 5 for i in range(3)))]


@dataclass
class Tour:
    role: Role
    revision: int = 0
    requests: list = field(default_factory=seed)
    issues: list = field(default_factory=lambda: [
        dict(id="CASE-100", name="Mira Shah", title="Replace office badge", state="resolved")])
    updated: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self):
        # Direct entry gives each reviewer one actionable example.
        if self.role in ("manager", "hr"):
            day = str(next_workday(today() + timedelta(days=1)))
            self.requests.append(dict(id=str(uuid4()), name=PEOPLE["employee"][0], starts=day, ends=day,
                                      state="pending" if self.role == "manager" else "approved", days=1))
        if self.role == "hr":
            self.open_issue()

    def open_issue(self):
        self.issues.append(dict(id=f"CASE-{100+len(self.issues)}", name=PEOPLE["employee"][0],
                                title="Review a second monitor request", state="open"))

    def view(self):
        name, job, balance = PEOPLE[self.role]
        own = [r for r in self.requests if r["name"] == name]
        active = [r for r in own if r["state"] in ("pending", "approved")]
        remaining = balance - sum(r["days"] for r in active if r["state"] == "approved")
        reserved = sum(r["days"] for r in active if r["state"] == "pending")
        start = next_workday(today() + timedelta(days=1))
        while any(r["starts"] <= str(start) <= r["ends"] for r in active):
            start = next_workday(start + timedelta(days=1))
        return dict(revision=self.revision, role=self.role, name=name, job=job, today=str(today()),
                    remaining=remaining, reserved=reserved, suggested=str(start), updated=self.updated,
                    requests=self.requests if self.role == "manager" else own,
                    issues=[i for i in self.issues if self.role == "hr" or i["name"] == name],
                    submitted=len(self.requests) > 1, waiting=any(r["state"] == "pending" for r in self.requests),
                    approved=any(r["state"] == "approved" for r in self.requests[1:]),
                    opened=len(self.issues) > 1, resolved=any(i["state"] == "resolved" for i in self.issues[1:]))

    def apply(self, body):
        action = body.action
        if action == "view":
            return self.view()
        if body.revision != self.revision:
            raise HTTPException(409, "The workspace changed. Refresh before continuing.")
        if action == "switch":
            self.role = body.role
        elif body.role != self.role:
            raise HTTPException(409, "Refresh the active role.")
        elif action == "submit" and self.role == "employee":
            from app.conversation import validate_plan
            days = validate_plan(self.view(), body.starts, body.ends, practice=True)
            self.requests.append(dict(id=str(uuid4()), name=PEOPLE[self.role][0], starts=body.starts,
                                      ends=body.ends, state="pending", days=days))
        elif (action in ("approve", "decline") and self.role == "manager") or (
                action == "withdraw" and self.role == "employee"):
            row = next((r for r in self.requests if r["id"] == body.id and r["state"] == "pending"), None)
            if not row:
                raise HTTPException(409, "Request already decided or unavailable.")
            row["state"] = {"approve": "approved", "decline": "declined", "withdraw": "withdrawn"}[action]
        elif action == "open" and self.role == "employee":
            if any(i["state"] != "resolved" for i in self.issues):
                raise HTTPException(409, "Your equipment ticket is already open.")
            self.open_issue()
        elif action in ("start", "resolve") and self.role == "hr":
            old, new = ("open", "working") if action == "start" else ("working", "resolved")
            row = next((i for i in self.issues if i["id"] == body.id and i["state"] == old), None)
            if not row:
                raise HTTPException(409, "Check the latest ticket status.")
            row["state"] = new
        else:
            raise HTTPException(403, "Choose the corresponding practice role.")
        self.revision += 1
        self.updated = datetime.now(timezone.utc).isoformat()
        return self.view()
