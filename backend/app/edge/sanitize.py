"""The sensor gateway boundary.

Only fields a real sensor kit and compressor controller can give are passed on to detection, RUL and
the agents. The digital twin also reports its hidden fault state and component life for testing.
Those are dropped here, so the AI can never cheat by reading the answer.
"""

SENSOR_FIELDS = (
    "timestamp", "sim_time_s", "time_scale", "mode", "trip_reason",
    "voltage_v", "current_a", "power_kw", "rpm",
    "pressure_bar", "flow_m3min", "inlet_dp_mbar", "duty_pct", "load_cycles",
    "oil_temp_c", "discharge_temp_c", "winding_temp_c", "ambient_c",
    "vibration_mm_s", "vib_bands_mm_s", "kurtosis", "crest_factor", "envelope_g", "bpfo_hz",
    "actuators", "run_hours", "controller_warnings", "overload_relay_pct",
)


def _phases(values):
    """Three phase values, or None when the meter did not deliver all three."""
    if not values or len(values) != 3 or any(not isinstance(x, (int, float)) for x in values):
        return None
    return [float(x) for x in values]


def sanitize(raw):
    r = {k: raw[k] for k in SENSOR_FIELDS if k in raw}
    v, a = _phases(r.get("voltage_v")), _phases(r.get("current_a"))
    if v is None:                       # a missing meter shows as missing, never as 0 V
        r["voltage_avg"] = r["voltage_imbalance_pct"] = None
    else:
        r["voltage_avg"] = sum(v) / 3
        r["voltage_imbalance_pct"] = (max(abs(x - r["voltage_avg"]) for x in v) / r["voltage_avg"] * 100) if r["voltage_avg"] else 0
    if a is None:
        r["current_avg"] = r["current_imbalance_pct"] = None
    else:
        r["current_avg"] = sum(a) / 3
        r["current_imbalance_pct"] = (max(abs(x - r["current_avg"]) for x in a) / r["current_avg"] * 100) if r["current_avg"] > 1 else 0
    return r


def num(r, key, default=0.0):
    """A numeric reading, or the default when a real sensor did not deliver one (missing, None or NaN)."""
    v = (r or {}).get(key)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if v == v and v not in (float("inf"), float("-inf")) else default
