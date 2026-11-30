"""Case manager: opens a LangGraph case for each new alert and resumes paused cases.

A case pauses (LangGraph interrupt) while it waits for something outside the graph:
  verify            - the case manager judges the fix after VERIFY_SECONDS of live readings
  technician_reply  - the technician accepts or declines in the app; no answer in
                      TECHNICIAN_REPLY_TIMEOUT_MINUTES counts as declined and the next one is asked
  owner_approval    - the owner taps Approve or Reject in the app
  repair_done       - the technician confirms the repair in the app
"""
import asyncio
import threading
import time

from langgraph.types import Command

from . import db
from . import knowledge as kb
from .agents.graph import graph
from .config import settings
from .live import latest

SNAPSHOT_KEYS = ("case_id", "level", "trip", "fault_id", "title", "hypotheses", "evidence", "explanation",
                 "actions_tried", "verify", "plan", "parts", "approval", "decisions", "technician", "repair",
                 "outcome", "status", "steps")


def _cfg(case_id):
    return {"configurable": {"thread_id": case_id}}


class CaseManager:
    def __init__(self):
        self.open = {}            # case_id -> {"pending": payload, "since": t, "busy": bool, "trigger_rules": set}
        self.lock = threading.Lock()
        self.last_closed_at = 0.0

    # ------------------------------------------------------------ running the graph
    def _run(self, case_id, value):
        result = graph.invoke(value, _cfg(case_id))
        state = graph.get_state(_cfg(case_id)).values
        intr = result.get("__interrupt__")
        pending = intr[0].value if intr else None
        snap = {k: state.get(k) for k in SNAPSHOT_KEYS}
        snap["pending"] = pending
        status = state.get("status", "open") if not pending else {
            "verify": "verifying fix", "owner_approval": "waiting for owner", "technician_reply": "waiting for technician",
            "repair_done": "repair in progress"}[pending["type"]]
        closed = state.get("status") == "closed"
        db.save_case(case_id, fault_id=state.get("fault_id"), title=state.get("title"), level=state.get("level"),
                     status="closed" if closed else status, data=snap,
                     **({"closed_at": db.now()} if closed else {}))
        with self.lock:
            entry = self.open.get(case_id)
            if closed:
                self.open.pop(case_id, None)
                self.last_closed_at = time.time()
            elif entry is not None:
                entry.update(pending=pending, since=time.time(), busy=False)
        return snap

    async def _run_async(self, case_id, value):
        try:
            await asyncio.to_thread(self._run, case_id, value)
        except Exception as e:  # noqa: BLE001 - keep the loop alive and show the error on the case
            with self.lock:
                if case_id in self.open:
                    self.open[case_id]["busy"] = False
            db.save_case(case_id, status="error", data={**(db.get_case(case_id) or {}).get("data", {}),
                                                        "error": str(e)[:300]})

    def start(self, reading, detection, baseline_mu):
        case_id = db.next_case_id()
        trig = {"reading": reading, "findings": detection.get("findings", []), "ml": detection.get("ml")}
        with self.lock:
            self.open[case_id] = {"pending": None, "since": time.time(), "busy": True,
                                  "trigger_rules": {f["rule"] for f in detection.get("findings", [])}}
        db.save_case(case_id, level=detection["level"], status="opening", title="Diagnosing", data={"steps": []})
        asyncio.create_task(self._run_async(case_id, {"case_id": case_id, "level": detection["level"], "trigger": trig,
                                                      "baseline_mu": baseline_mu, "steps": []}))
        return case_id

    def resume(self, case_id, value, expect=None):
        with self.lock:
            entry = self.open.get(case_id)
            if not entry or entry["busy"] or not entry["pending"]:
                return False, "case is not waiting for input"
            if expect and entry["pending"]["type"] != expect:
                return False, f"case is waiting for {entry['pending']['type']}"
            entry["busy"] = True
        asyncio.create_task(self._run_async(case_id, Command(resume=value)))
        return True, "resumed"

    # ------------------------------------------------------------ called on every live reading
    async def tick(self, reading, detection, baseline_mu):
        level = detection["level"]
        with self.lock:
            has_open = bool(self.open)
            snapshot = list(self.open.items())
        if level in ("WARNING", "ACTION") and not has_open and time.time() - self.last_closed_at > 60 \
                and detection["findings"]:
            self.start(reading, detection, baseline_mu)
            return
        for case_id, entry in snapshot:
            p = entry["pending"]
            if not p or entry["busy"]:
                continue
            waited = time.time() - entry["since"]
            if p["type"] == "verify" and waited >= settings.verify_seconds:
                self.resume(case_id, self._judge_fix(p, reading, detection, entry["trigger_rules"]), "verify")
            elif p["type"] == "technician_reply" and waited >= settings.technician_reply_timeout_min * 60:
                self.resume(case_id, {"accepted": False, "reason": f"No answer within "
                                      f"{settings.technician_reply_timeout_min} minutes"}, "technician_reply")

    @staticmethod
    def _judge_fix(p, reading, detection, trigger_rules):
        key, before = p["verify_key"], p["value_before"]
        fault_verify = next((f["verify"] for f in kb.FAULTS.values() if f.get("verify") and f["verify"][0] == key),
                            (key, "<", before))
        thr = fault_verify[2]
        now = kb.verify_value(reading, key)
        still = trigger_rules & {f["rule"] for f in detection.get("findings", [])}
        recovered = now < thr and not still
        need = max(0.3 * (before - thr), 0.5) if before > thr else 0.2
        improved = recovered or (before - now) >= need
        text = (f"{key.replace('_', ' ')} went from {before:.1f} to {now:.1f} in {p['seconds']} s "
                f"(target below {thr:g}).") + (f" Still active: {', '.join(sorted(still))}." if still else "")
        return {"recovered": bool(recovered), "improved": bool(improved), "value_before": before,
                "value_now": round(now, 2), "target": thr, "text": text}

    # ------------------------------------------------------------ actions from people
    def approve(self, case_id, decisions):
        return self.resume(case_id, decisions, "owner_approval")

    def technician_reply(self, case_id, reply):
        return self.resume(case_id, reply, "technician_reply")

    def repair_done(self, case_id, notes, by):
        return self.resume(case_id, {"notes": notes, "by": by}, "repair_done")

    def brief(self):
        with self.lock:
            ids = list(self.open)
        return [db.get_case(i) for i in ids]


manager = CaseManager()
