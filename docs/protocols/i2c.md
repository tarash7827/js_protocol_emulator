# I2C

I2C (Inter-IC bus, NXP UM10204) is a two-wire, half-duplex, multi-drop, multi-controller serial bus
for board-level peripherals (EEPROMs, sensors, PMICs, RTCs). A **controller** (formerly "master")
generates the clock and START/STOP conditions and addresses a **target** (formerly "slave") with a
7- or 10-bit address. Both lines are open-drain with pull-up resistors, giving wired-AND behaviour
that enables ACK signalling, clock stretching by targets, and lossless arbitration between
controllers. SMBus and PMBus are stricter derivatives (timeouts, minimum clock rate).

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull / open-drain | Idle level | Notes |
|---|---|---|---|---|
| SCL | Controller (any target may hold it low to stretch) | Open-drain + external pull-up | High | Bidirectional in effect: controller must read SCL back to detect stretching and for clock sync between controllers. |
| SDA | Transmitter of current bit: controller for address/write data/controller ACK; target for read data/target ACK | Open-drain + external pull-up | High | Bidirectional. Ownership turns around at every ACK bit and after the address byte of a read. No explicit turnaround cycle: the low SCL phase is the turnaround window. |

- Logic thresholds (fixed-level devices): VIL <= 0.3 VDD, VIH >= 0.7 VDD.
- Pull-up sized from rise-time limit and bus capacitance: Rp(max) = tr / (0.8473 * Cb); Rp(min) = (VDD - VOL(max)) / IOL.
- Hs-mode (3.4 MHz) controllers use a current-source pull-up on SCL; Ultra Fast-mode (UFm, 5 MHz) is
  push-pull, unidirectional (no ACK, no stretching), and is effectively a different bus. Both are out of
  scope for this emulator unless noted.
- Emulation on Tiny Tapeout: "drive low" = OE=1, OUT=0; "release" = OE=0. Never drive high. An
  external pull-up is required (the TT pad may have weak internal pulls; do not rely on them for spec rise times).

## 2. Frame format

No header/footer beyond the bus conditions. Everything is bytes, **MSB first**, each followed by a
9th ACK/NACK bit. No parity, no CRC, no bit stuffing (SMBus adds an optional CRC-8 PEC byte,
polynomial x^8 + x^2 + x + 1 = 0x07, sent as a normal data byte).

Bus conditions (the only things that occur with SDA changing while SCL is high):
- **START (S)**: SDA falls while SCL is high.
- **Repeated START (Sr)**: identical to START but issued without a preceding STOP; bus stays busy.
- **STOP (P)**: SDA rises while SCL is high.
All data bits change only while SCL is low and must be stable while SCL is high.

7-bit address frame:
```
       S   A6 A5 A4 A3 A2 A1 A0 R/W  ACK  D7 D6 D5 D4 D3 D2 D1 D0 ACK ... P
SCL  ~~~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~ ...                  /~~~
SDA  ~~\___X__X__X__X__X__X__X__X___X___X__X__ ...                 ____/~~~
          |<-- controller drives -->|tgt|<-- transmitter drives -->|rcv|
       R/W: 0 = write (controller -> target), 1 = read (target -> controller)
       ACK = SDA low during 9th clock; NACK = SDA left high
```

10-bit address frame (write):
```
S | 1 1 1 1 0 A9 A8 0 | ACK | A7..A0 | ACK | data... | P
```
More than one target may ACK the first byte; only the one matching A7..A0 ACKs the second.
10-bit read: `S | 11110 A9 A8 0 | ACK | A7..A0 | ACK | Sr | 11110 A9 A8 1 | ACK | data(tgt) | ACK ... | NACK | P`
(after Sr only the high-bits byte is resent; the previously addressed target responds).

