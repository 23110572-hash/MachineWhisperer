"""Remaining useful life from the team's trained LSTM model, scaled to this compressor with physics.

Step 1, trained model. The LSTM (backend/model/rul_model.pth) was trained on a large fleet dataset with
voltage ~170 V, rotation ~450 rpm, pressure ~100 and vibration ~40. Each compressor reading is mapped
onto that scale by its distance from the compressor's rated value: a reading at the compressor's alarm
limit lands four training standard deviations from the training mean. The model output on a healthy
training machine is about 1300, so output / 1300 is the machine health (0 to 1).

Step 2, machine physics. The training machines were different, so the model's hours are not this
compressor's hours. The life this compressor can still give comes from the component that wears out
first, the drive-end rolling bearing of the airend:
    ISO 281 modified rating life  L10m = a1 * a_ISO * (10^6 / (60 n)) * (C / P)^3   hours
    a1 = 1 (90 % reliability), a_ISO = 3 for clean, cool oil-injected lubrication, halving for every
    10 °C the oil runs above 75 °C. P grows with the motor load. n is the measured speed.
    remaining physical life = L10m - hours already run on the bearing.

Step 3, combine. Wear speeds up as health falls, so
    RUL running hours = remaining physical life * health^2
and running hours are turned into calendar time with the factory's working hours.

The model is a pure NumPy LSTM, so it runs on a Raspberry Pi without PyTorch or TensorFlow.
"""
import datetime as dt
import pickle
import sys
import warnings
from collections import deque
from pathlib import Path

import numpy as np

DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / "model"
SEQ = 24
HEALTHY_OUTPUT = 1300.0
WORK_DAYS_PER_WEEK = 6

MACHINE = {"volt": (380.0, 9.5), "rotate": (1460.0, 260.0), "pressure": (7.5, 0.875), "vibration": (1.35, 1.44)}
TRAINING = {"volt": (170.8, 15.5), "rotate": (446.6, 52.7), "pressure": (100.9, 11.0), "vibration": (40.4, 5.4)}
COLS = ["volt", "rotate", "pressure", "vibration"]

BEARING_C_KN, BEARING_P_KN = 95.0, 9.5          # drive-end bearing 6313: dynamic rating and rated load
RATED_ELEC_KW = 37.0 / 0.935


def _val(r, key, default):
    """A reading value, or the default when a real sensor did not deliver one (None or NaN)."""
    v = r.get(key)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if np.isfinite(v) else default


MODEL_INPUTS = ("voltage_avg", "rpm", "pressure_bar", "vibration_mm_s")


