# SPI

Serial Peripheral Interface is a synchronous, full-duplex, single-controller serial bus originated
by Motorola and never formally standardized; behavior is a de facto convention plus each device's
datasheet. A controller (historically "master") drives the clock (SCLK) and a per-peripheral
active-low chip select (CS/SS); data moves simultaneously controller->peripheral on MOSI (COPI/SDO)
and peripheral->controller on MISO (CIPO/SDI). Used for flash, ADC/DAC, displays, sensors, SD cards
(SPI mode), radio transceivers. Peripherals are passive: they shift only when clocked while selected.

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull / open-drain | Idle level | Notes |
|---|---|---|---|---|
| SCLK | Controller | Push-pull | CPOL (0 or 1) | Only toggles while a CS is asserted (convention, not a hard rule). |
| MOSI / COPI | Controller | Push-pull | Don't care (often last bit or 1) | Value ignored when no CS asserted. |
| MISO / CIPO | Selected peripheral | Push-pull, **tri-stated when CS deasserted** | Hi-Z (pull-up/down optional) | Shared by all peripherals; only the selected one may drive. |
| CS_n / SS_n (one per peripheral) | Controller | Push-pull | High (inactive) | Active low on almost all devices; a few are active high. |
| SIO / SDIO (3-wire variant) | Controller then peripheral | Push-pull, bidirectional | Hi-Z / held by controller | Replaces MOSI+MISO; needs a turnaround (see below). |
| IO0..IO3 (dual/quad) | Both, direction set per phase | Push-pull, bidirectional | Hi-Z | Flash-specific extensions; IO2/IO3 double as WP#/HOLD#. |

Bidirectional/turnaround: the 3-wire variant (common on sensors, e.g. ADI, ST "SDIO") multiplexes
one data pin. The controller drives command/address bits, then releases the pin (Hi-Z) and the
peripheral drives read data. Turnaround is device-specific: some require a dummy clock, many switch
on the edge following the last command bit. Dual/Quad SPI (and QPI/Octal/DDR in NOR flash, JESD216
SFDP describes them) send 2/4/8 bits per clock with direction changes and "dummy" cycles between
address and data; listed here only for completeness.

## 2. Frame format

SPI has **no header, footer, address, start bit, parity, CRC or bit stuffing** at the link layer.
A frame is simply "the bits clocked while CS is asserted". Word size is device-defined: 8 bits is
universal; 16, 24, 32 bits and odd sizes (e.g. 12-bit DAC words, 9-bit display command/data) occur.

- Bit order: **MSB first** by convention and on nearly all devices; LSB first exists (some
  controllers configurable, a few devices). Must be a per-channel config bit.
- Typical device-level framing (not part of SPI): `[command 8b][address 0/16/24/32b][dummy 0..n
  clocks][data N bytes]`. For register sensors: `[R/W 1b][MB/auto-inc 1b][addr 6b][data 8b..]`.
- Integrity checks only at higher layers (e.g. SD card SPI mode: CRC7 poly x^7+x^3+1 on commands,
  CRC16-CCITT x^16+x^12+x^5+1 on data, CRC optional after init; some automotive ICs add CRC-8/CRC-3
  fields). Not part of SPI.

Clock modes (CPOL = idle clock level, CPHA = which edge samples):

| Mode | CPOL | CPHA | SCLK idle | Data sampled on | Data changed on |
|---|---|---|---|---|---|
| 0 | 0 | 0 | Low | Rising (leading) | Falling (trailing); first bit valid at CS fall |
| 1 | 0 | 1 | Low | Falling (trailing) | Rising (leading) |
| 2 | 1 | 0 | High | Falling (leading) | Rising (trailing); first bit valid at CS fall |
| 3 | 1 | 1 | High | Rising (trailing) | Falling (leading) |

Both ends sample and shift on the same edges. With CPHA=0 the transmitter must present bit 7 on its
data line **before** the first clock edge, i.e. the peripheral drives MISO from the CS-falling edge.

