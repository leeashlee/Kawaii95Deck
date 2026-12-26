"""What all the screens share: the themes, a window's frame, and the status in the corner.

A colour is a name here (INK, PAPER...), looked up in the theme of the moment when it's drawn, so a
new theme is one redraw away. The choice is one word in ~/.config/rgds/theme; Home writes it, and
the other programs see the file change (themed). The values are the Kawaii 95 mockup's.
"""
import os, time
import sdl

NAMES = ("INK SOFT LINE GROUND PAPER WELL LOW SEL RING FILL WARN "
         "TITLE TITLE2 TITLEINK MAIN").split()
(INK, SOFT, LINE, GROUND, PAPER, WELL, LOW, SEL, RING, FILL, GOLD,
 TITLE, TITLE2, TITLEINK, MAIN) = NAMES                        # GOLD: something needs a look
THEMES = {
    "dawn": ("Dawn", "#4b4670 #6a6488 #575279 #faf4ed #fffaf3 #f2e9e1 #d9d0d3 #f9dfdc #b4637a #b4637a #a8324f "
                     "#ebbcba #d6c6ec #3f3a63 #ebbcba"),
    "girly": ("Retro Girly", "#5b3a7a #74558f #5b3a7a #fff3f8 #ffffff #fff3f8 #d9b8e6 #ffd6e7 #8a5cc7 #d9739e #b3245f "
                             "#f7a8c8 #c9b3f5 #4a2c68 #f7a8c8"),
    "moon": ("Moon", "#e0def4 #b5b0d0 #0f0d1a #232136 #393552 #2a273f #25223a #56526e #f6c177 #ea9a97 #f6c177 "
                     "#ea9a97 #c4a7e7 #232136 #ea9a97"),
}
CHOICE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "rgds", "theme")
seen = None                                                    # which version of the file is in use
theme = ""


def use(name):
    global theme
    theme = name if name in THEMES else "dawn"
    sdl.COLORS.update(zip(NAMES, THEMES[theme][1].split()))


def themed():
    """Take up the chosen theme. True if it changed since the last time."""
    global seen
    try:
        found = os.stat(CHOICE).st_mtime_ns
    except OSError:
        found = 0
    if found == seen:
        return False
    seen, before = found, theme
    use(read(CHOICE))
    return theme != before


def next_theme():
    """Change to the next theme and keep the choice. Returns "", or what went wrong."""
    names = list(THEMES)
    use(names[(names.index(theme) + 1) % len(names)])
    try:
        os.makedirs(os.path.dirname(CHOICE), exist_ok=True)
        with open(CHOICE + ".new", "w") as f:
            f.write(theme + "\n")
        os.replace(CHOICE + ".new", CHOICE)                     # whole, or not at all
    except OSError as err:
        print("theme:", err, flush=True)
        return "The theme couldn't be saved."
    return ""


def theme_name():
    return THEMES[theme][0]


BATTERY = "/sys/class/power_supply/rk817-battery/"


def read(path):
    try:
        with open(path, errors="replace") as f:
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


def window(w, x, y, width, height, title, two=False):
    w.box(x, y, width, height, PAPER, LINE)
    w.fill(x + 3, y + 3, width - 6, 53, TITLE2 if two else TITLE)
    w.fill(x + 3, y + 56, width - 6, 3, LINE)
    w.text(x + 21, y + 10, title, TITLEINK)


def strip(w, title, parts):
    """The line along the top: a title, and the status from the right."""
    w.fill(0, 0, 1024, 56, GROUND)
    w.fill(0, 53, 1024, 3, LINE)
    w.text(20, 8, title, INK)
    x = 1004
    for part in parts:
        x -= w.text(x, 11, part, INK, 28, "right") + 28
    w.fill(x, 0, 3, 53, LINE)


def taskbar(w, button, hints, pressed=False):
    """The line along the bottom: a button, and what the gamepad's buttons do."""
    w.fill(0, 680, 1024, 88, GROUND)
    w.fill(0, 680, 1024, 3, LINE)
    w.box(*START, SEL if pressed else MAIN, LINE)
    w.text(94, 706, button, INK if pressed else TITLEINK, 32, "middle")
    x = 1000
    for keys, what in reversed(hints):
        x -= w.text(x, 707, what, INK, 30, "right") + 12
        x -= w.text(x, 707, keys, INK, 30, "right") + 30


START = 24, 695, 140, 60
themed()


def inside(got, x, y, width, height):
    return x <= got[2] < x + width and y <= got[3] < y + height
