"""Closed, local, read-only routing for personal lifecycle questions."""

import re

from app import access, workflow
from app.graph import Answer, release

TOPICS = {
    "onboarding": "cases",
    "tasks": "tasks",
    "documents": "documents",
    "equipment": "assets",
    "probation": "cases",
}
WORDS = r"onboarding|on-boarding|tasks?|documents?|equipment|assets?|probation"
OWN = re.compile(
    rf"(?:(?:please )?(?:show|list|check|show me|what is|what's|what are|when is|when does|how is|how do i return|when do i return) )?(?:my|\[employee\](?:'s)?) ({WORDS})(?: status| date| due| end| end date| review| return| returns| return date| checklist)?[?.!]*"
)


def answer(session, state, text):
    if not getattr(session, "epoch", None):
        return
    follow = text.rstrip("?.!") in ("when is it due", "when is that due", "what is due", "what's due")
    topic = session.context.get("life") if follow else None
    if not topic:
        if not re.search(rf"\b(?:{WORDS})\b", text):
            return
        match = OWN.fullmatch(text)
        if not match:
            if re.search(
                r"\b(?:my|his|her|their|our|me|i|employee|[a-z]+['’]s|[a-z][ -]?\d)\b|\[employee\]|\d", text
            ):
                return dict(answer=release("clarify"))
            return
        topic = match[1].replace("-", "").rstrip("s")
        topic = {"asset": "equipment", "task": "tasks", "document": "documents"}.get(topic, topic)
    actor = session.actor
    with workflow.connect() as db:
        access.lock(db)
        access.verify(db, actor, session.epoch)
        if topic == "probation":
            row = db.execute(
                """SELECT state,due,data->>'outcome' outcome FROM life_item
                WHERE kind='probation' AND subject=%s AND state IN ('open','done')
                ORDER BY (state='open') DESC,due DESC,(data->>'cycle')::int DESC LIMIT 1""",
                (actor,),
            ).fetchone()
            result = (
                "No probation review is recorded."
                if not row
                else (
                    "Your probation was confirmed."
                    if row["outcome"] == "confirm"
                    else f"Your probation review is due {row['due']} UTC."
                )
            )
        else:
            kind = {
                "equipment": "custody",
                "onboarding": "onboard",
                "documents": "document",
                "tasks": "task",
            }[topic]
            row = db.execute(
                """SELECT count(*) n,min(due) due FROM life_item WHERE kind=%s AND state='open'
                AND CASE WHEN kind='task' THEN owner_id=%s ELSE subject=%s END
                AND (kind<>'document' OR data->>'audience'='staff')""",
                (kind, actor, actor),
            ).fetchone()
            result = f"You have {row['n']} open {topic} " + ("item." if row["n"] == 1 else "items.")
            if row["due"]:
                result += f" Next due {row['due']} UTC."
        return dict(
            answer=Answer(
                status="answered", text=result, sources=[dict(label="My workplace", page=TOPICS[topic])]
            ),
            context={"life": topic},
        )
