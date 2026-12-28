"""Board model: wires with several drivers, optional pull-up, optional slow rise.

A `Net` is one wire between the chip and the device models. Every driver has a name and
drives 0, 1, or releases the wire (None). The visible level is resolved like real hardware:

* any driver pulling 0 wins over released drivers (open-drain wired-AND);
* two drivers driving *different* values at once is recorded as **contention**;
* nobody driving: the pull-up (if any) sets the level to 1, otherwise the wire floats (None).

Every visible change is recorded in `history` so monitors can check the waveform after the
fact, independently of the models that produced it.
"""
from __future__ import annotations

from typing import Callable, List, Optional, Tuple

import cocotb
from cocotb.triggers import Event, First, Timer
from cocotb.utils import get_sim_time


def now_ns() -> float:
    return get_sim_time("ns")


def timer_ns(ns: float) -> Timer:
    """A Timer for `ns` nanoseconds, rounded to whole picoseconds (the simulator's resolution)."""
    return Timer(max(0, round(ns * 1000)), "ps")


class Net:
    def __init__(self, name: str, pullup: bool = False, rise_ns: float = 0.0):
        self.name = name
        self.pullup = pullup
        self.rise_ns = rise_ns  # time for a released line to rise to 1 (0 = instant)
        self._drivers: dict = {}
        self._subs: List[Callable] = []
        self._waiters: List[Tuple[Event, str]] = []
        self._rise_token = 0
        self.value: Optional[int] = 1 if pullup else None
        self.history: List[Tuple[float, Optional[int]]] = [(0.0, self.value)]
        self.contention: List[Tuple[float, dict]] = []

    # ---- driving -----------------------------------------------------------
    def drive(self, who: str, value: Optional[int]) -> None:
        """Drive 0 or 1, or release the line with `None`."""
        if value is None:
            self._drivers.pop(who, None)
        else:
            self._drivers[who] = value
        self._update()

    def _resolve(self) -> Optional[int]:
        vals = set(self._drivers.values())
        if len(vals) > 1:
            if not self.contention or self.contention[-1][0] != now_ns():
                self.contention.append((now_ns(), dict(self._drivers)))
            return 0
        if vals:
            return vals.pop()
        return 1 if self.pullup else None

    def _update(self) -> None:
        target = self._resolve()
        self._rise_token += 1
        if target == self.value:
            return
        if target == 1 and self.value == 0 and self.rise_ns > 0:
            token = self._rise_token
            self.after(self.rise_ns, lambda: self._finish_rise(token))
            return
        self._apply(target)

    def _finish_rise(self, token: int) -> None:
        if token == self._rise_token:  # nothing changed meanwhile
            self._apply(1)

    def _apply(self, new: Optional[int]) -> None:
        old, self.value = self.value, new
        self.history.append((now_ns(), new))
        for cb in list(self._subs):
            cb(self, old, new)
        still = []
        for ev, kind in self._waiters:
            if kind == "any" or (kind == "rise" and new == 1) or (kind == "fall" and new == 0):
                ev.set()
            else:
                still.append((ev, kind))
        self._waiters = still

    # ---- observing ---------------------------------------------------------
    def subscribe(self, callback: Callable) -> None:
        """callback(net, old, new) runs synchronously on every visible change.

        Models must react through `after()` and not drive inside the callback: a real device
        needs time to respond, and driving instantly would race with the sampler.
        """
        self._subs.append(callback)

    async def wait_edge(self, kind: str = "any", timeout_ns: Optional[float] = None) -> bool:
        """Wait for a 'rise', 'fall' or 'any' change. Returns False on timeout."""
        ev = Event()
        self._waiters.append((ev, kind))
        if timeout_ns is None:
            await ev.wait()
            return True
        timer = timer_ns(timeout_ns)
        fired = await First(ev.wait(), timer)
        if fired is timer:
            self._waiters = [(e, k) for e, k in self._waiters if e is not ev]
            return False
        return True

    async def wait_level(self, level: int, timeout_ns: Optional[float] = None) -> bool:
        """Wait until the line reads `level` (returns at once if it already does)."""
        deadline = None if timeout_ns is None else now_ns() + timeout_ns
        while self.value != level:
            remaining = None if deadline is None else deadline - now_ns()
            if remaining is not None and remaining <= 0:
                return False
            if not await self.wait_edge("rise" if level == 1 else "fall", remaining):
                return False
        return True

    def after(self, delay_ns: float, fn: Callable[[], None]) -> None:
        async def _later():
            await timer_ns(delay_ns)
            fn()

        cocotb.start_soon(_later())

    def value_at(self, t_ns: float) -> Optional[int]:
        """Visible level at time t (the last change at or before t)."""
        lo, hi = 0, len(self.history) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.history[mid][0] <= t_ns:
                lo = mid
            else:
                hi = mid - 1
        return self.history[lo][1]


class Board:
    """A set of named nets. Chip-side code uses driver name 'chip'."""

    def __init__(self):
        self.nets: dict = {}

    def add(self, name: str, **kw) -> Net:
        net = Net(name, **kw)
        self.nets[name] = net
        return net

    def __getitem__(self, name: str) -> Net:
        return self.nets[name]

    def contention_report(self) -> dict:
        return {n.name: n.contention for n in self.nets.values() if n.contention}
