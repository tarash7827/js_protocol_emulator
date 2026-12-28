"""SWD target model: answers DPIDR reads, with configurable WAIT responses first.

Edge convention (docs/protocols/swd.md): the host changes SWDIO on the falling edge of SWCLK and
the target samples on the rising edge. The target changes SWDIO a little after a rising edge and
the host samples it on the next rising edge.

It insists on the connect sequence: line reset (>= 50 ones), the JTAG-to-SWD select sequence
0xE79E (sent least significant bit first), another line reset, then at least one idle zero.
"""
from __future__ import annotations

from typing import List

ACK_OK, ACK_WAIT, ACK_FAULT = (1, 0, 0), (0, 1, 0), (0, 0, 1)  # in wire order
SELECT_SEQ = [(0xE79E >> k) & 1 for k in range(16)]


class SwdTarget:
    def __init__(self, swclk, swdio, idcode: int = 0x2BA01477, wait_count: int = 0, tco_ns: float = 10.0, name: str = "swd_target"):
        self.swclk, self.swdio, self.name = swclk, swdio, name
        self.idcode, self.waits_left, self.tco = idcode, wait_count, tco_ns
        self.mode = "jtag"  # jtag -> swd_sel -> swd
        self.recent: List[int] = []
        self.ones = 0
        self.seen_zero = False
        self.req: List[int] = []
        self.out: List[int] = []  # bits we still have to drive: None = release
        self.log: List[str] = []
        self.reads_ok = 0
        self.errors: List[str] = []
        swclk.subscribe(self._on_clk)

    def _drive(self, v) -> None:
        self.swdio.after(self.tco, lambda: self.swdio.drive(self.name, v))

    def _on_clk(self, net, old, new) -> None:
        if new != 1:
            return
        # Rising edge. First, anything we owe the bus.
        if self.out:
            self._drive(self.out.pop(0))
            return
        bit = self.swdio.value  # host drives (or the line floats)
        if self.req:  # collecting a request packet
            self.req.append(bit or 0)
            if len(self.req) == 8:
                self._handle_request(self.req)
                self.req = []
            return
        self._track_connect(bit or 0)

    def _track_connect(self, bit: int) -> None:
        self.recent = (self.recent + [bit])[-66:]
        self.ones = self.ones + 1 if bit else 0
        if self.mode == "jtag":
            if len(self.recent) >= 66 and self.recent[-16:] == SELECT_SEQ and all(self.recent[:50]):
                self.mode, self.ones = "swd_sel", 0
                self.log.append("select sequence seen")
        elif self.mode == "swd_sel":
            if self.ones >= 50:
                self.mode, self.seen_zero = "swd", False
                self.log.append("line reset seen, SWD active")
        else:  # swd
            if self.ones >= 50:
                self.seen_zero = False
            elif bit == 0:
                self.seen_zero = True
            elif self.seen_zero:  # a 1 after idle zeros: start bit
                self.req = [1]

    def _handle_request(self, r: List[int]) -> None:
        """Called on the rising edge that sampled the park bit (R7). Whatever is queued in
        `self.out` is driven one bit per following rising edge, starting at R8, so the host
        reads ACK bit 0 at R9 (the turnaround clock R8 itself carries nothing)."""
        start, apndp, rnw, a2, a3, parity, stop, park = r
        if stop != 0 or park != 1:
            self.errors.append(f"bad request framing {r}")
            return
        if parity != (apndp ^ rnw ^ a2 ^ a3):
            self.errors.append(f"bad request parity {r}")
            return
        if (apndp, rnw, a2, a3) != (0, 1, 0, 0):
            self.errors.append(f"unsupported request {r}")
            self.out = list(ACK_FAULT) + [None]
            return
        if self.waits_left > 0:
            self.waits_left -= 1
            self.log.append("WAIT")
            self.out = list(ACK_WAIT) + [None]
            return
        data = [(self.idcode >> k) & 1 for k in range(32)]
        self.log.append("OK")
        self.reads_ok += 1
        self.out = list(ACK_OK) + data + [sum(data) & 1, None]
