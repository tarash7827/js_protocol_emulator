# Transaction sequences, cycle by cycle

**Goal:** write out one real transaction for each of four protocols, at the level of individual
system clock cycles. Then look at what steps keep repeating. Those repeated steps are the
primitives the hardware has to provide. This is a bottom-up exercise: it assumes no architecture.

The four protocols were picked to span the design space:

| Protocol | Why it's here |
|---|---|
| SPI (mode 0, controller) | Simplest case: we generate the clock and nothing on the wire can surprise us. |
| I2C (controller, 100 kHz) | Open-drain pins, reading pins back, the other side can stretch the clock, and we branch on an acknowledge bit. |
| UART receive (8N1, 115,200 baud) | No clock line: we must lock onto the other side's timing from one edge and stay accurate for 10 bits. |
| SWD (host, read the debug ID register) | The data pin changes direction mid-packet, and we branch on a 3-bit response under a tight deadline. |

CAN is left out on purpose. It needs everything above plus bit stuffing, CRC and a decision on
every bit. Once the primitives below are settled, it's the stress test for them (see the end).

Acronyms are expanded in [docs/Terms/acronyms.md](../Terms/acronyms.md).

## Assumptions

- **System clock:** 50 MHz, so 1 cycle = 20 ns. The real Tiny Tapeout IHP clock is not known yet;
  scale the numbers.
- **Inputs:** every input passes through a 2-flip-flop synchronizer, so the chip sees a pin change
  2–3 cycles after it happens. The delay is constant to within 1 cycle.
- **Pad and board delay:** about 1 cycle each way. This is a guess and must be measured.
- **Open-drain** means "pull" (output-enable on, output value 0) or "release" (output-enable off,
  so the external pull-up takes the line high).

## Notation

The traces below use a small set of step types. This is not a proposed instruction set, just a
consistent way to write the sequences down so the common steps stand out.

```
drive   PIN = 0 | 1 | next_bit    push-pull output (output-enable on)
pull    PIN                       open-drain low (output 0, output-enable on)
release PIN                       output-enable off; line floats to its pull-up
wait    N                         N system cycles after the previous step
wait_until PIN rise|fall|==0|==1 [timeout N]
sample  PIN -> shift_in           take the synchronized value into the receive shift register
sample  PIN -> flag               take one value for a decision (acknowledge bit, start check)
if / goto                         branch on a flag
repeat  K { ... }                 loop
```

`next_bit` means "the next bit out of the transmit shift register" (bit order is set per protocol).

---

## 1. SPI controller, mode 0: exchange one byte

Mode 0 means the clock idles low, both sides sample on the rising edge, and data changes on the
falling edge. We choose SCLK = 5 MHz (system clock / 10), so half a clock period is **5 cycles**.

### Sequence

```
drive CS   = 0
drive MOSI = next_bit              # bit 7 must be on the wire before the first rising edge
repeat 8 {
    wait 5
    drive SCLK = 1                 # peripheral samples MOSI here
    sample MISO -> shift_in        # we sample MISO here (see the timing note)
    wait 5
    drive SCLK = 0
    drive MOSI = next_bit          # same cycle as the falling edge (ignored after the last bit)
}
wait 5
drive CS = 1
```

### Timeline

| Cycle | Event |
|---|---|
| 0 | CS low, MOSI = bit 7 |
| 5, 15, 25 … 75 | SCLK rises, sample MISO (8 times) |
| 10, 20 … 80 | SCLK falls, MOSI = next bit |
| 85 | CS high. **Total 85 cycles = 1.7 µs** |

### Cycle-level detail for the first bit

This shows why the input synchronizer matters even in the "easy" protocol:

| Cycle | SCLK | MISO at the pin | MISO as the chip sees it (after the synchronizer) |
|---|---|---|---|
| 0 | 0 | old value; peripheral starts driving bit 7 when it sees CS fall | old |
| 1–2 | 0 | bit 7 appears (pad delay + peripheral clock-to-output) | old |
| 3–4 | 0 | bit 7 | bit 7 arrives |
| 5 | **rise** | bit 7 | bit 7, **sampled here** |
| 10 | fall | peripheral starts changing to bit 6 | bit 7 |
| 12–13 | 0 | bit 6 | still bit 7 |
| 14–15 | **rise** at 15 | bit 6 | bit 6, sampled at 15 |

