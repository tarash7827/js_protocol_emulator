# CAN (Classical CAN 2.0A/B, ISO 11898-1)

Controller Area Network is a multi-master, broadcast, differential serial bus that started in
automotive and is now common in industrial control (CANopen, DeviceNet, J1939). No node is a
controller or a peripheral: any node may transmit once the bus is idle. Messages carry an identifier
(11-bit "base" in CAN 2.0A, 29-bit "extended" in CAN 2.0B), not an address. The identifier also sets
the priority during bitwise, non-destructive arbitration. Every node checks every frame: receivers
acknowledge good frames in-frame, and any node can destroy a bad frame with an error frame. Our chip
works at the logic level only (TXD/RXD). An external transceiver (e.g. NXP TJA1051, TI SN65HVD230,
Microchip MCP2562) drives the differential CANH/CANL pair. This document covers Classical CAN only.
CAN FD (ISO 11898-1:2015: up to 64 data bytes, a faster data phase, CRC-17/21, FDF bit in place of r0)
is out of scope. A Classical CAN node that is not "FD-tolerant" sends error frames when it sees FD
frames, so an emulator must not share a bus with FD traffic.

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull/open-drain | Idle level | Notes |
|---|---|---|---|---|
| TXD (chip -> transceiver) | Our chip | Push-pull logic | 1 (recessive) | 0 = transceiver drives the bus dominant; 1 = transceiver releases the bus (recessive). Most transceivers have a TXD dominant-timeout (TJA1051: 0.3-5 ms, typ. 1 ms; varies by part) that releases a TXD held low. |
| RXD (transceiver -> chip) | Transceiver | Push-pull logic | 1 (recessive) | The logical bus state. It reflects our own TXD after the transceiver loop delay (TJA1051: 40-250 ns max TXD->RXD, depending on version). |
| CANH / CANL | Transceiver(s) | Differential, effectively open-collector | Recessive: both about 2.5 V, Vdiff about 0 V | Dominant: CANH about 3.5 V, CANL about 1.5 V, Vdiff about 2 V. The bus is a wired-AND: dominant (0) overrides recessive (1). Terminate with 120 ohm at each end. |
| STB / S (optional) | Our chip | Push-pull | Part-dependent | Transceiver standby or silent mode. Useful if the TXD/RXD pins are time-shared with another protocol (see section 8). |

- TXD and RXD are separate unidirectional pins with no turnaround. However, the node always receives
  what it sends, and the protocol depends on that (arbitration, ACK, bit-error detection).
- For transceiver-less bench tests, several nodes can share one open-drain wire (with a pull-up) as a
  wired-AND bus. On Tiny Tapeout, drive the pin low or turn its output-enable off, and read it back
  as RXD. This is not ISO-compliant but is fine for chip-to-chip testing.

## 2. Frame format

Bit order is MSB first for the ID, DLC, data bytes and CRC. Logic 0 = dominant, 1 = recessive.

### Data frame, base format (CAN 2.0A)

| Field | Bits | Value / notes |
|---|---|---|
| SOF | 1 | Dominant. Hard-sync edge. |
| Identifier | 11 | ID[10:0], MSB first. The 7 most-significant bits must not all be recessive (Bosch 2.0); many modern controllers ignore this rule. |
| RTR | 1 | Dominant = data frame, recessive = remote frame. |
| IDE | 1 | Dominant = base format. |
| r0 | 1 | Reserved. Sent dominant; receivers accept either value. (CAN FD uses this bit as FDF.) |
| DLC | 4 | Data length code. 0-8 = number of bytes. Bosch 2.0 says other values "may not be used"; ISO 11898-1 lets 9-15 appear on the wire and mean 8 bytes (unverified). |
| Data | 0-64 | 0-8 bytes, each MSB first. |
| CRC sequence | 15 | CRC-15 (see below). |
| CRC delimiter | 1 | Recessive (fixed form). |
| ACK slot | 1 | The transmitter sends recessive. Every receiver that got a correct CRC drives it dominant. |
| ACK delimiter | 1 | Recessive (fixed form). |
| EOF | 7 | Recessive (fixed form). |
| Intermission (IFS) | 3 | Recessive. Not part of the frame. Only overload frames may start here. Bus idle follows. |

