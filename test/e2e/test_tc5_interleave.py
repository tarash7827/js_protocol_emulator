"""TC-5: UART receive under load. UART echo runs while I2C writes and SPI reads repeat.

Against the reference this only proves the harness copes with several buses at once. Against the
chip it is the interleaving test: any lost UART byte, wrong result or timing violation fails it.
"""
import cocotb
from cocotb.triggers import Timer, with_timeout

from .common import assert_no_contention, i2c_board, merge, spi_board, uart_board
from .models.i2c import I2cEeprom
from .models.spi import SpiFlash
from .models.uart import UartDevice
from .monitors import check_i2c, check_spi, decode_uart
from .target import make_target

BAUD = 115200
ID = b"\xef\x40\x18"


@cocotb.test()
async def tc5_uart_receive_under_load(dut):
    board = merge(uart_board(), i2c_board("standard"), spi_board())
    n = board.nets
    uart = UartDevice(n["uart_rxd"], n["uart_txd"], BAUD)
    eeprom = I2cEeprom(n["scl"], n["sda"], write_cycle_ns=200_000)
    SpiFlash(n["sclk"], n["mosi"], n["miso"], n["cs"], 0, 0, ID)
    target = make_target()
    data = bytes(range(256))
    done = {"uart": False}
    results = {"i2c": [], "spi": []}

    async def uart_side():
        chip = cocotb.start_soon(target.uart_echo(rx=n["uart_rxd"], tx=n["uart_txd"], baud=BAUD, n_bytes=len(data)))
        await Timer(20, "us")  # the chip is up and listening before the first start bit
        await uart.send(data)
        stats = await chip
        done["uart"] = True
        return stats

    async def bus_side():
        i = 0
        while not done["uart"]:
            payload = bytes([i & 0xFF, 0x55, 0xAA, (i * 7) & 0xFF])
            results["i2c"].append((payload, await target.i2c_eeprom_test(n["scl"], n["sda"], 0x50, 0x20, payload)))
            results["spi"].append(await target.spi_read_id(n["sclk"], n["mosi"], n["miso"], n["cs"], 0, 0, 5))
            i += 1

    t_uart = cocotb.start_soon(uart_side())
    t_bus = cocotb.start_soon(bus_side())
    stats = await with_timeout(t_uart, 200, "ms")
    await with_timeout(t_bus, 50, "ms")
    await Timer(200, "us")

    assert uart.received == list(data) and uart.framing_errors == 0, "UART bytes were lost or corrupted while the buses were busy"
    assert [f.byte for f in decode_uart(n["uart_txd"], BAUD)] == list(data)
    assert len(results["i2c"]) >= 5, "bus loop barely ran: the test is not putting the chip under load"
    for payload, r in results["i2c"]:
        assert r["ok"] and r["read"] == payload, f"I2C transfer wrong: {r}"
    assert all(s == ID for s in results["spi"]), "an SPI read returned the wrong ID"
    i2c = check_i2c(n["scl"], n["sda"], "standard")
    assert not i2c.violations, "\n".join(i2c.violations[:10])
    spi = check_spi(n["sclk"], n["mosi"], n["miso"], n["cs"], 0, 0, min_half_ns=5 * 20 * 0.99)
    assert not spi.violations, "\n".join(spi.violations[:10])
    assert len(spi.frames) == len(results["spi"])
    assert_no_contention(board)
    dut._log.info(f"{len(results['i2c'])} I2C and {len(results['spi'])} SPI transactions during {len(data)} UART bytes")
