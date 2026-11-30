"""Storage: cases (the agents' case memory), outbox, trend points, worker notes and technicians.

Uses Neon PostgreSQL when DATABASE_URL is set, otherwise a local SQLite file. All times are stored
in UTC and returned as ISO strings with the offset, so the browser shows them in local time.
"""
import datetime as dt
import threading

from sqlalchemy import JSON, Column, DateTime, Float, Integer, String, Text, create_engine, delete, func, select
from sqlalchemy.orm import Session, declarative_base

from .config import settings


def _engine():
    url = settings.database_url
    if not url:
        return create_engine(f"sqlite:///{settings.data_dir / 'machinewhisperer.db'}",
                             connect_args={"check_same_thread": False})
    # Neon gives postgres:// or postgresql:// URLs; SQLAlchemy needs the psycopg (v3) driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
            break
    # Neon suspends idle computes and closes idle connections, so check connections before use.
    return create_engine(url, pool_pre_ping=True, pool_recycle=280, pool_size=5, max_overflow=5)


engine = _engine()
Base = declarative_base()
_lock = threading.Lock()


def now():
    return dt.datetime.now(dt.timezone.utc)


class Case(Base):
    __tablename__ = "cases"
    id = Column(String(16), primary_key=True)
    machine_id = Column(String(64), index=True)
    fault_id = Column(String(64), index=True)
    title = Column(String(200))
    level = Column(String(16))          # WARNING or ACTION
    status = Column(String(40), index=True)
    opened_at = Column(DateTime(timezone=True), default=now)
    updated_at = Column(DateTime(timezone=True), default=now)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    data = Column(JSON, default=dict)  # snapshot of the LangGraph state for the dashboard


class Outbox(Base):
    __tablename__ = "outbox"
    id = Column(Integer, primary_key=True, autoincrement=True)
    case_id = Column(String(16), index=True)
    channel = Column(String(10))        # email or sms
    recipient = Column(String(300))
    subject = Column(String(300))
    body = Column(Text)
    status = Column(String(16), default="queued")   # queued, sent, failed, logged
    attempts = Column(Integer, default=0)
    error = Column(String(300), default="")
    created_at = Column(DateTime(timezone=True), default=now)
    sent_at = Column(DateTime(timezone=True), nullable=True)


class TrendPoint(Base):
    __tablename__ = "trend"
    id = Column(Integer, primary_key=True, autoincrement=True)
    ts = Column(DateTime(timezone=True), default=now, index=True)
    sim_t = Column(Float)
    vibration = Column(Float)
    pressure = Column(Float)
    voltage = Column(Float)
    rpm = Column(Float)
    oil_temp = Column(Float)
    discharge_temp = Column(Float)
    current = Column(Float)
    health = Column(Float, nullable=True)
    level = Column(String(16))


class Note(Base):
    __tablename__ = "notes"
    id = Column(Integer, primary_key=True, autoincrement=True)
    ts = Column(DateTime(timezone=True), default=now)
    author = Column(String(40))
    text = Column(Text)


class Technician(Base):
    __tablename__ = "technicians"
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120))
    phone = Column(String(40), default="")
    email = Column(String(200), default="")
    skills = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), default=now)


Base.metadata.create_all(engine)


def _iso(v):
    if v.tzinfo is None:            # SQLite drops the offset; values were written in UTC
        v = v.replace(tzinfo=dt.timezone.utc)
    return v.isoformat(timespec="seconds")


def as_dict(row):
    out = {}
    for c in row.__table__.columns:
        v = getattr(row, c.name)
        out[c.name] = _iso(v) if isinstance(v, dt.datetime) else v
    return out


# ------------------------------------------------------------------ cases
def save_case(case_id, **fields):
    with _lock, Session(engine) as s:
        row = s.get(Case, case_id) or Case(id=case_id, machine_id=settings.machine_id)
        for k, v in fields.items():
            setattr(row, k, v)
        row.updated_at = now()
        s.add(row)
        s.commit()


