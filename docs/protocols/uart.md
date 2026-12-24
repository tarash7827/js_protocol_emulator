# UART

A UART (Universal Asynchronous Receiver/Transmitter) sends characters over a single wire per
direction with no shared clock. Each character is framed by a start bit and one or more stop bits,
and the receiver recovers timing from the falling edge of the start bit using a local clock that
must match the sender's baud rate closely. It is used for debug consoles, GPS/GNSS modules,
Bluetooth/Wi-Fi modems, bootloaders and RS-232/RS-485 links (which change the voltage levels but use
the same framing). There are no controller/peripheral roles: the link is point-to-point and
full-duplex, and each end has an independent transmitter (TX) and receiver (RX). Hardware flow
control (RTS/CTS) and software flow control (XON/XOFF) are optional extras.

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull / open-drain | Idle level | Notes |
|---|---|---|---|---|
| TXD | local TX | push-pull | high (mark, logic 1) | Connects to the remote RXD. |
| RXD | remote TX | input | high (mark) | Usually needs a pull-up so a disconnected line reads idle rather than break. |
| RTS# (optional) | local | push-pull | see notes | Active low at TTL level. In modern use (RTR semantics) low means "I can accept data". Connects to remote CTS#. |
| CTS# (optional) | remote | input | see notes | Active low. Low means "you may send". The transmitter checks it before starting each character. |
| DTR#, DSR#, DCD#, RI# (optional) | modem-control | push-pull / input | inactive high | Rarely needed. Listed for completeness. |

- Polarity: logic-level (TTL/CMOS) UARTs idle high. RS-232 transceivers invert, so mark is -3 to
  -15 V and space is +3 to +15 V. The emulator only sees the logic-level side.
- RS-485 half-duplex shares one differential pair. The transmitter needs a driver-enable (DE) pin,
  so line turnaround is a software concern. This is out of scope unless we need it.
- No pins are bidirectional in standard full-duplex use.

## 2. Frame format

One character frame:

| Field | Width | Value |
|---|---|---|
| Start bit | 1 | 0 (space) |
| Data | 5, 6, 7, 8, or 9 bits | LSB first |
| Parity (optional) | 0 or 1 | none / even / odd / mark (always 1) / space (always 0) |
| Stop | 1, 1.5, or 2 bit times | 1 (mark) |

- Bit order: **LSB first**.
- Parity: even parity makes the total count of 1s across the data and parity bits even. Odd parity
  makes it odd. No CRC at the UART layer.
- 1.5 stop bits is traditionally only valid with 5 data bits (8250/16550 behaviour: setting 2 stop
  bits with a 5-bit word gives 1.5). Receivers generally check only the **first** stop bit, so a
  receiver configured for 1 stop bit accepts frames with 2.
- 9-bit mode (multiprocessor/"address bit" mode, e.g. 8051, AVR, RS-485 multidrop) uses the 9th data
  bit to flag an address byte. It is not supported by the 16550 (unverified).
- No bit stuffing. Instead, the start/stop transitions guarantee at least one falling edge per frame
  for resynchronisation.
- Common shorthand: **8N1** = 8 data bits, no parity, 1 stop bit (10 bit times per character).
  8E1 or 8O1 = 11 bit times. 8N2 = 11.

```
 idle  start  D0  D1  D2  D3  D4  D5  D6  D7  [P]  stop  idle/next start
 ----+      +---+   +---+   +---+   +---+   +---+------------
     |      |   |   |   |   |   |   |   |   |   |
     +------+   +---+   +---+   +---+   +---+   (example bits)
     |<-1T->|<-------- 5..9 x T ---------->|<T>|<1/1.5/2 T>|
     ^ falling edge of start bit = the only timing reference
```

Break condition: RXD held at space (0) for longer than one full frame (start + data + parity +
stop). The 16550 reports break when the line is 0 for longer than a full word time, and loads a single 0x00
character into the FIFO (exact datasheet wording unverified). Transmitters usually hold break for at least 2 frame times (unverified). Break is used
for attention/reset signalling (e.g. LIN sync break of at least 13 bits, DMX512 break of at least
92 µs sent / 88 µs accepted by receivers, some bootloaders, and SysRq on Linux consoles).

## 3. How a transaction is split up

