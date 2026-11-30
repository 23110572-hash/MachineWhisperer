"""The agents. Each LangGraph node is one agent with one job.

Rules that keep the owner in control:
* Only actions in SELF_FIX_ALLOWED, each with fixed bounds from the knowledge base, reach the machine.
* The LLM writes explanations and plans. It never chooses an actuator command.
* Stopping the machine, ordering a part and booking a technician wait for the owner's approval.
* Every external wait (checking a fix, the owner's answer, the technician's reply, the repair) is a
  LangGraph interrupt, so the case pauses and resumes exactly where it stopped.
"""
import datetime as dt

from langgraph.types import interrupt

from .. import knowledge as kb
from .. import llm, notify, parts, technicians
from ..config import local_now, settings
from ..edge.sanitize import num
from ..live import latest
from ..pipeline import lstm_rul
from ..sensors import source as machine
from .state import step


def _utc_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _fault(state):
    return kb.FAULTS[state.get("fault_id") or "unknown"]


def _now_reading(state):
    return latest.get("reading") or state["trigger"]["reading"]


# ------------------------------------------------------------------ supervisor
def supervisor(state):
    t = state["trigger"]
    names = ", ".join(f"{f['title']} {f['value']}{(' ' + f['unit']) if f['unit'] else ''}"
                      for f in t.get("findings", [])[:4]) or "pattern change found by the ML models"
    return {"status": "diagnosing", "actions_tried": [], "technician": {"attempts": []},
            "trip": t["reading"].get("mode") == "TRIPPED",
            "steps": [step("supervisor", "Supervisor agent", f"Case opened at {state['level']} level",
                           f"Trigger: {names}.", "trigger")]}


# ------------------------------------------------------------------ diagnosis
def diagnosis(state):
    t = state["trigger"]
    ranked = kb.diagnose(t["reading"], t, state.get("baseline_mu"))
    top = ranked[0] if ranked else {"fault_id": "unknown", "score": 0.3, "evidence": ["No clear pattern."]}
    fault = kb.FAULTS[top["fault_id"]]
    explanation = fault["explain"]
    text = llm.complete([
        {"role": "system", "content": "You explain compressor faults to a small factory owner with little technical "
                                      "training. Use 2 or 3 short sentences in simple English. Mention the measured "
                                      "numbers given. Do not invent numbers or causes."},
        {"role": "user", "content": f"Fault: {fault['title']}. Background: {fault['explain']} "
                                    f"Evidence: {' '.join(top['evidence'])}"}], max_tokens=220)
    if text:
        explanation = text
    others = ", ".join(f"{kb.FAULTS[h['fault_id']]['title']} ({h['score']:.0%})" for h in ranked[1:3])
    return {"fault_id": top["fault_id"], "title": fault["title"], "hypotheses": ranked,
            "evidence": top["evidence"], "explanation": explanation, "status": "diagnosed",
            "steps": [step("diagnosis", "Diagnosis agent", f"Likely fault: {fault['title']} ({top['score']:.0%})",
                           " ".join(top["evidence"]) + (f" Also considered: {others}." if others else ""), "diagnosis",
                           {"hypotheses": ranked})]}


def _next_action(state):
    if state.get("trip"):
        return None
    acts = (_now_reading(state).get("actuators") or {})
    tried = {a["action"] for a in state.get("actions_tried", [])}
    for name in _fault(state).get("self_fix", []):
        a = kb.ACTIONS[name]
        if name in settings.self_fix_allowed and name not in tried and a["applies"](acts, state["fault_id"]):
            return name
    return None


def route_after_diagnosis(state):
    return "self_fix" if _next_action(state) else "planner"