def get_case(case_id):
    with Session(engine) as s:
        row = s.get(Case, case_id)
        return as_dict(row) if row else None


def list_cases(limit=30, open_only=False):
    with Session(engine) as s:
        q = select(Case).order_by(Case.opened_at.desc()).limit(limit)
        if open_only:
            q = q.where(Case.status != "closed")
        return [as_dict(r) for r in s.scalars(q)]


def next_case_id():
    with _lock, Session(engine) as s:
        n = (s.scalar(select(func.count()).select_from(Case)) or 0) + 1
        while s.get(Case, f"C-{n:04d}") is not None:
            n += 1
        return f"C-{n:04d}"


def close_stale_cases(reason):
    """Cases left open by a restart cannot resume (the LangGraph memory lives in the process)."""
    with _lock, Session(engine) as s:
        rows = list(s.scalars(select(Case).where(Case.status != "closed")))
        for row in rows:
            data = dict(row.data or {})
            data["outcome"] = reason
            data["pending"] = None
            row.data, row.status, row.closed_at, row.updated_at = data, "closed", now(), now()
        s.commit()
        return len(rows)


# ------------------------------------------------------------------ outbox
def add_outbox(case_id, channel, recipient, subject, body, status="queued"):
    with _lock, Session(engine) as s:
        row = Outbox(case_id=case_id, channel=channel, recipient=recipient[:300], subject=subject[:300],
                     body=body, status=status)
        s.add(row)
        s.commit()
        return row.id


def pending_outbox():
    with Session(engine) as s:
        return [as_dict(r) for r in s.scalars(select(Outbox).where(Outbox.status.in_(["queued", "failed"]))
                                               .where(Outbox.attempts < 20))]


def update_outbox(msg_id, **fields):
    with _lock, Session(engine) as s:
        row = s.get(Outbox, msg_id)
        if row:
            for k, v in fields.items():
                setattr(row, k, v)
            s.commit()


def list_outbox(limit=40):
    with Session(engine) as s:
        return [as_dict(r) for r in s.scalars(select(Outbox).order_by(Outbox.id.desc()).limit(limit))]


# ------------------------------------------------------------------ trend
def add_trend(**fields):
    with _lock, Session(engine) as s:
        s.add(TrendPoint(**fields))
        s.commit()


def recent_trend(limit=360):
    with Session(engine) as s:
        rows = list(s.scalars(select(TrendPoint).order_by(TrendPoint.id.desc()).limit(limit)))
        return [as_dict(r) for r in reversed(rows)]


def prune_trend(keep_hours):
    with _lock, Session(engine) as s:
        s.execute(delete(TrendPoint).where(TrendPoint.ts < now() - dt.timedelta(hours=keep_hours)))
        s.commit()


# ------------------------------------------------------------------ notes
def add_note(author, text):
    with _lock, Session(engine) as s:
        s.add(Note(author=author[:40], text=text))
        s.commit()


def recent_notes(limit=10):
    with Session(engine) as s:
        return [as_dict(r) for r in s.scalars(select(Note).order_by(Note.id.desc()).limit(limit))]


# ------------------------------------------------------------------ technicians entered in Settings
def list_technicians():
    with Session(engine) as s:
        return [as_dict(r) for r in s.scalars(select(Technician).order_by(Technician.id))]


def save_technician(tech_id=None, **fields):
    with _lock, Session(engine) as s:
        row = s.get(Technician, tech_id) if tech_id else Technician()
        if row is None:
            return None
        for k, v in fields.items():
            setattr(row, k, v)
        s.add(row)
        s.commit()
        return as_dict(row)


def delete_technician(tech_id):
    with _lock, Session(engine) as s:
        row = s.get(Technician, tech_id)
        if not row:
            return False
        s.delete(row)
        s.commit()
        return True
