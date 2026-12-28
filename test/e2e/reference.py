"""Pin-level reference programs: what a correct chip should do on the wires.

These are NOT the design. They play the chip's part at the pins so the testbench itself
(board model, device models, monitors) can be checked before a design exists. When the real
chip arrives, the same tests run the same named programs on it through `ChipTarget`.

All timing is in system-clock cycles at 50 MHz (20 ns), taken from
docs/architecture/transaction-sequences.md.
"""
from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional

import cocotb
from cocotb.triggers import Event

from . import nets
from .nets import timer_ns

CYC_NS = 20.0
SYS_HZ = 50_000_000
ME = "chip"

# I2C master timing in cycles: low phase, high phase, hold/setup around START and STOP,
# bus-free time, and the offset into the low phase at which SDA changes. The bus-free time is
# counted from the visible rise of SDA, which comes after the pull-up rise time, so it has margin.
I2C_TIMING = {
    "standard": dict(low=250, high=250, hd_sta=250, su_sta=250, su_sto=250, buf=260, d=25),
    "fast": dict(low=70, high=60, hd_sta=35, su_sta=35, su_sto=35, buf=80, d=10),
}


class ReferenceTarget:
    """Same interface as ChipTarget; runs the programs as Python coroutines at the pins."""

    name = "reference"

    async def cyc(self, n: float) -> None:
        await timer_ns(n * CYC_NS)

    # ------------------------------------------------------------------ UART
    async def uart_echo(self, rx, tx, baud: int, n_bytes: int) -> Dict:
        """Receive n_bytes (8N1) and echo each one back, queueing while the echo is busy."""
        bit = round(SYS_HZ / baud)  # 434 cycles at 115,200
        tx.drive(ME, 1)
        fifo: deque = deque()
        has_data = Event()
        stats = dict(framing_errors=0, max_backlog=0, echoed=0)

        async def receiver():
            got = 0
            while got < n_bytes:
                await rx.wait_edge("fall")
                await self.cyc(bit / 2)
                if rx.value != 0:  # glitch, not a start bit
                    continue
                word = 0
                for k in range(8):
                    await self.cyc(bit)
                    word |= (rx.value or 0) << k
                await self.cyc(bit)
                if rx.value != 1:
                    stats["framing_errors"] += 1
                    continue
                got += 1
                fifo.append(word)
                stats["max_backlog"] = max(stats["max_backlog"], len(fifo))
                has_data.set()

        rx_task = cocotb.start_soon(receiver())
        while stats["echoed"] < n_bytes:
            if not fifo:
                has_data.clear()
                await has_data.wait()
            word = fifo.popleft()
            for v in [0] + [(word >> k) & 1 for k in range(8)] + [1]:
                tx.drive(ME, v)
                await self.cyc(bit)
            stats["echoed"] += 1
        await rx_task
        return stats

    # ------------------------------------------------------------------ I2C
    async def i2c_eeprom_test(self, scl, sda, address: int, mem_addr: int, data: bytes, mode: str = "standard",
                              timeout_ns: float = 25e6, max_polls: int = 50) -> Dict:
        """Write `data`, poll until the write finishes, read it back. Reports timeouts."""
        m = _I2cMaster(self, scl, sda, I2C_TIMING[mode], timeout_ns)
        res: Dict = dict(ok=False, error=None, read=b"", polls=0, t_start=nets.now_ns())
        try:
            await m.start()
            if not await m.write_byte((address << 1) | 0):
                raise _Fail("no ack for address on write")
            for b in [mem_addr] + list(data):
                if not await m.write_byte(b):
                    raise _Fail("no ack for data")
            await m.stop()
            while True:  # ACK polling: the device NACKs while it is busy writing
                await m.start()
                acked = await m.write_byte((address << 1) | 0)
                await m.stop()
                if acked:
                    break
                res["polls"] += 1
                if res["polls"] > max_polls:
                    raise _Fail("device never finished writing")
            await m.start()
            if not await m.write_byte((address << 1) | 0) or not await m.write_byte(mem_addr):
                raise _Fail("no ack on read setup")
            await m.start(repeated=True)
            if not await m.write_byte((address << 1) | 1):
                raise _Fail("no ack for read address")
            out = bytearray()
            for i in range(len(data)):
                out.append(await m.read_byte(ack=(i < len(data) - 1)))
            await m.stop()
            res.update(ok=True, read=bytes(out))
        except _Timeout:
            res["error"] = "timeout"
            scl.drive(ME, None)
            sda.drive(ME, None)
        except _Fail as e:
            res["error"] = str(e)
            await m.stop()
        res["t_end"] = nets.now_ns()
        return res

    # ------------------------------------------------------------------ SPI
    async def spi_read_id(self, sclk, mosi, miso, cs, cpol: int, cpha: int, half_cycles: int) -> bytes:
        """Send 0x9F, read 3 bytes. Mode comes from cpol/cpha; one SCLK period = 2*half cycles."""
        cs.drive(ME, 1)
        sclk.drive(ME, cpol)
        mosi.drive(ME, 0)
        await self.cyc(half_cycles)
        out_bits = [(b >> (7 - i)) & 1 for b in (0x9F, 0, 0, 0) for i in range(8)]
        in_bits: List[int] = []
        cs.drive(ME, 0)
        if cpha == 0:
            mosi.drive(ME, out_bits[0])
        await self.cyc(half_cycles)
        for k in range(32):
            sclk.drive(ME, 1 - cpol)  # leading edge
            if cpha == 0:
                in_bits.append(miso.value or 0)
            else:
                mosi.drive(ME, out_bits[k])
            await self.cyc(half_cycles)
            sclk.drive(ME, cpol)  # trailing edge
            if cpha == 0:
                if k + 1 < 32:
                    mosi.drive(ME, out_bits[k + 1])
            else:
                in_bits.append(miso.value or 0)
            await self.cyc(half_cycles)
        cs.drive(ME, 1)
        await self.cyc(half_cycles)
        got = bytearray()
        for i in range(8, 32, 8):
            v = 0
            for b in in_bits[i : i + 8]:
                v = (v << 1) | b
            got.append(v)
        return bytes(got)

    # ------------------------------------------------------------------ SWD
    async def swd_read_idcode(self, swclk, swdio, max_tries: int = 5) -> Dict:
        """Connect (line reset, select SWD, line reset) and read DPIDR, retrying on WAIT."""
        swclk.drive(ME, 0)
        swdio.drive(ME, 0)

        async def bit(out: Optional[int], sample: bool = False) -> Optional[int]:
            swdio.drive(ME, out)  # host changes SWDIO on the falling edge
            await self.cyc(4)
            swclk.drive(ME, 1)
            s = swdio.value if sample else None  # sampled on the rising edge, before the target reacts
            await self.cyc(4)
            swclk.drive(ME, 0)
            return s

        for _ in range(56):
            await bit(1)
        for k in range(16):
            await bit((0xE79E >> k) & 1)
        for _ in range(56):
            await bit(1)
        for _ in range(2):
            await bit(0)
        request = [(0xA5 >> k) & 1 for k in range(8)]
        res: Dict = dict(ok=False, tries=0, idcode=None, parity_ok=None, acks=[])
        for _ in range(max_tries):
            res["tries"] += 1
            for b in request:
                await bit(b)
            await bit(None)  # turnaround
            ack = tuple([await bit(None, True) for _ in range(3)])
            res["acks"].append(ack)
            if ack == (1, 0, 0):
                data = [await bit(None, True) for _ in range(32)]
                par = await bit(None, True)
                res["idcode"] = sum((b or 0) << i for i, b in enumerate(data))
                res["parity_ok"] = par == (sum(b or 0 for b in data) & 1)
                await bit(None)  # turnaround back to the host
                for _ in range(8):
                    await bit(0)
                res["ok"] = True
                return res
            await bit(None)  # turnaround after a non-OK ack
            for _ in range(8):
                await bit(0)
        return res


