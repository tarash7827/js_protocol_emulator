# SWD

Serial Wire Debug (ARM Debug Interface ADIv5.x / ADIv6, "SW-DP") is a 2-pin synchronous debug
protocol that replaces 4/5-pin JTAG on Arm Cortex parts. The **host** (debug probe, e.g. CMSIS-DAP,
J-Link) drives the clock and initiates every packet; the **target** (the chip's Debug Port, DP)
responds. Each packet is a 32-bit read or write of a DP or AP (Access Port) register; higher layers
(MEM-AP) turn these into memory/core-register accesses for flashing and debugging. SWD shares pins
with JTAG (SWDIO = TMS, SWCLK = TCK) and a magic sequence selects between them. SWDv2 (ADIv5.2+)
adds multi-drop (several DPs on one bus, selected by TARGETSEL) and a dormant state.

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull / open-drain | Idle level | Notes |
|---|---|---|---|---|
| SWCLK (SWCLKTCK) | Host | Push-pull | Host-defined; typically low between packets (ADI only says the clock may be stopped when the DP is idle, see section 4) | Target pull-down (~100 kOhm) (unverified) |
| SWDIO (SWDIOTMS) | Host for request and write data; target for ACK and read data | Push-pull, tri-stated during turnaround | Low during idle cycles (host drives 0); pulled high when nobody drives | **Bidirectional with explicit turnaround (Trn) cycles**. Target pull-up (100 kOhm required by ADIv5.2 4.4.2, weak: only maintains state) keeps it high when undriven, so a non-responding target reads as ACK = 111 |
| nRESET (optional) | Host | Open-drain | High | Not part of SWD protocol; system reset on the debug connector |
| SWO (optional) | Target | Push-pull | - | Trace output (UART/Manchester), separate protocol |

## 2. Frame format

All fields are sent **LSB first**. Parity is **even** (parity bit = XOR of the covered bits, so the
total number of 1s including parity is even). No CRC, no bit stuffing.

Request (8 bits, host -> target):
| Bit | Field | Value |
|---|---|---|
| 0 | Start | 1 |
| 1 | APnDP | 0 = DP register, 1 = AP register |
| 2 | RnW | 0 = write, 1 = read |
| 3-4 | A[2:3] | Register address bits 2 and 3 (A2 first). Word-aligned, so A[3:2] selects one of 4 registers in the current bank (DP SELECT chooses bank / AP) |
| 5 | Parity | Even parity over APnDP, RnW, A2, A3 |
| 6 | Stop | 0 |
| 7 | Park | 1 (host drives high, then releases; pull-up holds it high into Trn) |

ACK (3 bits, target -> host, LSB first):
| ACK[2:0] | Wire order (bit0, bit1, bit2) | Meaning |
|---|---|---|
| 0b001 | 1, 0, 0 | OK |
| 0b010 | 0, 1, 0 | WAIT |
| 0b100 | 0, 0, 1 | FAULT |
| 0b111 | 1, 1, 1 | No response (line undriven, pulled up) = protocol error |

Data phase: 32 data bits LSB first + 1 even-parity bit over the 32 bits.

Turnaround (Trn): 1 cycle by default (configurable 1-4 via DP DLCR.TURNROUND; almost always 1)
during which neither side drives SWDIO.

```
Read (RnW=1):
      host drives                       | Trn | target drives                         | Trn |
SWDIO  S  AP RW A2 A3 Par Stp Park      |  z  | Ack0 Ack1 Ack2 D0 D1 ... D31 Par      |  z  | idle (host, 0)...
       1  x  1  x  x   p   0   1        |     |  1    0    0   ................ p     |     |

Write (RnW=0):
      host drives                       | Trn | target drives  | Trn | host drives               |
SWDIO  S  AP RW A2 A3 Par Stp Park      |  z  | Ack0 Ack1 Ack2  |  z  | D0 D1 ... D31 Par         | idle...
       1  x  0  x  x   p   0   1        |     |  1    0    0    |     |                           |

Bit count: request 8 + Trn 1 + ACK 3 + Trn 1 + data 33 = 46 SWCLK cycles (+ idle cycles).
```

## 3. How a transaction is split up

```
bit (one SWCLK cycle) -> field (request 8 / ACK 3 / data 32+1) -> packet (one DP/AP register access)
  -> debug operation (e.g. SELECT write, then AP TAR write, then AP DRW read = one memory read)
```
- Boundary markers: the Start bit (1) after idle (0s) begins a packet; Stop/Park end the request.
  The packet length is fully determined by the request (RnW) and ACK, so no end delimiter.
- Idle between packets: host clocks SWDIO = 0 (any number of cycles, including zero).
- Special non-packet sequences: line reset (>= 50 x 1), JTAG<->SWD switch, dormant entry/exit.
- AP reads are **posted**: an AP read returns the result of the *previous* AP read; the final value
  is fetched with a DP RDBUFF read (no side effects).
- SWDv2 multi-drop: after line reset, a write to DP TARGETSEL (request 0x99) is sent with the ACK phase
  *not driven* by any target (host ignores ACK, 5 cycles undriven), selecting one DP.

## 4. Timing

Clock source: **host-provided** SWCLK (ADIv5.2 4.4.1 also allows a target-sourced, exported clock).
Synchronous; no minimum frequency is defined. ADIv5.2 only states that the clock **can be stopped when
the debug port is idle**, i.e. after the transfer has been clocked through with >= 8 idle cycles.
Stopping SWCLK mid-packet, or at either level, is not guaranteed by the spec (most DPs tolerate it in
practice; unverified, check device).

Edges (ADIv5.2 explicitly does not specify signal timing; the following is from Arm's DSTREAM
"SWD timing requirements", which quotes the Arm rule):
- Host writes SWDIO on the **falling** edge of SWCLK; target samples on the **rising** edge.
- Target writes SWDIO on the **rising** edge of SWCLK; host samples on the **rising** edge (i.e. the
  value the target drove on the previous rising edge, a full cycle later). Some probes instead sample
  on the falling edge (halves max SWCLK); behaviour at the turnaround boundaries is the subtle part.
  DSTREAM example numbers: probe input setup 4 ns / hold 1 ns to rising SWCLK, SWCLK high/low >= 10 ns.

Rates:
| Item | Value |
|---|---|
| SWCLK frequency | Not fixed by ADI; target-implementation defined. Typical probe defaults 1-4 MHz; Cortex-M DAPs commonly support up to ~25-50 MHz (vendor data sheet) |
| Minimum frequency | None (static); SWCLK may be stopped |
| Setup/hold | Vendor-specific (e.g. a few ns each at the DP pins); no ADI numbers |
| Line reset | >= 50 cycles with SWDIO = 1 |
| Post-reset idle | >= 2 cycles SWDIO = 0 (part of the line reset, ADIv5.2 4.4.3); then the only valid transactions are a DPIDR read, a TARGETSEL write (SWDv2), or a select sequence |
| Flush | After the data phase the host must start a new packet, keep driving idle, or clock >= 8 idle cycles (SWDIO = 0) before stopping SWCLK, so the transfer is clocked through the DP (ADIv5.2 4.2) |

Tolerance to clock mismatch: none required (synchronous). No protocol-level timeouts; WAIT retry
limits are host policy.

## 5. Flow control

- **ACK OK**: proceed with data phase.
- **ACK WAIT**: the AP/DP is busy (previous AP access still in progress). No data phase follows
  (just Trn, back to host); host retries the same request later. Hosts typically retry tens to
  thousands of times, then issue ABORT.DAPABORT. The DP must never answer WAIT (or FAULT) to a DPIDR
  read, CTRL/STAT read or ABORT write.
- **ACK FAULT**: a sticky error flag is set in CTRL/STAT (STICKYERR, STICKYCMP, STICKYORUN, WDATAERR).
  No data phase. Every access except DPIDR read, CTRL/STAT read and ABORT write returns FAULT until
  the flags are cleared by a write to DP ABORT (STKERRCLR, WDERRCLR, ORUNERRCLR, STKCMPCLR).
- **Overrun detection** (CTRL/STAT.ORUNDETECT=1): data phase occurs even on WAIT/FAULT (host must
  clock the 33 data cycles; write data is ignored; for reads the target does **not** drive the line and
  the host must not check parity), so the host can pipeline without parsing ACK; STICKYORUN is set on
  WAIT, FAULT, protocol error or line reset.
- Turnaround cycles are the only "handshake" for bus direction; no clock stretching (target cannot
  slow SWCLK; WAIT is its back-pressure mechanism).
- No arbitration: single host. Multi-drop uses TARGETSEL selection, not arbitration.

## 6. Error handling

| Error | Detection | Signal / recovery |
|---|---|---|
| Request parity error / Stop != 0 / Park != 1 / bad TURNROUND | Target | Target enters protocol error state, does **not** drive ACK; host reads 111. A further error (any valid header other than a DPIDR read) moves it to lockout, left only by line reset. Recovery: line reset (>= 50 x 1, >= 2 idle), then read DPIDR |
| No/garbled ACK (111 or invalid pattern) | Host | ADIv5.2 4.3.6: host must leave the line undriven for at least the length of a potential data phase, then line reset + DPIDR read (a DPIDR read before the line reset is allowed but not recommended). If the failed transfer was a write, assume no write occurred |
| Write data parity error | Target | Sets CTRL/STAT.WDATAERR; write discarded; next access gets FAULT. Clear via ABORT.WDERRCLR |
| Read data parity error | Host | Host discards data and retries the read (no target-side state; beware posted AP reads: re-read via RDBUFF) |
| AP/memory bus error | Target | STICKYERR -> FAULT on subsequent accesses; clear via ABORT.STKERRCLR |
| Busy | Target | WAIT ACK; host retries or aborts (ABORT.DAPABORT) |
| Overrun (with ORUNDETECT) | Target | STICKYORUN, cleared by ABORT.ORUNERRCLR |
| Lost lock / wrong protocol (target still in JTAG or dormant) | Host (no ACK, DPIDR mismatch) | Send JTAG-to-SWD (or dormant wake-up) sequence, line reset |

## 7. Transaction sequence

Connect (ADIv5, JTAG-capable SWJ-DP):
1. >= 50 SWCLK cycles with SWDIO = 1 (line reset; also puts JTAG TAP in Test-Logic-Reset).
2. 16-bit JTAG-to-SWD select sequence **0xE79E**, LSB first (on the wire: 0111 1001 1110 0111).
   (SWD-to-JTAG is 0xE73C followed by >= 5 cycles SWDIO = 1. 0xEDB6 is a deprecated SWJ-DP switch
   code still listed by CMSIS-Pack; which ADI revision used it is unverified. ADIv5.2 also deprecates
   direct JTAG<->SWD switching on devices that implement dormant state, in favour of going via dormant.)
3. >= 50 cycles SWDIO = 1 (line reset).
4. >= 2 idle cycles (SWDIO = 0).
5. Read DPIDR (request 0xA5): required first transaction after line reset; unlocks the DP.
6. Write DP ABORT to clear sticky errors; write CTRL/STAT to set CDBGPWRUPREQ|CSYSPWRUPREQ and poll ACKs.

Dormant state (ADIv5.2+/SWDv2, multi-protocol SWJ-DP): from SWD, line reset (>= 50 x 1) then the
16-bit sequence 0xE3BC (LSB first) enters dormant; from JTAG, >= 5 TMS=1 cycles (TLR) then the 31-bit
sequence 0x33BBBBBA (LSB first). To wake: >= 8 cycles SWDIO = 1, the 128-bit Selection Alert sequence
(0x19BC0EA2_E3DDAFE9_86852D95_6209F392, LSB first; equivalently 0x49CF9046_A9B4A161_97F5BBC7_45703D98
MSB first), 4 cycles SWDIO = 0 (ignored by target), then the activation code (MSB first per spec):
SW-DP 0b0101_1000 (= 0x1A sent LSB first), Arm CoreSight JTAG-DP 0b0101_0000 (= 0x0A LSB first),
JTAG-Serial 12 zero bits. Then for SWD a line reset (target is in protocol error state); for JTAG one
TMS=0 cycle (-> RTI) or >= 5 TMS=1 (-> TLR). Values from ADIv5.2 (IHI 0031C) 5.3, cross-checked
against OpenOCD swd.h. Some parts (e.g. RP2040) power up dormant and require this (unverified).

Typical write (DP SELECT = 0x00000000, request = 0xB1):
1. Host drives request: 1,0,0,0,1,1,0,1 -> Start=1, APnDP=0, RnW=0, A2=0, A3=1, Par=1, Stop=0, Park=1.
2. Trn: host releases SWDIO after Park (on next falling edge); 1 cycle undriven.
3. Target drives ACK (3 bits); host samples. If not OK: Trn, end (go to retry/error handling).
4. Trn: target releases; host takes SWDIO back.
5. Host drives 32 data bits LSB first, then parity.
6. Host drives idle 0s (>= 8 if this is the last packet before stopping clock).

Typical read (DP DPIDR, request = 0xA5):
1. Request 1,0,1,0,0,1,0,1 (Start, DP, Read, A=0b00, Par=1, Stop, Park).
2. Trn (1 cycle).
3. Target drives ACK; if OK, target continues immediately with 32 data bits + parity (no Trn between ACK and data).
4. Trn: target releases; host resumes driving.
5. Idle.

```
           |<-------- request (host) -------->|Trn|<ACK (tgt)>|<---- data (tgt) ---->|Trn| idle
SWCLK  _/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~\_/~ ... ~\_/~\_/~\_/~\_/~\_/~\_
SWDIO  _/ 1 \_AP_X_RW_X_A2_X_A3_X_P_X_0_/ 1 ~~zz~~< 1 >< 0 >< 0 ><D0 >...<D31><P >~~zz~~\___
        host drives on falling edge          target drives on rising edge
        target samples on rising edge        host samples on rising edge
```

## 8. Emulator requirements

- **Pins**: 2: SWCLK (output for host role / input for target role), SWDIO (bidirectional
  push-pull with tri-state; OE toggled at turnaround). Optional nRESET (open-drain output) and SWO
  (input, separate UART/Manchester decoder). Same pins can serve JTAG TCK/TMS.
- **Bit-level primitives**:
  - shift out / shift in LSB first, variable length (8, 3, 33, 16, 50+ bits; 128 for dormant wake).
  - per-bit output-enable control within a single shift sequence (drive N bits, release, sample M,
    re-drive): turnaround must happen at an exact cycle boundary.
  - parity generator/checker (even, XOR over 4 or 32 bits) - cheap in HW, can be SW.
  - "send N ones" / "send constant pattern" for line reset and select sequences.
  - edge selection: drive on falling, sample on rising (host); target role: sample on rising, drive
    after rising.
  - Branch on 3-bit ACK value (OK/WAIT/FAULT/other) before deciding whether to clock a data phase.
  - No CRC, no stuffing, no oversampling (synchronous).
- **Tightest timing**:
  - Host: emulator generates SWCLK, so any rate is legal; the only constraint is self-consistency
    (data setup/hold around its own edges). At e.g. 50 MHz core / 4 cycles per bit -> 12.5 MHz SWCLK.
    Turnaround and the ACK -> "data or not" decision must happen within one SWCLK half-period, or the
    host simply stretches that low phase (legal since clock is static).
  - Target: must sample SWDIO on each externally supplied SWCLK rising edge and present ACK/read data
    after the rising edge in time for the host's next sample (~one SWCLK period, minus probe setup).
    At a probe's 4 MHz default that is ~250 ns; at 10+ MHz it is < 100 ns. The read-data decision
    (fetch 32-bit register value) must complete within the single Trn cycle + 3 ACK cycles, or the
    target should answer WAIT.
- **Hard real-time segments**:
  - Host: **none** in practice. The spec only guarantees SWCLK may stop when the DP is idle (after
    >= 8 flush cycles, SWDIO low); suspending mid-packet relies on the DP being fully static
    (unverified; true of most implementations). Cleanest switch points: idle after >= 8 flush cycles. If pins are time-shared with another protocol,
    toggling SWCLK with SWDIO high for >= 50 cycles is a line reset (harmless but resets SWD state);
    arbitrary traffic on SWDIO with clocks will be parsed as SWD packets by the target, so stop
    SWCLK while other protocols use SWDIO, or ensure 0 on SWDIO (idle) when clocking.
  - Target: each bit is hard real-time with respect to the external SWCLK; no back-pressure except WAIT
    at the ACK slot. Cannot pause mid-packet.
  - JTAG/SWD sharing: the 0xE79E / 0xE73C sequences are the defined protocol-switch points on the same pins.
- **Context to save/restore** (~60-80 bits): phase/state (request/Trn/ACK/data/idle, ~3), bit counter (6),
  request byte (8), data shift register (32), parity accumulator (1), ACK (3), turnaround length (2),
  OE state (1), retry counter (~8). Higher-level (SELECT bank, posted-read pending) is software state.
- **Host vs target**: host is easy (owns the clock, static protocol, can stretch any phase). Target is
  harder: synchronous to an external clock of unknown and possibly high frequency, must turn the bus
  around on exact edges and decide ACK + supply 32-bit read data within a couple of cycles. For this
  competition the host (debugger) role is the likely primary use.

## References

- ARM IHI 0031, "Arm Debug Interface Architecture Specification ADIv5.0 to ADIv5.2":
  https://developer.arm.com/documentation/ihi0031/latest/ (now redirects to
  https://support.arm.com/documentation/ihi0031/latest/). Verified against issue C (2013), copy at
  https://www.pjrc.com/tmp/ARM_debug.v5.2.pdf : ch. 4 SW-DP (4.2 protocol, 4.3.4-4.3.7 WAIT/FAULT/
  protocol error/overrun, 4.4.3 line reset, 4.4.4 TARGETSEL), ch. 5 SWJ-DP (5.2 select sequences,
  5.3 dormant, Table 5-1 activation codes). Later issues renumber these as Part B4/B5 (unverified).
- ARM IHI 0074, "Arm Debug Interface Architecture Specification ADIv6.0":
  https://developer.arm.com/documentation/ihi0074/latest/
- Arm DS-5 DSTREAM System and Interface Design Reference, "SWD timing requirements" (edges, setup/hold):
  https://www.manualslib.com/manual/2490558/Arm-Ds-5.html?page=26 ; discussion of host sampling edge:
  https://github.com/ARMmbed/DAPLink/issues/764
- OpenOCD SWD implementation (src/jtag/swd.h, adi_v5_swd.c), practical sequences and ACK handling:
  https://github.com/openocd-org/openocd ; sequences as bytes:
  https://raw.githubusercontent.com/openocd-org/openocd/master/src/jtag/swd.h
- CMSIS-Pack debug description (JTAG-to-SWD 0xE79E, deprecated 0xEDB6):
  https://keil.com/pack/doc/CMSIS_Dev/Pack/html/debug_description.html
- CMSIS-DAP firmware (DAP_SWD sequence implementation): https://github.com/ARM-software/CMSIS-DAP
