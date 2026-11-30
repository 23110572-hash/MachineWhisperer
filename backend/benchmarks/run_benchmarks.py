"""Benchmarks for the edge pipeline (sanitize -> LSTM RUL -> detection) on the compressor digital twin.

Each scenario starts a fresh twin, runs it healthy for a warm-up, then applies one change and steps
simulated time. It records when detection first reaches WARNING and ACTION, and when the compressor's
own safety trip would have stopped it. "Lead time" is how much earlier MachineWhisperer warned.

Fault injection here is a test tool only. The web app has no fault buttons.

Run from backend/:   .venv\\Scripts\\python.exe benchmarks\\run_benchmarks.py
Writes benchmarks/results.json and prints a table.
"""
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from app.edge.detection import Detector          # noqa: E402
from app.edge.lstm_rul import LstmRul           # noqa: E402
from app.edge.sanitize import sanitize          # noqa: E402
from app.twin.engine import MachineEngine       # noqa: E402

WARMUP_S = 180


def step(engine, seconds):
    n = max(1, int(seconds / 0.25))
    for _ in range(n):
        engine._step(seconds / n)
    return engine._reading(time.time())


def run(name, change, duration_s, dt=1.0, failure=None):
    """change(engine) applies the problem. failure(engine) says when the machine has failed."""
    engine, det, rul = MachineEngine(seed=7), Detector(), LstmRul()
    timings = []

    def one(seconds):
        raw = step(engine, seconds)
        t0 = time.perf_counter()
        r = sanitize(raw)
        out = rul.update(r)
        d = det.process(r, out.get("health_pct"))
        timings.append((time.perf_counter() - t0) * 1000)
        return raw, d, out

    for _ in range(WARMUP_S):
        one(1.0)
    health_before = rul.health
    change(engine)
    res = {"scenario": name, "warning_s": None, "action_s": None, "trip_s": None, "failure_s": None,
           "first_rules": [], "false_alarms": 0}
    t, last_level = 0.0, "NORMAL"
    while t < duration_s:
        raw, d, out = one(dt)
        t += dt
        lvl = d["level"]
        if lvl in ("WARNING", "ACTION") and last_level not in ("WARNING", "ACTION"):
            res["false_alarms"] += 1
        if lvl in ("WARNING", "ACTION") and res["warning_s"] is None:
            res["warning_s"] = t
            res["first_rules"] = sorted({f["rule"] for f in d["findings"]})
        if lvl == "ACTION" and res["action_s"] is None:
            res["action_s"] = t
        if raw["mode"] == "TRIPPED" and res["trip_s"] is None:
            res["trip_s"] = t
            res["trip_reason"] = raw["trip_reason"]
        if failure and res["failure_s"] is None and failure(engine):
            res["failure_s"] = t
        last_level = lvl
        if res["trip_s"] is not None and t > res["trip_s"] + 30:
            break
    end = res["trip_s"] or res["failure_s"]
    res["lead_time_s"] = (end - res["warning_s"]) if (end is not None and res["warning_s"] is not None) else None
    res["health_before_pct"] = round(100 * health_before, 1) if health_before is not None else None
    res["health_after_pct"] = round(100 * rul.health, 1) if rul.health is not None else None
    res["pipeline_ms_mean"] = round(statistics.mean(timings), 2)
    res["pipeline_ms_p95"] = round(sorted(timings)[int(0.95 * len(timings)) - 1], 2)
    return res


def main():
    def act(**kw):
        return lambda e: e.set_actuators(source="operator", **kw)

    def env(**kw):
        return lambda e: e.set_env(**kw)

    def fault(name, sev, growth=None):
        return lambda e: e.inject_fault(name, sev, growth)

    scenarios = [
        ("Healthy running, 2 h (false alarm check)", lambda e: None, 7200, 1.0, None),
        ("Main cooling fan switched off", act(main_fan=False), 3600, 1.0, None),
        ("Oil cooler fouled (80 %)", fault("cooler_fouling", 0.8), 3600, 1.0, None),
        ("Oil level low (80 %)", fault("oil_low", 0.8), 3600, 1.0, None),
        ("Inlet filter clogged (90 %)", fault("filter_clog", 0.9), 1800, 1.0, None),
        ("Drive speed set to 2600 rpm", act(speed_rpm=2600), 600, 1.0, None),
        ("Supply voltage drops to 340 V", env(supply_voltage=340), 600, 1.0, None),
        ("Bearing wear growing 0.1 per hour", fault("bearing_wear", 0.0, 0.1), 12 * 3600, 10.0,
         lambda e: e.faults["bearing_wear"] >= 1.0),
    ]
    results = []
    for name, change, dur, dt, failure in scenarios:
        t0 = time.time()
        r = run(name, change, dur, dt, failure)
        r["wall_s"] = round(time.time() - t0, 1)
        results.append(r)
        print(f"done: {name} ({r['wall_s']} s)", flush=True)

    (HERE / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    def fmt(s):
        if s is None:
            return "-"
        return f"{s / 3600:.1f} h" if s >= 3600 else f"{s / 60:.1f} min" if s >= 120 else f"{s:.0f} s"

    print()
    print(f"{'Scenario':44} {'Warning':>9} {'Action':>9} {'Trip/fail':>10} {'Lead':>9}  First rules")
    for r in results:
        end = r["trip_s"] or r["failure_s"]
        print(f"{r['scenario'][:44]:44} {fmt(r['warning_s']):>9} {fmt(r['action_s']):>9} {fmt(end):>10} "
              f"{fmt(r['lead_time_s']):>9}  {', '.join(r['first_rules'])}")
    ms = [r["pipeline_ms_mean"] for r in results]
    print(f"\nPipeline time per reading on this computer: mean {statistics.mean(ms):.2f} ms")


if __name__ == "__main__":
    main()
