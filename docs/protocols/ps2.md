# PS/2

PS/2 is IBM's synchronous serial interface for keyboards and mice (also AT keyboards, which use the
same electrical protocol on a 5-pin DIN connector). It has two open-collector lines, CLK and DATA. The
**device** (keyboard or mouse) always generates the clock, in both directions. The **host** (PC,
keyboard controller) can inhibit the bus by holding CLK low and can request to send by pulling DATA
low. Device-to-host traffic carries scan codes and mouse movement packets. Host-to-device traffic
carries commands (set LEDs, reset, set sample rate, enable reporting). Every byte is an 11-bit frame
(start, 8 data, odd parity, stop). Host-to-device frames add a 12th, device-driven ACK bit.

## 1. Signals and electrical behavior

| Signal | Driven by | Push-pull / open-drain | Idle level | Notes |
|---|---|---|---|---|
| CLK | Device (clock pulses); host (inhibit / request-to-send) | open-collector, wired-AND | high (pulled up) | Bidirectional. The host only ever *holds* CLK low and never toggles it. |
| DATA | Device (device->host bits, ACK); host (host->device bits) | open-collector, wired-AND | high (pulled up) | Bidirectional, and the direction turns around within a frame (host->device: host drives bits 1-11, device drives the ACK bit). |
| VCC / GND | — | — | +5 V | Device supply is +5 V; a device should draw no more than 100 mA. (±10 % tolerance unverified.) |

- Pull-ups are on the host side, typically 1-10 kΩ to +5 V (Chapweske: the exact value is not critical).
- Both sides must be able to *read* each line while releasing it. The device checks whether the host
  is holding CLK low, and the host checks for the device's ACK.
- **Level caution**: the bus is 5 V. Driving it from 3.3 V or lower I/O needs open-drain
  5 V-tolerant buffers or a level shifter (e.g. BSS138-style bidirectional shifter). Tiny Tapeout IHP
  (sg13g2) pads: the sg13g2_io library is a 1.2 V core / **3.3 V I/O** domain (`sg13g2_IOPadIn` is a
  3.3 V-to-1.2 V level shifter, IOVDD = 3.3 V), and the PDK docs state no 5 V tolerance. Treat them as
  **not 5 V tolerant** and use external level shifting. (For comparison, the Tiny Tapeout sky130 GPIO
  spec explicitly says its inputs are not 5 V tolerant.) Sources: IHP Open PDK I/O library docs and
  Tiny Tapeout GPIO spec, see References.
- Bus states: idle (CLK = 1, DATA = 1), inhibit (host holds CLK = 0), host request-to-send (host
  holds DATA = 0 and has released CLK).

## 2. Frame format

**Device-to-host (11 bits)**, clocked by the device. The host samples on the **falling** CLK edge.

| Bit | Field | Value |
|---|---|---|
| 1 | Start | 0 |
| 2-9 | Data D0..D7 | **LSB first** |
| 10 | Parity | **odd** (data + parity contains an odd number of 1s) |
| 11 | Stop | 1 |

**Host-to-device (11 bits + ACK)**, still clocked by the device. The device samples on the **rising**
CLK edge. The host changes DATA while CLK is low.

| Bit | Field | Driven by | Value |
|---|---|---|---|
| (RTS) | Request-to-send start bit | host | DATA = 0, placed before the first clock |
| 1-8 | Data D0..D7, LSB first | host | |
| 9 | Parity | host | odd |
| 10 | Stop | host releases DATA | 1 |
| 11 | ACK | device | 0 |

(Some sources count the start bit as bit 1, which makes ACK bit 12. The physical content is the same.)

No CRC and no bit stuffing. The only check is parity.

```
Device -> host:
CLK  ‾‾‾‾‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾‾‾‾‾
DATA ‾‾‾\___X_D0X_D1X_D2X_D3X_D4X_D5X_D6X_D7X_P_X‾‾‾‾‾‾‾‾‾‾‾
         St                                   Sp
        host samples each bit on CLK falling edge (11 falling edges)

Host -> device:
CLK  ‾‾\_______________/‾‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾‾‾‾
DATA ‾‾‾‾‾‾‾‾‾‾‾‾‾‾\______X_D0X_D1X_D2X_D3X_D4X_D5X_D6X_D7X_P_/‾‾‾\_/‾‾‾
       |<- >=100us ->|  ^St (host)                       Sp(release) ACK(dev)
       host inhibit   host releases CLK; device starts clocking (<=15 ms)
       device samples each host bit on CLK rising edge
```

