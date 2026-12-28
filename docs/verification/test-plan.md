# Verification plan: testbench, test cases and benchmarks

This answers two questions from the team discussion:

1. What does the testbench for our design look like?
2. How do we think about specific test cases and benchmarks?

It follows Tara's two levels: **unit tests** for individual blocks, and **end-to-end tests** that run
real protocol traffic through the whole chip. It's written before the architecture exists, so it
describes *what* we check and *where the pieces go*, not block names.

Acronyms are expanded in [docs/Terms/acronyms.md](../Terms/acronyms.md).

---

## 1. Starting from first principles: what does "correct" mean for this chip?

The chip's only contact with the world is its pins: 8 inputs, 8 outputs, 8 bidirectional pins,
clock and reset. So for end-to-end tests, **correct means the waveforms on the pins are what a real
device on the other end would accept and produce.** Concretely, a test passes when all four of
these hold:

1. **Data is right.** The device on the other end received exactly the bytes the program meant to
   send, and the program received exactly the bytes the device sent.
2. **Timing is legal.** Every edge on the pins meets the protocol's minimum and maximum times
   (setup, hold, clock high/low, bit period). Data can arrive correctly over illegal timing in
   simulation and then fail on real hardware, so this is checked separately from point 1.
3. **Errors are handled.** When the other side misbehaves (no acknowledge, a framing error, a stuck
   clock), the chip reports it and returns to a known state instead of hanging.
4. **Nothing is undefined.** No unknown (`X`) or floating values on driven outputs, and no two
   drivers fighting on one line.

Everything in the testbench exists to check one of those four things.

---

## 2. The testbench

### 2.1 Tools

The repository already uses **cocotb** (Python testbenches) with the **Icarus Verilog** simulator.
See [test/Makefile](../../test/Makefile) and [test/test.py](../../test/test.py). We keep that:

- Python makes protocol models quick to write.
- The Tiny Tapeout GitHub workflow already runs these tests.
- The same tests can run on the gate-level netlist (`make GATES=yes`), which catches
  synthesis-versus-simulation mismatches before tapeout.
- If Icarus becomes too slow for long randomized runs, Verilator is a drop-in alternative under
  cocotb.

### 2.2 End-to-end testbench structure

```
            ┌────────────────────────── cocotb test ──────────────────────────┐
            │                                                                 │
            │  program loader ──► chip under test (tt_um_... top level)       │
            │                         │ pins: ui_in / uo_out / uio_*          │
            │                         ▼                                       │
            │                  board model (wiring, pull-ups, delays)         │
            │                    │          │             │                   │
            │             device model   device model   monitor + timing      │
            │             (e.g. I2C      (e.g. UART     checker per bus       │
            │              EEPROM)        terminal)       (passive)           │
            │                    │          │             │                   │
            │                    └──────────┴──► scoreboard ◄┘                │
            └─────────────────────────────────────────────────────────────────┘
```

| Piece | What it does | Why it's separate |
|---|---|---|
| **Program loader** | Assembles a protocol program with our toolchain and loads it into the chip through whatever configuration path the architecture defines. | Reprogrammability is the point of the chip, so tests must exercise the real loading path, not poke internal memory. |
| **Board model** | Wires chip pins to device models. Resolves open-drain lines as wired-AND with pull-ups. Adds configurable pad and board delay, and slow rise times for I2C. | Bugs at the pins (wrong output-enable, two drivers on a line) only show up if the wiring is modeled honestly. |
| **Device models** | An independent implementation of the *other side* of each protocol: an I2C EEPROM, an SPI flash, a UART terminal, an SWD target, a JTAG target, a PS/2 keyboard, a CAN node. Each can inject faults (refuse to acknowledge, stretch the clock, send a bad stop bit, answer WAIT). | They must **not** share code with our protocol programs. If both sides come from the same misunderstanding of the spec, the test passes and the chip fails. |
| **Monitor and timing checker** | Passively watches each bus, decodes transactions on its own, and measures every edge against the spec limits in `docs/protocols/*.md`. | Gives check 2 (timing is legal) independently of whether the device model happened to accept the data. |
| **Scoreboard** | Compares what the program intended, what the monitor saw and what the device model received. | Gives check 1 (data is right). |

**Device models:** existing cocotb extension packages are on PyPI for UART, SPI, I2C and CAN
(`cocotbext-uart`, `cocotbext-spi`, `cocotbext-i2c`, `cocotbext-can`). They are worth evaluating as
a starting point; we haven't checked their quality or spec coverage yet. SWD, JTAG and PS/2 models
we will likely write ourselves.

### 2.3 Unit tests

Each hardware block gets its own small cocotb test with the block as the top level: the timer,
the shift register, the pin I/O cell, the sequencer and so on, once the architecture names them.
These check behavior that is hard to reach from the pins:

- every state-machine transition, including illegal ones
- counter limits and wrap-around
- buffer full and empty
- arbitration between contexts that want the same resource
- timeout firing at exactly the right cycle

They run in seconds, so they run on every commit.

### 2.4 Where it lives

```
test/
  Makefile                 # lists the test modules
  test.py                  # existing smoke test
  e2e/                     # end-to-end testbench and the five first test cases (see e2e/README.md)
    nets.py                # board model
    models/                # device models
    monitors.py            # protocol monitors and timing checkers
    reference.py           # pin-level stand-in for the chip, used until the design exists
  unit/                    # (later) one file per hardware block
```

---

## 3. Test cases

### 3.1 How they build up