**Finding: the sample point must be programmable separately from the clock edge.** The value the
chip samples at a rising edge reflects the pin about 3 cycles earlier. At 5 MHz there is slack. At
12.5 MHz (half period = 2 cycles) sampling "at the rising edge" would catch the *previous* bit. Real
SPI controllers solve this with a "delayed sample" option that samples a few cycles late. We need
the same knob: "sample N cycles after the edge", not "sample on the edge".

**Decisions inside the transaction:** none. The controller can also stop SCLK at any point for as
long as it likes, so there is no deadline at all.

---

## 2. I2C controller, 100 kHz: write one byte (0x42) to target address 0x50

Both pins are open-drain. The bytes on the wire are `0xA0` (7-bit address 0x50, then 0 for "write"),
the target's acknowledge, `0x42`, the target's acknowledge, then STOP.

### Timing constants (from [i2c.md](../protocols/i2c.md), at 50 MHz)

| Constraint | Spec minimum | Cycles | We use |
|---|---|---|---|
| Hold after START (tHD;STA) | 4.0 µs | 200 | 250 |
| SCL low (tLOW) | 4.7 µs | 235 | 250 |
| SCL high (tHIGH) | 4.0 µs | 200 | 250 |
| Data setup before SCL rises (tSU;DAT) | 250 ns | 13 | ≥ 225 (falls out of the above) |
| Setup before STOP (tSU;STO) | 4.0 µs | 200 | 250 |
| Bus free between STOP and START (tBUF) | 4.7 µs | 235 | 250 |

**Finding: meeting every minimum is not enough.** Using exactly tLOW + tHIGH (435 cycles) with fast
rise times gives a clock *above* 100 kHz, which breaks the maximum-frequency rule. The program has
to honor both the per-phase minimums and the overall period (≥ 500 cycles). We use 250 + 250.

### Sequence

```
# precondition: bus idle (SCL and SDA both read 1 for >= 250 cycles)
pull SDA                                   # START: SDA falls while SCL is high
wait 250
pull SCL
repeat 2 bytes {                           # 0xA0, then 0x42
    repeat 8 {
        wait 25                            # let SCL settle low before touching SDA
        if next_bit == 1: release SDA  else: pull SDA
        wait 225
        release SCL
        wait_until SCL == 1  timeout T     # the target may hold SCL low (clock stretching)
        wait 125
        sample SDA -> flag                 # multi-controller only: drove 1 but read 0 = lost arbitration
        wait 125
        pull SCL
    }
    # acknowledge bit: the target drives SDA
    wait 25
    release SDA
    wait 225
    release SCL
    wait_until SCL == 1  timeout T
    wait 125
    sample SDA -> ack                      # 0 = acknowledge, 1 = not acknowledged
    wait 125
    pull SCL
    if ack == 1: goto stop                 # target did not answer
}
stop:
wait 25
pull SDA
wait 225
release SCL
wait_until SCL == 1  timeout T
wait 250
release SDA                                # STOP: SDA rises while SCL is high
wait 250                                   # bus free time before any new START
```

### Timeline (no clock stretching, SCL seen high 10 cycles after release)

| Cycle | Event |
|---|---|
| 0 | START (SDA pulled low) |
| 250 | SCL pulled low; bit loop begins |
| each bit | +25 set SDA, +250 release SCL, +260 SCL seen high, +385 sample, +510 pull SCL |
| 250 + 18 × 510 = 9,430 | end of second acknowledge bit |
| 9,940 | STOP (SDA released while SCL is high) |
| **10,190** | bus free. **About 204 µs for 2 bytes** |

### Findings

- **The timing reference switches mid-bit.** SCL's low phase is timed from our own action (pull).
  Its high phase is timed from an *observed* event (SCL actually going high), because the target
  may stretch the clock and the rise time depends on the pull-up. So "wait N cycles after the
  observed edge" is required, not only "wait N cycles after my last action".
- **Pins must be read back while released.** That's how we see clock stretching on SCL, and the
  acknowledge and arbitration on SDA.
- **An unbounded wait needs a timeout.** A target that holds SCL low forever hangs the program.
  This is one concrete case for Tara's question about whether we need timeout mechanisms: yes.
- **Ordering rule:** SDA may only change while SCL is low, except for START and STOP. That is a
  rule the *program* must follow; the hardware can't know it.
- **Decision deadline:** after sampling the acknowledge bit there are about 150 cycles (3 µs)
  before the next SDA change. And the controller can legally hold SCL low longer if it needs more
  time. **Soft deadline.**

---

