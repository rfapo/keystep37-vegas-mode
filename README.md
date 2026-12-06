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
./leds start                     # self-test, then start in the background
./leds stop                      # stop cleanly (LEDs turned off)
./leds status                    # running? + last log lines
./leds test                      # pre-flight self-test only
./leds detect                    # find which MIDI channel your keyboard uses
./leds logs                      # tail the log file

./leds start --mode wave --speed 2   # extra args go to the animator
```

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
--duration N       stop after N seconds
--port NAME        substring of the MIDI port name (default: KeyStep)
--verbose          verbose console output
```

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
