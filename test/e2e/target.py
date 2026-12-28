"""Which "chip" the end-to-end tests run against.

E2E_TARGET=reference (default): Python programs at the pins, to check the testbench itself.
E2E_TARGET=chip: the real design. Not possible yet: it needs the program-loading path and the
assembler, which come with the architecture (see docs/verification/test-plan.md, open questions).
"""
from __future__ import annotations

import os

from .reference import ReferenceTarget


class ChipTarget:
    name = "chip"

    def __getattr__(self, program: str):
        async def _not_yet(*args, **kwargs):
            raise NotImplementedError(
                f"cannot run '{program}' on the chip yet: no program-loading path or assembler exists. "
                "Implement ChipTarget (load program, start it, read results) when the architecture defines them."
            )

        return _not_yet


def make_target():
    kind = os.environ.get("E2E_TARGET", "reference")
    if kind == "reference":
        return ReferenceTarget()
    if kind == "chip":
        return ChipTarget()
    raise ValueError(f"E2E_TARGET must be 'reference' or 'chip', got {kind!r}")
