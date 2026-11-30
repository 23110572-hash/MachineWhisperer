"""Detection that works from the first reading. There is no learning phase.

1. Data quality: missing, out of range or stuck sensors never raise machine alarms.
2. Physics and standards: ISO 20816 vibration zones, thermal, electrical, speed and pressure limits.
3. Trained LSTM model: its health estimate falling below 60 % (warning) or 35 % (action).
4. Fusion: a limit must hold for a few readings to count, and the level only drops after 15 calm
   readings, so one problem gives one steady alert.
"""
import threading
from collections import deque

import numpy as np

RATED = {"voltage": 380.0, "current": 68.0, "rpm": 1460.0, "pressure": 7.5}
LEVELS = ["NORMAL", "WATCH", "WARNING", "ACTION"]
MODEL_WARN, MODEL_ACTION = 60.0, 35.0


def iso_zone(v):
    return "A" if v <= 2.3 else "B" if v <= 4.5 else "C" if v <= 7.1 else "D"


# (id, title, value function, warning limit, action limit, unit)
RULES = [
    ("vibration", "Overall vibration", lambda r: r["vibration_mm_s"], 4.5, 7.1, "mm/s"),
    ("kurtosis", "Vibration impulsiveness", lambda r: r["kurtosis"], 4.5, 6.0, ""),
    ("envelope", "Bearing envelope", lambda r: r["envelope_g"], 1.5, 3.0, "g"),
    ("discharge_temp", "Discharge temperature", lambda r: r["discharge_temp_c"], 100.0, 106.0, "°C"),
    ("oil_temp", "Oil temperature", lambda r: r["oil_temp_c"], 88.0, 95.0, "°C"),
    ("winding_temp", "Motor winding temperature", lambda r: r["winding_temp_c"], 125.0, 140.0, "°C"),
    ("pressure", "Discharge pressure", lambda r: r["pressure_bar"], 9.8, 11.3, "bar"),
    ("voltage_dev", "Supply voltage deviation", lambda r: abs(r["voltage_avg"] - RATED["voltage"]) / RATED["voltage"] * 100,
     6.0, 10.0, "%"),
    ("voltage_imbalance", "Voltage imbalance", lambda r: r["voltage_imbalance_pct"], 2.0, 3.5, "%"),
    ("current", "Motor current", lambda r: r["current_avg"] / RATED["current"] * 100, 105.0, 118.0, "% of rated"),
    ("overload_relay", "Overload relay heating", lambda r: r.get("overload_relay_pct", 0.0), 40.0, 75.0, "%"),
    ("speed", "Rotation speed", lambda r: r["rpm"], 1950.0, 2500.0, "rpm"),
    ("inlet_dp", "Inlet filter pressure drop", lambda r: r.get("inlet_dp_mbar", 0.0) if r.get("mode") == "LOADED" else 0.0,
     50.0, 80.0, "mbar"),
    ("duty", "Loaded duty cycle", lambda r: r.get("duty_pct", 0.0), 90.0, 98.0, "%"),
]


class Detector:
    def __init__(self):
        self.lock = threading.Lock()
        self.streak = {}
        self.clear_count = 0
        self.level = "NORMAL"
        self.vib_hist = deque(maxlen=25)

    def _quality(self, r):
        issues = []
        for key, lo, hi in (("voltage_avg", 0, 600), ("pressure_bar", -0.5, 20), ("oil_temp_c", -20, 200),
                            ("discharge_temp_c", -20, 200), ("vibration_mm_s", 0, 60), ("rpm", 0, 4000)):
            v = r.get(key)
            if v is None or not np.isfinite(v):
                issues.append(f"{key} missing")
            elif not lo <= v <= hi:
                issues.append(f"{key} out of sensor range ({v})")
        self.vib_hist.append(r.get("vibration_mm_s"))
        if r.get("mode") in ("LOADED", "UNLOADED") and len(self.vib_hist) == self.vib_hist.maxlen \
                and len(set(self.vib_hist)) == 1:
            issues.append("vibration sensor stuck at one value")
        return issues

    def _hold(self, rid, raw):
        prev, n = self.streak.get(rid, ("NORMAL", 0))
        n = n + 1 if raw == prev else 1
        self.streak[rid] = (raw, n)
        return raw != "NORMAL" and n >= {"ACTION": 2, "WARNING": 3}.get(raw, 0)

    def _rules(self, r, model_health):
        findings = []
        for rid, title, fn, warn, act, unit in RULES:
            try:
                v = float(fn(r))
            except (KeyError, TypeError):
                continue
            raw = "ACTION" if v >= act else "WARNING" if v >= warn else "NORMAL"
            if self._hold(rid, raw):
                findings.append({"rule": rid, "title": title, "value": round(v, 2), "unit": unit,
                                 "warning_limit": warn, "action_limit": act, "level": raw})
        if model_health is not None:
            raw = "ACTION" if model_health < MODEL_ACTION else "WARNING" if model_health < MODEL_WARN else "NORMAL"
            if self._hold("model_health", raw):
                findings.append({"rule": "model_health", "title": "Trained model health", "value": round(model_health, 1),
                                 "unit": "%", "warning_limit": MODEL_WARN, "action_limit": MODEL_ACTION, "level": raw})
        if r.get("mode") == "TRIPPED":
            findings.append({"rule": "trip", "title": "Compressor safety trip", "value": r.get("trip_reason") or "",
                             "unit": "", "level": "ACTION"})
        return findings

    def process(self, r, model_health=None):
        with self.lock:
            quality = self._quality(r)
            findings = [] if quality else self._rules(r, model_health)
            raw = max((f["level"] for f in findings), key=LEVELS.index, default="NORMAL")
            if LEVELS.index(raw) >= LEVELS.index(self.level):
                self.level, self.clear_count = raw, 0
            else:
                self.clear_count += 1
                if self.clear_count >= 15:
                    self.level, self.clear_count = raw, 0
            return {"status": "live", "level": self.level, "findings": findings, "quality": quality,
                    "vibration_zone": iso_zone(r.get("vibration_mm_s", 0.0))}


detector = Detector()