class LstmRul:
    def __init__(self, model_dir=DEFAULT_MODEL_DIR, work_hours="09-19", bearing_hours_since_replacement=6000,
                 tz=None):
        self.window = deque(maxlen=SEQ)
        self.health = None
        self.physics = None
        self.error = ""
        self.model = self.scaler = None
        self.work_hours = work_hours
        self.bearing_hours = bearing_hours_since_replacement
        self.tz = tz
        self.first_hours = None
        model_dir = Path(model_dir)
        try:
            if str(model_dir) not in sys.path:
                sys.path.insert(0, str(model_dir))      # the pickle needs the pure_lstm module
            with open(model_dir / "rul_model.pth", "rb") as f:
                self.model = pickle.load(f)["model_obj"]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with open(model_dir / "lstm_scaler.pkl", "rb") as f:
                    self.scaler = pickle.load(f)["scaler"]
        except Exception as e:  # noqa: BLE001
            self.error = f"model not loaded: {e}"

    # ------------------------------------------------------------ calendar
    def hours_per_day(self):
        try:
            a, b = (int(x) for x in self.work_hours.split("-"))
            return max(1, b - a)
        except ValueError:
            return 10

    def calendar(self, running_hours):
        """Running hours to years, months and days of factory time, plus the expected date."""
        days = running_hours / self.hours_per_day() * 7 / WORK_DAYS_PER_WEEK
        years = int(days // 365)
        months = int((days - years * 365) // 30.4)
        rest = int(days - years * 365 - months * 30.4)
        today = dt.datetime.now(self.tz).date() if self.tz else dt.date.today()
        until = today + dt.timedelta(days=days)
        return {"years": years, "months": months, "days": rest, "calendar_days": round(days),
                "until": until.isoformat(), "until_text": until.strftime("%d %b %Y")}

    # ------------------------------------------------------------ model
    @staticmethod
    def _to_training_scale(r):
        raw = {"volt": _val(r, "voltage_avg", 0.0), "rotate": _val(r, "rpm", 0.0),
               "pressure": _val(r, "pressure_bar", 0.0), "vibration": _val(r, "vibration_mm_s", 0.0)}
        return [TRAINING[c][0] + (raw[c] - MACHINE[c][0]) / MACHINE[c][1] * TRAINING[c][1] for c in COLS]

    def _model_health(self):
        w = np.array(self.window)
        feats = []
        for i in range(len(COLS)):
            col = w[:, i]
            feats += [col, np.full(SEQ, col.mean()), np.full(SEQ, max(float(col.std()), 1e-6))]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            y = float(self.model.forward(self.scaler.transform(np.column_stack(feats))))
        return max(0.0, min(1.0, y / HEALTHY_OUTPUT))

    def _bearing_life(self, r):
        rpm = max(_val(r, "rpm", 0.0), 1.0)
        load = max(0.0, min(1.6, _val(r, "power_kw", RATED_ELEC_KW * 0.8) / RATED_ELEC_KW))
        p_kn = BEARING_P_KN * (0.6 + 0.4 * load)
        a_iso = max(0.3, min(3.0, 3.0 / 2 ** ((_val(r, "oil_temp_c", 75.0) - 75.0) / 10.0)))
        l10m = a_iso * 1e6 / (60.0 * rpm) * (BEARING_C_KN / p_kn) ** 3
        run_hours = _val(r, "run_hours", 0.0)
        if self.first_hours is None:
            self.first_hours = run_hours
        used = self.bearing_hours + (run_hours - self.first_hours)
        return {"l10m_hours": round(l10m), "a_iso": round(a_iso, 2), "bearing_hours_used": round(used),
                "remaining_hours": max(0.0, l10m - used)}

    def reset_bearing(self, run_hours_now):
        """A new bearing was fitted: its used hours start again from zero."""
        self.bearing_hours, self.first_hours, self.physics = 0, run_hours_now, None

    def update(self, r):
        out = {"source": "trained LSTM + ISO 281 physics", "health_pct": None, "rul_hours": None,
               "calendar": None, "physics": None, "text": "", "error": self.error}
        if self.model is None:
            out["text"] = "The trained RUL model could not be loaded."
            return out
        running = r.get("mode") in ("LOADED", "UNLOADED")
        if running and any(_val(r, k, None) is None for k in MODEL_INPUTS):
            out["text"] = "A sensor the model needs is not reporting. RUL resumes when it is back."
            running = False
        if running:
            self.window.append(self._to_training_scale(r))
            phys = self._bearing_life(r)
            self.physics = phys if self.physics is None else {
                **phys, "remaining_hours": 0.9 * self.physics["remaining_hours"] + 0.1 * phys["remaining_hours"]}
            if len(self.window) == SEQ:
                h = self._model_health()
                self.health = h if self.health is None else 0.3 * h + 0.7 * self.health
        if self.health is None or self.physics is None:
            out["text"] = (out["text"] or ("Reading the machine: the model needs 24 readings." if running
                                           else "The machine is not running."))
            return out
        rul_h = self.physics["remaining_hours"] * self.health ** 2
        cal = self.calendar(rul_h)
        out.update({"health_pct": round(self.health * 100, 1), "rul_hours": round(rul_h),
                    "calendar": cal, "physics": {**self.physics, "remaining_hours": round(self.physics["remaining_hours"])},
                    "text": f"About {cal['years']} years {cal['months']} months {cal['days']} days of useful life left "
                            f"(until {cal['until_text']}, {rul_h:,.0f} running hours). Machine health "
                            f"{self.health * 100:.0f}% from the trained model."})
        return out
