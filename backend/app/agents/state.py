"""Shared LangGraph state for one maintenance case. Every agent reads it and adds to it."""
import operator
import time
from typing import Annotated, Any, TypedDict


class CaseState(TypedDict, total=False):
    case_id: str
    level: str                      # WARNING or ACTION from the detection cascade
    trigger: dict                   # reading, findings and ML drivers that opened the case
    baseline_mu: dict
    trip: bool

    fault_id: str
    title: str
    hypotheses: list
    evidence: list
    explanation: str

    actions_tried: list             # [{action, command, before, ok, verify}]
    pending_action: dict
    verify: dict
    route: str

    plan: dict
    parts: dict
    approval: dict
    decisions: dict
    technician: dict                # {attempts: [...], booked: {...}}
    repair: dict
    outcome: str
    status: str
    steps: Annotated[list, operator.add]


def step(node, agent, title, detail="", kind="info", data: Any = None):
    """One entry in the case timeline shown on the dashboard."""
    return {"node": node, "agent": agent, "title": title, "detail": detail, "kind": kind,
            "data": data, "t": time.time()}
