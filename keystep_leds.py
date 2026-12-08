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
    python keystep_leds.py --watch           # screensaver: animate only when idle
    python keystep_leds.py --detect-channel  # find the keyboard's MIDI channel

Prefer the `./leds` wrapper (start/watch/stop/status/test/logs) for daily use.

Warning: if a synth is connected to the KeyStep's DIN MIDI OUT, the
notes sent by this script may be forwarded and audibly played there.
"""

import argparse
import logging
import logging.handlers
import os
import random
import signal
import subprocess
import sys
import threading
import time
import traceback

import mido

# Default range of the 37 keys with no octave shift: C3 (48) to C6 (84)
LOW_DEFAULT = 48
HIGH_DEFAULT = 84

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
LOG_FILE = os.path.join(LOG_DIR, "keystep_leds.log")

# message types that do NOT count as "someone is using the keyboard"
# (sysex covers the device's replies to our own identity pings)
NON_ACTIVITY_TYPES = {"clock", "active_sensing", "songpos", "reset", "sysex"}

# Universal (standard, read-only) Identity Request — the device answers with
# its identity. Used as a health ping: no reply means the keyboard's USB MIDI
# engine is wedged and needs a power-cycle (unplug/replug the USB cable).
IDENTITY_REQUEST = [0x7E, 0x7F, 0x06, 0x01]


class StopAnimation(Exception):
    """Raised inside an animation step when a stop was requested."""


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


def find_input_port(name_hint):
    ports = [p for p in mido.get_input_names() if name_hint.lower() in p.lower()]
    return ports[0] if ports else None


class EchoCanceller:
    """Remembers messages we sent so their echoes can be recognized.

    Some KeyStep 37 states echo messages received on the keyboard's channel
    back out over USB. Without cancellation the idle watcher would mistake
    the animation's own echo for someone playing.
    """

    WINDOW = 3.0  # seconds an echo may lag behind the original

    def __init__(self):
        self.lock = threading.Lock()
        self.entries = []  # (monotonic time, type, channel, note/control, velocity)

    @staticmethod
    def _key(msg):
        if msg.type == "note_on":
            return ("note_on", msg.channel, msg.note, msg.velocity)
        if msg.type == "note_off":
            return ("note_off", msg.channel, msg.note, None)
        if msg.type == "control_change":
            return ("control_change", msg.channel, msg.control, None)
        return None

    def sent(self, msg):
        key = self._key(msg)
        if key is None:
            return
        with self.lock:
            self.entries.append((time.monotonic(),) + key)

    def is_echo(self, msg):
        """True if msg matches something we sent recently (consumes the match)."""
        key = self._key(msg)
        if key is None:
            return False
        now = time.monotonic()
        with self.lock:
            # prune expired entries
            self.entries = [e for e in self.entries if now - e[0] <= self.WINDOW]
            for i, entry in enumerate(self.entries):
                if entry[1:] == key:
                    del self.entries[i]
                    return True
        return False


class LedAnimator:
    def __init__(self, out, low, high, channels, velocity, stop_event=None,
                 send_lock=None, echo_canceller=None):
        self.out = out
        self.notes = list(range(low, high + 1))
        self.channels = channels
        self.velocity = velocity
        self.stop_event = stop_event
        self.send_lock = send_lock or threading.Lock()
        self.echo_canceller = echo_canceller
        self.lit = set()

    def _sleep(self, t):
        if self.stop_event is None:
            time.sleep(t)
        elif self.stop_event.wait(t):
            raise StopAnimation

    def _send(self, msg):
        with self.send_lock:
            self.out.send(msg)
        if self.echo_canceller is not None:
            self.echo_canceller.sent(msg)

    def on(self, note):
        if note in self.lit:
            return
        for ch in self.channels:
            self._send(mido.Message("note_on", note=note,
                                    velocity=self.velocity, channel=ch))
        self.lit.add(note)

    def off(self, note):
        if note not in self.lit:
            return
        for ch in self.channels:
            self._send(mido.Message("note_off", note=note, channel=ch))
        self.lit.discard(note)

    def all_off(self):
        for note in list(self.lit):
            self.off(note)
        # belt and braces: All Notes Off + All Sound Off on every channel used
        for ch in self.channels:
            self._send(mido.Message("control_change", control=123, value=0, channel=ch))
            self._send(mido.Message("control_change", control=120, value=0, channel=ch))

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
            self._sleep(dt)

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
            self._sleep(dt)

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
            self._sleep(dt)

    def pulse(self, dt):
        """Light up from the center outwards, then fade back in."""
        n = len(self.notes)
        mid = n // 2
        for r in range(mid + 1):
            self.on(self.notes[max(0, mid - r)])
            self.on(self.notes[min(n - 1, mid + r)])
            self._sleep(dt)
        self._sleep(dt * 4)
        for r in range(mid, -1, -1):
            self.off(self.notes[max(0, mid - r)])
            self.off(self.notes[min(n - 1, mid + r)])
            self._sleep(dt)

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

    # 3. input port (needed for --watch and --detect-channel; warn, don't fail)
    in_port = find_input_port(args.port)
    if in_port:
        log.info("PASS input port: %s", in_port)
    else:
        log.warning("WARN input port not found (idle watch and channel detection unavailable)")

    # 4. health ping: the device must answer a standard Identity Request.
    # A wedged USB MIDI engine accepts our messages silently but lights
    # nothing — this is the only check that catches that state.
    if in_port:
        try:
            with mido.open_output(match[0]) as out, mido.open_input(in_port) as inp:
                for _ in inp.iter_pending():
                    pass  # drain stale messages
                out.send(mido.Message("sysex", data=IDENTITY_REQUEST))
                reply = None
                end = time.time() + 2
                while time.time() < end and reply is None:
                    for msg in inp.iter_pending():
                        if msg.type == "sysex":
                            reply = msg
                            break
                    time.sleep(0.01)
            if reply:
                log.info("PASS health ping: device answered identity request")
            else:
                log.error("FAIL health ping: no reply in 2s — the keyboard's MIDI "
                          "engine looks wedged. Unplug and replug its USB cable, "
                          "then try again.")
                return 1
        except Exception:
            log.error("FAIL health ping:\n%s", traceback.format_exc())
            return 1

    # 5. open the port and send a visible test blink
    try:
        with mido.open_output(match[0]) as out:
            anim = LedAnimator(out, args.low, args.high, args.channel, args.velocity)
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
    in_port = find_input_port(args.port)
    if not in_port:
        log.error("No MIDI input port matching '%s'.", args.port)
        return 1
    log.info("Listening on '%s' for 30s — press any key on the keyboard now...", in_port)
    seen = set()
    end = time.time() + 30
    with mido.open_input(in_port) as inp:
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


def install_signal_handlers(handler):
    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)
    # honor nohup: only trap SIGHUP when it isn't already ignored
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        signal.signal(signal.SIGHUP, handler)


def watch(args, log):
    """Screensaver mode: animate only while the keyboard is idle.

    Watches the keyboard's MIDI input; after --idle-timeout seconds with no
    activity (keys, knobs, strips, sequencer), the animation starts. The
    instant any activity arrives, the animation stops and the LEDs clear.
    MIDI clock and active-sensing do not count as activity.
    """
    # wait for the device — at login (launchd) the USB port may not be
    # enumerated yet, and the keyboard may be plugged in later
    waited = False
    while True:
        outs = [p for p in mido.get_output_names() if args.port.lower() in p.lower()]
        in_name = find_input_port(args.port)
        if outs and in_name:
            out_name = outs[0]
            if waited:
                log.info("Device found: %s", out_name)
            break
        if not waited:
            log.info("Waiting for a MIDI device matching '%s' to appear...", args.port)
            waited = True
        time.sleep(5)
    dt = 0.04 / max(args.speed, 0.1)

    PING_INTERVAL = 30   # seconds between health pings while animating
    PING_REPLY_WINDOW = 5
    PING_MAX_MISSES = 2
    RECOVERY_COOLDOWN = 600  # at most one MIDI-server restart per 10 minutes

    with mido.open_output(out_name) as out, mido.open_input(in_name) as inp:
        stop_event = threading.Event()
        shutdown = threading.Event()
        send_lock = threading.Lock()
        echo = EchoCanceller()
        thread = None
        channels = list(args.channel)

        def animate(anim_channels):
            anim = LedAnimator(out, args.low, args.high, anim_channels,
                               args.velocity, stop_event, send_lock, echo)
            step = getattr(anim, MODES[args.mode])
            try:
                while not stop_event.is_set():
                    step(dt)
            except StopAnimation:
                pass
            except Exception:
                log.error("Animation crashed:\n%s", traceback.format_exc())
            finally:
                anim.all_off()
                log.info("Animation stopped, all LEDs off.")

        def handle_signal(sig, _frame):
            log.info("Received signal %s — shutting down watcher.",
                     signal.Signals(sig).name)
            shutdown.set()
            stop_event.set()

        install_signal_handlers(handle_signal)

        # clear any LEDs left lit by a previous instance that crashed mid-animation
        sweeper = LedAnimator(out, args.low, args.high, channels, args.velocity,
                              send_lock=send_lock, echo_canceller=echo)
        sweeper.lit = set(sweeper.notes)
        sweeper.all_off()

        log.info("Idle watcher started: port='%s' idle-timeout=%ds mode=%s "
                 "channels=%s pid=%d",
                 out_name, args.idle_timeout, args.mode,
                 "all" if len(channels) == 16 else channels[0] + 1, os.getpid())
        last_activity = time.monotonic()
        animating = False
        wedged = False
        ping_sent_at = None   # monotonic time of the unanswered ping, if any
        ping_misses = 0
        next_ping = 0.0
        try:
            while not shutdown.is_set():
                msgs = list(inp.iter_pending())
                now = time.monotonic()
                activity = False
                trigger = None
                for msg in msgs:
                    if msg.type == "sysex":
                        ping_sent_at = None
                        ping_misses = 0
                        continue
                    if msg.type in NON_ACTIVITY_TYPES:
                        continue
                    if echo.is_echo(msg):
                        continue  # our own animation bounced back by the device
                    if not activity:
                        trigger = msg
                    activity = True
                    # learn the keyboard's channel from real playing, so the
                    # animation only sends where the LEDs actually listen
                    if msg.type == "note_on" and len(channels) > 1:
                        channels = [msg.channel]
                        log.info("Learned keyboard channel %d — animating on it only.",
                                 msg.channel + 1)

                if activity:
                    last_activity = now
                    if animating:
                        log.info("Keyboard activity detected (%s) — stopping animation.",
                                 trigger)
                        stop_event.set()
                        thread.join(timeout=3)
                        animating = False
                elif not animating and now - last_activity >= args.idle_timeout:
                    log.info("Keyboard idle for %ds — starting '%s' animation.",
                             args.idle_timeout, args.mode)
                    stop_event.clear()
                    thread = threading.Thread(target=animate, args=(list(channels),),
                                              daemon=True)
                    thread.start()
                    animating = True
                    ping_sent_at = None
                    ping_misses = 0
                    next_ping = now + PING_INTERVAL

                # health pings while animating: a wedged keyboard accepts our
                # notes silently, so this is the only way to notice the freeze
                if animating:
                    if ping_sent_at and now - ping_sent_at > PING_REPLY_WINDOW:
                        ping_misses += 1
                        ping_sent_at = None
                        log.warning("Health ping unanswered (%d/%d).",
                                    ping_misses, PING_MAX_MISSES)
                        if ping_misses >= PING_MAX_MISSES:
                            log.error("Keyboard stopped answering health pings — the "
                                      "MIDI path looks wedged. Stopping this session.")
                            wedged = True
                            break
                    elif ping_sent_at is None and now >= next_ping:
                        with send_lock:
                            out.send(mido.Message("sysex", data=IDENTITY_REQUEST))
                        ping_sent_at = now
                        next_ping = now + PING_INTERVAL

                time.sleep(0.02)
        finally:
            stop_event.set()
            if thread is not None:
                thread.join(timeout=3)
            log.info("Watcher stopped.")

    if wedged:
        # A wedge right after the Mac wakes from sleep is usually CoreMIDI's
        # fault, not the keyboard's, and restarting the macOS MIDI server fixes
        # it. Exit afterwards so launchd respawns us with a fresh connection.
        # The marker file keeps this to one attempt per RECOVERY_COOLDOWN, so a
        # truly stuck keyboard doesn't cause an endless MIDI-server kill loop.
        marker = os.path.join(LOG_DIR, "last_midiserver_restart")
        try:
            last_recovery = os.path.getmtime(marker)
        except OSError:
            last_recovery = 0.0
        if time.time() - last_recovery >= RECOVERY_COOLDOWN:
            log.warning("Attempting software recovery: restarting the macOS MIDI "
                        "server and reconnecting fresh...")
            subprocess.run(["killall", "MIDIServer"], capture_output=True)
            with open(marker, "w") as fh:
                fh.write(str(time.time()))
            return 3  # unsuccessful exit -> launchd restarts us in ~15s
        log.error("Wedge persists after a recent MIDI-server restart — the keyboard "
                  "itself is likely stuck. Unplug and replug its USB cable "
                  "(the watcher keeps retrying and will recover on its own).")
        # the one case that needs a human: tell them via a macOS notification
        try:
            subprocess.run(
                ["osascript", "-e",
                 'display notification "O MIDI do KeyStep 37 travou. Desconecte e '
                 'reconecte o cabo USB — o resto se resolve sozinho." '
                 'with title "KeyStep 37 Vegas Mode"'],
                capture_output=True, timeout=10)
        except Exception:
            pass
        return 2
    return 0


def run_animation(args, log):
    """Run the animation unconditionally (until stopped or --duration)."""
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

        install_signal_handlers(handle_signal)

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


def main():
    ap = argparse.ArgumentParser(description="Idle LED animations for the Arturia KeyStep 37")
    ap.add_argument("--list", action="store_true", help="list MIDI ports and exit")
    ap.add_argument("--selftest", action="store_true", help="run pre-flight checks and exit")
    ap.add_argument("--detect-channel", action="store_true",
                    help="listen for a keypress and report the keyboard's MIDI channel")
    ap.add_argument("--watch", action="store_true",
                    help="screensaver mode: animate only while the keyboard is idle")
    ap.add_argument("--idle-timeout", type=float, default=300,
                    help="seconds of inactivity before --watch starts animating (default: 300)")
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
                    help="stop after N seconds (direct mode only; default: run until stopped)")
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
    if args.watch:
        return watch(args, log)
    return run_animation(args, log)


if __name__ == "__main__":
    sys.exit(main())
