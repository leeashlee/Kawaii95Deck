"""What Home and Settings share: the colours, a window's frame, and the status in the corner."""
import os, time

INK, SOFT, LINE = "#e0def4", "#908caa", "#6e6a86"
GROUND, PAPER, BAR, WELL, SEL, RING = "#191724", "#1f1d2e", "#403d52", "#26233a", "#524f67", "#ebbcba"
GOLD = "#f6c177"
BATTERY = "/sys/class/power_supply/rk817-battery/"


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def status():
    """Read from the kernel, so it costs next to nothing."""
    up = any(read(f"/sys/class/net/{n}/operstate") == "up"
             for n in os.listdir("/sys/class/net") if n.startswith("wl"))
    vpn = "fd7a115ca1e0" in read("/proc/net/if_inet6")          # Tailscale's own addresses
    charge = read(BATTERY + "capacity") or "?"
    return (time.strftime("%H:%M"), time.strftime("%a · %-d %b"), "Wi-Fi on" if up else "Wi-Fi off",
            "VPN on" if vpn else "VPN off",
            charge + "%" + ("+" if read(BATTERY + "status") == "Charging" else ""))


def window(w, x, y, width, height, title):
    w.box(x, y, width, height, PAPER, LINE)
    w.fill(x + 3, y + 3, width - 6, 53, BAR)
    w.fill(x + 3, y + 56, width - 6, 3, LINE)
    w.text(x + 21, y + 10, title, INK)


def strip(w, title, parts):
    """The line along the top: a title, and the status from the right."""
    w.fill(0, 0, 1024, 56, PAPER)
    w.fill(0, 53, 1024, 3, LINE)
    w.text(20, 8, title, INK)
    x = 1004
    for part in parts:
        x -= w.text(x, 11, part, INK, 28, "right") + 28
    w.fill(x, 0, 3, 53, LINE)


def taskbar(w, button, hints, pressed=False):
    """The line along the bottom: a button, and what the gamepad's buttons do."""
    w.fill(0, 680, 1024, 88, PAPER)
    w.fill(0, 680, 1024, 3, LINE)
    w.box(*START, SEL if pressed else BAR, LINE)
    w.text(94, 706, button, INK, 32, "middle")
    x = 1000
    for keys, what in reversed(hints):
        x -= w.text(x, 707, what, INK, 30, "right") + 12
        x -= w.text(x, 707, keys, INK, 30, "right") + 30


START = 24, 695, 140, 60


def inside(got, x, y, width, height):
    return x <= got[2] < x + width and y <= got[3] < y + height
