# Interleaving protocols: what the emulator needs

This document pulls together section 8 ("Emulator requirements") of each protocol file
([UART](uart.md), [SPI](spi.md), [I2C](i2c.md), [JTAG](jtag.md), [SWD](swd.md), [PS/2](ps2.md),
[CAN](can.md)). It answers one question: **what information and hardware do we need to interleave
these protocols at will?**

"Interleave" can mean two things, and we cover both:

- **(A) Concurrent:** several protocols run at the same time on separate pins, for example as
  hardware threads.
- **(B) Time-multiplexed:** the chip switches from one protocol to another, possibly reusing the
  same pins.

Most real designs will need both. For example, UART RX listens continuously while the CPU switches
between an SPI flash and an I2C sensor.

> **Example clock.** Cycle counts below assume `f_sys = 50 MHz` (20 ns). The real achievable clock
> on the Tiny Tapeout IHP shuttle is not yet known. Scale the numbers linearly.

---

## 1. Summary table

| | UART | SPI | I2C | JTAG | SWD | PS/2 | CAN |
|---|---|---|---|---|---|---|---|
| Pins (controller role) | 2 (+2 RTS/CTS) | 3 + 1 per CS | 2 | 4 (+TRST) | 2 | 2 | 2 (+STB) |
| Open-drain / bidirectional pins | none | MISO only in peripheral role; SIO in 3-wire | **SCL, SDA** | TDO (TAP role) | **SWDIO** (turnaround) | **CLK, DATA** | none with a transceiver |
| Who owns the clock | nobody (async, both ends time themselves) | controller | controller, but the target can stretch it | controller | host | **device** | nobody (async, every node resyncs) |
| Bit order | LSB first | configurable (usually MSB) | MSB first | LSB first | LSB first | LSB first | MSB first |
| Integrity check | parity (optional) | none | ACK/NACK | none (IR capture `01`) | parity + 3-bit ACK | odd parity + ACK | CRC-15, stuffing, ACK, form checks |
| Typical maximum standard rate | 115.2 kbaud (up to 3 Mbaud) | 1–50 MHz | 100 / 400 kHz (1 MHz Fm+) | 1–10+ MHz | 1–10+ MHz | 10–16.7 kHz | 125 k–1 Mbit/s |
| Sys cycles per bit at the example rate | 434 @115.2k | 5 @10 MHz | 125 @400k | 5 @10 MHz | 4 @12.5 MHz | ~3000 | 50 @1M, 200 @250k |
| Can the controller pause mid-transfer? | **No** (only between characters) | **Yes** (stop SCLK, CS held) | **Yes** (hold SCL low) | **Yes** (stop TCK low) | **Only at idle** (spec allows stopping SWCLK only after ≥8 idle cycles; mid-packet stop is unverified) | **Yes** for the host (hold CLK low) | **No** (only when the bus is idle) |
| Safe switch point | line idle after a stop bit | CS high (or SCLK parked) | after STOP + tBUF, or SCL held low | RTI / Pause-xR / TLR, TCK low | idle, after ≥8 idle cycles | host: CLK held low; device: between frames | bus idle; must see 11 recessive bits before rejoining |
| Context at the switch point | ~30 bits | ~30 bits | ~40 bits | ~110 bits | ~60 bits | ~20 bits | ~130–200 bits |
| Context mid-frame | ~100 bits | ~70 bits | ~60 bits | ~110 bits + scan buffer | ~80 bits | ~50 bits | ~350 bits (can't actually suspend) |
| Harder role | RX | peripheral | target | TAP | target | device | both (no roles) |

Takeaway: **in the controller role, SPI, I2C, JTAG and PS/2 (host) are "static".** The emulator owns
the clock and can stop mid-transfer for as long as it likes, so they interleave almost for free. SWD
is nearly as easy: packets are short (~46 bits) and the clock can stop for as long as needed
between them.
**UART and CAN are the exceptions.** They have no clock line, so once a frame starts it must finish
on time, and the other side can start sending at any moment. Every **peripheral/target role** is
hard real-time for the whole transaction too.

---

## 2. Primitive matrix

This shows which hardware primitives each protocol needs. ● = required, ○ = optional or only
needed for some roles, blank = not needed.

| Primitive | UART | SPI | I2C | JTAG | SWD | PS/2 | CAN |
|---|---|---|---|---|---|---|---|
| Drive pin high/low (push-pull) | ● | ● | | ● | ● | | ● |
| Drive-low / release (open-drain via OE) | | | ● | | | ● | ○ |
| Per-bit output-enable switch (turnaround) | | ○ | ● | ○ | ● | ● | |
| Read the pin back while driving or released | | | ● | | ● | ● | ● |
| 2-flop synchronizer + edge detect on inputs | ● | ○ | ● | ○ | ○ | ● | ● |
| Wait for edge or level (with timeout) | ● | ○ | ● | ○ | ○ | ● | ● |
| Programmable bit timer (fractional divider) | ● | ● | ● | ● | ● | ● | ● |
| Resync the timer to an observed edge | ● | | | | | | ● |
| Edge timestamp capture | ○ (auto-baud, missed start) | | | | | | ○ |
| Shift out | ● | ● | ● | ● | ● | ● | ● |
| Shift in at the same time (full duplex) | | ● | | ● | | | ● |
| Second synchronized output stream (TMS alongside TDI) | | | | ● | | | |
| Variable length >32 bits (streamed in chunks) | | ○ | | ● | ○ | | ● |
| Parity (XOR-reduce) | ○ | | | | ● | ● | |
| CRC unit | | ○ (SD) | ○ (SMBus PEC) | | | | ● CRC-15 |
| Bit stuffing / destuffing | | | | | | | ● |
| Compare sent bit with read-back bit (arbitration, bit error) | | | ○ (multi-controller) | | | | ● |
| Branch on received bits mid-frame | | | ● (ACK) | | ● (ACK → data or not) | ● (ACK) | ● (arbitration, ACK) |

The common core (timer, shifter, pin drive and sense, edge wait) is needed by every protocol. The
outliers that need dedicated thought are:

- **JTAG:** two output streams in lockstep.
- **SWD:** mid-frame turnaround plus branching on the ACK.
- **CAN:** stuffing, CRC, resync and per-bit read-back compare, all at 1 Mbit/s.

---

## 3. Case A: concurrent operation (separate pins)

### 3.1 Pin budget on Tiny Tapeout

Tiny Tapeout gives us **8 dedicated inputs (`ui_in`), 8 dedicated outputs (`uo_out`) and 8
bidirectional pins (`uio`, with per-pin `uio_oe`)**, plus clock and reset. Anything open-drain or
turnaround needs a `uio` pin:

| Protocol (controller role) | `uio` (bidir) | out | in |
|---|---|---|---|
| I2C | SCL, SDA (2) | | |
| PS/2 host | CLK, DATA (2) | | |
| SWD host | SWDIO (1) | SWCLK | |
| JTAG controller | | TCK, TMS, TDI | TDO |
| SPI controller (1 CS) | | SCLK, MOSI, CS | MISO |
| UART | | TX | RX |
| CAN (with transceiver) | | TXD | RXD |
| **Total** | **5 / 8** | **9 / 8** | **4 / 8** |

All seven in controller roles need 18 pins, under the 24 available. But the dedicated outputs are
over-subscribed by 1, so one output must move onto a spare `uio` pin (3 are left). In short, **all
seven protocols fit concurrently, just**, if the pin mux lets any protocol signal land on any
`uio` pin. Peripheral roles mostly swap out for in, which is easier.

Design implication: we need a **configurable pin mux**. Each logical signal maps to a physical
pin, and only `uio` pins support open-drain or turnaround.

### 3.2 Timing budget per concurrent context

Worst-case service interval each context needs (example clock 50 MHz):

| Context | Must act every... | Cycles @50 MHz | Notes |
|---|---|---|---|
| SPI / JTAG / SWD controller | whenever it chooses | any | Self-paced. Slower is always legal |
| I2C controller | whenever it chooses (≥ the minimum times) | any | Lengthening a phase is always legal |
| PS/2 host | ≤30 µs after each device CLK fall | 1500 | Or hold CLK low to pause |
| UART RX @115.2k | start edge latency ≤ ~T/16 = 540 ns, then every T = 8.7 µs | 27 / 434 | Jitter matters more than latency |
| UART RX @1 Mbaud | ≤ 62 ns / 1 µs | 3 / 50 | Needs hardware edge capture |
| CAN @250k | sample point and SYNC_SEG each bit; decide-to-drive window ~0.4–1.5 µs | ~20–75 | |
| CAN @1M | decide-to-drive window ~100–375 ns | **5–19** | Effectively needs hardware |
| SPI peripheral @5 MHz | ≤ half period = 100 ns | 5 | Needs a hardware shifter clocked by SCLK |
| I2C target @400k | sample within ~100 ns of SCL rise, or stretch | ~5 | Stretch buys time |
| JTAG TAP / SWD target @4 MHz | ≤ half period = 125 ns | ~6 | |

This leads to two architecture families:

1. **Barrel / fine-grained multithreaded CPU.** With N hardware threads, each thread is issued
   every N cycles, so per-thread latency is a deterministic `N / f_sys`. With 4 threads at 50 MHz
   each thread gets a slot every 80 ns. That is enough for every controller role, UART up to about
   1 Mbaud, and CAN up to about 250 kbit/s in pure software. It is not enough for 1 Mbit/s CAN or
   any fast peripheral role.
2. **Shared or multithreaded CPU plus per-pin hardware assists.** These are small units that take
   the bit-level deadline off the CPU: a timer, a shifter, an edge capture and a stuff/CRC engine.
   The CPU then works per byte or per field and only needs to keep up with byte-level deadlines.
   This is the usual microcontroller-peripheral approach. The question is how many assists fit in
   8x4 tiles.

The deciding information is the **minimum guaranteed service interval** each context needs. The
table above gives it. Everything slower than about 1 µs can be software on a thread. Everything
faster than about 100 ns needs hardware.

### 3.3 What concurrency requires

- **Deterministic scheduling.** Round-robin issue, or fixed time slots per context, so worst-case
  latency is a design-time number. Interrupt-style scheduling with variable latency breaks UART RX
  and CAN.
- **Per-context timers.** Each context has its own bit timer. They must not be shared or
  time-sliced.
- **Per-context register state.** Size it for the largest context (CAN mid-frame is ~350 bits;
  everything else is ≤110 bits plus buffers).
- **Shared resources need arbitration.** CRC and parity units, buffer memory and any SRAM macro.
- **Background "always-on" edge detectors.** For contexts that must never miss an event: UART RX
  start bits, I2C target START/STOP, the CAN SOF hard sync, and PS/2 device inhibit detection.

---

## 4. Case B: time-multiplexed operation (switching protocols)

### 4.1 When a switch is safe

| Protocol | Can be preempted mid-transaction? | Leaving the bus safe while away |
|---|---|---|
| SPI controller | Yes. SCLK parked at its CPOL idle level, CS held low | Drive CS high if the pins will be reused |
| I2C controller | Yes. Hold SCL low (SMBus devices time out after 25–35 ms) | Only reuse the pins after STOP; other traffic looks like START/STOP to devices |
| JTAG controller | Yes. TCK low in any state; best in RTI, Pause-xR or TLR | TCK low, TMS high; TMS/TDI may toggle while TCK is low |
| SWD host | Only between packets. ADIv5 allows stopping SWCLK only once the DP is idle, after ≥8 idle cycles | Don't clock while SWDIO carries other traffic |
| PS/2 host | Yes. Hold CLK low (inhibit; the device retransmits) | CLK must stay low, so CLK can't be shared |
| UART | **No**, only between characters | Deassert RTS / send XOFF, then drain in-flight characters |
| CAN | **No**, only at bus idle | TXD recessive or the transceiver in standby. Must see 11 recessive bits on return |
| Any peripheral/target role | **No**, only when not selected | The external controller decides when it's safe |

**Pin sharing rule:** two protocols may share a pin only if the "parked" protocol's devices ignore
traffic on that pin:

- SPI devices ignore traffic while their CS is high.
- A JTAG TAP ignores traffic while TCK isn't toggling.
- An SWD target ignores traffic while SWCLK is stopped.

The two protocols that **must not** share pins on a live bus:

- **CAN:** any low on TXD drives the bus dominant.
- **I2C:** activity on SDA while SCL is high creates spurious START/STOP conditions.

### 4.2 Switch cost

The switch cost is saving one context and restoring another. At a safe switch point every protocol
needs **≤200 bits** of state (most need ≤110). That fits in a few 32-bit registers, so a switch can
be a handful of cycles if contexts live in a register bank. Long JTAG scans and UART FIFOs need
buffer memory that stays put across switches rather than being saved and restored.

### 4.3 What a switch needs

- **A pin mux that is reprogrammable at runtime**, with defined "park" levels per pin for when a
  protocol is inactive.
- **Saved context** per protocol instance (sizes above).
- **Knowledge of the safe switch points.** A scheduler or the programmer must know which points are
  safe, from the table in 4.1. The ISA could expose a "yield" instruction that is only legal at
  those points.
- **Background listeners** for protocols that can't be paused. UART RX and CAN still need edge
  detection, or flow control asserted, while switched out. Otherwise switching away loses data.
  This is where case B collapses into case A: inbound-async protocols always need a concurrent
  context or a hardware buffer.

---

## 5. Hardware requirements

Ordered roughly by how many protocols depend on each one.

1. **Per-pin I/O cell:** output value, output enable (open-drain = OE toggling with OUT=0), input
   read-back, a 2-flop synchronizer, and rising/falling edge detection. *All 7.*
2. **Programmable bit timer per context** with a fractional divider (UART accuracy), plus the
   ability to restart the phase from an observed edge (UART start bit, CAN resync). *All 7.*
3. **Shift unit:** 1–32 bits per word, MSB/LSB-first selectable, shift-in and shift-out at the same
   time, chainable for long scans. *All 7.*
4. **Wait-for-edge/level with timeout** as an instruction or hardware event. *UART, I2C, PS/2, CAN,
   all peripheral roles.*
5. **Per-bit output-enable control inside a shift sequence** (turnaround). *I2C, SWD, PS/2, 3-wire
   SPI.*
6. **Compare-sent-with-read-back** (arbitration, bit error, clock-stretch detect). *I2C, CAN, SWD.*
7. **Parity and CRC unit** (XOR-reduce, a configurable LFSR for CRC-15 / CRC-8 / CRC-7/16). *SWD,
   PS/2, UART, CAN; optional elsewhere.*
8. **A second lockstep output stream** (TMS alongside TDI), or a general "N parallel output bits per
   clock" shifter. *JTAG.*
9. **Bit stuff/destuff engine** with a run counter. *CAN only*, but needed at the bit rate.
10. **Edge timestamp capture.** *UART RX (no missed start bits, auto-baud), CAN.*
11. **Deterministic multi-context scheduling**, with a context store of ≥200 bits per context
    (≥350 bits for mid-frame CAN). *Case A.*
12. **Runtime pin mux** with park levels. *Case B and shared pins.*

---

## 6. Open decisions for the team

1. **Controller roles only, or peripheral roles too?** Every controller role (except UART RX and
   CAN) is soft real-time. Peripheral roles roughly double the timing difficulty.
2. **Target rates.** Is "standard settings" (UART 115.2k, I2C 100/400k, SPI modes 0–3) enough? Or
   do we want CAN 1 Mbit/s and SPI ≥10 MHz, which force hardware assists?
3. **Barrel CPU vs CPU + assists vs a hybrid** (section 3.2). This depends on how many threads or
   assists fit in 8x4 tiles at IHP 130nm. The next research step is an area estimate.
4. **Achievable `f_sys`** on the IHP shuttle, and the Tiny Tapeout I/O mux and pad delay. Every
   number in this document scales with these.
5. **5 V buses.** PS/2 (and some I2C) are 5 V. The IHP sg13g2 I/O pads run at 3.3 V and are not
   documented as 5 V tolerant (see [ps2.md](ps2.md) §1), so plan on external level shifters.
6. **Stretch protocols** (USB low-speed, 10BASE-T) need NRZI, bit stuffing and Manchester coding
   at 1.5 / 10 Mbit/s. Do these at least fit the primitive list above? The CAN stuffing engine and
   the edge resync would carry over.

## 7. Verification status

The per-protocol files were drafted from memory and then fact-checked against primary specs (see
each file's References). Claims marked "(unverified)" there have not been confirmed.
