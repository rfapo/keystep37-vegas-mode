# KeyStep 37 Vegas Mode (unofficial)

Idle LED animations for the **Arturia KeyStep 37** over plain USB MIDI — the
"Vegas mode" screensaver Arturia ships on other devices, but not on this one.
No DAW needed, no firmware patching, no device setting is ever changed.

## How it works

The KeyStep 37 lights the LED above each key whenever it **receives** a MIDI
Note On for the matching note on its configured channel. This project just
sends Note On/Off patterns to the keyboard's own USB MIDI port, turning the
key-LED strip into a light show. On exit every note is released and
All Notes Off / All Sound Off are sent, so no LED is ever left stuck.

By default notes are sent on **all 16 MIDI channels**, so it works regardless
of which channel your keyboard is set to. The 37 keys map to notes 48–84
(C3–C6) when no octave shift is active.

## Setup

Requires Python 3.9+ and the keyboard connected via USB.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Usage

```bash
./leds start                     # self-test, then animate now (background)
./leds watch                     # screensaver: animate only when idle (see below)
./leds stop                      # stop cleanly (LEDs turned off)
./leds status                    # running? + last log lines
./leds test                      # pre-flight self-test only
./leds detect                    # find which MIDI channel your keyboard uses
./leds logs                      # tail the log file

./leds start --mode wave --speed 2   # extra args go to the animator
```

### Idle auto-start (screensaver mode)

`./leds watch` turns the animation into a true screensaver: it monitors the
keyboard's MIDI output and only starts animating after `--idle-timeout`
seconds (default: 300 = 5 minutes) with no activity. The instant you touch
anything — a key, knob, strip, or the sequencer starts — the animation stops
and the LEDs clear, usually within ~50 ms. MIDI clock and active-sensing
messages are ignored, so a running clock won't keep it awake forever.

```bash
./leds watch                     # animate after 5 min idle
./leds watch --idle-timeout 60   # animate after 1 min idle
./leds watch --mode wave         # watch with a specific effect
./leds watch --channel 12        # recommended: your keyboard's channel only
```

Robustness features built into watch mode (all were needed in practice):

- **Echo cancellation.** In some states the KeyStep echoes messages received
  on its channel straight back out over USB. The watcher remembers every
  message the animation sends and discards exact matches arriving within 3 s,
  so it never mistakes its own echo for playing. Real keypresses differ (your
  velocity varies) and still stop the animation instantly.
- **Channel learning.** If left on the default `--channel all`, the watcher
  learns your keyboard's channel from the first note you play and animates on
  that channel only — 16× less MIDI traffic. Passing `--channel N` up front is
  even better.
- **Health pings.** While animating, the watcher sends a standard MIDI
  Identity Request every 30 s. If the keyboard stops answering, the watcher
  logs it, stops cleanly and exits with code 2 (see troubleshooting below).

macOS: double-clicking `leds.command` in Finder runs the animation in the
foreground (Ctrl+C or closing the window stops it and turns the LEDs off).

### Animation modes

| Mode     | Effect                                             |
|----------|----------------------------------------------------|
| `demo`   | cycles through all effects (default)               |
| `wave`   | single light with a trail, bouncing back and forth |
| `pulse`  | lights up from the center outwards, then back      |
| `chase`  | three equidistant dots running across the keys     |
| `random` | random twinkling                                   |

### Options

```
--mode demo|wave|pulse|chase|random
--speed N          speed multiplier (2 = twice as fast)
--channel all|1-16 MIDI channel (default: all)
--velocity 1-127   note velocity (default: 100)
--low / --high     note range (default: 48-84)
--duration N       stop after N seconds (direct mode only)
--idle-timeout N   seconds of inactivity before watch mode animates (default: 300)
--port NAME        substring of the MIDI port name (default: KeyStep)
--verbose          verbose console output
```

### Login autostart (macOS)

```bash
./leds autostart-on --channel 12   # install + start now (args go to the watcher)
./leds autostart-off               # remove
```

`autostart-on` writes a launchd agent (`~/Library/LaunchAgents/com.keystep37.vegas.plist`)
that starts the idle watcher at every login, restarts it if it crashes or
detects a wedged keyboard (so a USB replug heals it automatically), and waits
patiently when the keyboard isn't connected yet. On startup the watcher also
clears any LEDs a crashed instance may have left lit.

While the autostart is active, `./leds stop` pauses it until next login (or
`./leds autostart-on` again), and `./leds status` shows which flavor is running.

## Troubleshooting: LEDs stop responding entirely

The MIDI path can wedge: the device (or macOS) silently accepts outgoing
messages but lights nothing and answers nothing. Two causes seen in practice:

1. **macOS sleep/wake** (the common one): after the Mac wakes, CoreMIDI's
   connection to the keyboard comes back dead. **The watcher heals this by
   itself**: on missed health pings it restarts the macOS MIDI server
   (`killall MIDIServer`) and exits, and launchd respawns it with a fresh
   connection ~15s later. Verified working — no human needed.
2. **The keyboard's own MIDI engine wedges** (rare; seen once under heavy
   16-channel traffic). If the wedge persists right after a MIDI-server
   restart, the watcher logs that a **USB replug** is needed and keeps
   retrying (one recovery attempt per 10 min) — the moment you replug,
   everything comes back on its own.

Diagnosis by hand: `./leds test` failing at **health ping** ("no reply in
2s") means the path is wedged right now; `./leds logs` shows which stage the
watcher is at.

## Self-test and logs

`./leds start` runs a pre-flight self-test before launching: dependency check,
MIDI port detection, port open, and a visible double-blink of the whole LED
strip. Everything (startup, signals received, crashes with tracebacks, clean
shutdown) is logged to `logs/keystep_leds.log` (rotated at 512 KB), so if the
animation ever stops you can see exactly why with `./leds logs`.

## Caveats

- **DIN MIDI OUT:** if a synth is connected to the KeyStep's physical MIDI
  output, the notes sent by this script may be forwarded and audibly played
  there. Disconnect it or mind the volume.
- **DAW running:** the script sends notes *to* the keyboard, not to your DAW —
  but avoid running both at once so the LED feedback doesn't fight.
- Button LEDs (Hold, Arp, Chord, Play, Rec…) and the 3-character display do
  **not** respond to Note On. Controlling them would require undocumented
  SysEx — see [ROADMAP.md](ROADMAP.md) for the research and experiment plan.

## Credits

Built on community reverse-engineering of the KeyStep 37:
[rndpatch/keystep37-research](https://github.com/rndpatch/keystep37-research),
[jim-bitbot/keystep37-mod-1-public](https://github.com/jim-bitbot/keystep37-mod-1-public),
[soyersoyer/sysex-controls](https://github.com/soyersoyer/sysex-controls).

## License

MIT — see [LICENSE](LICENSE).
