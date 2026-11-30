"""Turns the sensor kit into one reading per second, in the same format the digital twin produces.

A sensor that fails gives None for its values instead of a made-up number. The edge detection then
reports it as a sensor problem and does not raise machine alarms from it.
"""
import json
import logging
import time

from . import drivers
from .vibration import features

log = logging.getLogger("sensors")
BPFO_PER_REV = 3.08          # outer race defect frequency of a 6313 bearing, in orders


class _Guard:
    """Calls a sensor and logs its failure once until it recovers."""

    def __init__(self):
        self.failed = set()

    def __call__(self, name, fn, *args):
        try:
            value = fn(*args)
            if name in self.failed:
                log.info("%s is back", name)
                self.failed.discard(name)
            return value
        except Exception as e:  # noqa: BLE001
            if name not in self.failed:
                log.warning("%s not available: %s", name, e)
                self.failed.add(name)
            return None


def _open(name, factory):
    try:
        return factory()
    except Exception as e:  # noqa: BLE001
        log.warning("%s not connected: %s", name, e)
        return None


def _bus_dev(text):
    bus, dev = (int(x) for x in text.split("."))
    return bus, dev


class MachineReader:
    """Reads the real compressor through the retrofit kit."""

    def __init__(self, cfg, outputs):
        self.cfg, self.outputs, self.guard = cfg, outputs, _Guard()
        self.accel = _open("ADXL345", lambda: drivers.ADXL345(cfg.i2c_bus, cfg.adxl345_address, cfg.vib_sample_hz,
                                                               cfg.vib_axis))
        self.rtd = {k: _open(f"PT100 {k}", lambda s=s: drivers.MAX31865(*_bus_dev(s), cfg.rtd_rref, 100.0, cfg.rtd_wires))
                    for k, s in (("oil_temp_c", cfg.rtd_oil), ("discharge_temp_c", cfg.rtd_discharge),
                                 ("winding_temp_c", cfg.rtd_winding))}
        self.adc = _open("ADS1115", lambda: drivers.ADS1115(cfg.i2c_bus, cfg.ads1115_address))
        regs = lambda s: [int(x, 0) for x in s.split(",")]  # noqa: E731
        self.meter = _open("energy meter", lambda: drivers.EnergyMeter(
            cfg.modbus_port, cfg.modbus_baud, cfg.modbus_unit, regs(cfg.reg_voltage_ll), regs(cfg.reg_current),
            cfg.reg_power_w))
        self.tach = _open("tachometer", lambda: drivers.Tachometer(cfg.tach_gpio, cfg.pulses_per_rev))
        self.state = self._load_state()
        self.duty, self.overload_heat, self.last_mode, self.t_prev = 0.6, 0.0, "STOPPED", time.monotonic()

    # ------------------------------------------------------------ run hours survive a reboot
    def _load_state(self):
        try:
            return json.loads(self.cfg.state_path.read_text())
        except (FileNotFoundError, ValueError):
            return {"run_hours": self.cfg.run_hours_at_install, "load_cycles": 0}

    def _save_state(self):
        self.cfg.state_path.write_text(json.dumps(self.state))

    # ------------------------------------------------------------ one reading
    def read(self):
        c, g = self.cfg, self.guard
        now = time.monotonic()
        dt, self.t_prev = now - self.t_prev, now

        rpm = g("tachometer", self.tach.rpm) if self.tach else None
        elec = g("energy meter", self.meter.read) if self.meter else None
        volts, amps, kw = elec if elec else (None, None, None)
        temps = {k: (g(f"PT100 {k}", dev.read_c) if dev else None) for k, dev in self.rtd.items()}
        pressure = inlet_dp = None
        if self.adc:
            pressure = g("pressure", lambda: drivers.loop_4_20(self.adc.volts(c.pressure_channel), c.shunt_ohm, 0.0,
                                                              c.pressure_range_bar))
            if c.inlet_dp_channel >= 0:
                inlet_dp = g("filter dP", lambda: drivers.loop_4_20(self.adc.volts(c.inlet_dp_channel), c.shunt_ohm,
                                                                   0.0, c.inlet_dp_range_mbar))
        ambient = g("DS18B20", drivers.ds18b20_c)

        # operating mode from the motor current and power, as the compressor controller would see it
        i_avg = sum(amps) / 3 if amps else None
        if i_avg is not None:
            mode = "STOPPED" if i_avg < 0.08 * c.rated_current_a else \
                "LOADED" if (kw or 0) >= 0.55 * c.rated_power_kw else "UNLOADED"
        else:
            mode = "STOPPED" if (rpm or 0) < 100 else "LOADED"
        if mode == "LOADED" and self.last_mode == "UNLOADED":
            self.state["load_cycles"] += 1
        if mode in ("LOADED", "UNLOADED"):
            self.state["run_hours"] += dt / 3600.0
        self.duty += ((1.0 if mode == "LOADED" else 0.0) - self.duty) * min(1.0, dt / 300.0)
        self.last_mode = mode
        if int(now) % 60 == 0:
            self._save_state()

        # motor overload relay model, the same thermal rule the compressor's relay follows
        ratio = (i_avg or 0.0) / c.rated_current_a
        self.overload_heat = self.overload_heat + (ratio ** 2 - 1.0) * dt if ratio > 1.05 else \
            max(0.0, self.overload_heat - 0.5 * dt)

        shaft_hz = (rpm or c.rated_rpm) / 60.0
        vib = None
        if self.accel and mode != "STOPPED":
            samples = g("ADXL345", self.accel.capture, c.vib_window_s)
            vib = g("vibration features", features, samples, self.accel.fs, shaft_hz, c.line_hz) \
                if samples is not None else None
        elif mode == "STOPPED":
            vib = {"rms": 0.05, "x1": 0.0, "x2": 0.0, "bearing": 0.0, "mesh": 0.0, "electrical": 0.0,
                   "kurtosis": 3.0, "crest": 3.0, "envelope_g": 0.02}

        r1 = lambda x, n=1: None if x is None else round(float(x), n)  # noqa: E731
        return {
            "timestamp": round(time.time(), 3), "mode": mode, "trip_reason": None,
            "voltage_v": [r1(v) for v in volts] if volts else None,
            "current_a": [r1(a) for a in amps] if amps else None,
            "power_kw": r1(kw, 2), "rpm": r1(rpm, 0),
            "pressure_bar": r1(pressure, 2), "inlet_dp_mbar": r1(inlet_dp), "flow_m3min": None,
            "duty_pct": r1(100 * self.duty), "load_cycles": self.state["load_cycles"],
            "oil_temp_c": r1(temps["oil_temp_c"]), "discharge_temp_c": r1(temps["discharge_temp_c"]),
            "winding_temp_c": r1(temps["winding_temp_c"]), "ambient_c": r1(ambient),
            "vibration_mm_s": r1(vib["rms"], 2) if vib else None,
            "vib_bands_mm_s": {k: r1(vib[k], 2) for k in ("x1", "x2", "bearing", "mesh", "electrical")} if vib else {},
            "kurtosis": r1(vib["kurtosis"], 2) if vib else None,
            "crest_factor": r1(vib["crest"], 2) if vib else None,
            "envelope_g": r1(vib["envelope_g"], 2) if vib else None,
            "bpfo_hz": r1(BPFO_PER_REV * shaft_hz),
            "actuators": {**self.outputs.state, "unload_pressure_bar": c.unload_pressure_bar, "speed_rpm": c.rated_rpm},
            "run_hours": r1(self.state["run_hours"]),
            "controller_warnings": [],
            "overload_relay_pct": r1(100 * self.overload_heat / 60.0),
        }

    def apply(self, values):
        return self.outputs.apply(values)


class TwinReader:
    """Bench test without sensors: the backend's digital twin plays the compressor."""

    def __init__(self, outputs):
        from app.twin.engine import MachineEngine
        self.engine, self.outputs = MachineEngine(), outputs

    def read(self):
        return self.engine.tick()

    def apply(self, values):
        applied, rejected = self.engine.set_actuators(source="agent", **values)
        self.outputs.apply(values)
        return applied, rejected