Reserved 7-bit addresses (first byte):
| Address | R/W | Meaning |
|---|---|---|
| 0000 000 | 0 | General call (second byte e.g. 0x06 = reset and latch address, 0x04 = latch address) |
| 0000 000 | 1 | START byte (0x01, for slow polling receivers; no target ACKs it) |
| 0000 001 | x | Reserved for CBUS |
| 0000 010 | x | Reserved for different bus format |
| 0000 011 | x | Reserved for future use |
| 0000 1xx | x | Hs-mode controller code |
| 1111 1xx | 1 | Device ID read (preceded by write of 1111 100 0) |
| 1111 0xx | x | 10-bit target addressing |

## 3. How a transaction is split up

```
bit (SCL pulse) -> 9-bit byte slot (8 data MSB-first + ACK) -> message (S/Sr ... up to next Sr or P)
                 -> transaction (S ... P, may contain several Sr-separated messages, e.g. write register
                    pointer then Sr + read)
```
- Boundary markers: START/Sr opens a message, STOP closes the transaction and frees the bus.
- The first byte after S/Sr is always an address byte (or the first of two for 10-bit).
- No length field: the controller ends a write with P (or a target NACKs to refuse more); in a read,
  the controller signals "last byte" by NACKing it, then issues P or Sr.
- The bus is "busy" between S and P; other controllers must wait tBUF after P before a new S.

## 4. Timing

Clock source: **controller-provided** (SCL), modified by wired-AND with any target or other controller
holding it low. Sampling point: receiver samples SDA while SCL is high (in practice on/after SCL rising
edge); transmitter changes SDA only while SCL is low.

Standard rates:
| Mode | fSCL max | Notes |
|---|---|---|
| Standard-mode (Sm) | 100 kHz | Minimum is 0 Hz (DC) in I2C; SMBus requires >= 10 kHz |
| Fast-mode (Fm) | 400 kHz | 50 ns spike filter required on inputs |
| Fast-mode Plus (Fm+) | 1 MHz | Stronger drivers (IOL 20 mA), Cb up to 550 pF |
| High-speed (Hs) | 3.4 MHz | Entered via controller code 0000 1xx at Fm speed; not targeted |
| Ultra Fast (UFm) | 5 MHz | Push-pull, write-only; not targeted |

Timing parameters (UM10204 Rev. 7, Table 11; tSP is from Table 10; all minimums unless marked max):
| Symbol | Parameter | Sm (100 kHz) | Fm (400 kHz) | Fm+ (1 MHz) |
|---|---|---|---|---|
| tHD;STA | Hold time (repeated) START; after this the first clock is generated | 4.0 us | 0.6 us | 0.26 us |
| tLOW | SCL low period | 4.7 us | 1.3 us | 0.5 us |
| tHIGH | SCL high period | 4.0 us | 0.6 us | 0.26 us |
| tSU;STA | Setup time for repeated START | 4.7 us | 0.6 us | 0.26 us |
| tHD;DAT | Data hold time | 0 ns (*) | 0 ns | 0 ns |
| tSU;DAT | Data setup time | 250 ns | 100 ns | 50 ns |
| tr | Rise time SDA/SCL (max) | 1000 ns | 300 ns (min 20 ns) | 120 ns |
| tf | Fall time SDA/SCL (max) | 300 ns | 300 ns (min 20 ns x VDD/5.5 V) | 120 ns (min 20 ns x VDD/5.5 V) |
| tSU;STO | Setup time for STOP | 4.0 us | 0.6 us | 0.26 us |
| tBUF | Bus free time between STOP and START | 4.7 us | 1.3 us | 0.5 us |
| tVD;DAT | Data valid time, SCL low -> SDA valid (max) | 3.45 us | 0.9 us | 0.45 us |
| tVD;ACK | ACK valid time (max) | 3.45 us | 0.9 us | 0.45 us |
| tSP | Pulse width of spikes suppressed by input filter (max) | n/a | 50 ns | 50 ns |
| Cb | Capacitive load per bus line (max) | 400 pF | 400 pF | 550 pF |