## 3. UART receive, 8N1 at 115,200 baud

There is no clock line. One bit lasts 50,000,000 / 115,200 = **434.03 cycles** (we use 434).

### Sequence

```
idle:
wait_until RX fall                         # start bit edge; time E = when the chip saw it
wait 217                                   # half a bit: middle of the start bit
sample RX -> flag
if flag == 1: goto idle                    # it was a glitch, not a start bit
repeat 8 {
    wait 434
    sample RX -> shift_in                  # least significant bit first
}
wait 434
sample RX -> flag                          # stop bit
if flag == 0: framing error (or a break, if all data bits were 0 too)
deliver byte
goto idle
```

### Timeline (relative to the start edge E)

| Cycle | Sample |
|---|---|
| 217 | middle of the start bit (must read 0) |
| 651, 1,085 … 3,689 | data bits 0 through 7 |
| 4,123 | middle of the stop bit (must read 1) |
| 4,340 | earliest possible start edge of the next byte |

### Findings

- **One observed edge sets the timing for 10 bits.** After the start edge everything is open-loop
  timing from our own counter. So the counter's accuracy is what matters.
- **Integer division is fine at 115,200, not at fast rates.** At 115,200 the rounding error is
  0.007% per bit (0.3 cycles by the stop bit), and synchronizer jitter is ±1 cycle (0.2% of a bit).
  At 3 Mbaud a bit is 16.67 cycles; rounding to 17 is a 2% error per bit. That uses roughly 40% of
  the total clock-mismatch budget before the sender's error is counted. **A fractional bit-period
  counter is needed above roughly 1 Mbaud at 50 MHz.**
- **Hard deadline between bytes:** from the stop-bit sample (4,123) to the earliest next start edge
  (4,340) there are **217 cycles**. In that window the byte must be handed off and the receiver
  must be watching for the next falling edge again. At 1 Mbaud this window is only 25 cycles.
- **Missing the start edge loses the byte.** If the receiver is busy with something else when the
  edge arrives, nothing on the wire will repeat it. This is the core reason UART receive needs
  either its own always-running context or hardware that records the edge time.
- **Transmit is the easy mirror image:** drive 0, wait 434, eight times `drive TX = next_bit` plus
  `wait 434`, drive 1, wait 434. That is fully open-loop with no decisions.

---

## 4. SWD host: read the debug port ID register

