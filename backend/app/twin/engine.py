"""
Digital twin of an oil-injected rotary screw air compressor (37 kW class).

Every sensor value comes out of the physics in this file. Nothing is typed in
directly. The operator changes the environment (supply voltage, room
temperature, plant air demand), the agents change actuators (fans, oil pump,
pressure band) and the demo injects faults. Each fault changes the physics, so
the sensors show the signature a real fault would show.

A self-fix (for example switching on the booster fan) only eases the effect of
a fault. The fault itself is removed only by repair(), which stands for a
technician doing the job.
"""
import math
import random
import time

PROFILE = {
    "name": "Oil-injected rotary screw air compressor",
    "model_class": "37 kW, 380 V 3-phase 50 Hz, 4-pole, variable speed drive",
    "rated_power_kw": 37.0,          # motor shaft rating
    "rated_voltage": 380.0,
    "rated_current": 68.0,
    "rated_efficiency": 0.935,       # IE3
    "line_frequency": 50.0,
    "poles": 4,
    "rated_slip": 0.027,             # 1460 rpm at full load
    "rated_flow_m3min": 6.8,         # free air delivery at rated pressure
    "rated_pressure_bar": 7.5,
    "max_pressure_bar": 12.5,        # safety valve lifts here
    "system_volume_m3": 1.0,         # 500 L receiver plus pipework
    "unloaded_power_frac": 0.25,     # running unloaded still takes about a quarter of full power
    "oil_thermal_mass_kj_k": 170.0,  # 20 L oil plus airend and separator metal
    "cooler_ua_kw_k": 0.75,          # clean oil cooler with the main fan running
    "thermostat_open_c": 71.0,       # oil bypasses the cooler below this
    "motor_thermal_tau_s": 900.0,
    "winding_rise_rated_k": 80.0,    # class F insulation, class B rise
    "insulation_class_c": 155.0,
    "bearing_c_kn": 95.0,            # drive-end bearing dynamic load rating C
    "bearing_p_kn": 9.5,             # equivalent bearing load at rated pressure
    "bearing_exponent": 3.0,         # ISO 281: 3 for ball bearings
    "cooler_fan_rpm": 1420.0,
    "has_vfd": True,                 # speed set by a variable speed drive
    "max_speed_rpm": 3000.0,
    # ISO 20816-3 group 2 (15 to 300 kW), flexible mounting: A/B, B/C, C/D boundaries
    "vib_zone_limits_mm_s": [2.3, 4.5, 7.1],
}

P_ATM = 1.013  # bar absolute
SYNC_RPM = 120.0 * PROFILE["line_frequency"] / PROFILE["poles"]  # 1500 rpm

# Faults the demo can inject. Severity runs from 0 (healthy) to 1 (severe).
FAULTS = {
    "cooler_fouling": "Oil cooler fins clogged with dust. Cooling capacity falls and oil runs hot.",
    "main_fan_failure": "Main cooling fan motor has failed. Almost no air crosses the cooler.",
    "filter_clog": "Inlet air filter clogged. Less air is drawn in so the machine stays loaded longer.",
    "bearing_wear": "Drive-end bearing wearing out. Bearing band vibration and kurtosis rise and it grows over time.",
    "oil_low": "Oil level low. Less oil reaches the airend so it runs hotter and bearings wear faster.",
    "air_leak": "Leak in the air network. Pressure falls faster and the machine loads more often.",
    "misalignment": "Motor and airend coupling misaligned. Vibration at twice running speed rises.",
}

# Actuators and their safe limits. The edge agents may only move these.
ACTUATOR_LIMITS = {
    "main_fan": (False, True),
    "booster_fan_pct": (0.0, 100.0),
    "aux_oil_pump": (False, True),
    "unload_pressure_bar": (4.0, 13.0),
    "speed_rpm": (300.0, 3000.0),
    "load_band_bar": (0.5, 1.5),
}
# Commands that stop or start production. Agents are never allowed to send these.
OWNER_ONLY = {"run", "reset_trip"}