### Data frame, extended format (CAN 2.0B)

| Field | Bits | Value / notes |
|---|---|---|
| SOF | 1 | Dominant |
| Base ID | 11 | ID[28:18] |
| SRR | 1 | Substitute remote request, always recessive |
| IDE | 1 | Recessive = extended format |
| Extended ID | 18 | ID[17:0] |
| RTR | 1 | Dominant = data frame, recessive = remote frame |
| r1, r0 | 2 | Reserved, sent dominant |
| DLC | 4 | As in the base format |
| Data, CRC, CRC delimiter, ACK, EOF, IFS | | Same as in the base format |

### Remote frame
Same as a data frame, but RTR is recessive and there is no data field. The DLC should equal the
length of the data frame being requested. If a data frame and a remote frame start with the same ID,
the data frame wins arbitration because its RTR bit is dominant.

### CRC-15
- Generator: x^15 + x^14 + x^10 + x^8 + x^7 + x^4 + x^3 + 1, which is **0x4599** (top bit implicit).
- Initial value 0, no final XOR, no reflection, processed MSB first.
- Covers the **unstuffed** bits from SOF through the end of the data field.
- Bit-serial form, per input bit b:
  `nxt = b XOR crc[14]; crc = (crc << 1) & 0x7FFF; if nxt: crc ^= 0x4599`.
- Hamming distance is 6, so any 5 random bit errors in a frame are detected (unverified; Bosch 2.0 only calls it a BCH code for frames under 127 bits).

### Bit stuffing
- Stuffed region: **SOF through the end of the CRC sequence.** After 5 consecutive bits of the same
  level, the transmitter inserts one bit of the opposite level. The stuff bit counts toward the next
  run, so a stuff bit can itself start a new run of 5.
- Not stuffed (fixed form): CRC delimiter, ACK slot, ACK delimiter, EOF, IFS, error frames and
  overload frames.
- Receivers remove stuff bits. Six equal consecutive bits inside the stuffed region are a stuff error.
  Error flags use this on purpose: 6 dominant bits break the stuffing rule.
- Worst-case frame length (including the 3-bit IFS) is in the table below. Without stuffing, the
  sizes are 44 + 8N bits (base) and 64 + 8N bits (extended), excluding IFS, where N is the number of
  data bytes.

| Format, 8 data bytes | Unstuffed + IFS | Worst-case stuff bits | Max with IFS |
|---|---|---|---|
| Base | 111 bits | 24 | 135 bits |
| Extended | 131 bits | 29 | 160 bits |

### Base data frame, bit-level diagram

```
 bus idle (recessive)
 ---+   +-----------+---+---+---+-------+--------------+---------------+-+-+-+-+-------+---+--
    |SOF|  ID[10:0] |RTR|IDE|r0 |DLC 4b | DATA 0..64b  |   CRC 15b     |D|A|D|  EOF  |IFS| idle
    +---+-----------+---+---+---+-------+--------------+---------------+-+-+-+-+-------+---+--
     0    11 bits     0   0   0   4 bits   8*N bits       15 bits      1 x 1  1111111 111
    |<------------- stuffed region (SOF .. CRC sequence) -------------->|<-- fixed form ->|
    |<--- arbitration field --->|                                          ^
          (ID + RTR)                                     ACK slot: tx sends 1, receivers drive 0

 Extended:  SOF | ID[28:18] | SRR=1 | IDE=1 | ID[17:0] | RTR | r1 | r0 | DLC | DATA | CRC ...
            |<------------- arbitration field ------------->|
```

