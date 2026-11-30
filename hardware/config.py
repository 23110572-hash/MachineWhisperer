"""Edge node settings, read from hardware/.env on the Raspberry Pi. Every value has a default."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")


def _s(key, default=""):
    return os.environ.get(key, default).strip()


def _i(key, default):
    try:
        return int(_s(key, str(default)), 0)
    except ValueError:
        return default


def _f(key, default):
    try:
        return float(_s(key, str(default)))
    except ValueError:
        return default


def _b(key, default):
    return _s(key, str(default)).lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class EdgeConfig:
    # ---- identity and cloud link
    device_id: str = _s("DEVICE_ID", "pi-ac-01")
    cloud_url: str = _s("CLOUD_URL").rstrip("/")         # the backend on Render
    device_token: str = _s("EDGE_DEVICE_TOKEN")
    sync_batch: int = _i("SYNC_BATCH", 120)
    max_buffer: int = _i("MAX_BUFFER", 50_000)            # about 14 h of readings while offline
    buffer_path: Path = HERE / "data" / "buffer.db"
    state_path: Path = HERE / "data" / "state.json"

    # ---- vibration: ADXL345 on I2C, magnetic mount on the airend drive-end bearing housing
    i2c_bus: int = _i("I2C_BUS", 1)
    adxl345_address: int = _i("ADXL345_ADDRESS", 0x53)
    vib_axis: str = _s("VIB_AXIS", "z").lower()           # radial axis of the bearing
    vib_sample_hz: int = _i("VIB_SAMPLE_HZ", 1600)
    vib_window_s: float = _f("VIB_WINDOW_S", 0.6)

    # ---- temperatures: PT100 probes on MAX31865 boards (SPI bus.device), ambient on DS18B20
    rtd_oil: str = _s("RTD_OIL", "0.0")
    rtd_discharge: str = _s("RTD_DISCHARGE", "0.1")
    rtd_winding: str = _s("RTD_WINDING", "1.0")
    rtd_rref: float = _f("RTD_RREF", 430.0)
    rtd_wires: int = _i("RTD_WIRES", 3)

    # ---- pressure: 4-20 mA transmitters read by an ADS1115 through a shunt resistor
    ads1115_address: int = _i("ADS1115_ADDRESS", 0x48)
    shunt_ohm: float = _f("SHUNT_OHM", 165.0)
    pressure_channel: int = _i("PRESSURE_CHANNEL", 0)
    pressure_range_bar: float = _f("PRESSURE_RANGE_BAR", 16.0)
    inlet_dp_channel: int = _i("INLET_DP_CHANNEL", -1)    # -1 when no filter differential sensor is fitted
    inlet_dp_range_mbar: float = _f("INLET_DP_RANGE_MBAR", 100.0)

    # ---- electrical: 3-phase Modbus RTU energy meter (register map of an Eastron SDM630 by default)
    modbus_port: str = _s("MODBUS_PORT", "/dev/ttyUSB0")
    modbus_baud: int = _i("MODBUS_BAUD", 9600)
    modbus_unit: int = _i("MODBUS_UNIT", 1)
    reg_voltage_ll: str = _s("REG_VOLTAGE_LL", "0x00C8,0x00CA,0x00CC")
    reg_current: str = _s("REG_CURRENT", "0x0006,0x0008,0x000A")
    reg_power_w: int = _i("REG_POWER_W", 0x0034)

    # ---- speed: Hall or optical sensor on the coupling, pulses per revolution
    tach_gpio: int = _i("TACH_GPIO", 17)
    pulses_per_rev: int = _i("PULSES_PER_REV", 1)

    # ---- outputs: relays the agents may switch, local alarm
    booster_fan_gpio: int = _i("BOOSTER_FAN_GPIO", 23)
    aux_oil_pump_gpio: int = _i("AUX_OIL_PUMP_GPIO", 24)
    main_fan_gpio: int = _i("MAIN_FAN_GPIO", -1)          # -1: the compressor controller keeps the main fan
    relay_active_high: bool = _b("RELAY_ACTIVE_HIGH", True)
    led_gpio: int = _i("ALARM_LED_GPIO", 27)
    buzzer_gpio: int = _i("ALARM_BUZZER_GPIO", 22)

    # ---- machine data
    rated_current_a: float = _f("RATED_CURRENT_A", 68.0)
    rated_power_kw: float = _f("RATED_POWER_KW", 39.6)    # electrical input at full load
    unload_pressure_bar: float = _f("UNLOAD_PRESSURE_BAR", 7.5)
    rated_rpm: float = _f("RATED_RPM", 1460.0)
    line_hz: float = _f("LINE_HZ", 50.0)
    run_hours_at_install: float = _f("RUN_HOURS_AT_INSTALL", 0.0)
    bearing_hours_since_replacement: int = _i("BEARING_HOURS_SINCE_REPLACEMENT", 6000)
    work_hours: str = _s("WORK_HOURS", "09-19")


cfg = EdgeConfig()
cfg.buffer_path.parent.mkdir(parents=True, exist_ok=True)