class _Fail(Exception):
    pass


class _Timeout(Exception):
    pass


class _I2cMaster:
    def __init__(self, ref: ReferenceTarget, scl, sda, timing: dict, timeout_ns: float):
        self.ref, self.scl, self.sda, self.t, self.timeout = ref, scl, sda, timing, timeout_ns

    async def _release_scl(self) -> None:
        self.scl.drive(ME, None)
        if not await self.scl.wait_level(1, self.timeout):  # the device may stretch the clock
            raise _Timeout()

    async def start(self, repeated: bool = False) -> None:
        t, cyc = self.t, self.ref.cyc
        if repeated:
            await cyc(t["d"])
            self.sda.drive(ME, None)
            await cyc(t["low"] - t["d"])  # finish a full low phase before the clock rises again
            await self._release_scl()
            await cyc(t["su_sta"])
        self.sda.drive(ME, 0)
        await cyc(t["hd_sta"])
        self.scl.drive(ME, 0)

    async def _clock(self, sample: bool = False) -> Optional[int]:
        """One SCL pulse. The caller set SDA (or released it) already, d cycles into the low phase."""
        t, cyc = self.t, self.ref.cyc
        await cyc(t["low"] - t["d"])
        await self._release_scl()
        await cyc(t["high"] // 2)
        s = self.sda.value if sample else None
        await cyc(t["high"] - t["high"] // 2)
        self.scl.drive(ME, 0)
        return s

    async def write_byte(self, b: int) -> bool:
        for i in range(8):
            await self.ref.cyc(self.t["d"])
            self.sda.drive(ME, None if (b >> (7 - i)) & 1 else 0)
            await self._clock()
        await self.ref.cyc(self.t["d"])
        self.sda.drive(ME, None)
        return await self._clock(sample=True) == 0

    async def read_byte(self, ack: bool) -> int:
        v = 0
        for _ in range(8):
            await self.ref.cyc(self.t["d"])
            self.sda.drive(ME, None)
            v = (v << 1) | (await self._clock(sample=True) or 0)
        await self.ref.cyc(self.t["d"])
        self.sda.drive(ME, 0 if ack else None)
        await self._clock()
        self.sda.drive(ME, None)
        return v

    async def stop(self) -> None:
        t, cyc = self.t, self.ref.cyc
        await cyc(t["d"])
        self.sda.drive(ME, 0)
        await cyc(t["low"] - t["d"])
        try:
            await self._release_scl()
        except _Timeout:
            return
        await cyc(t["su_sto"])
        self.sda.drive(ME, None)
        await cyc(t["buf"])