## 3. How a transaction is split up

- **Bit**: one device-generated CLK cycle (60-100 µs).
- **Byte frame**: 11 clocks (device->host) or 11 clocks plus the ACK clock (host->device). The start
  bit (DATA = 0 with CLK idle, or host RTS) and stop bit (1) delimit the frame.
- **Packet / message** (above the link layer, not marked on the wire):
  - Keyboard scan codes are 1 to 8 bytes (e.g. Set 2 make code `E0 75`, break code `E0 F0 75`,
    Pause key is 8 bytes (unverified) and has no break code).
  - Mouse movement packets are 3 bytes (4 for IntelliMouse with wheel). Bit 3 of byte 1 is always 1,
    which is the only resync hint (unverified).
  - Command/response: the host sends a command byte, and the device replies `0xFA` (ACK) or `0xFE`
    (Resend), sometimes followed by data bytes (e.g. `0xF2` Read ID gives `FA AB 83`). Multi-byte
    commands (e.g. `ED xx` Set LEDs) need a 0xFA after each byte.
- Packet boundaries are implied by protocol state and inter-byte gaps, not by any marker.

## 4. Timing

Figures below were checked against Chapweske's summary of IBM's Technical Reference. Treat the exact
tolerances as approximate, since real devices vary.

| Parameter | Value |
|---|---|
| CLK frequency | **10-16.7 kHz** (period 60-100 µs) |
| CLK high time, CLK low time | 30-50 µs each |
| Clock source | **Device** in both directions. The host never clocks. |
| Device->host: DATA transition to CLK falling edge (setup) | ≥ 5 µs and ≤ 25 µs |
| Device->host: CLK rising edge to DATA transition (hold) | ≥ 5 µs |
| Device->host: host samples | on CLK falling edge (DATA stable throughout CLK low) |
| Device: before sending, CLK must be high continuously for | ≥ 50 µs (device checks for inhibit) |
| Device: polls for host request-to-send | at intervals ≤ 10 ms |
| Host inhibit / start of request-to-send: CLK held low | **≥ 100 µs** |
| Host->device: device begins clocking, measured from when the host *first pulled CLK low* | ≤ **15 ms** |
| Host->device: packet transmission time (Chapweske's interval (b)) | ≤ **2 ms** |
| Host->device: host changes DATA | while CLK is low. The device samples on CLK rising edge. |
| Host->device: ACK | After the stop bit the device pulls DATA low (the transition happens while CLK is high) and generates one last (11th) clock pulse, then releases. |
| Device response to a command (0xFA etc.) | ≤ 20 ms after the host releases CLK. BAT after power-on: `0xAA`/`0xFC` sent 500-750 ms after power-on. |

- The host side has no timing reference to match: it follows the device's clock edges, so host
  tolerance is simply "respond within the current half-cycle" (30 µs or more).
- The device side owns the timing: a device emulator must generate a 60-100 µs period, which is
  loose (±25 % of nominal is fine).
- Some hosts and devices also add timeouts on inter-byte gaps within a packet, e.g. a mouse packet
  resync after about 2 ms or more. These are implementation-defined.

## 5. Flow control

- **Inhibit**: the host holds CLK low (≥100 µs) to stop the device from transmitting. While inhibited,
  the device buffers data (a keyboard has a 16-byte buffer; a mouse keeps only its most recent movement packet) and
  sends it once CLK has been high for at least 50 µs.
- **Abort mid-frame**: if the host pulls CLK low before the device's 11th clock, the device must
  abort the frame and later retransmit the whole current "chunk" (e.g. both bytes of a multi-byte
  code, or a whole mouse packet), not just the byte. The device detects this by reading CLK while
  releasing it: if CLK stays low when the device released it, the host is holding it. After the
  11th clock the frame counts as delivered, and the host may then inhibit to stall the next byte.
- **Host request-to-send**: CLK low for ≥100 µs, then DATA low, then release CLK. This preempts the
  device. If the device was mid-frame before the 11th clock, the device aborts its frame. The host
  then receives a retransmission after the command exchange.
- **ACK**: there is a link-level ACK bit only for host->device frames (device pulls DATA low). Above
  that, the device replies with command-level `0xFA` (acknowledge) or `0xFE` (resend).
- **Arbitration**: none beyond the above. The host always wins by holding CLK low.
- **Clock stretching**: not by the host in the I2C sense. The host stalls between frames by inhibit,
  not inside a frame.

## 6. Error handling

| Error | Detection | Signalled / recovery |
|---|---|---|
| Parity error, device->host | Host checks odd parity | The 8042 sends `0xFE` (Resend), and the device resends its last byte (or the last non-`0xFE` byte). If errors persist the 8042 sets its PERR status flag. |
| Framing (stop bit = 0), device->host | Host checks bit 11 | Same as a parity error: `0xFE` (unverified). |
| Parity error, host->device | Device checks parity | Treated like an invalid command: device responds `0xFE` (Resend). The host retransmits. |
| Stop bit not 1, host->device | Host does not release DATA after the 11th clock | Device keeps clocking until DATA is released, then generates an error (response code unverified; behaviour varies by device). |
| No ACK bit | Host sees DATA high in the ACK slot | Host treats the transfer as failed and retries. |
| Device never clocks after RTS | 15 ms timeout (from host first pulling CLK low) | Host aborts (device absent or hung). |
| Frame takes too long | > 2 ms | Host aborts. |
| Invalid command | Device | Keyboard: `0xFE`. Mouse: `0xFE` once, then `0xFC` (error) on a second failure (mouse behaviour unverified). |
| Device self-test | After power-on or `0xFF` reset | `0xAA` = BAT passed, `0xFC` = BAT failed. Mouse then sends ID `0x00` (unverified). |
| Keyboard buffer overrun | Device | Keyboard sends `0x00` or `0xFF` as the error/overrun code (the Set 2/3 vs Set 1 split is unverified). |
| Aborted device frame (host inhibit) | Device | Silent. The device retransmits the byte. |

## 7. Transaction sequence

**Device -> host (e.g. keyboard sends 0x1C, the 'A' make code in Set 2):**
1. Device waits for CLK = 1 and DATA = 1 for ≥50 µs (bus idle, not inhibited).
2. Device drives DATA = 0 (start bit), waits 5-25 µs, and pulls CLK low for 30-50 µs (host samples the
   start bit on this falling edge).
3. Device releases CLK (high for 30-50 µs). During the high phase, ≥5 µs after the rising edge,
   the device sets DATA to the next bit.
4. Repeat for D0..D7, parity and stop (DATA released = 1). After each release of CLK, the device
   checks that CLK actually went high. If not, the host inhibited, and the device aborts (before the
   11th clock).
5. After the 11th clock, the device releases both lines and the byte is delivered.

**Host -> device (e.g. host sends 0xED Set LEDs, then 0x02):**
1. Host pulls CLK low for ≥100 µs (inhibit and abort any device frame).
2. Host pulls DATA low (start bit / request-to-send).
3. Host releases CLK.
4. Device notices DATA low with CLK high (it polls at least every 10 ms) and starts generating clocks.
   The first clock must come within 15 ms of step 1 (host first pulling CLK low).
5. On each CLK **falling** edge (i.e. while CLK is low), the host puts the next bit on DATA: D0..D7,
   parity. The device samples on each **rising** edge.
6. Host releases DATA (stop bit = 1).
7. Device samples the stop bit, then pulls DATA low (ACK, while CLK is high) and generates one last
   clock pulse (the 11th). It then releases CLK and DATA.
8. Host waits for CLK = 1 and DATA = 1 (end of ACK). The complete frame must take ≤2 ms.
9. Device sends `0xFA` (device->host frame) within 20 ms of the host releasing CLK. The host then sends the next byte
   (`0x02`), and the device sends `0xFA` again.

```
Host->device detail (one bit):
CLK   ‾‾‾\_________/‾‾‾‾‾‾‾‾‾\_________/
DATA  ===X================X===============
          ^host changes     ^device samples
          after falling     on rising edge
          edge (CLK low)
```

## 8. Emulator requirements

- **Pins**: 2, both bidirectional **open-drain** (drive low / release by toggling output-enable with
  output = 0, plus input read-back). External 5 V pull-ups and level shifting are needed (see §1).
- **Bit-level primitives**:
  - Drive-low / release on CLK and DATA, with read-back while released (to detect host inhibit or the
    device ACK).
  - Wait for edge or level on CLK (both directions) with timeout. The 15 ms and 2 ms host timeouts,
    and the ≥100 µs and ≥50 µs level-hold checks, need "wait for level stable for N µs".
  - Timed delay with µs resolution (30-50 µs half-periods, 5 µs setup/hold offsets).
  - Shift-in and shift-out, LSB-first, 8 bits. Odd parity generate/check.
- **Tightest timing**:
  - **Device role**: the emulator generates the clock. Half-periods are 30-50 µs, and data must
    change ≥5 µs away from edges. The accuracy needed is only about ±10 µs, which is very loose.
  - **Host role**: the emulator must sample DATA after each device falling edge, and change DATA
    (host->device) within the CLK-low phase, so it has **≤30 µs** (the minimum CLK-low time) to
    react to each falling edge. Response is clock-driven, so there is no accuracy requirement beyond
    meeting that deadline.
  - Overall, this is the slowest protocol in the set. Even 50 kHz-class instruction throughput is
    sufficient per bit.
- **Hard real-time segments**:
  - **Inside one 11/12-bit frame** (about 0.7-1.2 ms): a device emulator must not stall CLK
    mid-frame. A host emulator must not miss falling edges, which would cause desync and a parity
    error.
  - **Safe pause points**:
    - Host role: **holding CLK low (inhibit) is a free, protocol-sanctioned pause**. The host can
      stall the device indefinitely between frames, and even mid-frame (the device will retransmit).
      This makes PS/2 host the most interleaving-friendly role of all the protocols.
    - Device role: between frames, with the bus idle. The host expects command responses within
      about 20 ms. Unsolicited reports can be delayed arbitrarily, because the device just buffers
      them.
  - Time-multiplexed pin sharing is risky: a real PS/2 device will see the shared pins move. If the
    emulator is host, it should leave CLK held low (inhibit) while using other pins for something
    else, but then CLK cannot be shared.
- **Context to save/restore**: role 1 bit, direction 1, shift register 8, bit counter 4, parity
  accumulator 1, phase/timer about 12-16 bits, pending-command/response state about 8-16 bits, plus
  an optional TX buffer (a keyboard emulator needs a 16-byte queue = 128 bits). Without a buffer,
  this is **~40-50 bits**. Switching at an inhibit/idle point needs only about 10-20 bits (role +
  protocol-level state).
- **Role differences**:
  - **Device is harder**. It must generate the clock, check for host inhibit after every clock
    release (read-back while releasing), detect the request-to-send (DATA low while CLK high), abort
    and retransmit correctly, and produce the ACK bit. It must also implement the command state
    machine (BAT `0xAA` on reset, `0xFA` on every command, IDs, resend buffer).
  - **Host is easier**. It just follows the device clock, and it can stall the device at will by
    holding CLK low. The host's only timed actions are the ≥100 µs inhibit and the 15 ms/2 ms
    timeouts.

## References

- IBM, *Personal System/2 Hardware Interface Technical Reference* (1988), Keyboard and Auxiliary Device Controller / Keyboard and Mouse sections — the primary spec (not freely hosted; scans circulate).
- Adam Chapweske, *The PS/2 Mouse/Keyboard Protocol* (widely mirrored summary of the IBM reference, including timing): http://www.burtonsys.com/ps2_chapweske.htm (mirror of the former computer-engineering.org page)
- Adam Chapweske, *The PS/2 Keyboard Interface* (command set, 0xFA/0xFE/0xAA/0xFC codes, 16-byte buffer, BAT 500-750 ms, 8042 resend on parity error): https://users.utcluj.ro/~baruch/sie/labor/PS2/PS-2_Keyboard_Interface.htm
- Adam Chapweske, *PS/2 Mouse Interface*: mirrors via the Internet Archive of computer-engineering.org (not checked).
- OSDev Wiki, *PS/2 Keyboard* and *PS/2 Mouse*: https://wiki.osdev.org/PS/2_Keyboard , https://wiki.osdev.org/PS/2_Mouse (not checked: returned HTTP 403 to automated fetch)
- Atmel AVR313 *Interfacing the PC AT Keyboard* (device->host bit timing, host-side implementation): https://ww1.microchip.com/downloads/en/AppNotes/doc1235.pdf (not checked)
- IHP Open PDK, *IO and Periphery Library (sg13g2_io)*, available cells (3.3 V IOVDD, 3.3 V->1.2 V input level shifter): https://ihp-open-pdk-docs.readthedocs.io/en/latest/contents/io_library/01_available_cells.html
- Tiny Tapeout GPIO spec (sky130 pads; "input pins are not 5V tolerant"): https://tinytapeout.com/specs/gpio
