# Original Xbox remote-controller experiment

This document records the hardware, software, and code provenance for a local
ESP-KVM build that is being evaluated as a remotely operated original Xbox
controller. An opt-in XID firmware implementation is now available for initial
hardware testing. On 2026-10-11 the real Xbox enumerated it and a 200 ms D-pad
Down press moved XBMC from Games to Movies. All individual controls were then
checked in Xbox Controller Tool on physical controller port 1 (see below).
The initial touchscreen overlay was confirmed working by the operator.
Gameplay and the subsequent proportional-stick update still need validation.

## Unplug a Wi-Fi controller from the Xbox

Update the main P4 firmware and each S3 you intend to unplug. The P4 selects
the paired station MAC for that player. S3 firmware 0.2.3 advertises support
in signed discovery. Dongles on 0.2.1 or 0.2.2 need a USB installation.
Use the [OTA-enabled S3 build](../s3-dongle/README.md#wi-fi-firmware-updates)
to install hotplug support and enable future updates over Wi-Fi.
Preserve the existing Wi-Fi credentials, shared pairing key and slot assignments
when building the private images. The web console does not need an update.
In mixed mode an active direct P1 connection returns a conflict.

With the agent API enabled, use Node 22+ from the repo root. For a protected
KVM, set `ESPKVM_SESSION` to the existing kvm_session cookie value. Set
`NODE_EXTRA_CA_CERTS` to the device CA file if needed.

```sh
node tools/xbox-controller.mjs https://espkvm.local unplug P1 for 3000 ms
node tools/xbox-controller.mjs https://espkvm.local detach P2
node tools/xbox-controller.mjs https://espkvm.local attach P2
node tools/xbox-controller.mjs https://espkvm.local status P1 12345
```

Use the printed command ID in place of 12345. Detach stays in effect until
attach, a timed unplug, or a dongle restart. The timer starts when the S3 USB
task removes its USB pull-up. It runs independently of the P4, Wi-Fi and CLI.
The S3 clears the queued and current XID reports before reattaching. A control
held across reconnection can be pressed again after it returns to neutral.

`POST /api/v1/xbox/controller` accepts JSON with numeric `player` (1..4) and
`action` (`detach`, `attach`, `unplug`, or `status`). Supply an integer
`ms` (100..60000) only for unplug. Supply the returned `id` only for status.

```json
{"player":1,"action":"unplug","ms":3000}
```

HTTP 202 means the P4 queued the request. Poll with
`{"player":1,"action":"status","id":12345}`. Both result fields start as null.
`accepted: true` means the paired S3 acknowledged this command. After a timed
unplug, `xboxConfigured: true` requires the S3 XID driver to open again and
TinyUSB to report configured. While detached this field is false. Attach on
an already configured port is idempotent. The CLI polls for acknowledgment
and, for attach/unplug, configuration. A timeout leaves the outcome unknown.
A status query never sends another command. Only the latest ID per slot is kept.

The P4 returns 400 for invalid fields, 404 for an unknown or superseded ID,
409 for a busy slot or active direct P1, 501 for a legacy dongle or non-S3
build, and 503 for missing/stale signed discovery. A stale or missing
acknowledgment cannot establish what the title displayed.

The web player strip, video overlay and LCD distinguish a virtual unplug from
a missing receiver. **Virtually unplugged** means the paired receiver reports
that it disconnected its USB device in software. **Reconnecting to Xbox**
means it has reattached and is waiting for USB configuration. The compact LCD
uses **UNPLUGGED** and **REATTACH**; tap the tile for details. These labels use
fresh signed receiver telemetry and do not measure physical cable insertion.

### Physical acceptance run after deployment approval

Launch the Xbox XKD1 diagnostic title and open a live stream. Save the CLI
output and advancing XKD1 panels (frames, presence, held mask and input
counters) for each step.

1. Start with P1-P4 present. Run three 3000 ms cycles on each slot. During
   each window record the selected slot OFF and back ON. Press A on a second
   slot during the gap and check that its press and release counters advance.
2. Hold RT on P1 until the app shows `held=8000`. Keep refreshing the same
   input through a timed unplug. Close the command client after acceptance.
   Observe P1 OFF, then ON with RT clear. Press and release A and check the
   P1 counters. Release and press RT again and verify a new RT transition.
3. Detach P2-P4, checking the remaining input after each removal. Detach P1
   and keep the title running with all four OFF for at least 15 seconds.
   Attach P1, verify a fresh A press, then attach P2-P4 and check each slot.
   Restore all four before ending the run.


## Physical-console validation (2026-10-11)

### Experimental Series-controller Bluetooth bridge

The fifth LCD mode is opt-in (`KVM_XBOX_BLE`), using NimBLE on the P4 and HCI
over SDIO through the existing C6. Discovery was confirmed by the operator on
2026-10-11. With firmware `f8aec1c`, the operator confirmed all buttons working
in Xbox Controller Tool on the physical console. Serial evidence also recorded
a passing DHKey self-test, encrypted 16-byte-key bonding, and 127 valid input
reports forwarded to the USB input path. Intermediate analog values, long holds,
reconnect persistence, latency, and long-session stability still need validation.
Enter the Bluetooth mode and hold the Series
controller's Pair button until its light flashes rapidly. Once enabled,
Bluetooth stays active when cycling to hidden, stats, or touchscreen controls;
hiding the overlay no longer disconnects the controller. In Bluetooth view,
tap **Disconnect** to explicitly stop Bluetooth and release its inputs, or
**Connect** to enable it again. The operator verified the hide-without-disconnect
behavior and the original single-event button display with `61c58e0`.

The input-history overlay now shows:

For gameplay, tap unused top/bottom bar space once from Bluetooth setup to show
**inputs only**: a 32-pixel strip at the very bottom, with recent events such as
`A > LEFT+X`. No connection panel, stats, or timing controls cover the game.
Older events are omitted when necessary to fit whole entries on one line.
Tap again for **fully hidden**. Both modes keep Bluetooth connected. The strip
overlays the bottom 32 pixels (inside a black bar when one exists); it does not
shrink or rescale the game. Recording still forces visible recording controls.

The full Bluetooth setup/debug view retains:

- **NOW:** held controls, highlighted, with releases reflected immediately.
- **Sequence:** eight recent press events, oldest first, e.g. `A > LEFT+X`.
  Repeated reports do not add events. Additive presses within 50 ms group as a
  chord; releases do not create entries. Long combinations abbreviate with `...`.
- **TIMING:** toggles the latest event's hold duration and preceding neutral
  gap in milliseconds. These are observed USB-submission timings, not game
  execution latency or an exact measurement of physical finger timing.

History clears after three seconds neutral; holding a control keeps it visible.
It observes USB reports after touchscreen/Bluetooth/network priority arbitration,
so blocked commands do not masquerade as output and remote macros appear too.
Submission is not proof that a game acted on a report. Stick direction labels
use 12000-on/8000-off hysteresis without changing the actual analog input.
LB/RB labels keep their Series names (Black/White on the original Xbox).
The history/timing implementation passes host regression tests; physical overlay
verification is pending.

Enabling Bluetooth again first attempts a direct connection to the last
encrypted, bonded controller remembered during this boot; wake it with its
Xbox button if needed. After ten seconds without a
connection, discovery resumes and can recognize that peer without a name in
its advertisement. Hold Pair only for initial pairing or if reconnect fails.
This same-boot reconnect path still needs physical validation.

Reconnect recovery is experimental: transient link loss triggers up to three
rescans, two seconds apart before each scan, while Bluetooth is enabled.
Disconnect cancels recovery; changing display modes does not. A peer requesting repeat pairing can replace
only its own bond once per connection, with Secure Connections and a 16-byte key;
an authenticated bond cannot be replaced with an unauthenticated one. Bonds
are not globally cleared. Link timeout tolerance is being tested at six seconds
(previously 2.56 seconds); USB's stale-input release remains 500 ms.

On 2026-10-11, the operator confirmed that the recovery build `371e4b8`
worked after flashing and pairing again. Serial logs showed a passing DHKey
self-test, encrypted bonding with a 16-byte key, and 58 valid reports forwarded
to USB. LCD updates remained approximately 29-30 fps. That attempt succeeded
without automatic retry or bond replacement, so it does not establish which
change restored operation. Repeated mode-exit/reentry and controller power-cycle
tests are still needed to validate reconnect reliability.

Only the `Xbox Wireless Controller` advertisement and HID input report ID 1
with a 16-byte payload are accepted. Sticks remain proportional; 10-bit
triggers scale to 8-bit XID pressure. RB maps to Black, LB to White. Guide and
Share are ignored, and rumble is not forwarded. Touch inputs take priority,
then fresh Bluetooth input, then browser keyboard input. No reports for 500 ms
releases the USB state; verify long holds during physical testing.

The current test configuration keeps bonds in RAM, so pairing after a reboot
may require the Pair button again. Persistent reconnect and broader firmware
report layouts are not yet supported. Wi-Fi and LCD coexistence need a soak
test before enabling this by default. The installed legacy C6 advertises HCI
and initializes its controller itself: `KVM_XBOX_BLE_LEGACY_CP` skips newer
controller lifecycle RPCs. It must not be blindly enabled on a newer C6 image.

Protocol reference: [ESP32-XboxBLE's discovered Series mapping](https://github.com/rear16/ESP32-XboxBLE#discovered-mapping).
This implementation uses ESP-IDF's native NimBLE API, not the Arduino library.
The first physical pairing attempt connected but was rejected by the controller
with peer SMP DHKey-check error `0x50B`. The next test matches the reference's
bonding + MITM-request + Secure Connections flags, with NoInputNoOutput I/O.
That I/O model still means Just Works pairing, not verified MITM protection.
The auth-flag retry also failed with `0x50B`. The next diagnostic uses a
random-static own address, matching [the original Xbox BLE client reference](https://github.com/asukiaaa/esp32-client-for-xbox-controller-with-nim-ble/blob/master/src/main.cpp).
This test identity is stable within a boot, not yet persisted across reboots.

Both public and random-static address attempts failed with the same `0x50B`.
[Espressif issue 241](https://github.com/espressif/esp-hosted-mcu/issues/241)
documents a matching IDF 6.1 P4 TinyCrypt ECC regression. Our SDK has the
reported missing `soc/soc_caps.h` include in `ecc_dh.c`. The BLE option now
selects `BT_NIMBLE_CRYPTO_STACK_MBEDTLS`, retaining LE Secure Connections
rather than falling back to weaker legacy pairing. A published Bluetooth
P-256 known-answer test exercises NimBLE's selected backend at HCI sync and
blocks scanning if it fails. This workaround changes neither the shared SDK
installation nor the C6 firmware; the later combined build passed button testing.
After this switch, the operator reported `CONNECTED - TEST BUTTONS`, but the
Series light kept blinking and no Xbox test indicators moved. That status only
proved encrypted discovery/subscription completed, not usable input. The next
test reads the HID report map and subscribes to all HID input reports, as the
reference clients do. Only report ID 1 is translated; other report IDs are
not treated as gamepad buttons. LCD `CONTROLLER INPUT ACTIVE` now requires a
valid received gamepad report; periodic logs count notifications and forwards.

Separate display issue: the operator observed repeated/rolling LCD
output during this test. The network JPEG was clean, and logs showed two LCD
initialization timeouts followed by write-only fallback. The operator then
reseated the ribbon and reported that the screen was fixed. No LCD software fix
was established by this observation; Bluetooth reconnect failures continued.

### Wired and remote input baseline

Firmware: `2120786`, ESP DEVICE port connected to original Xbox controller
port 1. Observed through the C790 HDMI capture, not an emulator. Each input
was sent individually over the existing control WebSocket; held tests refreshed
state every 100 ms and captured a JPEG after about 700 ms, then explicitly
released it. No firmware changes were needed for these tests.

| Control | Observed in Xbox Controller Tool |
| --- | --- |
| A, B, X, Y, Black, White | Corresponding pressure reads 255; others zero |
| Left/right trigger | Corresponding trigger reads 255; other zero |
| Left/right stick X and Y, both directions | Correct axis reads +32767 or -32767 |
| Left/right stick click | Correct thumb indicator highlights |
| All four D-pad directions | Correct direction highlights |
| Start and Back, separately | Correct indicator highlights; no page-change chord |
| Final release | All pressure/axis values zero; no highlighted buttons |
| No refresh after an A report | Neutral at the approximately 700 ms screenshot, consistent with the 500 ms safety timeout |

A and B also opened and backed out of XBMC's Movies navigation. These tests
verify individual full-scale inputs, not intermediate pressure/axis values,
simultaneous chords, long-session reliability, rumble, or gameplay latency.
Short one-shot presses were not consistently visible during dashboard tests;
use refreshed held state for reliable testing rather than immediate REST taps.

## Goal

### Experimental LCD controls

In Xbox USB mode, tap unused space in the top or bottom letterbox bar to cycle:
**hidden -> stats -> stats + controller -> controller -> hidden**.
Startup remains stats-only. Controller/record-button hits never cycle modes,
and taps in the game image outside controls do nothing. With no letterbox,
the outermost 16-pixel top/bottom edges provide the cycle gesture instead.

The controller is drawn over the local picture only, without changing the
HDMI capture, stream or recording. It has D-pad, A/B/X/Y, Black/White, LT/RT,
Start/Back, L3/R3 and two virtual stick regions. Multiple touch contacts can
press controls together (up to six mapped button keys). Stick regions send
independent signed analog axes: an 8-pixel radial dead zone, then linear
magnitude up to full tilt at the 52-pixel rim. Diagonals retain their angle;
they do not force both axes to maximum. Moving outside the region or lifting
releases that stick. Network keyboard stick mappings remain full-deflection.
Missing touch reports release local inputs as a safety
measure; fresh local presses take priority over network keyboard input.

During recording or a start/stop transition, mode cycling is locked so Stop
cannot disappear. A recording started remotely also reveals stats/Stop.
The first digital LCD version was confirmed working by the operator; the
analog update needs hands-on verification. Host tests cover mode order,
recording lock, hitboxes, radial dead zone, monotonic travel, signed wire
encoding and framebuffer bounds. Physical USB controls were tested separately
above.

Use the existing ESP-KVM video path to view an original Xbox remotely, then use
the ESP32-P4 USB device port to present a virtual original Xbox controller. The
web console would gain a phone-friendly gamepad with the original Xbox controls:

- D-pad, Start, and Back
- A, B, X, Y, Black, and White
- two analog sticks and stick clicks
- two analog triggers
- optional rumble feedback

Computer KVM mode and Xbox-controller mode require different USB identities and
report formats. The planned design therefore treats Xbox XID as an explicit USB
mode rather than pretending it is an ordinary keyboard or HID gamepad.

## Hardware used

- Espressif ESP32-P4 Function EV Board
- Geekworm C790, based on the Toshiba TC358743 HDMI-to-CSI-2 bridge
- the board's USB-Serial/JTAG port for flashing and diagnostics
- the board's DEVICE USB port for target input (the existing KVM target port)
- HDMI from the original Xbox to the C790
- Wi-Fi with native Tailscale for remote access

The original Xbox controller ports carry USB power and data but use Microsoft's
proprietary XID device protocol. Connecting the DEVICE port to the console will
also require an original-Xbox-controller-port adapter or a purpose-built cable.
The extra Xbox controller-port conductor is not needed for ordinary controller
input emulation.

## Software actually included

This working tree starts from
[espkvm/espkvm](https://github.com/espkvm/espkvm), which is Apache-2.0 licensed.
Its own inherited p4kvm code and other acknowledgements remain documented in
the repository's [NOTICE](../NOTICE).

The web console and native Tailscale implementation remain the repository's
pinned submodules:

- [espkvm/console](https://github.com/espkvm/console)
- [ZacharyLeahan/microlink](https://github.com/ZacharyLeahan/microlink), forked
  from [espkvm/microlink](https://github.com/espkvm/microlink) with per-data-packet
  receive logging removed; pinned by the parent repository's submodule commit.

Local changes currently configure the Function EV Board/C790 combination,
provide native Tailscale access, prefer Ethernet with Wi-Fi fallback, and pace
large HTTP and WebSocket transfers for the ESP-hosted Wi-Fi transport. These
changes are not an upstream ESP-KVM release.

## Xbox protocol references

The following projects and documents are being consulted to understand the
original Xbox USB/XID protocol:

- [XboxDevWiki: Xbox Input Devices](https://xboxdevwiki.net/Xbox_Input_Devices)
- [Ryzee119/ogx360_t4](https://github.com/Ryzee119/ogx360_t4)
- [Ryzee119/ogx360](https://github.com/Ryzee119/ogx360)
- [Microsoft Xbox Hardware Design Specification 1.02](https://consolemods.org/wiki/images/a/ae/Xbox_Hardware_Design_Specification_1.02.pdf)

No source code from `ogx360`, `ogx360_t4`, or another Xbox-controller project
has been copied into this repository as of this document. They are protocol and
design references only. If implementation code is later adapted, its exact
source files, commit, license, copyright notice, and modifications must be
recorded in `NOTICE` before distribution.

## Implementation boundary

### Initial experimental firmware

Enable `CONFIG_KVM_USB_XBOX=y` under ESP-KVM / Features to replace the USB
keyboard/mouse/storage composite with one original-Xbox XID controller.
It defaults off. The SD card remains available for local recording, but is not
exported as USB storage in this mode. Do not connect the Xbox cable to JTAG.

This independent implementation lives in `components/kvm_hid/usb_xbox.c`.
The wire descriptors, requests, and 20-byte input layout were checked against
[`ogx360`'s XID reference](https://github.com/Ryzee119/ogx360/blob/master/Firmware/src/usbd/usbd_xid.cpp)
and its accompanying header. That project is GPL-3.0; its implementation was
not copied or incorporated. Rumble output is accepted but ignored.

For this first bring-up, the existing keyboard input transport is translated:

| Keyboard input | Xbox control |
| --- | --- |
| Arrow keys | D-pad |
| Enter / Backspace | Start / Back |
| Z / X / C / V | A / B / X / Y |
| B / N | Black / White |
| Q / E | Left / right trigger |
| WASD / IJKL | Left / right stick |
| R / T | Left / right stick click |

Buttons/triggers are full pressure and stick directions full deflection; this
is a bring-up mapping, not a finished gamepad UI. Modifiers and mouse reports
do nothing. Reports expire to neutral after 500 ms without fresh keyboard
state, so held keys require refresh; this prevents stale network input from
holding a control indefinitely. Explicit release and disconnect also clear
inputs. Keep the Xbox on a safe menu for the first D-pad test.

Host-only encoding test (does not prove USB enumeration):

```sh
cc -std=c11 -Wall -Wextra -Werror -I components/kvm_hid/include \
  tests/test_xbox_report.c -o /tmp/test_xbox_report
/tmp/test_xbox_report
```

Full-resolution analog state is available through the raw WebSocket command
below. Keyboard mapping still uses endpoints; a proportional browser gamepad
panel and physical browser Gamepad API support remain future work.

Bounded button tester (Node 22+, existing authenticated/local control access):

```sh
node tools/xbox-button.mjs http://esp.local down
```

Run without arguments for the button names. It sends a 200 ms press and explicit
release, without taking over another operator's control session. It does not
bypass device authentication. Successful sending is not proof the console
acted; verify the picture. The existing REST keyboard tap queues an immediate
release and was too brief to move XBMC reliably in the first test; use this
tester instead. Never use this mapping with ordinary keyboard firmware.

The firmware supplies a TinyUSB vendor-class XID interface with original Xbox
descriptors, control requests, input reports, and ignored rumble output reports.
Future console work is a gamepad panel that sends complete controller state.
USB identity currently requires rebuilding with the explicit Kconfig option;
it is not a runtime setting.

The first milestone is intentionally small: one emulated Controller S in port
1, digital buttons, sticks, and triggers. Rumble, physical browser Gamepad API
input, multiple controllers, and polished touch controls can follow after the
console recognizes and reads the virtual controller reliably.

## Full-resolution controller state

In `KVM_USB_XBOX` builds, authenticated `/ws` accepts `0x08` plus exactly 20
original-Xbox XID input bytes. It participates in the existing first-come control
lease and explicit `0x07` takeover; a viewer cannot inject it. The same touch and
fresh Bluetooth priorities apply. Invalid frames are ignored. No REST endpoint
shape changed. The legacy 21-byte command still addresses player 1.

For four-player S3 routing, send exactly 22 bytes: `[0x08, player, ...XID]`,
where `player` is 1..4 and XID contains the same 20 bytes below. Each slot has
its own queue and 500 ms timeout; refreshing one never extends another.
Players 2..4 require `KVM_XBOX_S3_PLAYER1` and their configured station MACs.
Keyboard, touch and Bluetooth retain their player-1 mapping and priorities.
Release-all, takeover and controller disconnect release all remote slots.
The console readiness indicator continues to describe player 1; inspect each
S3 status and USB completion counters when checking the other slots.

| XID offsets (after the opcode) | Meaning |
| --- | --- |
| 0, 1 | Must be 0, 20 |
| 2 | Bits 0..7: Up, Down, Left, Right, Start, Back, left click, right click |
| 3 | Reserved; must be zero |
| 4..9 | A, B, X, Y, Black, White pressure, each 0..255 |
| 10..11 | Left and right trigger pressure, each 0..255 |
| 12, 14, 16, 18 | Left X/Y and right X/Y, signed little-endian 16-bit |

Keep refreshing held state (100 ms is sufficient); it expires after 500 ms.
Opcode `0x05` releases input and closing the controlling session releases it too.
The main P4 can output locally or use the paired S3 player-1 route without
changing this input format. All 164 test states were verified on the actual
Xbox, including intermediate pressures and circular stick motion; see
[S3 player-1 validation](S3-PLAYER1-VALIDATION.md).


## Per-player connection and activity indicators

The web console and LCD stats view show P1-P4 connection indicators with
per-player details. [Status meanings and WebSocket 0x85 contract](CONTROLLER-STATUS.md)
separate signed discovery, input sent, receiver diagnostics and Xbox USB
completion. A green indicator alone does not prove game response.
