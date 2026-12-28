"""TC-1: UART echo at 115,200 baud 8N1, with the far end at nominal, +2 % and -2 % baud."""
import cocotb
from cocotb.triggers import Timer, with_timeout

from .common import assert_no_contention, uart_board
from .models.uart import UartDevice
from .monitors import decode_uart
from .target import make_target

BAUD = 115200


@cocotb.test()
@cocotb.parametrize(rate_error=[0.0, 0.02, -0.02])
async def tc1_uart_echo(dut, rate_error):
    board = uart_board()
    dev = UartDevice(board["uart_rxd"], board["uart_txd"], BAUD, rate_error)
    target = make_target()
    data = bytes(range(256))

    chip = cocotb.start_soon(target.uart_echo(rx=board["uart_rxd"], tx=board["uart_txd"], baud=BAUD, n_bytes=len(data)))
    await Timer(20, "us")  # the chip is up and listening before the first start bit
    await dev.send(data)  # back to back, no idle time
    stats = await with_timeout(chip, 100, "ms")
    await Timer(200, "us")  # let the last echo reach the device

    assert dev.received == list(data), "echoed bytes differ from what was sent"
    assert dev.framing_errors == 0, "device saw framing errors in the echo"
    assert stats["framing_errors"] == 0, "chip reported framing errors"
    frames = decode_uart(board["uart_txd"], BAUD)
    assert [f.byte for f in frames] == list(data), "monitor decoded different bytes from the chip's TX line"
    assert all(f.stop_ok for f in frames), "a stop bit was not high"
    worst = max(f.worst_edge_err for f in frames)
    assert worst <= 0.01, f"TX edges are {worst:.3f} bit from the nominal grid (limit 0.01)"
    dut._log.info(f"rate_error={rate_error:+.2%}: max FIFO backlog {stats['max_backlog']} bytes, worst edge error {worst:.4f} bit")
    assert stats["max_backlog"] <= 16, "backlog grew past 16 bytes: an echo buffer that small would overflow"
    assert_no_contention(board)
