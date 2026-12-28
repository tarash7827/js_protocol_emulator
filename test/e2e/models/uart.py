"""UART device model (8N1): the far end of the chip's TX and RX pins.

`rate_error` shifts this device's baud rate: +0.02 means 2 % faster than nominal.
"""
from __future__ import annotations

from typing import List

import cocotb
from ..nets import timer_ns


class UartDevice:
    def __init__(self, to_chip, from_chip, baud: float = 115200, rate_error: float = 0.0, name: str = "uart_dev"):
        self.to_chip, self.from_chip, self.name = to_chip, from_chip, name
        self.bit_ns = round(1e9 / (baud * (1.0 + rate_error)), 3)  # whole picoseconds, the simulator resolution
        self.received: List[int] = []
        self.framing_errors = 0
        self._rx_busy = False
        to_chip.drive(name, 1)
        from_chip.subscribe(self._on_edge)

    async def send(self, data: bytes, idle_bits: int = 0) -> None:
        """Send bytes back to back (plus optional idle bits between them)."""
        for b in data:
            for v in [0] + [(b >> k) & 1 for k in range(8)] + [1]:
                self.to_chip.drive(self.name, v)
                await timer_ns(self.bit_ns)
            if idle_bits:
                await timer_ns(idle_bits * self.bit_ns)

    def _on_edge(self, net, old, new) -> None:
        if new == 0 and old == 1 and not self._rx_busy:
            self._rx_busy = True
            cocotb.start_soon(self._receive())

    async def _receive(self) -> None:
        T = self.bit_ns
        await timer_ns(0.5 * T)
        if self.from_chip.value != 0:  # glitch, not a start bit
            self._rx_busy = False
            return
        word = 0
        for k in range(8):
            await timer_ns(T)
            word |= (self.from_chip.value or 0) << k
        await timer_ns(T)
        if self.from_chip.value == 1:
            self.received.append(word)
        else:
            self.framing_errors += 1
        self._rx_busy = False
