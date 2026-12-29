"""SPI flash model: answers command 0x9F (read JEDEC ID) with three ID bytes, in any SPI mode."""
from __future__ import annotations


class SpiFlash:
    def __init__(self, sclk, mosi, miso, cs, cpol: int, cpha: int, jedec_id: bytes = b"\xef\x40\x18", tco_ns: float = 20.0, name: str = "flash"):
        self.sclk, self.mosi, self.miso, self.cs, self.name = sclk, mosi, miso, cs, name
        self.cpol, self.cpha, self.tco = cpol, cpha, tco_ns
        # Level of SCLK after the sampling edge (rising for modes 0 and 3).
        self.sample_level = 1 if (cpol ^ cpha) == 0 else 0
        self.id = jedec_id
        self.protocol_errors = 0
        self._reset()
        cs.subscribe(self._on_cs)
        sclk.subscribe(self._on_sclk)

    def _reset(self) -> None:
        self.nsample = 0
        self.nlaunch = 0
        self.cmd = 0

    def _out(self, v) -> None:
        self.miso.after(self.tco, lambda: self.miso.drive(self.name, v))

    def _on_cs(self, net, old, new) -> None:
        if new == 0:
            self._reset()
            if self.cpha == 0:  # first bit must be ready before the first clock edge
                self._launch()
        else:
            self._out(None)

    def _on_sclk(self, net, old, new) -> None:
        if self.cs.value != 0:
            return
        if new == self.sample_level:
            self.cmd = ((self.cmd << 1) | (self.mosi.value or 0)) & 0xFF if self.nsample < 8 else self.cmd
            self.nsample += 1
        else:
            self._launch()

    def _launch(self) -> None:
        """Drive output bit number `nlaunch`: zeros while the command is arriving, then the ID."""
        p = self.nlaunch
        self.nlaunch += 1
        if p < 8:
            self._out(0)
            return
        bits = p - 8
        if self.cmd != 0x9F or bits >= 8 * len(self.id):
            self._out(0)
            return
        self._out((self.id[bits // 8] >> (7 - bits % 8)) & 1)
