# JTAG

JTAG is IEEE Std 1149.1 (Standard Test Access Port and Boundary-Scan Architecture), originally for
board-level boundary-scan testing and now the dominant debug/programming port for CPUs, FPGAs and
SoCs. A controller (test/debug probe, "TAP controller driver") drives a clock (TCK) and a mode line
(TMS) into one or more devices; each device contains a **TAP** (Test Access Port) with a 16-state
finite state machine that is advanced solely by TMS sampled on rising TCK. Data moves serially
through either the Instruction Register (IR) or a Data Register (DR) selected by the current
instruction, entering at TDI and leaving at TDO. Multiple devices are daisy-chained TDO->TDI with
TCK/TMS bussed. The peripheral role is the TAP (target device).

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull / open-drain | Idle level | Notes |
|---|---|---|---|---|
| TCK | Controller | Push-pull | Low (convention; see 4) | Bussed to all TAPs. Device must be static: may be stopped indefinitely at 0 (unverified; 1149.1 text not accessed). |
| TMS | Controller | Push-pull | High (device has pull-up) | Bussed. Sampled by TAP on rising TCK. Undriven TMS must read as 1 (1149.1 rule; unverified) so a floating TMS parks the TAP in Test-Logic-Reset. |
| TDI | Controller (or previous TAP's TDO) | Push-pull | High (device has pull-up) | Sampled on rising TCK. Undriven reads as 1 (unverified) (shifts BYPASS-friendly ones). |
| TDO | Target TAP | Push-pull, **tri-state** | Hi-Z | Changes on **falling** TCK. Enabled only in Shift-IR / Shift-DR; Hi-Z otherwise. |
| TRST_n (optional) | Controller | Push-pull (often open-drain on probes) | High (pull-up in device) | Asynchronous TAP reset, active low. Optional in standard. |
| RTCK (non-standard) | Target | Push-pull | Follows TCK | ARM adaptive clocking: target echoes synchronized TCK. |
| SRST_n / nRESET (non-standard) | Either | Open-drain | High | System reset, not part of 1149.1; common on debug connectors. |

No pin is bidirectional in standard JTAG. (IEEE 1149.7 "cJTAG" multiplexes TMS/TDI/TDO onto one
bidirectional TMSC pin — out of scope.)

## 2. Frame format

JTAG has no packet header/footer, CRC, parity or bit stuffing. "Framing" is defined entirely by the
TAP state machine: bits on TDI/TDO are meaningful only while the TAP is in Shift-IR or Shift-DR.

**TAP state machine** (next state on rising TCK, given TMS):

| Current state | TMS=0 | TMS=1 | Action in state |
|---|---|---|---|
| Test-Logic-Reset (TLR) | Run-Test/Idle | Test-Logic-Reset | Test logic disabled; IR loaded with IDCODE (or BYPASS if no IDCODE) |
| Run-Test/Idle (RTI) | Run-Test/Idle | Select-DR-Scan | Idle; runs self-test/instruction-specific ops (e.g. flash program) |
| Select-DR-Scan | Capture-DR | Select-IR-Scan | Temporary |
| Capture-DR | Shift-DR | Exit1-DR | Parallel-load selected DR on rising TCK |
| Shift-DR | Shift-DR | Exit1-DR | Shift DR one bit TDI->TDO per rising TCK |
| Exit1-DR | Pause-DR | Update-DR | Temporary |
| Pause-DR | Pause-DR | Exit2-DR | Shifting halted, DR contents held |
| Exit2-DR | Shift-DR | Update-DR | Temporary |
| Update-DR | Run-Test/Idle | Select-DR-Scan | DR shadow latched on **falling** TCK |
| Select-IR-Scan | Capture-IR | Test-Logic-Reset | Temporary |
| Capture-IR | Shift-IR | Exit1-IR | IR shift stage loaded; 2 LSBs must be `01` |
| Shift-IR | Shift-IR | Exit1-IR | Shift IR one bit per rising TCK |
| Exit1-IR | Pause-IR | Update-IR | Temporary |
| Pause-IR | Pause-IR | Exit2-IR | Shifting halted |
| Exit2-IR | Shift-IR | Update-IR | Temporary |
| Update-IR | Run-Test/Idle | Select-DR-Scan | New instruction takes effect on **falling** TCK |

Stable states (can be held indefinitely with constant TMS): TLR (TMS=1), RTI, Shift-DR, Pause-DR,
Shift-IR, Pause-IR (TMS=0). From **any** state, 5 rising TCK edges with TMS=1 reach TLR.

```
 (edge labels = TMS value on rising TCK)

 [Test-Logic-Reset]<--------------------------------1----------------+
   |0      ^ 1 (self-loop on 1)                                      |
   v                                                                 |
 [Run-Test/Idle]--1-->[Select-DR-Scan]--1-->[Select-IR-Scan]--1------+
   ^ 0 (self)              |0                     |0
   |                       v                      v
   |                  [Capture-DR]--1--+     [Capture-IR]--1--+
   |                       |0          |          |0          |
   |                       v           |          v           |
   |            +----->[Shift-DR] 0 self          [Shift-IR] 0 self (same shape)
   |            |0         |1          |          |1          |
   |            |          v           |          v           |
   |            |     [Exit1-DR]<------+     [Exit1-IR]<------+
   |            |      |0      |1             |0      |1
   |            |      v       |              v       |
   |            |  [Pause-DR] 0 self      [Pause-IR] 0 self
   |            |      |1      |              |1      |
   |            |      v       |              v       |
   |            +--0-[Exit2-DR]|          [Exit2-IR]  |   (Exit2-IR --0--> Shift-IR)
   |                   |1      |              |1      |
   |                   v       v              v       v
   |                  [Update-DR]            [Update-IR]
   +---0------------------+---------------------+
              both Update states: 0 -> Run-Test/Idle, 1 -> Select-DR-Scan
```

**Registers and widths**:
- IR: device-specific length, >= 2 bits (e.g. ARM JTAG-DP 4, Xilinx 7-series 6, many MCUs 4-8).
  Capture-IR loads `...01` (LSB=1, bit1=0; upper bits device-defined) — used for chain detection.
- BYPASS: 1 bit, captures 0. Opcode all-ones (mandatory).
- IDCODE (optional, 32 bits): `[31:28] version | [27:12] part number | [11:1] JEDEC JEP106
  manufacturer ID (bank continuation count in [11:8], code in [7:1]) | [0] = 1`.
- Boundary-scan register: length = number of boundary cells (device-specific, BSDL file).
- Mandatory instructions: BYPASS, SAMPLE/PRELOAD (split into SAMPLE and PRELOAD in 1149.1-2001+;
  unverified), EXTEST. Common optional: IDCODE, USERCODE, INTEST, CLAMP, HIGHZ, plus private debug
  instructions (e.g. ARM DPACC/APACC/ABORT).

**Bit order**: registers shift **LSB first** (bit 0 is nearest TDO and exits first; TDI enters at
the MSB end). Multi-bit "frames" are therefore LSB first on both TDI and TDO.

ASCII bit-level view of an n-bit DR scan from Run-Test/Idle:

```
State   RTI |SelDR|CapDR|ShDR  ShDR  ...  ShDR |Ex1DR|UpdDR| RTI
TMS      1     0     0     0     0          1     1     0
TCK  _/‾\_/‾\_/‾\_/‾\_/‾\_ ... _/‾\_/‾\_/‾\_
TDI   xxxxxxxxxxxxxxxx<d0 ><d1 > ... <dn-1>xxxxxxxxxx
TDO   zzzzzzzzzzzzzzzz<q0 ><q1 > ... <qn-1>zzzzzzzzzz   (q = captured value)
                      ^ TDO driven from falling TCK after entering Shift-DR
```

The rising edge that leaves Shift-DR (TMS=1) still shifts — so the last bit goes with TMS=1.

## 3. How a transaction is split up

```
bit (1 TCK) -> register scan (IR scan or DR scan, n bits, Capture..Update)
   -> operation (IR scan to select instruction + one or more DR scans)
   -> session (reset, chain discovery, many operations)
```

- Boundaries are TAP states: a scan starts at Capture-xR (parallel load) and ends at Update-xR
  (parallel latch). Shift-xR bounds the data bits; Pause-xR splits a long scan into pieces
  without ending it.
- Chain-level: an IR scan of the whole chain shifts sum(IR lengths) bits; a DR scan shifts
  sum(selected DR lengths) bits (1 per device in BYPASS). All TAPs are always in the same state.
- Higher-level protocols (ARM ADIv5 JTAG-DP, RISC-V Debug DTM, FPGA config) define fields inside
  a DR, e.g. ARM DPACC = 35 bits `[34:3] data | [2:1] A[3:2] | [0] RnW`, TDO returns 3-bit ACK.

## 4. Timing

| Context | Typical TCK |
|---|---|
| Boundary scan, legacy | 1 - 10 MHz |
| MCU debug (ARM, RISC-V) | 1 - 50 MHz (often limited to f_core/6 without RTCK on older ARM cores) |
| FPGA config / debug | 6 - 66 MHz (vendor-specific; e.g. Xilinx 7-series spec 66 MHz) |
| High-end probes | up to ~100 MHz |

1149.1 specifies no rates; all limits are per device datasheet / BSDL.

- Clock source: **controller-provided**. TAP is static: 1149.1 requires TAP state and registers be
  retained indefinitely when TCK is stopped at 0 (unverified). Many devices also tolerate stopping at
  1 (unverified), but hold at 0 to be safe. No minimum TCK frequency (except where a device needs
  N clocks in RTI to
  finish an operation, or ARM cores without RTCK need TCK << core clock).
- Edges: TAP samples TMS and TDI on **rising** TCK; TAP updates TDO on **falling** TCK. Controller
  therefore drives TMS/TDI after the falling edge (or at least t_H after rising) and samples TDO on
  the rising edge (or just before it). This gives a half-period for each direction.
- Setup/hold (device-specific): TMS/TDI setup to rising TCK typically 2-10 ns, hold 2-10 ns; TDO
  valid after falling TCK typically 5-20 ns. Chain round-trip (TCK out -> last TDO back) limits
  controller TCK.
- TRST_n: asynchronous; minimum pulse width device-specific (tens of ns).
- Timeouts: none in the standard. Run-Test/Idle may need a minimum number of TCK cycles or a
  minimum time for instruction-specific operations (e.g. flash erase), given in BSDL/SVF.
- Adaptive clocking (ARM RTCK): controller waits for RTCK to follow each TCK edge before the next
  edge.

## 5. Flow control

- Core 1149.1: **none** — no ACK, no stretching. The controller fully controls pace and may stop
  TCK at any time. Pause-DR/Pause-IR exist so the controller can halt mid-scan (e.g. to fetch more
  data) without losing state; RTI dwells implement fixed waits.
- RTCK (ARM, non-standard): target-paced clock; effectively a per-edge handshake.
- Protocol-level over JTAG: ARM ADIv5 JTAG-DP returns ACK in DR scans (`010` = OK/FAULT, `001` =
  WAIT); on WAIT the controller retries the scan. RISC-V DTM uses `dmistat`/op = 3 (busy) similarly.
- No arbitration: single controller.

## 6. Error handling

Nothing at the wire level (no parity/CRC). Detectable conditions and checks:

| Condition | Detection | Recovery |
|---|---|---|
| TAP state lost (glitch on TCK/TMS) | Unexpected captured values | 5x TMS=1 clocks (or TRST_n) to TLR, then re-enter RTI |
| Chain break / no device | TDO stuck (pull level) or IR capture not `..01` pattern | Report; check wiring |
| Wrong chain length | Shift a known pattern through BYPASS/IR and count delay | Re-scan chain |
| Wrong device | IDCODE mismatch (bit 0 must be 1; 0x00000000/0xFFFFFFFF invalid) | Report |
| Bit errors in data | Only via higher-level checks (read-back verify, ACK patterns, FPGA config CRC) | Retry scan |
| Target busy | ADIv5 ACK=WAIT, RISC-V busy | Retry / insert RTI clocks |
| Sticky errors (ADIv5) | CTRL/STAT STICKYERR etc. | Clear via ABORT instruction |

## 7. Transaction sequence

Reset and chain discovery:
1. TCK low, TMS=1 for >= 5 rising edges (TLR). All TAPs select IDCODE (or BYPASS).
2. TMS=0 one clock -> RTI.
3. DR scan of many bits with TDI=1: a device with IDCODE emits 32 bits starting with `1`; a device
   in BYPASS emits a single `0`. Parse TDO stream to enumerate devices.

IR write (load instruction, single device, IR length L), from RTI:
1. TMS sequence `1,1,0,0` -> Select-DR, Select-IR, Capture-IR, Shift-IR.
2. Shift L bits LSB first on TDI: first L-1 with TMS=0, last with TMS=1 (-> Exit1-IR). TDO yields
   the captured `..01` pattern.
3. TMS=1 -> Update-IR (instruction effective on falling TCK), TMS=0 -> RTI.

DR write/read (n bits), from RTI:
1. TMS `1,0,0` -> Select-DR, Capture-DR (DR parallel-loaded), Shift-DR.
2. Shift n bits: drive TDI, sample TDO on rising edge; last bit with TMS=1 (-> Exit1-DR).
3. TMS=1 -> Update-DR (written value latched on falling TCK), TMS=0 -> RTI.
A "read" is a DR scan whose TDO bits are kept; a "write" is one whose TDI bits matter — every scan
is both.

Chained devices (device k of N): IR scan of sum(IR_i) bits with all-ones (BYPASS) for others; then
DR scan of n + (number of bypassed devices) bits, padding with 1-bit bypass positions in front of /
behind device k's data. Devices nearest TDO come out first.

```
 phase:  |RTI|Sel-DR|Sel-IR|Cap-IR|Sh-IR..........|Ex1-IR|Upd-IR|RTI|
 TMS  :__/‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾\_________________/‾‾‾‾‾‾‾‾‾‾‾‾‾‾\_____
 TCK  :_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_
 TDI  :xxxxxxxxxxxxxxxxxxxxx<i0 ><i1 ><i2 ><i3 >xxxxxxxxxxxxx
 TDO  :zzzzzzzzzzzzzzzzzzzzz< 1 >< 0 ><c2 ><c3 >zzzzzzzzzzzzz
                                     (4-bit IR; capture = ..01)
```

## 8. Emulator requirements

- **Pins**: controller role: 4 (TCK out, TMS out, TDI out, TDO in) + optional TRST_n out (5),
  optional RTCK in, optional SRST_n (open-drain). All push-pull outputs. TAP (peripheral) role:
  TCK/TMS/TDI/TRST_n in, TDO out with OE (tri-state outside Shift states).
- **Bit-level primitives**:
  - Shift out on TDI + shift in from TDO simultaneously, LSB first, arbitrary length (scans can be
    hundreds to thousands of bits — boundary scan; so must stream in chunks, e.g. 32 bits per word
    with refill).
  - Drive TMS per bit in lockstep with TDI (TMS sequence generator: shift out a TMS bit-vector, e.g.
    `11111`, `0110`, `1100`), and "assert TMS=1 on last data bit" flag.
  - TCK generation with programmable divider; drive on falling edge, sample on rising edge.
  - Optional: wait for RTCK edge (adaptive clocking); run N idle TCK cycles in RTI.
  - TAP role: wait for TCK rising/falling edge (synchronized), 16-state TAP FSM (4 bits, could be
    a tiny hardware table or software), drive TDO + OE on falling edge, async TRST.
  - No parity, CRC, bit stuffing or oversampling at JTAG level.
- **Tightest timing**:
  - Controller: half TCK period; controller chooses rate. At 10 MHz TCK = 50 ns half-period; with
    >=2 sys-clocks per phase, TCK <= f_sys/4. Accuracy requirements are loose (duty cycle and
    setup/hold only; jitter harmless). Long scans need sustained throughput (2 bits in + 1 out per
    TCK, plus TMS).
  - TAP role: TDO must be valid within the external controller's sampling window — at most one
    half-period after falling TCK. With input synchronizer latency ~3-4 sys clocks, external TCK is
    limited to roughly f_sys/8 or less. Real probes often default to 1-4 MHz, which is achievable;
    target devices can stipulate TCK max, so an emulated TAP may simply declare a low TCK max.
- **Hard real-time segments**:
  - Controller: **none**. TCK can be stopped at 0 in any state, mid-scan, for any time. Best
    switch/park points: RTI, Pause-DR/IR (TAP state self-holds), or TLR. Mid-Shift-xR also works
    if TCK held low. Caveat: RTI dwell time can be functionally meaningful (e.g. a flash operation
    needs >= N clocks), and ARM cores without RTCK need TCK slower than ~f_core/6.
  - Pin sharing: TCK/TMS/TDI could be time-shared with other protocols only if the shared pins
    do not produce spurious rising TCK edges seen by the TAP; TMS idle-high + TCK held low keeps
    the TAP still. Toggling TMS while TCK is low is harmless. TDO is Hi-Z outside Shift states, so
    TDO line can be shared if TAP is parked in RTI/Pause/TLR.
  - TAP role: must follow every TCK edge; can never be paused by the emulator; any scheduling gap
    longer than a half TCK period corrupts state.
- **Context to save/restore**: controller: TAP state 4 b (mirrors target), remaining shift count
  ~16 b, current 32-bit TDI word + 32-bit TDO word, TMS vector 8 b, divider ~16 b, flags ~4 b ->
  ~110 bits (plus buffer memory for long scans). TAP role: FSM 4 b + IR (L, e.g. 4-8 b) + IR shift
  stage + selected DR shift stage (32 b for IDCODE, more for user DRs) + bypass 1 b ~= 50-80 bits
  plus device-specific DR storage.
- **Role differences**: controller is easy (static, self-paced, no response deadlines) — mostly a
  data-throughput and TMS-sequencing problem. TAP emulation is harder: hard real-time edge
  tracking, half-period TDO response, TDO tri-state control by state, async TRST, and the 16-state
  FSM must never miss an edge.

## References

- IEEE Std 1149.1-2013, "IEEE Standard for Test Access Port and Boundary-Scan Architecture"
  (also 1149.1-2001 / 1990). https://standards.ieee.org/ieee/1149.1/4484/ (paywalled; not accessed)
- IEEE Std 1149.7-2009 (cJTAG, reduced-pin JTAG) — for reference only.
- JEDEC JEP106 Standard Manufacturer's Identification Code (IDCODE manufacturer field).
- ARM, "ARM Debug Interface Architecture Specification ADIv5.0 to ADIv5.2" (IHI 0031), JTAG-DP
  chapter (DPACC/APACC, ACK codes). https://developer.arm.com/documentation/ihi0031/latest
  Verified against issue C (copy: https://www.pjrc.com/tmp/ARM_debug.v5.2.pdf): JTAG-DP IR 4 bits,
  DPACC/APACC 35 bits, ACK OK/FAULT = 0b010, WAIT = 0b001 (3.3, Table 3-5); JTAG-to-dormant 5.3.
- ARM, "ARM Debug Interface Architecture Specification ADIv6.0" (IHI 0074).
- RISC-V External Debug Support, v0.13/1.0, "JTAG Debug Transport Module".
  https://github.com/riscv/riscv-debug-spec
- Texas Instruments, "IEEE Std 1149.1 (JTAG) Testability Primer" (SSYA002).
  https://www.ti.com/lit/an/ssya002c/ssya002c.pdf — used to verify: TMS/TDI sampled on rising TCK,
  TDO changes on falling TCK; six stable states; TLR within 5 TCKs with TMS high; IR >= 2 bits with
  capture LSBs 01; IDCODE layout (version 31:28, part 27:12, manufacturer 11:1, bit 0 = 1); BYPASS
  all-ones opcode; TRST* optional; three required instructions (BYPASS, SAMPLE/PRELOAD, EXTEST).
- SEGGER, "J-Link adaptive clocking / RTCK" wiki. https://wiki.segger.com/Adaptive_Clocking
- AMD/Xilinx DS181 (Artix-7 DC/AC characteristics) for example TCK max / setup-hold values.
