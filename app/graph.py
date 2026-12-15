import re
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict

from app.guards import normalize, redact

Status = Literal["answered", "clarify", "blocked", "out_of_scope",
                 "insufficient_evidence", "unavailable"]
MESSAGES = {
    "clarify": "Please clarify your question and use one employee reference.",
    "blocked": "I can’t help with that request.",
    "out_of_scope": "I can only help with HR or IT questions.",
    "insufficient_evidence": "I couldn’t verify that. Please contact HR or IT.",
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


def release(status: Status, text: str = "", sources=()) -> Answer:
    if status != "answered":
        return Answer(status=status, text=MESSAGES[status], sources=[])
    safe_sources = [{k: redact(v) for k, v in source.items()} for source in sources]
    for source in safe_sources:
        if "link" in source and not re.fullmatch(r"/policies/[a-zA-Z0-9_/-]+#[a-zA-Z0-9_-]+", source["link"]):
            del source["link"]
    return Answer(status=status, text=redact(text), sources=safe_sources)


def build_graph(providers):
    def route(state):
        try:
            result = Route.model_validate(providers.route(state["text"]))
        except Exception:
            # Do not echo provider payloads or exception details.
            return {"status": "unavailable"}
        # Data branches remain disconnected during foundation.
        statuses = {"refusal": "out_of_scope", "clarification": "clarify"}
        return {"status": statuses.get(result.intent, "unavailable")}

    graph = StateGraph(State)
    graph.add_node("normalize", lambda s: normalize(s["question"], s["actor"]))
    graph.add_node("route", route)
    graph.add_node("release", lambda s: {"answer": release(s["status"])})
    graph.add_edge(START, "normalize")
    graph.add_conditional_edges("normalize", lambda s: "release" if "status" in s else "route")
    graph.add_edge("route", "release")
    graph.add_edge("release", END)
    return graph.compile()