### Error frame
- **Error flag**: 6 bits. An error-active node sends 6 dominant bits; an error-passive node sends 6
  recessive bits.
- Other nodes notice the stuff violation and send their own error flags, so the dominant flags of all
  nodes overlap into a run of **6-12 dominant bits**.
- **Error delimiter**: 8 recessive bits. After sending its flag, a node sends recessive and waits
  until it sees a recessive bit, then sends 7 more recessive bits.

### Overload frame
- **Overload flag**: 6 dominant bits. **Overload delimiter**: 8 recessive bits, with the same
  structure as an error frame.
- Sent in two cases:
  - A receiver's internal conditions need extra time before the next frame. Few modern controllers
    do this.
  - A node sees a dominant bit in the 1st or 2nd bit of intermission, or at the 8th (last) bit of an
    error or overload delimiter (Bosch 2.0B; error counters are not incremented). ISO 11898-1 also
    adds the last bit of EOF as seen by a receiver (unverified).
- At most 2 overload frames may be generated to delay the next data or remote frame.
- A dominant 3rd bit of intermission is SOF, not overload (Bosch 2.0B and ISO 11898-1). A node with a
  pending message then starts sending at its first ID bit, without sending its own SOF.

## 3. How a transaction is split up

- **Time quantum (tq)**: a prescaled oscillator period.
- **Bit**: 8-25 tq, split into segments (section 4).
- **Fields**: groups of bits (ID, control, data, CRC, ACK, EOF). The ID, DLC, data and CRC are MSB
  first. Data is the only byte-structured field. Stuff bits ignore field and byte boundaries.
- **Frame**: one of data, remote, error or overload. SOF (the first dominant edge after idle) and 7
  recessive EOF bits mark the boundaries. Frame lengths are implicit: the DLC sets the data length,
  and IDE selects the format.
- **Transaction**: CAN has none at the link layer. Each data frame is a complete one-way broadcast.
  - Request/response is either a remote frame followed by the matching data frame, or a
    higher-layer protocol (CANopen SDO, ISO-TP / ISO 15765-2 segmentation for payloads over 8 bytes).
- **Bus integration**: a node may only start participating after it sees 11 consecutive recessive
  bits (bus idle). That is ACK delimiter + EOF + IFS = 1 + 7 + 3 bits.

## 4. Timing

### Standard rates

| Bit rate | Bit time | Max bus length (CiA guideline) | Sample point (CiA 301: as close as possible to 87.5 %) |
|---|---|---|---|
| 1 Mbit/s | 1 us | 25 m | 87.5 % (75 % common in practice) |
| 800 kbit/s | 1.25 us | 50 m | 87.5 % (80 % common in practice) |
| 500 kbit/s | 2 us | about 100 m | 87.5 % |
| 250 kbit/s | 4 us | about 250 m | 87.5 % |
| 125 kbit/s | 8 us | about 500 m | 87.5 % |
| 50 / 20 / 10 kbit/s | 20 / 50 / 100 us | 1 / 2.5 / 5 km | 87.5 % |

The 75 %/80 % fallbacks at high rates are what Linux and Zephyr pick when a controller cannot reach
87.5 %; they are not CiA recommendations. Bus lengths are rules of thumb. They depend on the cable, the transceiver delay and the oscillator
tolerance. ISO 11898-2 high-speed CAN is specified up to 1 Mbit/s.

### Clock source
There is no clock line. Each node has its own oscillator and recovers bit timing from recessive to
dominant edges on RXD.

### Bit segments
Bit time = SYNC_SEG + PROP_SEG + PHASE_SEG1 + PHASE_SEG2, in tq.

