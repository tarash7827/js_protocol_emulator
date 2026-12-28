"""TC-3: read a flash chip ID (command 0x9F, 3 bytes back) in all four SPI modes at 1 and 5 MHz."""
import cocotb
from cocotb.triggers import with_timeout

from .common import assert_no_contention, spi_board
from .models.spi import SpiFlash
from .monitors import check_spi
from .target import make_target

ID = b"\xef\x40\x18"


@cocotb.test()
@cocotb.parametrize(mode=[0, 1, 2, 3], half_cycles=[25, 5])  # 25 -> 1 MHz, 5 -> 5 MHz at a 50 MHz system clock
async def tc3_spi_flash_id(dut, mode, half_cycles):
    cpol, cpha = mode >> 1, mode & 1
    board = spi_board()
    n = board.nets
    SpiFlash(n["sclk"], n["mosi"], n["miso"], n["cs"], cpol, cpha, ID)
    target = make_target()

    got = await with_timeout(target.spi_read_id(n["sclk"], n["mosi"], n["miso"], n["cs"], cpol, cpha, half_cycles), 1, "ms")

    assert got == ID, f"mode {mode}: read {got.hex()} instead of {ID.hex()}"
    res = check_spi(n["sclk"], n["mosi"], n["miso"], n["cs"], cpol, cpha, min_half_ns=half_cycles * 20 * 0.99)
    assert not res.violations, "\n".join(res.violations)
    assert len(res.frames) == 1
    assert res.frames[0].mosi == b"\x9f\x00\x00\x00"
    assert res.frames[0].miso[1:] == ID, "monitor decoded a different ID from the MISO wire"
    assert_no_contention(board)