# ------------------------------------------------------------------ self-fix
def self_fix(state):
    name = _next_action(state)
    if not name:
        return {"route": "planner", "steps": [step("self_fix", "Self-fix agent", "No allowed action left", "", "warning")]}
    r = _now_reading(state)
    acts = dict(r.get("actuators") or {})
    cmd = kb.ACTIONS[name]["command"](acts, state["fault_id"])
    ok, body = machine.actuate(cmd, source="agent")
    key = (_fault(state).get("verify") or ("vibration_mm_s", "<", 0))[0]
    entry = {"action": name, "label": kb.ACTIONS[name]["label"], "command": cmd, "before": acts, "ok": ok,
             "value_before": round(kb.verify_value(r, key), 2), "verify_key": key, "applied_at": _utc_iso()}
    tried = state.get("actions_tried", []) + [entry]
    detail = (f"Command sent to the machine: {cmd}." if ok else
              f"The machine did not accept the command: {body.get('error') or body.get('rejected') or body}.")
    return {"actions_tried": tried, "status": "verifying" if ok else "self_fix_failed",
            "route": "verify" if ok else "planner",
            "steps": [step("self_fix", "Self-fix agent", kb.ACTIONS[name]["label"], detail,
                           "action" if ok else "error", {"command": cmd})]}


def route_after_self_fix(state):
    return state.get("route", "planner")


def verify(state):
    last = state["actions_tried"][-1]
    obs = interrupt({"type": "verify", "action": last["label"], "verify_key": last["verify_key"],
                     "value_before": last["value_before"], "seconds": settings.verify_seconds})
    tried = state["actions_tried"][:-1] + [{**last, "verify": obs}]
    if obs.get("recovered"):
        title, kind = "Fix worked: the machine is back in its normal range", "success"
    elif obs.get("improved"):
        title, kind = "Fix helped but the machine is not fully back to normal", "warning"
    else:
        title, kind = "Fix did not help", "error"
    return {"actions_tried": tried, "verify": obs,
            "steps": [step("verify", "Self-fix agent", title, obs.get("text", ""), kind, obs)]}


def route_after_verify(state):
    obs = state.get("verify") or {}
    if obs.get("recovered"):
        return "planner" if _fault(state).get("followup_after_fix") else "notify_fyi"
    if obs.get("improved"):
        return "self_fix" if _next_action(state) else "planner"
    return "rollback"


def rollback(state):
    last = state["actions_tried"][-1]
    cmd = kb.rollback_command(last["action"], last["before"])
    ok, _ = machine.actuate(cmd, source="agent")
    return {"steps": [step("rollback", "Self-fix agent", "Action undone because it did not help",
                           f"Restored {cmd}." if ok else "Could not restore the previous setting.",
                           "warning" if ok else "error")]}


def route_after_rollback(state):
    return "self_fix" if _next_action(state) else "planner"


# ------------------------------------------------------------------ planner
def _idle_window():
    now = local_now()
    try:
        start, end = (int(x) for x in settings.work_hours.split("-"))
    except ValueError:
        start, end = 9, 19
    if not start <= now.hour < end:
        return "now, the factory is outside working hours"
    return f"today after the shift ends at {end:02d}:00"


def planner(state):
    fault = _fault(state)
    recovered = (state.get("verify") or {}).get("recovered")
    window = _idle_window()
    if state.get("trip"):
        advice, urgency = ("The machine has already stopped on its own safety trip. Do not reset it until "
                           "the cause is checked."), "stopped"
    elif recovered:
        advice, urgency = f"No stop needed now. {fault.get('followup', '')} Suggested time: {window}.", "planned"
    elif state["level"] == "ACTION":
        advice, urgency = "Stop the machine as soon as the current job allows, within the next hour.", "urgent"
    else:
        advice, urgency = f"Keep running and repair at the next idle window: {window}.", "planned"
    steps_list = list(fault["steps"])
    better = llm.complete_json([
        {"role": "system", "content": "You write repair plans for a compressor technician in a small Indian factory. "
                                      "Return JSON {\"steps\": [short strings]} with at most 6 steps. Keep safety "
                                      "steps (isolate power, release pressure) first. Do not invent parts."},
        {"role": "user", "content": f"Fault: {fault['title']}. Evidence: {' '.join(state.get('evidence', []))} "
                                    f"Standard steps: {steps_list}"}])
    if better and isinstance(better.get("steps"), list) and better["steps"]:
        steps_list = [str(s) for s in better["steps"]][:6]
    stop_needed = urgency == "urgent"
    plan = {"steps": steps_list, "advice": advice, "urgency": urgency, "idle_window": window,
            "skill": fault["skill"], "repair_hours": fault["repair_hours"], "stop_recommended": stop_needed}
    return {"plan": plan, "status": "planned",
            "steps": [step("planner", "Planner agent", "Repair plan ready", advice, "plan", plan)]}


