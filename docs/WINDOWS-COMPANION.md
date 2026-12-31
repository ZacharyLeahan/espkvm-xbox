<!-- SPDX-License-Identifier: Apache-2.0 -->
# Windows companion for the original Xbox

Run from the repository root in PowerShell with Python 3.10+ on PATH.
Connect each paired S3 to one Xbox controller port and connect HDMI to the
Cam Link. Keep the P4 off and close S3 manual control pages. The laptop
needs to receive LAN broadcasts on UDP 3335 and reach the receivers over
UDP 3334 and TCP 80. Use a trusted private LAN. Only one sender can own
the route. Neither Xbox networking nor a laptop-side ESP is required.

## Kodi Omega agent handoff

> For physical original Xbox testing, use the Windows companion in
> C:\Users\zach\Developer\ZacharyLeahan\espkvm-xbox. Read
> docs/WINDOWS-COMPANION.md there. Keep Kodi's existing build and deploy
> workflow. Use xbox.cmd status for discovery and xbox.cmd screenshot
> for fresh Cam Link evidence. Inspect the screen before sending input.
> Use short xbox.cmd press or stick commands and check the resulting frame.
> Keep the P4 off. Skip KVM URLs, /stream warmup and WebSocket controls
> for this rig. If blocked, report discovery, USB and video separately.
> Keep private pairing files in place.

From a Kodi PowerShell session, use absolute paths. Each command below
is independent. The last command moves the selection on a Kodi menu.

```powershell
$xbox = 'C:\Users\zach\Developer\ZacharyLeahan\espkvm-xbox\xbox.cmd'
& $xbox status
& $xbox screenshot
& $xbox press p1 down 110
```

Hardware check on 2026-12-31: four individually addressed D-pad actions
moved Kodi from Play to Watch, Listen, Watch and Play. Four simultaneous
right-stick directions were observed on distinct receivers followed by
neutral. A 1280x720 60 fps Cam Link clip captured navigation while the
sender ran. Kodi accepts multiple pads, so menu movement alone cannot
establish physical socket order.

## Local setup

Use the existing ignored .env.s3-route or set XBOX_PAIRING to the path
of an existing private S3 defaults file containing CONFIG_KVM_XBOX_S3_KEY.
Alternatively place that absolute path on one line in
ignore/companion/pairing-path.txt. The environment override takes priority,
then .env.s3-route, then the pointer file. Keep secrets and overlays private.
The four identities come from [the handoff](CONTROLLER-HANDOFF.md).
Conflicting JSON assignments are rejected.

Capture uses FFmpeg with DirectShow and libx264. Install with
`python -m pip install imageio-ffmpeg` if ffmpeg.exe is not on PATH.
XBOX_FFMPEG overrides the executable path and XBOX_CAMERA overrides
the exact DirectShow video name (default Cam Link 4K). Close competing
capture applications first. Screenshots and silent MP4 clips work
independently of pairing and default to ignore/companion/.

## Commands

```powershell
.\xbox.cmd status
.\xbox.cmd screenshot
.\xbox.cmd record 10
.\xbox.cmd press p1 down
.\xbox.cmd hold p2 a 500
.\xbox.cmd stick p3 right -0.5 1 200
.\xbox.cmd send p1:a p2:b p3:x p4:y --ms 150
.\xbox.cmd press all "leftstick=0,0.6+rt=0.25"
.\xbox.cmd check
```

Status sends no controls. Check actively moves all four right sticks for
900 ms, up/down/left/right respectively. Run it on a harmless screen.
Press and stick default to 150 ms. Holds are limited to 60 seconds.
Combine buttons with +. Digital controls are up/down/left/right, start,
back, ls and rs (clicks). Pressure controls a/b/x/y/black/white/lt/rt
accept 0..1 and default to full. Stick axes are -1..1, positive right/up.

Each command waits for signed discovery, checks USB and idle status,
then sends full XID state every 20 ms and three neutral packets on exit.
The receiver releases stale input after 500 ms. Allow for discovery and
lease expiry between commands. A missing or busy target blocks the group.
The firmware calls accepted packets "P4 reports" even for Windows.
Counts show transport activity. Only check samples held labels during
the action. Verify game behavior separately with the Cam Link.

## Unlabelled adapters

Run `.\xbox.cmd calibrate` with all four configured. Follow the prompts
to power-cycle each of the first three adapters separately in the same
socket. The tool compares signed boot identifiers after each reconnect.
It infers the fourth by elimination and offers to save the permutation to
ignore/companion/order.txt. Repeat after moving adapters. USB telemetry
alone cannot identify physical sockets. The local order never rewrites
firmware or the P4 pairing profile. Override it with XBOX_ORDER or
`.\xbox.cmd --order 2134 status` (example with the first two swapped).

Run `python tools/companion/test_xbox.py` for offline tests.