| Segment | Length | Purpose |
|---|---|---|
| SYNC_SEG | 1 tq | Edges are expected here. |
| PROP_SEG | 1-8 tq | Covers 2 x (bus propagation + transceiver loop delay), so arbitration and ACK work end to end. |
| PHASE_SEG1 | 1-8 tq | May be lengthened by resynchronization. |
| PHASE_SEG2 | max(PHASE_SEG1, IPT), up to 8 tq | May be shortened by resynchronization. IPT (information processing time) is 2 tq or less. |
| SJW (resync jump width) | 1 to min(4, PHASE_SEG1) tq | Maximum adjustment per resync. |

- Total bit time is 8-25 tq. tq = BRP / f_osc.
- Controllers usually merge PROP_SEG and PHASE_SEG1 into a single TSEG1 register.

### Sample point and synchronization
- **Sample point**: the end of PHASE_SEG1. 87.5 % is the usual target. Some controllers offer triple
  sampling (majority of 3 samples around the sample point), which is only useful at low rates.
- **Hard synchronization**: on the recessive-to-dominant edge of SOF after bus idle (or intermission),
  the bit-time counter restarts so that the edge falls in SYNC_SEG.
- **Resynchronization**: on other recessive-to-dominant edges (Bosch 2.0 uses only that edge
  direction). At most one resync per bit time, and none in the same bit as a hard sync.
  - Phase error e = position of the edge relative to SYNC_SEG.
  - If the edge falls in PROP_SEG or PHASE_SEG1 (e > 0), PHASE_SEG1 is lengthened by min(e, SJW).
  - If the edge falls in PHASE_SEG2 (e < 0), PHASE_SEG2 is shortened by min(|e|, SJW).
  - An edge is only used if the bus value at the previous sample point differs from the value after
    the edge.
  - A node transmitting a dominant bit does not resync on a recessive-to-dominant edge with positive
    phase error (Bosch 2.0B rule 4; ISO 11898-1 refines the edge cases).
- Stuffing guarantees a recessive-to-dominant edge at least every 10 bits inside the stuffed region
  (5 + stuff + 5 in the worst case), so the clocks stay aligned. Bosch 2.0B gives 29 bit times as the
  maximum gap between edges usable for resync over a whole frame (error frames included).

### Clock mismatch tolerance (Bosch / Hartwich)
- The oscillator tolerance df must satisfy both:
  - df <= min(PS1, PS2) / (2 x (13 x NBT - PS2))
  - df <= SJW / (20 x NBT)

  where NBT is the bit time in tq.
- The absolute maximum is 1.58 % (PROP_SEG = 1, PHASE_SEG1 = PHASE_SEG2 = SJW = 4; only usable up
  to about 125 kbit/s). Bosch 2.0 says ceramic resonators work up to about 125 kbit/s and a quartz
  oscillator is needed for the full speed range. Real configurations at 1 Mbit/s usually need about
  0.5 % or better (unverified), so use a crystal, not an RC oscillator.

### Setup/hold and timeouts
- There are no setup/hold specs as in clocked buses. Instead, every node must sample the bit within
  its sample window after the round-trip delay. At 1 Mbit/s, the round trip (2 x (cable delay at
  about 5 ns/m + transceiver loop delay)) must fit inside PROP_SEG.
- Timeouts:
  - The transceiver TXD dominant timeout (part-specific, ms range).
  - Bus-off recovery needs 128 occurrences of 11 consecutive recessive bits (at least 1408 bit
    times, 1.4 ms at 1 Mbit/s).
  - The protocol has no response timeout. Higher layers define them.

## 5. Flow control

- **Arbitration (CSMA/CR, bitwise non-destructive)**:
  - Any node may start a frame when the bus is idle. Nodes that start in the same bit time
    hard-sync together and send their arbitration fields (ID, plus SRR/IDE/RTR) bit by bit.
  - A node that sends recessive but reads dominant on RXD has lost. It stops driving immediately
    (in the same bit), becomes a receiver for the rest of the frame, and retries automatically when
    the bus is idle again.
  - The lowest numeric ID wins. With the same base ID, a base data frame beats an extended frame
    (the base frame's dominant RTR meets the extended frame's recessive SRR), and a data frame beats
    a remote frame.
  - Two nodes must never send different data frames with the same ID. Arbitration cannot separate
    them, so the result is bit errors.