# ------------------------------------------------------------------ parts
def parts_search(state):
    part = _fault(state).get("part")
    res = parts.search(part)
    if not part:
        title = "No spare part needed"
    elif not res["quotes"]:
        title = f"{part['name']}: no seller listing ({res['source']})"
    else:
        best = next((q for q in res["quotes"] if q.get("price_inr")), None)
        title = (f"{part['name']}: {len(res['quotes'])} sellers found, from ₹{best['price_inr']:,}" if best
                 else f"{part['name']}: {len(res['quotes'])} sellers found")
    return {"parts": {"part": part, **res},
            "steps": [step("parts", "Parts agent", title, res.get("note", ""), "parts", res)]}


# ------------------------------------------------------------------ notifier
def _messages(state, fyi=False):
    fault, plan, r = _fault(state), state.get("plan") or {}, _now_reading(state)
    reading = (f"Vibration {num(r, 'vibration_mm_s'):.2f} mm/s, pressure {num(r, 'pressure_bar'):.2f} bar, "
               f"voltage {num(r, 'voltage_avg'):.0f} V, speed {num(r, 'rpm'):.0f} rpm")
    fixes = [f"- {a['label']}: {'worked' if (a.get('verify') or {}).get('recovered') else 'helped' if (a.get('verify') or {}).get('improved') else 'did not help'}"
             for a in state.get("actions_tried", [])]
    pinfo = state.get("parts") or {}
    part_line = ""
    if pinfo.get("part"):
        part_line = f"Spare part: {pinfo['part']['name']}."
        for q in (pinfo.get("quotes") or [])[:3]:
            price = f" ₹{q['price_inr']:,}" if q.get("price_inr") else ""
            part_line += f"\n- {q['seller']}{price}: {q['url']}"
    head = f"{settings.machine_name} ({settings.machine_id}): {state['title']}"
    if fyi:
        subject = f"[Fixed automatically] {head}"
        body = (f"{state['explanation']}\n\nWhat the system did:\n" + "\n".join(fixes) +
                f"\n\nReadings now: {reading}.\nNo action is needed from you. Case {state['case_id']}.")
        sms = f"{settings.machine_id}: {state['title']}. Fixed automatically ({fixes[-1][2:] if fixes else ''}). No action needed."
    else:
        subject = f"[{state['level']}] {head}"
        body = (f"Problem: {state['explanation']}\n\nEvidence: {' '.join(state.get('evidence', []))}\n"
                f"Readings now: {reading}.\n\n" + ("What the system already tried:\n" + "\n".join(fixes) + "\n\n" if fixes else "") +
                f"Recommendation: {plan.get('advice', '')}\n\nRepair steps:\n" +
                "\n".join(f"{i + 1}. {s}" for i, s in enumerate(plan.get("steps", []))) +
                f"\n\n{part_line}\nNeeded: {plan.get('skill', 'technician')}, about {plan.get('repair_hours', 1)} h of work.\n\n"
                f"Open the MachineWhisperer app to approve the stop, the part order and the technician booking. "
                f"Case {state['case_id']}.")
        sms = (f"{settings.machine_id} {state['level']}: {state['title']}. {plan.get('advice', '')} "
               f"Approve in the MachineWhisperer app. Case {state['case_id']}.")
    return subject, body, llm.translate(sms, settings.owner_language)


