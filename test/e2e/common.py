"""Shared helpers for the end-to-end tests."""
from __future__ import annotations

from .nets import Board


def uart_board() -> Board:
    b = Board()
    b.add("uart_rxd")  # device -> chip
    b.add("uart_txd")  # chip -> device
    return b


def i2c_board(mode: str = "standard") -> Board:
    b = Board()
    rise = 300.0 if mode == "standard" else 200.0  # ns; spec maximum is 1000 / 300
    b.add("scl", pullup=True, rise_ns=rise)
    b.add("sda", pullup=True, rise_ns=rise)
    return b


def spi_board() -> Board:
    b = Board()
    for n in ("sclk", "mosi", "miso", "cs"):
        b.add(n)
    return b


def swd_board() -> Board:
    b = Board()
    b.add("swclk")
    b.add("swdio")
    return b


def merge(*boards: Board) -> Board:
    out = Board()
    for bd in boards:
        out.nets.update(bd.nets)
    return out


def assert_no_contention(board: Board) -> None:
    rep = board.contention_report()
    assert not rep, f"two drivers fought on a line: {rep}"