- **Bit** has a duration of T = 1/baud.
- **Character (frame)**: start + 5-9 data + optional parity + stop. This is the only hardware-level
  boundary marker. The falling edge of the start bit marks the start of the frame, and the stop bit
  (mark) marks its end.
- **Message / packet**: UART defines none. Higher layers use delimiters (newline, SLIP 0xC0, COBS
  0x00), length fields, or idle-gap timing (Modbus RTU uses a gap of at least 3.5 character times to
  end a frame, and 1.5 character times maximum between characters inside a frame).
- **Idle**: the line stays at mark between characters for any length of time, including zero (back
  to back characters).

## 4. Timing

| Baud | Bit time T | 8N1 char time | Notes |
|---|---|---|---|
| 9600 | 104.17 µs | 1.042 ms | Common default |
| 19200 | 52.08 µs | 0.521 ms | |
| 38400 | 26.04 µs | 0.260 ms | |
| 57600 | 17.36 µs | 0.174 ms | |
| 115200 | 8.68 µs | 86.8 µs | De-facto debug console standard |
| 230400 / 460800 / 921600 | 4.34 / 2.17 / 1.085 µs | | Common on USB-UART bridges |
| 1M / 2M / 3M | 1.0 / 0.5 / 0.333 µs | | Common on MCUs and FTDI parts. There is no hard maximum. |

Classic rates are 300 x 2^n up to 38400 (plus 14400/28800), then 57600 (1.5 x 38400) and 115200. There is no standard
upper limit. Rates are agreed out of band, or found by auto-baud on a known character such as 0x55
or 'U'.

- **Clock source**: each side uses its own local clock. The receiver *recovers* phase from each start
  bit edge. Frequency is never recovered: it is assumed.
- **Receiver algorithm (16550-style)**: oversample at 16x baud. Detect a falling edge. Wait 8 ticks
  (half a bit) and re-check that the line is still 0 to reject glitches ("false start bit"). Then
  sample each following bit every 16 ticks, at the middle of the bit. Many UARTs take a 2-of-3
  majority vote of the 8th, 9th and 10th of the 16 samples in each bit (for example STM32 with
  OVER8=0 and ONEBIT=0, and the AVR (unverified for AVR)). Some MCUs use 8x oversampling.
- **Resync**: on every start bit. The stop bit is sampled once. After that, the receiver hunts for the
  next falling edge, so drift does not accumulate across characters.
- **Baud tolerance math**: the receiver samples the last bit that matters (the first stop bit) at
  (N - 0.5) bit times after the start edge, where N = 1 + data + parity + 1 bits. That sample must
  still fall inside the stop bit, so the cumulative timing error must be below 0.5 bit times:
  - Total allowed mismatch: |Δf/f| < 0.5 / (N - 0.5). For 8N1 (N = 10): 0.5/9.5 = **5.26 %**
    total, which is about **±2.6 %** per side if both ends err in opposite directions.
  - 8E1 / 8N2 (N = 11): 0.5/10.5 = 4.76 % total.
  - Subtract edge-detection quantization. With 16x oversampling the start edge is uncertain by up to
    1/16 bit, giving (0.5 - 1/16)/9.5 = **4.6 %** total for 8N1. Also subtract the slew/filter delay
    and the majority-vote window (±1/16 bit). This yields the commonly quoted **~±2 % per side**
    practical budget (unverified). AN2141 works through this budget for clean and degraded
    ("sample only in the middle 50 %") lines; its exact figures are unverified here.
  - Integer baud dividers add error. For example, 115200 from a 16 MHz clock with 16x oversampling
    gives a divisor of 8.68, which rounds to 9 (-3.5 %) and is too much. Fractional dividers or a
    suitable crystal (e.g. 1.8432 MHz or 14.7456 MHz) fix this.
- **Setup/hold**: not applicable. There is no clock. The relevant quantity is the sample-point
  position within the bit, ideally at 50 % ± (budget above).
- **Timeouts**: none at the UART level. FIFO UARTs raise a "character timeout" interrupt (16550: no
  RX activity for 4 character times with data in the FIFO), which is a software convenience and not a
  wire requirement.

## 5. Flow control

UART has no ACK/NAK, no clock stretching and no arbitration. Optional flow-control mechanisms:

