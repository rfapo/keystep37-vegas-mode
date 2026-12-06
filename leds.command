#!/bin/zsh
# Double-click shortcut (macOS Finder): runs the LED animation in the
# foreground. Ctrl+C or closing the window stops it and turns the LEDs off.
cd "$(dirname "$0")"
exec .venv/bin/python keystep_leds.py
