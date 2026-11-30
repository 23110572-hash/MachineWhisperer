"""MachineWhisperer cloud API: live loop, detection, RUL, LangGraph cases, chat, outbox, digital twin.

Live data reaches the dashboard over one WebSocket (/ws), one packet per second.
"""
import asyncio
import json
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import chat, db, llm, notify
from .agents.graph import topology
from .cases import manager
from .config import settings
from .live import latest
from .pipeline import detector, lstm_rul
from .sensors import source
from .twin.router import router as twin_router

clients: set = set()
packet = {"type": "live", "sensors_online": False, "source": source.kind}


def _trend(r, rul, detection):
    db.add_trend(sim_t=r.get("sim_time_s", 0.0), vibration=r.get("vibration_mm_s"), pressure=r.get("pressure_bar"),
                 voltage=r.get("voltage_avg"), rpm=r.get("rpm"), oil_temp=r.get("oil_temp_c"),
                 discharge_temp=r.get("discharge_temp_c"), current=r.get("current_avg"),
                 health=(rul or {}).get("health_pct"), level=(detection or {}).get("level", "NORMAL"))


async def _step():
    """One second of work. Returns the raw twin reading for the Simulation page (simulator only)."""
    if source.kind == "simulator":
        raw, r = await asyncio.to_thread(source.tick)
        rul = await asyncio.to_thread(lstm_rul.update, r)
        detection = await asyncio.to_thread(detector.process, r, rul.get("health_pct"))
        return raw, r, detection, rul
    pkt = source.fresh()
    if not pkt:
        return None, None, None, None
    return None, pkt["reading"], pkt["detection"], pkt["rul"]


async def live_loop():
    n = 0
    while True:
        started = time.time()
        try:
            raw, r, detection, rul = await _step()
            if r:
                latest.update(reading=r, detection=detection, rul=rul, updated=time.time())
                await manager.tick(r, detection, None)
                n += 1
                if n % 10 == 0:
                    await asyncio.to_thread(_trend, r, rul, detection)
                if n % 3600 == 0:
                    await asyncio.to_thread(db.prune_trend, settings.trend_keep_hours)
            if n % 15 == 0:
                asyncio.create_task(asyncio.to_thread(notify.flush))
            packet.update({
                "t": time.time(), "source": source.kind, "sensors_online": source.online and r is not None,
                "sensors_error": source.last_error, "twin": raw,
                "reading": latest.get("reading"), "detection": latest.get("detection"), "rul": latest.get("rul"),
                "open_cases": await asyncio.to_thread(manager.brief), "llm": dict(llm.status),
            })
            if clients:
                text = json.dumps(packet, default=str)
                for ws in list(clients):
                    try:
                        await ws.send_text(text)
                    except Exception:  # noqa: BLE001
                        clients.discard(ws)
        except Exception as e:  # noqa: BLE001 - one bad second (for example a database hiccup) must not stop the loop
            print(f"[MachineWhisperer] live loop error: {e}", flush=True)
        await asyncio.sleep(max(0.05, 1.0 - (time.time() - started)))


@asynccontextmanager
async def lifespan(app):
    stale = await asyncio.to_thread(db.close_stale_cases, "closed because the backend restarted")
    if stale:
        print(f"[MachineWhisperer] closed {stale} case(s) left open by a restart", flush=True)
    task = asyncio.create_task(live_loop())
    print(f"[MachineWhisperer] API ready, sensor source: {source.kind}, LLM: {llm.status.get('model') or 'off'}",
          flush=True)
    yield
    task.cancel()


app = FastAPI(title="MachineWhisperer API", version="3.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_origin_regex=settings.cors_origin_regex or None,
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(twin_router)


# ------------------------------------------------------------------ request bodies
class ApprovalIn(BaseModel):
    decisions: dict
    by: str = Field("owner app", max_length=60)


class TechReplyIn(BaseModel):
    accepted: bool
    reason: str = Field("", max_length=300)
    eta: str = Field("", max_length=100)


class RepairIn(BaseModel):
    notes: str = Field("", max_length=1000)
    by: str = Field("", max_length=60)


class ChatIn(BaseModel):
    message: str = Field(..., max_length=1000)
    role: str = Field("owner", pattern="^(owner|technician)$")
    lang: Optional[str] = Field(None, pattern="^(en|hi|kn)$")


class NoteIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    author: str = Field("worker", max_length=40)


class EdgePacket(BaseModel):
    t: float
    reading: dict
    detection: dict
    rul: dict


class EdgeIngestIn(BaseModel):
    device_id: str = Field(..., max_length=64)
    packets: list[EdgePacket] = Field(..., min_length=1, max_length=500)


# ------------------------------------------------------------------ simple per-client rate limit for the LLM
_hits: dict = defaultdict(deque)


def _rate_limit(request: Request, key: str, per_minute: int):
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0]
    q, now = _hits[(key, ip)], time.time()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= per_minute:
        raise HTTPException(429, "Too many questions in one minute. Please wait a moment.")
    q.append(now)


# ------------------------------------------------------------------ status and live data
@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/status")
def status():
    return {"config": settings.public(), "source": source.kind, "sensors_online": source.online,
            "sensors_error": source.last_error, "llm": llm.status}


@app.get("/api/live")
def live():
    return packet


@app.get("/api/graph")
def graph_topology():
    return topology()


@app.get("/api/trend")
def trend(limit: int = 360):
    return db.recent_trend(max(1, min(limit, 2000)))