- **Hardware (RTS/CTS)**: the receiver deasserts its RTS# (drives it high) when its buffer is nearly
  full. The remote transmitter samples CTS# **before starting each character**, finishes any
  character already in progress, and then holds TX idle. Because of this, the receiver must reserve
  space for some in-flight characters: at least 1, and often 2-16 with a FIFO or a USB bridge
  (vendor-dependent).
- **Software (XON/XOFF)**: the receiver sends **XOFF = 0x13 (DC3, Ctrl-S)** to pause and **XON = 0x11
  (DC1, Ctrl-Q)** to resume, in-band on its own TX line. This requires full duplex and that the data
  stream never contains 0x11 or 0x13 (or an escape scheme). The pause latency is the time to transmit
  XOFF plus the remote's processing time, so the receiver needs headroom for several characters.
- **None**: the most common case on embedded links.

Character pacing: the transmitter may insert any idle gap between characters, so a software TX can
stall *between* frames without error.

## 6. Error handling

| Error | Detection | Signalled / recovery |
|---|---|---|
| Framing error | First stop bit sampled as 0 | Flag on that character (16550 LSR.FE). The receiver resyncs on the next falling edge. It may resync into the middle of a data stream and produce garbage until an idle gap occurs. |
| Parity error | Parity mismatch | Flag (LSR.PE). The character is still delivered. Recovery is up to software (no retransmit at this layer). |
| Overrun | New character completes while the RX buffer/FIFO is full | Flag (LSR.OE). The character is lost. |
| Break | Line at 0 for at least one full frame | Flag (LSR.BI) with a 0x00 character. The receiver waits for the line to return to mark before hunting for a start bit. |
| Noise / false start | Line back to 1 at mid start bit, or majority-vote disagreement | The false start is discarded. Some UARTs (STM32) set a noise flag (NF). |

The wire carries no error notification back to the sender. Retransmission, checksums and CRC
(e.g. Modbus CRC-16 with polynomial 0x8005, reflected, init 0xFFFF) belong to higher layers.

## 7. Transaction sequence

**Transmit one byte (8N1):**
1. If flow control is on: wait until CTS# is low (and no XOFF is pending).
2. Drive TX = 0 for T (start bit).
3. For i = 0..7: drive TX = data[i] for T.
4. (If parity is enabled: drive the parity bit for T.)
5. Drive TX = 1 for T x stop_bits.
6. Optionally idle, then repeat.

**Receive one byte (8N1):**
1. Wait for a falling edge on RX (while the line was idle high).
2. Wait T/2 and sample. If 1, it was a false start: go to 1.
3. For i = 0..7: wait T, sample (optionally 3-sample majority), and shift into bit i.
4. (Parity: wait T, sample, compare.)
5. Wait T and sample the stop bit. If 0, it is a framing error (if all bits were 0 and the line is
   still 0, report break and wait for RX = 1).
6. Deliver the byte. Go to 1. Hunting may start as soon as the mid-stop-bit sample is taken, which
   gives a 0.5 bit-time margin for transmitters that run fast.

```
TX:  ‾‾‾‾\____/‾‾‾‾\____/‾‾‾‾‾‾‾‾\____/‾‾‾‾\____/‾‾‾‾‾‾‾‾‾‾‾‾‾
         |St | D0| D1| D2| D3| D4| D5| D6| D7| Sp|   idle
RX sample:  ^   ^   ^   ^   ^   ^   ^   ^   ^   ^
           T/2 then every T (mid-bit)          stop check
(byte 0x55 = 01010101b sent LSB first: 1,0,1,0,1,0,1,0)
```

## 8. Emulator requirements