- **ACK**:
  - Every receiver that computed a matching CRC (whether or not it filters out that ID) drives the
    ACK slot dominant.
  - The ACK slot only proves that at least one node received the frame, not which node.
  - A transmitter that reads recessive in the ACK slot raises an ACK error and retransmits.
- **Overload frames**: the only receiver-side "wait state". They delay the next frame by at most 2
  overload frames.
- **Error-passive suspend**: an error-passive node that has just transmitted must wait an extra 8
  recessive bits (suspend transmission) after intermission before it starts again.
- There is no per-byte handshake, no clock stretching and no back-pressure. A slow receiver drops
  frames, usually reported as an overrun in its controller.

## 6. Error handling

| Error | Detected by | Condition |
|---|---|---|
| Bit error | Any node that is sending | RXD differs from TXD at the sample point. Exceptions: sending recessive and reading dominant in the arbitration field (lost arbitration) or the ACK slot (ACK received), and an error-passive node sending its recessive error flag. |
| Stuff error | All nodes | 6 equal consecutive bits in the stuffed region. |
| CRC error | Receivers | The computed CRC does not match the received CRC. The error flag starts at the bit **after the ACK delimiter**, so the ACK slot is not driven. |
| Form error | All nodes | A fixed-form bit has the wrong value (CRC delimiter, ACK delimiter, EOF, error or overload delimiter). Exception: for a receiver, a dominant last bit of EOF is not a form error (Bosch 2.0B treats it as "don't care"; ISO 11898-1 makes it trigger an overload frame (unverified)). |
| ACK error | Transmitter | ACK slot is recessive. |

### Signalling and recovery
- On a bit, stuff, form or ACK error, the node sends an error flag starting with the next bit. The
  flag deliberately breaks stuffing, so every node discards the frame. Data stays consistent across
  the network.
- The transmitter retransmits automatically after the error frame and intermission.
- Frame validity:
  - For a transmitter, the frame is valid once EOF completes with no error.
  - For a receiver, it is valid at the next-to-last EOF bit. This "last-bit" rule can cause
    duplicate frames.

### Fault confinement
Each node keeps a TEC (transmit error counter) and a REC (receive error counter).

| State | Condition | Behavior |
|---|---|---|
| Error-active | TEC <= 127 and REC <= 127 | Sends dominant (active) error flags. |
| Error-passive | TEC > 127 or REC > 127 | Sends recessive (passive) error flags. Waits 8 extra bits (suspend) after its own transmission. |
| Bus-off | TEC > 255 | Does not drive the bus at all. Returns to error-active with TEC = REC = 0 after 128 x 11 recessive bits (often only on a host request). |

Main counter rules (Bosch 2.0, rules 1-12, simplified):
- Receiver detects an error: REC + 1, except for a bit error during its own error or overload flag.
- Receiver reads dominant as the first bit after sending its error flag: REC + 8.
- Transmitter sends an error flag: TEC + 8. Exceptions:
  - An error-passive transmitter that sees an ACK error and no dominant bit during its passive flag.
  - A stuff error during arbitration on a recessive stuff bit that was read as dominant.
- Bit error while sending an active error flag or overload flag: TEC + 8 (transmitter) or REC + 8
  (receiver).
- After an error or overload flag, 14 consecutive dominant bits (active) or 8 (passive), and each
  further 8 dominant bits: +8 to the relevant counter.
- Successful transmission: TEC - 1 (if above 0).
- Successful reception: REC - 1 if REC is 1-127. If REC > 127, set it to a value between 119 and 127.

## 7. Transaction sequence

### Transmit (write) of a base data frame, ID 0x123, 1 byte
1. Wait for bus idle (11 recessive bits after reset or bus integration, otherwise the end of
   intermission, plus suspend if error-passive).