(*) tHD;DAT is measured from the falling edge of SCL. Rev. 7 requires that SCL drop below 0.3 VDD
before SDA enters the 0.3-0.7 VDD region (controllers that cannot observe the SCL fall should insert a
measured delay). Earlier revisions phrased this as "a device must internally provide >= 300 ns hold"
(Rev. 6 wording; unverified). The CBUS-compatible-controller tHD;DAT figure is 5.0 us. Max tHD;DAT
must be less than max tVD;DAT/tVD;ACK by a transition time, and tVD;DAT max only applies if the device
does not stretch SCL; if it stretches, data must be valid tSU;DAT before it releases SCL.

Note tLOW + tHIGH minimums (8.7 us Sm, 1.9 us Fm) are shorter than the period at fSCL max; the remainder
is consumed by tr/tf. An emulator generating SCL should honour tLOW/tHIGH measured *from when the line
actually reaches the threshold*, i.e. after reading SCL back (needed anyway for stretching/clock sync).

Tolerance to clock mismatch: none needed; it is a synchronous bus and every participant follows SCL.
Timeouts: **I2C defines none** (a transaction may be stalled indefinitely by holding SCL low).
SMBus adds: tTIMEOUT 25-35 ms (device resets if SCL held low > 25 ms, must by 35 ms), tLOW:SEXT 25 ms,
tLOW:MEXT 10 ms, and bus idle detection (tHIGH > 50 us => bus free) (50 us unverified).

## 5. Flow control

- **ACK/NACK**: every byte is acknowledged by the receiver on the 9th clock. The transmitter releases
  SDA after bit 0; the receiver pulls SDA low (ACK) during the 9th SCL high period or leaves it high
  (NACK). NACK reasons: no target at address; target busy; target cannot accept more data or does
  not understand data; controller-receiver signalling last byte of a read.
- **Clock stretching**: any target may hold SCL low after the controller drives it low (typically
  during the ACK bit or before it, while it fetches/stores data). The controller must read back SCL
  and not start counting tHIGH until SCL is actually high. Byte-level stretching (after ACK) and
  bit-level stretching (any bit) are both legal; many hardware controllers mishandle bit-level.
- **Clock synchronisation**: with multiple controllers, SCL low period = longest tLOW of any
  participant, high period = shortest tHIGH (wired-AND); each controller restarts its low counter
  when it sees SCL fall.
