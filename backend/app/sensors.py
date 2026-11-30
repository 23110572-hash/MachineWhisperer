"""Where the machine data comes from, and where machine commands go.

SimulatorSource  the digital twin runs inside this backend. The backend also runs detection and RUL
                 on the sanitized readings, exactly as the Raspberry Pi would.
EdgeSource       a Raspberry Pi next to the real compressor reads the sensors, runs detection and the
                 LSTM locally and posts the results to /api/edge/ingest. Agent commands are queued
                 here and handed to the Pi in the reply to its next post.

The agents only see the interface: read the latest data, actuate, and record a technician repair.
"""
import threading
import time
from collections import deque

from .config import settings
from .edge.sanitize import sanitize
from .twin.service import twin

OWNER_ONLY = {"run", "reset_trip"}
# Relays wired on the Raspberry Pi edge node (see hardware/README.md). Set points such as pressure and
# speed stay with the compressor's own controller.
EDGE_ACTUATORS = {"main_fan", "booster_fan_pct", "aux_oil_pump"}


class SimulatorSource:
    kind = "simulator"
    online = True
    last_error = ""

    def tick(self):
        """Advance the twin one step. Returns (raw twin reading, sanitized sensor reading)."""
        raw = twin.tick()
        return raw, sanitize(raw)

    def actuate(self, values, source="agent"):
        applied, rejected, acts = twin.set_actuators(source=source, **values)
        ok = bool(applied) and not rejected
        return ok, {"applied": applied, "rejected": rejected, "actuators": acts}

    def technician_repair(self, fault_names):
        """Prototype only: the twin stands in for the physical repair done by the technician."""
        for name in fault_names:
            twin.repair(name, source="technician")
        return True


class EdgeSource:
    kind = "edge"

    def __init__(self):
        self.lock = threading.Lock()
        self.packet = None
        self.received_at = 0.0
        self.device_id = ""
        self.commands = deque(maxlen=20)
        self.last_error = "waiting for the Raspberry Pi edge node"

    @property
    def online(self):
        return time.time() - self.received_at < settings.edge_offline_seconds

    def ingest(self, device_id, packets):
        """Store the newest packet from the Pi and hand back the queued commands."""
        with self.lock:
            self.packet = packets[-1]
            self.received_at = time.time()
            self.device_id = device_id
            self.last_error = ""
            out = list(self.commands)
            self.commands.clear()
            return out

    def fresh(self):
        with self.lock:
            return self.packet if self.online else None

    def actuate(self, values, source="agent"):
        if OWNER_ONLY & set(values):
            return False, {"error": "A real compressor is started and stopped at its own control panel, "
                                    "not from the cloud. Please do it at the machine."}
        bad = set(values) - EDGE_ACTUATORS
        if bad:
            return False, {"error": f"No relay for {', '.join(sorted(bad))} on the edge node. "
                                    "Change it on the compressor controller."}
        with self.lock:
            self.commands.append({"source": source, "values": values, "t": time.time()})
        return True, {"queued": values, "note": "sent to the edge node with its next sync"}

    def technician_repair(self, fault_names):
        return True          # the technician repairs the real machine


source = SimulatorSource() if settings.sensor_source == "simulator" else EdgeSource()