2. Drive SOF dominant and hard sync on it.
3. Shift out ID[10:0] and RTR. For each bit:
   - Drive TXD at the start of the bit.
   - Insert a stuff bit if needed.
   - At the sample point, read RXD.
   - If you sent 1 and read 0, you lost arbitration: switch to receive.
4. Shift out IDE, r0, DLC, data and CRC. Any mismatch is a bit error: send an error flag. Keep
   updating the CRC and the stuff counter as you go.
5. Send the CRC delimiter (recessive) and the ACK slot (recessive). Sample RXD in the ACK slot: it
   must be dominant, otherwise it is an ACK error.
6. Send the ACK delimiter and 7 EOF bits (all recessive) and check them. Then 3 bits of intermission.
7. Success: TEC - 1.

### Receive (read) of the same frame
1. Detect the falling edge on RXD (SOF) while idle and hard sync.
2. At each sample point, destuff, check for stuff errors, and update the CRC.
3. Decode IDE to pick the format, DLC to get the data length, then the data and CRC.
4. After the CRC delimiter, if the CRC matched, **drive TXD dominant for exactly the ACK slot** and
   release it at the ACK delimiter.
5. Check the ACK delimiter and EOF. The frame is valid at the 6th EOF bit.

A remote-frame "read": node A sends a remote frame with ID X and RTR = 1. Node B (the owner of X)
later sends a data frame with ID X.

### Timing diagram (base frame, nodes A and B arbitrate, receiver C ACKs)

```
bit:      idle SOF  10   9   8   7   6   5   4   3   2   1   0  RTR IDE r0 DLC.. ... CRCd ACK ACKd EOF
A TXD  ‾‾‾‾‾‾‾‾\___/‾‾‾\___/‾‾‾\___ ...  ID=0x123 (0b001_0010_0011) .................  ‾‾‾ ‾‾‾ ‾‾‾ ‾‾‾‾
B TXD  ‾‾‾‾‾‾‾‾\___/‾‾‾\___/‾‾‾‾‾‾‾‾‾‾‾‾  (B sends 1 where A sends 0 at ID[x] -> reads 0, stops driving)
C TXD  ‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾  \___/ ‾‾‾‾‾‾‾‾‾
RXD    ‾‾‾‾‾‾‾‾\___/ = wired-AND of all TXDs (delayed by the transceiver loop) ........ ‾‾‾ \___/ ‾‾‾‾‾‾‾‾
              ^hard sync                                                           ^ACK slot dominant

one bit:  |SYNC|  PROP  |   PHASE1   |  PHASE2  |
          | 1tq| 1..8tq |   1..8tq   |  <=8 tq  |
                                     ^ sample point (about 87.5 %)
          TXD changes at the start of SYNC; RXD is read at the sample point.
```

## 8. Emulator requirements

### Pins
- 2 pins: TXD (output, push-pull, idle 1) and RXD (input).
- Optional third pin: transceiver STB/S (output) to take the node off the bus while the pins are
  reused.
- For transceiver-less tests: 1 bidirectional pin with open-drain emulation (OE toggling), reading
  the pin back as RXD.

### Bit-level primitives
- A tq-resolution bit-timing engine with:
  - A programmable prescaler.
  - SYNC/TSEG1/TSEG2 counters.
  - Hard sync on a falling edge.
  - Resync with SJW (lengthen PS1 / shorten PS2) on falling edges.
  - Edge detection on RXD at tq granularity or better, with an RXD synchronizer (2 flip-flops).
- Drive TXD at the bit start, then **sample RXD at the sample point of every bit, including the bits
  we send.**
- Stuff insertion and stuff removal with a 3-bit run counter plus the last bit value, applied only in
  the stuffed region. Detect 6 equal bits (stuff error).
