"""LangGraph wiring of the maintenance case.

START -> supervisor -> diagnosis -> [self-fixable?]
   yes -> self_fix -> verify (interrupt) -> [recovered / improved / no]
            recovered and no follow-up -> notify_fyi -> close
            recovered with follow-up    -> planner ...
            improved                    -> self_fix again or planner
            no effect                   -> rollback -> self_fix again or planner
   no  -> planner -> parts_search -> notifier -> owner_approval (interrupt) -> execute_decisions
            -> dispatch_technician -> await_technician (interrupt) -> [declined: dispatch again]
            -> await_repair (interrupt) -> close -> END
"""
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from . import nodes as n
from .state import CaseState


def build():
    g = StateGraph(CaseState)
    for name, fn in [("supervisor", n.supervisor), ("diagnosis", n.diagnosis), ("self_fix", n.self_fix),
                     ("verify", n.verify), ("rollback", n.rollback), ("planner", n.planner),
                     ("parts_search", n.parts_search), ("notifier", n.notifier), ("notify_fyi", n.notify_fyi),
                     ("owner_approval", n.owner_approval), ("execute_decisions", n.execute_decisions),
                     ("dispatch_technician", n.dispatch_technician), ("await_technician", n.await_technician),
                     ("await_repair", n.await_repair), ("close", n.close)]:
        g.add_node(name, fn)
    g.add_edge(START, "supervisor")
    g.add_edge("supervisor", "diagnosis")
    g.add_conditional_edges("diagnosis", n.route_after_diagnosis, {"self_fix": "self_fix", "planner": "planner"})
    g.add_conditional_edges("self_fix", n.route_after_self_fix, {"verify": "verify", "planner": "planner"})
    g.add_conditional_edges("verify", n.route_after_verify,
                            {"notify_fyi": "notify_fyi", "planner": "planner", "self_fix": "self_fix", "rollback": "rollback"})
    g.add_conditional_edges("rollback", n.route_after_rollback, {"self_fix": "self_fix", "planner": "planner"})
    g.add_edge("planner", "parts_search")
    g.add_edge("parts_search", "notifier")
    g.add_edge("notifier", "owner_approval")
    g.add_edge("owner_approval", "execute_decisions")
    g.add_conditional_edges("execute_decisions", n.route_after_execute,
                            {"dispatch_technician": "dispatch_technician", "close": "close"})
    g.add_conditional_edges("dispatch_technician", n.route_after_dispatch,
                            {"await_technician": "await_technician", "close": "close"})
    g.add_conditional_edges("await_technician", n.route_after_technician,
                            {"await_repair": "await_repair", "dispatch_technician": "dispatch_technician", "close": "close"})
    g.add_edge("await_repair", "close")
    g.add_edge("notify_fyi", "close")
    g.add_edge("close", END)
    return g.compile(checkpointer=InMemorySaver())


graph = build()


def topology():
    """Nodes and edges straight from the compiled graph, for the dashboard."""
    dg = graph.get_graph()
    return {"nodes": [k for k in dg.nodes if not k.startswith("__")] ,
            "edges": [{"source": e.source, "target": e.target, "conditional": e.conditional} for e in dg.edges]}