SWD (Arm's 2-wire debug protocol) has a clock pin (SWCLK) that we drive and one data pin (SWDIO)
that both sides take turns driving. We choose SWCLK = 6.25 MHz (system clock / 8): **8 cycles per
SWD clock**.

Edge rules (from Arm's probe documentation, flagged in [swd.md](../protocols/swd.md)): the host
changes SWDIO on the falling edge, the target samples on the rising edge. When the target drives,
it changes SWDIO on the rising edge and the host samples on the next rising edge.

### The packet, one SWD clock per row

| SWD clocks | Who drives SWDIO | Content |
|---|---|---|
| 0–7 | host | request: start 1, debug-port 0, read 1, address bits 0 0, parity 1, stop 0, park 1 (= `0xA5`, least significant bit first) |
| 8 | nobody | turnaround (host lets go of the line) |
| 9–11 | target | 3-bit acknowledge: OK = `1 0 0` in wire order, WAIT = `0 1 0`, FAULT = `0 0 1` |
| 12–43 | target | 32 data bits, least significant first |
| 44 | target | parity of the data |
| 45 | nobody | turnaround (target lets go; host takes the line back) |
| 46–53 | host | at least 8 idle clocks with SWDIO = 0 before stopping the clock |

### Sequence

```
repeat 8 {                                 # request
    drive SWCLK = 0
    drive SWDIO = next_bit
    wait 4
    drive SWCLK = 1
    wait 4
}
drive SWCLK = 0
release SWDIO                              # turnaround
wait 4; drive SWCLK = 1; wait 4
repeat 3 {                                 # acknowledge
    drive SWCLK = 0; wait 4
    drive SWCLK = 1
    sample SWDIO -> shift_in
    wait 4
}
if ack != OK: goto turnaround_and_retry    # <- decision deadline, see below
repeat 33 { same as acknowledge loop }     # 32 data bits + parity
check parity (even, over the 32 data bits)
turnaround: one clock with SWDIO released
repeat 8 { drive SWDIO = 0; one clock }    # idle
```

### Timeline

46 SWD clocks for the packet plus 8 idle clocks = 54 × 8 = **432 cycles ≈ 8.6 µs**.

### Findings

- **The data pin changes direction twice inside one packet, at exact clock boundaries.** Output-
  enable has to be switchable on any given bit, in step with the clock.
- **This is the tightest decision deadline among the controller-side protocols.** The last
  acknowledge bit is sampled during clock 11. On a read, OK means "keep clocking with the line
  released for 33 more clocks". WAIT or FAULT means "one turnaround clock, then the host drives".
  The paths split at clock 12 or 13, so the decision must be made within about **8–12 cycles**.
  Our fact-check found the spec only allows stopping SWCLK when the debug port is idle, so stalling
  mid-packet to buy time is not clearly legal. Options: a fast branch, a slower SWCLK, or making the
  acknowledge branch part of the hardware bit-step itself.
- **Parity is needed twice:** generate it for the request (over 4 bits) and check it on the data
  (over 32 bits). A one-cycle "XOR all bits of the shift register" operation covers both.

---

## 5. What keeps repeating: the common primitives

| Step type | SPI | I2C | UART receive | SWD | Notes |
|---|---|---|---|---|---|
| Wait N cycles (own timer) | ● | ● | ● | ● | N up to ~500 here; up to ~30 ms for timeouts (PS/2, SMBus) |
| Wait for a pin edge or level | | ● (stretch) | ● (start bit) | | needs a **timeout** |
| Wait N cycles **after an observed edge** | | ● | ● | | the timer restarts from the edge |
| Drive a pin push-pull | ● | | | ● | |
| Pull low / release (open-drain) | | ● | | ● (release only) | |
| Change several pins in the same cycle | ● (SCLK + MOSI) | | | ● (SWCLK + SWDIO) | JTAG needs this too (TCK + TMS + TDI) |
| Shift out next bit | ● | ● | | ● | most significant first (SPI, I2C), least significant first (SWD, UART) |
| Sample into shift register | ● | | ● | ● | sample point programmable vs the edge |
| Sample into a flag and branch | | ● (ack) | ● (start, stop) | ● (ack) | |
| Repeat K times | ● (8) | ● (8, 9) | ● (8) | ● (8, 3, 33) | counts up to 33 here; JTAG scans need thousands |
| Parity | | | (optional) | ● | XOR over the shift register |
| Read back a pin we're releasing | | ● | | | arbitration, stretching |

### The shape that falls out: an inner bit loop and an outer decision layer

Every trace above is a short **bit loop** repeated K times, wrapped in a few **decisions** at
transaction boundaries:

| Protocol | Bit loop period (example rate) | Where decisions happen | Deadline for the decision |
|---|---|---|---|
| SPI 5 MHz | 10 cycles | none inside a transfer | none (clock can stop anywhere) |
| I2C 100 kHz | ~510 cycles | acknowledge every 9 bits; arbitration every bit (multi-controller only) | ~150 cycles, extendable by holding SCL low |
| UART receive 115,200 | 434 cycles | start-bit check, stop-bit check | 217 cycles between bytes, **hard** |
| SWD 6.25 MHz | 8 cycles | acknowledge after bit 11 | ~8–12 cycles, **hard** unless SWCLK is slowed |

This suggests a two-level structure worth testing against the other protocols:

1. **A bit-step unit** that runs one "bit template" K times by itself. A template is: wait (timer,
   or pin condition with timeout, or offset from an observed edge), drive and release up to a few
   pins, sample a pin into the shift register or a flag, and count. This handles every deadline in
   the 8–500 cycle range without software involvement.
2. **A sequencer** (a small processor) that sets up templates and makes the decisions between them:
   acknowledge or not, framing error, retry. It runs at byte and field boundaries, where the
   deadlines are hundreds of cycles, except for SWD.

**SWD's acknowledge branch is the case that tests this split.** Either the sequencer must branch in
under ~10 cycles, or the bit-step unit needs a simple "if the sampled value is X, switch to
template B" capability.

## 6. Next steps

- Write the same trace for **JTAG** (two outputs change together per clock, long scans), **PS/2**
  (the device generates the clock, so we are the follower), and **CAN** (bit stuffing, CRC and a
  decision on every bit). CAN is the real test of whether the bit-step idea holds at 1 Mbit/s.
- Write the **peripheral-side** version of one protocol (SPI peripheral or I2C target), where every
  step is triggered by an external edge.
- Turn section 5 into a first-cut list of hardware blocks and estimate their area at IHP 130 nm.