ASCII bit-level frame, mode 0, 8-bit, MSB first:

```
CS_n  ‾‾‾‾\____________________________________________________/‾‾‾‾
SCLK  ________/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\___________________
MOSI  ----< 7 >< 6 >< 5 >< 4 >< 3 >< 2 >< 1 >< 0 >--------------
MISO  zzzz< 7 >< 6 >< 5 >< 4 >< 3 >< 2 >< 1 >< 0 >zzzzzzzzzzzzzz
              ^   sampled on each rising edge; changed on falling
```

Mode 1 (CPHA=1): the first (leading, rising) edge launches bit 7, the trailing (falling) edge
samples it; the data line is not required to be valid at CS fall.

Daisy chaining: peripherals' MISO -> next peripheral's MOSI, single shared CS. The chain is one
long shift register; for N devices of W bits, the controller clocks N*W bits, the word for the
**last** device in the chain goes out first, and data is latched by all devices on CS rising edge.
Requires devices designed for it (shift-register style, e.g. 74HC595, many LED drivers, some ADCs).

## 3. How a transaction is split up

```
bit (1 SCLK cycle) -> word (8/16/... bits, device defined) -> transfer/frame (CS low ... CS high)
   -> transaction (one or more frames, e.g. "write enable" frame then "page program" frame)
```

- The **only** boundary marker on the wire is CS: falling edge = start of frame (resets the
  peripheral's bit counter and command decoder), rising edge = end of frame (many devices latch or
  execute here, e.g. flash starts programming, DAC updates output, daisy chain latches).
- Word boundaries inside a frame are implicit (bit counting). Some devices let the controller keep
  CS low and stream bytes (auto-increment address).
- Partial words (CS raised mid-byte) are typically discarded or cause the command to be ignored.

## 4. Timing

| Use | Typical SCLK |
|---|---|
| Legacy / MCU peripherals, sensors | 100 kHz - 10 MHz |
| ADCs/DACs, displays | 10 - 50 MHz |
| SPI NOR flash (single I/O) | 50 - 133 MHz (some reads have lower max, e.g. 03h READ ~50 MHz) |
| SD card SPI mode | 100 - 400 kHz during init, up to 25 MHz (50 MHz high-speed) |

No standard rate set; every limit is from the device datasheet.

- Clock source: **controller-provided**. No minimum frequency for most devices (fully static), so
  the controller may stretch any clock phase arbitrarily. Exceptions: some devices impose a CS-low
  timeout or watchdog (vendor-specific; e.g. some PMICs/sensors reset the interface after ~ms of
  inactivity) — check datasheets.
- Sampling point: the sampling edge (table above). Receiver needs data stable t_SU before and t_H
  after that edge. Typical datasheet values: t_SU 2-10 ns, t_H 2-10 ns at 10-50 MHz devices;
  MISO valid-after-clock t_V 5-15 ns. These are vendor-specific.
- CS timing: t_CSS (CS fall to first edge) and t_CSH (last edge to CS rise) typically 5-50 ns;
  t_CSD/t_SHSL (minimum CS high between frames) typically 10-100 ns (flash: 30-50 ns typical).
- Clock duty cycle: datasheets specify min t_CLKH / t_CLKL (usually ~45% of period at max rate).
- Clock mismatch tolerance: N/A (single shared clock). Round-trip delay (SCLK out -> MISO back) is
  what limits controller read rate; many controllers offer a delayed-sample option.

## 5. Flow control

None in SPI itself. No ACK/NAK, no clock stretching, no arbitration (single controller). The
peripheral cannot slow the controller and cannot signal that it is absent: a missing peripheral
reads as whatever the MISO pull resistor gives (0x00 or 0xFF).

Flow control, if any, is at device/application level:
- Status polling (e.g. flash RDSR 05h, poll WIP bit until 0).
- Separate side-band pins: DRDY/INT/BUSY/READY output from peripheral; HOLD# pin on flash pauses a
  transfer without deselecting.
