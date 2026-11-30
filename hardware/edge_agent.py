"""MachineWhisperer edge agent for the Raspberry Pi next to the compressor.

Every second it reads the sensor kit, runs the same detection and LSTM RUL code as the cloud backend
(backend/app/edge), drives the local alarm and stores the result in an offline buffer. A second thread
sends the buffer to the cloud and applies the fan / oil pump commands the agents queued.

    python edge_agent.py                 real sensors (Raspberry Pi)
    python edge_agent.py --source twin   bench test on any computer, the digital twin plays the machine
"""
import argparse
import logging
import signal
import sys
import threading
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"
sys.path.insert(0, str(BACKEND))

from app.edge.detection import Detector      # noqa: E402  shared with the cloud backend
from app.edge.lstm_rul import LstmRul       # noqa: E402
from app.edge.sanitize import sanitize      # noqa: E402

from buffer import Buffer                   # noqa: E402
from config import cfg                      # noqa: E402
from outputs import Outputs                 # noqa: E402

log = logging.getLogger("edge")
COMMAND_MAX_AGE_S = 120          # a fan command queued long ago is not applied after an outage
stop = threading.Event()


def sense_loop(reader, outputs, buffer):
    detector = Detector()
    rul = LstmRul(model_dir=BACKEND / "model", work_hours=cfg.work_hours,
                  bearing_hours_since_replacement=cfg.bearing_hours_since_replacement)
    if rul.error:
        log.error("RUL model: %s", rul.error)
    last_level = None
    while not stop.is_set():
        started = time.monotonic()
        try:
            r = sanitize(reader.read())
            out = rul.update(r)
            det = detector.process(r, out.get("health_pct"))
            outputs.alarm(det["level"])
            buffer.push({"t": time.time(), "reading": r, "detection": det, "rul": out})
            if det["level"] != last_level:
                log.info("level %s %s", det["level"], [f["rule"] for f in det["findings"]] or det["quality"] or "")
                last_level = det["level"]
        except Exception:  # noqa: BLE001 - keep sensing whatever happens
            log.exception("sensing cycle failed")
        stop.wait(max(0.05, 1.0 - (time.monotonic() - started)))


def sync_loop(reader, buffer):
    if not cfg.device_token or not cfg.cloud_url:
        log.warning("CLOUD_URL or EDGE_DEVICE_TOKEN is empty: running offline, readings stay in the local buffer")
    headers = {"Authorization": f"Bearer {cfg.device_token}"}
    url = f"{cfg.cloud_url}/api/edge/ingest"
    backoff, online = 1.0, None
    with httpx.Client(timeout=10.0) as client:
        while not stop.is_set():
            ids, packets = buffer.oldest(cfg.sync_batch)
            if not packets or not cfg.device_token or not cfg.cloud_url:
                stop.wait(1.0)
                continue
            try:
                resp = client.post(url, headers=headers, json={"device_id": cfg.device_id, "packets": packets})
                if resp.status_code in (401, 409, 422, 503):
                    log.error("cloud refused the data (%s): %s", resp.status_code, resp.text[:200])
                    stop.wait(30.0)
                    continue
                resp.raise_for_status()
                buffer.delete(ids)
                for cmd in resp.json().get("commands", []):
                    if time.time() - cmd.get("t", 0) > COMMAND_MAX_AGE_S:
                        log.info("skipped an old command %s", cmd.get("values"))
                        continue
                    applied, rejected = reader.apply(cmd.get("values", {}))
                    log.info("agent command %s applied %s rejected %s", cmd.get("values"), applied, rejected)
                if online is not True:
                    log.info("cloud link up, %d readings waiting", buffer.size())
                online, backoff = True, 1.0
                stop.wait(0.2 if len(packets) == cfg.sync_batch else 1.0)
            except httpx.HTTPError as e:
                if online is not False:
                    log.warning("cloud link down (%s), buffering locally", e)
                online = False
                stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)


def main():
    parser = argparse.ArgumentParser(description="MachineWhisperer Raspberry Pi edge agent")
    parser.add_argument("--source", choices=["sensors", "twin"], default="sensors",
                        help="sensors: the retrofit kit on a Raspberry Pi. twin: bench test with the digital twin.")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(name)s %(levelname)s %(message)s")

    from sensors import MachineReader, TwinReader
    outputs = Outputs(cfg, hardware=args.source == "sensors")
    reader = MachineReader(cfg, outputs) if args.source == "sensors" else TwinReader(outputs)
    buffer = Buffer(cfg.buffer_path, cfg.max_buffer)
    log.info("edge agent %s started, source %s, cloud %s, %d readings buffered",
             cfg.device_id, args.source, cfg.cloud_url, buffer.size())

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    threads = [threading.Thread(target=sense_loop, args=(reader, outputs, buffer), daemon=True),
               threading.Thread(target=sync_loop, args=(reader, buffer), daemon=True)]
    for t in threads:
        t.start()
    while not stop.is_set():
        stop.wait(1.0)
    outputs.alarm("NORMAL")
    log.info("edge agent stopped")


if __name__ == "__main__":
    main()
