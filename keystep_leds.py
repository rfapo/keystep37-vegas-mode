#!/usr/bin/env python3
"""Idle LED animations for the Arturia KeyStep 37.

The KeyStep 37 lights the LED above each key whenever it RECEIVES a
Note On for the matching note on its configured MIDI channel. This
script sends notes in a loop to the keyboard's USB MIDI port, turning
the key-LED strip into an animated light show — no DAW required, and
no device setting is ever changed.

Usage:
    python keystep_leds.py --selftest        # pre-flight checks + test blink
    python keystep_leds.py                   # default mode (demo), Ctrl+C stops
    python keystep_leds.py --mode wave --speed 2
    python keystep_leds.py --detect-channel  # find the keyboard's MIDI channel

Prefer the `./leds` wrapper (start/stop/status/test/logs) for daily use.

Warning: if a synth is connected to the KeyStep's DIN MIDI OUT, the
notes sent by this script may be forwarded and audibly played there.
"""

import argparse
import logging
import logging.handlers
import os
import random
import signal
import sys
import time
import traceback

import mido

# Default range of the 37 keys with no octave shift: C3 (48) to C6 (84)
LOW_DEFAULT = 48
HIGH_DEFAULT = 84

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
LOG_FILE = os.path.join(LOG_DIR, "keystep_leds.log")


def setup_logging(verbose=False):
    os.makedirs(LOG_DIR, exist_ok=True)
    logger = logging.getLogger("keystep_leds")
    logger.setLevel(logging.DEBUG)
    fh = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=512_000, backupCount=3)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    fh.setLevel(logging.DEBUG)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter("%(message)s"))
    sh.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def parse_channels(value):
    """'all' -> every channel; '1'..'16' -> that channel (0-based internally)."""
    if str(value).lower() == "all":
        return list(range(16))
    n = int(value)
    if not 1 <= n <= 16:
        raise argparse.ArgumentTypeError("channel must be 1-16 or 'all'")
    return [n - 1]


def find_port(name_hint, log):
    ports = [p for p in mido.get_output_names() if name_hint.lower() in p.lower()]
    if not ports:
        log.error("No MIDI output port matching '%s'. Available: %s",
                  name_hint, mido.get_output_names() or "none")
        sys.exit(1)
    return ports[0]


class LedAnimator:
    def __init__(self, out, low, high, channels, velocity):
        self.out = out
        self.notes = list(range(low, high + 1))
        self.channels = channels
        self.velocity = velocity
        self.lit = set()

    def on(self, note):
        if note in self.lit:
            return
        for ch in self.channels:
            self.out.send(mido.Message("note_on", note=note,
                                       velocity=self.velocity, channel=ch))
        self.lit.add(note)

    def off(self, note):
        if note not in self.lit:
            return
        for ch in self.channels:
            self.out.send(mido.Message("note_off", note=note, channel=ch))
        self.lit.discard(note)

    def all_off(self):
        for note in list(self.lit):
            self.off(note)
        # belt and braces: All Notes Off + All Sound Off on every channel used
        for ch in self.channels:
            self.out.send(mido.Message("control_change", control=123, value=0, channel=ch))
            self.out.send(mido.Message("control_change", control=120, value=0, channel=ch))

    # ----- animations -----

    def wave(self, dt):
        """Single light with a trail, bouncing back and forth (Knight Rider style)."""
        trail = 4
        path = self.notes + self.notes[-2:0:-1]
        history = []
        for note in path:
            self.on(note)
            history.append(note)
            if len(history) > trail:
                self.off(history.pop(0))
            time.sleep(dt)

    def chase(self, dt):
        """Three equidistant dots running across the keyboard."""
        n = len(self.notes)
        spacing = n // 3
        for i in range(n):
            current = {self.notes[(i + k * spacing) % n] for k in range(3)}
            for note in list(self.lit - current):
                self.off(note)
            for note in current:
                self.on(note)
            time.sleep(dt)

    def sparkle(self, dt):
        """Random twinkling."""
        for _ in range(len(self.notes)):
            note = random.choice(self.notes)
            if note in self.lit:
                self.off(note)
            else:
                self.on(note)
            # keep at most ~8 lit at once
            while len(self.lit) > 8:
                self.off(random.choice(list(self.lit)))
            time.sleep(dt)

    def pulse(self, dt):
        """Light up from the center outwards, then fade back in."""
        n = len(self.notes)
        mid = n // 2
        for r in range(mid + 1):
            self.on(self.notes[max(0, mid - r)])
            self.on(self.notes[min(n - 1, mid + r)])
            time.sleep(dt)
        time.sleep(dt * 4)
        for r in range(mid, -1, -1):
            self.off(self.notes[max(0, mid - r)])
            self.off(self.notes[min(n - 1, mid + r)])
            time.sleep(dt)

    def demo(self, dt):
        """Cycle through every effect."""
        for fn in (self.wave, self.pulse, self.chase, self.sparkle):
            fn(dt)
            self.all_off()


MODES = {
    "wave": "wave",
    "chase": "chase",
    "random": "sparkle",
    "pulse": "pulse",
    "demo": "demo",
}