- Fixed dummy cycles before read data (flash fast read) instead of a handshake.

## 6. Error handling

Nothing is detectable on the wire by SPI itself (no parity/CRC/ACK). Failure modes and higher-level
mitigations:

| Error | Detection | Recovery |
|---|---|---|
| Bit error / noise | Only via device CRC fields or read-back verify | Retry frame |
| Bit-count misalignment (glitch on SCLK) | Not detectable until data is wrong | Deassert CS: resynchronizes framing |
| Missing/unpowered device | MISO stuck at pull level; read a known ID register | Report to software |
| Mode mismatch (CPOL/CPHA) | Data shifted by one bit / garbage | Config fix |
| Bus contention (two CS active) | Not detectable | Design rule: one CS at a time |

CS deassertion is the universal "reset to known state" mechanism. SD cards in SPI mode return R1
status bytes and data tokens with CRC — that is SD protocol, not SPI.

## 7. Transaction sequence

Write (e.g. register write, mode 0, MSB first):
1. Drive SCLK to CPOL idle, CS_n high.
2. Assert CS_n low; wait t_CSS.
3. For each bit: put bit on MOSI, wait half period, raise SCLK (peripheral samples), wait half
   period, lower SCLK.
4. Send command/address byte(s), then data byte(s); ignore MISO (or capture status).
5. Wait t_CSH, deassert CS_n high; peripheral latches/executes. Hold CS high >= t_CSD.

