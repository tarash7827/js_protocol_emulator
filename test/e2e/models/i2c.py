"""I2C EEPROM model (24C02-like): address 0x50, first data byte after a write address is the
memory pointer, then data. Can refuse to acknowledge while "writing" and can stretch the clock.
"""
from __future__ import annotations

from typing import Callable, Optional

from .. import nets


class I2cEeprom:
    def __init__(
        self,
        scl,
        sda,
        address: int = 0x50,
        size: int = 256,
        tco_ns: float = 100.0,
        write_cycle_ns: float = 0.0,
        stretch: Optional[Callable[[int], float]] = None,
        name: str = "eeprom",
    ):
        """stretch(n) -> ns to hold SCL low after the n-th falling edge of an addressed transfer."""
        self.scl, self.sda, self.name = scl, sda, name
        self.address, self.tco, self.write_cycle = address, tco_ns, write_cycle_ns
        self.stretch = stretch
        self.mem = bytearray(0xFF for _ in range(size))
        self.ptr = 0
        self.busy_until = -1.0
        self.nack_count = 0
        self._reset()
        self.falls = 0
        scl.subscribe(self._on_scl)
        sda.subscribe(self._on_sda)

    def _reset(self) -> None:
        self.state = "idle"  # idle, addr, memaddr, wdata, rdata, ignore
        self.phase = "bits"
        self.nbits = self.shift = 0
        self.ack = False
        self.next_state = "idle"
        self.wrote = False

    # ---- helpers ---------------------------------------------------------
    def _sda(self, v: Optional[int]) -> None:
        self.sda.after(self.tco, lambda: self.sda.drive(self.name, v))

    def _drive_tx_bit(self) -> None:
        self._sda(None if (self.cur_byte >> (7 - self.bitidx)) & 1 else 0)
        self.bitidx += 1

    # ---- bus events ------------------------------------------------------
    def _on_sda(self, net, old, new) -> None:
        if self.scl.value != 1 or old is None:
            return
        if new == 0:  # START (or repeated START)
            self._reset()
            self.state, self.phase = "addr", "bits"
            self.falls = 0
            self._sda(None)
        else:  # STOP
            if self.state != "idle" and self.wrote and self.write_cycle:
                self.busy_until = nets.now_ns() + self.write_cycle
            self._reset()
            self._sda(None)

    def _on_scl(self, net, old, new) -> None:
        if self.state == "idle":
            return
        (self._rise if new == 1 else self._fall)()

    def _rise(self) -> None:
        if self.phase == "bits" and self.state in ("addr", "memaddr", "wdata"):
            self.shift = (self.shift << 1) | (self.sda.value or 0)
            self.nbits += 1
            if self.nbits == 8:
                self._byte_received(self.shift)
                self.nbits = self.shift = 0
                self.phase = "ack_next"
        elif self.phase == "mack":  # master's acknowledge of the byte we sent
            if self.sda.value == 0:
                self.ptr = (self.ptr + 1) % len(self.mem)
                self.cur_byte, self.bitidx = self.mem[self.ptr], 0
                self.phase = "mack_done"
            else:
                self.state = "ignore"

    def _fall(self) -> None:
        self.falls += 1
        if self.stretch:
            ns = self.stretch(self.falls)
            if ns:
                self.scl.after(self.tco, lambda: self.scl.drive(self.name, 0))
                self.scl.after(self.tco + ns, lambda: self.scl.drive(self.name, None))
        if self.phase == "ack_next":
            self._sda(0 if self.ack else None)
            if not self.ack:
                self.nack_count += 1
            self.phase = "ack_slot"
        elif self.phase == "ack_slot":
            self._sda(None)
            if not self.ack:
                self.state = "ignore"
                return
            self.state, self.phase = self.next_state, "bits"
            if self.state == "rdata":
                self.cur_byte, self.bitidx = self.mem[self.ptr], 0
                self._drive_tx_bit()
                self.phase = "tx"
        elif self.phase == "tx":
            if self.bitidx < 8:
                self._drive_tx_bit()
            else:  # first clock of the master's ack slot: let go of SDA
                self._sda(None)
                self.phase = "mack"
        elif self.phase == "mack_done":
            self._drive_tx_bit()
            self.phase = "tx"

    def _byte_received(self, b: int) -> None:
        if self.state == "addr":
            rw = b & 1
            busy = nets.now_ns() < self.busy_until
            self.ack = (b >> 1) == self.address and not busy
            self.next_state = "rdata" if rw else "memaddr"
        elif self.state == "memaddr":
            self.ptr, self.ack, self.next_state = b % len(self.mem), True, "wdata"
        else:  # wdata
            self.mem[self.ptr] = b
            self.ptr = (self.ptr + 1) % len(self.mem)
            self.wrote = self.ack = True
            self.next_state = "wdata"
