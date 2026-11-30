"""HTTP API of the digital twin, used by the Simulation page.

These calls act on the simulated compressor only. They are switched off when the backend is fed by a
real Raspberry Pi edge node (SENSOR_SOURCE=edge), because a real compressor is never started,
stopped or re-configured from a web page.
"""
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..config import settings
from .service import twin

router = APIRouter(prefix="/api/twin", tags=["digital twin"])


class ActuatorCmd(BaseModel):
    source: str = Field("operator", pattern="^(operator|owner)$")   # agents act through the case workflow only
    run: Optional[bool] = None
    reset_trip: Optional[bool] = None
    main_fan: Optional[bool] = None
    booster_fan_pct: Optional[float] = None
    aux_oil_pump: Optional[bool] = None
    unload_pressure_bar: Optional[float] = None
    load_band_bar: Optional[float] = None
    speed_rpm: Optional[float] = None


class EnvCmd(BaseModel):
    supply_voltage: Optional[float] = None
    voltage_imbalance_pct: Optional[float] = None
    ambient_c: Optional[float] = None
    air_demand_pct: Optional[float] = None
    unbalance_mm_s: Optional[float] = None


def _simulator_only():
    if settings.sensor_source != "simulator":
        raise HTTPException(409, "The digital twin is off: live data comes from the Raspberry Pi edge node.")


@router.get("/state")
def state():
    _simulator_only()
    return twin.last()


@router.get("/history")
def history(limit: int = 300):
    _simulator_only()
    return twin.recent(limit)


@router.get("/describe")
def describe():
    return twin.describe()


@router.get("/events")
def events(limit: int = 50):
    _simulator_only()
    return twin.events(limit)


@router.post("/actuators")
def actuators(cmd: ActuatorCmd):
    _simulator_only()
    values = cmd.model_dump(exclude={"source"}, exclude_none=True)
    applied, rejected, acts = twin.set_actuators(source=cmd.source, **values)
    body = {"applied": applied, "rejected": rejected, "actuators": acts}
    return JSONResponse(body, status_code=403 if rejected and not applied else 200)


@router.post("/environment")
def environment(cmd: EnvCmd):
    _simulator_only()
    return twin.set_env(**cmd.model_dump(exclude_none=True))
