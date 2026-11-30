"""Fault knowledge base for an oil-injected screw compressor and the rules that link evidence to faults.

Each fault lists: a plain explanation, the allowed self-fix actions in the order to try them,
the repair steps for a technician, the spare part to look for, the skill needed and how to judge
whether a self-fix worked. Part prices come only from a live seller search.
"""

from .edge.sanitize import num

RATED_RPM, RATED_PRESSURE, RATED_CURRENT = 1460.0, 7.5, 68.0

FAULTS = {
    "cooling": {
        "title": "Cooling is not keeping up",
        "explain": "The oil and the compressed air are running hotter than this machine normally does. "
                   "Either the cooler fins are blocked with dust or the cooling fan is not moving enough air.",
        "self_fix": ["main_fan", "booster_fan", "lower_pressure"],
        "followup_after_fix": True,
        "followup": "Clean the oil cooler fins and check the main cooling fan within the next few days.",
        "steps": ["Stop the compressor at the next idle window and isolate power (lock out).",
                  "Wait 10 minutes for the oil to cool and the system pressure to drop to zero.",
                  "Inspect the cooler fins and blow them clean with compressed air from the fan side.",
                  "Check the main fan motor turns freely and draws normal current.",
                  "Restart and confirm discharge temperature settles below 90 °C within 20 minutes."],
        "part": {"name": "Cooler fin cleaning kit or cooling fan motor", "query": "screw air compressor oil cooler fan motor 37 kW"},
        "skill": "mechanic", "repair_hours": 2,
        "verify": ("discharge_temp_c", "<", 95.0),
        "twin_repair": ["cooler_fouling", "main_fan_failure"],
    },
    "lubrication": {
        "title": "Oil supply to the airend is low",
        "explain": "The air leaving the screw element is much hotter than the oil going in. That happens "
                   "when too little oil reaches the screws, usually because the oil level is low.",
        "self_fix": ["aux_oil_pump"],
        "followup_after_fix": True,
        "followup": "Top up the compressor oil and look for oil leaks.",
        "steps": ["Stop the compressor and release the system pressure to zero.",
                  "Check the oil level in the separator sight glass.",
                  "Top up with the same grade of screw compressor oil to the middle of the glass.",
                  "Look for leaks at hoses, the oil filter and the separator drain.",
                  "Restart and check discharge temperature returns to normal."],
        "part": {"name": "Screw compressor oil 20 L (ISO VG 46)", "query": "screw compressor oil ISO VG 46 20 litre"},
        "skill": "mechanic", "repair_hours": 1,
        "verify": ("discharge_temp_c", "<", 95.0),
        "twin_repair": ["oil_low"],
    },
    "bearing": {
        "title": "Drive-end bearing is wearing",
        "explain": "The vibration has a sharp knocking pattern (high kurtosis and envelope) that comes from "
                   "damage on a rolling bearing. It gets worse over time and no setting can fix it.",
        "self_fix": [],
        "steps": ["Plan a stop. Isolate power and release the pressure.",
                  "Remove the coupling guard and the coupling.",
                  "Pull the drive-end bearing and check the shaft seat for wear.",
                  "Fit the new bearing with the correct grease quantity.",
                  "Realign the coupling, refit the guard and run for 30 minutes to confirm vibration is in zone A."],
        "part": {"name": "SKF 6313 deep groove ball bearing", "query": "SKF 6313 bearing price"},
        "skill": "mechanic", "repair_hours": 6,
        "twin_repair": ["bearing_wear"],
    },
    "misalignment": {
        "title": "Motor and airend are out of alignment",
        "explain": "Vibration at twice the running speed has risen. That is the typical sign of a shifted "
                   "coupling between the motor and the screw element.",
        "self_fix": [],
        "steps": ["Stop and isolate the compressor.",
                  "Check the coupling spider element for wear or cracks.",
                  "Realign motor and airend with a dial gauge or laser tool.",
                  "Tighten the motor foundation bolts and recheck vibration after restart."],
        "part": {"name": "Jaw coupling spider element", "query": "jaw coupling spider element compressor"},
        "skill": "mechanic", "repair_hours": 3,
        "twin_repair": ["misalignment"],
    },
    "unbalance": {
        "title": "Rotating unbalance",
        "explain": "Vibration at the running speed itself has gone up while the speed is normal. A loose "
                   "part, dirt on the fan or a damaged coupling usually causes this.",
        "self_fix": [],
        "steps": ["Stop and isolate the compressor.",
                  "Check the motor fan, coupling and pulley for dirt, damage or loose bolts.",
                  "Tighten all foundation and coupling bolts.",
                  "Restart and confirm vibration is back in zone A or B."],
        "part": {"name": "Coupling bolts and anti-vibration mounts", "query": "anti vibration mount for air compressor"},
        "skill": "mechanic", "repair_hours": 2,
        "twin_repair": [],
    },
    "overspeed": {
        "title": "Running faster than the airend rating",
        "explain": "The drive is turning the compressor much faster than its rated 1460 rpm. That raises "
                   "vibration, current and wear quickly.",
        "self_fix": ["reduce_speed"],
        "followup_after_fix": False,
        "steps": ["Return the drive speed setpoint to 1460 rpm.",
                  "Ask who changed the setpoint and why, and lock the drive parameters."],
        "part": None, "skill": "electrician", "repair_hours": 0.5,
        "verify": ("rpm", "<", 1700.0),
        "twin_repair": [],
    },
    "overpressure": {
        "title": "Pressure is above the safe working range",
        "explain": "The receiver pressure is close to the safety valve setting. The machine works harder, "
                   "runs hotter and can trip.",
        "self_fix": ["lower_pressure"],
        "followup_after_fix": False,
        "steps": ["Set the unload pressure back to 7.5 bar.",
                  "Check the pressure switch and the inlet valve close properly at unload."],
        "part": None, "skill": "mechanic", "repair_hours": 0.5,
        "verify": ("pressure_bar", "<", 9.0),
        "twin_repair": [],
    },
    "motor_overload": {
        "title": "Motor is overloaded",
        "explain": "The motor is drawing more current than its rating, so its overload relay is heating up "
                   "and will trip the machine if this continues.",
        "self_fix": ["lower_pressure", "reduce_speed"],
        "followup_after_fix": False,
        "steps": ["Reduce the load: lower pressure setpoint or speed.",
                  "Check the supply voltage at the motor terminals.",
                  "If current stays high at normal settings, have the motor winding insulation tested."],
        "part": None, "skill": "electrician", "repair_hours": 1,
        "verify": ("current_ratio", "<", 1.02),
        "twin_repair": [],
    },
    "supply": {
        "title": "Electrical supply problem",
        "explain": "The supply voltage is outside the safe band or the three phases are not equal. The "
                   "motor heats up faster and its insulation ages sooner.",
        "self_fix": [],
        "steps": ["Measure the voltage between all three phases at the main switch.",
                  "Tighten loose terminals in the starter and the main switch.",
                  "If the grid voltage itself is off, contact the electricity board or fit a stabiliser."],
        "part": {"name": "Three phase voltage monitoring relay", "query": "three phase voltage monitoring relay"},
        "skill": "electrician", "repair_hours": 1,
        "twin_repair": [],
    },
    "filter": {
        "title": "Inlet air filter is clogged",
        "explain": "The pressure drop across the air filter has risen, so less air gets in and the machine "
                   "has to stay loaded longer for the same air.",
        "self_fix": [],
        "steps": ["Stop the compressor at an idle window.",
                  "Replace the inlet air filter element.",
                  "Clean the filter housing and check the inlet valve is not sticking."],
        "part": {"name": "Air filter element for 37 kW screw compressor", "query": "air filter element 37 kW screw compressor"},
        "skill": "mechanic", "repair_hours": 0.5,
        "twin_repair": ["filter_clog"],
    },
    "air_leak": {
        "title": "Compressed air leak",
        "explain": "The compressor stays loaded almost all the time although the filter is clean. Air is "
                   "escaping from the network, which wastes power every hour.",
        "self_fix": [],
        "steps": ["Walk the air network during a quiet time and listen for hissing.",
                  "Spray soap water on joints, hoses and quick couplers.",
                  "Replace leaking hoses and fittings."],
        "part": {"name": "Pneumatic hose and fittings kit", "query": "pneumatic hose fittings kit industrial"},
        "skill": "mechanic", "repair_hours": 2,
        "twin_repair": ["air_leak"],
    },
    "unknown": {
        "title": "Unusual behaviour",
        "explain": "Several signals are moving together in a way this machine has not shown before, but no "
                   "safety limit is crossed. A technician should take a look.",
        "self_fix": [],
        "steps": ["Listen to the machine and check for new noise, smell or leaks.",
                  "Compare the readings with the last service report."],
        "part": None, "skill": "mechanic", "repair_hours": 1,
        "twin_repair": [],
    },
}

