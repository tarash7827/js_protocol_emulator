# End-to-end tests

The five first test cases from [docs/verification/test-plan.md](../../docs/verification/test-plan.md), plus
self-tests that check the checkers can fail. Run everything with `make` in `test/` (needs
`pip install -r requirements.txt` and Icarus Verilog), or one module with
`make COCOTB_TEST_MODULES=e2e.test_tc4_swd_idcode`.

| Test | File | What it checks |
|---|---|---|
| TC-1 | `test_tc1_uart_echo.py` | 768 bytes echoed at 115,200 baud, far end at nominal, +2 % and -2 % |
| TC-2 | `test_tc2_i2c_eeprom.py` | write, ACK polling and read-back at 100 and 400 kHz with clock stretching; a stuck clock must time out |
| TC-3 | `test_tc3_spi_flash_id.py` | flash ID read in SPI modes 0-3 at 1 and 5 MHz |
| TC-4 | `test_tc4_swd_idcode.py` | SWD connect and DPIDR read after two WAIT responses |
| TC-5 | `test_tc5_interleave.py` | UART echo with no lost bytes while I2C and SPI traffic runs |
| - | `test_checkers.py` | the monitors flag a too-fast I2C clock, wrong baud, contention, an SPI mode mismatch |

## Layout

- `nets.py`: the board. Wires with several drivers, pull-ups, rise time, contention detection, waveform history.
- `models/`: the device at the far end of each bus (UART terminal, I2C EEPROM, SPI flash, SWD target).
- `monitors.py`: decode and check recorded waveforms against the spec. Share no code with the models.
- `reference.py`: **stand-in for the chip.** Plays the chip's part at the pins in Python, at 50 MHz cycle timing.
- `target.py`: picks the target with `E2E_TARGET=reference` (default) or `chip`.

## Status: the chip does not exist yet

There is no design to test. The tests run against `reference.py`, which proves the board model,
device models and monitors work (and that they can fail). With `E2E_TARGET=chip` every test fails with
`NotImplementedError` until `ChipTarget` can load a program, start it and read results, and a pin binding
connects the nets to `ui_in` / `uo_out` / `uio_*`. Both depend on the architecture.

The reference makes TC-5 trivially pass (Python coroutines do not compete for a CPU), so it only
becomes a real interleaving test on the chip.
