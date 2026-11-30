"""Thread-safe wrapper around the compressor physics engine.

The live loop advances the engine once a second while agent threads move actuators, so every call
goes through one lock.
"""
import threading
from collections import deque

from .engine import MachineEngine


class TwinService:
    def __init__(self):
        self.engine = MachineEngine()
        self.lock = threading.Lock()
        self.history = deque(maxlen=600)

    def tick(self):
        with self.lock:
            reading = self.engine.tick()
            self.history.append(reading)
            return reading

    def last(self):
        with self.lock:
            return self.engine.last_reading()

    def recent(self, limit=300):
        with self.lock:
            return list(self.history)[-max(1, min(limit, 600)):]

    def set_actuators(self, source="operator", **values):
        with self.lock:
            applied, rejected = self.engine.set_actuators(source=source, **values)
            return applied, rejected, dict(self.engine.act)

    def set_env(self, **values):
        with self.lock:
            return self.engine.set_env(**values)

    def repair(self, name, source="technician"):
        with self.lock:
            self.engine.repair(name, source)
            return dict(self.engine.faults)

    def describe(self):
        with self.lock:
            return self.engine.describe()

    def events(self, limit=50):
        with self.lock:
            return self.engine.events[-max(1, min(limit, 200)):]


twin = TwinService()
