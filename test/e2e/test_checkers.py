"""The checkers must be able to fail. Each test feeds them something wrong and expects a complaint."""
import cocotb
from cocotb.triggers import Timer, with_timeout

from . import reference
from .common import i2c_board, spi_board
from .models.i2c import I2cEeprom
from .models.spi import SpiFlash
from .models.uart import UartDevice
from .monitors import check_i2c, decode_uart
from .nets import Board
from .target import make_target


@cocotb.test()
async def i2c_checker_flags_a_master_that_is_too_fast(dut):
    board = i2c_board("standard")
    I2cEeprom(board["scl"], board["sda"])
    reference.I2C_TIMING["too_fast"] = dict(low=100, high=100, hd_sta=250, su_sta=250, su_sto=250, buf=250, d=10)
    res = await with_timeout(
        make_target().i2c_eeprom_test(board["scl"], board["sda"], 0x50, 0x10, b"\x01\x02", mode="too_fast"), 20, "ms"
    )
    assert res["ok"], "the device model should still cope with a fast clock"
    v = check_i2c(board["scl"], board["sda"], "standard").violations
    for rule in ("tLOW", "tHIGH", "period"):
        assert any(rule in s for s in v), f"checker did not flag {rule}; got {v[:5]}"


@cocotb.test()
async def uart_checker_flags_wrong_baud(dut):
    b = Board()
    line = b.add("line")
    dev = UartDevice(line, b.add("unused"), 115200, rate_error=0.05)
    await dev.send(b"\x55")
    await Timer(200, "us")
    frames = decode_uart(line, 115200)
    assert frames and frames[0].worst_edge_err > 0.1, "5 % baud error not visible in edge timing"


@cocotb.test()
async def board_reports_contention(dut):
    b = Board()
    n = b.add("x")
    n.drive("a", 1)
    n.drive("b", 0)
    assert n.contention, "two drivers disagreeing was not recorded"


@cocotb.test()
async def spi_mode_mismatch_is_caught(dut):
    b = spi_board()
    n = b.nets
    SpiFlash(n["sclk"], n["mosi"], n["miso"], n["cs"], 0, 0)  # flash is in mode 0
    got = await with_timeout(make_target().spi_read_id(n["sclk"], n["mosi"], n["miso"], n["cs"], 1, 1, 25), 1, "ms")  # chip uses mode 3
    assert got != b"\xef\x40\x18", "a mode mismatch should not read the ID correctly"
