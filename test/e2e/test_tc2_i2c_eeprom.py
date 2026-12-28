"""TC-2: I2C write and read-back with an EEPROM model at 100 kHz and 400 kHz, plus a stuck clock."""
import random

import cocotb
from cocotb.triggers import Timer, with_timeout

from .common import assert_no_contention, i2c_board
from .models.i2c import I2cEeprom
from .monitors import check_i2c
from .target import make_target

DATA = b"\xde\xad\xbe\xef"


@cocotb.test()
@cocotb.parametrize(mode=["standard", "fast"])
async def tc2_i2c_write_read(dut, mode):
    board = i2c_board(mode)
    rng = random.Random(1234)
    # Stretch about one clock in five by 1-6 us, and refuse to answer for 200 us after a write.
    eeprom = I2cEeprom(board["scl"], board["sda"], write_cycle_ns=200_000, stretch=lambda n: rng.choice([0, 0, 0, 0, rng.uniform(1000, 6000)]))
    target = make_target()

    res = await with_timeout(target.i2c_eeprom_test(board["scl"], board["sda"], 0x50, 0x10, DATA, mode=mode), 50, "ms")

    assert res["ok"], f"transfer failed: {res['error']}"
    assert res["read"] == DATA, f"read back {res['read'].hex()} instead of {DATA.hex()}"
    assert res["polls"] >= 1, "device never refused during its write cycle: the model or the test is not exercising ACK polling"
    assert bytes(eeprom.mem[0x10:0x14]) == DATA
    result = check_i2c(board["scl"], board["sda"], mode)
    assert not result.violations, "timing violations:\n" + "\n".join(result.violations[:10])
    first = result.transfers[0].bytes
    assert first == [(0xA0, True), (0x10, True)] + [(b, True) for b in DATA], f"unexpected first transfer {first}"
    assert_no_contention(board)
    dut._log.info(f"{mode}: {res['polls']} refused polls, {len(result.transfers)} transfers, {(res['t_end'] - res['t_start']) / 1e3:.0f} us")


@cocotb.test()
async def tc2_i2c_stuck_clock(dut):
    """The device holds SCL low for 100 ms. The program must give up at its 25 ms limit, not hang."""
    board = i2c_board("standard")
    I2cEeprom(board["scl"], board["sda"], stretch=lambda n: 100e6 if n == 5 else 0)
    target = make_target()

    res = await with_timeout(target.i2c_eeprom_test(board["scl"], board["sda"], 0x50, 0x10, DATA, timeout_ns=25e6), 60, "ms")

    assert res["error"] == "timeout", f"expected a timeout, got {res}"
    elapsed = res["t_end"] - res["t_start"]
    assert 25e6 <= elapsed <= 26e6, f"gave up after {elapsed / 1e6:.2f} ms, expected about 25 ms"
    await Timer(120, "ms")  # let the device let go
    assert board["scl"].value == 1 and board["sda"].value == 1, "bus not released after the timeout"
    assert_no_contention(board)