def notifier(state):
    subject, body, sms = _messages(state)
    ids = notify.queue(state["case_id"], subject, body, sms)
    return {"status": "notified",
            "steps": [step("notifier", "Notifier agent", notify.summary("Alert"),
                           sms, "notify", {"outbox_ids": ids, "subject": subject})]}


def notify_fyi(state):
    subject, body, sms = _messages(state, fyi=True)
    ids = notify.queue(state["case_id"], subject, body, sms)
    return {"status": "notified",
            "steps": [step("notify_fyi", "Notifier agent", notify.summary("Fix report"),
                           sms, "notify", {"outbox_ids": ids})]}


# ------------------------------------------------------------------ owner approval (human in the loop)
def _approval_items(state):
    plan, r = state.get("plan") or {}, _now_reading(state)
    running = r.get("mode") in ("LOADED", "UNLOADED", "STARTING")
    items = []
    if plan.get("stop_recommended") and running:
        items.append({"id": "stop_machine", "label": "Stop the compressor now", "recommended": True,
                      "detail": plan.get("advice", "")})
    quotes = (state.get("parts") or {}).get("quotes") or []
    if quotes:
        q = quotes[0]
        price = f" at ₹{q['price_inr']:,}" if q.get("price_inr") else ""
        items.append({"id": "order_part", "label": f"Buy {state['parts']['part']['name']}", "recommended": True,
                      "detail": f"From {q['seller']}{price}. The seller links are sent to you to place the order.",
                      "url": q.get("url", "")})
    people = technicians.candidates(plan.get("skill", "mechanic"))
    items.append({"id": "book_technician", "label": f"Call a {plan.get('skill', 'mechanic')} for about "
                                                    f"{plan.get('repair_hours', 1)} h of work",
                  "recommended": bool(people),
                  "detail": (f"First asked: {people[0]['name']}. Suggested time: {plan.get('idle_window', '')}."
                             if people else "No technician is saved yet. Add one in Settings.")})
    return items


def owner_approval(state):
    items = _approval_items(state)
    decisions = interrupt({"type": "owner_approval", "items": items, "question": "Do you approve these actions?"})
    yes = [i["label"] for i in items if decisions.get(i["id"])]
    no = [i["label"] for i in items if not decisions.get(i["id"])]
    detail = ("Approved: " + "; ".join(yes) + ". " if yes else "") + ("Not approved: " + "; ".join(no) + "." if no else "")
    return {"approval": {"items": items}, "decisions": decisions,
            "steps": [step("owner_approval", "Owner", "Owner answered the approval request", detail, "human",
                           {"decisions": decisions, "by": decisions.get("by", "app")})]}


def execute_decisions(state):
    d, out_steps, result = state.get("decisions") or {}, [], {}
    if d.get("stop_machine"):
        ok, body = machine.actuate({"run": False}, source="owner")
        out_steps.append(step("execute", "Supervisor agent", "Compressor stopped on the owner's approval" if ok else
                              "Please stop the compressor at the machine", "" if ok else str(body.get("error") or body),
                              "action" if ok else "warning"))
    if d.get("order_part"):
        pinfo = state["parts"]
        links = "\n".join(f"- {q['seller']}: {q['url']}" for q in pinfo["quotes"][:3])
        notify.queue(state["case_id"], f"Buy {pinfo['part']['name']} for {settings.machine_id}",
                     f"You approved buying {pinfo['part']['name']}. Seller links:\n{links}",
                     f"{settings.machine_id}: buy {pinfo['part']['name']}. Links sent by email.")
        result["purchase"] = {"part": pinfo["part"]["name"], "links": [q["url"] for q in pinfo["quotes"][:3]]}
        out_steps.append(step("execute", "Parts agent", "Seller links sent to the owner to place the order",
                              links, "parts", result["purchase"]))
    route = "dispatch_technician" if d.get("book_technician") else "close"
    if route == "close":
        result["outcome"] = "owner chose not to book a technician; monitoring continues"
    return {**result, "route": route, "steps": out_steps}


def route_after_execute(state):
    return state.get("route", "close")


