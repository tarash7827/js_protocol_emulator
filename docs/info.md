<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

A reprogrammable protocol emulator: one chip that can speak UART, SPI, I2C, JTAG, SWD, PS/2 and
CAN (and protocols it wasn't designed for) by loading a different program, and can interleave
several protocols at once.

The architecture is still being designed. Background research is in
[docs/protocols](protocols/) and cycle-level protocol traces are in
`docs/architecture`.

## How to test

Not yet available: the design is in progress. The planned testbench and test cases are described
in `docs/verification/test-plan.md`.

## External hardware

To be decided. 5 V buses such as PS/2 will need external level shifters, because the chip's
pads are 3.3 V.
