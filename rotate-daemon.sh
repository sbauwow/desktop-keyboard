#!/bin/sh
# Restart the auto-rotate daemon. Kills any running instance, starts fresh.
# Usage: rotate-daemon.sh [restart|stop|status]
cmd="${1:-restart}"
pids=$(ps -eo pid,args | grep "[a]utorotate.py" | awk '{print $1}')

case "$cmd" in
    stop|restart)
        [ -n "$pids" ] && kill $pids 2>/dev/null
        ;;
esac

case "$cmd" in
    status)
        if [ -n "$pids" ]; then echo "running: $pids"; else echo "not running"; fi
        exit 0
        ;;
    stop)
        echo "stopped"; exit 0
        ;;
esac

# restart (default): give the old one a moment to release the switch fd
sleep 0.3
DISPLAY="${DISPLAY:-:0}" nohup python3 /home/stathis/desktop-keyboard/autorotate.py \
    > /tmp/autorotate.log 2>&1 &
sleep 1
new=$(ps -eo pid,args | grep "[a]utorotate.py" | awk '{print $1}')
if [ -n "$new" ]; then echo "started: $new"; else echo "FAILED — see /tmp/autorotate.log"; cat /tmp/autorotate.log; fi
