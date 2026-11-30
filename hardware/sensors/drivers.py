"""Drivers for the retrofit sensor kit on a Raspberry Pi 5.

Hardware libraries are imported inside each class, so the edge agent also runs on a laptop with the
digital twin as its source (python edge_agent.py --source twin).
"""
import glob
import math
import struct
import threading
import time

import numpy as np


class ADXL345:
    """3-axis accelerometer on I2C, read through its 32-sample FIFO in stream mode."""
    RATE = {3200: 0x0F, 1600: 0x0E, 800: 0x0D, 400: 0x0C, 200: 0x0B, 100: 0x0A}
    AXIS = {"x": 0, "y": 1, "z": 2}

    def __init__(self, bus=1, address=0x53, rate_hz=1600, axis="z"):
        from smbus2 import SMBus
        if rate_hz not in self.RATE:
            raise ValueError(f"ADXL345 rate must be one of {sorted(self.RATE)}")
        self.bus, self.addr, self.fs, self.axis = SMBus(bus), address, rate_hz, self.AXIS[axis]
        if self.bus.read_byte_data(address, 0x00) != 0xE5:
            raise RuntimeError("ADXL345 not found on the I2C bus")
        self.bus.write_byte_data(address, 0x2D, 0x00)             # standby while configuring
        self.bus.write_byte_data(address, 0x31, 0x0B)             # full resolution, +-16 g
        self.bus.write_byte_data(address, 0x2C, self.RATE[rate_hz])
        self.bus.write_byte_data(address, 0x38, 0x80 | 16)        # FIFO stream mode, watermark 16
        self.bus.write_byte_data(address, 0x2D, 0x08)             # measure

    def capture(self, seconds):
        """Samples of the chosen axis in g for about `seconds`."""
        want, out = int(self.fs * seconds), []
        deadline = time.monotonic() + 3 * seconds
        while len(out) < want and time.monotonic() < deadline:
            entries = self.bus.read_byte_data(self.addr, 0x39) & 0x3F
            if not entries:
                time.sleep(0.002)
                continue
            for _ in range(entries):
                raw = self.bus.read_i2c_block_data(self.addr, 0x32, 6)
                out.append(struct.unpack("<hhh", bytes(raw))[self.axis] * 0.0039)   # 3.9 mg per LSB
        if len(out) < want // 2:
            raise RuntimeError("ADXL345 delivered too few samples")
        return np.array(out)


class MAX31865:
    """PT100 RTD converter on SPI. Returns degrees C from the Callendar-Van Dusen equation (T >= 0 C)."""
    A, B = 3.9083e-3, -5.775e-7

    def __init__(self, bus, device, rref=430.0, r0=100.0, wires=3):
        import spidev
        self.spi = spidev.SpiDev()
        self.spi.open(bus, device)
        self.spi.max_speed_hz, self.spi.mode = 500_000, 1
        self.rref, self.r0 = rref, r0
        # Vbias on, auto conversion, 2/4 or 3 wire, clear faults, 50 Hz mains filter
        self.config = 0x80 | 0x40 | (0x10 if wires == 3 else 0) | 0x02 | 0x01
        self.spi.xfer2([0x80, self.config])
        time.sleep(0.07)

    def read_c(self):
        hi, lo = self.spi.xfer2([0x01, 0x00, 0x00])[1:]
        raw = (hi << 8) | lo
        if raw & 1:
            self.spi.xfer2([0x80, self.config])                    # clear the fault for the next read
            raise RuntimeError("PT100 fault (open or shorted probe)")
        r = (raw >> 1) * self.rref / 32768.0
        return (-self.A + math.sqrt(self.A ** 2 - 4 * self.B * (1 - r / self.r0))) / (2 * self.B)


class ADS1115:
    """16-bit ADC on I2C, single-ended, +-4.096 V range, used for 4-20 mA loops."""

    def __init__(self, bus=1, address=0x48):
        from smbus2 import SMBus
        self.bus, self.addr, self.lock = SMBus(bus), address, threading.Lock()

    def volts(self, channel):
        cfg = 0x8000 | ((0x4 + channel) << 12) | (0x1 << 9) | 0x0100 | (0x4 << 5) | 0x0003
        with self.lock:
            self.bus.write_i2c_block_data(self.addr, 0x01, [cfg >> 8, cfg & 0xFF])
            time.sleep(0.01)
            raw = self.bus.read_i2c_block_data(self.addr, 0x00, 2)
        return struct.unpack(">h", bytes(raw))[0] * 4.096 / 32768.0


def loop_4_20(volts, shunt_ohm, lo, hi):
    ma = volts / shunt_ohm * 1000.0
    if ma < 3.6:
        raise RuntimeError(f"4-20 mA loop open ({ma:.1f} mA)")
    return lo + (min(ma, 20.5) - 4.0) / 16.0 * (hi - lo)


class EnergyMeter:
    """3-phase Modbus RTU meter. Registers are 32-bit big-endian floats (input registers)."""

    def __init__(self, port, baud, unit, voltage_regs, current_regs, power_reg):
        from pymodbus.client import ModbusSerialClient
        self.client = ModbusSerialClient(port=port, baudrate=baud, bytesize=8, parity="N", stopbits=1, timeout=1)
        self.unit, self.v_regs, self.i_regs, self.p_reg = unit, voltage_regs, current_regs, power_reg

    def _float(self, address):
        try:
            rr = self.client.read_input_registers(address, count=2, device_id=self.unit)
        except TypeError:                                          # pymodbus before 3.10
            rr = self.client.read_input_registers(address, count=2, slave=self.unit)
        if rr.isError():
            raise RuntimeError(f"Modbus error at register {address:#06x}")
        return struct.unpack(">f", struct.pack(">HH", *rr.registers))[0]

    def read(self):
        if not self.client.connected and not self.client.connect():
            raise RuntimeError("energy meter not reachable on the RS485 link")
        volts = [self._float(r) for r in self.v_regs]
        amps = [self._float(r) for r in self.i_regs]
        return volts, amps, self._float(self.p_reg) / 1000.0


class Tachometer:
    """Pulse counter on a GPIO pin. Speed comes from the pulses counted since the last read."""

    def __init__(self, gpio, pulses_per_rev=1):
        from gpiozero import DigitalInputDevice
        self.dev = DigitalInputDevice(gpio, pull_up=True)
        self.ppr, self.count, self.lock = max(1, pulses_per_rev), 0, threading.Lock()
        self.dev.when_activated = self._pulse
        self.t_last = time.monotonic()

    def _pulse(self):
        with self.lock:
            self.count += 1

    def rpm(self):
        now = time.monotonic()
        with self.lock:
            n, self.count = self.count, 0
        dt, self.t_last = now - self.t_last, now
        return n / self.ppr / max(dt, 1e-3) * 60.0


def ds18b20_c():
    """Ambient temperature from the first DS18B20 on the 1-Wire bus."""
    paths = glob.glob("/sys/bus/w1/devices/28-*/temperature")
    if paths:
        with open(paths[0]) as f:
            return int(f.read().strip()) / 1000.0
    paths = glob.glob("/sys/bus/w1/devices/28-*/w1_slave")
    if not paths:
        raise RuntimeError("no DS18B20 found")
    with open(paths[0]) as f:
        lines = f.read().splitlines()
    if not lines or not lines[0].endswith("YES"):
        raise RuntimeError("DS18B20 CRC error")
    return int(lines[1].split("t=")[1]) / 1000.0
