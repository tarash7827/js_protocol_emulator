"""TC-4: SWD connect and read of the debug port ID, with the target answering WAIT twice first."""
import cocotb
from cocotb.triggers import with_timeout

from .common import assert_no_contention, swd_board
from .models.swd import SwdTarget
from .target import make_target

IDCODE = 0x2BA01477


@cocotb.test()
async def tc4_swd_idcode_with_wait(dut):
    board = swd_board()
    dev = SwdTarget(board["swclk"], board["swdio"], idcode=IDCODE, wait_count=2)
    target = make_target()

    res = await with_timeout(target.swd_read_idcode(board["swclk"], board["swdio"]), 1, "ms")

    assert res["ok"], f"never got an OK response: {res}"
    assert res["idcode"] == IDCODE, f"read {res['idcode']:#010x}"
    assert res["parity_ok"], "the chip's data parity check disagreed with the target"
    assert res["tries"] == 3 and res["acks"] == [(0, 1, 0), (0, 1, 0), (1, 0, 0)], f"unexpected responses {res['acks']}"
    assert dev.errors == [], f"target saw bad packets: {dev.errors}"
    assert dev.log == ["select sequence seen", "line reset seen, SWD active", "WAIT", "WAIT", "OK"], dev.log
    assert_no_contention(board)  # nobody drove SWDIO at the same time as the target