- **Pins**: 2 (TX out push-pull, RX in), plus 2 optional pins (RTS# out, CTS# in). None are open-drain.
  RS-485 needs 1 extra DE output, and TX/RX may be tied together for half duplex.
- **Bit-level primitives**:
  - Timed delay with a programmable bit period. The emulator needs a fractional or finely divisible
    baud counter, because an integer divisor at a low system clock gives large errors.
  - Drive pin to a level. Shift-out LSB-first of 5-9 bits.
  - Wait for a falling edge (with timeout for idle detection). Mid-bit sample. Optional 3-sample
    majority vote. Shift-in LSB-first.
  - Parity generate/check (XOR-reduce plus a mode bit). A hardware XOR-reduce or popcount-parity
    instruction helps.
  - Optional: oversampled edge detection for 1/16-bit phase accuracy. A simpler option is to align
    the timer on the detected edge and then wait 1.5 T for D0.
  - Break detect: count consecutive 0 samples past the frame length. Break generate: hold low for a
    programmable time.
- **Tightest timing**: one bit time T. At 115200 baud, T = 8.68 µs. At 921600, T = 1.085 µs. At
  3 Mbaud, T = 333 ns. Accuracy: the edge-to-sample timing must stay within about **±2 % of the bit
  period accumulated over 10-11 bits** (e.g. ±0.17 µs per bit at 115200). The RX edge must be
  detected with latency of at most ~1/16 T (540 ns at 115200, 68 ns at 921600). Detecting the edge
  late is fine *if* the latency is constant, because the sample point shifts uniformly. Jitter is
  what costs budget.
- **Hard real-time segments**: one TX frame (start bit through stop bit) and one RX frame (from the
  start edge to the mid-stop sample) cannot be paused. A TX frame can be stretched only *after* the
  stop bit (idle), never inside it.
  - **Safe TX switch points**: any time the line is idle (after at least 1 stop bit). The transmitter
    controls pacing, so TX is very interleaving-friendly.
  - **RX is the hard case**: the remote sends without warning. If the emulator is busy with another
    protocol and misses a start edge, that character is lost. Concurrent operation needs either a
    dedicated hardware thread or an edge-capture latch with timestamp so the falling edge is never
    missed. In time-multiplexed mode, the emulator should deassert RTS# (or send XOFF) before
    switching away, and then wait out any characters already in flight: up to 1 character plus the
    remote's FIFO slack.
- **Context to save/restore**: config (baud divisor about 16-20 bits, data bits 3, parity 3, stop
  bits 2, flow-control mode 2) is about 30 bits. TX state (shift register 9, bit counter 4, phase
  timer about 16) is about 30 bits. RX state is the same plus error flags (about 35 bits). Flow
  state (XOFF received/sent, RTS) is about 3 bits. Total is **~100 bits** if paused mid-frame (which
  breaks timing anyway). If switching only at idle, only the config of about 30 bits plus flags is
  needed.
- **Role differences**: there are no controller/peripheral roles. **RX is harder than TX**: it is
  asynchronous to the emulator, needs edge detection and a phase-aligned sampling timer, and loses
  data if not serviced. TX is fully emulator-paced. Auto-baud (measuring the width of the start bit
  or of 0x55 bits) needs an edge-to-edge timestamp/capture primitive.

## References

- National Semiconductor / TI, *PC16550D UART with FIFOs* datasheet (SNLS378) — LCR/LSR definitions, framing, break, 1.5 stop bits, 16x sampling, 4-character timeout. Mirror: https://pdos.csail.mit.edu/6.828/2018/readings/hardware/PC16550D.pdf (the old ti.com symlink URL now returns 404)
- TIA/EIA-232-F, *Interface Between DTE and DCE Employing Serial Binary Data Interchange* (RS-232 electrical and RTS/CTS semantics; paywalled).
- Maxim Integrated (Analog Devices) Application Note 2141, *Determining Clock Accuracy Requirements for UART Communications* (2003): https://www.analog.com/en/resources/technical-articles/determining-clock-accuracy-requirements-for-uart-communications.html
- STMicroelectronics RM0090 (STM32F4 reference manual), USART chapter — oversampling 16/8, majority vote of samples 8/9/10, noise flag, receiver tolerance tables: https://www.st.com/resource/en/reference_manual/rm0090.pdf (data-sampling figure mirrored at https://www.manualslib.com/manual/3287447/St-Stm32f405.html?page=976)
- ITU-T V.4 / ISO 646 / ANSI X3.4 for DC1 (0x11) and DC3 (0x13) control-character codes.
- Modbus over Serial Line Specification V1.02 (inter-frame 3.5-char / inter-char 1.5-char timing): https://modbus.org/docs/Modbus_over_serial_line_V1_02.pdf
- DMX512 break timing (92 µs TX minimum, 88 µs RX threshold): https://support.etcconnect.com/ETC/FAQ/DMX_Speed
- LIN break (at least 13 dominant bits): https://www.ni.com/en/shop/seamlessly-connect-to-third-party-devices-and-supervisory-system/introduction-to-the-local-interconnect-network-lin-bus.html