- CRC-15 (0x4599) updated serially on unstuffed bits. Cheap in hardware (15 flip-flops + 5 XORs).
  Too slow in software at 1 Mbit/s unless a CRC instruction or unit exists.
- Compare TXD with RXD (bit error) with masks for the arbitration field and ACK slot.
- Field sequencer: tracks SOF/ID/SRR/IDE/RTR/DLC/data/CRC/delimiters/EOF/IFS, branching on IDE and
  DLC.
- Fixed-form checks, error and overload flag generation, and 11-recessive-bit idle detection.
- TEC and REC arithmetic (+1, +8, -1) and state thresholds.

### Tightest timing
- At 1 Mbit/s a bit is 1 us. With a typical 8-20 tq per bit, tq = 50-125 ns.
- Each bit needs these events: drive TXD in SYNC_SEG, sample RXD at the sample point, and possibly
  adjust timing on an edge. **Every bit costs about 3-5 sequenced micro-operations**: sample, destuff,
  CRC, compare, decide the next TX bit (including stuffing) before the next SYNC_SEG.
  - The decide-to-drive window is PHASE_SEG2, which may be only 2-3 tq (100-375 ns) after an SJW
    shortening.
  - Example: with a 50 MHz core clock, 1 bit = 50 cycles and PHASE_SEG2 might be only about 5-10
    cycles.
- Required accuracy:
  - The sample point must land within about +/-1 tq.
  - Total oscillator plus timing error must be under about 0.5 % at 1 Mbit/s. The core clock must
    come from a crystal.
- Recommendation: put the bit-timing, stuff and CRC logic in **dedicated hardware**, so software only
  handles whole fields or bytes. Alternatively, cap software-only CAN at 125-250 kbit/s.

### Hard real-time segments
- **From SOF to the end of EOF, everything is hard real-time** for every node on the bus, not just
  the transmitter. A receiver must:
  - Resync continuously (the other node's oscillator drifts).
  - Destuff and run the CRC.
  - Drive the ACK slot in the exact bit.
  - Send error flags within 1 bit of detecting an error.
- You cannot stop a frame midway (not even "hold the clock low" as in I2C). Stopping a transmission
  midway makes other nodes see an error or a stuck dominant bus. Stopping a reception means losing
  the frame and missing the ACK, and as a transmitter it raises TEC.
- **Arbitration needs read-back while transmitting every bit**, and the result of the read can stop
  transmission in the very next bit. The TX path and the RX path must run in the same thread
  together. A "fire and forget" shift register is not enough.
- **Safe switch points**:
  - Only while the bus is idle (after intermission, not during a frame), or while the node is
    deliberately off the bus (bus-off, or transceiver in standby or silent mode).
  - After any suspension, the node must re-integrate: watch for 11 consecutive recessive bits before
    it transmits or decodes again.
  - Frames that arrive while the node is suspended are lost. If our node was the only receiver,
    the sender sees ACK errors.
  - With pin sharing (time-multiplexing, case b), TXD must stay high (recessive) or the transceiver
    must be in standby. Any other protocol toggling TXD would put dominant bits on a live CAN bus and
    corrupt other nodes' frames. In practice, CAN pins should be dedicated, or gated by the
    transceiver's STB pin.
- **Concurrent case (a)**: CAN needs a context that is serviced every tq (or at least at every sample
  point and SYNC_SEG) without fail. Any other context must not delay it by more than a fraction of a
  tq. This favors a hardware CAN bit engine, or a hardware thread with guaranteed time slots.

### State to save/restore
- Between frames (the only legal suspend point):
  - Bit-timing configuration: BRP about 8-10 bits, TSEG1 4, TSEG2 3, SJW 2.
  - TEC 9, REC 8 and error state 2 bits.
  - Pending TX frame: ID 29, IDE/RTR 2, DLC 4, data 64.
  - Optional acceptance filter (ID + mask, about 58 bits).
  - Total about **130-200 bits**.
- During a frame (for reference only; it cannot really be suspended):
  - Shift data, plus the RX frame buffer (about 99 bits).
  - CRC 15, stuff count and last bit 4, field and bit counters about 10, tq counter and phase about 10.
  - Flags: arbitration-lost, transmitter/receiver, error flags.
  - Total about **350 bits**.

### Role differences
- CAN has no controller/peripheral split. Every node is both transmitter and receiver, and must do
  both in every frame (a transmitter checks its own bits; a receiver drives ACK and error flags).
- Transmitting is a little harder: it needs a closed loop between arbitration and bit-error
  monitoring, automatic retransmission, and suspend timing.
- Receiving also needs precise output timing (ACK, error flags). A **listen-only (silent) mode**,
  where we never drive TXD, is much easier and useful as a bus monitor or sniffer. It still needs
  full bit timing, resync and destuffing. A listener cannot ACK, so it cannot be the only other node
  on a bus.

## References
- Bosch, *CAN Specification Version 2.0* (1991), Parts A and B. Primary spec for frames, stuffing,
  CRC, bit timing and fault confinement. Checked against the copy at
  https://customdesignspros.github.io/wp-content/uploads/CAN-specification.pdf (the former
  esd.cs.ucr.edu copy now fails TLS). Part B pages 44-48 (frame, CRC), 51-54 (error/overload frames,
  intermission, suspend), 57-63 (validation, stuffing, errors, fault confinement rules 1-12), 64-68
  (oscillator tolerance, bit timing, synchronization).