Following Tara's progression, each protocol moves up these levels. A level is only attempted once
the one below passes.

| Level | What it covers | Example |
|---|---|---|
| 0. Smoke | After reset, every pin sits at its idle level | UART TX high, I2C lines released, SPI chip-select high, nothing driven that shouldn't be |
| 1. Directed | One normal transaction | Write one byte to an I2C EEPROM |
| 2. Back-to-back | Transactions with minimum gaps | 256 UART bytes with no idle time between them |
| 3. Error injection | The other side misbehaves | No acknowledge, framing error, SWD WAIT then FAULT, a glitch that looks like a start bit |
| 4. Stuck bus | The other side never responds | I2C target holds SCL low forever, PS/2 device never clocks. **This is what forces timeouts into the architecture.** |
| 5. Interleaving | Several protocols at once, or switching between them | UART receive running while I2C and SPI transactions happen |
| 6. Saturation | Buffers fill up | Device sends faster than the program drains |
| 7. Randomized | Random data, random legal timing on the other side | Random clock stretching, baud-rate error of ±2%, random acknowledge failures |

### 3.2 First high-level test cases

These are the first concrete cases to write. Each is defined only by pin-level behavior, so it can
be written before the architecture is chosen.

**TC-1: UART echo at 115,200 baud, 8N1 (8 data bits, no parity, 1 stop bit)**
- Device model sends bytes `0x00`–`0xFF` back to back. Then it repeats with its baud rate off by
  +2%, then by −2%.
- Program echoes each received byte on TX.
- **Pass:** all 768 bytes echoed in order. No framing errors reported. Every TX bit period within
  ±1% of nominal.
- **Why first:** UART receive is the protocol that can't be paused, and the cycle-level trace showed
  a hard 217-cycle window between bytes.

**TC-2: I2C write and read-back with an EEPROM model, 100 kHz and 400 kHz**
- Write 4 bytes to address 0x50, then read them back. The EEPROM model stretches the clock on
  random bits, and refuses to acknowledge for a while after a write (as real EEPROMs do).
- **Pass:** read data matches. The program retries after the refusal. The timing checker reports
  zero violations (including the maximum clock frequency). The bus ends with both lines released.
- Variant: the target holds SCL low for 100 ms. **Pass:** the program times out and reports an
  error within its configured limit, and does not hang.

**TC-3: SPI flash ID read in all four modes**
- Send the "read ID" command (`0x9F`) and read 3 bytes back, once in each of SPI modes 0–3, at
  1 MHz and at the fastest rate we claim.
- **Pass:** correct ID in all modes. The chip-select and clock idle levels match the mode.
- **Why:** this checks the "sample point independent of the clock edge" finding at speed.

**TC-4: SWD read of the debug port ID with a WAIT response**
- The target model answers the first two reads with WAIT, then OK with ID `0x2BA01477`.
- **Pass:** the program retries, gets the right ID with correct parity, and the turnaround clocks
  are where they should be (no two drivers fighting on SWDIO).

**TC-5: Interleaving: UART receive under load**
- UART receives a continuous 115,200 baud stream (TC-1's traffic) while the program performs I2C
  writes (TC-2) and SPI reads (TC-3) in a loop.
- **Pass:** zero UART bytes lost, and every I2C and SPI transaction is correct and timing-legal.
- **Why:** this is the single test that most directly shows whether the architecture can
  interleave. It combines the hardest protocol to pause with two that can pause.

---

## 4. Benchmarks

Each benchmark below has a definition precise enough that both of us would measure the same number.

| Benchmark | Definition | How it's measured |
|---|---|---|
| **Maximum rate per protocol** | Highest bit rate at which the level 1–3 tests pass with zero timing violations | Sweep the rate in simulation; confirm the top point on the gate-level netlist |
| **Response latency** | Cycles from an input event to the chip's first resulting pin change (examples: UART stop bit sampled → echo start bit; I2C acknowledge sampled → next SDA change) | Timestamps from the monitors |
| **Timing accuracy** | Worst-case error of generated edges against the programmed timing (for example UART bit period error in %, SPI clock duty cycle) and jitter | Timing checker statistics over a long randomized run |
| **Area** | Cells and utilization of the 8x4 tile area, total and per block | Tiny Tapeout GDS flow reports (the existing `gds` GitHub workflow) |
| **Interleaving capacity** | Largest set of protocols running at once at stated rates with zero violations and zero lost data | TC-5 extended: add protocols until something fails |
| **Switch cost** | Cycles to suspend one protocol at a safe point and resume another | Cycle count in a time-multiplexed test |
| **Program size** | Instructions (or bits) needed per protocol | Assembler output. A rough measure of how general the hardware is: a protocol that needs a huge program is poorly supported |

Program size is not in Tara's list. It's worth adding because the competition's main criterion is
reprogrammability for protocols the hardware wasn't designed for. A small, readable program for a
new protocol is the evidence for that.

---

## 5. Open questions

- **The program-loading path** depends on the architecture: a serial configuration port, or memory
  written over one of the protocols? The tests need it settled early.
- **Hardware-in-the-loop:** the repository has an FPGA workflow
  ([.github/workflows/fpga.yaml](../../.github/workflows/fpga.yaml)). Running the design on an FPGA
  against real devices (a real EEPROM, a real microcontroller's debug port) would catch
  spec-misreading bugs that simulation with our own models can't. Worth doing once one protocol
  works end to end.
- **Pad and board delays** used by the board model are guesses until we find Tiny Tapeout's
  numbers for the IHP shuttle.
