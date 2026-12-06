# Roadmap

## 1. Button LEDs via SysEx (research done, experiment pending)

**Goal:** extend the idle animation to the panel button LEDs (Hold, Arp, Chord,
Scale, Rec, Play, Stop, Tap, Shift, Oct ±), which do **not** respond to Note On.

**Status:** per current public knowledge there is **no confirmed SysEx command**
for the KeyStep 37's button LEDs or display — but there is strong evidence a
firmware SysEx LED path exists, and one credible untested lead.

### What the community has established

Sources: [rndpatch/keystep37-research](https://github.com/rndpatch/keystep37-research),
[jim-bitbot/keystep37-mod-1-public](https://github.com/jim-bitbot/keystep37-mod-1-public)
(both reverse-engineer stock firmware 1.1.6.579),
[soyersoyer/sysex-controls](https://github.com/soyersoyer/sysex-controls).

- SysEx header is fixed: `F0 00 20 6B 7F 42 ...` (Arturia = `00 20 6B`).
- GET global param (verified live, read-only, safe):
  `F0 00 20 6B 7F 42 01 00 41 <paramId> F7` → reply `... 02 00 41 <id> <value> F7`.
- SET global param: verb `02` (`... 02 00 41 <id> <value> F7`) — **persistent**,
  changes real device settings.
- All 102 global parameters were enumerated: **no Vegas mode exists on the
  KeyStep 37** (it does on KeyStep Pro, MiniLab 3, KeyLab, DrumBrute).
- Arturia's factory test tooling includes SysEx-triggered **"All LEDs" / "LEDs"**
  tests — proof the firmware has a SysEx LED path — but the byte sequences were
  never captured or published.
- The one published factory preCommand (CHORD test) is `02 00 10 69 01`,
  using container `0x10` — the **same container Arturia uses for LED writes on
  sibling devices** (MiniLab mkII pads: `F0 00 20 6B 7F 42 02 00 10 <pad> <color> F7`;
  BeatStep and KeyLab mkII button lights live there too).
- Factory "Test-20" diagnostic mode (arm: `F0 00 20 6B 7F 42 02 7D 7D 09 7F F7`
  then `F0 00 20 6B 7F 42 02 00 70 00 7F F7`; disarm: same with `00`) makes every
  panel control emit raw CC telemetry. The control IDs mapped there:
  Oct− = 16, Oct+ = 17, Seq/Arp switch = 18, Mode knob = 21, Hold = 85,
  Shift = 86, Rec = 87, Stop = 89, Play = 90, Rate = 102, Tap = 103, Div = 104,
  Chord = 105, Chord knobs = 98–101. (Input telemetry, not LED control — but the
  IDs are the best candidates for container-`0x10` writes.)

### The experiment (when we decide to run it)

Candidate: `F0 00 20 6B 7F 42 02 00 10 <control-id> <value> F7` with the
Test-20 control IDs above (e.g. Chord = `0x69` = 105).

Safety protocol, in order:

1. **Backup first:** dump all 102 global params via GET reads (read-only) to a
   file, as a full restore baseline.
2. Send container-`0x10` writes **one at a time**, observing the device between
   each; these appeared volatile on sibling devices (power-cycle clears them).
3. Anything weird → power-cycle. Worst case → factory reset: hold **Oct− + Oct+**
   while powering on until the display shows `rSt`.

**NEVER send:**

- the bootloader product key `F0 5A 57 6E 28 3C 4E 51 F7` — reboots the device
  into bootloader mode (USB PID `1c75:0291`) expecting a firmware stream and can
  leave it stuck until a reflash;
- verb `05`/`06` (preset recall/store) — writes flash on sibling devices;
- guessed opcode-`0x00` frames.

## 2. Display text (out of scope for now)

The 3-character display is only writable by patching the firmware itself
(rndpatch's "GEN mode" does it). No SysEx path is publicly known. Not planned
unless new research surfaces.

## 3. Quality-of-life ideas

- ~~**Idle auto-start**~~ — **done**: `./leds watch` animates only after
  `--idle-timeout` seconds of inactivity and stops the instant any key, knob,
  strip or sequencer activity arrives (MIDI clock / active-sensing ignored).
- ~~**Login autostart (macOS)**~~ — **done**: `./leds autostart-on` installs a
  launchd agent that runs the watcher at login, restarts it after crashes or a
  wedged-keyboard exit, and waits for the device to appear. A Linux systemd
  unit would be the equivalent contribution for Linux users.
- More animations (bouncing balls, binary clock, audio-reactive VU meter).
