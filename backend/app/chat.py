"""Chat agent for the owner and the technician. Answers about this machine from live data and case memory.

It explains and advises only. Approvals happen on the approval card, never from free text, so a
misheard voice command can never stop the machine or spend money.
"""
from . import db, llm
from . import knowledge as kb
from .config import settings
from .edge.sanitize import num
from .live import latest

APPROVE_WORDS = ("approve", "yes do it", "order it", "book", "haan", "हाँ", "ಹೌದು", "मंजूर")


def _context():
    r, d, rul = latest.get("reading") or {}, latest.get("detection") or {}, latest.get("rul") or {}
    lines = [f"Machine: {settings.machine_name} {settings.machine_id}, oil-injected screw compressor, 37 kW, rated "
             "1460 rpm, 7.5 bar, 380 V."]
    if r:
        lines.append(f"Now: mode {r.get('mode')}, vibration {num(r, 'vibration_mm_s'):.2f} mm/s (ISO zone "
                     f"{d.get('vibration_zone', '?')}), pressure {num(r, 'pressure_bar'):.2f} bar, voltage "
                     f"{num(r, 'voltage_avg'):.0f} V, speed {num(r, 'rpm'):.0f} rpm, current {num(r, 'current_avg'):.0f} A, "
                     f"oil {num(r, 'oil_temp_c'):.0f} °C, discharge {num(r, 'discharge_temp_c'):.0f} °C, "
                     f"winding {num(r, 'winding_temp_c'):.0f} °C.")
    if d:
        f = "; ".join(f"{x['title']} {x['value']} {x['unit']} ({x['level']})" for x in d.get("findings", [])) or "none"
        lines.append(f"Alert level {d.get('level')}. Active findings: {f}.")
    if rul.get("text"):
        lines.append(f"Remaining life: {rul['text']}")
    for c in db.list_cases(limit=4):
        data = c.get("data") or {}
        pend = data.get("pending") or {}
        extra = ""
        if pend.get("type") == "owner_approval":
            extra = " Waiting for owner approval of: " + ", ".join(i["label"] for i in pend.get("items", [])) + "."
        plan = (data.get("plan") or {}).get("advice", "")
        lines.append(f"Case {c['id']} ({c['status']}): {c.get('title')}. {data.get('explanation', '')} {plan}{extra}")
    notes = db.recent_notes(5)
    if notes:
        lines.append("Worker notes: " + " | ".join(n["text"] for n in notes))
    return "\n".join(lines)


def _offline_answer(message, role):
    r, d = latest.get("reading") or {}, latest.get("detection") or {}
    if not r:
        return "I cannot reach the machine sensors right now. Detection resumes as soon as the link is back."
    cases = db.list_cases(limit=1, open_only=True)
    parts = [f"The compressor is {r.get('mode', '').lower()}. Vibration {num(r, 'vibration_mm_s'):.1f} mm/s, "
             f"pressure {num(r, 'pressure_bar'):.1f} bar, voltage {num(r, 'voltage_avg'):.0f} V, speed {num(r, 'rpm'):.0f} rpm."]
    if d.get("level") in ("WARNING", "ACTION"):
        parts.append(f"Alert level is {d['level']}.")
    if cases:
        c = cases[0]
        data = c.get("data") or {}
        parts.append(f"Open case: {c.get('title')}. {(data.get('plan') or {}).get('advice', '')}")
        if role == "technician" and data.get("plan"):
            parts.append("Steps: " + " ".join(f"{i + 1}) {s}" for i, s in enumerate(data["plan"].get("steps", []))))
    else:
        parts.append("There is no open problem.")
    return " ".join(parts)


def answer(message, role="owner", lang=None):
    lang = lang or settings.owner_language
    msg = (message or "").strip()
    if not msg:
        return {"reply": "Please say or type your question.", "source": "template"}
    low = msg.lower()
    if low.startswith(("note:", "note ", "नोट", "ಟಿಪ್ಪಣಿ")):
        db.add_note(role, msg.split(":", 1)[-1].strip() if ":" in msg else msg[4:].strip())
        return {"reply": "Noted. I saved this to the machine history and the agents will use it.", "source": "memory"}
    hint = ""
    if any(w in low for w in APPROVE_WORDS):
        hint = (" The user may be trying to approve something. Tell them to tap Approve on the approval card, "
                "because approvals are not taken from chat.")
    style = ("Answer in 2 to 4 short sentences in simple words for a factory owner." if role == "owner" else
             "Answer for a maintenance technician: name the signals and values, then the checks to do, at most 6 lines.")
    reply = llm.complete([
        {"role": "system", "content": "You are MachineWhisperer, the maintenance assistant for one compressor in a small "
                                      f"Indian factory. Reply in {llm.LANG_NAMES.get(lang, 'simple English')}. {style} "
                                      "Use only the facts below. If a fact is missing, say you do not know. Never claim "
                                      "you stopped the machine or ordered anything." + hint + "\n\nFACTS:\n" + _context()},
        {"role": "user", "content": msg}], max_tokens=400)
    if reply:
        return {"reply": reply, "source": "llm"}
    return {"reply": _offline_answer(msg, role), "source": "template"}


def fault_titles():
    return {k: v["title"] for k, v in kb.FAULTS.items()}