# ------------------------------------------------------------------ technician coordination
def dispatch_technician(state):
    tech = dict(state.get("technician") or {"attempts": []})
    tried = [a["id"] for a in tech.get("attempts", [])]
    pool = technicians.candidates((state.get("plan") or {}).get("skill", "mechanic"), exclude=tried)
    if not pool:
        why = "Every registered technician declined or did not answer." if tried else \
            "No technician is saved. Add one in Settings."
        notify.queue(state["case_id"], f"No technician available for {state['title']}", why + " Please call one directly.",
                     f"{settings.machine_id}: no technician available for {state['title']}. Please call one.")
        return {"route": "close", "outcome": "no technician available",
                "steps": [step("technician", "Technician agent", "No technician left to ask", why, "error")]}
    t = pool[0]
    plan = state.get("plan") or {}
    attempt = {**t, "attempt_no": len(tried) + 1, "status": "waiting", "asked_at": _utc_iso()}
    where = settings.machine_location or settings.machine_name
    body = (f"Job request {state['case_id']}: {state['title']} on {settings.machine_name} at {where}.\n"
            f"{state.get('explanation', '')}\nWhen: {plan.get('idle_window', '')}. About {plan.get('repair_hours', 1)} h.\n"
            "Steps:\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(plan.get("steps", []))) +
            f"\n\nPlease accept or decline in MachineWhisperer: {settings.dashboard_url}")
    notify.send_to(state["case_id"], t, f"Job request {state['case_id']}: {state['title']}", body,
                   f"Job {state['case_id']}: {state['title']} at {where}. Accept or decline: {settings.dashboard_url}")
    tech["attempts"] = tech.get("attempts", []) + [attempt]
    return {"technician": tech, "route": "await_technician", "status": "awaiting_technician",
            "steps": [step("technician", "Technician agent", f"Job request sent to {t['name']}",
                           f"By {'email and SMS' if t.get('email') and t.get('phone') else 'SMS' if t.get('phone') else 'email'}. "
                           f"Waiting up to {settings.technician_reply_timeout_min} min for an answer.", "action", attempt)]}


def route_after_dispatch(state):
    return state.get("route", "close")


def await_technician(state):
    tech = dict(state["technician"])
    attempt = tech["attempts"][-1]
    reply = interrupt({"type": "technician_reply", "technician": attempt})
    attempt = {**attempt, "status": "accepted" if reply.get("accepted") else "declined", "reply": reply}
    tech["attempts"] = tech["attempts"][:-1] + [attempt]
    if reply.get("accepted"):
        tech["booked"] = attempt
        return {"technician": tech, "route": "await_repair", "status": "awaiting_repair",
                "steps": [step("technician", "Technician agent", f"{attempt['name']} accepted the job",
                               f"Arrival: {reply.get('eta', '')}.", "success", reply)]}
    return {"technician": tech, "route": "dispatch_technician",
            "steps": [step("technician", "Technician agent", f"{attempt['name']} declined, asking the next technician",
                           reply.get("reason", ""), "warning", reply)]}


def route_after_technician(state):
    return state.get("route", "close")


def await_repair(state):
    booked = (state.get("technician") or {}).get("booked") or {}
    done = interrupt({"type": "repair_done", "technician": booked})
    repaired = _fault(state).get("twin_repair") or []
    machine.technician_repair(repaired)
    if "bearing_wear" in repaired:
        lstm_rul.reset_bearing((_now_reading(state) or {}).get("run_hours", 0.0))
    return {"repair": done, "outcome": "repaired",
            "steps": [step("repair", "Technician", f"Repair completed by {done.get('by') or booked.get('name', 'technician')}",
                           done.get("notes", ""), "success", done)]}


# ------------------------------------------------------------------ close and remember
def close(state):
    outcome = state.get("outcome") or ("fixed automatically" if (state.get("verify") or {}).get("recovered") else "closed")
    return {"status": "closed", "outcome": outcome,
            "steps": [step("close", "Supervisor agent", "Case closed", f"Outcome: {outcome}. Saved to the machine history.",
                           "close")]}
