"""Passive monitors: decode a bus from recorded waveforms and check it against the spec.

They only read `Net.history`. They share no code with the device models or the reference
programs, so a misreading of the spec has to be made twice to slip through.
Spec numbers are from docs/protocols/*.md (I2C: NXP UM10204 Rev 7).
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# UART
# ---------------------------------------------------------------------------


@dataclass
class UartFrame:
    t_start: float
    byte: int
    stop_ok: bool
    worst_edge_err: float  # worst edge offset from the nominal bit grid, as a fraction of a bit


def decode_uart(net, baud: float, data_bits: int = 8) -> List[UartFrame]:
    """Decode 8N1 frames from the history of an idle-high line, anchored on each start edge."""
    bit_ns = 1e9 / baud
    times = [t for t, _ in net.history]
    frames: List[UartFrame] = []
    t_search = 0.0
    n_bits = data_bits + 2
    i = 0
    while i < len(net.history):
        t, v = net.history[i]
        if t < t_search or v != 0 or (i > 0 and net.history[i - 1][1] != 1):
            i += 1
            continue
        word = 0
        for k in range(data_bits):
            if net.value_at(t + (k + 1.5) * bit_ns) == 1:
                word |= 1 << k
        stop_ok = net.value_at(t + (data_bits + 1.5) * bit_ns) == 1
        worst = 0.0
        for te, _ in net.history[i + 1 :]:
            if te > t + n_bits * bit_ns:
                break
            frac = ((te - t) / bit_ns) % 1.0
            worst = max(worst, min(frac, 1.0 - frac))
        frames.append(UartFrame(t, word, stop_ok, worst))
        t_search = t + (data_bits + 1.5) * bit_ns
        i += 1
    return frames


# ---------------------------------------------------------------------------
# I2C
# ---------------------------------------------------------------------------

# Minimums in ns, maximum clock rate in Hz. UM10204 Rev 7 Table 11, as copied in docs/protocols/i2c.md.
I2C_LIMITS = {
    "standard": dict(f_max=100e3, hd_sta=4000, low=4700, high=4000, su_sta=4700, su_dat=250, su_sto=4000, buf=4700),
    "fast": dict(f_max=400e3, hd_sta=600, low=1300, high=600, su_sta=600, su_dat=100, su_sto=600, buf=1300),
}


@dataclass
class I2cTransfer:
    """One START ... STOP (repeated STARTs stay inside it). `bytes` holds (value, acked)."""

    bytes: List[Tuple[int, bool]] = field(default_factory=list)
    repeated_starts: int = 0


@dataclass
class I2cResult:
    transfers: List[I2cTransfer]
    violations: List[str]


def check_i2c(scl, sda, mode: str = "standard") -> I2cResult:
    lim = I2C_LIMITS[mode]
    events = sorted(
        [(t, "scl", v) for t, v in scl.history[1:]] + [(t, "sda", v) for t, v in sda.history[1:]],
        key=lambda e: e[0],
    )
    s = {"scl": scl.history[0][1], "sda": sda.history[0][1]}
    viol: List[str] = []
    transfers: List[I2cTransfer] = []
    cur: Optional[I2cTransfer] = None
    nbits = 0
    shift = 0
    t_scl_fall = t_scl_rise = t_prev_rise = t_sda_change = t_start = t_stop = None
    last_was_start = False
    for t, who, v in events:
        old = s[who]
        s[who] = v
        if who == "scl" and v == 0:  # falling
            if t_scl_rise is not None and t - t_scl_rise < lim["high"]:
                viol.append(f"{t:.0f}ns tHIGH {t - t_scl_rise:.0f} < {lim['high']}")
            if last_was_start and t - t_start < lim["hd_sta"]:
                viol.append(f"{t:.0f}ns tHD;STA {t - t_start:.0f} < {lim['hd_sta']}")
            last_was_start = False
            t_scl_fall = t
        elif who == "scl" and v == 1:  # rising
            if t_scl_fall is not None and t - t_scl_fall < lim["low"]:
                viol.append(f"{t:.0f}ns tLOW {t - t_scl_fall:.0f} < {lim['low']}")
            if t_prev_rise is not None and t - t_prev_rise < 1e9 / lim["f_max"]:
                viol.append(f"{t:.0f}ns period {t - t_prev_rise:.0f} < {1e9 / lim['f_max']:.0f}")
            if t_sda_change is not None and s["sda"] is not None and t_scl_fall is not None and t_sda_change > t_scl_fall:
                if t - t_sda_change < lim["su_dat"]:
                    viol.append(f"{t:.0f}ns tSU;DAT {t - t_sda_change:.0f} < {lim['su_dat']}")
            t_prev_rise = t_scl_rise = t
            if cur is not None:
                if nbits < 8:
                    shift = (shift << 1) | (s["sda"] or 0)
                    nbits += 1
                else:  # ack bit
                    cur.bytes.append((shift, s["sda"] == 0))
                    nbits = shift = 0
        else:  # sda changed
            if s["scl"] == 1 and old is not None:
                if v == 0:  # START or repeated START
                    if cur is None:
                        if t_stop is not None and t - t_stop < lim["buf"]:
                            viol.append(f"{t:.0f}ns tBUF {t - t_stop:.0f} < {lim['buf']}")
                        cur = I2cTransfer()
                        transfers.append(cur)
                    else:
                        cur.repeated_starts += 1
                        if t_scl_rise is not None and t - t_scl_rise < lim["su_sta"]:
                            viol.append(f"{t:.0f}ns tSU;STA {t - t_scl_rise:.0f} < {lim['su_sta']}")
                    nbits = shift = 0
                    t_start, last_was_start = t, True
                else:  # STOP
                    if t_scl_rise is not None and t - t_scl_rise < lim["su_sto"]:
                        viol.append(f"{t:.0f}ns tSU;STO {t - t_scl_rise:.0f} < {lim['su_sto']}")
                    cur = None
                    t_stop = t
            t_sda_change = t
    if s["scl"] != 1 or s["sda"] != 1:
        viol.append(f"bus not released at end (SCL={s['scl']}, SDA={s['sda']})")
    return I2cResult(transfers, viol)


# ---------------------------------------------------------------------------
# SPI
# ---------------------------------------------------------------------------


@dataclass
class SpiFrame:
    mosi: bytes
    miso: bytes


@dataclass
class SpiResult:
    frames: List[SpiFrame]
    violations: List[str]


def check_spi(sclk, mosi, miso, cs, cpol: int, cpha: int, min_half_ns: float = 0.0) -> SpiResult:
    """Decode CS-framed transfers; check SCLK idle level, whole bytes, and half-period minimum."""
    sample_level = 1 if (cpol ^ cpha) == 0 else 0  # level after the sampling edge
    viol: List[str] = []
    frames: List[SpiFrame] = []
    edges = [(t, v) for t, v in sclk.history[1:]]
    cs_hist = cs.history
    asserted: List[Tuple[float, float]] = []
    t0 = None
    for t, v in cs_hist:
        if v == 0 and t0 is None:
            t0 = t
        elif v == 1 and t0 is not None:
            asserted.append((t0, t))
            t0 = None
    if t0 is not None:
        viol.append("CS still asserted at end")
    for a, b in asserted:
        if sclk.value_at(a) != cpol:
            viol.append(f"{a:.0f}ns SCLK not at CPOL idle level when CS fell")
        if sclk.value_at(b) != cpol:
            viol.append(f"{b:.0f}ns SCLK not at CPOL idle level when CS rose")
        in_frame = [(t, v) for t, v in edges if a <= t <= b]
        for (t1, _), (t2, _) in zip(in_frame, in_frame[1:]):
            if t2 - t1 < min_half_ns:
                viol.append(f"{t2:.0f}ns SCLK half period {t2 - t1:.0f} < {min_half_ns:.0f}")
        samples = [t for t, v in in_frame if v == sample_level]
        if len(samples) % 8:
            viol.append(f"{a:.0f}ns frame has {len(samples)} sampling edges, not a whole number of bytes")
        out_m, out_i = bytearray(), bytearray()
        for k in range(0, len(samples) - len(samples) % 8, 8):
            bm = bi = 0
            for t in samples[k : k + 8]:
                bm = (bm << 1) | (mosi.value_at(t) or 0)
                x = miso.value_at(t)
                if x is None:
                    viol.append(f"{t:.0f}ns MISO floating at a sampling edge")
                bi = (bi << 1) | (x or 0)
            out_m.append(bm)
            out_i.append(bi)
        frames.append(SpiFrame(bytes(out_m), bytes(out_i)))
    return SpiResult(frames, viol)