- **Arbitration** (multi-controller): controllers may START when the bus is free (or within
  tHD;STA of each other). Each compares SDA with what it drove on every SCL high. A controller that
  sends 1 (released) but reads 0 has lost: it must stop driving SDA immediately, may continue
  generating clocks until the end of the current byte, and must switch to target-receiver mode in
  case it is the one being addressed. Arbitration continues through address, data and Sr; it is
  lossless (winner's message is unaffected). Undefined cases: one controller sends Sr/P while another
  sends data, or two controllers send Sr vs data bit.
- No wait states other than stretching; no credit or length negotiation.

## 6. Error handling

| Error | Detection | Recovery |
|---|---|---|
| Address NACK (no such target / busy) | Controller sees SDA high at 9th clock of address byte | Send P (or Sr) and retry later; EEPROMs NACK during internal write cycle ("ACK polling") |
| Data NACK by target-receiver | SDA high at 9th clock of data byte | Controller sends P or Sr; transfer aborted |
| Arbitration loss | Controller drives 1, reads 0 on SDA (SCL high) | Release SDA, finish clocks for byte, become target or wait for P + tBUF and retry |
| Bus stuck: SDA held low | SDA low while bus should be idle (target in mid-byte after controller reset) | **Bus clear** (UM10204 3.1.16): controller sends nine SCL pulses; the target should release SDA within them; if not, use HW reset or power cycle. Generating a STOP afterwards is common practice (e.g. AN-686), not stated in UM10204. General-call software reset (0x00 then 0x06) is another option |
| Bus stuck: SCL held low | SCL low indefinitely | Not recoverable by protocol in plain I2C; UM10204 3.1.16 prefers HW reset input, else power cycle (POR). SMBus: devices self-reset after 25-35 ms timeout |
| Glitches / spikes | Input filter (tSP 50 ns in Fm/Fm+) | Filtered; unfiltered glitch on SCL may be counted as an extra clock and desync the byte |
| Misplaced S/P (illegal format) | Target sees S or P mid-byte | Targets must reset their state machine on any S/Sr/P |
| Data corruption | Not detectable (no parity/CRC); SMBus PEC optional | Application-level |

## 7. Transaction sequence

Typical write (register write to 7-bit target):
1. Wait for bus free (P seen + tBUF, or both lines high since reset).
2. START: pull SDA low with SCL high; wait tHD;STA; pull SCL low.
3. For each of 8 address bits (A6..A0, R/W=0): set SDA during SCL low (>= tSU;DAT before release),
   release SCL, wait until SCL reads high (stretch), hold tHIGH, pull SCL low.
4. ACK: release SDA, release SCL, sample SDA during high (0 = ACK), pull SCL low.
5. Repeat 3-4 for register address byte and data bytes, controller transmitting.
6. STOP: SDA low during SCL low, release SCL, wait tSU;STO, release SDA. Bus free after tBUF.

Typical read (combined format: write pointer, then read N bytes):
1. S, address+W, ACK, register byte, ACK (as above).
2. Sr: release SDA during SCL low, release SCL, wait tSU;STA, pull SDA low, wait tHD;STA, pull SCL low.
3. Address+R (R/W=1), target ACKs. Ownership of SDA now passes to target after ACK.
4. For each byte: release SDA, clock 8 bits sampling SDA during SCL high; then controller drives ACK
   (SDA low) for all but the last byte, NACK (SDA released) for the last.
5. STOP.

```
        S    A6 ... A0  W  ACK   R7 ... R0  ACK  Sr   A6 ... A0  R  ACK   D7 ... D0  NACK  P
SCL ~~~~\__/~\_..._/~\_/~\_/~\__/~\_..._/~\_/~\__/~~\__/~\_..._/~\_/~\_/~\_..._/~\_/~\__/~~~~
SDA ~~\___<addr  >< 0><0 >< reg   ><0 >~~~\___<addr  >< 1><0 >< data  >< 1 >_/~~~~
        |ctrl drives      |tgt| ctrl     |tgt| ctrl drives   |tgt| tgt drives |ctrl|
```

## 8. Emulator requirements

- **Pins**: 2 (SCL, SDA), both bidirectional, open-drain emulation (OE toggle with OUT=0) and
  input read-back on both. External pull-ups. Optional input glitch filter (>= 50 ns at Fm).
- **Bit-level primitives**:
  - drive-low / release per pin (OE toggle), read pin while "driving" (released) for ACK, arbitration,
    and stretch detection.
  - wait-for-level with timeout (SCL high after release = stretch handling; also clock sync).
  - timed delay (tLOW/tHIGH/tSU/tHD/tBUF counters) relative to observed edges.
  - shift out MSB-first / shift in MSB-first, 8 bits + 1 ACK bit.
  - compare-on-transmit (arbitration: drove 1, read 0 -> abort) if multi-controller is supported.
  - target role: edge/condition detector for START/STOP (SDA edge while SCL high) running
    *concurrently* with byte shifting; edge-triggered sample on SCL rising; address comparator
    (7-bit, optionally 10-bit/general call); ability to hold SCL low (stretch) while software prepares data.
  - 2-flop synchronisers on both inputs; spike filter optional.
  - No parity/CRC/stuffing (optional CRC-8 0x07 for SMBus PEC).
- **Tightest timing** (Fm, 400 kHz; Fm+ in parentheses):
  - Controller: tHIGH 0.6 us (0.26 us), tSU;DAT 100 ns (50 ns), tHD;STA 0.6 us. With a ~50 MHz core
    clock (20 ns) these are 30 / 5 cycles; accuracy needed is "at least the minimum", so timing can be
    coarse-but-conservative (lengthen, never shorten). Running slower than fSCL max is always legal.
  - Target: must detect START (SDA fall during SCL high) and sample SDA at each SCL rise; minimum SCL
    high is 0.6 us (0.26 us), and hold time is 0 ns, so SDA must be sampled within a few cycles of SCL
    rising (use synchroniser + edge detect, latency < ~100 ns). Target must present data/ACK within
    tVD;DAT 0.9 us (0.45 us) of SCL falling *unless it stretches SCL*, and must not change SDA until
    SCL has fallen below 0.3 VDD (older revisions: >= ~300 ns internal hold). A target can buy unlimited time by stretching, but only
    if it grabs SCL fast enough after the falling edge (before the controller's next release, i.e.
    within tLOW min 1.3 us (0.5 us)).
- **Hard real-time segments**:
  - Controller: essentially none. SCL is controller-generated and I2C has no timeout, so the controller
    can pause indefinitely **while holding SCL low** (any bit boundary). Do NOT pause with SCL high
    and SDA about to change (that would create a spurious S/P). Clean switch points: after P + tBUF
    (bus released), or mid-transaction with SCL held low (bus stays owned; SMBus devices will time out
    after 25-35 ms). A Sr can be used to hand a still-owned bus to another message.
  - Target: the edge-to-response windows above are hard; the target can pause only by stretching SCL
    (if allowed by the remote controller; some controllers do not support stretching). START/STOP
    detection must be always-on while the target is enabled, even when "suspended".
  - Time-multiplexing pins with another protocol: only after P and with both lines released high;
    any other protocol on those pins will look like S/P/garbage to I2C devices on the same wires.
- **Context to save/restore** (~40-60 bits): role/mode (2), state machine position (bit counter 4,
  phase/state ~4), shift register (8), R/W bit (1), own/target address (7-10), ACK/NACK result (1),
  byte count or pointer (8-16), bus-busy flag (1), SDA/SCL drive state (2), stretch-in-progress flag (1).
- **Controller vs target**: controller is easy (it owns time; needs only SCL read-back for stretching
  and SDA read-back for ACK/arbitration). Target is harder: purely reactive to an externally timed
  clock, must monitor for S/Sr/P continuously in parallel with data shifting, and must respond within
  sub-microsecond windows or stretch. Multi-controller adds arbitration and clock sync on top of the
  controller role.

## References

- NXP UM10204, "I2C-bus specification and user manual", Rev. 7.0, 1 Oct 2021:
  https://www.nxp.com/docs/en/user-guide/UM10204.pdf (timing: Table 11; I/O levels and tSP: Table 10;
  bus clear: 3.1.16; 10-bit addressing: 3.1.11; reserved addresses: Table 4 / 3.1.12; arbitration:
  3.1.8; clock stretching: 3.1.9; clock synchronization: 3.1.7). Verified against Rev. 7.0 text.
- SMBus Specification v3.2 (timeouts, PEC): https://smbus.org/specs/ (not accessed directly)
- Microchip SERCOM SMBus timeouts (tTIMEOUT 25-35 ms, tLOW:SEXT 25 ms, tLOW:MEXT 10 ms):
  https://onlinedocs.microchip.com/oxy/GUID-A299F4E7-F38C-4DF5-96C0-A87B9F519156-en-US-4/GUID-32C49F78-E9B0-48C7-8A51-084AA5D88AA5.html
- Wikipedia, "System Management Bus" (10 kHz minimum, PEC x^8+x^2+x+1): https://en.wikipedia.org/wiki/System_Management_Bus
- TI SLVA704, "Understanding the I2C Bus": https://www.ti.com/lit/an/slva704/slva704.pdf
- Analog Devices AN-686, "Implementing an I2C Reset" (bus clear): https://www.analog.com/media/en/technical-documentation/application-notes/54305147357414AN686_0.pdf
