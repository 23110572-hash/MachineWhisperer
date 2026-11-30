"""Relays the agents may switch, and the local alarm next to the machine.

Only the booster fan, the auxiliary oil pump and (if wired) a main fan override are connected.
Starting and stopping the compressor stays with its own control panel.
"""
import logging

log = logging.getLogger("outputs")


class Outputs:
    def __init__(self, cfg, hardware=True):
        self.state = {"main_fan": True, "booster_fan_pct": 0.0, "aux_oil_pump": False}
        self.relays, self.led, self.buzzer = {}, None, None
        if not hardware:
            return
        try:
            from gpiozero import LED, Buzzer, OutputDevice
        except ImportError:
            log.warning("gpiozero not installed: relays and alarm are disabled")
            return
        for key, pin in (("booster_fan_pct", cfg.booster_fan_gpio), ("aux_oil_pump", cfg.aux_oil_pump_gpio),
                         ("main_fan", cfg.main_fan_gpio)):
            if pin >= 0:
                self.relays[key] = OutputDevice(pin, active_high=cfg.relay_active_high, initial_value=False)
        if "main_fan" in self.relays:
            self.relays["main_fan"].on()
        self.led = LED(cfg.led_gpio) if cfg.led_gpio >= 0 else None
        self.buzzer = Buzzer(cfg.buzzer_gpio) if cfg.buzzer_gpio >= 0 else None

    def apply(self, values):
        """Apply a command from the cloud agents. Returns (applied, rejected)."""
        applied, rejected = {}, {}
        for key, value in values.items():
            relay = self.relays.get(key)
            if key not in self.state:
                rejected[key] = "not an edge actuator"
                continue
            on = bool(value) if key != "booster_fan_pct" else float(value) > 0
            if relay is not None:
                relay.on() if on else relay.off()
            elif self.relays:                       # hardware mode but this relay is not wired
                rejected[key] = "relay not wired"
                continue
            self.state[key] = (100.0 if on else 0.0) if key == "booster_fan_pct" else on
            applied[key] = self.state[key]
            log.info("actuator %s -> %s", key, self.state[key])
        return applied, rejected

    def alarm(self, level):
        if self.led:
            self.led.blink(0.25, 0.25) if level == "ACTION" else self.led.on() if level == "WARNING" else self.led.off()
        if self.buzzer:
            self.buzzer.beep(0.2, 2.0) if level == "ACTION" else self.buzzer.off()