# ------------------------------------------------------------------ cases
@app.get("/api/cases")
def cases(limit: int = 30):
    return db.list_cases(limit=max(1, min(limit, 200)))


@app.get("/api/cases/{case_id}")
def case(case_id: str):
    c = db.get_case(case_id)
    if not c:
        raise HTTPException(404, "case not found")
    return c


def _result(ok_msg):
    ok, msg = ok_msg
    if not ok:
        raise HTTPException(409, msg)
    return {"ok": True, "message": msg}


@app.post("/api/cases/{case_id}/approve")
async def approve(case_id: str, body: ApprovalIn):
    return _result(manager.approve(case_id, {**{k: bool(v) for k, v in body.decisions.items()}, "by": body.by}))


@app.post("/api/cases/{case_id}/technician-reply")
async def technician_reply(case_id: str, body: TechReplyIn):
    return _result(manager.technician_reply(case_id, body.model_dump()))


@app.post("/api/cases/{case_id}/repair-done")
async def repair_done(case_id: str, body: RepairIn):
    return _result(manager.repair_done(case_id, body.notes, body.by))


@app.post("/api/machine/{command}")
def machine(command: str):
    """Owner buttons on the Simulation page: the only path that may start, stop or reset the compressor."""
    values = {"start": {"run": True}, "stop": {"run": False}, "reset": {"reset_trip": True}}.get(command)
    if not values:
        raise HTTPException(404, "unknown command")
    ok, body = source.actuate(values, source="owner")
    if not ok and source.kind == "edge":
        raise HTTPException(409, body.get("error", "not allowed"))
    return {"ok": ok, "machine": body}


# ------------------------------------------------------------------ messages, chat and notes
@app.get("/api/outbox")
def outbox(limit: int = 40):
    return db.list_outbox(max(1, min(limit, 200)))


@app.post("/api/outbox/flush")
def outbox_flush():
    return {"sent": notify.flush()}


@app.post("/api/chat")
def chat_endpoint(body: ChatIn, request: Request):
    _rate_limit(request, "chat", 20)
    return chat.answer(body.message, body.role, body.lang)


@app.get("/api/notes")
def notes():
    return db.recent_notes(20)


@app.post("/api/notes")
def add_note(body: NoteIn):
    db.add_note(body.author, body.text)
    return {"ok": True}


# ------------------------------------------------------------------ technicians (Settings page)
SKILLS = {"mechanic", "electrician"}
PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-]{7,16}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TechnicianIn(BaseModel):
    name: str = Field(..., max_length=120)
    phone: str = Field("", max_length=40)
    email: str = Field("", max_length=200)
    skills: list[str] = ["mechanic"]


def _clean_technician(body: TechnicianIn):
    name, phone, email = body.name.strip(), body.phone.strip(), body.email.strip()
    skills = [s for s in body.skills if s in SKILLS]
    if not name:
        raise HTTPException(422, "Enter the technician's name.")
    if not phone and not email:
        raise HTTPException(422, "Enter a phone number or an email so the technician can be reached.")
    if phone and not PHONE_RE.match(phone):
        raise HTTPException(422, "Phone number should look like +91 98765 43210.")
    if email and not EMAIL_RE.match(email):
        raise HTTPException(422, "Email address is not valid.")
    if not skills:
        raise HTTPException(422, "Choose at least one skill.")
    return {"name": name, "phone": phone, "email": email, "skills": skills}


@app.get("/api/settings/technicians")
def get_technicians():
    return db.list_technicians()


@app.post("/api/settings/technicians")
def add_technician(body: TechnicianIn):
    return db.save_technician(**_clean_technician(body))


@app.put("/api/settings/technicians/{tech_id}")
def update_technician(tech_id: int, body: TechnicianIn):
    row = db.save_technician(tech_id, **_clean_technician(body))
    if not row:
        raise HTTPException(404, "technician not found")
    return row


@app.delete("/api/settings/technicians/{tech_id}")
def remove_technician(tech_id: int):
    if not db.delete_technician(tech_id):
        raise HTTPException(404, "technician not found")
    return {"ok": True}


# ------------------------------------------------------------------ Raspberry Pi edge node
@app.post("/api/edge/ingest")
def edge_ingest(body: EdgeIngestIn, authorization: str = Header("")):
    """The Pi posts its latest readings and local results. The reply carries queued agent commands."""
    if source.kind != "edge":
        raise HTTPException(409, "This backend runs the digital twin. Set SENSOR_SOURCE=edge to accept a Raspberry Pi.")
    if not settings.edge_device_token:
        raise HTTPException(503, "EDGE_DEVICE_TOKEN is not set on the backend.")
    token = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(token.encode(), settings.edge_device_token.encode()):
        raise HTTPException(401, "invalid device token")
    packets = [p.model_dump() for p in body.packets]
    for p in packets:
        if p["detection"].get("level") not in ("NORMAL", "WATCH", "WARNING", "ACTION"):
            raise HTTPException(422, "detection.level must be NORMAL, WATCH, WARNING or ACTION")
    # Readings buffered while the Pi was offline go into the trend; the newest one becomes live.
    for p in packets[:-1][-60:]:
        _trend(p["reading"], p["rul"], p["detection"])
    commands = source.ingest(body.device_id, packets)
    return {"ok": True, "received": len(packets), "commands": commands}


# ------------------------------------------------------------------ live stream
@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    clients.add(websocket)
    try:
        await websocket.send_text(json.dumps(packet, default=str))
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(websocket)