- ISO 11898-1:2015, *Road vehicles - Controller area network (CAN) - Part 1: Data link layer and
  physical signalling* (paywalled; also defines CAN FD): https://www.iso.org/standard/63648.html
- ISO 11898-2:2016, high-speed physical medium attachment (transceivers):
  https://www.iso.org/standard/67244.html
- F. Hartwich, A. Bassemir (Bosch), *The Configuration of the CAN Bit Timing*, 6th iCC 1999.
  Oscillator tolerance formulas and the 1.58 % maximum:
  https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/8bit/19248/1/Bosch_The%20Configuration%20of%20the%20CAN%20Bit%20Timing.pdf
- Microchip, *Oscillator Tolerance* (same two conditions, written as 2 x 10 x NBT):
  https://onlinedocs.microchip.com/oxy/GUID-D6315DA4-4399-4D39-80F4-F1F66A173640-en-US-2/GUID-C0ACF996-8FC6-4F73-A4F0-930654BFABB8.html
- CiA 301 / CiA 601 (CAN in Automation), recommended bit timings and sample points. Bus-length table
  and the 87.5 % sample-point rule: https://can-cia.org/can-knowledge/canopen-lower-layers
- Zephyr commit explaining the 75 %/80 %/87.5 % sample-point defaults (following Linux):
  https://mirrors.sustech.edu.cn/git/12411711/zephyr/-/commit/fba27b4bde47e97175adf87c8bcd06aadcd8a43b
- TI SLOA101, *Introduction to the Controller Area Network (CAN)*:
  https://www.ti.com/lit/an/sloa101b/sloa101b.pdf (not checked)
- Microchip AN754, *Understanding Microchip's CAN Module Bit Timing*:
  https://ww1.microchip.com/downloads/en/AppNotes/00754.pdf (not checked)
- NXP TJA1051 datasheet Rev. 9 (TXD-RXD loop delay 40-250 ns, TXD dominant timeout 0.3-5 ms):
  https://www.nxp.com/docs/en/data-sheet/TJA1051.pdf

Notes on uncertain points:
- Transceiver loop delays and dominant timeouts vary by part; check the specific datasheet.
- CiA bus lengths are guidelines.
- The ISO 11898-1:2015 resync and transmitter edge cases differ slightly from Bosch 2.0. Verify them
  against the ISO text before writing RTL. (The 3rd-intermission-bit SOF rule is already in Bosch
  2.0B.)