def selftest(args, log):
    """Pre-flight checks. Returns 0 on success, 1 on failure."""
    log.info("== KeyStep 37 LED self-test ==")

    # 1. dependencies
    try:
        from importlib.metadata import version
        import rtmidi  # noqa: F401
        log.info("PASS deps: python %s, mido %s, python-rtmidi %s",
                 sys.version.split()[0], version("mido"), version("python-rtmidi"))
    except Exception as exc:
        log.error("FAIL deps: %s", exc)
        return 1

    # 2. output port
    outs = mido.get_output_names()
    match = [p for p in outs if args.port.lower() in p.lower()]
    if match:
        log.info("PASS output port: %s", match[0])
    else:
        log.error("FAIL output port: nothing matching '%s'. Available: %s",
                  args.port, outs or "none")
        log.error("Is the keyboard connected via USB and powered on?")
        return 1

    # 3. input port (only needed for --detect-channel; warn, don't fail)
    ins = [p for p in mido.get_input_names() if args.port.lower() in p.lower()]
    if ins:
        log.info("PASS input port: %s", ins[0])
    else:
        log.warning("WARN input port not found (channel detection unavailable)")

    # 4. open the port and send a visible test blink
    try:
        channels = args.channel
        with mido.open_output(match[0]) as out:
            anim = LedAnimator(out, args.low, args.high, channels, args.velocity)
            for _ in range(2):
                for note in anim.notes:
                    anim.on(note)
                time.sleep(0.25)
                anim.all_off()
                time.sleep(0.2)
        log.info("PASS port open + test blink sent (the key LEDs should have flashed twice)")
    except Exception:
        log.error("FAIL sending MIDI:\n%s", traceback.format_exc())
        return 1

    log.info("Self-test OK.")
    return 0


def detect_channel(args, log):
    """Listen for a keypress on the keyboard and report its transmit channel."""
    ins = [p for p in mido.get_input_names() if args.port.lower() in p.lower()]
    if not ins:
        log.error("No MIDI input port matching '%s'.", args.port)
        return 1
    log.info("Listening on '%s' for 30s — press any key on the keyboard now...", ins[0])
    seen = set()
    end = time.time() + 30
    with mido.open_input(ins[0]) as inp:
        while time.time() < end:
            for msg in inp.iter_pending():
                if msg.type == "note_on" and (msg.channel + 1) not in seen:
                    seen.add(msg.channel + 1)
                    log.info("Detected note_on: note=%d channel=%d", msg.note, msg.channel + 1)
            time.sleep(0.01)
    if seen:
        chans = sorted(seen)
        log.info("Keyboard transmits on channel(s) %s. Run with --channel %d, "
                 "or keep the default 'all'.", chans, chans[0])
        return 0
    log.warning("No notes received in 30 seconds.")
    return 1


def main():
    ap = argparse.ArgumentParser(description="Idle LED animations for the Arturia KeyStep 37")
    ap.add_argument("--list", action="store_true", help="list MIDI ports and exit")
    ap.add_argument("--selftest", action="store_true", help="run pre-flight checks and exit")
    ap.add_argument("--detect-channel", action="store_true",
                    help="listen for a keypress and report the keyboard's MIDI channel")
    ap.add_argument("--port", default="KeyStep", help="substring of the port name (default: KeyStep)")
    ap.add_argument("--mode", choices=MODES, default="demo", help="effect (default: demo)")
    ap.add_argument("--speed", type=float, default=1.0,
                    help="speed multiplier; 2 = twice as fast (default: 1)")
    ap.add_argument("--channel", type=parse_channels, default="all",
                    help="MIDI channel 1-16, or 'all' (default: all — works regardless "
                         "of the keyboard's channel setting)")
    ap.add_argument("--velocity", type=int, default=100, help="note velocity (default: 100)")
    ap.add_argument("--low", type=int, default=LOW_DEFAULT, help=f"lowest note (default: {LOW_DEFAULT})")
    ap.add_argument("--high", type=int, default=HIGH_DEFAULT, help=f"highest note (default: {HIGH_DEFAULT})")
    ap.add_argument("--duration", type=float, default=None,
                    help="stop after N seconds (default: run until stopped)")
    ap.add_argument("--verbose", action="store_true", help="verbose console output")
    args = ap.parse_args()
    if isinstance(args.channel, str):  # default value arrives unparsed
        args.channel = parse_channels(args.channel)

    if args.list:
        for p in mido.get_output_names():
            print(p)
        return 0

    log = setup_logging(args.verbose)

    if args.selftest:
        return selftest(args, log)
    if args.detect_channel:
        return detect_channel(args, log)

    port_name = find_port(args.port, log)
    dt = 0.04 / max(args.speed, 0.1)
    deadline = time.monotonic() + args.duration if args.duration else None

    with mido.open_output(port_name) as out:
        anim = LedAnimator(out, args.low, args.high, args.channel, args.velocity)
        step = getattr(anim, MODES[args.mode])

        def handle_signal(sig, _frame):
            log.info("Received signal %s — turning LEDs off and exiting.",
                     signal.Signals(sig).name)
            anim.all_off()
            log.info("Cleanup complete, all LEDs off.")
            sys.exit(0)

        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)
        # honor nohup: only trap SIGHUP when it isn't already ignored
        if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
            signal.signal(signal.SIGHUP, handle_signal)

        log.info("Starting animation: mode=%s port='%s' channels=%s speed=%.2g pid=%d",
                 args.mode, port_name,
                 "all" if len(args.channel) == 16 else args.channel[0] + 1,
                 args.speed, os.getpid())
        try:
            while True:
                step(dt)
                if deadline and time.monotonic() >= deadline:
                    break
        except Exception:
            log.error("Animation crashed:\n%s", traceback.format_exc())
            return 1
        finally:
            anim.all_off()
        log.info("Finished (duration reached), all LEDs off.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
