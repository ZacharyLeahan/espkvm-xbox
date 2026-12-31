# AGENTS.md

Guidance for AI coding agents (and new contributors) working in this repo. Keep
it accurate; update it when the build, layout, or conventions change.

## Xbox analog sticks are supported

For UI resizing, scrolling, aiming or movement, try a stick tilt before
editing settings or declaring an input impossible. From this repo (Node 22+),
`node tools/xbox-button.mjs http://espkvm.local rs-up 150` sends a full P1
right-stick tilt and releases it. Use the actual KVM origin. For partial
tilts or diagonals use `sticks` in the scenario runner. See the
[analog stick quick start](docs/AGENT-XBOX-TESTING.md#analog-stick-input)
for both sticks, clicks, dry run and hardware evidence. Verify the target UI.

## What this is

ESP-KVM is an IP-KVM firmware for the **ESP32-P4** with a **TC358743** HDMI-to-CSI
capture board: it captures the target's HDMI, presents itself over USB as a
keyboard, mouse and disk (an image read-only, the whole card read-write), and
serves the whole thing to a browser over HTTPS. It is a heavily-rewritten fork of jrowny/p4kvm; only the TC358743
driver and the CSI-bridge programming are inherited. ESP-IDF 6.1.

## Setup, build, flash

```sh
. tools/env.sh                    # ESP-IDF 6.1 env for esp32p4 (installs via tools/install-idf.sh)
idf.py build
idf.py -p /dev/ttyACM0 flash monitor
idf.py menuconfig                 # settings live under the "ESP-KVM" menu
```

- The board is on **/dev/ttyACM0** (USB-Serial-JTAG). It is an ESP32-P4 rev
  **v1.3** (pre-3.0 - matters for H.264, see below).
- `sdkconfig` is gitignored; defaults come from `sdkconfig.defaults` + Kconfig.
- Board pins are Kconfig options (menuconfig -> ESP-KVM -> Board pins / Network /
  Video capture) with Waveshare ESP32-P4-ETH defaults. See `docs/PORTING.md`.

## Web console

The console is Vue 3 + Vite and lives in a **git submodule** at `web/`
([Xbox console fork](https://github.com/ZacharyLeahan/espkvm-console-xbox),
from [espkvm/console](https://github.com/espkvm/console)). Clone with `--recursive`
(or `git submodule update --init`), or `web/` is empty. It builds to a single
gzipped file that the firmware embeds. **After changing anything under `web/`,
rebuild it and then rebuild the firmware** so the new bundle is embedded:

```sh
cd web
npm run typecheck
npm run build        # writes ../components/kvm_web/assets/index.html.gz
npm run dev          # local dev against a real device
npm run dev:mock     # local dev with a mock backend (no device)
```

Because `web/` is a submodule, a console change is two commits: commit and push
in the `console` repo, then in this repo `git add web` (bump the pinned commit)
and commit. The pin is what the firmware builds against.

## Layout

```
components/
  tc358743/       HDMI bridge driver (inherited; hard-won register sequence)
  video_pipeline/ CSI capture + MJPEG/H.264 encoders behind one frame store
  kvm_hid/        composite USB HID (kbd/abs+rel mouse/consumer) + MSC
  kvm_storage/    microSD mount, bus speed, virtual media (images served read-only)
  kvm_config/     NVS settings, capability registry, thermal guard
  kvm_audio/      shared timestamped HDMI I2S capture, independent browser/SD queues
  kvm_record/     recording/screenshots to the card, dashcam ring and segments,
                  timelapse, H.264/AAC .ts muxer, MP4 remux with chapters, keystroke .srt
  kvm_web/        HTTPS server, REST + WebSocket, auth, self-signed TLS, OTA
  kvm_net/        Ethernet + mDNS + WireGuard (kvm_wg) + native Tailscale (kvm_ts)
  kvm_board/      pin map (thin: names the Kconfig CONFIG_ values)
  esp_tinyusb/    VENDORED fork of esp_tinyusb (see gotchas)
third_party/microlink/  git submodule (espkvm/microlink, branch idf6): native
                  Tailscale client; bundles the wireguard_lwip stack that BOTH
                  kvm_ts and kvm_wg use (see gotchas)
web/              Vue 3 console (git submodule: ZacharyLeahan/espkvm-console-xbox)
main/             app_main and start-up order
docs/             HARDWARE-NOTES.md (measured facts), PORTING.md
```

## Conventions

- `main` is the maintained Xbox branch in `ZacharyLeahan/espkvm-xbox`.
  Keep `upstream` pointing at `espkvm/espkvm`; use focused feature branches for
  review. `xbox-experiments` is retained as historical work.
- For this Xbox fork, track upstream consideration in `docs/UPSTREAM-REVIEW.md`.
  Record source commit URLs, explicit decisions, adaptation scope, and tests.
  Adapted commits carry an `Adapted-from:` source URL; add our implementation
  commit link to the ledger in a follow-up commit. Do not treat pending triage
  as approval to integrate, flash, or push. A behind count is not an update goal.

- **Comments say why, not what**, and match the density of the code around them.
  This codebase leans on prose to record hard-won reasoning; keep that.
- **No hard-to-type Unicode in source** (no em dashes, smart quotes, etc.). In
  HTML use entities (`&mdash;`, `&rarr;`). Plain hyphens in C/TS comments.
- New files carry the Apache-2.0 SPDX header used across the tree.
- **Don't rip out unfinished features - mark them disabled with a reason.** The
  capability registry (`kvm_config`) reports every feature as compiled (Kconfig)
  + available (probe) + enabled (setting); the UI shows a disabled control with
  the device's own reason rather than a control that fails. `net_static` and the
  disabled SD upload/delete are the examples to follow.
- **A REST change lands in two repos.** The agent-facing skill that documents
  this API lives in [espkvm/skills](https://github.com/espkvm/skills)
  (`plugins/espkvm/skills/operate/SKILL.md`), and the MCP server in
  [espkvm/mcp](https://github.com/espkvm/mcp). Change an endpoint's shape, its
  auth, or one of its error codes and update them too - a document that drifts
  from the API is worse than none. Xbox API documentation is published in
  [our skills fork](https://github.com/ZacharyLeahan/espkvm-skills-xbox/tree/xbox-audio).
  If a companion repository is inaccessible, record the gap explicitly.
- Keep commits small and messages short and imperative, matching the log.
- Versions come from git tags (`v.0.X.Y`); a tag triggers the CI release. Record
  user-facing changes in `CHANGELOG.md` under `[Unreleased]`.

## Hard-won gotchas (don't relearn these)

- **esp_tinyusb is vendored** at `components/esp_tinyusb`, not pulled from the
  registry. It is a fork with its storage-backed MSC removed so ESP-KVM can
  supply its own `tud_msc_*_cb` serving a file; `CFG_TUD_MSC` is forced on in
  its `tusb_config.h` by default (`TINYUSB_KVM_MSC_CLASS`). The standalone
  `s3-dongle/` reuses this wrapper through a thin component shim and disables
  that class because it has no storage callbacks. Do not re-add the managed `espressif/esp_tinyusb`
  dependency, and do not expect its MSC storage APIs to exist.
- **One WireGuard stack for both VPNs.** esp_wireguard is gone; both the classic
  WireGuard client (`kvm_net/kvm_wg.c`) and native Tailscale (`kvm_net/kvm_ts.c`)
  run on the `wireguard_lwip` stack bundled in the microlink submodule - two
  separate WireGuard-lwIP stacks would clash on ~61 shared symbols and fail to
  link. kvm_wg uses its classic mode (own UDP socket, direct output to the peer);
  kvm_ts uses microlink's magicsock mode (DERP/DISCO). Consequences to keep in
  mind: (1) `wireguardif_disable_socket_bind()` is a GLOBAL toggle microlink flips
  for magicsock, so only ONE backend may be active at a time - `main.c` enforces
  it (enabling one clears the other), and switching TS->WG at runtime may need a
  reboot; (2) the raw lwIP `netif_add` still aliases esp_netif's handle in
  `netif->state`, so `CONFIG_ESP_NETIF_BRIDGE_EN=y` stays (flips
  `LWIP_ESP_NETIF_DATA` on); (3) microlink calls raw lwIP from its own tasks, so
  `CONFIG_LWIP_TCPIP_CORE_LOCKING=y` is required and those calls take the core
  lock (`ml_lwip_lock.h`; kvm_wg wraps its calls in `LOCK_TCPIP_CORE`). Both
  tunnels are brought up on their own worker tasks, never under a mutex held
  across the blocking connect.
- **microlink is a submodule fork on branch `idf6`** (`third_party/microlink`,
  discovered via `EXTRA_COMPONENT_DIRS` in the top CMakeLists). Edits to microlink
  go THERE, not `~/projects/microlink`. It was ported to IDF 6 / mbedTLS 4 (RNG is
  PSA; chachapoly and ssl_conf_rng are gone; `nonstring` for GCC 15) and needs
  `CONFIG_MBEDTLS_{CHACHA20,POLY1305,CHACHAPOLY}_C=y` (no WiFi supplicant on the P4
  to pull them in). A P4 rev <3.0 needs `CONFIG_ESP32P4_SELECTS_REV_LESS_V3=y` +
  `REV_MIN_100` + `CPU 360 MHz` or it will not boot.
- **mbedTLS 4 / PSA crypto.** IDF 6 dropped the legacy pk / ctr_drbg API. Keys
  come from `psa_generate_key` + `mbedtls_pk_copy_from_psa`; the X.509 writer
  takes no RNG callback. PBKDF2 and HMAC are hand-rolled over PSA (not public in
  mbedTLS 4).
- **microSD needs the slot's IO LDO.** On the P4-ETH and the Function EV the
  slot's pins are powered by LDO_VO4 (`CONFIG_KVM_SD_IO_LDO_CHAN`). With it on
  the bus runs at 40 MHz and writes work, even on rev 1.3; without it reads fail
  above 4 MHz and rev 1.3 cannot write. The clock is found per card: a ladder
  40/20/10/4/2 MHz at mount, a step down on any failed transfer, probes back up
  when idle. `kvm_storage_writable()` is true on rev 3.x or with the LDO set.
  Mount uses a retry loop; it never blocks start-up.
- **H.264 needs HTTPS in the browser** (WebCodecs is a secure-context API) and,
  on this chip revision, an ISP colour-convert detour the encoder forces
  (rev < 3.0). It is a bandwidth win, not a frame-rate win.
- **OTA can roll back.** A network-flashed image occasionally comes up without
  the web server and the next reset reverts to the previous slot; USB-flashing
  the same image is reliable. Watch for it with a serial monitor attached.
- Don't ever reformat a card that won't mount - it may be the operator's.

## Verifying a change

- `idf.py build` clean, no new warnings; boot log has no `E (` from init.
- Test on real hardware where it matters (video, HID, TLS, virtual media). The
  device is attached to this machine; `curl -k https://espkvm.local/` reaches it.
- For the console, `npm run typecheck` and a look in a browser.

## Fixed Xbox player wiring

- Standing operator rule: main ESP **DEVICE USB always connects to physical
  Xbox P1**, never P2-P4. Assume P1 whenever connected; do not ask the operator
  to rediscover the socket. Four S3 receivers retain the saved, physically verified P1-P4 assignments.
- For mixed routing enable `CONFIG_KVM_USB_XBOX`, `CONFIG_KVM_XBOX_S3_PLAYER1`
  and `CONFIG_KVM_XBOX_DIRECT_PLAYER1`: configured DEVICE USB takes P1; when
  disconnected, its original paired S3 takes P1 automatically. Keep all four
  physically verified S3 identities configured. Never change assignments merely
  to accommodate the direct cable. Historical inventory labels are not physical
  socket discovery; the 2026-11-09 cable-swap check established current P1 as
  d4:05:92:44:aa:94 and P2 as ac:27:6e:b0:ce:a4. The standby P1 S3 receives neutral reports. Without the
  direct-P1 option, S3 mode retains all-S3 behavior. Direct-only mode drives P1.
- Keep the LCD default compact: all four player status tiles and ESP LAN IPs
  remain visible, with controller IPs/counters/input details behind a tile tap.
  Unseen/stale telemetry is not proof of an empty physical port.
- The wiring rule supplies the P1 assignment; USB telemetry supplies live
  connection/transfer state. Neither implies that a game handled the input.
- For other repositories and test-loop details, keep
  [the shared entrypoint](docs/AGENT-XBOX-TESTING.md) authoritative. Activate
  `/stream` before reviewing MJPEG stills: idle snapshots can be old even when
  raw capture counters advance. Do not diagnose a freeze from those stills.

## Xbox scenario and diagnostic tools

For Windows without the P4, see [Cam Link and direct S3 input](docs/WINDOWS-COMPANION.md).
Run `.\xbox.cmd status` for read-only discovery. The companion can use a
local socket order after adapters move. Keep the P4 pairing profile intact.

For agents developing games in this or another repository, start with
[docs/AGENT-XBOX-TESTING.md](docs/AGENT-XBOX-TESTING.md). Use the existing scenario
runner for reviewed repeatable inputs/evidence, and the standalone diagnostic
XBE for XKD1 progress/input assertions. Generic game evidence remains
INCONCLUSIVE; PASS_DIAGNOSTIC covers only the dedicated diagnostic title.
The new runner/visual title are host-tested and build-tested, not yet validated
on the physical Xbox. No physical power recovery or commissioned XBDM/serial
workflow is provided by these tools. The reusable cross-repository skill lives
in [agent-skills/xbox-hardware-testing/SKILL.md](agent-skills/xbox-hardware-testing/SKILL.md).