TRIP_LIMITS = {
    "discharge_temp_c": 110.0,
    "winding_temp_c": 150.0,
    "overpressure_bar": 12.0,
    "undervoltage_frac": 0.85,
    "overload_pickup_frac": 1.05,   # thermal relay starts heating above this current
    "overload_heat_limit": 60.0,    # about 90 s at 130 % current, 20 s at 200 %
}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _ln_life_factor(temp_c, ref_c):
    """Arrhenius rule of thumb: life halves for every 10 K above the reference."""
    return 2.0 ** ((temp_c - ref_c) / 10.0)


class MachineEngine:
    """Physics model of the compressor plus its own built-in controller."""

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.p = PROFILE
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self):
        # environment, set by the operator in the twin UI
        self.env = {"supply_voltage": 380.0, "voltage_imbalance_pct": 0.5,
                    "ambient_c": 32.0, "air_demand_pct": 65.0, "unbalance_mm_s": 0.0}
        # actuators, moved by the controller, the operator or the agents
        self.act = {"run": True, "main_fan": True, "booster_fan_pct": 0.0,
                    "aux_oil_pump": False, "unload_pressure_bar": 7.5, "load_band_bar": 1.0,
                    "speed_rpm": 1460.0}
        self.faults = {k: 0.0 for k in FAULTS}
        self.bearing_growth_per_hour = 0.0   # progressive bearing damage after injection
        self.time_scale = 1.0                # simulated seconds per real second

        self.mode = "STOPPED"                # STOPPED STARTING UNLOADED LOADED TRIPPED
        self.trip_reason = None
        self.mode_timer = 0.0
        self.pressure = 6.8                  # bar gauge
        # the machine has already been running in the shift, so it starts at operating temperature
        self.oil_c = 72.0
        self.discharge_c = 82.0
        self.winding_c = self.env["ambient_c"] + 50.0
        self.rpm = 0.0
        self.shaft_kw = self.elec_kw = self.amps = self.load_frac = 0.0
        self.q_in = self.q_demand = self.q_leak = self.cooler_kw = 0.0
        self.v_ratio, self.suction, self.wear = 1.0, P_ATM, 0.0
        self.airflow, self.oil_flow, self.duty = 1.12, 1.0, 0.6
        self.overload_heat = 0.0

        self.sim_seconds = 0.0
        self.run_hours = 18_420.0            # an ageing second-hand machine
        self.loaded_hours = 13_950.0
        self.load_cycles = 0
        self.bearing_life_used = 0.62        # fraction of ISO 281 L10 life already used
        self.oil_hours = 1_150.0             # hours on the current oil fill
        self.insulation_life_used = 0.31
        self.loaded_seconds_window = []      # (sim time, loaded?) for the duty cycle
        self.events = []
        self._last_real = time.time()
        self._last_reading = {}
        self._log("info", "Machine reset: 18,420 running hours, all faults cleared")

    def _log(self, level, text, source="twin"):
        self.events.append({"t": round(self.sim_seconds, 1), "wall": round(time.time(), 2),
                            "level": level, "source": source, "text": text})
        self.events = self.events[-200:]

    # ------------------------------------------------------------------ commands
    def set_env(self, **kw):
        limits = {"supply_voltage": (0.0, 440.0), "voltage_imbalance_pct": (0.0, 6.0),
                  "ambient_c": (5.0, 50.0), "air_demand_pct": (0.0, 120.0),
                  "unbalance_mm_s": (0.0, 10.0)}
        for k, v in kw.items():
            if v is None or k not in limits:
                continue
            self.env[k] = _clamp(float(v), *limits[k])
        return dict(self.env)

    def set_actuators(self, source="operator", **kw):
        """Move actuators. Returns (applied, rejected) so callers can see what happened."""
        applied, rejected = {}, {}
        for k, v in kw.items():
            if v is None:
                continue
            if k in OWNER_ONLY:
                if source == "agent":
                    rejected[k] = "owner approval required"
                    continue
                if k == "run":
                    self.act["run"] = bool(v)
                    applied[k] = bool(v)
                    self._log("warn" if not v else "info",
                              f"{'Start' if v else 'Stop'} command", source)
                elif k == "reset_trip" and v:
                    if self.mode == "TRIPPED":
                        self._log("info", f"Trip reset ({self.trip_reason})", source)
                        self.mode, self.trip_reason = "STOPPED", None
                        applied[k] = True
                continue
            if k not in ACTUATOR_LIMITS:
                rejected[k] = "unknown actuator"
                continue
            lo, hi = ACTUATOR_LIMITS[k]
            new = bool(v) if isinstance(lo, bool) else _clamp(float(v), lo, hi)
            if new != self.act[k]:
                self._log("action", f"{k} set to {new}", source)
            self.act[k] = new
            applied[k] = new
        return applied, rejected

    def inject_fault(self, name, severity, growth_per_hour=None, source="operator"):
        if name not in FAULTS:
            raise ValueError(f"unknown fault {name}")
        self.faults[name] = _clamp(float(severity), 0.0, 1.0)
        if name == "bearing_wear" and growth_per_hour is not None:
            self.bearing_growth_per_hour = max(0.0, float(growth_per_hour))
        self._log("fault", f"Fault {name} set to {self.faults[name]:.2f}", source)

    def repair(self, name, source="technician"):
        """A technician fixed it. This is the only way a fault goes away."""
        names = list(FAULTS) if name == "all" else [name]
        for n in names:
            if n not in FAULTS:
                raise ValueError(f"unknown fault {n}")
            self.faults[n] = 0.0
            if n == "bearing_wear":
                self.bearing_growth_per_hour = 0.0
                self.bearing_life_used = 0.0      # new bearing fitted
            if n == "oil_low":
                self.oil_hours = 0.0              # topped up and changed
        self._log("repair", f"Repaired {name}", source)

    def set_time_scale(self, scale):
        self.time_scale = _clamp(float(scale), 1.0, 600.0)
        return self.time_scale

    # ------------------------------------------------------------------ physics
    def _trip(self, reason):
        if self.mode != "TRIPPED":
            self.mode, self.trip_reason = "TRIPPED", reason
            self._log("trip", f"Safety trip: {reason}", "controller")

    def _controller(self, dt):
        """The compressor's own load/unload controller and start sequence."""
        p, a = self.p, self.act
        load_at = a["unload_pressure_bar"] - a["load_band_bar"]
        if self.mode == "TRIPPED":
            return
        if not a["run"]:
            if self.mode != "STOPPED":
                self.mode = "STOPPED"
            return
        if self.mode == "STOPPED":
            self.mode, self.mode_timer = "STARTING", 0.0
            self._log("info", "Drive start", "controller")
            return
        self.mode_timer += dt
        if self.mode == "STARTING" and self.mode_timer >= 8.0:
            self.mode, self.mode_timer = "UNLOADED", 0.0
        elif self.mode == "UNLOADED" and self.pressure < load_at:
            self.mode, self.mode_timer = "LOADED", 0.0
            self.load_cycles += 1
        elif self.mode == "LOADED" and self.pressure >= a["unload_pressure_bar"]:
            self.mode, self.mode_timer = "UNLOADED", 0.0
        if self.env["supply_voltage"] < TRIP_LIMITS["undervoltage_frac"] * p["rated_voltage"]:
            self._trip("supply undervoltage")

    def _bearing_severity(self):
        natural = _clamp((self.bearing_life_used - 0.9) * 2.0, 0.0, 1.0)
        return max(self.faults["bearing_wear"], natural)

    def _mechanics(self, dt):
        """Shaft power, motor speed, current and air flow for one sub-step."""
        p, f, env = self.p, self.faults, self.env
        running = self.mode in ("STARTING", "LOADED", "UNLOADED")
        v_ratio = max(env["supply_voltage"], 1.0) / p["rated_voltage"]
        dp_in = 0.12 * f["filter_clog"]                   # inlet pressure drop in bar
        suction = P_ATM - dp_in
        wear = self._bearing_severity()

        def lift(pg):                                     # adiabatic work term
            return ((pg + suction) / suction) ** 0.2857 - 1.0
        speed = self.rpm / 1460.0                         # power of a screw airend follows its speed
        if self.mode == "LOADED":
            air_kw = 0.97 * p["rated_power_kw"] * lift(self.pressure) / lift(p["rated_pressure_bar"])
            air_kw *= suction / P_ATM * speed               # thinner suction air means less mass flow
        elif self.mode == "UNLOADED":
            air_kw = p["unloaded_power_frac"] * p["rated_power_kw"] * speed
        elif self.mode == "STARTING":
            air_kw = 0.15 * p["rated_power_kw"]
        else:
            air_kw = 0.0
        losses = (2.2 * wear ** 2 + 0.8 * f["misalignment"] + 0.6 * f["oil_low"]) * max(speed, 0.2) if running else 0.0
        self.shaft_kw = air_kw + losses
        load = self.shaft_kw / p["rated_power_kw"]

        # the drive holds the set speed; slip that the drive cannot correct grows with load
        # and falls with the square of the supply voltage
        if running and self.mode != "STARTING":
            slip = _clamp(p["rated_slip"] * load / v_ratio ** 2, 0.002, 0.2)
            target = self.act["speed_rpm"] * (1.0 - 0.25 * slip)
            self.rpm += (target - self.rpm) * min(1.0, dt / 1.5)    # drive ramp
        elif self.mode == "STARTING":
            self.rpm += (min(self.act["speed_rpm"], 1460.0) - self.rpm) * min(1.0, dt / 2.5)
        else:
            self.rpm *= math.exp(-dt / 3.0)
            if self.rpm < 1.0:
                self.rpm = 0.0

        # electrical side
        eff = p["rated_efficiency"] - 0.05 * (1.0 - min(load, 1.0)) ** 2 - 0.03 * max(0.0, load - 1.0)
        pf = 0.2 + 0.66 * math.sqrt(_clamp(load, 0.0, 1.2))
        if running and self.shaft_kw > 0:
            amps = self.shaft_kw / eff * 1000.0 / (math.sqrt(3) * env["supply_voltage"] * pf)
        else:
            amps = 0.0
        if self.mode == "STARTING":                       # soft start through the drive
            amps = p["rated_current"] * (0.4 + 0.6 * min(self.mode_timer / 8.0, 1.0))
        self.amps = amps
        self.elec_kw = self.shaft_kw / eff if running else 0.0
        self.load_frac = load
        self.v_ratio = v_ratio
        self.suction = suction
        self.wear = wear

    def _air_system(self, dt):
        """Receiver pressure from air in minus plant demand, leaks and the safety valve."""
        p, f = self.p, self.faults
        abs_ratio = (self.pressure + P_ATM) / (p["rated_pressure_bar"] + P_ATM)
        q_in = 0.0
        if self.mode == "LOADED":
            hot_loss = 1.0 - 0.002 * max(0.0, self.discharge_c - 85.0)   # hot airend leaks back more
            q_in = p["rated_flow_m3min"] * (self.rpm / 1460.0) * (self.suction / P_ATM) * hot_loss
        q_demand = p["rated_flow_m3min"] * self.env["air_demand_pct"] / 100.0 * math.sqrt(max(abs_ratio, 0.0))
        q_leak = 1.6 * f["air_leak"] * math.sqrt(max(abs_ratio, 0.0))
        q_valve = 2.0 * p["rated_flow_m3min"] if self.pressure > p["max_pressure_bar"] else 0.0
        if self.pressure <= 0.05:
            q_demand = q_leak = 0.0
        self.q_in, self.q_demand, self.q_leak = q_in, q_demand, q_leak
        dp = (q_in - q_demand - q_leak - q_valve) / 60.0 * P_ATM / p["system_volume_m3"] * dt
        self.pressure = max(0.0, self.pressure + dp)

    def _cooling(self):
        """Oil cooler conductance in kW/K from fans, fouling and oil circulation."""
        p, f, a = self.p, self.faults, self.act
        running = self.mode in ("STARTING", "LOADED", "UNLOADED")
        main = (1.0 - f["main_fan_failure"]) if (a["main_fan"] and running) else 0.0
        booster = 0.5 * a["booster_fan_pct"] / 100.0      # extra fan adds up to half the main airflow
        airflow = 0.12 + main + booster                    # 0.12 is natural convection
        oil_flow = 1.0 - 0.55 * f["oil_low"] * (0.45 if a["aux_oil_pump"] else 1.0)
        ua = p["cooler_ua_kw_k"] * (1.0 - 0.65 * f["cooler_fouling"])
        ua *= (airflow / 1.12) ** 0.6 * oil_flow ** 0.3     # convection scales with air speed^0.6
        self.airflow, self.oil_flow = airflow, oil_flow
        return ua

    def _thermal(self, dt):
        p, env = self.p, self.env
        running = self.mode in ("STARTING", "LOADED", "UNLOADED")
        amb = env["ambient_c"]
        ua = self._cooling()
        thermostat = _clamp((self.oil_c - 66.0) / 10.0, 0.08, 1.0)   # bypass below 66 C, open by 76 C
        heat_in = 0.88 * self.shaft_kw if running else 0.0           # most compression heat goes to the oil
        heat_out = ua * thermostat * (self.oil_c - amb) + 0.03 * (self.oil_c - amb)
        self.oil_c += (heat_in - heat_out) / p["oil_thermal_mass_kj_k"] * dt
        self.cooler_kw = heat_out

        if self.mode == "LOADED":
            rise = 14.0 * self.load_frac / max(self.oil_flow, 0.3) * (1.0 + 0.8 * (P_ATM - self.suction))
        elif running:
            rise = 4.0
        else:
            rise = 0.0
        self.discharge_c += (self.oil_c + rise - self.discharge_c) * min(1.0, dt / 20.0)

        # motor winding: copper loss follows current squared, phase imbalance adds heat (NEMA MG1)
        imb = env["voltage_imbalance_pct"]
        i_ratio = self.amps / p["rated_current"]
        target = amb + p["winding_rise_rated_k"] * i_ratio ** 2 * (1.0 + 2.0 * imb ** 2 / 100.0)
        if not running:
            target = amb
        tau = p["motor_thermal_tau_s"] * (1.0 if running else 2.0)
        self.winding_c += (target - self.winding_c) * min(1.0, dt / tau)

    def _ageing(self, dt):
        """Life consumed by the bearing, the oil and the motor insulation."""
        p, f = self.p, self.faults
        hours = dt / 3600.0
        if self.mode in ("LOADED", "UNLOADED"):
            self.run_hours += hours
            self.oil_hours += hours * _ln_life_factor(self.oil_c, 80.0)
            # ISO 281: L10h = 10^6 / (60 n) * (C / P)^p, worse when oil is hot or short
            load_kn = p["bearing_p_kn"] * (0.6 + 0.4 * min(self.load_frac, 1.3)) * (1 + 0.5 * f["misalignment"])
            l10h = 1e6 / (60.0 * max(self.rpm, 1.0)) * (p["bearing_c_kn"] / load_kn) ** p["bearing_exponent"]
            a_factor = _clamp(1.0 / _ln_life_factor(self.oil_c, 75.0), 0.1, 2.0) / (1.0 + 3.0 * f["oil_low"])
            self.bearing_life_used += hours / (l10h * a_factor)
            hotspot = self.winding_c + 10.0
            self.insulation_life_used += hours / (20_000.0 / _ln_life_factor(hotspot, p["insulation_class_c"]))
        if self.mode == "LOADED":
            self.loaded_hours += hours
        if self.bearing_growth_per_hour > 0 and self.mode != "STOPPED":
            f["bearing_wear"] = min(1.0, f["bearing_wear"] + self.bearing_growth_per_hour * hours)
        loaded = 1.0 if self.mode == "LOADED" else 0.0
        self.duty += (loaded - self.duty) * min(1.0, dt / 300.0)

    def _protection(self, dt):
        """Built-in safety trips. They act on their own exactly as on a real compressor."""
        if self.mode == "TRIPPED":
            return
        if self.discharge_c > TRIP_LIMITS["discharge_temp_c"]:
            self._trip("high discharge temperature")
        elif self.winding_c > TRIP_LIMITS["winding_temp_c"]:
            self._trip("motor winding over temperature")
        elif self.pressure > TRIP_LIMITS["overpressure_bar"]:
            self._trip("overpressure")
        r = self.amps / self.p["rated_current"]
        if self.mode in ("LOADED", "UNLOADED") and r > TRIP_LIMITS["overload_pickup_frac"]:
            self.overload_heat += (r * r - 1.0) * dt
            if self.overload_heat > TRIP_LIMITS["overload_heat_limit"]:
                self._trip("motor overload relay")
        else:
            self.overload_heat = max(0.0, self.overload_heat - 0.5 * dt)

    def _step(self, dt):
        self._controller(dt)
        self._mechanics(dt)
        self._air_system(dt)
        self._thermal(dt)
        self._ageing(dt)
        self._protection(dt)
        self.sim_seconds += dt

    # ------------------------------------------------------------------ sensors
    def _vibration(self):
        """Velocity RMS bands in mm/s (ISO 20816) plus bearing condition indicators."""
        f, n = self.faults, self.rpm / 1460.0
        if self.rpm < 20:
            return {"rms": 0.05, "x1": 0.0, "x2": 0.0, "bearing": 0.0, "mesh": 0.0,
                    "electrical": 0.0, "kurtosis": 3.0, "crest": 3.0, "envelope_g": 0.02}
        w, g = self.wear, self.rng.gauss
        x1 = (1.15 * (1.0 + 0.15 * f["misalignment"]) + self.env["unbalance_mm_s"]) * n ** 2   # unbalance
        x2 = (0.35 + 4.2 * f["misalignment"]) * n ** 2                     # misalignment
        brg = (0.25 + 6.5 * w ** 2 + 1.2 * f["oil_low"] * w) * n           # bearing defect band
        mesh = (0.55 if self.mode == "LOADED" else 0.3) * n                # rotor lobe pulsation
        elec = 0.08 + 0.18 * self.env["voltage_imbalance_pct"] + 2.0 * abs(self.v_ratio - 1.0)   # 2x line freq
        bands = {"x1": x1, "x2": x2, "bearing": brg, "mesh": mesh, "electrical": elec}
        bands = {k: max(0.0, v * (1.0 + g(0.0, 0.04))) for k, v in bands.items()}
        rms = math.sqrt(sum(v * v for v in bands.values()))
        bands.update({
            "rms": rms,
            "kurtosis": max(2.5, 3.0 + 5.5 * w ** 1.5 + g(0.0, 0.15)),
            "crest": 3.1 + 2.5 * w + g(0.0, 0.08),
            "envelope_g": max(0.0, 0.2 + 4.0 * w ** 2 + g(0.0, 0.02)),
        })
        return bands

    def _iso_zone(self, rms):
        a, b, c = self.p["vib_zone_limits_mm_s"]
        return "A" if rms <= a else "B" if rms <= b else "C" if rms <= c else "D"

    def tick(self):
        """Advance the simulation to the current wall time and return one sensor reading."""
        now = time.time()
        real_dt = _clamp(now - self._last_real, 0.05, 2.0)
        self._last_real = now
        sim_dt = real_dt * self.time_scale
        steps = max(1, min(2400, math.ceil(sim_dt / 0.25)))
        for _ in range(steps):
            self._step(sim_dt / steps)
        self._last_reading = self._reading(now)
        return self._last_reading

    def _reading(self, now):
        g, env, p = self.rng.gauss, self.env, self.p
        running = self.mode in ("STARTING", "LOADED", "UNLOADED")
        v = env["supply_voltage"]
        vi = env["voltage_imbalance_pct"] / 100.0
        volts = [v * (1 + vi), v * (1 - vi / 2), v * (1 - vi / 2)]
        ci = min(0.5, 7.0 * vi) if running else 0.0         # current unbalance is 6 to 10 times voltage unbalance
        amps = [self.amps * (1 + ci), self.amps * (1 - ci / 2), self.amps * (1 - ci / 2)]
        vib = self._vibration()
        warnings = []
        if self.discharge_c > 100:
            warnings.append("discharge temperature high")
        if vib["rms"] > p["vib_zone_limits_mm_s"][1]:
            warnings.append("vibration above ISO zone B")
        if self.rpm > 2400:
            warnings.append("speed above airend rating")
        if abs(v - p["rated_voltage"]) > 0.06 * p["rated_voltage"]:
            warnings.append("supply voltage outside plus or minus 6 %")
        if self.pressure > 10.0:
            warnings.append("pressure above 10 bar")
        if self.oil_hours > 4000:
            warnings.append("oil change due")
        r1 = lambda x, n=1: round(x, n)
        reading = {
            "timestamp": round(now, 3),
            "sim_time_s": r1(self.sim_seconds),
            "time_scale": self.time_scale,
            "mode": self.mode,
            "trip_reason": self.trip_reason,
            # electrical
            "voltage_v": [r1(max(0.0, x + g(0, 1.5))) for x in volts],
            "current_a": [r1(max(0.0, x + g(0, 0.3))) if running else 0.0 for x in amps],
            "power_kw": r1(self.elec_kw, 2),
            "rpm": r1(max(0.0, self.rpm + g(0, 1.0)) if self.rpm > 0 else 0.0, 0),
            # process
            "pressure_bar": r1(max(0.0, self.pressure + g(0, 0.02)), 2),
            "flow_m3min": r1(self.q_in, 2),
            # filter differential pressure: clean filter about 15 mbar at full flow
            "inlet_dp_mbar": r1((15.0 + 1000.0 * (P_ATM - self.suction)) * (self.q_in / p["rated_flow_m3min"]) ** 2
                                + (g(0, 0.5) if self.q_in > 0 else 0.0)),
            "demand_m3min": r1(self.q_demand + self.q_leak, 2),
            "duty_pct": r1(100 * self.duty),
            "load_cycles": self.load_cycles,
            # thermal
            "oil_temp_c": r1(self.oil_c + g(0, 0.3)),
            "discharge_temp_c": r1(self.discharge_c + g(0, 0.3)),
            "winding_temp_c": r1(self.winding_c + g(0, 0.4)),
            "ambient_c": r1(env["ambient_c"]),
            "cooler_heat_kw": r1(self.cooler_kw, 2),
            # vibration (ISO 20816 velocity RMS, mm/s)
            "vibration_mm_s": r1(vib["rms"] + g(0, 0.03), 2),
            "vibration_zone": self._iso_zone(vib["rms"]),
            "vib_bands_mm_s": {k: r1(vib[k], 2) for k in ("x1", "x2", "bearing", "mesh", "electrical")},
            "kurtosis": r1(vib["kurtosis"], 2),
            "crest_factor": r1(vib["crest"], 2),
            "envelope_g": r1(vib["envelope_g"], 2),
            "bpfo_hz": r1(3.08 * self.rpm / 60.0),       # outer race defect frequency, 6313 bearing
            # actuators and health
            "actuators": dict(self.act),
            "environment": dict(self.env),
            "faults": {k: r1(v, 3) for k, v in self.faults.items()},
            "run_hours": r1(self.run_hours),
            "loaded_hours": r1(self.loaded_hours),
            "bearing_life_used_pct": r1(100 * self.bearing_life_used),
            "oil_life_used_pct": r1(100 * self.oil_hours / 4000.0),
            "insulation_life_used_pct": r1(100 * self.insulation_life_used, 2),
            "controller_warnings": warnings,
            "overload_relay_pct": r1(100 * self.overload_heat / TRIP_LIMITS["overload_heat_limit"]),
        }
        # short aliases kept for older clients
        reading.update({"volt": r1(sum(reading["voltage_v"]) / 3), "rotate": reading["rpm"],
                        "pressure": reading["pressure_bar"], "vibration": reading["vibration_mm_s"],
                        "temperature": reading["discharge_temp_c"]})
        return reading

    def last_reading(self):
        return self._last_reading or self.tick()

    def describe(self):
        return {"profile": self.p, "faults": FAULTS, "actuator_limits": ACTUATOR_LIMITS,
                "owner_only_commands": sorted(OWNER_ONLY), "trip_limits": TRIP_LIMITS}
