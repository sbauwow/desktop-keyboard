#!/bin/sh
# Toggle the desktop-keyboard OSK, with wedge recovery.
#
# Normal single-instance behavior: a running daemon owns a (possibly hidden)
# window and toggles visibility on SIGUSR1. But the daemon can end up alive
# yet windowless -- its X window was destroyed while the process kept running.
# In that state SIGUSR1 only flips an internal flag with nothing to show, so
# $mod+F1 appears dead. This wrapper detects that case and force-restarts.
#
# Decision table (PID = daemon in pidfile, WIN = any DesktopOSK X window):
#   PID alive + WIN exists  -> healthy, send SIGUSR1 (toggle show/hide)
#   PID alive + no WIN       -> wedged, kill daemon, relaunch fresh
#   no PID                   -> clean stale pidfile, launch fresh
#
# A hidden (toggled-off) window still exists unmapped, so it counts as WIN and
# we correctly toggle it back on rather than restarting.

PIDFILE=/tmp/desktop-keyboard.pid
LOG=/tmp/desktop-keyboard.log
OSK="python3 $HOME/desktop-keyboard/osk.py"

# Any window owned by the daemon (matches title + WM_CLASS "DesktopOSK").
win=$(xdotool search --name DesktopOSK 2>/dev/null | head -1)

if [ -f "$PIDFILE" ]; then
    pid=$(cat "$PIDFILE" 2>/dev/null)
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        if [ -n "$win" ]; then
            kill -USR1 "$pid"   # healthy: toggle visibility
            exit 0
        fi
        # Wedged: alive but windowless. Take it down cleanly, then hard.
        kill -TERM "$pid" 2>/dev/null
        i=0
        while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 10 ]; do
            sleep 0.1
            i=$((i + 1))
        done
        kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
    fi
    rm -f "$PIDFILE"
fi

exec $OSK >>"$LOG" 2>&1