TRIP_TO_FAULT = {"high discharge temperature": "cooling", "overpressure": "overpressure",
                 "motor overload relay": "motor_overload", "supply undervoltage": "supply",
                 "motor winding over temperature": "motor_overload"}


# ------------------------------------------------------------------ self-fix actions
# Each action: label, whether it applies now, the actuator command, and how to undo it.
def _lower_pressure(acts, fault):
    cur = acts.get("unload_pressure_bar", RATED_PRESSURE)
    target = RATED_PRESSURE if fault == "overpressure" else cur - 0.5
    return {"unload_pressure_bar": round(max(6.5, min(target, cur)), 1)}


def _reduce_speed(acts, fault):
    cur = acts.get("speed_rpm", RATED_RPM)
    target = RATED_RPM if cur > RATED_RPM else cur * 0.9
    return {"speed_rpm": round(max(0.9 * RATED_RPM, target))}


ACTIONS = {
    "main_fan": {"label": "Switch the main cooling fan on",
                 "applies": lambda a, f: not a.get("main_fan", True),
                 "command": lambda a, f: {"main_fan": True}},
    "booster_fan": {"label": "Run the booster cooling fan at 100 %",
                    "applies": lambda a, f: a.get("booster_fan_pct", 0) < 100,
                    "command": lambda a, f: {"booster_fan_pct": 100}},
    "aux_oil_pump": {"label": "Start the auxiliary oil pump",
                     "applies": lambda a, f: not a.get("aux_oil_pump", False),
                     "command": lambda a, f: {"aux_oil_pump": True}},
    "lower_pressure": {"label": "Lower the unload pressure setpoint",
                       "applies": lambda a, f: a.get("unload_pressure_bar", RATED_PRESSURE) > 6.6,
                       "command": _lower_pressure},
    "reduce_speed": {"label": "Bring the drive speed down",
                     "applies": lambda a, f: a.get("speed_rpm", RATED_RPM) > 0.92 * RATED_RPM,
                     "command": _reduce_speed},
}


