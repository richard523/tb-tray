# tb-tray

Battery indicator for the **Turtle Beach Stealth 700 Gen 3** in the Linux
system tray. Companion to
[tb-heal](https://github.com/richard523/tb-heal): it polls `tb-heal --json`
on a timer (slow while linked, fast whenever the link is down) and turns
the answer into a tray icon, a status menu, and self-heals the known
dongle failure modes.

![icon states](docs/icon-states.png)

## The icon

The battery percent is drawn **into** the icon itself - no icon theme
needed, the SVGs are generated on the fly into `~/.cache/tb-tray/` and
reused after that.

| Color | Meaning |
|---|---|
| green circle, e.g. `90` | linked, battery fine |
| amber circle, e.g. `90` | charging |
| red circle, e.g. `15` | linked and <=20% - also fires one desktop toast |
| gray circle with dash | not linked / transmitter missing / tooling problem |

Two deliberate choices:

- Gray, not a number, when unlinked: the dongle still returns the
  last-known battery when the headset is off, and a stale number must
  never read as live.
- The low-battery toast fires **once** when the battery crosses 20%,
  rearmed only at >=25% or on charge - a battery hovering at 20% cannot
  spam notifications.

Where the shell supports tray labels, `90%` is set as a text label next
to the icon as well. The full status line is always in the tooltip and
the first menu entry, e.g.
`My Headset: linked, battery 90% (charging) [13:41]`.

## Menu

| Item | Effect |
|---|---|
| status line | live status (state, battery, last update time) |
| Refresh now | poll immediately |
| Copy status | `wl-copy` the status line |
| Run tb-heal | one-shot tb-heal, report shown as a notification |
| Kick audio | close and reopen the dongle's audio pipe - the fix when the headset goes silent while everything streams fine |
| Reset transmitter | USB-reset a hung dongle (re-enumerates it) - the manual form of the automatic escalation |
| Quit | exit (autostart brings it back next login) |

## GNOME

Vanilla GNOME Shell **ships no system tray** - without a tray host,
tb-tray (and any AppIndicator) simply will not appear. On GNOME you
need the **AppIndicator and KStatusNotifierItem Support** extension:

- Arch: `pacman -S gnome-shell-extension-appindicator`, then enable it
  in Extensions or `gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com`
- Fedora: `dnf install gnome-shell-extension-appindicator`
- Debian/Ubuntu: `apt install gnome-shell-extension-appindicator`

tb-tray speaks StatusNotifierItem over D-Bus like every other
AppIndicator, so it also works unmodified on KDE Plasma, MATE,
Cinnamon, XFCE and Budgie, and it is happy on Wayland sessions. It
pairs fine with dash-to-panel - the icon lands in the panel like any
other tray item.

## Requirements

- [tb-heal](https://github.com/richard523/tb-heal) on `PATH`
  (`~/.local/bin/tb-heal`) - it does the actual USB work
- `libayatana-appindicator`, `python-gobject`
- `wl-clipboard` (Copy status), `libnotify` (toasts)
- a tray host - see the GNOME section above

## Install

```sh
./install.sh            # ~/.local/bin/tb-tray + autostart entry
~/.local/bin/tb-tray &  # start now without relogging
```

The autostart entry (`~/.config/autostart/tb-tray.desktop`) starts it
at every login. `./uninstall.sh` removes both the binary and the
autostart entry.

## Usage

| Option | Meaning |
|---|---|
| `--interval S` | poll interval while linked, default 120 s (min 10); drops to 10 s automatically whenever the link is down |
| `--heal` | also re-run tb-heal's self-heal each poll (default: report only - a healing daemon would fight deliberate output switching) |
| `--version` | print version |

Polling is report-only by default and single-instance guarded; a second
launch prints a note and exits.

## How it reads the battery

Each poll runs `tb-heal --json --no-heal` (~0.4 s, the Airoha RACE
exchange against the transmitter - read-only) in a worker thread, so
the tray never blocks. A poll that comes back with a transient error
(USB claim lost to a concurrent query - tb-heal serializes its own
exchanges on a lock, so this is rare) is retried once before the error
reaches the icon.

The 120 s default (while linked) is deliberate. Every poll briefly
detaches the dongle's HID driver - a kernel usbfs requirement: control
transfers need an interface claim, and the claim needs the driver off
(verified EBUSY otherwise, even for EP0). During that ~0.4 s window the
headset's physical volume/mic controls are blind. Slow cadence plus
tb-heal's trimmed exchange keeps the blind window at ~0.3% duty, so
rolling the volume wheel during an update is essentially never hit.
If you also run tb-heal manually or accept a longer blind window,
`--interval 300` is a reasonable belt-and-braces setting.

The cadence is adaptive (1.0.5): whenever the poll answers anything but
`LINKED` - unlinked, wedged, dongle missing - the next poll is only
10 s away. The wheel-blind window cannot matter in those states (the
headset is not on the radio), and it is what makes walking back into
range heal in seconds instead of at the next 120 s tick.

## Self-healing audio

The dongle occasionally stops forwarding audio to the headset while
everything PC-side is provably fine - sink streaming, unmuted, radio
linked (a firmware quirk around stream transitions). tb-tray heals
both failure modes seen in the wild:

- when a poll sees the headset link again (`UNLINKED -> LINKED`), the
  dongle's audio card is automatically flipped to another profile and
  back (~2 s) - fully closing and reopening its USB audio interface.
  With the adaptive cadence this fires within ~10 s of the headset
  coming back into range, so the walk-away-and-return case recovers
  without a two-minute dead window
- when a wedged transmitter answers again (`WEDGED -> LINKED`), the
  audio pipe is reopened when the TB sink is default/selected or has a
  live stream. An idle selected sink is included: on 2026-12-31 the next
  call stream did not reopen it. An idle sink with another output selected
  is left alone; the cooldown and own-reset guards still apply
- when the dongle stops answering status queries at all (`WEDGED` -
  a hung control interface, seen around link transitions; no PC-side
  heal or profile flip can reach it), the tray issues a USB reset via
  `tb-heal --reset-dongle` after 3 consecutive wedged polls (max once
  per 5 min). The kernel re-enumerates the dongle, PipeWire rebuilds
  its sink, the headset relinks, and the relink kick above reopens
  the pipe
- **Kick audio** in the menu does the profile flip on demand - one
  click instead of the old Analog/Digital profile-flipping dance, for
  any silent-while-streaming state
- **Reset transmitter** in the menu does the USB reset on demand

The kick is a full card-profile flip (`pactl set-card-profile` away
and back) - the same remedy as manually switching Analog/Digital in
GNOME, which is what always revived a wedged dongle. (1.0.3 used a
lighter suspend-toggle; a day of live wedges showed it was sometimes
not enough.)

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The transition tests stub GI, threads, notifications, and audio/hardware
calls; they do not access the headset.

## License

MIT - see [LICENSE](LICENSE).
