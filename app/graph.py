import re
from datetime import datetime
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict

from app.leave import resolve_leave
from app.guards import normalize, redact
from app.catalog import Catalog
from app.policy import resolve_policy

Status = Literal["answered", "clarify", "blocked", "out_of_scope",
                 "insufficient_evidence", "unavailable"]
MESSAGES = {
    "clarify": "Please clarify your question and use one employee reference.",
    "blocked": "I can’t help with that request.",
    "out_of_scope": "I can only help with HR or IT questions.",
    "insufficient_evidence": "The available policies don’t answer that. Please contact HR for benefits or IT for technical help.",
    "unavailable": "This service is unavailable. Please try again later.",
}


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["policy", "leave", "refusal", "clarification"]


class Answer(BaseModel):
    status: Status
    text: str
    sources: list[dict[str, str]]


class State(TypedDict, total=False):
    question: str
    actor: str
    target: str | None
    text: str
    status: Status
    answer: Answer
    ticket_topic: str
    reason: str
    excerpt: str
    sources: list[dict[str, str]]


def safe_field(key, value):
    if key == "updated_at":
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.utcoffset() is not None:
                return stamp.isoformat()
        except ValueError:
            pass
    return redact(value)


def release(status: Status, text: str = "", sources=(), reason=None) -> Answer:
    if (status, reason) == ("unavailable", "missing"):
        return Answer(status=status, text="No current leave record is available. Please contact HR.", sources=[])
    if (status, reason) == ("clarify", "period"):
        return Answer(status=status, text="I can only check your balance for the current year.", sources=[])
    if status != "answered":
        return Answer(status=status, text=MESSAGES[status], sources=[])
    safe_sources = [{k: safe_field(k, v) for k, v in source.items()} for source in sources]
    for source in safe_sources:
        if "link" in source and not re.fullmatch(
                r"/policies/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+#[a-zA-Z0-9_-]+", source["link"]):
            del source["link"]
    return Answer(status=status, text=redact(text), sources=safe_sources)


def build_graph(providers, connection=None, lookup=None):
    catalog = Catalog()

    def route(state):
        try:
            result = Route.model_validate(providers.route(state["text"]))
            if result.intent == "leave" and lookup is not None:
                return resolve_leave(state, lookup)
            if result.intent == "policy":
                return resolve_policy(state["text"], providers, catalog, connection)
        except Exception:
            # Do not echo provider payloads or exception details.
            return {"status": "unavailable"}
        statuses = {"refusal": "out_of_scope", "clarification": "clarify"}
        return {"status": statuses.get(result.intent, "unavailable")}

    graph = StateGraph(State)
    graph.add_node("normalize", lambda s: normalize(s["question"], s["actor"]))
    graph.add_node("route", route)
    graph.add_node("release", lambda s: {"answer": release(
        s["status"], s.get("excerpt", ""), s.get("sources", []), s.get("reason"))})
    graph.add_edge(START, "normalize")
    graph.add_conditional_edges("normalize", lambda s: "release" if "status" in s else "route")
    graph.add_edge("route", "release")
    graph.add_edge("release", END)
    return graph.compile()