def rollback_command(action, before):
    keys = {"main_fan": "main_fan", "booster_fan": "booster_fan_pct", "aux_oil_pump": "aux_oil_pump",
            "lower_pressure": "unload_pressure_bar", "reduce_speed": "speed_rpm"}
    k = keys[action]
    return {k: before.get(k)}


# ------------------------------------------------------------------ diagnosis
def diagnose(r, detection, baseline_mu):
    """Rank fault hypotheses from rule findings, ML drivers and the readings. Returns a list."""
    rules = {f["rule"] for f in detection.get("findings", [])}
    drivers = set()
    mu = baseline_mu or {}
    acts = r.get("actuators") or {}
    bands = r.get("vib_bands_mm_s") or {}
    x1, x2, brg = bands.get("x1", 0), bands.get("x2", 0), bands.get("bearing", 0)
    rise = num(r, 'discharge_temp_c') - num(r, 'oil_temp_c')
    base_rise = (mu.get("discharge_temp_c", 0) - mu.get("oil_rise_c", 0) - num(r, 'ambient_c')) if mu else 12.0
    scores = {}

    def add(fid, score, why):
        s, ev = scores.get(fid, (0.0, []))
        scores[fid] = (max(s, score), ev + [why])

    if r.get("mode") == "TRIPPED":
        fid = TRIP_TO_FAULT.get(r.get("trip_reason") or "", "unknown")
        add(fid, 1.0, f"The compressor tripped on {r.get('trip_reason')}.")
    hot = rules & {"oil_temp", "discharge_temp"} or drivers & {"oil_rise_c", "discharge_temp_c"}
    if hot:
        if rise - base_rise > 6:
            add("lubrication", 0.88, f"Discharge air is {rise:.0f} °C hotter than the oil, normally about {base_rise:.0f} °C.")
        else:
            add("cooling", 0.85, f"Oil {num(r, 'oil_temp_c'):.0f} °C and discharge {num(r, 'discharge_temp_c'):.0f} °C are above normal.")
    if not acts.get("main_fan", True):
        add("cooling", 0.95, "The main cooling fan is switched off.")
    if rules & {"kurtosis", "envelope"} or drivers & {"kurtosis", "envelope_g", "vib_bearing"}:
        add("bearing", 0.9, f"Kurtosis {num(r, 'kurtosis'):.1f} and bearing envelope {num(r, 'envelope_g'):.2f} g show impacts from a bearing.")
    vib_up = "vibration" in rules or drivers & {"vibration_mm_s", "vib_x1", "vib_x2"}
    if vib_up or "vib_x2" in drivers:
        if x2 > 1.5 and x2 >= max(x1 * 0.8, brg):
            add("misalignment", 0.85, f"Vibration at twice running speed is {x2:.1f} mm/s.")
        elif brg >= max(x1, x2) and brg > 1.0:
            add("bearing", 0.8, f"Bearing band vibration {brg:.1f} mm/s is the largest part of the vibration.")
        elif num(r, 'rpm') > 1.15 * RATED_RPM:
            add("overspeed", 0.85, f"Vibration rose with speed at {num(r, 'rpm'):.0f} rpm.")
        else:
            add("unbalance", 0.75, f"Vibration at running speed is {x1:.1f} mm/s at a normal speed.")
    if "speed" in rules or ("rpm" in drivers and num(r, 'rpm') > 1.15 * RATED_RPM):
        add("overspeed", 0.92, f"Speed is {num(r, 'rpm'):.0f} rpm against a rating of 1460 rpm.")
    if "pressure" in rules or ("pressure_bar" in drivers and num(r, 'pressure_bar') > 9):
        add("overpressure", 0.9, f"Pressure reached {num(r, 'pressure_bar'):.1f} bar.")
    if rules & {"current", "overload_relay"}:
        add("motor_overload", 0.8, f"Motor current is {num(r, 'current_avg'):.0f} A against a rating of 68 A.")
    if rules & {"voltage_dev", "voltage_imbalance"} or drivers & {"voltage_avg", "voltage_imbalance_pct"}:
        add("supply", 0.9, f"Supply is {num(r, 'voltage_avg'):.0f} V with {num(r, 'voltage_imbalance_pct'):.1f} % imbalance.")
    if "inlet_dp" in rules or "inlet_dp_mbar" in drivers:
        add("filter", 0.9, f"Filter pressure drop is {num(r, 'inlet_dp_mbar'):.0f} mbar.")
    if "duty" in rules and num(r, 'inlet_dp_mbar') < 40:
        add("air_leak", 0.7, f"Loaded {num(r, 'duty_pct'):.0f} % of the time with a clean filter.")
    if "model_health" in rules and not scores:
        f = next(x for x in detection["findings"] if x["rule"] == "model_health")
        add("unknown", 0.5, f"The trained model puts machine health at {f['value']}% while no single limit is crossed.")
    ranked = sorted(({"fault_id": k, "score": round(v[0], 2), "evidence": v[1]} for k, v in scores.items()),
                    key=lambda x: -x["score"])
    return ranked


def verify_value(r, key):
    if key == "current_ratio":
        return num(r, 'current_avg') / RATED_CURRENT
    return num(r, key)