Read (full-duplex; e.g. 8-bit command then 8-bit data):
1. Assert CS_n. Peripheral drives MISO (bit 7 valid immediately in CPHA=0).
2. Clock out command byte on MOSI (MISO during this byte is often don't-care or status).
3. Clock 8 more bits with MOSI = dummy (0x00/0xFF); sample MISO on each sampling edge.
4. Deassert CS_n; peripheral tri-states MISO.

```
          | command 0x9F (read ID)          | data byte 0               |
CS_n  ‾‾‾\_______________________________________________________________/‾‾‾
SCLK  ____/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_____
MOSI  ---<1 ><0 ><0 ><1 ><1 ><1 ><1 ><1 >xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx---
MISO  zzzzxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx<d7><d6><d5><d4><d3><d2><d1><d0>zzzz
```

3-wire read: controller drives command bits on SIO, releases SIO after last command bit
(device-specific turnaround, sometimes one dummy clock), then samples peripheral-driven data.

## 8. Emulator requirements

- **Pins**: 4 for one peripheral (SCLK out, MOSI out, MISO in, CS_n out) + 1 per extra CS.
  3-wire: 3 pins, SIO bidirectional with OE control. Quad: 6 pins (4 bidirectional). Peripheral
  role: SCLK/MOSI/CS_n are inputs, MISO is output with OE driven by CS_n. All push-pull; no
  open-drain needed. Per-pin output-enable required for MISO (peripheral) and SIO (3-wire).
- **Bit-level primitives**:
  - Shift register out + in simultaneously (full duplex), configurable width (1-32 bits), MSB/LSB
    first.
  - Controller: generate SCLK edges with a programmable divider; launch on one edge, sample on the
    other; CPOL/CPHA selectable (4 modes = which edge samples + idle level + pre-load first bit).
  - Peripheral: wait for edge on SCLK (rising/falling selectable), wait for CS_n level/edge,
    2-flop synchronizer + edge detect on SCLK/CS/MOSI; immediately drive first MISO bit on CS fall
    (CPHA=0).
  - Tri-state/OE control for MISO/SIO; turnaround with programmable dummy clocks.
  - Optional: CRC7/CRC16 engine is useful for SD-card but not required for SPI.
  - No parity, no bit stuffing, no oversampling needed.
- **Tightest timing**:
  - Controller: half-period of SCLK. Because the controller owns the clock, the emulator can run
    at any rate it can sustain; e.g. 10 MHz SCLK = 50 ns half-period. Practical ceiling is set by
    the chip's system clock: with a divider of >=2 sys-clocks per SCLK phase, SCLK <= f_sys/4.
    Accuracy: only duty cycle >= device t_CLKH/t_CLKL and setup/hold matter; jitter is harmless.
  - Peripheral: must react to externally-driven SCLK. After a launching edge, MISO must be valid
    within t_V of the device being emulated, and certainly before the next sampling edge
    (half-period). With a 2-flop synchronizer the input-to-output latency is ~3-4 sys clocks, so
    peripheral-mode SCLK is limited to roughly f_sys/8 .. f_sys/10 (e.g. ~5 MHz at 50 MHz sys
    clock) unless SCLK directly clocks a hardware shift register. Tiny Tapeout I/O path delays
    (mux + pads, tens of ns) further cap achievable rates — uncertain, measure.
- **Hard real-time segments**:
  - Controller: essentially none. SPI is static; the controller may stop SCLK at idle level between
    any two bits with CS held, for arbitrary time, and resume (unless the target device has a
    vendor-specific timeout). Safest switch points: between frames (CS high), where MOSI/SCLK pins
    can be repurposed for another protocol as long as this device's CS stays deasserted.
  - Peripheral: the whole CS-low window is hard real time (must follow every SCLK edge). Safe
    switch point is only while CS_n is high.
  - Pin sharing: SCLK/MOSI/MISO can be shared with other protocols only if every SPI device's CS
    stays high; MISO from SPI devices is Hi-Z then.
- **Context to save/restore** (per channel): shift data 32 b + bit counter 6 b + word length 6 b +
  mode (CPOL, CPHA, LSB-first, 3-wire dir) 4 b + clock divider ~16 b + CS select 3-4 b + SCLK/
  CS state 2 b ~= 70 bits. Between frames only config (~30 bits) is live.
- **Role differences**: Controller is easy (fully static, emulator sets the pace, timing is
  generated not tracked). Peripheral is harder: latency-critical response to external edges, must
  present first bit at CS fall in CPHA=0, must tri-state MISO promptly on CS deassert, and cannot
  be preempted while selected. A hardware SCLK-clocked shift register would remove the latency
  limit.

## References

- Motorola, "SPI Block Guide V04.01" (S12 SPIV4), 2004 — closest to an original definition of
  CPOL/CPHA (sections 4.4.2/4.4.3). The NXP URL S12SPIV4.pdf now returns 404; mirror:
  https://web.pa.msu.edu/people/edmunds/Disco_Kraken/SPI_Documents/motorola_freescale_nxp_spi_manual_2000.pdf
- Wikipedia, "Serial Peripheral Interface" (mode table, CPHA=0 first bit at SS assertion, daisy
  chain), used to verify the clock-mode table: https://en.wikipedia.org/wiki/Serial_Peripheral_Interface
- NXP/Freescale MC68HC11 Reference Manual, SPI chapter (origin of the interface).
- Analog Devices, "Introduction to SPI Interface", Analog Dialogue 52-09 (2018).
  https://www.analog.com/en/resources/analog-dialogue/articles/introduction-to-spi-interface.html
- Texas Instruments, "KeyStone Architecture SPI User Guide" SPRUGP2A (mode/timing tables).
- JEDEC JESD216 (SFDP) — describes dual/quad/octal flash read modes and dummy cycles.
- SD Association, Physical Layer Simplified Specification, section 7 "SPI Mode" (CRC7/CRC16).
- Example device timings: Winbond W25Q128JV datasheet (t_SHSL, t_CLQV, 133 MHz).
- Open Source Hardware Association, "A Resolution to Redefine SPI Signal Names" (COPI/CIPO).
  https://www.oshwa.org/a-resolution-to-redefine-spi-signal-names/
