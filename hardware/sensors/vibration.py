"""Vibration features from one window of accelerometer samples (NumPy only).

velocity RMS      ISO 20816 broadband velocity, 10 Hz to Nyquist, in mm/s (integrated in the frequency domain)
band RMS          1x and 2x running speed, rotor lobe pulsation (4x), electrical (2x line) and bearing band
kurtosis, crest   impulsiveness of the acceleration signal; both rise with rolling bearing damage
envelope          RMS of the demodulated high-frequency band in g, the classic bearing defect indicator
"""
import numpy as np

G = 9.80665


def _band(vel_spec, freqs, lo, hi):
    m = (freqs >= lo) & (freqs < hi)
    return float(np.sqrt(2.0 * np.sum(np.abs(vel_spec[m]) ** 2))) if m.any() else 0.0


def features(accel_g, fs, shaft_hz, line_hz=50.0):
    a = (np.asarray(accel_g, dtype=float) - np.mean(accel_g)) * G          # m/s2, gravity removed
    n = len(a)
    if n < 64:
        raise ValueError("not enough vibration samples")
    spec = np.fft.rfft(a)
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    with np.errstate(divide="ignore", invalid="ignore"):
        vel = np.where(freqs > 0, spec / (2j * np.pi * np.maximum(freqs, 1e-9)), 0)   # m/s
    vel = vel * 1000.0 / n                                                   # mm/s, Parseval scaling
    nyq = fs / 2.0
    shaft = max(shaft_hz, 1.0)
    rms = _band(vel, freqs, 10.0, nyq)
    x1 = _band(vel, freqs, 0.85 * shaft, 1.15 * shaft)
    x2 = _band(vel, freqs, 1.9 * shaft, 2.1 * shaft)
    mesh = _band(vel, freqs, 3.8 * shaft, 4.2 * shaft)
    elec = _band(vel, freqs, 2 * line_hz - 2.0, 2 * line_hz + 2.0)
    bearing = _band(vel, freqs, 2.5 * shaft, 12.0 * shaft)
    bearing = float(np.sqrt(max(0.0, bearing ** 2 - mesh ** 2 - (elec ** 2 if 2 * line_hz < 12 * shaft else 0.0))))

    sd = float(np.std(a)) or 1e-9
    kurtosis = float(np.mean(((a - a.mean()) / sd) ** 4))
    crest = float(np.max(np.abs(a)) / sd)

    # envelope: keep the upper part of the spectrum, build the analytic signal, take its magnitude
    hp = (freqs >= 0.3 * fs) & (freqs < 0.48 * fs)
    analytic = np.zeros(n, dtype=complex)
    band = np.where(hp, spec, 0)
    analytic[: len(band)] = band
    analytic[1: len(band)] *= 2.0
    env = np.abs(np.fft.ifft(analytic))
    envelope_g = float(np.sqrt(np.mean((env - env.mean()) ** 2)) / G)

    return {"rms": rms, "x1": x1, "x2": x2, "bearing": bearing, "mesh": mesh, "electrical": elec,
            "kurtosis": kurtosis, "crest": crest, "envelope_g": envelope_g}
