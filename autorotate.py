#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Auto-rotate the internal display + touchscreen, phone-style.

Active only when BOTH are true:
  * tablet mode  -- screen folded back (Intel HID SW_TABLET_MODE == 1)
  * undocked     -- exactly one connected output (the internal panel)

Otherwise the panel is forced back to normal and left alone, so laptop mode
and any docked/multi-monitor setup behave normally.

Orientation comes from the mxc4005 accelerometer (raw sysfs, no root). The
tablet switch is read from /dev/input/eventN (granted via uaccess udev rule).
No external deps -- pure stdlib + xrandr/xinput.

Run --debug to print live accel + chosen orientation for calibrating signs.
"""
import glob
import os
import select
import struct
import subprocess
import sys
import time

INTERNAL = "DSI-1"
TOUCH_DEVICES = ["ELAN Touchscreen", "ELAN Touchscreen Stylus"]
SWITCH_NAME = "Intel HID switches"

# DSI-1 is mounted portrait, so the upright-landscape default is xrandr
# "right" (see dock-setup.sh, which sets DSI-1 to 800x1280 --rotate right in
# every profile). DEFAULT_ROT is the laptop/docked resting orientation.
DEFAULT_ROT = "right"

# accel sysfs
IIO = "/sys/bus/iio/devices/iio:device0"
DEADZONE = 4.0   # m/s^2; below this on both in-plane axes -> too flat, hold
POLL = 0.4       # seconds between accel samples while active

# evdev
EV_SW = 0x05
SW_TABLET_MODE = 0x01
EV_FMT = "llHHi"
EV_SZ = struct.calcsize(EV_FMT)

def read_accel():
    """Return (ax, ay) in m/s^2 from the in-plane axes, or None on error."""
    try:
        scale = float(open(f"{IIO}/in_accel_scale").read())
        x = int(open(f"{IIO}/in_accel_x_raw").read())
        y = int(open(f"{IIO}/in_accel_y_raw").read())
    except (OSError, ValueError):
        return None
    return x * scale, y * scale


def orientation_from_accel(ax, ay):
    """Map gravity (screen plane) directly to an xrandr rotation value.
    None = too flat, keep current. Upright landscape = "right" (DEFAULT_ROT);
    the other three are its 90/180/270 rotations."""
    if abs(ax) < DEADZONE and abs(ay) < DEADZONE:
        return None
    # Calibrated from captured accel (panel is portrait-mounted, so gravity is
    # X-dominant in the laptop's normal landscape view):
    #   +X normal landscape -> right    -X upside-down  -> left
    #   +Y rotated 90 CW     -> normal   -Y rotated 90 CCW -> inverted
    if abs(ax) >= abs(ay):
        return "left" if ax > 0 else "right"
    return "normal" if ay > 0 else "inverted"


def find_switch_node():
    """Resolve the Intel HID switches event device (number is dynamic)."""
    for path in glob.glob("/sys/class/input/event*"):
        name_file = os.path.join(path, "device", "name")
        try:
            if open(name_file).read().strip() == SWITCH_NAME:
                return "/dev/input/" + os.path.basename(path)
        except OSError:
            continue
    return None


def read_tablet_state(fd):
    """Current SW_TABLET_MODE via EVIOCGSW ioctl. 1 = tablet."""
    import fcntl
    buf = bytearray(8)
    fcntl.ioctl(fd, (2 << 30) | (len(buf) << 16) | (0x45 << 8) | 0x1b, buf, True)
    return (buf[0] >> SW_TABLET_MODE) & 1


def connected_outputs():
    try:
        out = subprocess.check_output(["xrandr", "--query"], text=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return 1
    return sum(1 for ln in out.splitlines() if " connected" in ln)


def apply_rotation(rot):
    subprocess.run(["xrandr", "--output", INTERNAL, "--rotate", rot],
                   check=False)
    # Re-map touch to the output AFTER rotating: map-to-output derives the
    # transform matrix from the output's current xrandr orientation, so touch
    # follows the rotation without hand-rolled matrices.
    for dev in TOUCH_DEVICES:
        subprocess.run(["xinput", "map-to-output", dev, INTERNAL],
                       check=False, stderr=subprocess.DEVNULL)


def calibrate():
    """Print accel + chosen orientation continuously; never rotate. For
    verifying the accel->orientation sign mapping by physically tilting."""
    print("CALIBRATE: tilt the screen to each position (Ctrl-C to stop)")
    last = None
    while True:
        accel = read_accel()
        if accel:
            rot = orientation_from_accel(*accel)
            line = f"ax={accel[0]:+6.1f} ay={accel[1]:+6.1f} -> {rot or '(hold)'}"
            if line != last:
                print(line)
                last = line
        time.sleep(0.3)


def main():
    if "--calibrate" in sys.argv:
        calibrate()
        return
    debug = "--debug" in sys.argv
    node = find_switch_node()
    if node is None:
        sys.exit(f"tablet switch '{SWITCH_NAME}' not found (intel_hid loaded?)")
    try:
        fd = open(node, "rb")
    except PermissionError:
        sys.exit(f"no read access to {node} (uaccess udev rule applied?)")

    tablet = bool(read_tablet_state(fd))
    current = DEFAULT_ROT
    apply_rotation(DEFAULT_ROT)

    force = "--test" in sys.argv  # ignore tablet/dock gate, just track accel

    def active():
        return force or (tablet and connected_outputs() == 1)

    while True:
        # Wait for a switch event, but wake every POLL secs to resample accel.
        r, _, _ = select.select([fd], [], [], POLL if active() else 1.0)
        if r:
            _, _, t, c, v = struct.unpack(EV_FMT, fd.read(EV_SZ))
            if t == EV_SW and c == SW_TABLET_MODE:
                tablet = bool(v)
                if not active() and current != DEFAULT_ROT:
                    current = DEFAULT_ROT
                    apply_rotation(DEFAULT_ROT)
                if debug:
                    print(f"tablet={tablet} active={active()}")
        if not active():
            continue
        accel = read_accel()
        if accel is None:
            continue
        xr = orientation_from_accel(*accel)
        if debug:
            print(f"ax={accel[0]:+.1f} ay={accel[1]:+.1f} -> {xr or '(hold)'}")
        if xr and xr != current:
            current = xr
            apply_rotation(xr)


if __name__ == "__main__":
    main()
